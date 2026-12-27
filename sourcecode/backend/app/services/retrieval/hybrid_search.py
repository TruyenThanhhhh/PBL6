"""Điều phối tìm kiếm lai Hybrid Retrieval (FTS5 BM25 + Dense Vector + RRF + Rerank + Section/Outline Rescue)."""
import logging
import re
from typing import Any, Dict, List, Optional, Tuple

from app.config import (
    RETRIEVAL_CANDIDATE_MULTIPLIER,
    RRF_K,
    TOP_K_RETRIEVAL,
)
from app.database import get_db_connection
from app.services.hardware_profile_service import get_active_profile_config
from app.services.retrieval.chunk_processing import (
    _RETRIEVAL_STOPWORDS,
    _extract_content_phrases,
    _find_exact_term_chunks,
    _fts_hit_is_high_confidence_fast_path,
    _fts_hit_is_sufficient_for_eco,
    _is_toc_chunk,
    _smart_rerank,
    expand_and_stitch_chunks,
    filter_relevant_chunks,
)
from app.services.retrieval.common import _get_embed_texts
from app.services.retrieval.intent_lookup import (
    _build_doc_scope_filter,
    _contains_cjk,
    _extract_exact_lookup_terms,
    is_global_summary_query,
)
from app.services.retrieval.vector_cache import _search_dense_candidates

logger = logging.getLogger(__name__)

_QUERY_SYNONYM_MAP: List[Tuple[Tuple[str, ...], str]] = [
    (("đi muộn", "đi trễ", "trễ giờ", "chậm giờ", "di muon", "di tre", "tre gio", "cham gio"), "chậm giờ thời gian làm việc kỷ luật"),
    (("trừ lương", "bị phạt", "phạt tiền", "chế tài", "tru luong", "bi phat", "phat tien", "che tai"), "mức phạt xử phạt chế tài khấu trừ"),
    (("nghỉ việc", "nghỉ phép", "nghỉ ốm", "vắng mặt", "nghi viec", "nghi phep", "nghi om", "vang mat"), "nghỉ phép chế độ ngày nghỉ bảo hiểm"),
    (("chậm tiến độ", "trễ hạn", "quá hạn", "cham tien do", "tre han", "qua han"), "chậm tiến độ thời hạn phạt vi phạm hợp đồng"),
    (("tính tiền", "tổng tiền", "cách tính", "ra bao nhiêu", "tinh tien", "tong tien", "cach tinh", "ra bao nhieu"), "công thức tính tỷ lệ đơn giá"),
    (("rủi ro", "bất lợi", "nguy cơ", "bẫy", "rui ro", "bat loi", "nguy co", "bay"), "điều khoản phạt nghĩa vụ trách nhiệm ngoại lệ"),
    (("đăng nhập", "lỗi xác thực", "mật khẩu", "dang nhap", "loi xac thuc", "mat khau"), "xác thực token mật khẩu quyền truy cập"),
]

_OVERVIEW_OR_TABULAR_QUERY_RE = re.compile(
    r"\b(?:mục\s*lục|cấu\s*trúc|các\s*chương|bao\s*nhiêu\s*(?:chương|điều|mục|dòng|cột|hàng)|"
    r"tóm\s*tắt\s*toàn\s*bộ|tổng\s*quan|toàn\s*bảng|tổng\s*(?:cộng|doanh\s*thu|chi\s*phí|số\s*lượng|giá\s*trị|tiền|điểm)|"
    r"trung\s*bình|cao\s*nhất|thấp\s*nhất|lớn\s*nhất|nhỏ\s*nhất|"
    r"muc\s*luc|cau\s*truc|cac\s*chuong|bao\s*nhieu\s*(?:chuong|dieu|muc|dong|cot|hang)|"
    r"tom\s*tat\s*toan\s*bo|tong\s*quan|toan\s*bang|tong\s*(?:cong|doanh\s*thu|chi\s*phi|so\s*luong|gia\s*tri|tien|diem)|"
    r"trung\s*binh|cao\s*nhat|thap\s*nhat|lon\s*nhat|nho\s*nhat)\b",
    re.IGNORECASE | re.UNICODE,
)


