"""Lọc chunk liên quan, mở rộng ghép ngữ cảnh lân cận, tra cứu exact term, kiểm tra fast-path FTS và smart rerank."""
import logging
import math
import re
import time
import unicodedata
from typing import Any, Dict, List, Optional, Tuple

from app.config import RERANK_MAX_CANDIDATES
from app.database import get_db_connection
from app.observability import record_stage_latency
from app.services.hardware_profile_service import get_active_profile_config
from app.services.retrieval.common import _get_rerank_documents
from app.services.retrieval.intent_lookup import _contains_cjk

logger = logging.getLogger(__name__)

def filter_relevant_chunks(
    query: str,
    chunks: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """
    Lọc bỏ các chunk hoàn toàn lạc đề khi tài liệu không chứa thông tin về câu hỏi.
    Ngăn chặn triệt để hiện tượng AI hallucination và sinh trích dẫn giả.
    """
    if not chunks:
        return []

    def _fold_ascii(s: str) -> str:
        s2 = (s or "").replace("đ", "d").replace("Đ", "D")
        return "".join(ch for ch in unicodedata.normalize("NFKD", s2) if not unicodedata.combining(ch)).lower()

    stopwords = {
        "la", "gi", "nhung", "cac", "cho", "toi", "nhu", "nao", "trong", "cua", "voi", "duoc", "co", "lam",
        "the", "sao", "o", "dau", "khi", "bao", "nhieu", "hay", "giai", "thich", "neu", "hoi", "ve",
        "can", "muon", "biet", "va", "hoac", "da", "dang", "se", "mot", "hai", "ba", "bon", "nam",
        "ban", "minh", "nguoi", "dung", "file", "tep", "xem", "chang", "tai", "lieu",
        "noi", "van", "thong", "tin", "sach", "giao", "trinh", "doan", "trang",
    }
    clean_q_raw = re.sub(r"[^\w\s]", " ", query.lower(), flags=re.UNICODE)
    substantive_tokens: List[tuple[str, str]] = []
    for w in clean_q_raw.split():
        wf = _fold_ascii(w)
        if (len(w) >= 2 or _contains_cjk(w)) and wf not in stopwords:
            substantive_tokens.append((w, wf))

    # Nếu câu hỏi không có từ khóa nội dung đặc thù, giữ nguyên
    if not substantive_tokens:
        return chunks

    # Các từ khóa chuyên biệt / danh từ riêng có độ dài >= 5 ký tự (vd: bitcoin, windows, hybrid, fermat...)
    long_specific_tokens = [(w, wf) for w, wf in substantive_tokens if len(w) >= 5]

    def _tok_in_text(tok: str, tok_f: str, text_low: str, text_folded: str) -> bool:
        if _contains_cjk(tok):
            return tok in text_low
        return bool(re.search(rf"\b{re.escape(tok_f)}\b", text_folded))

    filtered = []
    for c in chunks:
        if c.get("_exact_match"):
            filtered.append(c)
            continue
        c_text = (c.get("content", "") + " " + c.get("document_name", "")).lower()
        c_folded = _fold_ascii(c_text)
        score = c.get("rerank_score")
        dense_score = c.get("dense_score")

        has_specific_match = (
            any(_tok_in_text(w, wf, c_text, c_folded) for w, wf in long_specific_tokens)
            if long_specific_tokens
            else True
        )
        matched_tokens = sum(1 for w, wf in substantive_tokens if _tok_in_text(w, wf, c_text, c_folded))

        is_semantic_match = (score is not None and score > -0.45) or (
            score is None and dense_score is not None and float(dense_score) >= 0.48
        )
        is_keyword_match = has_specific_match and (matched_tokens >= (2 if len(substantive_tokens) >= 4 else 1))

        if is_keyword_match or is_semantic_match:
            filtered.append(c)

    return filtered


def expand_and_stitch_chunks(
    chunks: List[Dict[str, Any]],
    max_total_chunks: int = 6,
    max_total_chars: int = 4800,
) -> List[Dict[str, Any]]:
    """
    Mở rộng và ghép nối 2 chiều có điều kiện các chunk liền kề (c_idx - 1 và c_idx + 1) của cùng tài liệu.
    Giúp giữ trọn câu điều kiện/tiêu đề dẫn ngay phía trên cũng như phần bước/danh sách phía dưới
    trong giới hạn ngân sách ký tự cho GPU/CPU cục bộ.
    """
    if not chunks:
        return []

    conn = get_db_connection()
    try:
        cursor = conn.cursor()
        needed_keys = set()
        for c in chunks:
            doc_id = c.get("document_id")
            c_idx = c.get("chunk_index")
            if doc_id and c_idx is not None:
                needed_keys.add((doc_id, c_idx))
                if int(c_idx) > 0:
                    needed_keys.add((doc_id, int(c_idx) - 1))
                needed_keys.add((doc_id, int(c_idx) + 1))

        doc_idx_groups: Dict[str, List[int]] = {}
        for doc_id, idx_val in needed_keys:
            doc_idx_groups.setdefault(doc_id, []).append(int(idx_val))
        if not doc_idx_groups:
            return chunks

        where_clauses = []
        sql_params: List[Any] = []
        for doc_id, idxs in doc_idx_groups.items():
            uniq_idxs = sorted(set(idxs))
            in_ph = ",".join("?" for _ in uniq_idxs)
            where_clauses.append(f"(c.document_id = ? AND c.chunk_index IN ({in_ph}))")
            sql_params.append(doc_id)
            sql_params.extend(uniq_idxs)

        cursor.execute(
            f"""
            SELECT c.id AS chunk_id, c.document_id, c.workspace_id, c.content,
                   c.page_number, c.chunk_index, d.file_name AS document_name,
                   COALESCE(d.version_number, 1) AS version_number,
                   d.effective_date
            FROM document_chunks c
            JOIN documents d ON d.id = c.document_id
            WHERE {" OR ".join(where_clauses)}
            ORDER BY c.document_id, c.chunk_index ASC
            """,
            tuple(sql_params),
        )

        all_doc_chunks = cursor.fetchall()
        doc_chunk_map: Dict[str, Dict[int, Dict[str, Any]]] = {}
        for r in all_doc_chunks:
            d = dict(r)
            doc_chunk_map.setdefault(d["document_id"], {})[d["chunk_index"]] = d

        stitched: List[Dict[str, Any]] = []
        visited = set()
        accumulated_chars = 0

        for c in chunks:
            doc_id = c.get("document_id")
            c_idx = c.get("chunk_index")
            if not doc_id or c_idx is None:
                stitched.append(c)
                accumulated_chars += len(c.get("content", ""))
                continue

            if (doc_id, c_idx) in visited:
                continue

            merged_content = c.get("content", "")
            start_page = c.get("page_number")
            end_page = c.get("page_number")
            visited.add((doc_id, c_idx))

            content_stripped = merged_content.strip()
            is_tabular_chunk = content_stripped.count("|") >= 4

            # 1. Ghép ngược chunk liền trước (c_idx - 1) nếu chunk hiện tại bắt đầu lửng hoặc nối sau tiêu đề/dấu ':'
            prev_c = doc_chunk_map.get(doc_id, {}).get(int(c_idx) - 1) if int(c_idx) > 0 else None
            if (
                prev_c
                and (doc_id, int(c_idx) - 1) not in visited
                and (accumulated_chars + len(merged_content) + len(prev_c.get("content", ""))) <= max_total_chars
            ):
                prev_text = prev_c.get("content", "").strip()
                prev_is_tabular = prev_text.count("|") >= 4
                should_prepend = False
                if is_tabular_chunk and prev_is_tabular:
                    should_prepend = True
                elif not is_tabular_chunk and prev_text:
                    # Chỉ ghép ngược khi chunk trước kết thúc bằng dấu ':' hoặc '-' (dẫn vào danh sách)
                    # hoặc chunk hiện tại bắt đầu bằng chữ thường (câu bị cắt giữa chừng)
                    if prev_text.endswith((":", "-")):
                        should_prepend = True
                    elif content_stripped and content_stripped[0].islower():
                        should_prepend = True
                if should_prepend:
                    visited.add((doc_id, int(c_idx) - 1))
                    merged_content = prev_text + "\n\n" + merged_content
                    if prev_c.get("page_number") is not None:
                        start_page = (
                            min(start_page, prev_c["page_number"])
                            if start_page is not None
                            else prev_c["page_number"]
                        )

            # 2. Ghép xuôi chunk liền sau (c_idx + 1) nếu có lý do liên tục
            next_c = doc_chunk_map.get(doc_id, {}).get(int(c_idx) + 1)
            should_stitch = False
            content_stripped = merged_content.strip()
            if next_c and (doc_id, int(c_idx) + 1) not in visited and (
                accumulated_chars + len(merged_content) + len(next_c.get("content", ""))
            ) <= max_total_chars:
                next_stripped = next_c.get("content", "").strip()
                # Đang liệt kê bước thực hành (Bước, Step)
                if re.search(r'\b(?:bước|step)\s*\d+', content_stripped, re.IGNORECASE):
                    should_stitch = True
                # Chunk tiếp theo bắt đầu bằng Bước hoặc chữ thường (câu bị cắt giữa chừng)
                elif next_stripped.startswith(("Bước", "Step")) or (next_stripped and next_stripped[0].islower()):
                    should_stitch = True
                # Đoạn hiện tại kết thúc bằng dấu ':' (dẫn sang danh sách ở chunk sau)
                elif not is_tabular_chunk and content_stripped.endswith(":"):
                    should_stitch = True

            if should_stitch and next_c:
                visited.add((doc_id, int(c_idx) + 1))
                merged_content += "\n\n" + next_c.get("content", "")
                if next_c.get("page_number") is not None:
                    end_page = next_c["page_number"]

            if start_page is not None:
                page_label = f"Trang {start_page}" if start_page == end_page else f"Trang {start_page} - {end_page}"
            else:
                page_label = ""

            item = dict(c)
            item["content"] = merged_content
            item["page_label"] = page_label
            stitched.append(item)
            accumulated_chars += len(merged_content)

            if len(stitched) >= max_total_chunks or accumulated_chars >= max_total_chars:
                break

        return stitched
    finally:
        conn.close()


def _find_exact_term_chunks(
    cursor: Any,
    workspace_id: str,
    document_filter: str,
    document_params: tuple,
    terms: List[str],
    limit: int = 6,
) -> List[Dict[str, Any]]:
    """Tìm trực tiếp các chunk chứa chính xác từ khóa CJK hoặc cụm từ trích dẫn."""
    if not terms:
        return []
    like_clauses = []
    like_params: List[Any] = []
    for term in terms[:6]:
        escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        like_clauses.append("c.content LIKE ? ESCAPE '\\'")
        like_params.append(f"%{escaped}%")

    cursor.execute(
        f"""
        SELECT c.id AS chunk_id, c.document_id, c.workspace_id, c.content,
               c.page_number, c.chunk_index, d.file_name AS document_name,
               COALESCE(d.version_number, 1) AS version_number,
               d.effective_date
        FROM document_chunks c
        JOIN documents d ON d.id = c.document_id
        WHERE c.workspace_id = ?{document_filter}
          AND ({' OR '.join(like_clauses)})
        ORDER BY d.created_at DESC, c.page_number ASC, c.chunk_index ASC
        LIMIT ?
        """,
        (workspace_id, *document_params, *like_params, max(limit * 4, 24)),
    )
    rows = [dict(r) for r in cursor.fetchall()]
    if not rows:
        return []

    boundary_pats = [
        re.compile(
            rf"(?:^|[\s|｜/・,.;:()\[\]「」『』\"']){re.escape(t)}(?:$|[\s|｜/・,.;:()\[\]「」『』\"'])",
            re.IGNORECASE,
        )
        for t in terms[:6]
    ]
    scored: List[Tuple[Tuple[int, int, int], Dict[str, Any]]] = []
    for r in rows:
        txt = r.get("content", "")
        standalone_hits = sum(1 for pat in boundary_pats if pat.search(txt))
        substring_hits = sum(1 for t in terms[:6] if t.lower() in txt.lower())
        r["_exact_match"] = True
        scored.append(((standalone_hits, substring_hits, -int(r.get("chunk_index", 0))), r))

    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [pair[1] for pair in scored[:limit]]


def _fts_hit_is_sufficient_for_eco(
    sparse: List[Dict[str, Any]],
    tokens: List[str],
    top_k: int,
) -> bool:
    """Trong chế độ Eco, chỉ bỏ qua Dense BGE-M3 khi FTS5 đã tìm thấy kết quả đủ tin cậy."""
    if not sparse:
        return False
    if len(sparse) >= min(top_k, 2):
        return True
    top_text = str(sparse[0].get("content", "")).lower()
    meaningful = [t.lower() for t in tokens if len(t) >= 2 or _contains_cjk(t)]
    if not meaningful:
        return True
    matched = sum(1 for tok in meaningful if tok in top_text)
    return matched >= min(len(meaningful), 2)


_TOC_DOT_LEADER_RE = re.compile(r"\.{5,}\s*\d+")

_RETRIEVAL_STOPWORDS = {
    "dựa", "vào", "theo", "trong", "của", "từ", "cho", "với", "và", "hoặc", "hay",
    "là", "gì", "nào", "này", "đó", "kia", "những", "các", "một", "hai", "ba",
    "hãy", "vui", "lòng", "giúp", "tôi", "bạn", "mình", "em", "anh", "chị",
    "tài", "liệu", "file", "tệp", "văn", "bản", "sách", "sau", "rồi", "để", "mà",
    "xem", "nó", "có", "không", "được", "bị", "bằng", "lớn", "nhỏ", "hơn", "kém",
    "bao", "nhiêu", "lần", "lượt", "lúc", "khi", "nếu", "thì", "nhưng", "vì", "nên",
    "tính", "toán", "so", "sánh", "giải", "chi", "tiết", "bài", "mới", "áp", "dụng", "đúng",
    "dua", "vao", "trong", "cua", "cho", "voi", "va", "hoac", "la", "gi", "nao", "nay",
    "nhung", "cac", "mot", "hay", "tai", "lieu", "tep", "sau", "de", "xem", "co", "khong",
    "duoc", "bang", "lon", "nho", "hon", "bao", "nhieu", "lan", "luot", "neu", "thi",
    "tinh", "so", "sanh", "giai", "chi", "tiet", "bai", "moi", "ap", "dung", "dung",
}


def _is_toc_chunk(text: str) -> bool:
    """Nhận diện đoạn Mục lục nhiều dòng chấm dẫn '...... 14' để tránh lấn át trang nội dung."""
    txt = text or ""
    if len(_TOC_DOT_LEADER_RE.findall(txt)) >= 3:
        return True
    head = txt[:160].upper()
    return ("MỤC LỤC" in head or "MỤC\xa0LỤC" in head) and txt.count("...") >= 2


def _extract_content_phrases(query: str) -> List[str]:
    """Tạo các cụm từ 2-3 chữ có nghĩa (bỏ từ nối) để cộng điểm khớp cụm chuyên ngành."""
    raw_words = [
        w.lower()
        for w in re.sub(r"[^\w\s]", " ", query or "", flags=re.UNICODE).split()
        if len(w) >= 2 and w.lower() not in _RETRIEVAL_STOPWORDS and not w.isdigit()
    ]
    phrases: List[str] = []
    seen = set()
    for n in (3, 2):
        for i in range(len(raw_words) - n + 1):
            ph = " ".join(raw_words[i : i + n])
            if ph not in seen:
                seen.add(ph)
                phrases.append(ph)
    return phrases[:14]


def _fts_hit_is_high_confidence_fast_path(
    sparse: List[Dict[str, Any]],
    tokens: List[str],
) -> bool:
    """
    Kiểm tra xem kết quả đầu của FTS5 BM25 đã khớp hầu hết (>=75%) từ khóa câu hỏi hay chưa.
    Dùng để bỏ qua Cross-Encoder Reranker trên CPU (và bỏ qua nạp lạnh BGE-M3 khi đang tiết kiệm RAM),
    rút thời gian truy xuất xuống < 15ms.
    """
    if not sparse:
        return False
    top_raw = str(sparse[0].get("content", ""))
    if _is_toc_chunk(top_raw):
        return False
    meaningful = [t.lower() for t in tokens if len(t) >= 2 or t.isdigit() or _contains_cjk(t)]
    if not meaningful:
        return False
    top_text = top_raw.lower()
    matched = sum(1 for tok in meaningful if tok in top_text)
    required = max(1, int(math.ceil(len(meaningful) * 0.75)))
    return matched >= required


def _smart_rerank(
    query: str,
    docs: List[Dict[str, Any]],
    limit: int,
    profile: Dict[str, Any],
    max_candidates: Optional[int] = None,
    single_doc_scope: bool = False,
) -> List[Dict[str, Any]]:
    """Bỏ qua Cross-Encoder trên CPU khi không cần thiết hoặc khi top kết quả đã khớp rõ ràng để tăng tốc rõ rệt."""
    if not docs or limit <= 0:
        return []
    if not profile.get("rerank_enabled", True):
        return docs[:limit]
    if len(docs) <= 2 or (single_doc_scope and len(docs) <= limit):
        return docs[:limit]

    # Fast-path: bỏ qua Cross-Encoder CPU nếu kết quả đã khớp exact/heading, không đủ ứng viên thừa để lọc,
    # hoặc top-1 dẫn trước top-2 rõ rệt (tránh tốn 2-5s & 1.3GB ONNX trên máy yếu).
    q_tokens = [
        t for t in re.sub(r"[^\w\s]", " ", query or "", flags=re.UNICODE).split()
        if len(t) >= 2 or t.isdigit() or _contains_cjk(t)
    ]
    rrf_lead = float(docs[0].get("rrf_score", 0.0)) - float(docs[min(len(docs) - 1, 1)].get("rrf_score", 0.0))
    if (
        len(docs) <= limit
        or docs[0].get("_exact_match")
        or docs[0].get("_heading_match")
        or rrf_lead >= 0.025
        or _fts_hit_is_high_confidence_fast_path(docs[:1], q_tokens)
    ):
        return docs[:limit]

    profile_cap = int(profile.get("rerank_max_candidates") or RERANK_MAX_CANDIDATES)
    cap = min(max_candidates or RERANK_MAX_CANDIDATES, profile_cap)
    t0 = time.perf_counter()
    try:
        return _get_rerank_documents()(query, docs, limit, max_candidates=cap)
    finally:
        record_stage_latency("rerank_ms", (time.perf_counter() - t0) * 1000.0)
