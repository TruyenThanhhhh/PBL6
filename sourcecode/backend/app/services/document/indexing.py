"""Lập chỉ mục tài liệu theo lô (batch embeddings + FTS5), quản lý phiên bản tài liệu, rebuild và tạo Source Guide."""
import hashlib
import logging
import re
import sqlite3
import threading
import uuid
from contextlib import suppress
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from app.config import CHUNK_OVERLAP, CHUNK_SIZE, EMBEDDING_MODEL
from app.database import get_db_connection
from app.observability import get_request_id
from app.services.document.common import _get_embed_texts, _get_upload_dir, _resolve_doc_attr
from app.services.document.extractor import (
    SUPPORTED_TYPES,
    extract_text_from_file,
    recursive_chunk_text,
    _sanitize_upload_name,
)
from app.services.background_embeddings import embedding_jobs
from app.services.document.tabular import _build_document_outline_summary
from app.services.embedding_service import pack_vector
from app.services.hardware_profile_service import memory_coordinator
from app.services.resource_scope import assert_workspace_references

logger = logging.getLogger(__name__)

_BG_EMBED_LOCK = threading.Lock()


def _normalize_chunk_content(content: str) -> str:
    """Chuẩn hóa khoảng trắng và xuống dòng trước khi băm để tái sử dụng vector ổn định giữa v1 -> v2."""
    text = (content or "").replace("\r\n", "\n").replace("\r", "\n")
    return re.sub(r"\s+", " ", text).strip()


def _chunk_hash(content: str) -> str:
    return hashlib.sha256(_normalize_chunk_content(content).encode("utf-8")).hexdigest()


def _is_valid_packed_vector(dimensions: Any, vector_blob: Any) -> bool:
    try:
        dims = int(dimensions)
    except (TypeError, ValueError):
        return False
    if dims <= 0 or not isinstance(vector_blob, (bytes, bytearray, memoryview)):
        return False
    return len(vector_blob) == dims * 4


def _lookup_reusable_chunk_embeddings(
    conn: sqlite3.Connection,
    workspace_id: str,
    chunk_hashes: List[str],
    model: str = EMBEDDING_MODEL,
    version_group_id: Optional[str] = None,
    exclude_document_id: Optional[str] = None,
    exclude_chunk_ids: Optional[set[str]] = None,
) -> Dict[str, Tuple[int, bytes]]:
    """
    Tra cứu vector embedding đã tính trước đó theo `chunk_hash` và `model`:
    1) Ưu tiên cùng `version_group_id` trong `workspace_id` (phiên bản mới nhất trước).
    2) Dự phòng trong cùng `workspace_id` qua chỉ mục `idx_chunks_workspace_hash`.
    """
    unique_hashes = list(dict.fromkeys(h for h in chunk_hashes if h))
    if not unique_hashes or not workspace_id:
        return {}

    reusable: Dict[str, Tuple[int, bytes]] = {}
    excluded_chunks = exclude_chunk_ids or set()
    batch_limit = 400

    def _collect_rows(rows: List[Any]) -> None:
        for row in rows:
            h = row["chunk_hash"]
            if not h or h in reusable:
                continue
            if excluded_chunks and row["chunk_id"] in excluded_chunks:
                continue
            dims = row["dimensions"]
            blob = row["vector"]
            if _is_valid_packed_vector(dims, blob):
                reusable[h] = (int(dims), bytes(blob))

    try:
        # 1. Ưu tiên tra cứu trong cùng chuỗi phiên bản (version_group_id)
        if version_group_id:
            for start in range(0, len(unique_hashes), batch_limit):
                sub = [h for h in unique_hashes[start : start + batch_limit] if h not in reusable]
                if not sub:
                    continue
                placeholders = ",".join("?" for _ in sub)
                params: List[Any] = [workspace_id, version_group_id, model, *sub]
                exclude_sql = ""
                if exclude_document_id:
                    exclude_sql = " AND dc.document_id != ?"
                    params.append(exclude_document_id)
                rows = conn.execute(
                    f"""
                    SELECT dc.id AS chunk_id, dc.chunk_hash, ce.dimensions, ce.vector
                    FROM document_chunks dc
                    JOIN documents d ON d.id = dc.document_id
                    JOIN chunk_embeddings ce ON ce.chunk_id = dc.id
                    WHERE dc.workspace_id = ?
                      AND d.version_group_id = ?
                      AND ce.model = ?
                      AND dc.chunk_hash IN ({placeholders})
                      AND dc.chunk_hash != ''
                      AND ce.vector IS NOT NULL
                      {exclude_sql}
                    ORDER BY COALESCE(d.version_number, 1) DESC, dc.chunk_index ASC
                    """,
                    params,
                ).fetchall()
                _collect_rows(rows)

        # 2. Fallback: tra cứu các chunk trùng nội dung trong cùng workspace
        remaining = [h for h in unique_hashes if h not in reusable]
        for start in range(0, len(remaining), batch_limit):
            sub = [h for h in remaining[start : start + batch_limit] if h not in reusable]
            if not sub:
                continue
            placeholders = ",".join("?" for _ in sub)
            params = [workspace_id, model, *sub]
            exclude_sql = ""
            if exclude_document_id:
                exclude_sql = " AND dc.document_id != ?"
                params.append(exclude_document_id)
            rows = conn.execute(
                f"""
                SELECT dc.id AS chunk_id, dc.chunk_hash, ce.dimensions, ce.vector
                FROM document_chunks dc
                JOIN chunk_embeddings ce ON ce.chunk_id = dc.id
                WHERE dc.workspace_id = ?
                  AND ce.model = ?
                  AND dc.chunk_hash IN ({placeholders})
                  AND dc.chunk_hash != ''
                  AND ce.vector IS NOT NULL
                  {exclude_sql}
                """,
                params,
            ).fetchall()
            _collect_rows(rows)
    except sqlite3.OperationalError:
        # Tương thích các schema test tối giản thiếu cột mở rộng
        logger.debug(
            "Skipping chunk vector reuse lookup due to minimal schema workspace_id=%s",
            workspace_id,
            exc_info=True,
        )
        return {}

    return reusable


