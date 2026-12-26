"""Phát hiện ý định truy vấn (tóm tắt toàn cục, vị trí đầu/cuối, Chương/Bài/Lab, từ khóa CJK) và truy xuất theo cấu trúc."""
import logging
import re
import unicodedata
from typing import Any, Dict, List, Optional, Tuple

from app.database import get_db_connection

logger = logging.getLogger(__name__)

_GLOBAL_SUMMARY_KEYWORDS = [
    "tóm tắt", "tóm lại", "tổng hợp", "tổng quan", "khái quát", "giới thiệu chung",
    "liệt kê tất cả", "liệt kê các",
    "các bài", "các chương", "các phần", "nội dung chính", "nội dung gì",
    "chứa gì", "chứa nội dung", "nói về gì", "viết về gì", "nội dung của file",
    "nội dung của tài liệu", "bao gồm những gì", "toàn bộ",
    "overview", "summarize", "summary", "list all", "all chapters",
    "all sections", "main topics", "những bài", "những chương",
    "nêu các", "kể tên", "có những gì", "gồm những gì",
    "tom tat", "tom lai", "tong hop", "tong quan", "khai quat", "gioi thieu chung",
    "liet ke tat ca", "liet ke cac",
    "cac bai", "cac chuong", "cac phan", "noi dung chinh", "noi dung gi",
    "chua gi", "chua noi dung", "noi ve gi", "viet ve gi", "noi dung cua file",
    "noi dung cua tai lieu", "bao gom nhung gi", "toan bo",
    "nhung bai", "nhung chuong", "neu cac", "ke ten", "co nhung gi", "gom nhung gi",
]

_ROMAN_TO_INT = {
    "I": 1, "II": 2, "III": 3, "IV": 4, "V": 5,
    "VI": 6, "VII": 7, "VIII": 8, "IX": 9, "X": 10,
    "XI": 11, "XII": 12, "XIII": 13, "XIV": 14, "XV": 15,
}
_INT_TO_ROMAN = {v: k for k, v in _ROMAN_TO_INT.items()}

# Regex nhận diện "bài X", "chương II", "điều 5", "khoản 2", "lab 1", "article 4"...
# Lưu ý: với số La Mã, chỉ khớp chữ IN HOA (I, II, III, IV, V...) để không khớp nhầm chữ cái thường kiểu 'phần c'
_SECTION_PATTERN = re.compile(
    r"\b([Bb]ài|[Cc]hương|[Pp]hần|[Đđ]iều|[Kk]hoản|[Mm]ục|[Ll]ab|[Ee]xercise|[Cc]hapter|[Ss]ection|[Aa]rticle|[Bb]ai|[Cc]huong|[Pp]han|[Dd]ieu|[Kk]hoan|[Mm]uc)"
    r"(?:\s+(?:tập|số|tap|so))?\s+"
    r"(\d+|(?:XIII|XII|XI|XIV|XV|VIII|VII|VI|IV|IX|III|II|I|V|X))\b",
    re.UNICODE,
)

# Regex bản chuẩn giữ nguyên khoảng trắng tùy chọn (\s*) cho chữ số (vd: 'Bài1', 'Điều 5')
_SECTION_ARABIC_COMPACT_RE = re.compile(
    r"\b(bài|chương|phần|điều|khoản|mục|lab|exercise|chapter|section|article|bai|chuong|phan|dieu|khoan|muc)"
    r"(?:\s+tập|\s+số|\s+tap|\s+so)?\s*(\d+)\b",
    re.IGNORECASE | re.UNICODE,
)


def _parse_section_number(token: str) -> Optional[int]:
    clean = (token or "").strip().upper()
    if clean.isdigit():
        return int(clean)
    return _ROMAN_TO_INT.get(clean)