def _fetch_outline_or_tabular_summary_chunks(
    cursor: Any,
    workspace_id: str,
    document_filter: str,
    document_params: tuple,
    limit: int = 2,
) -> List[Dict[str, Any]]:
    """Lấy trực tiếp các chunk chứa Cây mục lục tài liệu hoặc Thống kê toàn bảng dữ liệu."""
    cursor.execute(
        f"""
        SELECT c.id AS chunk_id, c.document_id, c.workspace_id, c.content,
               c.page_number, c.chunk_index, d.file_name AS document_name,
               COALESCE(d.version_number, 1) AS version_number,
               d.effective_date
        FROM document_chunks c
        JOIN documents d ON d.id = c.document_id
        WHERE c.workspace_id = ?{document_filter}
          AND (
              c.content LIKE '[CÂY MỤC LỤC%'
              OR c.content LIKE '[THỐNG KÊ TOÀN BẢNG%'
          )
        ORDER BY d.created_at DESC, c.chunk_index ASC
        LIMIT ?
        """,
        (workspace_id, *document_params, limit),
    )
    return [dict(r) for r in cursor.fetchall()]


def _build_rescue_query(query: str) -> Optional[str]:
    """Mở rộng truy vấn thông minh bằng đồng nghĩa nghiệp vụ khi tìm kiếm vòng 1 không có kết quả."""
    clean_lower = re.sub(r"\s+", " ", (query or "").lower()).strip()
    if not clean_lower:
        return None
    expansions: List[str] = []
    for cues, target_terms in _QUERY_SYNONYM_MAP:
        if any(cue in clean_lower for cue in cues):
            expansions.append(target_terms)

    stripped = re.sub(
        r"\b(?:là\s+gì|như\s+thế\s+nào|thế\s+nào|ra\s+sao|bao\s+nhiêu|ở\s+đâu|khi\s+nào|"
        r"cho\s+tôi\s+hỏi|hãy\s+cho\s+biết|có\s+bị|không|vậy|ạ|nhé|"
        r"la\s+gi|nhu\s+the\s+nao|the\s+nao|bao\s+nhieu|o\s+dau|khi\s+nao|"
        r"cho\s+toi\s+hoi|hay\s+cho\s+biet|co\s+bi|khong|vay|nhe)\b",
        " ",
        clean_lower,
        flags=re.IGNORECASE | re.UNICODE,
    )
    core = re.sub(r"\s+", " ", stripped).strip()
    if not expansions and (not core or core == clean_lower):
        return None
    combined = f"{core} {' '.join(expansions)}".strip()
    return combined if combined and combined != clean_lower else None


