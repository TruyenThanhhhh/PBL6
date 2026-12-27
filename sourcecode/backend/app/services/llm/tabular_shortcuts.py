"""Đường tắt trả lời tức thì cho bảng biểu, sổ bài tập có cấu trúc và tra cứu từ vựng CJK chính xác."""
import re
from typing import Any, Dict, List, Optional, Tuple

from app.services.llm.common import _COMPARE_CUE_RE, _GLOBAL_SUMMARY_CUE_RE

_TABULAR_STOPWORDS = {
    "là", "gì", "của", "từ", "trong", "file", "tệp", "tài", "liệu", "nghĩa",
    "cho", "tôi", "biết", "xem", "hãy", "nêu", "giải", "thích", "và", "với",
}


_EXHAUSTIVE_LIST_QUERY_RE = re.compile(
    r"(?:\b(?:cho\s+tôi|liệt\s+kê|nêu|hiển\s+thị|xem|lấy|tất\s+cả|toàn\s+bộ|đầy\s+đủ|"
    r"cho\s+toi|liet\s+ke|hien\s+thi|tat\s+ca|toan\s+bo|day\s+du)\b.{0,30}"
    r"(?:\b(\d{2,3})\s*(?:từ(?:\s*vựng)?|động\s*từ|danh\s*từ|tính\s*từ|phó\s*từ|mục|câu|dòng|tu(?:\s*vung)?|dong\s*tu|danh\s*tu|tinh\s*tu|muc|dong)\b"
    r"|\b(?:tất\s+cả|toàn\s+bộ|đầy\s+đủ|tat\s+ca|toan\s+bo|day\s+du)\s+(?:từ(?:\s*vựng)?|động\s*từ|danh\s*từ|tính\s*từ|danh\s*sách|tu(?:\s*vung)?|dong\s*tu|danh\s*tu|danh\s*sach)\b)"
    r"|\b(\d{2,3})\s+(?:từ(?:\s*vựng)?|động\s*từ|danh\s*từ|tính\s*từ|phó\s*từ|tu(?:\s*vung)?|dong\s*tu|danh\s*tu)\s+(?:bài|chương|phần|mục|bai|chuong|phan|muc)\s*\d+\b)",
    re.IGNORECASE | re.UNICODE,
)


_JP_POS_VI_MAP = (
    ("連用名詞", "Danh từ liên dụng"),
    ("形容詞", "Tính từ"),
    ("名詞", "Danh từ"),
    ("動詞", "Động từ"),
    ("カタカナ", "Katakana"),
    ("副詞", "Phó từ"),
)


def _translate_jp_lesson_label(raw_title: str) -> str:
    clean = re.sub(r"^\[|\]$", "", (raw_title or "").strip())
    for jp, vi in _JP_POS_VI_MAP:
        if jp in clean and vi.lower() not in clean.lower():
            clean = f"{clean} ({vi})"
            break
    return clean


