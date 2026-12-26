"""Quản lý ngân sách token lịch sử/ngữ cảnh, sinh system prompt động, trích câu trọng tâm và gợi ý câu hỏi tiếp theo."""
import logging
import re
import unicodedata
from typing import Any, Dict, List, Optional

from app.services.llm.common import _COMPARE_CUE_RE, _GLOBAL_SUMMARY_CUE_RE
from app.services.llm.ollama_client import (
    _MAX_RAG_CONTEXT_TOKENS,
    _MAX_RAG_HISTORY_TOKENS,
    _resolve_llm_runtime_budget,
)
from app.services.llm.sanitizer import (
    _build_word_boundary_preview,
    _strip_raw_latex_math,
    decode_symbol_pua_text,
)
from app.services.llm.tabular_shortcuts import _extract_tabular_match_excerpt

logger = logging.getLogger(__name__)

def _estimate_tokens(text: str) -> int:
    """Ước lượng an toàn số token cho ngữ liệu pha trộn tiếng Việt / Nhật (CJK) / công thức toán."""
    if not text:
        return 0
    non_ascii = sum(1 for ch in text if ord(ch) > 127)
    math_ops = sum(1 for ch in text if ch in "+-*/=()[]{}^0123456789")
    ascii_other = len(text) - non_ascii - math_ops
    return max(1, int(non_ascii * 1.0 + math_ops * 0.75 + ascii_other * 0.36))


_QUIZ_TEMPLATE_POLLUTION_RE = re.compile(
    r"(?:Câu\s*Hỏi\s*ÔN\s*TẬP|\*\*Câu\s*\d+\s*:\*\*|\*\*Đáp\s*Án\s*:\*\*|Đáp\s*Án\s*:)",
    re.IGNORECASE | re.UNICODE,
)


def _clean_history_turn_content(role: str, raw_content: str) -> str:
    """
    Làm sạch tin nhắn lịch sử trước khi đưa vào LLM:
    - Xóa dấu ':' hoặc '- [1]:' ở đầu câu hỏi khi người dùng bấm nút gợi ý cũ.
    - Xóa khuôn mẫu 'Câu Hỏi ÔN TẬP / Câu 1: / Đáp Án:' trong tin nhắn assistant cũ
      để model nhỏ 3B không bắt chước viết 'Câu Hỏi ÔN TẬP' cho các câu hỏi thông thường tiếp theo.
    - Xóa cụm 'Tài liệu [1] mô tả...' hoặc 'Tài liệu 2 mô tả...' để model không lặp lại văn phong máy móc.
    """
    content = (raw_content or "").strip()
    if "---GỢI Ý TIẾP THEO---" in content:
        content = content.split("---GỢI Ý TIẾP THEO---")[0].rstrip()
    if "GỢI Ý TIẾP THEO---" in content:
        content = content.split("GỢI Ý TIẾP THEO---")[0].rstrip()

    if role == "user":
        content = re.sub(r"^\s*(?:[-*•]?\s*(?:\[\d+\])?\s*[:.-]\s*)+", "", content).strip()
        if re.search(r"\b(?:câu\s*hỏi\s*ôn\s*tập|trắc\s*nghiệm|quiz|flashcard)\b", content, re.IGNORECASE):
            return ""
        return content

    # Nếu tin nhắn assistant trước đó là một bộ 'Câu Hỏi ÔN TẬP / Câu 1 / Đáp Án',
    # bỏ qua khỏi lịch sử chat để không làm nhiễm khuôn mẫu Q&A vào câu hỏi thông thường kế tiếp
    if _QUIZ_TEMPLATE_POLLUTION_RE.search(content):
        return ""

    content = re.sub(
        r"\b(?:Trong\s+)?[Tt]ài\s+liệu\s*\[?\d+\]?\s*(?:mô\s+tả|đề\s+cập|nhấn\s+mạnh)[^,.\n]{0,30}[,:]?\s*",
        "",
        content,
    )
    return content.strip()


_STANDALONE_FOLLOWUP_RE = re.compile(
    r"(?:\b(?:nội\s*dung\s*(?:vừa\s*nêu|ở\s*trên)|ý\s*trên|câu\s*(?:trên|vừa\s*rồi)|bước\s*\d+\s*vừa\s*rồi|"
    r"vừa\s*rồi|vừa\s*nêu|vừa\s*nói|ở\s*trên|tiếp\s*theo|chi\s*tiết\s*hơn|giải\s*thích\s*thêm|ví\s*dụ\s*thêm|"
    r"còn\s+.{1,25}\s+thì\s+sao|về\s+nó|của\s+nó|nữa\s+đi|nữa\s+không|tại\s+sao|vì\s+sao)\b"
    r"|^(?:vậy|thế|còn|ngoài\s*ra|cụ\s*thể\s*là|giải\s*thích\s*thêm|tiếp|nữa)\b)",
    re.IGNORECASE | re.UNICODE,
)


