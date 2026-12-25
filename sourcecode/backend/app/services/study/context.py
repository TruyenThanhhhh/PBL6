"""
Trích xuất và lấy mẫu ngữ cảnh tài liệu (FTS5 focus + Spanning sampling) cho Study Tools.
"""
import logging
import re
from typing import Any, Dict, List, Optional

from app.database import get_db_connection

logger = logging.getLogger(__name__)

_GENERIC_FOCUS_TERMS = {
    "test",
    "quiz",
    "kiểm tra",
    "kiem tra",
    "bài kiểm tra",
    "bai kiem tra",
    "bài test",
    "bai test",
    "ôn tập",
    "on tap",
    "trắc nghiệm",
    "trac nghiem",
    "tổng hợp",
    "tong hop",
    "tất cả",
    "tat ca",
    "all",
    "demo",
    "nháp",
    "nhap",
    "đề thi",
    "de thi",
    "tóm tắt",
    "tom tat",
    "tóm tắt tài liệu",
    "tom tat tai lieu",
    "tóm tắt nội dung",
    "tom tat noi dung",
    "nội dung chính",
    "noi dung chinh",
    "ý chính",
    "y chinh",
    "tổng quan",
    "tong quan",
    "khái quát",
    "khai quat",
    "summary",
    "summarize",
}


def _resolve_document_ids(
    cursor: Any,
    workspace_id: str,
    document_id: Optional[str] = None,
    document_ids: Optional[List[str]] = None,
) -> List[str]:
    """Xác định danh sách tài liệu nguồn cần lấy ngữ cảnh."""
    if document_id:
        return [document_id]
    if document_ids:
        return list(dict.fromkeys([doc for doc in document_ids if doc]))

    rows = cursor.execute(
        """
        SELECT DISTINCT c.document_id
        FROM document_chunks c
        JOIN documents d ON d.id = c.document_id
        WHERE c.workspace_id = ? AND COALESCE(d.is_latest, 1) = 1
        ORDER BY c.document_id
        """,
        (workspace_id,),
    ).fetchall()
    return [row["document_id"] for row in rows]


def _is_generic_focus_prompt(focus_prompt: Optional[str]) -> bool:
    """Kiểm tra xem chuỗi chủ đề chỉ là nhãn/yêu cầu chung (vd: 'test', 'tóm tắt nội dung chính') hay chủ đề cụ thể."""
    clean = (focus_prompt or "").strip().lower()
    if not clean:
        return True
    if clean in _GENERIC_FOCUS_TERMS:
        return True
    if re.match(
        r"^(?:test|quiz|đề|de|bài|bai|kiểm tra|kiem tra|ôn tập|on tap|trắc nghiệm|trac nghiem)\s*#?\d*$",
        clean,
    ):
        return True
    if re.match(
        r"^(?:hãy\s+|xin\s+|vui\s+lòng\s+|giúp\s+mình\s+)?(?:tóm\s*tắt|tom\s*tat|tổng\s*hợp|tong\s*hop|tổng\s*quan|tong\s*quan|nội\s*dung\s*chính|noi\s*dung\s*chinh|ý\s*chính|y\s*chinh|khái\s*quát|khai\s*quat|summarize|summary)(?:\s+(?:nội\s*dung|noi\s*dung|chính|chinh|cốt\s*lõi|cot\s*loi|của|cua|trong|tài\s*liệu|tai\s*lieu|file|tệp|bài|bai|học|hoc|này|nay|đó|do|toàn\s*bộ|toan\s*bo|chi\s*tiết|chi\s*tiet|ngắn\s*gọn|ngan\s*gon))*[\.\!\?]*$",
        clean,
    ):
        return True
    return False


def _is_low_value_header_chunk(text: str) -> bool:
    """Phát hiện các chunk chỉ chứa tiêu đề cột lặp lại hoặc mục lục số lượng dòng trong bảng Excel."""
    clean = (text or "").strip()
    if not clean:
        return True
    lower = clean.lower()
    if lower.count("stt | kanji | hiragana | meaning") >= 3:
        non_header = re.sub(r"(?i)stt\s*\|\s*kanji\s*\|\s*hiragana\s*\|\s*meaning\s*\|?", "", clean).strip()
        if len(non_header) < 40:
            return True
    return False


