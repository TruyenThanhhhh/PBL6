"""Phân tích PDF toán học/chỉ số trên, loại header/footer lặp và OCR trang scan (RapidOCR / Tesseract / Ollama Vision)."""
import base64
import io
import logging
import re
from typing import Any, Dict, List, Optional, Tuple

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


def _get_pdf_ocr_dpi() -> int:
    """Chọn độ phân giải render trang PDF scan (>= 250-300 DPI) để giữ nét dấu tiếng Việt."""
    try:
        from app.services.hardware_profile_service import get_active_profile_config
        profile_id = str(get_active_profile_config().get("id") or "balanced").lower()
    except Exception:
        profile_id = "balanced"
    if profile_id == "eco":
        return 250
    return 300


def _estimate_skew_angle_deg(gray: Any) -> float:
    """Ước lượng góc cần xoay (độ, chiều CCW dương theo cv2.getRotationMatrix2D) để làm thẳng ảnh trang scan."""
    import cv2  # type: ignore
    import numpy as np  # type: ignore

    _, thresh = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    coords = np.column_stack(np.where(thresh > 0))
    if len(coords) < 80:
        return 0.0

    rect = cv2.minAreaRect(coords[:, ::-1].astype(np.float32))
    angle = float(rect[-1])
    # cv2.getRotationMatrix2D xoay CCW khi angle > 0.
    # Chuẩn hóa góc từ minAreaRect về khoảng [-45, 45] sao cho góc xoay khử đúng độ nghiêng:
    # - Ảnh nghiêng +3.5° (CCW) -> minAreaRect trả -3.5° (OpenCV <4.5) hoặc +86.5° (OpenCV >=4.5) -> angle = -3.5° (xoay CW)
    # - Ảnh nghiêng -3.5° (CW)  -> minAreaRect trả -86.5° (OpenCV <4.5) hoặc +3.5° (OpenCV >=4.5) -> angle = +3.5° (xoay CCW)
    if angle < -45.0:
        angle = 90.0 + angle
    elif angle > 45.0:
        angle = angle - 90.0
    return angle