def _build_bounded_history_messages(
    history: Optional[List[Dict[str, str]]],
    max_turns: int = 4,
    max_tokens: Optional[int] = None,
    current_query: Optional[str] = None,
) -> List[Dict[str, str]]:
    """Giữ lịch sử hội thoại cô đọng, sạch khuôn mẫu nhiễu và cô lập hoàn toàn khi người dùng chuyển sang câu hỏi/từ khóa độc lập mới."""
    if current_query is not None:
        q_clean = current_query.strip()
        if q_clean:
            is_followup = bool(_STANDALONE_FOLLOWUP_RE.search(q_clean))
            has_cjk = bool(re.search(r"[\u3040-\u30ff\u3400-\u9fff]", q_clean))
            words = q_clean.split()
            # Chỉ giữ history khi câu mới thực sự có từ nối tiếp/hồi chỉ, hoặc quá mơ hồ <= 2 từ thuần tiếng Việt không chứa từ khóa/Kanji độc lập
            if not is_followup and (has_cjk or len(words) >= 3 or len(words) == 1):
                return []
    if max_tokens is None:
        _, max_tokens, _, _ = _resolve_llm_runtime_budget()
    selected: List[Dict[str, str]] = []
    used_tokens = 0
    for turn in reversed((history or [])[-max_turns:]):
        role = turn.get("role")
        raw_content = turn.get("content")
        if role not in {"user", "assistant"} or not raw_content:
            continue
        content = _clean_history_turn_content(role, raw_content)
        cap = 220 if max_tokens <= 300 else (360 if role == "user" else 480)
        trimmed = content[:cap].strip()
        if not trimmed:
            continue
        toks = _estimate_tokens(trimmed)
        if selected and used_tokens + toks > max_tokens:
            break
        selected.append({"role": role, "content": trimmed})
        used_tokens += toks
    selected.reverse()
    return selected


_LAB_STEPS_CUE_RE = re.compile(
    r"\b(?:bài|chương|lab|bước|thực\s*hành|cách\s*làm|hướng\s*dẫn|quy\s*trình|step)\b",
    re.IGNORECASE | re.UNICODE,
)

_FACTUAL_LOW_TEMP_RE = re.compile(
    r"\b(?:điều\s*\d+|khoản\s*\d+|mức\s*phạt|công\s*thức|tính|bao\s*nhiêu|giá|bảng|số\s*liệu|tỷ\s*lệ|lãi\s*suất|ngày\s*nào)\b",
    re.IGNORECASE | re.UNICODE,
)


def _deduplicate_chunk_overlap(prev_tail: str, current_text: str) -> str:
    """Cắt bỏ phần trùng lặp (CHUNK_OVERLAP) ở đầu chunk kế tiếp cùng tài liệu để tiết kiệm token ngữ cảnh."""
    if not prev_tail or not current_text:
        return current_text
    max_probe = min(len(prev_tail), len(current_text), 260)
    tail_slice = prev_tail[-max_probe:]
    for win in range(max_probe, 47, -1):
        prefix = current_text[:win]
        if tail_slice.endswith(prefix):
            trimmed = current_text[win:].lstrip(" \n\r-")
            if len(trimmed) >= 40:
                return trimmed
            break
    return current_text


def _fold_vn(text: str) -> str:
    if not text:
        return ""
    s = text.replace("đ", "d").replace("Đ", "D")
    nfkd = unicodedata.normalize("NFKD", s)
    return "".join(c for c in nfkd if not unicodedata.combining(c)).lower()


_NUMERIC_FACT_CUE_RE = re.compile(
    r"\b(?:bao\s*nhiêu|bao\s*nhieu|mức|muc|tỷ\s*lệ|ty\s*le|giá|gia|số\s*lượng|so\s*luong|"
    r"thời\s*hạn|thoi\s*han|khi\s*nào|khi\s*nao|điều\s*kiện|dieu\s*kien|phạt|phat|lãi|lai|gpa|điểm|diem)\b",
    re.IGNORECASE | re.UNICODE,
)