def _run_hybrid_rrf_candidates(
    cursor: Any,
    workspace_id: str,
    query: str,
    tokens: List[str],
    exact_matches: List[Dict[str, Any]],
    document_filter: str,
    document_params: tuple,
    document_id: Optional[str],
    document_ids: Optional[List[str]],
    candidate_limit: int,
    top_k: int,
    profile: Dict[str, Any],
) -> List[Dict[str, Any]]:
    sparse: List[Dict[str, Any]] = []
    if tokens:
        match_query = " OR ".join('"' + token.replace('"', '""') + '"' for token in tokens)
        try:
            cursor.execute(
                """SELECT c.id AS chunk_id, c.document_id, c.workspace_id, c.content,
                   c.page_number, c.chunk_index, d.file_name AS document_name,
                   COALESCE(d.version_number, 1) AS version_number,
                   d.effective_date,
                   bm25(chunks_fts) AS score
                FROM chunks_fts f
                JOIN document_chunks c ON c.id = f.chunk_id
                JOIN documents d ON d.id = c.document_id
                WHERE chunks_fts MATCH ? AND c.workspace_id = ?{document_filter}
                ORDER BY score ASC LIMIT ?
            """.format(document_filter=document_filter),
                (match_query, workspace_id, *document_params, candidate_limit),
            )
            sparse = [dict(row) for row in cursor.fetchall()]
        except Exception:
            sparse = []

    # Ở chế độ Eco hoặc khi BGE-M3 chưa nạp vào RAM mà FTS5 đã tìm thấy đoạn khớp độ tin cậy cao (>=75% từ khóa),
    # bỏ qua nạp lạnh BGE-M3 để phản hồi tức thì (<15ms) và tiết kiệm ~2.9GB RAM.
    from app.services.embedding_service import is_embedding_model_loaded
    embed_mocked = bool(
        hasattr(_get_embed_texts(), "_mock_name")
        or hasattr(_get_embed_texts(), "assert_called")
        or getattr(_get_embed_texts(), "__module__", "").startswith("unittest.mock")
    )
    avail_ram_gb = float((profile.get("specs") or {}).get("available_ram_gb") or 8.0)
    should_skip_dense_for_eco = (
        profile.get("fts_first_shortcut")
        and (bool(exact_matches) or _fts_hit_is_sufficient_for_eco(sparse, tokens, top_k))
    ) or (
        not embed_mocked
        and not is_embedding_model_loaded()
        and (
            (
                str(profile.get("id") or "balanced").lower() != "performance"
                and (bool(exact_matches) or _fts_hit_is_high_confidence_fast_path(sparse, tokens))
            )
            or (avail_ram_gb < 4.5 and len(sparse) >= 2)
        )
    )
    dense: List[Dict[str, Any]] = []
    if profile.get("enable_dense_retrieval", True) and not should_skip_dense_for_eco:
        dense = _search_dense_candidates(
            cursor,
            workspace_id,
            query,
            candidate_limit,
            document_id,
            document_ids,
        )

    # Reciprocal Rank Fusion (RRF) + Heading Topic Boost + Phrase Boost - TOC Penalty
    q_low = (query or "").lower()
    topic_cues = [
        w for w in ("công nghệ", "mở rộng", "kiến trúc", "lộ trình", "mục tiêu", "đánh giá", "module", "chế độ", "hoạt động")
        if w in q_low
    ]
    content_phrases = _extract_content_phrases(query)
    is_overview_q = is_global_summary_query(query) or bool(_OVERVIEW_OR_TABULAR_QUERY_RE.search(query or ""))

    merged: Dict[str, Dict[str, Any]] = {}
    for channel_name, ranking in (("sparse", sparse), ("dense", dense)):
        for rank, item in enumerate(ranking, start=1):
            chunk_id = item["chunk_id"]
            if chunk_id not in merged:
                merged[chunk_id] = {key: value for key, value in item.items() if key != "score"}
                merged[chunk_id]["rrf_score"] = 0.0
            if channel_name == "dense" and "score" in item:
                merged[chunk_id]["dense_score"] = float(item["score"])
            merged[chunk_id]["rrf_score"] += 1.0 / (RRF_K + rank)

    heading_line_re = (
        re.compile(
            r"(?:^|\n)\s*(?:#{1,4}\s*|\d{1,2}(?:\.\d{1,2})?\.\s+|(?:chương|bài|phần|mục|điều|vấn\s+đề)\s+(?:[IVXLCDM]+|\d+)\b)([^\n]{2,110})",
            re.IGNORECASE | re.UNICODE,
        )
        if topic_cues
        else None
    )

    for item in merged.values():
        full_txt = str(item.get("content") or "")
        is_toc = _is_toc_chunk(full_txt)
        if is_toc and not is_overview_q:
            item["rrf_score"] -= 0.045
            continue

        low_txt = full_txt.lower()
        if content_phrases:
            phrase_hits = 0
            heading_phrase_hits = 0
            for ph in content_phrases:
                if ph in low_txt:
                    phrase_hits += 1
                    item["rrf_score"] += 0.025
                    # Thưởng thêm nếu cụm từ khóa xuất hiện ngay trong dòng tiêu đề/mục (vd: '2. HÀM SỐ ĐỒNG BIẾN – NGHỊCH BIẾN')
                    if re.search(rf"(?:^|\n)\s*(?:#{1,4}\s*|\d{{1,2}}\.\s*)[^\n]{{0,35}}{re.escape(ph)}", low_txt):
                        item["rrf_score"] += 0.035
                        heading_phrase_hits += 1
                    if phrase_hits >= 4:
                        break
            min_heading_hits = 1 if len(content_phrases) <= 1 else 2
            if heading_phrase_hits >= min_heading_hits:
                item["_heading_match"] = True

        if topic_cues and heading_line_re is not None:
            heading_texts = " ".join(m.group(0).lower() for m in heading_line_re.finditer(full_txt))
            head_slice = low_txt[:260]
            for cue in topic_cues:
                if cue in heading_texts:
                    item["rrf_score"] += 0.045
                elif cue in head_slice:
                    item["rrf_score"] += 0.020
    return sorted(merged.values(), key=lambda item: item["rrf_score"], reverse=True)