def _get_document_context_items(
    workspace_id: str,
    document_id: Optional[str] = None,
    document_ids: Optional[List[str]] = None,
    max_chunks: int = 12,
    max_chars: int = 6000,
    focus_prompt: Optional[str] = None,
    numbered_sources: bool = False,
) -> tuple[str, List[Dict[str, Any]]]:
    """
    Trích xuất ngữ cảnh tài liệu kèm metadata nguồn (document_id, page_number, chunk_index, snippet)
    để phục vụ sinh nội dung học tập và đối chiếu Citation.
    """
    source_refs: List[Dict[str, Any]] = []
    parts: List[str] = []
    seen_chunks: set[tuple[Optional[str], Optional[int]]] = set()
    total_len = 0

    def _append_chunk(
        c_text: str,
        doc_id: Optional[str],
        doc_name: str,
        page_num: int,
        chunk_idx: Optional[int],
    ) -> bool:
        nonlocal total_len
        clean_text = (c_text or "").strip()
        if not clean_text or _is_low_value_header_chunk(clean_text):
            return True
        key = (doc_id, chunk_idx)
        if chunk_idx is not None and key in seen_chunks:
            return True
        seen_chunks.add(key)

        ref_idx = len(source_refs) + 1
        prefix = (
            f"[Nguồn {ref_idx} · {doc_name} - Trang {page_num}]"
            if numbered_sources
            else f"[{doc_name} - Trang {page_num}]"
        )
        part = f"{prefix}:\n{clean_text}"
        remaining = max_chars - total_len
        if remaining <= 0:
            return False
        if len(part) > remaining:
            part = part[:remaining]
            total_len = max_chars
        else:
            total_len += len(part)

        parts.append(part)
        source_refs.append(
            {
                "ref_index": ref_idx,
                "documentId": doc_id,
                "documentName": doc_name,
                "pageNumber": page_num,
                "chunkIndex": chunk_idx,
                "snippet": clean_text[:280].strip(),
                "_search_text": clean_text.lower(),
                "_raw_text": clean_text,
            }
        )
        return total_len < max_chars and len(source_refs) < max_chunks

    # 1. Nếu có yêu cầu trọng tâm thực sự, ưu tiên Positional (đầu/cuối) hoặc FTS5 (BM25 < 5ms) để tránh trễ CPU
    semantic_focus = (
        focus_prompt.strip()
        if focus_prompt and not _is_generic_focus_prompt(focus_prompt)
        else None
    )
    if semantic_focus:
        try:
            from app.services.retrieval_service import (
                detect_positional_intent,
                search_positional_chunks,
            )

            pos_intent = detect_positional_intent(semantic_focus)
            if pos_intent:
                pos_type, letter_filter = pos_intent
                pos_chunks = search_positional_chunks(
                    workspace_id=workspace_id,
                    position=pos_type,
                    letter_filter=letter_filter,
                    max_chunks=min(max_chunks, 6),
                    document_id=document_id,
                    document_ids=document_ids,
                )
                for r in pos_chunks:
                    ok = _append_chunk(
                        str(r.get("content") or ""),
                        r.get("document_id"),
                        str(r.get("document_name") or "Tài liệu"),
                        int(r.get("page_number") or 1),
                        r.get("chunk_index"),
                    )
                    if not ok:
                        break
                if source_refs:
                    return "\n\n".join(parts), source_refs

            tokens = [
                t
                for t in re.findall(r"[\w]{2,}", semantic_focus, flags=re.UNICODE)
                if t.lower() not in {"tóm", "tắt", "nội", "dung", "tài", "liệu", "trong", "của", "các", "những"}
            ]
            if tokens:
                fts_query = " OR ".join(f'"{t}"' for t in tokens[:8])
                conn_fts = get_db_connection()
                try:
                    cur_fts = conn_fts.cursor()
                    resolved_fts_ids = _resolve_document_ids(cur_fts, workspace_id, document_id, document_ids)
                    if resolved_fts_ids:
                        placeholders = ",".join("?" for _ in resolved_fts_ids)
                        fts_rows = cur_fts.execute(
                            f"""
                            SELECT c.content, c.document_id, d.file_name, c.page_number, c.chunk_index
                            FROM chunks_fts f
                            JOIN document_chunks c ON c.id = f.chunk_id
                            JOIN documents d ON d.id = c.document_id
                            WHERE f.workspace_id = ?
                              AND c.document_id IN ({placeholders})
                              AND chunks_fts MATCH ?
                            ORDER BY bm25(chunks_fts)
                            LIMIT ?
                            """,
                            (workspace_id, *resolved_fts_ids, fts_query, max_chunks),
                        ).fetchall()
                        for row in fts_rows:
                            ok = _append_chunk(
                                str(row["content"] or ""),
                                row["document_id"],
                                str(row["file_name"] or "Tài liệu"),
                                int(row["page_number"] or 1),
                                row["chunk_index"],
                            )
                            if not ok:
                                break
                finally:
                    conn_fts.close()

            if len(source_refs) >= min(5, max_chunks) or total_len >= int(max_chars * 0.65):
                return "\n\n".join(parts), source_refs
        except Exception as exc:
            logger.debug("Truy vấn nhanh FTS5 không khớp, bổ sung bằng spanning sampling: %s", exc)

    # 2. Spanning Sampling: Lấy mẫu trải đều qua toàn bộ tài liệu trong phạm vi đã chọn
    conn = get_db_connection()
    try:
        cursor = conn.cursor()
        resolved_ids = _resolve_document_ids(cursor, workspace_id, document_id, document_ids)
        if not resolved_ids:
            return "\n\n".join(parts), source_refs

        per_doc = max(1, max_chunks // len(resolved_ids))

        for doc_id in resolved_ids:
            if total_len >= max_chars or len(source_refs) >= max_chunks:
                break

            total_row = cursor.execute(
                "SELECT COUNT(*) FROM document_chunks WHERE workspace_id = ? AND document_id = ?",
                (workspace_id, doc_id),
            ).fetchone()
            total_doc_chunks = total_row[0] if total_row else 0
            if total_doc_chunks == 0:
                continue

            fetch_target = min(total_doc_chunks, per_doc + 2)
            if total_doc_chunks <= fetch_target:
                rows = cursor.execute(
                    """
                    SELECT c.content, c.document_id, d.file_name, c.page_number, c.chunk_index
                    FROM document_chunks c
                    JOIN documents d ON d.id = c.document_id
                    WHERE c.workspace_id = ? AND c.document_id = ?
                    ORDER BY c.chunk_index ASC
                    """,
                    (workspace_id, doc_id),
                ).fetchall()
            else:
                step = (total_doc_chunks - 1) / max(1, fetch_target - 1)
                sampled_indices = sorted(list({round(i * step) for i in range(fetch_target)}))
                placeholders = ",".join("?" for _ in sampled_indices)
                rows = cursor.execute(
                    f"""
                    SELECT c.content, c.document_id, d.file_name, c.page_number, c.chunk_index
                    FROM document_chunks c
                    JOIN documents d ON d.id = c.document_id
                    WHERE c.workspace_id = ? AND c.document_id = ? AND c.chunk_index IN ({placeholders})
                    ORDER BY c.chunk_index ASC
                    """,
                    (workspace_id, doc_id, *sampled_indices),
                ).fetchall()

            for row in rows:
                ok = _append_chunk(
                    str(row["content"] or ""),
                    row["document_id"],
                    str(row["file_name"] or "Tài liệu"),
                    int(row["page_number"] or 1),
                    row["chunk_index"],
                )
                if not ok:
                    break

        return "\n\n".join(parts), source_refs
    finally:
        conn.close()


def _get_document_context(
    workspace_id: str,
    document_id: Optional[str] = None,
    document_ids: Optional[List[str]] = None,
    max_chunks: int = 12,
    max_chars: int = 6000,
    focus_prompt: Optional[str] = None,
) -> str:
    """
    Trích xuất nội dung văn bản thực từ các chunk của tài liệu trong database.
    """
    text, _ = _get_document_context_items(
        workspace_id=workspace_id,
        document_id=document_id,
        document_ids=document_ids,
        max_chunks=max_chunks,
        max_chars=max_chars,
        focus_prompt=focus_prompt,
        numbered_sources=False,
    )
    return text
