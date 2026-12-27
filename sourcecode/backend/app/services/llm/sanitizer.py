"""Chuẩn hóa văn bản đầu ra RAG: giải mã font Symbol PUA, làm sạch LaTeX, kiểm soát trích dẫn và định dạng Markdown."""
import re
from typing import Dict, List

_SYMBOL_PUA_MAP = str.maketrans({
    "\uf022": "∀",
    "\uf024": "∃",
    "\uf028": "(",
    "\uf029": ")",
    "\uf02a": "×",
    "\uf02b": "+",
    "\uf02d": "-",
    "\uf02f": "/",
    "\uf03a": ":",
    "\uf03b": ";",
    "\uf03c": "<",
    "\uf03d": "=",
    "\uf03e": ">",
    "\uf044": "Δ",
    "\uf05b": "[",
    "\uf05d": "]",
    "\uf05e": "⊥",
    "\uf061": "α",
    "\uf062": "β",
    "\uf067": "γ",
    "\uf064": "δ",
    "\uf066": "φ",
    "\uf070": "π",
    "\uf071": "θ",
    "\uf073": "σ",
    "\uf077": "ω",
    "\uf07b": "{",
    "\uf07c": "|",
    "\uf07d": "}",
    "\uf0a2": "′",
    "\uf0a3": "≤",
    "\uf0a5": "∞",
    "\uf0a7": "•",
    "\uf0a8": "•",
    "\uf0ae": "→",
    "\uf0b0": "°",
    "\uf0b1": "±",
    "\uf0b3": "≥",
    "\uf0b4": "×",
    "\uf0b8": "÷",
    "\uf0b9": "≠",
    "\uf0ba": "≡",
    "\uf0bb": "≈",
    "\uf0ce": "∈",
    "\uf0cf": "∉",
    "\uf0db": "⇔",
    "\uf0de": "⇒",
    "\uf0e9": "[",
    "\uf0ea": "[",
    "\uf0eb": "[",
    "\uf0ec": "{",
    "\uf0ed": "{",
    "\uf0ee": "{",
    "\uf0ef": "|",
    "\uf0f9": "]",
    "\uf0fa": "]",
    "\uf0fb": "]",
})


def decode_symbol_pua_text(text: str) -> str:
    """
    Giải mã ký tự font MS Word Symbol/Wingdings (vùng PUA \\uf020-\\uf0ff)
    thành ký hiệu toán học chuẩn (=, +, π, ≤, ≥, ⇔...) và gom dòng công thức bị xẻ dọc.
    """
    if not text:
        return ""
    cleaned = text.replace("\xa0", " ").translate(_SYMBOL_PUA_MAP)
    cleaned = re.sub(r"[\uf000-\uf0ff]", "", cleaned)

    # Gom các chuỗi >= 3 dòng cực ngắn (<= 4 ký tự) do PyMuPDF tách từng ký tự công thức thành 1 dòng đọc được,
    # đồng thời bỏ khoảng trắng thụt đầu dòng >= 3 dấu cách (tránh tạo Markdown code block ngoài ý muốn).
    lines = cleaned.splitlines()
    out_lines: List[str] = []
    short_buf: List[str] = []
    for ln in lines:
        s = re.sub(r"[ \t]{2,}", " ", ln.strip())
        if 0 < len(s) <= 4 and not re.match(r"^(?:[A-ZĐÂĂÊÔƠƯ]{2,}|Trang|\d+\.)$", s):
            short_buf.append(s)
        else:
            if len(short_buf) >= 3:
                out_lines.append(" ".join(short_buf))
            elif short_buf:
                out_lines.extend(short_buf)
            short_buf = []
            out_lines.append(s)
    if len(short_buf) >= 3:
        out_lines.append(" ".join(short_buf))
    elif short_buf:
        out_lines.extend(short_buf)
    joined = "\n".join(out_lines)
    # Gom hệ phương trình/điều kiện dấu ngoặc nhọn 3 dòng bị tách dọc do PDF sort=True:
    # `{ x > 0 \n - Thuộc góc phần tư I: { và a1 ≠ a2 \n { y > 0` -> `- Thuộc góc phần tư I: { x > 0 ; y > 0 } và a1 ≠ a2`
    joined = re.sub(
        r"(?m)^\{\s*([^\n]{2,48})\n([^\n]*?)\{\s*([^\n]*)\n\{\s*([^\n]{2,48})\s*\.?$",
        lambda m: f"{m.group(2).rstrip()} {{ {m.group(1).strip()} ; {m.group(4).strip()} }}"
        + (f" {m.group(3).strip()}" if m.group(3).strip() else ""),
        joined,
    )
    return joined