def _try_build_structured_workbook_summary(
    query: str,
    context_chunks: List[Dict[str, Any]],
) -> Optional[str]:
    """
    Tóm tắt nhanh, chuẩn xác 100% tiếng Việt (<5ms) cho bảng từ vựng / workbook có cấu trúc phân bài rõ ràng
    (tránh LLM nhỏ 3B/7B tự bịa tên bài hoặc chép nhầm ví dụ giữa các bài và pha tiếng Trung giản thể).
    """
    if not query or not context_chunks or not _GLOBAL_SUMMARY_CUE_RE.search(query):
        return None
    if _COMPARE_CUE_RE.search(query):
        return None
    # Không cướp luồng nếu người dùng đang hỏi 1 bài/chương cụ thể hoặc giới hạn N mục (vd: "5 từ đầu tiên của Bài 3")
    if re.search(r"\b(?:bài|chương|phần|mục|bai|chuong|phan|muc)\s+(?:\d+|[IVXLCDM]+)\b", query, re.IGNORECASE | re.UNICODE):
        return None
    if re.search(r"\b\d{1,2}\s*(?:từ(?:\s*vựng)?|động(?:\s*từ)?|danh(?:\s*từ)?|tính(?:\s*từ)?|phó(?:\s*từ)?|mục|dòng|tu|muc)\b", query, re.IGNORECASE | re.UNICODE):
        return None

    doc_ids = [str(c.get("document_id") or "") for c in context_chunks if c.get("document_id")]
    if len(set(doc_ids)) != 1:
        return None
    doc_id = doc_ids[0]
    doc_name = str(context_chunks[0].get("document_name") or "Tài liệu")

    joined_sample = "\n".join(str(c.get("content") or "") for c in context_chunks[:4])
    if "|" not in joined_sample and "Sheet:" not in joined_sample:
        return None

    ordered_chunks: List[Dict[str, Any]] = []
    try:
        from app.database import get_db_connection
        conn = get_db_connection()
        try:
            rows = conn.execute(
                "SELECT chunk_index, page_number, content FROM document_chunks WHERE document_id = ? ORDER BY chunk_index ASC",
                (doc_id,),
            ).fetchall()
            ordered_chunks = [dict(r) for r in rows]
        finally:
            conn.close()
    except Exception:
        ordered_chunks = []

    if not ordered_chunks:
        ordered_chunks = list(context_chunks)

    lesson_order: List[str] = []
    lesson_data: Dict[str, Dict[str, Any]] = {}
    current_lesson: Optional[str] = None
    lesson_re = re.compile(r"^\s*(?:\[)?(Bài\s+\d+\s*[-–:]\s*[^\]\n]{2,60})(?:\])?\s*$", re.IGNORECASE)

    for ch in ordered_chunks:
        txt = str(ch.get("content") or "")
        if txt.startswith("[CÂY MỤC LỤC") or txt.startswith("Sheet:"):
            continue
        for raw_ln in txt.splitlines():
            ln = raw_ln.strip()
            if not ln:
                continue
            m_les = lesson_re.match(ln)
            if m_les:
                lbl = m_les.group(1).strip()
                if lbl not in lesson_data:
                    lesson_order.append(lbl)
                    lesson_data[lbl] = {"samples": [], "count": 0}
                current_lesson = lbl
                continue
            if current_lesson and "|" in ln:
                cells = [c.strip() for c in ln.strip("|").split("|") if c.strip()]
                if len(cells) >= 3 and cells[0].isdigit():
                    lesson_data[current_lesson]["count"] += 1
                    if len(lesson_data[current_lesson]["samples"]) < 3:
                        if len(cells) >= 4:
                            lesson_data[current_lesson]["samples"].append(
                                f"`{cells[1]}` ({cells[2]}: {cells[3]})"
                            )
                        else:
                            lesson_data[current_lesson]["samples"].append(
                                f"`{cells[1]}` ({cells[2]})"
                            )

    if len(lesson_order) < 3:
        return None

    total_entries = sum(lesson_data[k]["count"] for k in lesson_order)
    lines = [
        f"### Tổng quan tài liệu `{doc_name}` [1]\n",
        f"Tài liệu gồm **{len(lesson_order)} bài học từ vựng** (tổng cộng **{total_entries} mục từ** được phân nhóm theo từng từ loại): [1]\n",
    ]
    for lbl in lesson_order:
        info = lesson_data[lbl]
        nice_lbl = _translate_jp_lesson_label(lbl)
        count_tag = f"{info['count']} từ" if info["count"] > 0 else ""
        ex_str = f" — Ví dụ: {', '.join(info['samples'])}" if info["samples"] else ""
        meta = f" *({count_tag})*" if count_tag else ""
        lines.append(f"- **{nice_lbl}**{meta}{ex_str}")

    lines.append(
        "\nBạn có thể bấm trực tiếp các gợi ý bên dưới hoặc hỏi cụ thể từng bài (ví dụ: *\"Nội dung chi tiết của Bài 2\"* hoặc *\"Lấy 10 từ đầu tiên của Bài 4\"*) để xem danh sách đầy đủ."
    )
    return "\n".join(lines)