def _extract_pinpointed_answer_sentences(
    query: str,
    context_chunks: List[Dict[str, Any]],
    max_sentences: int = 3,
) -> Optional[str]:
    """
    Chấm điểm từng câu và từng tiểu mục trong các chunk tìm được (<1ms) để trích ra:
    - Các mục tiêu đề (`7. Công nghệ dự kiến`, `11. Hướng mở rộng dài hạn`...) kèm nội dung trực thuộc khi câu hỏi hỏi nhiều vế.
    - 1–3 câu chứa mật độ từ khóa + con số/điều khoản khớp nhất với câu hỏi để ghim lên đầu Prompt.
    Giúp model nhẹ 3B trả lời ĐẦY ĐỦ và TRÚNG ĐÍCH 100% các vế của câu hỏi.
    """
    if not query or not context_chunks:
        return None

    q_folded = _fold_vn(query)
    stop_words = {
        "la", "gi", "nhu", "the", "nao", "cua", "trong", "cho", "toi", "hoi", "ve", "tai",
        "lieu", "nay", "co", "khong", "duoc", "nhung", "cac", "mot", "va", "hay", "biet",
        "mo", "ta", "chi", "tiet", "hon", "su", "dung", "de", "tao", "ra", "he", "thong",
    }
    q_tokens = [
        t for t in re.sub(r"[^\w\s]", " ", q_folded).split()
        if (len(t) >= 2 and t not in stop_words) or t.isdigit()
    ]
    if not q_tokens:
        return None

    # Phát hiện câu hỏi nhắm vào số thứ tự cụ thể (vd: "hằng đẳng thức số 1", "quy tắc thứ 3", "bước 2")
    ordinal_m = re.search(
        r"\b(?:số|thứ|mục|công\s*thức|định\s*lý|quy\s*tắc|hằng\s*đẳng\s*thức|bước|phần|so|thu|muc)\s*(?:thứ\s+|số\s+)?(\d{1,2})\b",
        query,
        re.IGNORECASE | re.UNICODE,
    )
    target_ordinal = ordinal_m.group(1) if ordinal_m else None

    # 1. Quét các tiểu mục (Section blocks) có tiêu đề khớp trực tiếp với các vế câu hỏi
    scored_sections: List[tuple[float, str]] = []
    heading_pat = re.compile(
        r"(?m)^\s*(?:#{1,4}\s*|\d{1,2}(?:\.\d{1,2})?\.\s+|(?:Chương|Bài|Phần|Mục|Điều|Dạng)\s+(?:[IVXLCDM]+|\d+)\b)[^\n]{2,110}$"
    )
    seen_sec_titles = set()
    for idx, chunk in enumerate(context_chunks[:5], start=1):
        content = str(chunk.get("content") or "").strip()
        if not content:
            continue
        matches = list(heading_pat.finditer(content))
        for m_pos, m in enumerate(matches):
            h_line = m.group(0).strip()
            h_folded = _fold_vn(h_line)
            if h_folded in seen_sec_titles:
                continue
            lead_num_m = re.match(r"^(?:#{1,4}\s*)?(?:(?:Chương|Bài|Phần|Mục|Điều|Dạng)\s+)?(\d{1,2})\s*[.:)-]", h_line, re.IGNORECASE)
            lead_num = lead_num_m.group(1) if lead_num_m else None
            # Nếu người dùng hỏi đúng mục số N (vd "số 1"), bỏ qua mục khác số rõ ràng (vd "3.") trừ khi tên khớp rất mạnh
            if target_ordinal and lead_num and lead_num != target_ordinal:
                continue
            tok_hits = sum(1 for tok in q_tokens if len(tok) >= 3 and re.search(rf"\b{re.escape(tok)}\b", h_folded))
            sec_score = float(tok_hits) * 2.0
            if target_ordinal and lead_num == target_ordinal:
                sec_score += 12.0
            if tok_hits == 0 and not (target_ordinal and lead_num == target_ordinal):
                continue

            sec_start = m.end()
            sec_end = matches[m_pos + 1].start() if (m_pos + 1) < len(matches) else len(content)
            sec_body = content[sec_start:sec_end].strip()
            if sec_body:
                seen_sec_titles.add(h_folded)
                compact_body = " ; ".join(
                    ln.strip() for ln in sec_body.splitlines() if ln.strip()
                )[:520]
                scored_sections.append((sec_score, f"  • [{idx}] **{h_line}**: {compact_body}"))
            elif ":" in h_line and not h_line.rstrip().endswith(":"):
                seen_sec_titles.add(h_folded)
                scored_sections.append((sec_score + 1.0, f"  • [{idx}] {h_line}"))

    scored_sections.sort(key=lambda item: item[0], reverse=True)
    matched_sections = [line for _, line in scored_sections[:4]]

    wants_number = bool(_NUMERIC_FACT_CUE_RE.search(query))
    scored_sentences: List[tuple[float, str]] = []
    seen_norm = set()

    for idx, chunk in enumerate(context_chunks[:5], start=1):
        content = str(chunk.get("content") or "").strip()
        if not content:
            continue
        raw_parts = re.split(r"(?<=[.!?])\s+|\n+", content)
        for part in raw_parts:
            sent = part.strip(" -•*\t\r")
            if len(sent) < 18 or len(sent) > 380 or sent.startswith("[CÂY MỤC LỤC") or sent.startswith("---"):
                continue
            s_folded = _fold_vn(sent)
            if s_folded in seen_norm:
                continue
            seen_norm.add(s_folded)

            matched_tokens = sum(1 for tok in q_tokens if tok in s_folded)
            if matched_tokens == 0:
                continue
            coverage = matched_tokens / max(1, len(q_tokens))
            if coverage < 0.30 and matched_tokens < 2:
                continue

            score = coverage * 10.0 + matched_tokens * 1.5
            if wants_number and re.search(r"\d+(?:[.,]\d+)?(?:\s*%|\s*đồng|\s*triệu|\s*ngày|\s*tháng|\s*năm)?", sent, re.IGNORECASE):
                score += 3.5
            score += max(0.0, 1.2 - idx * 0.20)
            scored_sentences.append((score, f"[{idx}] {sent}"))

    out_lines: List[str] = []
    if matched_sections:
        out_lines.extend(matched_sections[:4])
    if scored_sentences and len(out_lines) < max_sentences + 1:
        scored_sentences.sort(key=lambda item: item[0], reverse=True)
        for _, s in scored_sentences[:max_sentences]:
            bullet = f"  • {s}"
            if bullet not in out_lines:
                out_lines.append(bullet)

    return "\n".join(out_lines) if out_lines else None


