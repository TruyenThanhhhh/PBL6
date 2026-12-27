"""API pagination tests for Issue #44: documents, conversations, messages, notes, study-artifacts, activities, workspaces."""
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
from app.main import app  # noqa: E402
from app.services.concurrency_service import auth_rate_limiter  # noqa: E402


class ApiPaginationTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        tmp_path = Path(self.tmp_dir.name)
        self.orig_db_path = db_mod.DATABASE_PATH
        self.orig_data_dir = db_mod.DATA_DIR
        self.orig_db_upload = db_mod.UPLOAD_DIR

        db_mod.DATA_DIR = tmp_path / "data"
        db_mod.UPLOAD_DIR = db_mod.DATA_DIR / "uploads"
        db_mod.DATABASE_PATH = db_mod.DATA_DIR / "test_pagination.db"
        db_mod.init_db()
        auth_rate_limiter.reset()

        self.env_patch = patch.dict(os.environ, {"DISABLE_MODEL_WARMUP": "1"})
        self.env_patch.start()
        self.client = TestClient(app, base_url="http://localhost")

        reg = self.client.post(
            "/api/v1/auth/register",
            json={"email": "pager@example.com", "password": "Password123!", "name": "Pager User"},
        )
        self.assertEqual(reg.status_code, 201, reg.text)
        self.headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
        self.ws_id = reg.json()["workspace_id"]

    def tearDown(self):
        self.client.close()
        self.env_patch.stop()
        auth_rate_limiter.reset()
        db_mod.DATABASE_PATH = self.orig_db_path
        db_mod.DATA_DIR = self.orig_data_dir
        db_mod.UPLOAD_DIR = self.orig_db_upload
        self.tmp_dir.cleanup()

    def test_documents_notes_artifacts_activities_and_workspaces_pagination(self):
        # Tạo thêm 2 workspaces (tổng 3)
        self.client.post("/api/v1/workspaces", json={"name": "WS 2"}, headers=self.headers)
        self.client.post("/api/v1/workspaces", json={"name": "WS 3"}, headers=self.headers)

        ws_p1 = self.client.get("/api/v1/workspaces?limit=2&offset=0", headers=self.headers)
        self.assertEqual(ws_p1.status_code, 200)
        ws_b1 = ws_p1.json()
        self.assertEqual(ws_b1["total"], 3)
        self.assertEqual(len(ws_b1["workspaces"]), 2)
        self.assertTrue(ws_b1["has_more"])

        ws_p2 = self.client.get("/api/v1/workspaces?limit=2&offset=2", headers=self.headers)
        ws_b2 = ws_p2.json()
        self.assertEqual(len(ws_b2["workspaces"]), 1)
        self.assertFalse(ws_b2["has_more"])

        # Seed 5 documents + 4 activities trực tiếp vào SQLite để kiểm tra phân trang nhanh & chính xác
        conn = db_mod.get_db_connection()
        try:
            for i in range(1, 6):
                conn.execute(
                    """
                    INSERT INTO documents (id, workspace_id, file_name, file_type, file_size, file_path, status, created_at)
                    VALUES (?, ?, ?, 'txt', 100, '/tmp/f.txt', 'indexed', ?)
                    """,
                    (f"doc_{i}", self.ws_id, f"file_{i}.txt", f"2026-12-26 00:00:0{i}"),
                )
            for i in range(1, 5):
                conn.execute(
                    """
                    INSERT INTO user_activities (id, workspace_id, activity_type, message, created_at)
                    VALUES (?, ?, 'document', ?, ?)
                    """,
                    (f"act_{i}", self.ws_id, f"Activity {i}", f"2026-12-26 00:00:0{i}"),
                )
            conn.commit()
        finally:
            conn.close()

        # Documents pagination
        d1 = self.client.get(f"/api/v1/workspaces/{self.ws_id}/documents?limit=2&offset=0", headers=self.headers).json()
        d2 = self.client.get(f"/api/v1/workspaces/{self.ws_id}/documents?limit=2&offset=2", headers=self.headers).json()
        d3 = self.client.get(f"/api/v1/workspaces/{self.ws_id}/documents?limit=2&offset=4", headers=self.headers).json()
        self.assertEqual(d1["total"], 5)
        self.assertTrue(d1["has_more"])
        self.assertTrue(d2["has_more"])
        self.assertFalse(d3["has_more"])
        ids = [d["id"] for d in d1["documents"] + d2["documents"] + d3["documents"]]
        self.assertEqual(ids, ["doc_5", "doc_4", "doc_3", "doc_2", "doc_1"])

        # Default call (không truyền limit/offset) vẫn tương thích ngược & có metadata
        d_default = self.client.get(f"/api/v1/workspaces/{self.ws_id}/documents", headers=self.headers).json()
        self.assertEqual(len(d_default["documents"]), 5)
        self.assertEqual(d_default["total"], 5)
        self.assertFalse(d_default["has_more"])

        # Notes pagination
        for i in range(3):
            res = self.client.post(
                f"/api/v1/workspaces/{self.ws_id}/notes",
                json={"title": f"Note {i}", "content": f"Body {i}"},
                headers=self.headers,
            )
            self.assertEqual(res.status_code, 201)
        n1 = self.client.get(f"/api/v1/workspaces/{self.ws_id}/notes?limit=2&offset=0", headers=self.headers).json()
        n2 = self.client.get(f"/api/v1/workspaces/{self.ws_id}/notes?limit=2&offset=2", headers=self.headers).json()
        self.assertEqual(n1["total"], 3)
        self.assertTrue(n1["has_more"])
        self.assertEqual(len(n2["notes"]), 1)
        self.assertFalse(n2["has_more"])

        # Study artifacts pagination (unfiltered + filtered by artifact_type)
        for i in range(4):
            kind = "quiz" if i < 3 else "summary"
            res = self.client.post(
                f"/api/v1/workspaces/{self.ws_id}/study-artifacts",
                json={"artifact_type": kind, "title": f"Art {i}", "data": {"idx": i}},
                headers=self.headers,
            )
            self.assertEqual(res.status_code, 201)
        a_all = self.client.get(
            f"/api/v1/workspaces/{self.ws_id}/study-artifacts?limit=2&offset=0",
            headers=self.headers,
        ).json()
        self.assertEqual(a_all["total"], 4)
        self.assertTrue(a_all["has_more"])
        a_quiz = self.client.get(
            f"/api/v1/workspaces/{self.ws_id}/study-artifacts?artifact_type=quiz&limit=2&offset=2",
            headers=self.headers,
        ).json()
        self.assertEqual(a_quiz["total"], 3)
        self.assertEqual(len(a_quiz["artifacts"]), 1)
        self.assertFalse(a_quiz["has_more"])

        # Activities pagination
        act1 = self.client.get(f"/api/v1/workspaces/{self.ws_id}/activities?limit=2&offset=0", headers=self.headers).json()
        self.assertEqual(act1["total"], 4)
        self.assertEqual(len(act1["activities"]), 2)
        self.assertTrue(act1["has_more"])

    def test_conversations_and_messages_pagination_asc_and_desc(self):
        conv_ids = []
        for i in range(3):
            res = self.client.post(
                f"/api/v1/workspaces/{self.ws_id}/conversations",
                json={"title": f"Conv {i}"},
                headers=self.headers,
            )
            self.assertEqual(res.status_code, 201)
            conv_ids.append(res.json()["conversation"]["id"])

        c_p1 = self.client.get(
            f"/api/v1/workspaces/{self.ws_id}/conversations?limit=2&offset=0",
            headers=self.headers,
        ).json()
        c_p2 = self.client.get(
            f"/api/v1/workspaces/{self.ws_id}/conversations?limit=2&offset=2",
            headers=self.headers,
        ).json()
        self.assertEqual(c_p1["total"], 3)
        self.assertTrue(c_p1["has_more"])
        self.assertEqual(len(c_p2["conversations"]), 1)
        self.assertFalse(c_p2["has_more"])

        # Thêm 5 tin nhắn theo thứ tự thời gian vào conv_ids[0]
        conv_id = conv_ids[0]
        for idx in range(1, 6):
            r = self.client.post(
                f"/api/v1/conversations/{conv_id}/messages",
                json={"role": "user" if idx % 2 else "assistant", "content": f"Message {idx}"},
                headers=self.headers,
            )
            self.assertEqual(r.status_code, 201)

        # order=asc (mặc định): trang 1 = [1, 2], trang 2 = [3, 4], trang 3 = [5]
        m_asc_1 = self.client.get(
            f"/api/v1/conversations/{conv_id}/messages?limit=2&offset=0",
            headers=self.headers,
        ).json()
        self.assertEqual(m_asc_1["total"], 5)
        self.assertTrue(m_asc_1["has_more"])
        self.assertEqual([m["content"] for m in m_asc_1["messages"]], ["Message 1", "Message 2"])

        # order=desc (UI chat tải tin mới nhất trước rồi tải thêm tin cũ hơn):
        # trang 1 (offset=0, limit=2) -> [Message 4, Message 5] (giữ thứ tự thời gian ASC)
        # trang 2 (offset=2, limit=2) -> [Message 2, Message 3]
        # trang 3 (offset=4, limit=2) -> [Message 1], has_more=False
        m_desc_1 = self.client.get(
            f"/api/v1/conversations/{conv_id}/messages?limit=2&offset=0&order=desc",
            headers=self.headers,
        ).json()
        m_desc_2 = self.client.get(
            f"/api/v1/conversations/{conv_id}/messages?limit=2&offset=2&order=desc",
            headers=self.headers,
        ).json()
        m_desc_3 = self.client.get(
            f"/api/v1/conversations/{conv_id}/messages?limit=2&offset=4&order=desc",
            headers=self.headers,
        ).json()
        self.assertEqual([m["content"] for m in m_desc_1["messages"]], ["Message 4", "Message 5"])
        self.assertTrue(m_desc_1["has_more"])
        self.assertEqual([m["content"] for m in m_desc_2["messages"]], ["Message 2", "Message 3"])
        self.assertTrue(m_desc_2["has_more"])
        self.assertEqual([m["content"] for m in m_desc_3["messages"]], ["Message 1"])
        self.assertFalse(m_desc_3["has_more"])

        # Kiểm tra validation biên limit/offset
        self.assertEqual(
            self.client.get(f"/api/v1/workspaces/{self.ws_id}/documents?limit=0", headers=self.headers).status_code,
            422,
        )
        self.assertEqual(
            self.client.get(f"/api/v1/workspaces/{self.ws_id}/documents?limit=500", headers=self.headers).status_code,
            422,
        )
        self.assertEqual(
            self.client.get(f"/api/v1/workspaces/{self.ws_id}/documents?offset=-1", headers=self.headers).status_code,
            422,
        )


if __name__ == "__main__":
    unittest.main()