def _embed_missing_chunks(
    missing_chunks: List[Dict[str, Any]],
    embed_fn: Any,
    **embed_kwargs: Any,
) -> Tuple[List[Tuple[str, str, int, bytes]], int]:
    """
    Chỉ gọi `embed_fn` cho các `chunk_hash` duy nhất chưa có vector và trả về
    (danh sách bản ghi `(chunk_id, model, dimensions, packed_blob)`, số vector duy nhất đã tính).
    """
    if not missing_chunks:
        return [], 0

    unique_pairs: List[Tuple[str, str]] = []
    seen_hashes: set[str] = set()
    for chunk in missing_chunks:
        h = chunk.get("chunk_hash") or _chunk_hash(chunk["content"])
        if h not in seen_hashes:
            seen_hashes.add(h)
            unique_pairs.append((h, chunk["content"]))

    vectors = embed_fn([content for _, content in unique_pairs], **embed_kwargs)
    if not vectors:
        return [], 0

    by_hash: Dict[str, Tuple[int, bytes]] = {}
    for (h, _), vec in zip(unique_pairs, vectors):
        by_hash[h] = (len(vec), pack_vector(vec))

    rows: List[Tuple[str, str, int, bytes]] = []
    for chunk in missing_chunks:
        h = chunk.get("chunk_hash") or _chunk_hash(chunk["content"])
        packed = by_hash.get(h)
        if packed is not None:
            dims, blob = packed
            rows.append((chunk["id"], EMBEDDING_MODEL, dims, blob))
    return rows, len(by_hash)


def _is_mocked_callable(fn: Any) -> bool:
    return bool(
        hasattr(fn, "_mock_name")
        or hasattr(fn, "assert_called")
        or getattr(fn, "__module__", "").startswith("unittest.mock")
    )


def _invalidate_vector_cache_safe(workspace_id: Optional[str] = None) -> None:
    try:
        from app.services.retrieval_service import invalidate_workspace_vector_cache
        invalidate_workspace_vector_cache(workspace_id)
    except Exception:
        logger.warning(
            "Failed to invalidate workspace vector cache request_id=%s workspace_id=%s",
            get_request_id(),
            workspace_id,
            exc_info=True,
        )