def _rotate_grayscale_image(gray: Any, angle_deg: float) -> Any:
    import cv2  # type: ignore

    h, w = gray.shape[:2]
    center = (w // 2, h // 2)
    rot_mat = cv2.getRotationMatrix2D(center, angle_deg, 1.0)
    return cv2.warpAffine(
        gray,
        rot_mat,
        (w, h),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=255,
    )


def _deskew_grayscale_image(gray: Any) -> Any:
    """Tự động xoay thẳng ảnh trang scan bị nghiêng nhẹ (0.3° – 10°) bằng OpenCV minAreaRect."""
    try:
        angle = _estimate_skew_angle_deg(gray)
        if abs(angle) < 0.3 or abs(angle) > 10.0:
            return gray

        rotated = _rotate_grayscale_image(gray, angle)
        # Kiểm chứng góc dư sau khi xoay để đảm bảo không bao giờ làm tăng độ nghiêng giữa các phiên bản OpenCV
        residual = _estimate_skew_angle_deg(rotated)
        if abs(residual) <= abs(angle):
            return rotated

        alt_rotated = _rotate_grayscale_image(gray, -angle)
        alt_residual = _estimate_skew_angle_deg(alt_rotated)
        if abs(alt_residual) < abs(angle):
            return alt_rotated
        return gray
    except Exception:
        return gray


class _PreparedOcrPageImage:
    """Chạy tiền xử lý OpenCV (grayscale + medianBlur + CLAHE + deskew) duy nhất 1 lần và sinh lazy ảnh gray/binary."""

    def __init__(self, raw_png_bytes: bytes) -> None:
        self._raw_png_bytes = raw_png_bytes
        self._deskewed_cv: Any = None
        self._pil_gray: Any = None
        self._gray_png: Optional[bytes] = None
        self._binarized_png: Optional[bytes] = None
        self._prepare_once()

    def _prepare_once(self) -> None:
        if not self._raw_png_bytes:
            return
        try:
            import cv2  # type: ignore
            import numpy as np  # type: ignore

            arr = np.frombuffer(self._raw_png_bytes, dtype=np.uint8)
            gray = cv2.imdecode(arr, cv2.IMREAD_GRAYSCALE)
            if gray is None or gray.size == 0:
                return

            # 1. Khử nhiễu muối tiêu nhẹ mà vẫn bảo toàn nét dấu thanh tiếng Việt
            denoised = cv2.medianBlur(gray, 3)

            # 2. Cân bằng tương phản cục bộ cho trang scan mờ / nền xám
            clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
            enhanced = clahe.apply(denoised)

            # 3. Chỉnh nghiêng (deskew) 1 lần duy nhất
            self._deskewed_cv = _resolve_doc_attr("_deskew_grayscale_image", _deskew_grayscale_image)(enhanced)
            return
        except Exception:
            pass

        # Fallback nhẹ qua Pillow nếu OpenCV không khả dụng
        try:
            from PIL import Image, ImageFilter, ImageOps  # type: ignore

            with Image.open(io.BytesIO(self._raw_png_bytes)) as img:
                self._pil_gray = ImageOps.autocontrast(img.convert("L")).filter(ImageFilter.MedianFilter(size=3))
        except Exception:
            self._pil_gray = None

    def get_gray_png(self) -> bytes:
        if self._gray_png is not None:
            return self._gray_png
        if not self._raw_png_bytes:
            return self._raw_png_bytes
        if self._deskewed_cv is not None:
            try:
                import cv2  # type: ignore

                ok, buf = cv2.imencode(".png", self._deskewed_cv)
                self._gray_png = buf.tobytes() if ok else self._raw_png_bytes
                return self._gray_png
            except Exception:
                pass
        if self._pil_gray is not None:
            try:
                out = io.BytesIO()
                self._pil_gray.save(out, format="PNG")
                self._gray_png = out.getvalue()
                return self._gray_png
            except Exception:
                pass
        self._gray_png = self._raw_png_bytes
        return self._gray_png

    def get_binarized_png(self) -> bytes:
        if self._binarized_png is not None:
            return self._binarized_png
        if not self._raw_png_bytes:
            return self._raw_png_bytes
        if self._deskewed_cv is not None:
            try:
                import cv2  # type: ignore

                binary = cv2.adaptiveThreshold(
                    self._deskewed_cv,
                    255,
                    cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                    cv2.THRESH_BINARY,
                    31,
                    12,
                )
                ok, buf = cv2.imencode(".png", binary)
                self._binarized_png = buf.tobytes() if ok else self._raw_png_bytes
                return self._binarized_png
            except Exception:
                pass
        if self._pil_gray is not None:
            try:
                bin_img = self._pil_gray.point(lambda px: 255 if px > 165 else 0, mode="1").convert("L")
                out = io.BytesIO()
                bin_img.save(out, format="PNG")
                self._binarized_png = out.getvalue()
                return self._binarized_png
            except Exception:
                pass
        self._binarized_png = self._raw_png_bytes
        return self._binarized_png


def _preprocess_image_for_ocr(png_bytes: bytes, binarize: bool = True) -> bytes:
    """
    Tiền xử lý ảnh trước OCR cho tài liệu scan tiếng Việt:
    1. Chuyển xám (Grayscale)
    2. Khử nhiễu nhẹ (Median blur) + cân bằng tương phản cục bộ (CLAHE)
    3. Xoay thẳng góc nghiêng (Deskew)
    4. Nhị phân hóa thích nghi (Adaptive Threshold) khi chạy Tesseract/RapidOCR (binarize=True)
    """
    if not png_bytes:
        return png_bytes
    prepared = _PreparedOcrPageImage(png_bytes)
    return prepared.get_binarized_png() if binarize else prepared.get_gray_png()


def _get_tesseract_languages() -> Tuple[bool, List[str]]:
    """Kiểm tra Tesseract và danh sách gói ngôn ngữ đã cài (đặc biệt kiểm tra gói 'vie')."""
    try:
        import pytesseract  # type: ignore

        langs = [str(lang).strip().lower() for lang in pytesseract.get_languages(config="") if str(lang).strip()]
        return True, langs
    except Exception:
        return False, []


_VIETNAMESE_DIACRITIC_RE = re.compile(
    r"[àáạảãâầấậẩẫăằắặẳẵèéẹẻẽêềếệểễìíịỉĩòóọỏõôồốộổỗơờớợởỡùúụủũưừứựửữỳýỵỷỹđ"
    r"ÀÁẠẢÃÂẦẤẬẨẪĂẰẮẶẲẴÈÉẸẺẼÊỀẾỆỂỄÌÍỊỈĨÒÓỌỎÕÔỒỐỘỔỖƠỜỚỢỞỠÙÚỤỦŨƯỪỨỰỬỮỲÝỴỶỸĐ]"
)
_GARBLED_VI_OCR_RE = re.compile(
    r"(?:\bBO\s+TAI\s+C[HI][IT]i?NH\b|\bDoc\s*lap\s*-\s*Tu\s*d[no]\b|anhphtic|\bS6:\s*[A-Z0-9])",
    re.IGNORECASE,
)


_ASCII_VI_STRONG_CUES_RE = re.compile(
    r"\b(?:cong hoa|xa hoi|chu nghia|viet nam|doc lap|tu do|hanh phuc|bo tai chinh|thong tu|nghi dinh|quyet dinh|"
    r"dieu \d+|khoan \d+|phuong phap|thuc hien|truong hop|he thong|nghien cuu|tai lieu|giao trinh|sinh vien|"
    r"phan tich|ket qua|mo hinh|du lieu)\b",
    re.IGNORECASE,
)
_ASCII_VI_COMMON_WORDS_RE = re.compile(
    r"\b(?:khong|duoc|nhung|nguoi|trong|cua|cho|voi|nay|khi|nhu|theo|cac|mot|nhieu|chuong|bai|hoc)\b",
    re.IGNORECASE,
)


def _is_vietnamese_ocr_degraded(text: str) -> bool:
    """Phát hiện văn bản OCR tiếng Việt bị vỡ dấu/rác ký tự (hành chính, pháp luật, giáo trình, slide scan)."""
    clean = (text or "").strip()
    if not clean:
        return True
    if _GARBLED_VI_OCR_RE.search(clean):
        return True
    letters = re.findall(r"[A-Za-zÀ-ỹ]", clean)
    if len(letters) < 40:
        return False
    vi_chars = _VIETNAMESE_DIACRITIC_RE.findall(clean)
    diacritic_ratio = len(vi_chars) / max(1, len(letters))
    if diacritic_ratio >= 0.02:
        return False

    # Văn bản tiếng Việt mất dấu: chỉ cần >= 1 cụm từ đặc trưng hoặc >= 3 từ phổ thông không dấu khi tỷ lệ dấu < 2%
    if _ASCII_VI_STRONG_CUES_RE.search(clean):
        return True
    common_hits = _ASCII_VI_COMMON_WORDS_RE.findall(clean)
    if len(common_hits) >= 3:
        return True
    return False


def _normalize_vietnamese_ocr_text(text: str) -> str:
    """Chuẩn hóa Unicode NFC và làm sạch khoảng trắng thừa sau OCR để FTS5 & Embedding khớp chính xác."""
    import unicodedata

    clean = unicodedata.normalize("NFC", text or "")
    clean = re.sub(r"[ \t]+\n", "\n", clean)
    clean = re.sub(r"\n{3,}", "\n\n", clean)
    return clean.strip()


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
                            "Hãy đọc và chép lại nguyên văn chính xác 100% toàn bộ văn bản tiếng Việt, số hiệu văn bản "
                            "(ví dụ: BỘ TÀI CHÍNH, Số: .../TT-BTC, CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM, Độc lập - Tự do - Hạnh phúc), "
                            "dấu thanh tiếng Việt và bảng biểu có trong trang tài liệu scan này. "
                            "Giữ nguyên cấu trúc dòng/bảng, không tóm tắt và không thêm nhận xét."
                        ),
                        "images": [b64_img],
                    }
                ],
                "stream": False,
                "options": {"temperature": 0.05, "num_predict": 1600, "num_ctx": 3072},
            },
            timeout=60.0,
        )
        if resp.status_code == 200:
            return _normalize_vietnamese_ocr_text(str(resp.json().get("message", {}).get("content") or ""))
    except Exception:
        logger.debug("Ollama Vision OCR failed on scanned page", exc_info=True)
    return ""