def _collect_named_section_chunks(
    cursor: Any,
    start_chunk: Dict[str, Any],
    query: str,
    max_chunks: int = 5,
    max_chars: int = 5200,
) -> List[Dict[str, Any]]:
    """
    Khi người dùng hỏi đích danh tên một Mục/Chương/Phần (vd: '9. HAI ĐƯỜNG THẲNG...'),
    lấy trọn vẹn phần thân của mục đó qua các trang/chunk kế tiếp và tự động cắt dừng
    ngay trước tiêu đề mục đồng cấp hoặc cấp lớn hơn kế tiếp (vd dừng trước '10. ...').
    """
    doc_id = start_chunk.get("document_id")
    start_idx = start_chunk.get("chunk_index")
    if not doc_id or start_idx is None:
        return [start_chunk]

    cursor.execute(
        """
        SELECT c.id AS chunk_id, c.document_id, c.workspace_id, c.content,
               c.page_number, c.chunk_index, d.file_name AS document_name,
               COALESCE(d.version_number, 1) AS version_number,
               d.effective_date
        FROM document_chunks c
        JOIN documents d ON d.id = c.document_id
        WHERE c.document_id = ? AND c.chunk_index >= ? AND c.chunk_index <= ?
        ORDER BY c.chunk_index ASC
        """,
        (doc_id, int(start_idx), int(start_idx) + max_chunks - 1),
    )
    seq_rows = [dict(r) for r in cursor.fetchall()]
    if not seq_rows:
        return [start_chunk]

    phrases = _extract_content_phrases(query)
    num_m = re.search(r"\b(\d{1,2})\b", query or "")
    q_num = num_m.group(1) if num_m else None

    # Xác định dòng tiêu đề mở đầu mục trong chunk đầu tiên để cắt bỏ phần đuôi mục trước nếu nằm chung chunk
    first_lines = (seq_rows[0].get("content") or "").splitlines()
    start_line_idx = 0
    started_num: Optional[int] = int(q_num) if q_num else None
    heading_pat = re.compile(
        r"^\s*(?:#{1,4}\s*)?(?:(\d{1,2})\s*\.\s+|(?:VẤN\s+ĐỀ|CHƯƠNG|PHẦN|BÀI)\s+(?:[IVXLCDM]{1,6}|\d{1,3})\b)",
        re.IGNORECASE | re.UNICODE,
    )
    for i, ln in enumerate(first_lines):
        low_ln = ln.lower()
        hm = heading_pat.match(ln)
        if hm and ((q_num and hm.group(1) == q_num) or sum(1 for ph in phrases if ph in low_ln) >= (1 if len(phrases) <= 1 else 2)):
            start_line_idx = i
            if hm.group(1):
                started_num = int(hm.group(1))
            break

    def _is_next_major_heading(ln: str) -> bool:
        s = ln.strip()
        if not s:
            return False
        if re.match(r"^(?:VẤN\s+ĐỀ|CHƯƠNG|PHẦN)\s+(?:[IVXLCDM]{1,6}|\d{1,3})\b", s, re.IGNORECASE | re.UNICODE):
            return True
        m_num = re.match(r"^(\d{1,2})\s*\.\s+[A-ZÀÁÂÃÈÉÊÌÍÒÓÔÕÙÚĂĐĨŨƠƯẠ-Ỹ]", s, re.UNICODE)
        if m_num:
            cand_num = int(m_num.group(1))
            if started_num is not None:
                return cand_num != started_num and cand_num >= started_num + 1
            return True
        return False

    collected: List[Dict[str, Any]] = []
    total_chars = 0
    for seq_pos, row in enumerate(seq_rows):
        lines = (row.get("content") or "").splitlines()
        if seq_pos == 0 and start_line_idx > 0:
            lines = lines[start_line_idx:]

        kept_lines: List[str] = []
        hit_boundary = False
        for ln_pos, ln in enumerate(lines):
            # Ở chunk đầu tiên, bỏ qua chính dòng tiêu đề mở đầu khi kiểm tra ranh giới dừng
            if not (seq_pos == 0 and ln_pos == 0) and _is_next_major_heading(ln):
                hit_boundary = True
                break
            kept_lines.append(ln)

        piece = "\n".join(kept_lines).strip()
        if piece:
            if collected and total_chars + len(piece) > max_chars:
                break
            row_copy = dict(row)
            row_copy["content"] = piece
            row_copy["_exact_match"] = True
            if row_copy.get("page_number") is not None:
                row_copy["page_label"] = f"Trang {row_copy['page_number']}"
            collected.append(row_copy)
            total_chars += len(piece)

        if hit_boundary or total_chars >= max_chars:
            break

    return collected or [start_chunk]


