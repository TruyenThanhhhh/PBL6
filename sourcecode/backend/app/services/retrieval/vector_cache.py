"""Bộ nhớ đệm LRU ma trận vector theo workspace (NumPy SIMD) và tìm kiếm dense semantic candidates."""
import logging
import math
import threading
from typing import Any, Dict, List, Optional, Tuple

try:
    import numpy as np
except ImportError:
    np = None  # type: ignore

import app.database as db_mod
from app.config import EMBEDDING_MODEL, SIMILARITY_CUTOFF
from app.services.embedding_service import unpack_vector
from app.services.retrieval.common import _get_embed_texts

logger = logging.getLogger(__name__)

_VECTOR_CACHE: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
_VECTOR_CACHE_LOCK = threading.Lock()


def invalidate_workspace_vector_cache(workspace_id: Optional[str] = None) -> None:
    """Xóa bộ nhớ đệm ma trận vector và tăng workspace_data_version để vô hiệu hóa query cache khi tài liệu thay đổi."""
    with _VECTOR_CACHE_LOCK:
        if workspace_id is None:
            _VECTOR_CACHE.clear()
        else:
            keys = [k for k in _VECTOR_CACHE if k[1] == workspace_id]
            for k in keys:
                _VECTOR_CACHE.pop(k, None)
    try:
        from app.services.query_cache_service import query_answer_cache

        query_answer_cache.bump_workspace_version(workspace_id)
    except Exception:
        logger.debug("Không thể đồng bộ workspace_data_version trong query_answer_cache", exc_info=True)


def _cosine(left: List[float], right: List[float]) -> float:
    dot = sum(a * b for a, b in zip(left, right))
    norm_left = math.sqrt(sum(a * a for a in left))
    norm_right = math.sqrt(sum(b * b for b in right))
    return dot / (norm_left * norm_right) if norm_left and norm_right else 0.0


_MAX_CACHED_WORKSPACES = 3


def _store_vector_cache_entry(db_key: Tuple[str, str, str], entry: Dict[str, Any]) -> None:
    with _VECTOR_CACHE_LOCK:
        _VECTOR_CACHE.pop(db_key, None)
        while len(_VECTOR_CACHE) >= _MAX_CACHED_WORKSPACES:
            _VECTOR_CACHE.pop(next(iter(_VECTOR_CACHE)), None)
        _VECTOR_CACHE[db_key] = entry