def _ocr_png_bytes_with_meta(
    png_bytes: bytes,
    vision_model: Optional[str] = None,
    tesseract_langs_info: Optional[Tuple[bool, List[str]]] = None,
    prepared_image: Optional[_PreparedOcrPageImage] = None,
) -> Tuple[str, Dict[str, Any]]:
    """
    Trích xuất chữ từ ảnh trang scan với pipeline ưu tiên chất lượng tiếng Việt:
    1. Tiền xử lý ảnh 1 lần duy nhất (grayscale, denoise, CLAHE, deskew) và chỉ sinh bản nhị phân / grayscale khi cần.
    2. Ưu tiên Tesseract `vie+eng` nếu máy đã cài gói ngôn ngữ `vie`.
    3. Nếu thiếu gói `vie` hoặc văn bản OCR bị vỡ dấu -> ưu tiên Ollama Vision OCR (`gemma3:4b` / `qwen3-vl`).
    4. Fallback cuối cùng sang RapidOCR / Tesseract `eng` kèm cờ cảnh báo thiếu gói `vie`.
    """
    meta: Dict[str, Any] = {
        "engine": "none",
        "tesseract_available": False,
        "tesseract_vie_available": False,
        "degraded": False,
    }
    if not png_bytes:
        return "", meta

    tess_ok, tess_langs = (
        tesseract_langs_info
        if tesseract_langs_info is not None
        else _resolve_doc_attr("_get_tesseract_languages", _get_tesseract_languages)()
    )
    has_vie = tess_ok and ("vie" in tess_langs)
    meta["tesseract_available"] = tess_ok
    meta["tesseract_vie_available"] = has_vie

    prepared = prepared_image if prepared_image is not None else _PreparedOcrPageImage(png_bytes)

    best_fallback_text = ""
    best_fallback_engine = "none"

    # 1. Ưu tiên Tesseract với gói ngôn ngữ tiếng Việt `vie+eng`
    if has_vie:
        try:
            import pytesseract  # type: ignore
            from PIL import Image

            with Image.open(io.BytesIO(prepared.get_binarized_png())) as img:
                txt = _normalize_vietnamese_ocr_text(
                    pytesseract.image_to_string(img, lang="vie+eng", config="--oem 3 --psm 6")
                )
                if txt and not _is_vietnamese_ocr_degraded(txt):
                    meta["engine"] = "tesseract_vie+eng"
                    return txt, meta
                if txt:
                    best_fallback_text = txt
                    best_fallback_engine = "tesseract_vie+eng"
        except Exception:
            logger.debug("Tesseract vie+eng OCR failed on scanned page", exc_info=True)

    # 2. Nếu thiếu gói `vie` hoặc Tesseract `vie+eng` ra kết quả vỡ dấu -> ưu tiên Ollama Vision (`gemma3:4b`, `qwen3-vl`...)
    if vision_model:
        vision_txt = _resolve_doc_attr("_ocr_via_ollama_vision", _ocr_via_ollama_vision)(
            prepared.get_gray_png(), vision_model
        )
        if vision_txt:
            meta["engine"] = f"ollama_vision:{vision_model}"
            return vision_txt, meta

    # 3. Fallback RapidOCR trên ảnh đã tiền xử lý
    rapid_engine = _resolve_doc_attr("_get_rapidocr_engine", _get_rapidocr_engine)()
    if rapid_engine is not None:
        try:
            res, _ = rapid_engine(prepared.get_binarized_png())
            if res:
                lines = [str(item[1]).strip() for item in res if len(item) >= 2 and str(item[1]).strip()]
                if lines:
                    rapid_txt = _normalize_vietnamese_ocr_text("\n".join(lines))
                    if not best_fallback_text or len(rapid_txt) > len(best_fallback_text):
                        best_fallback_text = rapid_txt
                        best_fallback_engine = "rapidocr"
        except Exception:
            logger.debug("RapidOCR failed on scanned page", exc_info=True)

    # 4. Fallback Tesseract `eng` nếu có cài Tesseract nhưng thiếu gói `vie`
    if tess_ok and not has_vie and not best_fallback_text:
        try:
            import pytesseract  # type: ignore
            from PIL import Image

            with Image.open(io.BytesIO(prepared.get_binarized_png())) as img:
                txt = _normalize_vietnamese_ocr_text(
                    pytesseract.image_to_string(img, lang="eng", config="--oem 3 --psm 6")
                )
                if txt:
                    best_fallback_text = txt
                    best_fallback_engine = "tesseract_eng"
        except Exception:
            logger.debug("Tesseract eng OCR failed on scanned page", exc_info=True)

    if best_fallback_text:
        meta["engine"] = best_fallback_engine
        meta["degraded"] = _is_vietnamese_ocr_degraded(best_fallback_text)
        return best_fallback_text, meta

    return "", meta


