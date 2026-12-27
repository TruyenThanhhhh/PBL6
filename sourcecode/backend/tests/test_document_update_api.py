"""Tests for PATCH /api/v1/documents/{document_id} rename and cross-workspace move."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from fastapi.testclient import TestClient  # noqa: E402

import app.database as db_mod  # noqa: E402
import app.services.document_service as doc_mod  # noqa: E402
from app.main import app  # noqa: E402


class DocumentUpdateApiTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        tmp_path = Path(self.tmp_dir.name)
        self.orig_db_path = db_mod.DATABASE_PATH
        self.orig_data_dir = db_mod.DATA_DIR
        self.orig_db_upload = db_mod.UPLOAD_DIR
        self.orig_doc_upload = doc_mod.UPLOAD_DIR

        db_mod.DATA_DIR = tmp_path / "data"
        db_mod.UPLOAD_DIR = db_mod.DATA_DIR / "uploads"
        db_mod.DATABASE_PATH = db_mod.DATA_DIR / "test_doc_update.db"
        doc_mod.UPLOAD_DIR = db_mod.UPLOAD_DIR
        db_mod.init_db()

    def tearDown(self):
        db_mod.DATABASE_PATH = self.orig_db_path
        db_mod.DATA_DIR = self.orig_data_dir
        db_mod.UPLOAD_DIR = self.orig_db_upload
        doc_mod.UPLOAD_DIR = self.orig_doc_upload
        self.tmp_dir.cleanup()

    def test_patch_document_persists_rename_and_workspace_move(self):
        with patch.dict(os.environ, {"DISABLE_MODEL_WARMUP": "1"}), \
             patch("app.api.workspaces.upsert_workspace_embedding"):
            client = TestClient(app, base_url="http://localhost")
            reg = client.post(
                "/api/v1/auth/register",
                json={"email": "docpatch@example.com", "password": "Password123!", "name": "Doc Patch"},
            )
            self.assertEqual(reg.status_code, 201, reg.text)
            headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

            ws_a = client.post("/api/v1/workspaces", json={"name": "WS A"}, headers=headers).json()["workspace"]["id"]
            ws_b = client.post("/api/v1/workspaces", json={"name": "WS B"}, headers=headers).json()["workspace"]["id"]

            conn = db_mod.get_db_connection()
            try:
                conn.execute(
                    """
                    INSERT INTO documents (id, workspace_id, file_name, file_type, file_size, file_path, total_pages, total_chunks, status)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    ("doc_patch_1", ws_a, "old-name.pdf", "pdf", 128, "/tmp/old-name.pdf", 1, 1, "indexed"),
                )
                conn.execute(
                    """
                    INSERT INTO document_chunks (id, document_id, workspace_id, chunk_index, page_number, token_count, content)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    ("chunk_patch_1", "doc_patch_1", ws_a, 0, 1, 5, "Nội dung tài liệu thử nghiệm"),
                )
                conn.execute(
                    """
                    INSERT INTO chunks_fts (chunk_id, document_id, workspace_id, content)
                    VALUES (?, ?, ?, ?)
                    """,
                    ("chunk_patch_1", "doc_patch_1", ws_a, "Nội dung tài liệu thử nghiệm"),
                )
                conn.commit()
            finally:
                conn.close()

            # 1. Đổi tên và di chuyển sang WS B
            res = client.patch(
                "/api/v1/documents/doc_patch_1",
                json={"file_name": "renamed-doc.pdf", "workspace_id": ws_b},
                headers=headers,
            )
            self.assertEqual(res.status_code, 200, res.text)
            updated = res.json()["document"]
            self.assertEqual(updated["file_name"], "renamed-doc.pdf")
            self.assertEqual(updated["workspace_id"], ws_b)

            # 2. Xác nhận persisted trên GET /documents của cả 2 workspace và trên document_chunks + chunks_fts
            docs_a = client.get(f"/api/v1/workspaces/{ws_a}/documents", headers=headers).json()["documents"]
            docs_b = client.get(f"/api/v1/workspaces/{ws_b}/documents", headers=headers).json()["documents"]
            self.assertEqual(len(docs_a), 0)
            self.assertEqual(len(docs_b), 1)
            self.assertEqual(docs_b[0]["file_name"], "renamed-doc.pdf")

            conn = db_mod.get_db_connection()
            try:
                chunk_ws = conn.execute(
                    "SELECT workspace_id FROM document_chunks WHERE id = ?",
                    ("chunk_patch_1",),
                ).fetchone()["workspace_id"]
                fts_ws = conn.execute(
                    "SELECT workspace_id FROM chunks_fts WHERE chunk_id = ?",
                    ("chunk_patch_1",),
                ).fetchone()["workspace_id"]
                self.assertEqual(chunk_ws, ws_b)
                self.assertEqual(fts_ws, ws_b)
            finally:
                conn.close()


if __name__ == "__main__":
    unittest.main()