def _build_instant_followup_suggestions(
    query: str,
    citations: List[Dict[str, Any]],
    context_chunks: List[Dict[str, Any]],
) -> List[str]:
    """
    Tự động sinh 3 câu hỏi gợi ý tiếp theo sát nội dung tài liệu trong < 0.5ms
    mà không bắt LLM phải tốn 80–120 tokens gõ thêm ở cuối câu trả lời.
    """
    suggestions: List[str] = []
    q_folded = _fold_vn(query)
    has_local_citations = any(c.get("source_type") == "document" for c in (citations or []))

    doc_name = citations[0].get("document_name") if has_local_citations else None
    sample_raw = "\n".join(str(ch.get("content") or "")[:600] for ch in (context_chunks or [])[:3])
    sample_folded = f"{_fold_vn(doc_name or '')} {_fold_vn(sample_raw)}"

    is_vocab_doc = bool(
        re.search(
            r"\b(?:tu\s+vung|3000\s+tu|tieng\s+anh|tieng\s+nhat|english|vocabulary|mimikara|jlpt|n[1-5]|kanji|hiragana|katakana|phien\s+am)\b",
            sample_folded,
        )
        or (re.search(r"/[^/\n]{2,18}/", sample_raw) and re.search(r"\b(?:n|v|adj|adv|prep|pron)\.", sample_raw))
    )
    is_policy_doc = bool(
        re.search(
            r"\b(?:quy\s+dinh|dieu\s+khoan|noi\s+quy|hop\s+dong|quy\s+che|luat|nghi\s+dinh|thong\s+tu|hoc\s+bong|che\s+tai|ngoai\s+le|bao\s+luu)\b",
            sample_folded,
        )
    )
    is_math_doc = bool(
        re.search(
            r"\b(?:hang\s+dang\s+thuc|phuong\s+trinh|bat\s+dang\s+thuc|bieu\s+thuc|dinh\s+ly|hinh\s+hoc|dai\s+so|toan|cong\s+thuc|tam\s+giac|duong\s+tron)\b",
            sample_folded,
        )
    )
    is_tech_doc = bool(
        re.search(
            r"\b(?:api|rag|llm|vector|bm25|pipeline|kien\s+truc|database|sql|python|docker|server|thuat\s+toan|framework|microservice)\b",
            sample_folded,
        )
    )
    is_numeric_doc = bool(
        re.search(
            r"\b(?:doanh\s+thu|chi\s+phi|loi\s+nhuan|lai\s+suat|ngan\s+sach|kpi|bao\s+cao\s+tai\s+chinh)\b|\.xlsx?\b|\.csv\b",
            sample_folded,
        )
    )

    # 1. Chỉ trích xuất tiêu đề Chương/Bài/Điều/Mục sạch (không chứa xuống dòng, không chứa mảnh toán lỗi)
    if has_local_citations:
        for ch in (context_chunks or [])[:4]:
            txt = str(ch.get("content") or "")
            for m in re.finditer(
                r"(?:^|\n)[ \t]*(?:#{1,4}[ \t]*)?((?:(?:Chương|Bài|Phần|Điều|Mục)[ \t]+(?:[IVXLCDM]{1,5}|\d{1,3}))|(?:\d{1,2}\.[ \t]+[^\n:=]{5,44}))(?:[ \t]*[:.\-][ \t]*([^\n]{4,52}))?",
                txt,
                re.UNICODE,
            ):
                sec_label = re.sub(r"\s+", " ", m.group(1)).strip(" :.,;-")
                raw_title = (m.group(2) or "").strip(" :.-")
                # Tránh cắt cụt số thập phân kiểu 'GPA từ 3.60' hoặc '8.000.000': chỉ cắt ở dấu chấm câu có khoảng trắng theo sau
                sec_title = re.sub(r"\s+", " ", re.split(r"\.\s+|\n", raw_title)[0]).strip(" :.,;-")
                combined_sec = f"{sec_label} {sec_title}".strip()
                alpha_chars = sum(1 for c in combined_sec if c.isalpha())
                if (
                    "\n" in sec_label
                    or alpha_chars < 6
                    or alpha_chars < len(combined_sec.replace(" ", "")) * 0.45
                    or len(sec_label) > 54
                    or _fold_vn(sec_label) in q_folded
                    or re.search(r"(?:FALSE|TRUE|hiển thị thông báo|trả về|nhập lại|email không|^ta\s+có\b|^bài\s*\d+\s*:\s*cho\b|=)", combined_sec, re.IGNORECASE)
                ):
                    continue
                if is_policy_doc:
                    cand = (
                        f"{sec_label} ({sec_title}) quy định cụ thể những gì?"
                        if sec_title and len(sec_title) <= 44
                        else f"Nội dung chi tiết của {sec_label} gồm những gì?"
                    )
                elif is_math_doc:
                    cand = (
                        f"{sec_label}: {sec_title} gồm những công thức và dạng bài tập nào?"
                        if sec_title and len(sec_title) <= 44
                        else f"Các công thức và ví dụ minh họa cho {sec_label} là gì?"
                    )
                else:
                    cand = (
                        f"Nội dung chi tiết của {sec_label} ({sec_title}) gồm những gì?"
                        if sec_title and len(sec_title) <= 44
                        else f"Nội dung chi tiết của {sec_label} gồm những gì?"
                    )
                if cand not in suggestions:
                    suggestions.append(cand)
                if len(suggestions) >= 2:
                    break
            if len(suggestions) >= 2:
                break

    if is_vocab_doc:
        defaults = [
            f"Lấy 8 từ vựng tiêu biểu kèm phiên âm, nghĩa và câu ví dụ từ {doc_name}" if doc_name else "Lấy 8 từ vựng tiêu biểu kèm ví dụ minh họa",
            "Phân biệt cách dùng và đặt câu ví dụ thực tế cho các từ vừa nêu",
            "Tạo 5 câu hỏi trắc nghiệm ôn tập từ vựng từ nội dung vừa trao đổi",
        ]
    elif is_policy_doc:
        defaults = [
            f"Có điều kiện ngoại lệ hoặc lưu ý quan trọng nào khác trong {doc_name} không?" if doc_name else "Có trường hợp ngoại lệ hay lưu ý thực tế nào cần chú ý không?",
            "Hãy tóm tắt các quy định chính thành bảng hoặc gạch đầu dòng ngắn gọn",
            "Nêu ví dụ tình huống áp dụng cụ thể cho các điều kiện trên",
        ]
    elif is_math_doc:
        defaults = [
            f"Tổng hợp đầy đủ các công thức trọng tâm và lưu ý biến đổi trong {doc_name}" if doc_name else "Tổng hợp đầy đủ các công thức trọng tâm và mẹo biến đổi nhanh",
            "Phân loại các dạng bài tập thường gặp kèm phương pháp giải và ví dụ mẫu",
            "Đưa ra 3 bài tập tự luyện theo chuyên đề trên kèm đáp án chi tiết",
        ]
    elif is_tech_doc:
        defaults = [
            f"Phân tích ưu nhược điểm và các thành phần cốt lõi trong {doc_name}" if doc_name else "Phân tích ưu nhược điểm và cách tối ưu kiến trúc vừa nêu",
            "Sơ đồ hóa quy trình hoạt động từng bước bằng gạch đầu dòng ngắn gọn",
            "Tóm tắt các công nghệ và thông số chính thành bảng so sánh",
        ]
    elif is_numeric_doc:
        defaults = [
            f"Tổng hợp các chỉ số và con số nổi bật nhất trong {doc_name}" if doc_name else "Tổng hợp các chỉ số và con số nổi bật nhất từ dữ liệu trên",
            "So sánh chênh lệch hoặc xu hướng giữa các nhóm dữ liệu liên quan",
            "Tóm tắt thành bảng số liệu gọn kèm nhận xét chính",
        ]
    else:
        defaults = [
            "Hãy tóm tắt các ý chính liên quan thành bảng hoặc gạch đầu dòng ngắn gọn",
            "Giải thích chi tiết hơn kèm ví dụ minh họa cho nội dung vừa trao đổi",
            "Tạo 5 câu hỏi trắc nghiệm nhanh từ nội dung vừa trao đổi",
        ]
    for d in defaults:
        if len(suggestions) >= 3:
            break
        if _fold_vn(d) not in q_folded and d not in suggestions:
            suggestions.append(d)

    return suggestions[:3]