def _try_build_exact_cjk_vocab_answer(
    query: str,
    context_chunks: List[Dict[str, Any]],
) -> Optional[str]:
    """
    Khi người dùng tra cứu trực tiếp 1 từ vựng CJK/Nhật ngắn (vd: '後半 là gì', '男性 nghĩa là gì')
    và trong chunk bảng có dòng khớp chính xác, trả lời 100% tiếng Việt chuẩn xác tức thì (<5ms),
    chặn triệt để lỗi model Qwen 3B tự chuyển sang giải thích bằng tiếng Trung giản thể.
    """
    q = (query or "").strip()
    if not q or len(q.split()) > 8 or not context_chunks:
        return None
    cjk_terms = re.findall(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff]+", q)
    if not cjk_terms:
        return None
    # Chỉ kích hoạt cho câu hỏi tra nghĩa/đọc trực tiếp (không áp dụng cho so sánh/đặt câu/tạo quiz)
    if _COMPARE_CUE_RE.search(q) or re.search(r"\b(?:ví\s*dụ|đặt\s*câu|so\s*sánh|phân\s*biệt|quiz|trắc\s*nghiệm)\b", q, re.IGNORECASE):
        return None
    target_term = max(cjk_terms, key=len)

    for ref_idx, ch in enumerate(context_chunks[:5], start=1):
        txt = str(ch.get("content") or "")
        if "|" not in txt or target_term not in txt:
            continue
        for raw_ln in txt.splitlines():
            ln = raw_ln.strip()
            if "|" not in ln or target_term not in ln:
                continue
            cells = [c.strip() for c in ln.strip("|").split("|") if c.strip()]
            if len(cells) < 3:
                continue
            # Khớp chính xác ô từ vựng (bỏ qua cột STT ở đầu nếu là chữ số)
            start_col = 1 if cells[0].isdigit() else 0
            if len(cells) <= start_col + 1:
                continue
            word_cell = cells[start_col]
            if target_term == word_cell or word_cell.startswith(target_term + "（") or word_cell.startswith(target_term + "("):
                reading = cells[start_col + 1] if len(cells) > start_col + 1 else ""
                meaning = " — ".join(cells[start_col + 2:]) if len(cells) > start_col + 2 else ""
                doc_name = ch.get("document_name") or "tài liệu"
                if meaning:
                    return (
                        f"Theo tài liệu `{doc_name}`, từ **{word_cell}** (cách đọc: `{reading}`) có nghĩa là: **{meaning}**. [{ref_idx}]"
                    )
                return f"Theo tài liệu `{doc_name}`, mục từ **{word_cell}** tương ứng với: **{reading}**. [{ref_idx}]"
    return None