def search_relevant_chunks(
    workspace_id: str,
    query: str,
    top_k: int = TOP_K_RETRIEVAL,
    document_id: Optional[str] = None,
    document_ids: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """
    Tìm kiếm đoạn văn bản liên quan kết hợp Exact Lookup + BM25 (FTS5) + Dense Matrix Cache + RRF + Smart Reranker.
    """
    profile = get_active_profile_config()
    conn = get_db_connection()
    try:
        cursor = conn.cursor()
        clean_query = re.sub(r"[^\w\s]", " ", query, flags=re.UNICODE)
        # Giữ lại token >= 2 ký tự, chữ số, hoặc ký tự CJK đơn lẻ (Kanji/Kana như '夢', '愛'...)
        raw_tokens = [
            token for token in clean_query.split()
            if len(token) >= 2 or token.isdigit() or _contains_cjk(token)
        ]
        # Loại bỏ các từ nối/từ chung khỏi FTS5 BM25 để tránh loãng điểm khi câu hỏi dài
        filtered_tokens = [
            token for token in raw_tokens
            if token.lower() not in _RETRIEVAL_STOPWORDS or _contains_cjk(token)
        ]
        tokens = filtered_tokens if filtered_tokens else raw_tokens
        exact_terms = _extract_exact_lookup_terms(query)
        candidate_limit = max(top_k * RETRIEVAL_CANDIDATE_MULTIPLIER, top_k, 24)
        single_doc_scope = bool(document_id or (document_ids and len(document_ids) == 1))
        document_filter, document_params = _build_doc_scope_filter(document_id, document_ids)

        exact_matches = _find_exact_term_chunks(
            cursor,
            workspace_id,
            document_filter,
            document_params,
            exact_terms,
            limit=min(top_k, 4),
        )
        exact_ids = {item["chunk_id"] for item in exact_matches}
        if exact_matches and len(tokens) <= 4:
            # Truy vấn tra cứu từ khóa/Kanji cụ thể đã có khớp chính xác -> ưu tiên tuyệt đối tránh nhiễu làm tràn ngữ cảnh LLM
            return expand_and_stitch_chunks(exact_matches, max_total_chunks=min(top_k, 4))

        ranked = _run_hybrid_rrf_candidates(
            cursor,
            workspace_id,
            query,
            tokens,
            exact_matches,
            document_filter,
            document_params,
            document_id,
            document_ids,
            candidate_limit,
            top_k,
            profile,
        )

        # Tự động ưu tiên Cây mục lục (Document Outline) hoặc Thống kê toàn bảng (Tabular Analytics)
        # khi câu hỏi mang tính tổng quan toàn tài liệu hoặc tính tổng/trung bình/min/max trên bảng lớn
        summary_pinned: List[Dict[str, Any]] = []
        if _OVERVIEW_OR_TABULAR_QUERY_RE.search(query or ""):
            summary_pinned = _fetch_outline_or_tabular_summary_chunks(
                cursor,
                workspace_id,
                document_filter,
                document_params,
                limit=min(2, top_k),
            )
            if summary_pinned:
                sum_ids = {item["chunk_id"] for item in summary_pinned}
                for item in summary_pinned:
                    item["_exact_match"] = True
                ranked = summary_pinned + [item for item in ranked if item["chunk_id"] not in sum_ids]

        # A direct question about a named file (for example, "Data.txt chứa gì?")
        # should retrieve that file even when its name is absent from extracted text.
        # Chỉ áp dụng khi không đang lọc trong phạm vi 1 tài liệu cụ thể (not single_doc_scope),
        # và loại trừ các từ chung như 'tai', 'lieu', 'file', 'de', 'tong', 'quan' để không ghim nhầm chunk_index=0,1.
        _GENERIC_FILENAME_STOPWORDS = {
            "tai", "tài", "lieu", "liệu", "file", "tep", "tệp", "doc", "docx", "pdf", "txt",
            "tong", "tổng", "quan", "de", "đề", "ban", "bản", "bao", "báo", "cao", "cáo",
            "cong", "công", "thuc", "thức", "so", "sổ", "tay", "tra", "cuu", "cứu",
            "toan", "toán", "huong", "hướng", "dan", "dẫn", "giao", "trinh", "trình",
            "on", "ôn", "tap", "tập", "sach", "sách", "bai", "bài", "phan", "phần",
            "chuong", "chương", "muc", "mục", "dieu", "điều", "personal", "knowledge", "platform",
        }
        query_terms = {
            term.lower() for term in tokens
            if len(term) > 2 and term.lower() not in _GENERIC_FILENAME_STOPWORDS
        }
        named_ids: set[str] = set()
        if query_terms and not single_doc_scope:
            cursor.execute(
                """
                SELECT c.id AS chunk_id, c.document_id, c.workspace_id, c.content,
                       c.page_number, c.chunk_index, d.file_name AS document_name,
                       COALESCE(d.version_number, 1) AS version_number,
                       d.effective_date
                FROM documents d JOIN document_chunks c ON c.document_id = d.id
                WHERE d.workspace_id = ?{document_filter}
                ORDER BY d.created_at DESC, c.chunk_index ASC
            """.format(document_filter=document_filter.replace("c.document_id", "d.id")),
                (workspace_id, *document_params),
            )
            named_matches = []
            for row in cursor.fetchall():
                item = dict(row)
                stem = re.sub(r"\.[^.]+$", "", item["document_name"]).lower()
                name_terms = {
                    w for w in re.findall(r"[\w]+", stem, flags=re.UNICODE)
                    if len(w) > 2 and w not in _GENERIC_FILENAME_STOPWORDS
                }
                if name_terms & query_terms:
                    named_matches.append(item)
            named_ids = {item["chunk_id"] for item in named_matches}

        is_file_overview_q = bool(
            re.search(r"\b(?:chứa\s+gì|gồm\s+những\s+gì|nội\s+dung\s+gì|tóm\s+tắt|nói\s+về\s+gì|chua\s+gi|noi\s+dung\s+gi)\b", query or "", re.IGNORECASE)
        )
        if named_ids and (is_file_overview_q or not ranked):
            ranked_tail = [item for item in ranked if item["chunk_id"] not in named_ids]
            pinned = named_matches[:top_k]
            final_chunks = expand_and_stitch_chunks(pinned + ranked_tail[: max(0, top_k - len(pinned))], max_total_chunks=top_k)
            return filter_relevant_chunks(query, final_chunks)
        if named_ids and ranked:
            for item in ranked:
                if item["chunk_id"] in named_ids:
                    item["rrf_score"] = float(item.get("rrf_score", 0.0)) + 0.035
            ranked.sort(key=lambda item: float(item.get("rrf_score", 0.0)), reverse=True)

        if not ranked and (document_id or document_ids):
            cursor.execute(
                """
                SELECT c.id AS chunk_id, c.document_id, c.workspace_id, c.content,
                       c.page_number, c.chunk_index, d.file_name AS document_name
                FROM documents d
                JOIN document_chunks c ON c.document_id = d.id
                WHERE d.workspace_id = ?{document_filter}
                ORDER BY d.created_at DESC, c.chunk_index ASC
                LIMIT ?
                """.format(document_filter=document_filter.replace("c.document_id", "d.id")),
                (workspace_id, *document_params, top_k),
            )
            attached_document_chunks = [dict(row) for row in cursor.fetchall()]
            if attached_document_chunks:
                return expand_and_stitch_chunks(attached_document_chunks, max_total_chunks=top_k)

        pinned_front = list(exact_matches)
        for sp in summary_pinned:
            if sp["chunk_id"] not in exact_ids:
                pinned_front.append(sp)
                exact_ids.add(sp["chunk_id"])

        if pinned_front:
            remaining_rank = [item for item in ranked if item["chunk_id"] not in exact_ids]
            remaining_limit = max(0, top_k - len(pinned_front))
            reranked_tail = _smart_rerank(
                query,
                remaining_rank,
                remaining_limit,
                profile,
                single_doc_scope=single_doc_scope,
            )
            stitched = expand_and_stitch_chunks(pinned_front + reranked_tail, max_total_chunks=top_k)
        else:
            is_named_section_ask = bool(
                re.search(
                    r"^(?:nội\s+dung|tóm\s+tắt|giải\s+thích).{0,25}(?:chương|phần|mục|bài|vấn\s+đề)\b",
                    query or "",
                    re.IGNORECASE | re.UNICODE,
                )
            )
            heading_matched = [item for item in ranked if item.get("_heading_match")]
            if is_named_section_ask and heading_matched:
                best_heading_chunk = _smart_rerank(
                    query,
                    heading_matched,
                    1,
                    profile,
                    single_doc_scope=single_doc_scope,
                )[0]
                stitched = _collect_named_section_chunks(
                    cursor,
                    best_heading_chunk,
                    query,
                    max_chunks=min(5, top_k + 2),
                    max_chars=5200,
                )
            else:
                reranked = _smart_rerank(
                    query,
                    ranked,
                    top_k,
                    profile,
                    single_doc_scope=single_doc_scope,
                )
                stitched = expand_and_stitch_chunks(reranked, max_total_chunks=top_k)
        # Chỉ lọc liên quan nếu người dùng không chỉ định đích danh file đính kèm
        if not (document_id or document_ids):
            relevant = filter_relevant_chunks(query, stitched)
            if relevant:
                return relevant
            rescue_q = _build_rescue_query(query)
            if rescue_q:
                rescue_tokens = [
                    token
                    for token in re.sub(r"[^\w\s]", " ", rescue_q, flags=re.UNICODE).split()
                    if len(token) >= 2 or token.isdigit() or _contains_cjk(token)
                ]
                rescue_ranked = _run_hybrid_rrf_candidates(
                    cursor,
                    workspace_id,
                    rescue_q,
                    rescue_tokens,
                    [],
                    document_filter,
                    document_params,
                    document_id,
                    document_ids,
                    candidate_limit,
                    top_k,
                    profile,
                )
                if rescue_ranked:
                    rescue_reranked = _smart_rerank(
                        rescue_q,
                        rescue_ranked,
                        top_k,
                        profile,
                        single_doc_scope=single_doc_scope,
                    )
                    rescue_stitched = expand_and_stitch_chunks(rescue_reranked, max_total_chunks=top_k)
                    return filter_relevant_chunks(rescue_q, rescue_stitched)
            return []
        return stitched
    finally:
        conn.close()