def _strip_raw_latex_math(text: str) -> str:
    """Chuyển đổi các lệnh LaTeX thô (\\frac, \\sqrt, \\pi, \\approx, ^{}, _{}) sang văn bản/Unicode dễ đọc."""
    if not text:
        return ""
    res = text
    res = re.sub(r"\\boxed\{([^{}]+)\}", r"**\1**", res)
    res = re.sub(r"\\text\{([^{}]+)\}", r"\1", res)
    res = re.sub(r"\\(?:left|right)\b", "", res)

    # Xử lý lặp \sqrt{...} và \frac{...}{...} từ trong ra ngoài (tối đa 4 vòng lồng nhau)
    for _ in range(4):
        prev = res
        res = re.sub(
            r"\\sqrt\{([^{}]+)\}",
            lambda m: f"√{m.group(1)}" if re.fullmatch(r"[\w.,]+", m.group(1).strip()) else f"√({m.group(1).strip()})",
            res,
        )
        res = re.sub(
            r"\\frac\{([^{}]+)\}\{([^{}]+)\}",
            lambda m: (
                f"{m.group(1).strip() if re.fullmatch(r'[\w.()√π]+', m.group(1).strip()) else '(' + m.group(1).strip() + ')'}"
                "/"
                f"{m.group(2).strip() if re.fullmatch(r'[\w.()√π]+', m.group(2).strip()) else '(' + m.group(2).strip() + ')'}"
            ),
            res,
        )
        if res == prev:
            break

    latex_tokens = (
        ("\\times", "×"),
        ("\\cdot", "·"),
        ("\\%", "%"),
        ("\\pi", "π"),
        ("\\approx", "≈"),
        ("\\pm", "±"),
        ("\\leq", "≤"),
        ("\\le", "≤"),
        ("\\geq", "≥"),
        ("\\ge", "≥"),
        ("\\neq", "≠"),
        ("\\ne", "≠"),
        ("\\Delta", "Δ"),
        ("\\triangle", "Δ"),
        ("\\angle", "∠"),
        ("\\parallel", "∥"),
        ("\\alpha", "α"),
        ("\\beta", "β"),
        ("\\gamma", "γ"),
        ("\\theta", "θ"),
        ("\\Leftrightarrow", "⇔"),
        ("\\Rightarrow", "⇒"),
        ("\\rightarrow", "→"),
        ("\\infty", "∞"),
        ("\\arctan", "arctan"),
        ("\\arcsin", "arcsin"),
        ("\\arccos", "arccos"),
        ("\\sin", "sin"),
        ("\\cos", "cos"),
        ("\\tan", "tan"),
        ("\\cot", "cot"),
        ("\\in", "∈"),
        ("\\perp", "⊥"),
        ("\\quad", " "),
        ("\\,", " "),
        ("\\;", " "),
        ("\\!", ""),
    )
    for k, v in latex_tokens:
        res = res.replace(k, v)

    res = res.replace("\\(", "").replace("\\)", "").replace("\\[", "").replace("\\]", "")
    res = res.replace("\\{", "{").replace("\\}", "}")
    res = re.sub(r"\\overline\{([^{}]+)\}", r"\1", res)
    res = re.sub(r"\b(sin|cos|tan|cot|arcsin|arccos|arctan|log)\s*\{([^{}]+)\}", r"\1(\2)", res)
    res = re.sub(r"\{([A-Za-z0-9αβγθΔπ]{1,3})\}", r"\1", res)
    res = re.sub(r"\^\{2\}|\^2(?![0-9])", "²", res)
    res = re.sub(r"\^\{3\}|\^3(?![0-9])", "³", res)
    res = re.sub(r"\^\{([^{}]+)\}", r"^\1", res)
    sub_digits = str.maketrans("0123456789", "₀₁₂₃₄₅₆₇₈₉")
    res = re.sub(
        r"(?<=[a-zA-Z])_\{([0-9]+)\}|(?<=[a-zA-Z])_([0-9])(?![0-9])",
        lambda m: (m.group(1) or m.group(2) or "").translate(sub_digits),
        res,
    )
    res = re.sub(r"_\{([^{}]+)\}", r"(\1)", res)
    res = re.sub(r"\(\s+([^()\n]{2,80}?)\s+\)", r"(\1)", res)
    res = re.sub(r"\(\s*\*\*([^*]+)\*\*\s*\)", r"**\1**", res)
    return res