def _ocr_png_bytes(png_bytes: bytes, vision_model: Optional[str] = None) -> str:
    """Trích xuất chữ từ ảnh trang PDF bằng Tesseract (vie+eng), Ollama Vision hoặc RapidOCR cục bộ."""
    text, _ = _resolve_doc_attr("_ocr_png_bytes_with_meta", _ocr_png_bytes_with_meta)(
        png_bytes, vision_model=vision_model
    )
    return text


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


def _extract_pdf_pages_with_ocr_fallback(
    doc: Any,
    ocr_report: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """Đọc text layer PDF trước, tự động fallback sang OCR chất lượng cao (>=250-300 DPI + tiền xử lý) cho các trang ảnh scan."""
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

    engines_used: List[str] = []
    warnings: List[str] = []
    render_dpi = _resolve_doc_attr("_get_pdf_ocr_dpi", _get_pdf_ocr_dpi)()
    tess_available = False
    tess_vie_available = False
    ocr_pages_processed = 0

    if scanned_indices:
        max_ocr_pages = _resolve_doc_attr("_get_pdf_ocr_page_limit", _get_pdf_ocr_page_limit)()
        tess_langs_info = _resolve_doc_attr("_get_tesseract_languages", _get_tesseract_languages)()
        tess_available, tess_langs = tess_langs_info
        tess_vie_available = tess_available and ("vie" in tess_langs)

        vision_checked = False
        vision_model: Optional[str] = None
        if not tess_vie_available:
            vision_model = _resolve_doc_attr(
                "_resolve_sync_ollama_vision_model", _resolve_sync_ollama_vision_model
            )()
            vision_checked = True

        degraded_detected = False

        for page_idx in scanned_indices[:max_ocr_pages]:
            try:
                pix = doc[page_idx].get_pixmap(dpi=render_dpi)
                png_bytes = pix.tobytes("png")
                prepared_page = _PreparedOcrPageImage(png_bytes)
                ocr_text, meta = _resolve_doc_attr("_ocr_png_bytes_with_meta", _ocr_png_bytes_with_meta)(
                    png_bytes,
                    vision_model=vision_model,
                    tesseract_langs_info=tess_langs_info,
                    prepared_image=prepared_page,
                )
                if (not ocr_text or meta.get("degraded")) and not vision_checked:
                    vision_model = _resolve_doc_attr(
                        "_resolve_sync_ollama_vision_model", _resolve_sync_ollama_vision_model
                    )()
                    vision_checked = True
                    if vision_model:
                        vision_txt = _resolve_doc_attr("_ocr_via_ollama_vision", _ocr_via_ollama_vision)(
                            prepared_page.get_gray_png(), vision_model
                        ).strip()
                        if vision_txt:
                            ocr_text = vision_txt
                            meta["engine"] = f"ollama_vision:{vision_model}"
                            meta["degraded"] = False

                if ocr_text:
                    ocr_pages_processed += 1
                    eng = str(meta.get("engine") or "unknown")
                    if eng not in engines_used:
                        engines_used.append(eng)
                    if meta.get("degraded"):
                        degraded_detected = True
                    existing = page_texts.get(page_idx + 1, "").strip()
                    page_texts[page_idx + 1] = f"{existing}\n{ocr_text}".strip() if existing else ocr_text
            except Exception:
                logger.debug("PDF page pixmap/OCR error at page %s", page_idx + 1, exc_info=True)

        if not tess_vie_available:
            used_vision = any(e.startswith("ollama_vision:") for e in engines_used)
            if used_vision:
                warnings.append(
                    f"Máy chưa cài gói ngôn ngữ tiếng Việt 'vie' cho Tesseract; hệ thống đã tự động dùng Vision OCR ({vision_model}) để đọc trang PDF scan."
                )
            else:
                warnings.append(
                    "Máy chưa cài gói ngôn ngữ tiếng Việt 'vie' cho Tesseract (và chưa có model Ollama Vision như `gemma3:4b` hoặc `qwen3-vl:2b-instruct`). "
                    "Văn bản tiếng Việt từ PDF scan có thể bị mất dấu — hãy cài tessdata `vie` hoặc chạy `ollama pull gemma3:4b`."
                )
        elif degraded_detected:
            warnings.append(
                "Một số trang PDF scan có chất lượng ảnh thấp hoặc dấu tiếng Việt bị mờ; hãy cân nhắc bật Ollama Vision (`gemma3:4b`) để tăng độ chính xác."
            )

        if len(scanned_indices) > max_ocr_pages:
            warnings.append(
                f"Tài liệu có {len(scanned_indices)} trang scan; theo hồ sơ phần cứng hiện tại hệ thống đã OCR {max_ocr_pages} trang đầu."
            )

    if ocr_report is not None:
        ocr_report.update(
            {
                "used_ocr": bool(scanned_indices),
                "scanned_pages": len(scanned_indices),
                "ocr_pages_processed": ocr_pages_processed,
                "dpi": render_dpi if scanned_indices else None,
                "engines_used": engines_used,
                "tesseract_available": tess_available,
                "tesseract_vie_available": tess_vie_available,
                "warnings": warnings,
            }
        )

    ordered_results = [
        {"page": page_no, "text": page_texts[page_no]}
        for page_no in sorted(page_texts.keys())
        if page_texts[page_no].strip()
    ]
    if total_pages > 0 and not ordered_results:
        raise ValueError(
            "PDF dạng ảnh scan chưa có lớp văn bản và chưa có công cụ OCR cục bộ khả dụng. "
            "Hãy cài Tesseract kèm gói ngôn ngữ tiếng Việt (`vie`), hoặc kéo model Vision (vd: `ollama pull gemma3:4b` / `qwen3-vl:2b-instruct`)."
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