def _resolve_sampling_options(
    query: str,
    num_ctx: int,
    max_predict: int,
    image_base64: Optional[str] = None,
    estimated_input_tokens: int = 0,
) -> Dict[str, Any]:
    """
    Tinh chỉnh temperature/top_p và co giãn động KV-Cache (num_ctx / num_predict)
    theo độ dài thực tế của ngữ cảnh để giảm VRAM trên RTX 3050 và tăng tốc sinh token.
    """
    q_clean = (query or "").strip()
    word_cnt = len(q_clean.split())
    is_precise = bool(
        image_base64
        or _FACTUAL_LOW_TEMP_RE.search(q_clean)
        or word_cnt <= 5
    )
    is_short_lookup = (
        word_cnt <= 8
        and not _GLOBAL_SUMMARY_CUE_RE.search(q_clean)
        and not _LAB_STEPS_CUE_RE.search(q_clean)
        and not _COMPARE_CUE_RE.search(q_clean)
    )

    if image_base64:
        dyn_predict = 512
    elif is_short_lookup:
        dyn_predict = min(max_predict, 520)
    else:
        dyn_predict = min(max_predict, 1536)

    if estimated_input_tokens > 0:
        needed = estimated_input_tokens + dyn_predict + 192
        if needed <= 1536:
            dyn_ctx = 1536
        elif needed <= 2048:
            dyn_ctx = 2048
        elif needed <= 3072:
            dyn_ctx = 3072
        else:
            dyn_ctx = num_ctx
        dyn_ctx = min(num_ctx, dyn_ctx)
    else:
        dyn_ctx = num_ctx

    return {
        "num_predict": dyn_predict,
        "temperature": 0.20 if is_precise else 0.45,
        "top_p": 0.80 if is_precise else 0.90,
        "repeat_penalty": 1.18,
        "num_ctx": dyn_ctx,
    }