def _normalize_section_type(sec_raw: str) -> str:
    low = sec_raw.lower()
    mapping = {
        "bài": "bài", "bai": "bài",
        "chương": "chương", "chuong": "chương",
        "phần": "phần", "phan": "phần",
        "điều": "điều", "dieu": "điều",
        "khoản": "khoản", "khoan": "khoản",
        "mục": "mục", "muc": "mục",
    }
    return mapping.get(low, low)

# Từ khóa thể hiện ý định hỏi về các bước hoặc câu hỏi nối tiếp về bài đang làm
_FOLLOW_UP_KEYWORDS = [
    "bước tiếp", "bước iếp", "tiếp theo", "tiếp tục", "các bước",
    "từng bước", "hướng dẫn", "cách làm", "làm thế nào", "còn gì nữa",
    "chi tiết hơn", "bước mấy",
    "buoc tiep", "tiep theo", "tiep tuc", "cac buoc", "tung buoc",
    "huong dan", "cach lam", "lam the nao", "con gi nua", "chi tiet hon", "buoc may",
]


_CJK_CHAR_RE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
_CJK_SEQ_RE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]+")
_QUOTED_TERM_RE = re.compile(r'["\'“”‘’「」『』]([^"\'“”‘’「」『」]{1,40})["\'“”‘’「」『』]')

_START_POS_PATTERN = re.compile(
    r"(?:\b(?:trang|phần|mục|đoạn|dòng|câu|từ(?:\s+vựng)?|phan|muc|doan|dong|cau|tu(?:\s+vung)?)\s+(?:đầu(?:\s+tiên)?|dau(?:\s+tien)?)\b|"
    r"\b(?:đầu\s+tiên|dau\s+tien)\s+(?:trong|của|ở|cua|o)\s+(?:file|tệp|tài\s+liệu|văn\s+bản|danh\s+sách|tep|tai\s+lieu|van\s+ban|danh\s+sach)\b|"
    r"\b(?:mở\s+đầu|từ\s+đầu|mo\s+dau|tu\s+dau)\s+(?:file|tệp|tài\s+liệu|tep|tai\s+lieu)\b|"
    r"\b(?:bắt\s+đầu|bat\s+dau)\s+(?:bằng|với|bang|voi)\s+(?:chữ|chu)\b|"
    r"\b\d+\s+(?:từ(?:\s+vựng)?|mục|câu|dòng|tu(?:\s+vung)?|muc|cau|dong)\s+(?:đầu(?:\s+tiên)?|dau(?:\s+tien)?)\b)",
    re.IGNORECASE | re.UNICODE,
)
_END_POS_PATTERN = re.compile(
    r"(?:\b(?:trang|phần|mục|đoạn|dòng|câu|từ(?:\s+vựng)?|phan|muc|doan|dong|cau|tu(?:\s+vung)?)\s+(?:cuối(?:\s+cùng)?|cuoi(?:\s+cung)?)\b|"
    r"\b(?:cuối\s+cùng|cuoi\s+cung)\s+(?:trong|của|ở|cua|o)\s+(?:file|tệp|tài\s+liệu|văn\s+bản|danh\s+sách|tep|tai\s+lieu|van\s+ban|danh\s+sach)\b|"
    r"\b\d+\s+(?:từ(?:\s+vựng)?|mục|câu|dòng|tu(?:\s+vung)?|muc|cau|dong)\s+(?:cuối(?:\s+cùng)?|cuoi(?:\s+cung)?)\b)",
    re.IGNORECASE | re.UNICODE,
)
_LETTER_FILTER_PATTERN = re.compile(
    r"(?:(?:bắt\s+đầu|bat\s+dau)\s+(?:bằng|với|bang|voi)\s+(?:(?:chữ(?:\s+cái)?|chu(?:\s+cai)?)\s+)?|(?:chữ\s+cái|chu\s+cai)\s+)[\"']?([a-zA-Z])[\"']?(?:\b|$)",
    re.IGNORECASE | re.UNICODE,
)


def _contains_cjk(text: str) -> bool:
    return bool(_CJK_CHAR_RE.search(text or ""))


