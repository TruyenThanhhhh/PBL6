"""Phân tích PDF toán học/chỉ số trên, loại header/footer lặp và OCR trang scan (RapidOCR / Tesseract / Ollama Vision)."""
import base64
import io
import logging
import re
from typing import Any, Dict, List, Optional

from app.config import OLLAMA_BASE_URL, VISION_MODEL
from app.services.document.common import _get_httpx, _resolve_doc_attr
from app.services.llm_service import resolve_available_vision_model

logger = logging.getLogger(__name__)

_RAPIDOCR_ENGINE: Any = None
_RAPIDOCR_CHECKED = False


def _get_pdf_ocr_page_limit() -> int:
    """Giới hạn số trang OCR theo hồ sơ phần cứng để không làm treo máy yếu."""
    try:
        from app.services.hardware_profile_service import get_active_profile_config
        profile_id = str(get_active_profile_config().get("id") or "balanced").lower()
    except Exception:
        profile_id = "balanced"
    if profile_id == "eco":
        return 5
    if profile_id == "performance":
        return 25
    return 12


def _get_rapidocr_engine() -> Any:
    global _RAPIDOCR_ENGINE, _RAPIDOCR_CHECKED
    if _RAPIDOCR_CHECKED:
        return _RAPIDOCR_ENGINE
    _RAPIDOCR_CHECKED = True
    try:
        from rapidocr_onnxruntime import RapidOCR  # type: ignore
        _RAPIDOCR_ENGINE = RapidOCR()
    except Exception:
        _RAPIDOCR_ENGINE = None
    return _RAPIDOCR_ENGINE


def _resolve_sync_ollama_vision_model() -> Optional[str]:
    try:
        resp = _get_httpx().get(f"{OLLAMA_BASE_URL}/api/tags", timeout=1.5)
        if resp.status_code != 200:
            return None
        models = [m.get("name") for m in resp.json().get("models", []) if m.get("name")]
        return resolve_available_vision_model(VISION_MODEL, models)
    except Exception:
        return None


def _ocr_via_ollama_vision(png_bytes: bytes, vision_model: Optional[str]) -> str:
    if not vision_model or not png_bytes:
        return ""
    try:
        b64_img = base64.b64encode(png_bytes).decode("ascii")
        resp = _get_httpx().post(
            f"{OLLAMA_BASE_URL}/api/chat",
            json={
                "model": vision_model,
                "messages": [
                    {
                        "role": "user",
                        "content": (
                            "Hãy đọc và chép lại nguyên văn toàn bộ chữ, số và bảng biểu có trong trang tài liệu này. "
                            "Giữ nguyên cấu trúc dòng/bảng, không thêm nhận xét."
                        ),
                        "images": [b64_img],
                    }
                ],
                "stream": False,
                "options": {"temperature": 0.1, "num_predict": 1200, "num_ctx": 2048},
            },
            timeout=45.0,
        )
        if resp.status_code == 200:
            return str(resp.json().get("message", {}).get("content") or "").strip()
    except Exception:
        logger.debug("Ollama Vision OCR failed on scanned page", exc_info=True)
    return ""


def _ocr_png_bytes(png_bytes: bytes, vision_model: Optional[str] = None) -> str:
    """Trích xuất chữ từ ảnh trang PDF bằng RapidOCR, Tesseract hoặc Ollama Vision cục bộ."""
    if not png_bytes:
        return ""

    rapid_engine = _resolve_doc_attr("_get_rapidocr_engine", _get_rapidocr_engine)()
    if rapid_engine is not None:
        try:
            res, _ = rapid_engine(png_bytes)
            if res:
                lines = [str(item[1]).strip() for item in res if len(item) >= 2 and str(item[1]).strip()]
                if lines:
                    return "\n".join(lines)
        except Exception:
            logger.debug("RapidOCR failed on scanned page", exc_info=True)

    try:
        import pytesseract  # type: ignore
        from PIL import Image

        with Image.open(io.BytesIO(png_bytes)) as img:
            for lang in ("vie+eng", "eng"):
                try:
                    txt = pytesseract.image_to_string(img, lang=lang).strip()
                    if txt:
                        return txt
                except Exception:
                    continue
    except ImportError:
        pass
    except Exception:
        logger.debug("Tesseract OCR failed on scanned page", exc_info=True)

    return _resolve_doc_attr("_ocr_via_ollama_vision", _ocr_via_ollama_vision)(png_bytes, vision_model)