def _build_dynamic_system_prompt(
    query: str,
    has_local: bool,
    has_web: bool,
    image_base64: Optional[str] = None,
) -> str:
    """Tạo system prompt tự nhiên, súc tích và linh hoạt theo ý định câu hỏi."""
    q_clean = (query or "").strip()
    is_short_lookup = len(q_clean.split()) <= 5 and not _GLOBAL_SUMMARY_CUE_RE.search(q_clean) and not _LAB_STEPS_CUE_RE.search(q_clean)

    sections: List[str] = [
        "Bạn là Motivo AI — trợ lý tri thức cá nhân thông minh, diễn đạt tiếng Việt tự nhiên, đầy đủ và chuẩn xác.\n\n"
        "NGUYÊN TẮC TRẢ LỜI:\n"
        "- Trả lời thẳng vào nội dung câu hỏi ngay từ câu đầu tiên; TUYỆT ĐỐI KHÔNG lặp lại nguyên văn câu hỏi ('Câu hỏi của bạn là...', 'Bạn đã hỏi...').\n"
        "- VIẾT 100% BẰNG TIẾNG VIỆT CÓ DẤU, ĐÚNG CHÍNH TẢ: Mọi tiêu đề và nội dung giải thích đều phải viết bằng tiếng Việt có dấu chuẩn xác (tuyệt đối KHÔNG tự chen chữ Hán giản thể Trung Quốc như '包括以下示例', '词', '示例', không viết sai chính tả kiểu 'CHUONG', 'GOCAO', 'DUONG THAT', 'Tác Liệu'); chỉ giữ nguyên từ vựng tiếng Nhật/Anh gốc của tài liệu khi trích dẫn ví dụ.\n"
        "- CHỈ BÁM SÁT NGUỒN (GROUNDED - ZERO FABRICATION): Giữ nguyên số liệu, công thức và điều kiện đúng 100% theo `[Tài liệu n]` (ví dụ: nếu nguồn ghi `1/OH² = 1/OA² + 1/OB²`, giữ chính xác công thức nghịch đảo bình phương đó, không tự đổi sai). TUYỆT ĐỐI KHÔNG tự bịa thêm ví dụ minh họa, tên riêng lạ hay giải hệ phương trình giả nếu nguồn không có và người dùng không hỏi.\n"
        "- BẮT BUỘC TRẢ LỜI ĐẦY ĐỦ MỌI VẾ CỦA CÂU HỎI: Nếu câu hỏi có nhiều vế hoặc mục tài liệu có nhiều trường hợp (a, b, c, 1, 2, 3...), hãy trình bày đủ mọi mục dưới dạng đề mục rõ ràng, không bỏ sót hay cắt ngang giữa chừng.\n"
        "- TUYỆT ĐỐI KHÔNG chia câu trả lời theo kiểu tách rời 'Tài liệu 1: ... Tài liệu 2: ...', KHÔNG dùng tiêu đề `### [1]` hay `**[1]`, và KHÔNG lặp lại cùng một định nghĩa nhiều lần. Luôn tổng hợp thành MỘT câu trả lời mạch lạc thống nhất và gắn nhãn `[1]`, `[2]` ở cuối ý.\n"
        "- CHỈ TRẢ LỜI ĐÚNG CHỦ ĐỀ ĐƯỢC HỎI: Bỏ qua hoàn toàn các đoạn mục không liên quan nằm lẫn ở trang kế bên, và KHÔNG lặp lại công thức ở cuối câu trả lời.\n"
        "- KHÔNG chép chuỗi OCR lỗi kiểu `( ) 2 y ax a = ≠` hay `tan{α}`; luôn chuẩn hóa sạch thành `y = ax² (a ≠ 0)` hoặc `a = tan(α)`.\n"
        "- TUYỆT ĐỐI KHÔNG tự bịa ra định dạng 'Câu Hỏi ÔN TẬP', 'Câu 1:', 'Đáp Án:' khi người dùng chỉ đang hỏi thông tin bình thường.\n"
        "- Nếu kho tài liệu KHÔNG chứa thông tin được hỏi: nói rõ 'Tài liệu trong kho tri thức của bạn không chứa thông tin về [chủ đề].', sau đó giải đáp ngắn gọn bằng kiến thức chuẩn xác (không gắn [1], [2] giả)."
    ]

    if is_short_lookup and not has_web:
        sections.append(
            "- PHONG CÁCH TRA CỨU NHANH: Đi thẳng vào kết quả trong 1–4 câu hoặc gạch đầu dòng ngắn gọn, đúng trọng tâm."
        )
    if _COMPARE_CUE_RE.search(q_clean):
        sections.append(
            "- KHI SO SÁNH / ĐỐI CHIẾU: Trình bày bảng Markdown đối chiếu tiêu chí rõ ràng trước, sau đó tóm tắt điểm khác biệt cốt lõi và khuyến nghị."
        )
    if has_local and _LAB_STEPS_CUE_RE.search(q_clean):
        sections.append(
            "- KHI HƯỚNG DẪN THỰC HÀNH: Nêu mục tiêu ngắn gọn, đánh số liên tục 'Bước 1:', 'Bước 2:'... đủ quy trình, rõ lệnh/thao tác cụ thể, không lặp lại ý giữa các bước."
        )
    if has_local and _GLOBAL_SUMMARY_CUE_RE.search(q_clean):
        sections.append(
            "- TỔNG HỢP TOÀN TÀI LIỆU: Đây là yêu cầu tóm tắt / giới thiệu nội dung nguồn đang có trong kho — TUYỆT ĐỐI KHÔNG trả lời 'không chứa thông tin về chủ đề tóm tắt nội dung'. Hãy trình bày cấu trúc rõ ràng gồm: (1) Chủ đề & mục tiêu chính của tài liệu, (2) Các phần kiến thức / lý thuyết trọng tâm, (3) Các dạng bài tập / nội dung thực hành tiêu biểu; bám sát đúng tên mục trong `[CÂY MỤC LỤC]` và các nguồn, gắn nhãn `[1]`, `[2]` ở cuối mỗi ý (KHÔNG bắt đầu dòng bằng `[Tài liệu n]:`, và TUYỆT ĐỐI KHÔNG tự đếm số khối trích `[Tài liệu 1..N]` để suy diễn thành 'tài liệu chia làm N phần')."
        )
    if has_web:
        sections.append(
            "- NGUỒN INTERNET: Tổng hợp các nguồn web thành MỘT câu trả lời thống nhất hoàn chỉnh (không liệt kê rời rạc '[1]: ... [2]: ...'); nêu trực tiếp số liệu/ngày giờ nếu có."
        )
    if image_base64:
        sections.append(
            "- ẢNH ĐÍNH KÈM: Đọc kỹ chữ, số, công thức hoặc sơ đồ trong ảnh và trả lời trực diện câu hỏi."
        )

    sections.append(
        "ĐỊNH DẠNG:\n"
        "- Sử dụng Markdown sạch (tiêu đề `###`, in đậm từ khóa, gạch đầu dòng thoáng mắt cho danh sách/từ vựng). Viết công thức toán bằng chữ/ký hiệu phổ thông sạch sẽ như `150.000.000 × (1 + 0,068)^5 = 208.423.902,12 đồng`; TUYỆT ĐỐI KHÔNG dùng cú pháp LaTeX (`\\boxed{...}`, `\\(...\\)`, `\\[...\\]`) và KHÔNG chép lại tên biến Python.\n"
        "- Dừng ngay sau khi trả lời xong đầy đủ câu hỏi chính; KHÔNG viết câu xã giao thừa ở cuối ('Nếu bạn cần thêm thông tin..., xin vui lòng cung cấp chi tiết hơn.') và KHÔNG viết mục `---GỢI Ý TIẾP THEO---`."
    )
    return "\n\n".join(sections)