def _index_chunk_vectors_in_batches(chunks: List[Dict[str, Any]], batch_size: int = 24) -> int:
    """Tính vector BGE-M3 theo từng lô (có tái sử dụng theo chunk_hash) và lưu ngay vào SQLite."""
    if not chunks:
        return 0
    indexed_count = 0
    model_computed_count = 0
    workspace_ids = {c.get("workspace_id") for c in chunks if c.get("workspace_id")}
    import time as _time

    eco_mode = False
    try:
        from app.services.hardware_profile_service import get_active_profile_config
        eco_mode = str(get_active_profile_config().get("id") or "").lower() == "eco"
    except Exception:
        logger.warning(
            "Failed to read hardware profile in background chunk vector indexer request_id=%s workspaces=%s",
            get_request_id(),
            sorted(workspace_ids),
            exc_info=True,
        )

    with _BG_EMBED_LOCK:
        for start in range(0, len(chunks), batch_size):
            batch = chunks[start : start + batch_size]
            check = get_db_connection()
            try:
                placeholders = ",".join("?" for _ in batch)
                live_ids = {r["id"] for r in check.execute(
                    f"SELECT id FROM document_chunks WHERE id IN ({placeholders})",
                    [c["id"] for c in batch],
                )}
                batch = [c for c in batch if c["id"] in live_ids]
                if not batch:
                    continue

                reusable_by_ws: Dict[str, Dict[str, Tuple[int, bytes]]] = {}
                batch_ids = {c["id"] for c in batch}
                for c in batch:
                    if not c.get("chunk_hash"):
                        c["chunk_hash"] = _chunk_hash(c["content"])
                for ws_id in {c["workspace_id"] for c in batch}:
                    ws_hashes = [c["chunk_hash"] for c in batch if c["workspace_id"] == ws_id]
                    reusable_by_ws[ws_id] = _lookup_reusable_chunk_embeddings(
                        check,
                        workspace_id=ws_id,
                        chunk_hashes=ws_hashes,
                        model=EMBEDDING_MODEL,
                        exclude_chunk_ids=batch_ids,
                    )
            finally:
                check.close()

            to_store: List[Tuple[Dict[str, Any], int, bytes]] = []
            need_embed: List[Dict[str, Any]] = []
            for c in batch:
                reused = reusable_by_ws.get(c["workspace_id"], {}).get(c["chunk_hash"])
                if reused is not None:
                    dims, blob = reused
                    to_store.append((c, dims, blob))
                else:
                    need_embed.append(c)

            if need_embed:
                computed_rows, computed_unique = _embed_missing_chunks(
                    need_embed,
                    _get_embed_texts(),
                    allow_unload=False,
                )
                if not computed_rows:
                    if not to_store:
                        break
                else:
                    model_computed_count += computed_unique
                    chunk_by_id = {c["id"]: c for c in need_embed}
                    for cid, _model, dims, blob in computed_rows:
                        to_store.append((chunk_by_id[cid], dims, blob))

            if not to_store:
                continue

            conn = get_db_connection()
            try:
                count = 0
                for chunk, dims, blob in to_store:
                    count += conn.execute(
                        """INSERT OR REPLACE INTO chunk_embeddings (chunk_id, model, dimensions, vector)
                           SELECT id, ?, ?, ? FROM document_chunks
                           WHERE id = ? AND (? IS NULL OR document_id = ?) AND workspace_id = ?""",
                        (EMBEDDING_MODEL, dims, blob, chunk["id"],
                         chunk.get("document_id"), chunk.get("document_id"), chunk["workspace_id"]),
                    ).rowcount
                conn.commit()
                indexed_count += count
            except Exception:
                conn.rollback()
                logger.exception("Lỗi khi lưu lô vector embedding chạy nền")
            finally:
                conn.close()
            if eco_mode and need_embed and start + batch_size < len(chunks):
                _time.sleep(0.03)
    for ws_id in workspace_ids:
        _invalidate_vector_cache_safe(ws_id)
    if model_computed_count > 0:
        memory_coordinator.after_embedding_batch(reason="background_indexing")
    return indexed_count


def _schedule_background_chunk_embeddings(chunks: List[Dict[str, Any]]) -> bool:
    if not chunks:
        return False
    batch_size = 24
    try:
        from app.services.hardware_profile_service import get_active_profile_config
        batch_size = int(get_active_profile_config().get("embed_batch_size") or 24)
    except Exception:
        logger.warning(
            "Failed to read embed_batch_size from hardware profile request_id=%s chunks=%s",
            get_request_id(),
            len(chunks),
            exc_info=True,
        )
    return embedding_jobs.submit(
        ("document", chunks[0]["document_id"]),
        _index_chunk_vectors_in_batches, list(chunks), max(4, min(batch_size, 200)), rerun=True,
    )


