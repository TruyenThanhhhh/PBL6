"""Tests for Issue #36: Vietnamese scanned PDF OCR preprocessing, vie+eng priority, gemma3:4b Vision fallback & API warnings."""
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

import numpy as np  # noqa: E402
import pymupdf  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

import app.database as db_mod  # noqa: E402
import app.services.document_service as doc_mod  # noqa: E402
from app.main import app  # noqa: E402
from app.services.hardware_profile_service import set_selected_profile_mode  # noqa: E402
from app.services.llm_service import is_vision_model_tag, resolve_available_vision_model  # noqa: E402


def _make_skewed_vietnamese_scan_pdf_bytes() -> bytes:
    """Tạo PDF scan mô phỏng văn bản pháp luật bị nghiêng nhẹ và có nhiễu nền."""
    img = Image.new("RGB", (600, 220), color=(238, 236, 230))
    draw = ImageDraw.Draw(img)
    draw.rectangle([20, 20, 580, 200], outline=(180, 180, 180), width=1)
    draw.text((40, 40), "BO TAI CHINH - So: 104/2008/TT-BTC", fill=(25, 25, 25))
    draw.text((40, 85), "CONG HOA XA HOI CHU NGHIA VIET NAM", fill=(20, 20, 20))
    draw.text((40, 130), "Doc lap - Tu do - Hanh phuc", fill=(20, 20, 20))
    # Xoay nghiêng 3.5 độ để kiểm tra bước deskew
    skewed = img.rotate(3.5, expand=False, fillcolor=(238, 236, 230))
    buf = io.BytesIO()
    skewed.save(buf, format="PNG")

    pdf = pymupdf.open()
    page = pdf.new_page(width=600, height=220)
    page.insert_image(pymupdf.Rect(0, 0, 600, 220), stream=buf.getvalue())
    data = pdf.tobytes()
    pdf.close()
    return data


class VietnamesePdfOcrTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        tmp_path = Path(self.tmp_dir.name)
        self.orig_db_path = db_mod.DATABASE_PATH
        self.orig_data_dir = db_mod.DATA_DIR
        self.orig_db_upload = db_mod.UPLOAD_DIR
        self.orig_doc_upload = doc_mod.UPLOAD_DIR

        db_mod.DATA_DIR = tmp_path / "data"
        db_mod.UPLOAD_DIR = db_mod.DATA_DIR / "uploads"
        db_mod.DATABASE_PATH = db_mod.DATA_DIR / "test_ocr_vi.db"
        doc_mod.UPLOAD_DIR = db_mod.UPLOAD_DIR

        db_mod.init_db()
        set_selected_profile_mode("balanced")

    def tearDown(self):
        set_selected_profile_mode("balanced")
        db_mod.DATABASE_PATH = self.orig_db_path
        db_mod.DATA_DIR = self.orig_data_dir
        db_mod.UPLOAD_DIR = self.orig_db_upload
        doc_mod.UPLOAD_DIR = self.orig_doc_upload
        self.tmp_dir.cleanup()

    def test_ocr_dpi_budget_and_image_preprocessing(self):
        set_selected_profile_mode("eco")
        self.assertGreaterEqual(doc_mod._get_pdf_ocr_dpi(), 250)
        set_selected_profile_mode("balanced")
        self.assertEqual(doc_mod._get_pdf_ocr_dpi(), 300)

        # Kiểm tra tiền xử lý ảnh: grayscale + denoise + deskew + adaptive threshold
        raw_img = Image.new("RGB", (500, 180), color=(235, 232, 225))
        draw = ImageDraw.Draw(raw_img)
        draw.text((30, 50), "BO TAI CHINH - THONG TU 104/2008/TT-BTC", fill=(30, 30, 30))
        skewed = raw_img.rotate(3.0, expand=False, fillcolor=(235, 232, 225))
        buf = io.BytesIO()
        skewed.save(buf, format="PNG")
        raw_png = buf.getvalue()

        binarized = doc_mod._preprocess_image_for_ocr(raw_png, binarize=True)
        with Image.open(io.BytesIO(binarized)) as out_bin:
            self.assertEqual(out_bin.mode, "L")
            arr = np.array(out_bin)
            unique_vals = set(np.unique(arr).tolist())
            self.assertTrue(unique_vals.issubset({0, 255}), f"Expected binary image, got {unique_vals}")

        enhanced_gray = doc_mod._preprocess_image_for_ocr(raw_png, binarize=False)
        with Image.open(io.BytesIO(enhanced_gray)) as out_gray:
            self.assertEqual(out_gray.mode, "L")
            self.assertEqual(out_gray.size, (500, 180))

    def test_deskew_corrects_both_positive_and_negative_skew_within_one_degree(self):
        """Kiểm chứng trực tiếp bằng OpenCV: ảnh nghiêng +3.5° và -3.5° sau deskew phải có góc dư < 1.0°."""
        import cv2  # type: ignore

        base = np.full((320, 900), 255, dtype=np.uint8)
        for y in (90, 140, 190, 240):
            cv2.rectangle(base, (120, y), (780, y + 14), 15, thickness=-1)

        for skew_deg in (3.5, -3.5):
            h, w = base.shape[:2]
            mat = cv2.getRotationMatrix2D((w // 2, h // 2), skew_deg, 1.0)
            skewed = cv2.warpAffine(
                base,
                mat,
                (w, h),
                flags=cv2.INTER_CUBIC,
                borderMode=cv2.BORDER_CONSTANT,
                borderValue=255,
            )
            before_angle = doc_mod._estimate_skew_angle_deg(skewed)
            self.assertGreater(
                abs(before_angle),
                2.0,
                f"Ảnh test nghiêng {skew_deg}° phải đo được góc nghiêng đáng kể, nhận {before_angle:.2f}°",
            )

            deskewed = doc_mod._deskew_grayscale_image(skewed)
            residual_skew = doc_mod._estimate_skew_angle_deg(deskewed)
            self.assertLess(
                abs(residual_skew),
                1.0,
                f"Góc dư sau deskew cho ảnh nghiêng {skew_deg}° quá lớn: {residual_skew:.2f}°",
            )

    def test_single_pass_preprocessing_avoids_duplicate_deskew_per_page(self):
        """Mỗi trang scan chỉ chạy deskew/OpenCV đúng 1 lần kể cả khi kích hoạt Vision fallback."""
        scanned_bytes = _make_skewed_vietnamese_scan_pdf_bytes()
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tf:
            tf.write(scanned_bytes)
            pdf_path = Path(tf.name)
        try:
            fake_rapid = MagicMock(return_value=([[[], "BO TAI CITiNH - Doclap-Tudn-anhphtic", 0.7]], None))
            fake_pytesseract = MagicMock()
            fake_pytesseract.image_to_string.return_value = "BO TAI CITiNH"
            with patch.dict(sys.modules, {"pytesseract": fake_pytesseract}), \
                 patch("app.services.document_service._deskew_grayscale_image", wraps=doc_mod._deskew_grayscale_image) as spy_deskew, \
                 patch("app.services.document_service._get_tesseract_languages", return_value=(True, ["vie", "eng"])), \
                 patch("app.services.document_service._get_rapidocr_engine", return_value=fake_rapid), \
                 patch("app.services.document_service._resolve_sync_ollama_vision_model", return_value="gemma3:4b"), \
                 patch("app.services.document_service._ocr_via_ollama_vision", return_value="BỘ TÀI CHÍNH"):
                pages = doc_mod.extract_text_from_file(pdf_path, "pdf")
            self.assertEqual(len(pages), 1)
            self.assertEqual(
                spy_deskew.call_count,
                1,
                f"Chỉ được gọi _deskew_grayscale_image đúng 1 lần/trang, thực tế gọi {spy_deskew.call_count} lần",
            )
        finally:
            pdf_path.unlink(missing_ok=True)

    def test_degraded_vietnamese_ocr_detector_and_gemma3_vision_recognition(self):
        self.assertTrue(doc_mod._is_vietnamese_ocr_degraded("BO TAI CITiNH\nS6: A0 4 /2008/TT-BTC\nDoclap-Tudn-anhphtic"))
        self.assertTrue(doc_mod._is_vietnamese_ocr_degraded("BO TAI CHINH\nCONG HOA XA HOI CHU NGHIA VIET NAM\nDoc lap - Tu do - Hanh phuc"))
        # Giáo trình / slide scan tiếng Việt mất dấu
        self.assertTrue(
            doc_mod._is_vietnamese_ocr_degraded(
                "Chuong 2: Phuong phap thuc hien phan tich du lieu khong duoc bo qua nhung nguoi tham gia he thong"
            )
        )
        # Văn bản tiếng Anh bình thường không bị báo nhầm
        self.assertFalse(
            doc_mod._is_vietnamese_ocr_degraded(
                "Retrieval augmented generation combines dense vector embeddings with lexical BM25 scoring."
            )
        )
        self.assertFalse(
            doc_mod._is_vietnamese_ocr_degraded(
                "BỘ TÀI CHÍNH\nSố: 104/2008/TT-BTC\nCỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM\nĐộc lập - Tự do - Hạnh phúc"
            )
        )

        self.assertTrue(is_vision_model_tag("gemma3:4b"))
        self.assertEqual(
            resolve_available_vision_model("qwen2.5:7b", ["qwen2.5:7b", "gemma3:4b"]),
            "gemma3:4b",
        )

    def test_upload_scanned_pdf_warns_when_vie_missing_and_uses_gemma3_vision_fallback(self):
        scanned_bytes = _make_skewed_vietnamese_scan_pdf_bytes()
        fake_tags = MagicMock(status_code=200)
        fake_tags.json.return_value = {"models": [{"name": "gemma3:4b"}]}
        fake_chat = MagicMock(status_code=200)
        fake_chat.json.return_value = {
            "message": {
                "content": "BỘ TÀI CHÍNH\nSố: 104/2008/TT-BTC\nCỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM\nĐộc lập - Tự do - Hạnh phúc"
            }
        }

        with patch.dict(os.environ, {"DISABLE_MODEL_WARMUP": "1"}):
            client = TestClient(app, base_url="http://localhost")
            reg = client.post(
                "/api/v1/auth/register",
                json={"email": "ocrvi@example.com", "password": "Password123!", "name": "OCR User"},
            )
            self.assertEqual(reg.status_code, 201)
            headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
            ws_id = client.post("/api/v1/workspaces", json={"name": "Pháp luật"}, headers=headers).json()["workspace"]["id"]

            with patch("app.services.document_service._get_tesseract_languages", return_value=(True, ["eng"])), \
                 patch("app.services.document_service._get_rapidocr_engine", return_value=None), \
                 patch("app.services.document_service.httpx.get", return_value=fake_tags), \
                 patch("app.services.document_service.httpx.post", return_value=fake_chat), \
                 patch("app.services.document_service.embed_texts", return_value=[[0.1, 0.2, 0.3]]), \
                 patch("app.services.workspace_ai_service.embed_texts", return_value=[[0.1, 0.2, 0.3]]):
                up = client.post(
                    f"/api/v1/workspaces/{ws_id}/documents/upload",
                    files={"file": ("2008.pdf", scanned_bytes, "application/pdf")},
                    data={"defer_metadata": "true"},
                    headers=headers,
                )

            self.assertEqual(up.status_code, 200, up.text)
            body = up.json()
            self.assertTrue(body.get("warnings"), "Phải có cảnh báo khi thiếu gói ngôn ngữ 'vie'")
            self.assertTrue(any("vie" in w.lower() for w in body["warnings"]))
            ocr_info = body["document"]["ocr_info"]
            self.assertTrue(ocr_info["used_ocr"])
            self.assertFalse(ocr_info["tesseract_vie_available"])
            self.assertEqual(ocr_info["dpi"], 300)
            self.assertIn("ollama_vision:gemma3:4b", ocr_info["engines_used"])

            # Kiểm tra văn bản đã lập chỉ mục giữ đúng dấu tiếng Việt
            doc_id = body["document"]["document_id"]
            chunks_res = client.get(f"/api/v1/documents/{doc_id}/chunks", headers=headers)
            self.assertEqual(chunks_res.status_code, 200)
            combined_text = "\n".join(c["content"] for c in chunks_res.json()["chunks"])
            self.assertIn("BỘ TÀI CHÍNH", combined_text)
            self.assertIn("104/2008/TT-BTC", combined_text)
            self.assertIn("Độc lập - Tự do - Hạnh phúc", combined_text)

    def test_degraded_rapidocr_without_vision_emits_clear_missing_vie_warning(self):
        scanned_bytes = _make_skewed_vietnamese_scan_pdf_bytes()
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tf:
            tf.write(scanned_bytes)
            pdf_path = Path(tf.name)
        try:
            fake_rapid = MagicMock(return_value=([[[], "BO TAI CITiNH - Doclap-Tudn-anhphtic", 0.7]], None))
            report = {}
            with patch("app.services.document_service._get_tesseract_languages", return_value=(False, [])), \
                 patch("app.services.document_service._resolve_sync_ollama_vision_model", return_value=None), \
                 patch("app.services.document_service._get_rapidocr_engine", return_value=fake_rapid):
                pages = doc_mod.extract_text_from_file(pdf_path, "pdf", ocr_report=report)

            self.assertEqual(len(pages), 1)
            self.assertTrue(report["used_ocr"])
            self.assertFalse(report["tesseract_vie_available"])
            self.assertTrue(any("vie" in w and "gemma3:4b" in w for w in report["warnings"]))
        finally:
            pdf_path.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