def _prepare_rag_prompts_and_citations(
    query: str,
    context_chunks: List[Dict[str, Any]],
    web_sources: Optional[List[Dict[str, Any]]] = None,
    image_base64: Optional[str] = None,
    max_context_tokens: Optional[int] = None,
) -> tuple[str, str, List[Dict[str, Any]]]:
    if max_context_tokens is None:
        max_context_tokens, _, _, _ = _resolve_llm_runtime_budget()
    context_text = ""
    citations: List[Dict[str, Any]] = []
    included_local_chunks: List[Dict[str, Any]] = []
    used_tokens = 0
    seen_doc_tails: Dict[str, str] = {}

    for chunk in context_chunks:
        ref_id = len(citations) + 1
        page_label = chunk.get("page_label") or (
            f"Trang {chunk['page_number']}" if chunk.get("page_number") is not None else ""
        )
        ver_num = int(chunk.get("version_number") or 1)
        eff_date = chunk.get("effective_date")
        meta_parts: List[str] = []
        if ver_num > 1:
            meta_parts.append(f"Phiên bản v{ver_num}")
        if eff_date:
            meta_parts.append(f"Hiệu lực: {eff_date}")
        if page_label:
            meta_parts.append(page_label)
        page_suffix = f" ({' · '.join(meta_parts)})" if meta_parts else ""
        prompt_doc_name = re.sub(r"^\[[^\]]+\]_?", "", str(chunk.get("document_name") or "")).strip() or str(chunk.get("document_name") or "")
        header = f"\n--- [Tài liệu {ref_id}]: {prompt_doc_name}{page_suffix} ---\n"
        raw_body = _strip_raw_latex_math(decode_symbol_pua_text(str(chunk.get("content", ""))))
        doc_key = str(chunk.get("document_id") or "")
        deduped_body = (
            _deduplicate_chunk_overlap(seen_doc_tails[doc_key], raw_body)
            if doc_key and doc_key in seen_doc_tails
            else raw_body
        )
        is_global_sum_prompt = bool(_GLOBAL_SUMMARY_CUE_RE.search(query or ""))
        if is_global_sum_prompt and len(context_chunks) >= 6 and ref_id > 2 and not deduped_body.startswith("[CÂY MỤC LỤC") and len(deduped_body) > 460:
            # Khi tóm tắt toàn tài liệu nhiều phần, giữ nguyên Mục lục [1] và Phần mở đầu/Lý thuyết [2], nén gọn các phần sau ~460 ký tự để bao quát cả tài liệu trong ngân sách token
            prompt_body = _build_word_boundary_preview(deduped_body, 460)
        else:
            prompt_body = deduped_body
        focused_excerpt = _extract_tabular_match_excerpt(query, prompt_body)
        body = (
            f"[Khớp trực tiếp]: {focused_excerpt}\n{prompt_body}"
            if focused_excerpt
            else prompt_body
        )
        block = f"{header}{body}\n"
        block_tokens = _estimate_tokens(block)

        if citations and used_tokens + block_tokens > max_context_tokens:
            break
        if not citations and block_tokens > max_context_tokens:
            # Đảm bảo Tài liệu 1 luôn nằm gọn trong cửa sổ ngữ cảnh
            max_chars = max(800, int(max_context_tokens * 1.4))
            body = body[:max_chars]
            block = f"{header}{body}\n"
            block_tokens = _estimate_tokens(block)

        if doc_key:
            seen_doc_tails[doc_key] = raw_body
        context_text += block
        used_tokens += block_tokens
        snippet_src = focused_excerpt if focused_excerpt else raw_body
        full_citation_text = (raw_body or deduped_body or "").strip()
        if len(full_citation_text) > 2800:
            full_citation_text = _build_word_boundary_preview(full_citation_text, 2800)
        citations.append({
            "ref_id": ref_id,
            "source_type": "document",
            "document_id": chunk["document_id"],
            "document_name": chunk["document_name"],
            "page_number": chunk.get("page_number"),
            "page_label": page_label or None,
            "chunk_index": chunk.get("chunk_index"),
            "snippet": _build_word_boundary_preview(snippet_src, 320),
            "full_text": full_citation_text,
        })
        included_local_chunks.append(chunk)

    for source in (web_sources or []):
        ref_id = len(citations) + 1
        raw_title = (source.get("title") or "").strip()
        url = (source.get("url") or "").strip()
        domain = ""
        if url:
            try:
                from urllib.parse import urlparse
                domain = urlparse(url).netloc.replace("www.", "")
            except Exception:
                domain = ""

        # Tạo tiêu đề nguồn web rõ ràng, tránh generic "Web" hay "Nguồn Web"
        if not raw_title or raw_title.lower() in {"web", "nguồn web"}:
            clean_title = domain or "Trang web tham khảo"
        elif domain and domain.lower() not in raw_title.lower():
            clean_title = f"{raw_title} ({domain})"
        else:
            clean_title = raw_title

        snippet_text = str(source.get("snippet", ""))
        block = f"\n--- [Nguồn web {ref_id}]: {clean_title} ---\n{snippet_text}\n"
        block_tokens = _estimate_tokens(block)
        if citations and used_tokens + block_tokens > max_context_tokens:
            break

        context_text += block
        used_tokens += block_tokens
        citations.append({
            "ref_id": ref_id,
            "source_type": "web",
            "document_name": clean_title,
            "title": clean_title,
            "url": url,
            "snippet": _build_word_boundary_preview(snippet_text, 320),
            "full_text": snippet_text.strip(),
        })

    has_local = any(c["source_type"] == "document" for c in citations)
    has_web = any(c["source_type"] == "web" for c in citations)

    system_prompt = _build_dynamic_system_prompt(query, has_local, has_web, image_base64)
    is_section_ask = bool(
        re.search(
            r"^(?:nội\s+dung|tóm\s+tắt|giải\s+thích).{0,25}(?:chương|phần|mục|bài|vấn\s+đề)\b",
            query or "",
            re.IGNORECASE | re.UNICODE,
        )
    )
    is_summary_ask = bool(_GLOBAL_SUMMARY_CUE_RE.search(query or ""))
    pinpointed = "" if (is_section_ask or is_summary_ask) else _extract_pinpointed_answer_sentences(query, included_local_chunks) if has_local else None
    pinpoint_block = (
        f"\n🎯 [TRÍCH ĐOẠN TRỌNG TÂM KHỚP CÂU HỎI NHẤT (ưu tiên trả lời chính xác từ thông tin này)]:\n{pinpointed}\n"
        if pinpointed
        else ""
    )

    if not has_local and not has_web:
        user_prompt = (
            f"Câu hỏi của người dùng: {query}\n\n"
            "LƯU Ý ĐẶC BIỆT: Tài liệu trong kho tri thức của người dùng KHÔNG chứa thông tin về câu hỏi này.\n"
            "1. Hãy thông báo rõ ràng cho người dùng biết điều đó (ví dụ: 'Tài liệu trong kho tri thức của bạn không chứa thông tin về...').\n"
            "2. Sau đó, giải đáp câu hỏi của người dùng bằng kiến thức chuẩn xác, đầy đủ của bạn.\n"
            "3. TUYỆT ĐỐI KHÔNG gắn bất kỳ nhãn trích dẫn tài liệu nào như [1], [2], [Tài liệu 1]."
        )
    elif has_web and not has_local:
        user_prompt = (
            f"Dưới đây là các kết quả tìm kiếm trên Internet:\n{context_text}\n"
            f"\nCâu hỏi/Yêu cầu của người dùng: {query}\n"
            "\nHãy tổng hợp các nguồn trên thành một bài giải đáp/hướng dẫn hoàn chỉnh, gắn nhãn trích dẫn [1], [2] tương ứng:"
        )
    elif has_local and not has_web:
        same_doc_note = ""
        doc_ids_in_cites = {c.get("document_id") for c in citations if c.get("document_id")}
        if len(doc_ids_in_cites) == 1 and len(citations) > 1 and is_summary_ask:
            same_doc_note = (
                f"\n(Lưu ý: Toàn bộ [Tài liệu 1]..[{len(citations)}] ở trên là các phần của CÙNG MỘT TÀI LIỆU "
                f"'{citations[0]['document_name']}'. Hãy viết MỘT bài tóm tắt thống nhất theo các bài/chương thực tế trong mục lục, "
                "TUYỆT ĐỐI KHÔNG chia theo số '[1]', '[2]' hay viết 'tài liệu đầu tiên / tài liệu thứ hai'.)\n"
            )
        user_prompt = (
            f"Dưới đây là các tài liệu trong kho tri thức của người dùng:\n{context_text}"
            f"{pinpoint_block}{same_doc_note}\n"
            f"Câu hỏi/Yêu cầu của người dùng: {query}\n"
            "\nHãy đối chiếu tài liệu và trả lời trực diện, đúng trọng tâm câu hỏi, gắn nhãn trích dẫn [1], [2]... tương ứng:"
        )
    else:
        user_prompt = (
            f"Dưới đây là các nguồn tham khảo (tài liệu cá nhân và web):\n{context_text}"
            f"{pinpoint_block}\n"
            f"Câu hỏi/Yêu cầu của người dùng: {query}\n"
            "\nHãy trả lời trực tiếp, đúng trọng tâm câu hỏi, gắn nhãn trích dẫn tương ứng [1], [2]...:"
        )
    if image_base64:
        user_prompt += (
            "\n\nẢnh được gửi kèm trực tiếp trong tin nhắn này. Hãy quan sát ảnh, đọc các tiêu đề/chữ/số "
            "quan trọng và trả lời đúng trọng tâm câu hỏi; không nói rằng ảnh chưa được gửi."
        )

    return system_prompt, user_prompt, citations