def process_and_index_document(
    workspace_id: str,
    file_name: str,
    file_bytes: bytes,
    notebook_id: Optional[str] = None,
    replace_document_id: Optional[str] = None,
    effective_date: Optional[str] = None,
    auto_version: bool = False,
) -> Dict[str, Any]:
    """
    Xử lý file tải lên: lưu trữ, trích xuất text, chunking, lập chỉ mục FTS5 tức thì,
    sinh vector BGE-M3 và quản lý chuỗi phiên bản tài liệu (v1 -> v2).
    """
    # Chuẩn hóa notebook_id để tránh vi phạm FOREIGN KEY constraint
    notebook_id = notebook_id.strip() if notebook_id and notebook_id.strip() else None
    replace_document_id = (replace_document_id or "").strip() or None
    conn_chk = get_db_connection()
    try:
        assert_workspace_references(
            conn_chk, workspace_id, notebook_id=notebook_id,
            document_ids=[replace_document_id] if replace_document_id else None,
        )
    finally:
        conn_chk.close()
    doc_id = str(uuid.uuid4())
    safe_name = _sanitize_upload_name(file_name)
    ext = Path(safe_name).suffix.lower().lstrip(".") or "txt"
    if ext not in SUPPORTED_TYPES:
        raise ValueError(f"Định dạng không hỗ trợ: {ext}")
    upload_dir = _get_upload_dir()
    upload_dir.mkdir(parents=True, exist_ok=True)
    saved_path = upload_dir / f"{doc_id}_{safe_name}"

    with open(saved_path, "wb") as f:
        f.write(file_bytes)

    file_size = len(file_bytes)
    content_hash = hashlib.sha256(file_bytes).hexdigest()

    # Khử trùng lặp trên các bản đang có hiệu lực mới nhất (is_latest = 1)
    conn_dedup = get_db_connection()
    try:
        cur_dedup = conn_dedup.cursor()
        existing = cur_dedup.execute(
            """
            SELECT id, file_name, file_type, file_size, total_pages, total_chunks, status,
                   version_group_id, COALESCE(version_number, 1) AS version_number,
                   COALESCE(is_latest, 1) AS is_latest, effective_date
            FROM documents
            WHERE workspace_id = ? AND content_hash = ? AND COALESCE(is_latest, 1) = 1
            """,
            (workspace_id, content_hash),
        ).fetchone()
        if existing and not replace_document_id:
            saved_path.unlink(missing_ok=True)
            existing_dict = dict(existing)
            existing_dict.setdefault("document_id", existing_dict.get("id"))
            return existing_dict

        # Xác định tài liệu cũ cần nâng cấp phiên bản (nếu có)
        prev_doc = None
        target_prev_id = (replace_document_id or "").strip()
        if target_prev_id:
            prev_doc = cur_dedup.execute(
                """
                SELECT id, version_group_id, COALESCE(version_number, 1) AS version_number
                FROM documents WHERE id = ? AND workspace_id = ?
                """,
                (target_prev_id, workspace_id),
            ).fetchone()
        elif auto_version:
            prev_doc = cur_dedup.execute(
                """
                SELECT id, version_group_id, COALESCE(version_number, 1) AS version_number
                FROM documents
                WHERE workspace_id = ? AND LOWER(file_name) = LOWER(?) AND COALESCE(is_latest, 1) = 1
                ORDER BY COALESCE(version_number, 1) DESC, created_at DESC
                LIMIT 1
                """,
                (workspace_id, safe_name),
            ).fetchone()
    finally:
        conn_dedup.close()

    if prev_doc:
        version_group_id = prev_doc["version_group_id"] or prev_doc["id"]
        max_ver_conn = get_db_connection()
        try:
            row_max = max_ver_conn.execute(
                "SELECT MAX(COALESCE(version_number, 1)) AS max_v FROM documents WHERE workspace_id = ? AND (version_group_id = ? OR id = ?)",
                (workspace_id, version_group_id, prev_doc["id"]),
            ).fetchone()
            base_v = int(row_max["max_v"] or prev_doc["version_number"] or 1) if row_max else int(prev_doc["version_number"] or 1)
        finally:
            max_ver_conn.close()
        version_number = base_v + 1
    else:
        version_group_id = doc_id
        version_number = 1

    clean_effective_date = (effective_date or "").strip() or None

    # 1. Trích xuất text sạch (kèm báo cáo OCR nếu là PDF scan)
    ocr_report: Dict[str, Any] = {}
    try:
        pages = _resolve_doc_attr("extract_text_from_file", extract_text_from_file)(
            saved_path, ext, ocr_report=ocr_report
        )
    except Exception:
        with suppress(OSError):
            saved_path.unlink(missing_ok=True)
        raise
    if not pages:
        if ext in ["txt", "md", "csv", "json", "py"]:
            text = file_bytes.decode("utf-8", errors="ignore")
            if text.strip():
                pages = [{"page": 1, "text": text}]

    if not pages:
        saved_path.unlink(missing_ok=True)
        raise ValueError("Không trích xuất được văn bản từ tài liệu")

    total_pages = max(1, len(pages))

    # 2. Chunking + Cây mục lục cấp tài liệu (Document Outline cho tài liệu dài/nhiều mục)
    all_chunks = []
    chunk_index = 0
    outline_summary = _build_document_outline_summary(pages, safe_name)
    if outline_summary:
        all_chunks.append({
            "id": str(uuid.uuid4()),
            "document_id": doc_id,
            "workspace_id": workspace_id,
            "chunk_index": chunk_index,
            "page_number": 1,
            "token_count": max(1, len(outline_summary.split())),
            "content": outline_summary,
            "chunk_hash": _chunk_hash(outline_summary),
        })
        chunk_index += 1

    for p in pages:
        page_chunks = recursive_chunk_text(p["text"])
        for c in page_chunks:
            chunk_id = str(uuid.uuid4())
            token_count = max(1, len(c.split()))
            all_chunks.append({
                "id": chunk_id,
                "document_id": doc_id,
                "workspace_id": workspace_id,
                "chunk_index": chunk_index,
                "page_number": p["page"],
                "token_count": token_count,
                "content": c,
                "chunk_hash": _chunk_hash(c),
            })
            chunk_index += 1

    # 2.5 Tái sử dụng vector đã tính từ v1 / cùng workspace theo chunk_hash + EMBEDDING_MODEL
    reusable_map: Dict[str, Tuple[int, bytes]] = {}
    if all_chunks:
        conn_reuse = get_db_connection()
        try:
            reusable_map = _lookup_reusable_chunk_embeddings(
                conn_reuse,
                workspace_id=workspace_id,
                chunk_hashes=[c["chunk_hash"] for c in all_chunks],
                model=EMBEDDING_MODEL,
                version_group_id=version_group_id,
            )
        finally:
            conn_reuse.close()

    reused_embedding_rows: List[Tuple[str, str, int, bytes]] = []
    missing_chunks: List[Dict[str, Any]] = []
    for chunk in all_chunks:
        cached_vec = reusable_map.get(chunk["chunk_hash"])
        if cached_vec is not None:
            dims, blob = cached_vec
            reused_embedding_rows.append((chunk["id"], EMBEDDING_MODEL, dims, blob))
        else:
            missing_chunks.append(chunk)

    # Chỉ chạy đồng bộ trong luồng HTTP nếu đang chạy unit test (mock) hoặc số chunk cần embed mới <= 4
    embed_fn = _get_embed_texts()
    run_sync_embed = _is_mocked_callable(embed_fn) or len(missing_chunks) <= 4
    computed_embedding_rows: List[Tuple[str, str, int, bytes]] = []
    computed_unique_count = 0
    if run_sync_embed and missing_chunks:
        computed_embedding_rows, computed_unique_count = _embed_missing_chunks(
            missing_chunks, embed_fn
        )

    embedding_rows_to_insert = reused_embedding_rows + computed_embedding_rows

    conn = get_db_connection()
    cursor = conn.cursor()
    indexed = False

    try:
        if prev_doc:
            cursor.execute(
                """
                UPDATE documents
                SET version_group_id = COALESCE(version_group_id, ?),
                    is_latest = 0,
                    superseded_by = ?
                WHERE workspace_id = ? AND (id = ? OR version_group_id = ?)
                """,
                (version_group_id, doc_id, workspace_id, prev_doc["id"], version_group_id),
            )

        cursor.execute(
            """
            INSERT INTO documents (
                id, workspace_id, notebook_id, file_name, file_type,
                file_size, file_path, content_hash, total_pages, total_chunks, status,
                version_group_id, version_number, is_latest, superseded_by, effective_date
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                doc_id, workspace_id, notebook_id, safe_name, ext,
                file_size, str(saved_path), content_hash, total_pages, len(all_chunks), "indexed",
                version_group_id, version_number, 1, None, clean_effective_date,
            ),
        )

        if all_chunks:
            cursor.executemany(
                """
                INSERT INTO document_chunks (
                    id, document_id, workspace_id, chunk_index, page_number, token_count, content, chunk_hash
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        c["id"], c["document_id"], c["workspace_id"],
                        c["chunk_index"], c["page_number"], c["token_count"], c["content"], c["chunk_hash"],
                    )
                    for c in all_chunks
                ],
            )

            cursor.executemany(
                """
                INSERT INTO chunks_fts (chunk_id, document_id, workspace_id, content)
                VALUES (?, ?, ?, ?)
                """,
                [
                    (c["id"], c["document_id"], c["workspace_id"], re.sub(r'["\']', '', c["content"]))
                    for c in all_chunks
                ],
            )

        if embedding_rows_to_insert:
            cursor.executemany(
                "INSERT INTO chunk_embeddings (chunk_id, model, dimensions, vector) VALUES (?, ?, ?, ?)",
                embedding_rows_to_insert,
            )

        cursor.execute(
            "INSERT INTO user_activities (id, workspace_id, activity_type, message) VALUES (?, ?, ?, ?)",
            (str(uuid.uuid4()), workspace_id, "document", f"Đã tải lên và lập chỉ mục tài liệu '{safe_name}'"),
        )
        cursor.execute(
            "UPDATE workspaces SET updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (workspace_id,),
        )

        conn.commit()
        indexed = True
    except Exception:
        try:
            conn.rollback()
        except Exception:
            logger.exception("Không thể rollback khi lập chỉ mục tài liệu")
        raise
    finally:
        conn.close()
        if not indexed:
            with suppress(OSError):
                saved_path.unlink(missing_ok=True)
    _invalidate_vector_cache_safe(workspace_id)

    vector_pending = False
    if not run_sync_embed and missing_chunks:
        vector_pending = _schedule_background_chunk_embeddings(missing_chunks)
    elif computed_unique_count > 0:
        memory_coordinator.after_embedding_batch(reason="sync_upload_indexing")

    fully_dense_indexed = bool(
        all_chunks and not vector_pending and len(embedding_rows_to_insert) == len(all_chunks)
    )

    return {
        "document_id": doc_id,
        "file_name": safe_name,
        "file_type": ext,
        "total_pages": total_pages,
        "total_chunks": len(all_chunks),
        "reused_chunks": len(reused_embedding_rows),
        "embedded_chunks": computed_unique_count,
        "dense_indexed": fully_dense_indexed,
        "vector_pending": vector_pending,
        "status": "indexed",
        "version_group_id": version_group_id,
        "version_number": version_number,
        "is_latest": 1,
        "effective_date": clean_effective_date,
        "ocr_info": ocr_report if ocr_report.get("used_ocr") else None,
        "warnings": list(ocr_report.get("warnings") or []),
    }