def _sanitize_rag_output(answer: str, citations_count: int) -> str:
    """
    Hậu kiểm câu trả lời RAG (<0.2ms):
    1. Chuẩn hóa `[Tài liệu 1]`, `[Nguồn 1]`, `[Nguồn web 1]` về `[1]`.
    2. Loại bỏ cú pháp LaTeX thô (`\\boxed{...}`, `\\( ... \\)`, `\\[ ... \\]`) và tiêu đề prompt nội bộ nếu model 3B chép nhầm.
    3. Chuyển `[1]: Nội dung` đầu dòng về `- Nội dung [1]`.
    4. Loại bỏ trích dẫn giả `[n]` nằm ngoài phạm vi nguồn thực tế (`n > citations_count` hoặc `n <= 0`).
    5. Chuẩn hóa nhãn `---GỢI Ý TIẾP THEO---`.
    """
    if not answer:
        return ""
    text = answer

    # 0. Gỡ tiêu đề nội bộ, câu mở/chốt máy móc, dòng biến Sandbox/tên file bị rò và làm sạch LaTeX thô
    for zh_bad, vi_ok in (
        ("động词", "động từ"),
        ("danh词", "danh từ"),
        ("tính词", "tính từ"),
        ("từ词", "từ vựng"),
        ("副词", "phó từ (副詞)"),
        ("名词", "danh từ (名詞)"),
        ("动词", "động từ (動詞)"),
        ("形容词", "tính từ (形容詞)"),
        ("tính từ (形容詞)（形容詞）", "tính từ (形容詞)"),
        ("tính từ (形容詞)(形容詞)", "tính từ (形容詞)"),
        ("Tổng Hợp Toàn Tác Liệu", "Tổng hợp toàn bộ tài liệu"),
    ):
        text = text.replace(zh_bad, vi_ok)
    text = re.sub(r"[，,]?\s*包括以下示例\s*[:：]?", ", bao gồm các ví dụ tiêu biểu:", text)
    if citations_count > 0:
        text = re.sub(
            r'^\s*\[?\s*Tài\s+liệu\s+trong\s+kho\s+tri\s+thức\s+của\s+bạn\s+không\s+chứa\s+thông\s+tin\s+về\s+chủ\s+đề\s+["“]?tóm\s+tắt[^\n]*\]?\s*\n*',
            "",
            text,
            flags=re.IGNORECASE | re.UNICODE,
        )
    text = re.sub(
        r'(?im)^(?:Câu\s+hỏi\s+của\s+bạn\s+là|Bạn\s+đã\s+hỏi|Về\s+câu\s+hỏi)\s*[:：]?\s*["“]?[^\n]{4,260}?["”]?\s*(?:\n+|$)',
        "",
        text,
        flags=re.UNICODE,
    )
    text = re.sub(
        r"^(?:Để\s+đáp\s+lại\s+yêu\s+cầu\s+của\s+bạn[^\n]{0,180}:\s*\n+)",
        "",
        text,
        flags=re.IGNORECASE | re.UNICODE,
    )
    text = re.sub(
        r"(?im)^\s*#{0,4}\s*\*{0,2}\s*\[\s*(?:Tài\s*liệu|Nguồn(?:\s*web)?|Web)?\s*(\d{1,3})\s*\]\*{0,2}\s*$",
        "",
        text,
    )
    text = re.sub(
        r"(?im)^(?:#{1,4}\s*)?(?:KẾT\s*QUẢ\s*ĐÃ\s*KIỂM\s*CHỨNG\s*BẰNG\s*PYTHON\s*SANDBOX[^:\n]*|\[(?:DỮ\s*KIỆN\s*TOÁN\s*HỌC|SỐ\s*LIỆU\s*ĐỐI\s*CHIẾU)[^\]]*\]|Các\s+giá\s+trị\s+chính\s+xác\s+đã\s+tính\s*:[^\n]*|Đáp\s+số\s+cuối\s+cùng\s+chính\s+xác\s+tuyệt\s+đối\s*:[^\n]*|Kết\s+quả\s+chính\s+cuối\s+cùng\s*:[^\n]*)\s*\n*",
        "",
        text,
    )
    text = re.sub(
        r"(?im)^\s*(?:\[?\d{1,2}\]?\s*[._:-]*\s*)?_?[^\n]{2,90}\.(?:pdf|docx?|xlsx?|txt)\s*\(\s*Trang\s*\d+[^\)]*\)\s*(?:[-–]\s*\[?\d{1,2}\]?)?\s*(?:\n|$)",
        "",
        text,
    )
    for py_var, clean_lbl in (
        ("duong_sinh_l", "l"),
        ("V_non_cut", "V(nón cụt)"),
        ("V_non-cut", "V(nón cụt)"),
        ("S_xq_non_cut", "Sxq(nón cụt)"),
        ("S_xq_non-cut", "Sxq(nón cụt)"),
        ("S_tp_non_cut", "Stp(nón cụt)"),
        ("S_tp_non-cut", "Stp(nón cụt)"),
        ("C_day_tru", "C(hình trụ)"),
        ("S_xq_tru", "Sxq(hình trụ)"),
        ("V_tru", "V(hình trụ)"),
        ("S_tp_tru", "Stp(hình trụ)"),
        ("chenh_lech_V", "ΔV"),
        ("chenh_lech_phan_tram", "Tỷ lệ chênh lệch"),
        ("x2_cong_y2", "x² + y²"),
        ("x²_cong_y²", "x² + y²"),
        ("x3_tru_y3", "x³ - y³"),
        ("x³_tru_y³", "x³ - y³"),
        ("x3_cong_y3", "x³ + y³"),
        ("x³_cong_y³", "x³ + y³"),
        ("gia_tri_B", "Giá trị B"),
        ("gia_tri_A", "Giá trị A"),
        ("chenh_lech_tu", "Chênh lệch số từ"),
        ("so_tu_bai₁", "Số từ Bài 1"),
        ("so_tu_bai₂", "Số từ Bài 2"),
        ("so_tu_bai_1", "Số từ Bài 1"),
        ("so_tu_bai_2", "Số từ Bài 2"),
    ):
        text = re.sub(rf"\b{re.escape(py_var)}\b", clean_lbl, text)
    text = re.sub(r"\bso_tu_bai_(\d+)\b", r"Số từ Bài \1", text)
    text = _strip_raw_latex_math(text)

    # 1. Chuẩn hóa [Tài liệu [1]: ten_file (Trang X)] / [tài liệu [2]]: ten_file.pdf -> [1]
    # Lưu ý QUAN TRỌNG: Bắt buộc phải có dấu đóng ngoặc `]` hoặc tên file thật sự (.pdf/.xlsx/...), tuyệt đối KHÔNG ăn nhầm nội dung văn bản câu trả lời sau dấu `:`.
    text = re.sub(
        r'"?\[\s*(?:Tài\s*liệu|Nguồn(?:\s*web)?)\s*\[?\s*(\d{1,3})\s*\]?\s*[:\-]\s*[^\]\n"]{2,160}\]"?',
        r"[\1]",
        text,
        flags=re.IGNORECASE | re.UNICODE,
    )
    text = re.sub(
        r'"?\[\s*(?:Tài\s*liệu|Nguồn(?:\s*web)?)\s*\[?\s*(\d{1,3})\s*\]?\s*\]?\s*:\s*[^\n:]{1,120}\.(?:pdf|docx?|xlsx?|pptx?|txt|csv)(?:\s*\([^)\n]{1,50}\))?\s*[:\-–]*\s*',
        r"[\1]: ",
        text,
        flags=re.IGNORECASE | re.UNICODE,
    )
    text = re.sub(
        r'"?\[\s*(?:Tài\s*liệu|Nguồn(?:\s*web)?)\s*\[?\s*(\d{1,3})\s*\]?\s*\]?"?',
        r"[\1]",
        text,
        flags=re.IGNORECASE | re.UNICODE,
    )
    text = re.sub(
        r"\[\s*(\d{1,3})\s*\]\s+(?:mô\s+tả|đề\s+cập|nêu|cho\s+biết|liệt\s+kê)\s*(?:các\s+từ\s+như|cụ\s+thể|chi\s+tiết)?\s*",
        r"Nguồn [\1] nêu ",
        text,
        flags=re.IGNORECASE | re.UNICODE,
    )
    text = re.sub(
        r"\*{1,2}\s*(\[\d{1,3}\])\s*\*{0,2}",
        r"\1",
        text,
    )
    text = re.sub(
        r"(?m)^\s*\*{1,2}\s*(?=\[\d{1,3}\])",
        "",
        text,
    )
    text = re.sub(
        r"\n*\s*(?:Trích\s+dẫn\s+được\s+thực\s+hiện\s+dựa\s+trên\s+thông\s+tin|Hãy\s+đối\s+chiếu\s+tài\s+liệu)[^.\n]*\.?\s*$",
        "",
        text,
        flags=re.IGNORECASE | re.UNICODE,
    )
    text = re.sub(
        r"\b(?:từ|theo|trong|ở)\s+[Tt]ài\s+liệu\s*\[?(\d{1,2})\]?\s*[:.]?\s*",
        "",
        text,
    )
    text = re.sub(
        r"\b[Tt]ài\s+liệu\s*\[?(\d{1,2})\]?\s*:\s*",
        "",
        text,
    )
    text = re.sub(
        r"\b(?:Trong\s+)?[Tt]ài\s+liệu\s*\[?(\d{1,2})\]?\s+(?:mô\s+tả|đề\s+cập|nêu|cho\s+biết)\s*(?:rằng|cụ\s+thể|chi\s+tiết)?\s*(?:về\s+)?",
        r"",
        text,
    )
    text = re.sub(
        r"\(\s*(?:Trang\s*\d+\s*[-–,]?\s*)?[Tt]ài\s+liệu\s*\[?(\d{1,2})\]?\s*\)",
        r"[\1]",
        text,
    )
    text = re.sub(
        r"\(\s*Trang\s*\d+\s*[-–,]?\s*Tài\s*liệu\s*\d+\s*\)",
        "",
        text,
        flags=re.IGNORECASE,
    )
    # Dọn lại dòng chỉ đứng một mình [n] (kể cả sau khi chuẩn hóa '[Tài liệu n]: ...' -> '[n]') và chèn dấu cách nếu [n] dính sát chữ
    text = re.sub(r"(?im)^\s*#{0,4}\s*\*{0,2}\s*\[\s*\d{1,3}\s*\]\*{0,2}\s*[:.-]?\s*$", "", text)
    text = re.sub(r"(\[\d{1,3}\])(?=[A-Za-zÀ-Ỹà-ỹ])", r"\1 ", text)
    text = re.sub(
        r"\n*\s*Nếu\s+bạn\s+cần\s+thêm\s+thông\s+tin\s+cụ\s+thể[^.\n]{0,180}(?:chi\s+tiết\s+hơn|hỗ\s+trợ\s+thêm|cho\s+tôi\s+biết)[^.\n]*\.?\s*$",
        "",
        text,
        flags=re.IGNORECASE | re.UNICODE,
    )

    # 2. Xử lý trường hợp model nhỏ viết `[1]: ...` hoặc `[2]: ...` ở đầu dòng như danh sách liệt kê
    def _fix_leading_list_ref(match: re.Match) -> str:
        idx = int(match.group(1))
        body_part = match.group(2).strip()
        # Nếu phần sau bắt đầu trực tiếp bằng vị ngữ ('không đề cập...', 'không chứa...', 'nêu...'), bổ sung chủ ngữ 'Tài liệu' để câu không bị cụt
        if re.match(r"^(?:không\s+(?:đề\s+cập|chứa|dạy|có|quy\s+định)|đề\s+cập|cho\s+biết|quy\s+định)\b", body_part, re.IGNORECASE):
            body_part = f"Tài liệu {body_part}"
        if 1 <= idx <= citations_count:
            if f"[{idx}]" not in body_part:
                return f"- {body_part} [{idx}]"
            return f"- {body_part}"
        if citations_count == 1:
            return f"- {body_part} [1]" if "[1]" not in body_part else f"- {body_part}"
        return f"- {body_part}"

    text = re.sub(r"(?m)^\s*\[(\d{1,2})\]\s*:\s*(.+)$", _fix_leading_list_ref, text)

    # 3. Cắt các trích dẫn [n] hoặc ký hiệu giả [H1], [D1] vượt phạm vi nguồn thực tế (bảo toàn chỉ số mảng kiểu arr[0], dp[10])
    text = re.sub(r"(?m)^\s*\[[A-Za-z]\d{1,2}\]\s*", "", text)
    def _filter_citation(match: re.Match) -> str:
        idx = int(match.group(1))
        if 1 <= idx <= citations_count:
            return match.group(0)
        return ""

    text = re.sub(r"(?<![A-Za-z0-9_])\[(\d{1,3})\]", _filter_citation, text)
    text = re.sub(r" +([,.;:])", r"\1", text)
    text = re.sub(
        r"\n*\s*(?:Trích\s*Đoạn\s*Trọng\s*Tâm\s*Khớp\s*Câu\s*Hỏi\s*Nhất\s*:[\s\S]*?(?=\n---GỢI\s*Ý|\Z))",
        "",
        text,
        flags=re.IGNORECASE | re.UNICODE,
    )
    text = re.sub(
        r"\n*\s*(?:Câu\s*hỏi\s*/\s*Yêu\s*cầu\s+của\s+người\s+dùng\s*:|Câu\s*hỏi\s*/\s*Yêu\s*cầu\s+của\s+người\s+dùng\s+về[^\n]*đã\s+được\s+giải\s+đáp|Hãy\s+đối\s+chiếu\s+tài\s+liệu\s+và\s+trả\s+lời\s+trực\s+diện|🎯\s*\[TRÍCH\s+ĐOẠN)[\s\S]*$",
        "",
        text,
        flags=re.IGNORECASE | re.UNICODE,
    )
    text = re.sub(
        r"\n*\s*(?:Trích\s+dẫn\s+được\s+thực\s+hiện\s+dựa\s+trên\s+thông\s+tin\s+trong\s+tài\s+liệu|Hãy\s+đối\s+chiếu\s+tài\s+liệu)[^.\n]*\.?\s*$",
        "",
        text,
        flags=re.IGNORECASE | re.UNICODE,
    )

    # 3b. Khử lặp dòng/mục hoặc lặp cả đoạn tiêu đề `### ...` giống nhau do model nhỏ (3B) tự lặp lại ở cuối
    if "\n" in text:
        dedup_lines: List[str] = []
        seen_norm_lines: set[str] = set()
        seen_md_headings: set[str] = set()
        skip_dup_section = False
        for ln in text.splitlines():
            stripped_ln = ln.strip()
            if stripped_ln.startswith("---GỢI Ý TIẾP THEO---"):
                skip_dup_section = False
            if re.match(r"^#{2,4}\s+", stripped_ln):
                h_norm = re.sub(r"[\s#*:\-–.,;()]+", " ", stripped_ln.lower()).strip()
                if len(h_norm) >= 12 and h_norm in seen_md_headings:
                    skip_dup_section = True
                    continue
                skip_dup_section = False
                seen_md_headings.add(h_norm)
            elif skip_dup_section:
                continue
            if not stripped_ln:
                if dedup_lines and dedup_lines[-1] != "":
                    dedup_lines.append("")
                continue
            norm_ln = re.sub(r"\[\d+\]|từ\s+tài\s+liệu\s*\d+|\(\s*tài\s+liệu\s*\d+\s*\)", "", stripped_ln, flags=re.IGNORECASE)
            norm_ln = re.sub(r"[\s*#:\-–.,;()=+/]+", " ", norm_ln).strip().lower()
            is_heading_or_label = stripped_ln.startswith("#") or stripped_ln.endswith(":")
            if len(norm_ln) >= 12:
                is_exact_dup = len(norm_ln) >= 18 and norm_ln in seen_norm_lines
                is_clipped_dup = (
                    not is_heading_or_label
                    and len(norm_ln.split()) >= 5
                    and any(norm_ln in prev for prev in seen_norm_lines if len(prev) > len(norm_ln))
                )
                if is_exact_dup or is_clipped_dup:
                    continue
                seen_norm_lines.add(norm_ln)
            dedup_lines.append(ln)
        text = "\n".join(dedup_lines).strip()

    # 4. Xóa các tiêu đề rỗng (vd '### Tài liệu trích dẫn:') đứng trơ trọi cuối bài hoặc trước gợi ý
    text = re.sub(
        r"(?im)^\s*#{1,4}\s*(?:Tài\s+liệu\s+trích\s+dẫn|Nguồn\s+tham\s+khảo|Trích\s+dẫn)\s*:?\s*(?=\n*(?:---GỢI\s*Ý|\Z))",
        "",
        text,
    )

    # 5. Chuẩn hóa nhãn phân tách gợi ý và làm sạch tiền tố `[Gợi ý 1]` hoặc `Gợi ý 1:`
    text = re.sub(
        r"(?:---\s*\n\s*-{1,3}\s*GỢI\s*Ý\s*TIẾP\s*THEO\s*-{2,3}|-{2,3}\s*GỢI\s*Ý\s*TIẾP\s*THEO\s*-{2,3})",
        "---GỢI Ý TIẾP THEO---",
        text,
        flags=re.IGNORECASE | re.UNICODE,
    )
    if "---GỢI Ý TIẾP THEO---" in text:
        main_part, sug_part = text.split("---GỢI Ý TIẾP THEO---", 1)
        sug_part = re.sub(
            r"(?m)^(\s*[-*•]?\s*)(?:\[?\s*Gợi\s*ý\s*\d+\s*\]?\s*[:.-]?\s*)",
            r"\1",
            sug_part,
            flags=re.IGNORECASE,
        )
        text = f"{main_part.rstrip()}\n\n---GỢI Ý TIẾP THEO---\n{sug_part.strip()}"

    return text


def _build_word_boundary_preview(text: str, max_len: int = 320) -> str:
    """Rút gọn đoạn xem trước gọn gàng theo ranh giới từ/dòng mà không cắt ngang công thức hay chữ tiếng Việt."""
    clean = re.sub(r"\n{3,}", "\n\n", (text or "").strip())
    if len(clean) <= max_len:
        return clean
    sliced = clean[:max_len]
    cut = max(sliced.rfind("\n"), sliced.rfind(" "))
    if cut >= int(max_len * 0.55):
        sliced = sliced[:cut]
    return sliced.rstrip(" ,;:-") + "..."