def _try_build_exhaustive_tabular_list_answer(
    query: str,
    context_chunks: List[Dict[str, Any]],
) -> Optional[str]:
    """
    Khi người dùng yêu cầu tra từ CJK chuẩn xác hoặc liệt kê danh sách từ bảng (ví dụ: '5 từ đầu tiên của Bài 3',
    'cho tôi 99 động từ bài 2', 'liệt kê tất cả 120 từ vựng bài 1'), trích xuất trực tiếp từ bảng trong < 5ms
    để không bị thiếu dòng, không sai chữ Kanji/Hiragana và không rò tiếng Trung.
    """
    if not query or not context_chunks:
        return None

    cjk_exact = _try_build_exact_cjk_vocab_answer(query, context_chunks)
    if cjk_exact:
        return cjk_exact

    m_num = re.search(
        r"\b(\d{1,3})\s*(?:từ(?:\s*vựng)?|động(?:\s*từ)?|danh(?:\s*từ)?|tính(?:\s*từ)?|phó(?:\s*từ)?|mục|dòng|tu(?:\s*vung)?|dong|muc)\b",
        query,
        re.IGNORECASE | re.UNICODE,
    )
    has_small_list_ask = bool(
        m_num
        and re.search(r"\b(?:liệt\s*kê|cho\s*tôi|lấy|nêu|kể\s*tên|đầu\s*tiên|cuối\s*cùng|liet\s*ke|dau\s*tien|cuoi\s*cung)\b", query, re.IGNORECASE | re.UNICODE)
    )
    if not _EXHAUSTIVE_LIST_QUERY_RE.search(query) and not has_small_list_ask:
        return _try_build_structured_workbook_summary(query, context_chunks)

    requested_limit = int(m_num.group(1)) if m_num else 250
    is_from_end = bool(re.search(r"\b(?:cuối(?:\s*cùng)?|cuoi(?:\s*cung)?)\b", query, re.IGNORECASE | re.UNICODE))

    header_cols: Optional[List[str]] = None
    data_rows: List[List[str]] = []
    seen_rows = set()
    section_title = ""

    for ch in context_chunks:
        for raw_line in str(ch.get("content") or "").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("[") or line.startswith("Sheet:") or line.startswith("Danh mục"):
                continue
            if "|" not in line:
                if not section_title and re.match(r"^(?:Bài|Chương|Phần|Mục)\s+\d+", line, re.IGNORECASE):
                    section_title = line
                continue
            cells = [c.strip() for c in line.strip("|").split("|") if c.strip()]
            if len(cells) < 2:
                continue
            if cells[0].upper() in ("STT", "NO", "NO.", "ID"):
                if header_cols is None:
                    header_cols = cells
                continue
            row_key = " | ".join(cells)
            if row_key not in seen_rows:
                seen_rows.add(row_key)
                data_rows.append(cells)

    min_needed = min(requested_limit, 3) if has_small_list_ask else 12
    if len(data_rows) < min_needed:
        return None

    take_n = min(requested_limit, len(data_rows))
    selected_rows = data_rows[-take_n:] if is_from_end else data_rows[:take_n]
    cols = header_cols or [f"Cột {i+1}" for i in range(len(selected_rows[0]))]
    col_cnt = len(cols)

    title_line = f"**Danh sách {len(selected_rows)} mục" + (f" ({section_title})**" if section_title else " từ tài liệu:**")
    md_lines = [
        f"{title_line} [1]\n",
        "| " + " | ".join(cols) + " |",
        "| " + " | ".join("---" for _ in cols) + " |",
    ]
    for r in selected_rows:
        padded = (r + [""] * col_cnt)[:col_cnt]
        md_lines.append("| " + " | ".join(padded) + " |")

    return "\n".join(md_lines)


def _extract_tabular_match_excerpt(query: str, body: str, max_len: int = 220) -> Optional[str]:
    """Khi chunk dạng bảng Excel ('|') chứa nhiều từ, trích nhanh vùng quanh từ khóa khớp để LLM & UI thấy ngay."""
    if body.count("|") < 6 or not query:
        return None
    cjk_terms = re.findall(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]+", query)
    word_terms = [
        w for w in re.sub(r"[^\w\s]", " ", query, flags=re.UNICODE).split()
        if len(w) >= 3 and w.lower() not in _TABULAR_STOPWORDS
    ]
    terms = cjk_terms + word_terms
    if not terms:
        return None

    body_lower = body.lower()
    best_pos = -1
    for term in terms:
        pos = body_lower.find(term.lower())
        if pos != -1 and (best_pos == -1 or pos < best_pos):
            best_pos = pos
    if best_pos == -1:
        return None

    if "\n" in body:
        line_start = body.rfind("\n", 0, best_pos)
        start = line_start + 1 if line_start != -1 else 0
        line_end = body.find("\n", best_pos)
        end = line_end if line_end != -1 else len(body)
        if end - start > max_len:
            end = min(end, start + max_len)
        excerpt = body[start:end].strip(" |\n")
        if excerpt:
            return excerpt

    raw_start = max(0, best_pos - 60)
    if raw_start > 0:
        pipe_idx = body.find("|", raw_start, best_pos)
        nl_idx = body.find("\n", raw_start, best_pos)
        snapped = max(pipe_idx, nl_idx)
        start = snapped + 1 if snapped != -1 else raw_start
    else:
        start = 0

    end = min(len(body), start + max_len)
    if end < len(body):
        next_nl = body.find("\n", best_pos, end)
        if next_nl != -1:
            end = next_nl
        else:
            last_pipe = body.rfind("|", best_pos, end)
            if last_pipe > best_pos + 10:
                end = last_pipe

    excerpt = body[start:end].strip(" |\n")
    return excerpt or None