def _extract_exact_lookup_terms(query: str) -> List[str]:
    """Trích xuất từ khóa CJK hoặc cụm từ đặt trong dấu ngoặc để tìm khớp chính xác."""
    terms: List[str] = []
    seen: set[str] = set()
    for m in _QUOTED_TERM_RE.findall(query or ""):
        clean = m.strip()
        if clean and clean.lower() not in seen:
            seen.add(clean.lower())
            terms.append(clean)
    for m in _CJK_SEQ_RE.findall(query or ""):
        clean = m.strip()
        if clean and clean.lower() not in seen:
            seen.add(clean.lower())
            terms.append(clean)
    return terms


def detect_positional_intent(query: str) -> Optional[Tuple[str, Optional[str]]]:
    """Phát hiện ý định đọc phần đầu/cuối tài liệu hoặc liệt kê theo chữ cái mở đầu."""
    q = (query or "").strip()
    if not q or _SECTION_PATTERN.search(q):
        return None
    letter_m = _LETTER_FILTER_PATTERN.search(q)
    letter = letter_m.group(1).lower() if letter_m else None
    if _END_POS_PATTERN.search(q):
        return "end", letter
    if _START_POS_PATTERN.search(q):
        return "start", letter
    return None


def _build_doc_scope_filter(
    document_id: Optional[str] = None,
    document_ids: Optional[List[str]] = None,
    latest_only_when_unscoped: bool = True,
) -> Tuple[str, tuple]:
    """Tạo mệnh đề lọc phạm vi tài liệu và tự động ưu tiên bản mới nhất (is_latest=1) nếu không chỉ định bản cụ thể."""
    if document_id:
        return " AND c.document_id = ?", (document_id,)
    if document_ids:
        placeholders = ",".join("?" for _ in document_ids)
        return f" AND c.document_id IN ({placeholders})", tuple(document_ids)
    if latest_only_when_unscoped:
        return " AND COALESCE(d.is_latest, 1) = 1", ()
    return "", ()