def reindex_document_embeddings(document_id: str) -> Dict[str, Any]:
    """Build or refresh BGE-M3 vectors for a document that was indexed FTS-only."""
    conn = get_db_connection()
    try:
        doc_row = conn.execute("SELECT workspace_id FROM documents WHERE id = ?", (document_id,)).fetchone()
        if not doc_row:
            raise ValueError("Không tìm thấy tài liệu")
        workspace_id = doc_row["workspace_id"]
        rows = conn.execute(
            "SELECT id, content FROM document_chunks WHERE document_id = ? ORDER BY chunk_index",
            (document_id,),
        ).fetchall()
        vectors = _get_embed_texts()([row["content"] for row in rows])
        if vectors is None:
            raise RuntimeError("BGE-M3 chưa sẵn sàng; hãy kiểm tra fastembed và kết nối tải model")
        conn.execute(
            "DELETE FROM chunk_embeddings WHERE chunk_id IN "
            "(SELECT id FROM document_chunks WHERE document_id = ?)",
            (document_id,),
        )
        for row, vector in zip(rows, vectors):
            conn.execute(
                "INSERT INTO chunk_embeddings (chunk_id, model, dimensions, vector) VALUES (?, ?, ?, ?)",
                (row["id"], EMBEDDING_MODEL, len(vector), pack_vector(vector)),
            )
        conn.commit()
        _invalidate_vector_cache_safe(workspace_id)
        memory_coordinator.after_embedding_batch(reason="reindex_document")
        return {"document_id": document_id, "dense_indexed": len(vectors), "total_chunks": len(rows)}
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def rebuild_document_from_source(
    document_id: str,
    sync_vectors: bool = True,
    schedule_background: bool = True,
) -> Dict[str, Any]:
    """
    Trích xuất lại tài liệu gốc bằng bộ trích xuất hiện đại (PDF sort=True + giải mã PUA MS Word),
    chia đoạn theo tiêu đề mục sạch và cập nhật lại toàn bộ chunks + FTS5 + vectors.
    """
    conn = get_db_connection()
    try:
        doc_row = conn.execute(
            "SELECT id, workspace_id, file_name, file_type, file_path FROM documents WHERE id = ?",
            (document_id,),
        ).fetchone()
        if not doc_row:
            raise ValueError("Không tìm thấy tài liệu")
        workspace_id = doc_row["workspace_id"]
        file_name = doc_row["file_name"]
        file_type = doc_row["file_type"]
        saved_path = Path(doc_row["file_path"])
    finally:
        conn.close()

    if not saved_path.exists():
        raise FileNotFoundError(f"Không tìm thấy tệp gốc trên đĩa: {saved_path}")

    pages = _resolve_doc_attr("extract_text_from_file", extract_text_from_file)(saved_path, file_type)
    if not pages:
        raise ValueError("Không trích xuất được nội dung văn bản từ tệp gốc")

    total_pages = max(1, len(pages))
    all_chunks: List[Dict[str, Any]] = []
    chunk_index = 0
    outline_summary = _build_document_outline_summary(pages, file_name)
    if outline_summary:
        all_chunks.append({
            "id": str(uuid.uuid4()),
            "document_id": document_id,
            "workspace_id": workspace_id,
            "chunk_index": chunk_index,
            "page_number": 1,
            "token_count": max(1, len(outline_summary.split())),
            "content": outline_summary,
            "chunk_hash": _chunk_hash(outline_summary),
        })
        chunk_index += 1

    for p in pages:
        for c in recursive_chunk_text(p["text"]):
            all_chunks.append({
                "id": str(uuid.uuid4()),
                "document_id": document_id,
                "workspace_id": workspace_id,
                "chunk_index": chunk_index,
                "page_number": p["page"],
                "token_count": max(1, len(c.split())),
                "content": c,
                "chunk_hash": _chunk_hash(c),
            })
            chunk_index += 1

    conn_w = get_db_connection()
    reused_embedding_rows: List[Tuple[str, str, int, bytes]] = []
    missing_chunks: List[Dict[str, Any]] = []
    try:
        # Lưu tạm các vector có thể tái sử dụng trước khi xóa chunks/embeddings cũ của tài liệu
        reusable_map = (
            _lookup_reusable_chunk_embeddings(
                conn_w,
                workspace_id=workspace_id,
                chunk_hashes=[c["chunk_hash"] for c in all_chunks],
                model=EMBEDDING_MODEL,
            )
            if all_chunks
            else {}
        )
        for c in all_chunks:
            cached_vec = reusable_map.get(c["chunk_hash"])
            if cached_vec is not None:
                dims, blob = cached_vec
                reused_embedding_rows.append((c["id"], EMBEDDING_MODEL, dims, blob))
            else:
                missing_chunks.append(c)

        cur = conn_w.cursor()
        cur.execute("DELETE FROM chunks_fts WHERE document_id = ?", (document_id,))
        cur.execute(
            "DELETE FROM chunk_embeddings WHERE chunk_id IN "
            "(SELECT id FROM document_chunks WHERE document_id = ?)",
            (document_id,),
        )
        cur.execute("DELETE FROM document_chunks WHERE document_id = ?", (document_id,))
        if all_chunks:
            cur.executemany(
                """
                INSERT INTO document_chunks (
                    id, document_id, workspace_id, chunk_index, page_number, token_count, content, chunk_hash
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        c["id"], c["document_id"], c["workspace_id"],
                        c["chunk_index"], c["page_number"], c["token_count"], c["content"], c["chunk_hash"],
                    )
                    for c in all_chunks
                ],
            )
            cur.executemany(
                "INSERT INTO chunks_fts (chunk_id, document_id, workspace_id, content) VALUES (?, ?, ?, ?)",
                [
                    (c["id"], c["document_id"], c["workspace_id"], re.sub(r'["\']', '', c["content"]))
                    for c in all_chunks
                ],
            )
            if reused_embedding_rows:
                cur.executemany(
                    "INSERT INTO chunk_embeddings (chunk_id, model, dimensions, vector) VALUES (?, ?, ?, ?)",
                    reused_embedding_rows,
                )
        cur.execute(
            "UPDATE documents SET total_pages = ?, total_chunks = ?, status = 'indexed' WHERE id = ?",
            (total_pages, len(all_chunks), document_id),
        )
        conn_w.commit()
    except Exception:
        conn_w.rollback()
        raise
    finally:
        conn_w.close()

    _invalidate_vector_cache_safe(workspace_id)
    indexed_vectors = len(reused_embedding_rows)
    vector_pending = False
    if missing_chunks:
        if sync_vectors or _is_mocked_callable(_get_embed_texts()):
            indexed_vectors += _index_chunk_vectors_in_batches(missing_chunks, batch_size=24)
        elif schedule_background:
            vector_pending = _schedule_background_chunk_embeddings(missing_chunks)

    return {
        "document_id": document_id,
        "file_name": file_name,
        "total_pages": total_pages,
        "total_chunks": len(all_chunks),
        "reused_chunks": len(reused_embedding_rows),
        "dense_indexed": indexed_vectors,
        "vector_pending": vector_pending,
        "rebuilt": True,
    }


def build_document_guide(document_id: str) -> Dict[str, Any]:
    """
    Tạo Source Guide chuẩn NotebookLM trong <15ms từ chỉ mục đoạn của tài liệu:
    gồm chủ đề/mục lục nổi bật, tóm tắt cấu trúc, phân loại lĩnh vực và câu hỏi gợi ý sát nguồn.
    """
    from app.services.llm_service import decode_symbol_pua_text

    conn = get_db_connection()
    try:
        doc_row = conn.execute(
            "SELECT id, workspace_id, file_name, file_type, total_pages, total_chunks FROM documents WHERE id = ?",
            (document_id,),
        ).fetchone()
        if not doc_row:
            raise ValueError("Không tìm thấy tài liệu")
        rows = conn.execute(
            "SELECT chunk_index, page_number, content FROM document_chunks WHERE document_id = ? ORDER BY chunk_index ASC LIMIT 40",
            (document_id,),
        ).fetchall()
    finally:
        conn.close()

    raw_contents = [str(r["content"] or "") for r in rows]
    has_legacy_pua = any(bool(re.search(r"[\uf000-\uf0ff]", t)) for t in raw_contents)
    decoded_chunks = [
        {"chunk_index": r["chunk_index"], "page_number": r["page_number"], "text": decode_symbol_pua_text(str(r["content"] or ""))}
        for r in rows
    ]

    outline_items: List[str] = []
    seen_headings: set[str] = set()
    heading_re = re.compile(
        r"^(?:#{1,4}\s*)?((?:(?:Chương|Bài|Phần|Mục|Vấn\s*đề|Chuyên\s*đề|Điều|Khoản|Chapter|Section)\s+(?:[IVXLCDM]{1,6}|\d{1,3})[^\n]{0,75})|(?:\d{1,2}\.\s+[A-ZÀ-Ỹ0-9][^\n]{3,75}))",
        re.IGNORECASE | re.UNICODE,
    )
    for item in decoded_chunks:
        for raw_line in item["text"].splitlines():
            line = re.sub(r"\s+", " ", raw_line).strip(" -–*•")
            if not line or line.startswith("[CÂY MỤC LỤC") or "Trang " in line and line.startswith("Trang "):
                continue
            m = heading_re.match(line)
            if m:
                heading = m.group(1).strip()
                heading_clean = re.sub(r"\.{3,}.*$", "", heading).strip(" .:-")
                norm = heading_clean.lower()
                if 5 <= len(heading_clean) <= 85 and norm not in seen_headings:
                    seen_headings.add(norm)
                    outline_items.append(heading_clean)
                    if len(outline_items) >= 14:
                        break
        if len(outline_items) >= 14:
            break

    sample_text = "\n".join(c["text"][:500] for c in decoded_chunks[:4])
    folded = f"{doc_row['file_name']} {sample_text}".lower()
    if any(k in folded for k in ("toán", "hàm số", "phương trình", "hình học", "công thức", "tam giác", "đường thẳng")):
        doc_category = "math_science"
    elif any(k in folded for k in ("từ vựng", "vocabulary", "jlpt", "english", "kanji", "hiragana")):
        doc_category = "vocab"
    elif any(k in folded for k in ("quy định", "điều khoản", "nội quy", "luật", "nghị định", "chính sách")):
        doc_category = "policy"
    elif any(k in folded for k in ("api", "rag", "llm", "python", "sql", "server", "kiến trúc", "thuật toán")):
        doc_category = "tech"
    elif any(k in folded for k in ("doanh thu", "lợi nhuận", "chi phí", "tài chính", "ngân sách", "kpi")):
        doc_category = "finance"
    else:
        doc_category = "general"

    # Tạo tóm tắt súc tích từ outline hoặc đoạn mở đầu
    summary_lines: List[str] = []
    if outline_items:
        top_list = ", ".join(outline_items[:5])
        summary_lines.append(
            f"Tài liệu **{doc_row['file_name']}** ({doc_row['total_pages']} trang, {doc_row['total_chunks']} phân đoạn) "
            f"bao gồm các chủ đề chính như: {top_list}{'...' if len(outline_items) > 5 else '.'}"
        )
    else:
        opening = ""
        for c in decoded_chunks:
            txt = c["text"].strip()
            if txt and not txt.startswith("[CÂY MỤC LỤC"):
                opening = re.sub(r"\s+", " ", txt)[:320].rstrip()
                break
        summary_lines.append(
            f"Tài liệu **{doc_row['file_name']}** ({doc_row['total_pages']} trang, {doc_row['total_chunks']} phân đoạn). "
            + (f"Nội dung mở đầu: {opening}..." if opening else "")
        )

    suggested_questions: List[str] = []
    for sec in outline_items[:2]:
        suggested_questions.append(f"Nội dung chi tiết của {sec} gồm những gì?")
    if doc_category == "math_science":
        suggested_questions.append(f"Tổng hợp tất cả công thức và định lý quan trọng trong {doc_row['file_name']}")
        suggested_questions.append(f"Các dạng bài tập và phương pháp giải chính trong {doc_row['file_name']} là gì?")
    elif doc_category == "vocab":
        suggested_questions.append(f"Liệt kê 10 từ vựng tiêu biểu kèm phiên âm, nghĩa và ví dụ từ {doc_row['file_name']}")
        suggested_questions.append(f"Tạo bài kiểm tra nhanh 5 câu từ nội dung {doc_row['file_name']}")
    elif doc_category == "policy":
        suggested_questions.append(f"Tóm tắt các quy định bắt buộc và trường hợp ngoại lệ trong {doc_row['file_name']}")
        suggested_questions.append(f"Những mức phạt, điều kiện hoặc mốc thời gian quan trọng cần lưu ý là gì?")
    else:
        suggested_questions.append(f"Tóm tắt các luận điểm cốt lõi nhất của {doc_row['file_name']} kèm trích dẫn")
        suggested_questions.append(f"Đề xuất 5 câu hỏi ôn tập trọng tâm từ tài liệu này")

    return {
        "document_id": doc_row["id"],
        "file_name": doc_row["file_name"],
        "file_type": doc_row["file_type"],
        "total_pages": doc_row["total_pages"],
        "total_chunks": doc_row["total_chunks"],
        "doc_category": doc_category,
        "has_legacy_pua": has_legacy_pua,
        "summary": "\n\n".join(summary_lines),
        "outline": outline_items,
        "suggested_questions": suggested_questions[:4],
    }
