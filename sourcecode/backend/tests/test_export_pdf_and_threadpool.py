"""Tests for Issue #68: PDF export long ordered-list marker safety & non-blocking threadpool offload."""
import asyncio
import sys
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.api.study import StudyExportRequest, export_study_document  # noqa: E402
from app.services.export_service import build_export_payload, export_pdf_bytes  # noqa: E402


class ExportPdfAndThreadpoolTestCase(unittest.TestCase):
    def test_export_pdf_handles_very_long_ordered_list_markers_and_deep_nesting(self):
        long_marker_md = (
            "# Báo cáo kiểm thử\n\n"
            "1234567890123456789012345678901234567890. Mục có chỉ số rất dài không được gây FPDFException.\n"
            "                                        12345678901234567890. Mục lồng sâu với chỉ số dài.\n"
            "- Gạch đầu dòng thông thường.\n"
        )
        pdf_bytes = export_pdf_bytes("Báo cáo kiểm thử", long_marker_md)
        self.assertIsInstance(pdf_bytes, bytes)
        self.assertTrue(pdf_bytes.startswith(b"%PDF-"))
        self.assertGreater(len(pdf_bytes), 500)

    def test_export_study_document_offloads_build_export_payload_to_threadpool(self):
        worker_threads = []
        orig_build = build_export_payload

        def _spy_build(**kwargs):
            worker_threads.append(threading.get_ident())
            return orig_build(**kwargs)

        async def _run():
            loop_tid = threading.get_ident()
            req = StudyExportRequest(
                title="Tài liệu xuất PDF",
                content="1234567890123456789012345. Nội dung hợp lệ để xuất file PDF.",
                format="pdf",
            )
            with patch("app.api.study.build_export_payload", side_effect=_spy_build):
                resp = await export_study_document(req=req, user={"id": "u1"})
            return loop_tid, resp

        loop_tid, resp = asyncio.run(_run())
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(worker_threads), 1)
        self.assertNotEqual(worker_threads[0], loop_tid)
        self.assertTrue(resp.body.startswith(b"%PDF-"))


if __name__ == "__main__":
    unittest.main()