def _get_workspace_vector_index(cursor: Any, workspace_id: str) -> Dict[str, Any]:
    """Tải và đệm ma trận vector chuẩn hóa L2 theo từng chiều (dim) để tính cosine hàng loạt cực nhanh."""
    db_key = (str(db_mod.DATABASE_PATH), workspace_id, EMBEDDING_MODEL)
    stat_row = cursor.execute(
        """
        SELECT COUNT(*) AS cnt, COALESCE(SUM(COALESCE(d.is_latest, 1)), 0) AS latest_sum
        FROM chunk_embeddings e
        JOIN document_chunks c ON c.id = e.chunk_id
        JOIN documents d ON d.id = c.document_id
        WHERE c.workspace_id = ? AND e.model = ?
        """,
        (workspace_id, EMBEDDING_MODEL),
    ).fetchone()
    row_count = int(stat_row["cnt"])
    latest_sum = int(stat_row["latest_sum"])

    with _VECTOR_CACHE_LOCK:
        cached = _VECTOR_CACHE.get(db_key)
        if cached and cached.get("total_count") == row_count and cached.get("latest_sum") == latest_sum:
            return cached

    if row_count == 0:
        empty_index = {"total_count": 0, "latest_sum": 0, "buckets": {}}
        _store_vector_cache_entry(db_key, empty_index)
        return empty_index

    cursor.execute(
        """
        SELECT c.id AS chunk_id, c.document_id, c.workspace_id, c.content,
               c.page_number, c.chunk_index, d.file_name AS document_name,
               COALESCE(d.version_number, 1) AS version_number,
               COALESCE(d.is_latest, 1) AS is_latest,
               d.effective_date,
               e.vector, e.dimensions
        FROM chunk_embeddings e
        JOIN document_chunks c ON c.id = e.chunk_id
        JOIN documents d ON d.id = c.document_id
        WHERE c.workspace_id = ? AND e.model = ?
        """,
        (workspace_id, EMBEDDING_MODEL),
    )
    rows = cursor.fetchall()
    raw_buckets: Dict[int, Dict[str, Any]] = {}

    for row in rows:
        item = dict(row)
        blob = item.pop("vector")
        dims = int(item.pop("dimensions"))
        if np is not None:
            vec = np.frombuffer(blob, dtype=np.float32, count=dims)
            v_norm = float(np.linalg.norm(vec))
            # Chuẩn hóa L2 và nén sang float16 để giảm 50% RAM cho Vector Matrix Cache
            norm_vec = (vec / v_norm).astype(np.float16) if v_norm > 0 else np.zeros(dims, dtype=np.float16)
        else:
            raw_list = unpack_vector(blob, dims)
            v_norm = math.sqrt(sum(x * x for x in raw_list))
            norm_vec = [x / v_norm for x in raw_list] if v_norm > 0 else [0.0] * dims

        bucket = raw_buckets.setdefault(dims, {"vecs": [], "metas": [], "doc_ids": [], "is_latest": []})
        bucket["vecs"].append(norm_vec)
        bucket["metas"].append(item)
        bucket["doc_ids"].append(item["document_id"])
        bucket["is_latest"].append(int(item.get("is_latest", 1)) == 1)

    buckets: Dict[int, Dict[str, Any]] = {}
    for dims, bucket in raw_buckets.items():
        if np is not None:
            matrix = np.vstack(bucket["vecs"])
            doc_ids_arr = np.asarray(bucket["doc_ids"], dtype=object)
            latest_arr = np.asarray(bucket["is_latest"], dtype=bool)
        else:
            matrix = bucket["vecs"]
            doc_ids_arr = bucket["doc_ids"]
            latest_arr = bucket["is_latest"]
        buckets[dims] = {
            "matrix": matrix,
            "metas": bucket["metas"],
            "doc_ids": doc_ids_arr,
            "is_latest": latest_arr,
        }

    built = {"total_count": row_count, "latest_sum": latest_sum, "buckets": buckets}
    _store_vector_cache_entry(db_key, built)
    return built


def _search_dense_candidates(
    cursor: Any,
    workspace_id: str,
    query: str,
    candidate_limit: int,
    document_id: Optional[str],
    document_ids: Optional[List[str]],
) -> List[Dict[str, Any]]:
    """Tìm kiếm Dense Vector bằng phép nhân ma trận NumPy có lọc theo tài liệu & bản mới nhất."""
    vec_index = _get_workspace_vector_index(cursor, workspace_id)
    if vec_index["total_count"] == 0:
        return []

    query_vectors = _get_embed_texts()([query])
    if not query_vectors:
        return []

    raw_q = query_vectors[0]
    q_dim = len(raw_q)
    bucket = vec_index["buckets"].get(q_dim)
    if not bucket:
        return []

    allowed_ids = (
        {document_id}
        if document_id
        else (set(document_ids) if document_ids else None)
    )
    metas = bucket["metas"]
    dense: List[Dict[str, Any]] = []

    if np is not None:
        q_vec = np.asarray(raw_q, dtype=np.float32)
        q_norm = float(np.linalg.norm(q_vec))
        if q_norm > 0:
            q_vec = q_vec / q_norm
        matrix = bucket["matrix"]
        if allowed_ids is not None:
            mask = np.isin(bucket["doc_ids"], list(allowed_ids))
        else:
            mask = bucket["is_latest"]

        if not np.any(mask):
            return []
        sub_indices = np.flatnonzero(mask)
        scores = matrix[sub_indices].astype(np.float32, copy=False) @ q_vec
        for local_pos, orig_idx in enumerate(sub_indices):
            score = float(scores[local_pos])
            if score >= SIMILARITY_CUTOFF:
                item = dict(metas[int(orig_idx)])
                item["score"] = score
                dense.append(item)
    else:
        for idx, meta in enumerate(metas):
            if allowed_ids is not None:
                if meta["document_id"] not in allowed_ids:
                    continue
            elif not bucket["is_latest"][idx]:
                continue
            score = _cosine(raw_q, bucket["matrix"][idx])
            if score >= SIMILARITY_CUTOFF:
                item = dict(meta)
                item["score"] = score
                dense.append(item)

    dense.sort(key=lambda item: item["score"], reverse=True)
    return dense[:candidate_limit]