_SUPERSCRIPT_CHAR_MAP = {
    "0": "⁰", "1": "¹", "2": "²", "3": "³", "4": "⁴",
    "5": "⁵", "6": "⁶", "7": "⁷", "8": "⁸", "9": "⁹",
    "n": "ⁿ", "+": "⁺", "-": "⁻",
}


def _extract_pdf_page_clean_text(page: Any) -> str:
    """
    Trích xuất text từng trang PDF có nhận diện dòng toán học & số mũ (MathType / Word Equation):
    - Trên trang thường (< 3 span mũ nhỏ): giữ nguyên `page.get_text("text", sort=True)` nhanh và an toàn cho bố cục nhiều cột.
    - Trên trang có công thức toán / số mũ nổi (`sz <= 0.72 * base_sz`): gom các span theo đường cơ sở `origin.y`
      rồi ghép chỉ số mũ nhỏ lên ngay sau cơ số (`A²`, `(A + B)²`, `x³`) thay vì bị `sort=True` đẩy lên dòng trên.
    """
    from app.services.llm_service import decode_symbol_pua_text

    try:
        raw_dict = page.get_text("dict")
    except Exception:
        return decode_symbol_pua_text(page.get_text("text", sort=True) or page.get_text("text") or "").strip()

    spans: List[Dict[str, Any]] = []
    for blk in (raw_dict.get("blocks") or []):
        if blk.get("type") != 0:
            continue
        for line in (blk.get("lines") or []):
            d_vec = line.get("dir", (1.0, 0.0))
            if abs(d_vec[0]) < 0.5:
                continue
            for sp in (line.get("spans") or []):
                raw_txt = decode_symbol_pua_text(sp.get("text") or "")
                if not raw_txt.strip():
                    continue
                x0, y0, x1, y1 = sp["bbox"]
                ox, oy = sp.get("origin") or (x0, y1)
                sz = float(sp.get("size") or max(y1 - y0, 8.0))
                spans.append({
                    "x0": float(x0), "y0": float(y0), "x1": float(x1), "y1": float(y1),
                    "ox": float(ox), "oy": float(oy), "sz": sz,
                    "txt": raw_txt.strip(),
                    "lead_ws": raw_txt[0].isspace(),
                    "trail_ws": raw_txt[-1].isspace(),
                    "yc": (float(y0) + float(y1)) * 0.5,
                })

    if not spans:
        return ""

    sizes = sorted(s["sz"] for s in spans if len(s["txt"]) >= 2)
    base_sz = sizes[len(sizes) // 2] if sizes else 11.0
    small_math_cnt = sum(1 for s in spans if s["sz"] <= base_sz * 0.72 and len(s["txt"]) <= 6)
    if small_math_cnt < 3:
        return decode_symbol_pua_text(page.get_text("text", sort=True) or page.get_text("text") or "").strip()

    normal_spans = [s for s in spans if s["sz"] > base_sz * 0.72 or len(s["txt"]) > 6]
    small_spans = [s for s in spans if not (s["sz"] > base_sz * 0.72 or len(s["txt"]) > 6)]

    normal_spans.sort(key=lambda s: (round(s["oy"], 1), s["x0"]))
    rows: List[Dict[str, Any]] = []
    tol = max(4.5, base_sz * 0.45)
    for sp in normal_spans:
        placed = False
        for r in reversed(rows):
            if abs(sp["oy"] - r["oy"]) <= tol:
                r["spans"].append(sp)
                r["y0"] = min(r["y0"], sp["y0"])
                r["y1"] = max(r["y1"], sp["y1"])
                placed = True
                break
        if not placed:
            rows.append({"oy": sp["oy"], "y0": sp["y0"], "y1": sp["y1"], "spans": [sp]})

    for sp in small_spans:
        best_r = None
        best_dist = 1e9
        for r in rows:
            ov = min(sp["y1"], r["y1"]) - max(sp["y0"], r["y0"])
            dist = abs(sp["yc"] - ((r["y0"] + r["y1"]) * 0.5))
            if (ov > -base_sz * 0.25 or dist <= base_sz * 0.75) and dist < best_dist:
                best_dist = dist
                best_r = r
        if best_r is not None:
            sp["is_sup"] = sp["oy"] < best_r["oy"] - max(2.2, base_sz * 0.22)
            best_r["spans"].append(sp)
        else:
            rows.append({"oy": sp["oy"], "y0": sp["y0"], "y1": sp["y1"], "spans": [sp]})

    rows.sort(key=lambda r: r["oy"])
    out_lines: List[str] = []
    for r in rows:
        r["spans"].sort(key=lambda s: s["x0"])
        parts: List[str] = []
        prev_x1: Optional[float] = None
        prev_trail_ws = False
        prev_txt = ""
        for sp in r["spans"]:
            t = sp["txt"]
            if not t:
                continue
            is_sup = bool(sp.get("is_sup", False))
            if is_sup and all(ch in _SUPERSCRIPT_CHAR_MAP for ch in t) and len(t) <= 3:
                if parts:
                    parts[-1] = parts[-1] + "".join(_SUPERSCRIPT_CHAR_MAP[ch] for ch in t)
                    prev_x1 = sp["x1"]
                    prev_trail_ws = False
                    prev_txt = parts[-1]
                    continue
            elif is_sup and len(t) <= 4 and parts:
                parts[-1] = parts[-1] + f"^{t}"
                prev_x1 = sp["x1"]
                prev_trail_ws = False
                prev_txt = parts[-1]
                continue

            if prev_x1 is not None:
                gap = sp["x0"] - prev_x1
                has_explicit_ws = prev_trail_ws or sp["lead_ws"]
                is_word_pair = (
                    (len(t) >= 2 and any(ch.islower() for ch in t) and any(ch.isalnum() for ch in prev_txt[-1:]))
                    or (len(prev_txt) >= 2 and any(ch.islower() for ch in prev_txt) and len(t) >= 2 and t.isalpha())
                )
                if gap > base_sz * 3.2:
                    parts.append("   " + t)
                elif parts and parts[-1].endswith(":") and not t.startswith((" ", "\n")):
                    parts.append(" " + t)
                elif (
                    (has_explicit_ws or gap > max(1.0, base_sz * 0.12) or (is_word_pair and gap >= -1.2))
                    and parts
                    and not parts[-1].endswith(("(", "["))
                    and not t.startswith((")", "]", ",", ".", ":", ";"))
                ):
                    parts.append(" " + t)
                else:
                    if t in {"=", "+", "-", "≠", "<", ">"} and parts and not parts[-1].endswith(" "):
                        parts.append(" " + t)
                    elif parts and parts[-1].endswith(("=", "+", "-", "≠", "<", ">")):
                        parts.append(" " + t)
                    else:
                        parts.append(t)
            else:
                parts.append(t)
            prev_x1 = sp["x1"]
            prev_trail_ws = sp["trail_ws"]
            prev_txt = t
        line_str = "".join(parts).strip()
        if line_str:
            out_lines.append(line_str)
    return "\n".join(out_lines).strip()


def _extract_pdf_pages_with_ocr_fallback(doc: Any) -> List[Dict[str, Any]]:
    """Đọc text layer PDF trước, tự động fallback sang OCR cho các trang ảnh scan."""
    page_texts: Dict[int, str] = {}
    scanned_indices: List[int] = []
    total_pages = len(doc)

    for i, page in enumerate(doc):
        extracted = _extract_pdf_page_clean_text(page)
        if extracted:
            page_texts[i + 1] = extracted
        if len(extracted) < 20:
            has_images = bool(page.get_images(full=False))
            if not extracted or has_images:
                scanned_indices.append(i)

    if scanned_indices:
        max_ocr_pages = _get_pdf_ocr_page_limit()
        vision_checked = False
        vision_model: Optional[str] = None

        for page_idx in scanned_indices[:max_ocr_pages]:
            try:
                pix = doc[page_idx].get_pixmap(dpi=150)
                png_bytes = pix.tobytes("png")
                ocr_text = _resolve_doc_attr("_ocr_png_bytes", _ocr_png_bytes)(png_bytes).strip()
                if not ocr_text:
                    if not vision_checked:
                        vision_model = _resolve_doc_attr("_resolve_sync_ollama_vision_model", _resolve_sync_ollama_vision_model)()
                        vision_checked = True
                    if vision_model:
                        ocr_text = _resolve_doc_attr("_ocr_via_ollama_vision", _ocr_via_ollama_vision)(png_bytes, vision_model).strip()
                if ocr_text:
                    existing = page_texts.get(page_idx + 1, "").strip()
                    page_texts[page_idx + 1] = f"{existing}\n{ocr_text}".strip() if existing else ocr_text
            except Exception:
                logger.debug("PDF page pixmap/OCR error at page %s", page_idx + 1, exc_info=True)

    ordered_results = [
        {"page": page_no, "text": page_texts[page_no]}
        for page_no in sorted(page_texts.keys())
        if page_texts[page_no].strip()
    ]
    if total_pages > 0 and not ordered_results:
        raise ValueError(
            "PDF dạng ảnh scan chưa có lớp văn bản và chưa có công cụ OCR cục bộ khả dụng. "
            "Hãy kéo model Vision (vd: `ollama pull qwen3-vl:2b-instruct`) hoặc cài `rapidocr-onnxruntime` / `pytesseract`."
        )
    return _strip_repeated_pdf_headers_footers(ordered_results)


def _strip_repeated_pdf_headers_footers(pages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Loại bỏ dòng header/footer lặp lại ở mép trên/dưới nhiều trang PDF (vd tên tác giả, số trang, tên sách)."""
    if len(pages) < 4:
        return pages

    edge_counts: Dict[str, int] = {}
    for p in pages:
        lines = [ln.strip() for ln in (p.get("text") or "").splitlines() if ln.strip()]
        if not lines:
            continue
        edge_candidates = lines[:2] + (lines[-2:] if len(lines) > 2 else [])
        seen_on_page: set[str] = set()
        for ln in edge_candidates:
            norm = re.sub(r"\d+", "#", ln).strip()
            if len(norm) >= 10 and norm not in seen_on_page:
                seen_on_page.add(norm)
                edge_counts[norm] = edge_counts.get(norm, 0) + 1

    min_repeats = max(3, int(len(pages) * 0.35))
    repeated_norms = {norm for norm, cnt in edge_counts.items() if cnt >= min_repeats}
    standalone_page_re = re.compile(r"^(?:page|trang)\s*\d+(?:\s*/\s*\d+)?$", re.IGNORECASE)

    if not repeated_norms:
        return pages

    cleaned_pages: List[Dict[str, Any]] = []
    for p in pages:
        out_lines = []
        for ln in (p.get("text") or "").splitlines():
            s = ln.strip()
            norm = re.sub(r"\d+", "#", s).strip()
            if s and (norm in repeated_norms or standalone_page_re.match(s)):
                continue
            out_lines.append(ln)
        cleaned_pages.append({**p, "text": "\n".join(out_lines)})
    return cleaned_pages