def search_positional_chunks(
    workspace_id: str,
    position: str = "start",
    letter_filter: Optional[str] = None,
    max_chunks: int = 5,
    document_id: Optional[str] = None,
    document_ids: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """Lấy các chunk đầu tiên hoặc cuối cùng theo đúng thứ tự trang/chunk trong tài liệu."""
    conn = get_db_connection()
    try:
        cursor = conn.cursor()
        doc_filter, doc_params = _build_doc_scope_filter(document_id, document_ids)

        cursor.execute(
            f"""
            SELECT c.id AS chunk_id, c.document_id, c.workspace_id, c.content,
                   c.page_number, c.chunk_index, d.file_name AS document_name,
                   COALESCE(d.version_number, 1) AS version_number,
                   d.effective_date
            FROM document_chunks c
            JOIN documents d ON d.id = c.document_id
            WHERE c.workspace_id = ?{doc_filter}
            ORDER BY d.created_at DESC, c.page_number ASC, c.chunk_index ASC
            """,
            (workspace_id, *doc_params),
        )
        all_chunks = [dict(row) for row in cursor.fetchall()]
        if not all_chunks:
            return []

        candidates = all_chunks
        if letter_filter:
            pat = re.compile(rf"(?:^|\n|\|)\s*{re.escape(letter_filter)}[a-zA-Z]{{1,}}", re.IGNORECASE)
            # Bỏ qua chunk trang bìa/header thuần túy không có từ nào bắt đầu bằng chữ cái mục tiêu
            matched = [c for c in all_chunks if pat.search(c.get("content", ""))]
            if matched:
                # Ưu tiên tài liệu từ vựng / bảng từ (có phiên âm IPA /.../ hoặc nhãn loại từ) lên trước tài liệu kỹ thuật lẫn chữ cái tình cờ
                ipa_re = re.compile(r"/[^/\n]{2,20}/")
                line_hits_re = re.compile(rf"(?im)^\s*{re.escape(letter_filter)}[a-z]{{1,18}}\b")
                matched.sort(
                    key=lambda c: (
                        1 if ("từ vựng" in (c.get("document_name") or "").lower() or "từ tiếng anh" in (c.get("document_name") or "").lower() or "vocabulary" in (c.get("document_name") or "").lower()) else 0,
                        1 if ipa_re.search(c.get("content") or "") else 0,
                        min(len(line_hits_re.findall(c.get("content") or "")), 8),
                    ),
                    reverse=True,
                )
                candidates = matched

        selected = candidates[-max_chunks:] if position == "end" else candidates[:max_chunks]
        for c in selected:
            if "page_label" not in c and c.get("page_number") is not None:
                c["page_label"] = f"Trang {c['page_number']}"
        return selected
    finally:
        conn.close()


def is_global_summary_query(query: str) -> bool:
    """Trả về True nếu người dùng muốn tóm tắt/liệt kê toàn bộ nội dung tài liệu."""
    raw_q = (query or "").strip()
    q = raw_q.lower()
    # Nếu có chỉ định rõ bài/chương/điều cụ thể (ví dụ: "tóm tắt bài 1", "chương II") thì ưu tiên Section Extraction
    if _SECTION_ARABIC_COMPACT_RE.search(raw_q) or _SECTION_PATTERN.search(raw_q):
        return False
    return any(kw in q for kw in _GLOBAL_SUMMARY_KEYWORDS)


def detect_section_intent(
    query: str,
    history: Optional[List[Dict[str, str]]] = None,
) -> Optional[Tuple[str, int]]:
    """
    Phát hiện xem người dùng đang hỏi về Bài/Chương/Điều/Lab mấy (hỗ trợ cả chữ số Ả Rập và số La Mã).
    Hỗ trợ phát hiện trong câu hỏi hiện tại hoặc suy luận từ ngữ cảnh hội thoại trước đó.
    """
    q = (query or "").strip()
    m = _SECTION_ARABIC_COMPACT_RE.search(q) or _SECTION_PATTERN.search(q)
    if m:
        num = _parse_section_number(m.group(2))
        if num is not None:
            return _normalize_section_type(m.group(1)), num

    # Chỉ coi là câu hỏi nối tiếp section khi thực sự chứa từ khóa hỏi bước/nội dung nối tiếp và không chứa Kanji/Cụm tra cứu từ mới
    q_lower = q.lower()
    has_cjk_lookup = bool(re.search(r"[\u3040-\u30ff\u3400-\u9fff]", q))
    is_follow_up = any(kw in q_lower for kw in _FOLLOW_UP_KEYWORDS) and not has_cjk_lookup
    if is_follow_up and history:
        for turn in reversed(history[-8:]):
            if turn.get("role") == "user":
                prev_text = turn.get("content", "")
                pm = _SECTION_ARABIC_COMPACT_RE.search(prev_text) or _SECTION_PATTERN.search(prev_text)
                if pm:
                    num = _parse_section_number(pm.group(2))
                    if num is not None:
                        return _normalize_section_type(pm.group(1)), num

    return None


def _build_section_heading_regex(sec_type: str, sec_num: int) -> re.Pattern:
    roman = _INT_TO_ROMAN.get(sec_num)
    num_pat = rf"(?:{sec_num}|{roman})" if roman else str(sec_num)
    return re.compile(rf"\b{re.escape(sec_type)}\s*{num_pat}\b", re.IGNORECASE | re.UNICODE)


def search_section_chunks(
    workspace_id: str,
    sec_type: str,
    sec_num: int,
    max_chunks: int = 16,
    document_id: Optional[str] = None,
    document_ids: Optional[List[str]] = None,
    query: str = "",
) -> List[Dict[str, Any]]:
    """
    Trích xuất toàn bộ các chunk liên tục thuộc về Bài X / Chương II / Điều 5 trong tài liệu.
    Bắt đầu từ chunk chứa tiêu đề (bỏ qua trang Mục lục) cho đến khi gặp phần kế tiếp
    hoặc đạt tối đa max_chunks chunk.
    """
    conn = get_db_connection()
    try:
        cursor = conn.cursor()
        doc_filter, doc_params = _build_doc_scope_filter(document_id, document_ids)

        cursor.execute(
            f"""
            SELECT c.id AS chunk_id, c.document_id, c.workspace_id, c.content,
                   c.page_number, c.chunk_index, d.file_name AS document_name,
                   COALESCE(d.version_number, 1) AS version_number,
                   d.effective_date
            FROM document_chunks c
            JOIN documents d ON d.id = c.document_id
            WHERE c.workspace_id = ?{doc_filter}
            ORDER BY c.document_id, c.page_number ASC, c.chunk_index ASC
            """,
            (workspace_id, *doc_params),
        )
        all_chunks = [dict(row) for row in cursor.fetchall()]
        if not all_chunks:
            return []

        pat_start = _build_section_heading_regex(sec_type, sec_num)
        pat_next = _build_section_heading_regex(sec_type, sec_num + 1)
        # Fallback cho tài liệu đánh số đầu mục kiểu "9. HAI ĐƯỜNG THẲNG..." thay vì ghi chữ "Chương 9"
        pat_num_start = re.compile(
            rf"(?:^|\n)\s*(?:#{1,4}\s*|\[)?{sec_num}\.\s+[A-ZÀ-Ỹ][^\n]{{4,110}}",
            re.UNICODE,
        )
        pat_num_next = re.compile(
            rf"(?:^|\n)\s*(?:#{1,4}\s*|\[)?{sec_num + 1}\.\s+[A-ZÀ-Ỹ][^\n]{{4,110}}",
            re.UNICODE,
        )

        def _is_toc_chunk(c: Dict[str, Any]) -> bool:
            content_lower = c["content"].lower()
            has_toc_marker = (
                "mục lục" in content_lower
                or "danh mục các phần trong bảng:" in content_lower
                or "cây mục lục & tổng quan" in content_lower
                or "table of contents" in content_lower
                or "........" in c["content"]
            )
            return bool(has_toc_marker and (int(c.get("chunk_index", 0)) <= 2 or int(c.get("page_number") or 1) <= 4))

        def _score_section_candidate(idx_pos: int) -> int:
            if not query:
                return 0
            q_f = "".join(
                ch for ch in unicodedata.normalize("NFKD", query.replace("đ", "d").replace("Đ", "D"))
                if not unicodedata.combining(ch)
            ).lower()
            q_toks = [w for w in re.sub(r"[^\w\s]", " ", q_f).split() if len(w) >= 3 and w not in {"noi", "dung", "chuong", "phan", "muc", "bai", "cua", "cho", "toi", "xem", "hay", "giai", "thich"}]
            if not q_toks:
                return 0
            c_f = "".join(
                ch for ch in unicodedata.normalize("NFKD", all_chunks[idx_pos]["content"][:600].replace("đ", "d").replace("Đ", "D"))
                if not unicodedata.combining(ch)
            ).lower()
            return sum(1 for tok in q_toks if tok in c_f)

        start_candidates: List[int] = []
        used_num_fallback = False

        for i, c in enumerate(all_chunks):
            if not _is_toc_chunk(c) and pat_start.search(c["content"]):
                start_candidates.append(i)

        # Nếu không có chữ tường minh "Chương 9" (ví dụ Sổ tay Toán 9 chỉ ghi "9. HAI ĐƯỜNG THẲNG..."), khớp theo tiêu đề đánh số
        if not start_candidates and sec_type in ("chương", "phần", "mục", "bài", "chapter", "section"):
            for i, c in enumerate(all_chunks):
                if not _is_toc_chunk(c) and pat_num_start.search(c["content"]):
                    start_candidates.append(i)
            if start_candidates:
                used_num_fallback = True

        start_idx = None
        end_idx = None
        if start_candidates:
            start_idx = max(start_candidates, key=_score_section_candidate)
            stop_pat = pat_num_next if used_num_fallback else pat_next
            for j in range(start_idx + 1, len(all_chunks)):
                if all_chunks[j]["document_id"] != all_chunks[start_idx]["document_id"]:
                    end_idx = j
                    break
                if stop_pat.search(all_chunks[j]["content"]):
                    end_idx = j
                    break

        if start_idx is not None:
            cap = min(max_chunks, 6) if used_num_fallback else max_chunks
            if end_idx is None:
                end_idx = min(start_idx + cap, len(all_chunks))
            else:
                end_idx = min(end_idx, start_idx + cap)
            res = all_chunks[start_idx:end_idx]
            for c in res:
                if "page_label" not in c and c.get("page_number") is not None:
                    c["page_label"] = f"Trang {c['page_number']}"
            return res

        # Nếu không tìm thấy bằng regex có số, fallback lấy theo FTS anchor
        return []
    finally:
        conn.close()


def search_spanning_chunks(
    workspace_id: str,
    query: str,
    max_chunks: int = 14,
    document_id: Optional[str] = None,
    document_ids: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """
    Lấy chunk phân phối ĐỀU toàn bộ tài liệu (theo thứ tự trang/chunk_index).
    Dùng cho câu hỏi "tóm tắt toàn bộ", "liệt kê các chương", v.v.
    """
    conn = get_db_connection()
    try:
        cursor = conn.cursor()
        doc_filter, doc_params = _build_doc_scope_filter(document_id, document_ids)

        cursor.execute(
            f"""
            SELECT c.id AS chunk_id, c.document_id, c.workspace_id, c.content,
                   c.page_number, c.chunk_index, d.file_name AS document_name,
                   COALESCE(d.version_number, 1) AS version_number,
                   d.effective_date
            FROM document_chunks c
            JOIN documents d ON d.id = c.document_id
            WHERE c.workspace_id = ?{doc_filter}
            ORDER BY c.document_id, c.page_number ASC, c.chunk_index ASC
            """,
            (workspace_id, *doc_params),
        )
        all_chunks = [dict(row) for row in cursor.fetchall()]

        if not all_chunks:
            return []

        total = len(all_chunks)
        if total <= max_chunks:
            selected = all_chunks
        else:
            sec_hdr_re = re.compile(
                r"(?:^|\n)\s*(?:\[?(?i:CÂY\s*MỤC\s*LỤC|Sheet:|Danh\s*mục\s*các\s*phần)|#{1,4}\s+|\[?(?i:Bài|Chương|Phần|Mục|Vấn\s*đề|Điều|Dạng)\s+(?:[IVXLCDM]{1,5}|\d{1,3})\b|[A-D]\.\s+[A-ZÀ-Ỹ][A-ZÀ-Ỹ\s:,]{3,60})",
                re.UNICODE,
            )
            priority_idx = [
                idx for idx, ch in enumerate(all_chunks)
                if idx in (0, 1) or sec_hdr_re.search(ch.get("content") or "")
            ]
            picked: set[int] = {0}
            if total > 1:
                picked.add(1)
            if len(priority_idx) >= max_chunks:
                remaining_slots = max_chunks - len(picked)
                tail_prio = [p for p in priority_idx if p not in picked]
                if tail_prio and remaining_slots > 0:
                    step = len(tail_prio) / remaining_slots
                    for i in range(remaining_slots):
                        picked.add(tail_prio[min(len(tail_prio) - 1, int(i * step))])
            else:
                picked.update(priority_idx)
                remain = [idx for idx in range(total) if idx not in picked]
                need = max_chunks - len(picked)
                if remain and need > 0:
                    step = len(remain) / need
                    for i in range(need):
                        picked.add(remain[min(len(remain) - 1, int(i * step))])
            selected = [all_chunks[idx] for idx in sorted(picked)]
        for c in selected:
            if "page_label" not in c and c.get("page_number") is not None:
                c["page_label"] = f"Trang {c['page_number']}"
        return selected
    finally:
        conn.close()
