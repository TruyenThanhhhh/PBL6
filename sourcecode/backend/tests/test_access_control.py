"""Regression tests for study and document access control."""
import sys
import tempfile
import time
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import jwt
from fastapi.testclient import TestClient

import app.database as db
from app.config import APP_SECRET_KEY
from app.main import app


class AccessControlTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        root = Path(cls.temp.name)
        cls.db_patch = ExitStack()
        cls.db_patch.enter_context(patch.object(db, "DATA_DIR", root))
        cls.db_patch.enter_context(patch.object(db, "UPLOAD_DIR", root / "uploads"))
        cls.db_patch.enter_context(patch.object(db, "DATABASE_PATH", root / "test.db"))
        db.init_db()
        conn = db.get_db_connection()
        try:
            conn.executemany(
                "INSERT INTO users (id, email, name) VALUES (?, ?, ?)",
                [("alice", "alice@example.com", "Alice"), ("bob", "bob@example.com", "Bob")],
            )
            conn.executemany(
                "INSERT INTO workspaces (id, name, owner_user_id) VALUES (?, ?, ?)",
                [("a", "A", "alice"), ("a2", "A2", "alice"), ("b", "B", "bob")],
            )
            conn.executemany(
                """INSERT INTO documents
                   (id, workspace_id, file_name, file_type, file_size, file_path, status)
                   VALUES (?, ?, ?, 'txt', 1, 'test.txt', 'ready')""",
                [("da", "a", "a.txt"), ("da2", "a2", "a2.txt"), ("db", "b", "b.txt")],
            )
            conn.executemany(
                """INSERT INTO document_chunks
                   (id, document_id, workspace_id, chunk_index, content)
                   VALUES (?, 'da', 'a', ?, ?)""",
                [(f"chunk-{i}", i, f"Text {i}") for i in range(205)],
            )
            conn.executemany(
                "INSERT INTO notebooks (id, workspace_id, name) VALUES (?, ?, ?)",
                [("na", "a", "A"), ("nb", "b", "B"), ("na2", "a2", "A2")],
            )
            conn.executemany(
                "INSERT INTO chat_sessions (id, workspace_id, title) VALUES (?, ?, ?)",
                [("ca", "a", "A"), ("cb", "b", "Private")],
            )
            conn.execute(
                "INSERT INTO chat_messages (id, session_id, sender, content) VALUES ('secret', 'cb', 'user', 'Private')"
            )
            conn.execute(
                "INSERT INTO research_projects (id, workspace_id, title, question, report_markdown) "
                "VALUES ('pb', 'b', 'Private', 'Question', 'Secret report')"
            )
            conn.commit()
        finally:
            conn.close()
        cls.client = TestClient(app, base_url="http://localhost")
        cls.alice = {"Authorization": "Bearer " + jwt.encode(
            {"sub": "alice", "ver": 0, "exp": int(time.time()) + 3600}, APP_SECRET_KEY, algorithm="HS256"
        )}
        cls.bob = {"Authorization": "Bearer " + jwt.encode(
            {"sub": "bob", "ver": 0, "exp": int(time.time()) + 3600}, APP_SECRET_KEY, algorithm="HS256"
        )}

    @classmethod
    def tearDownClass(cls):
        cls.client.close()
        cls.db_patch.close()
        cls.temp.cleanup()

    def test_study_rejects_unauthorized_before_ai(self):
        endpoints = ("summary", "summary/stream", "quiz", "flashcards", "mindmap", "notes", "plan")
        generators = (
            "generate_ai_summary", "stream_ai_summary", "generate_ai_quiz",
            "generate_ai_flashcards", "generate_ai_mindmap", "generate_ai_notes", "generate_ai_plan",
        )
        with ExitStack() as stack:
            mocks = [stack.enter_context(patch("app.api.study." + name)) for name in generators]
            for endpoint in endpoints:
                for headers, body, expected in [
                    ({}, {"workspace_id": "a"}, 401),
                    ({"Authorization": "Bearer invalid"}, {"workspace_id": "a"}, 401),
                    (self.bob, {"workspace_id": "a"}, 404),
                    (self.alice, {"workspace_id": "b"}, 404),
                    (self.alice, {"workspace_id": "a", "document_id": "db"}, 404),
                    (self.alice, {"workspace_id": "a", "document_ids": ["da", "db"]}, 404),
                    (self.alice, {"workspace_id": "a", "document_ids": ["da2"]}, 404),
                    (self.alice, {"workspace_id": "a", "document_id": "da", "document_ids": ["db"]}, 404),
                    (self.alice, {"workspace_id": "a", "document_id": "missing"}, 404),
                ]:
                    with self.subTest(endpoint=endpoint, body=body, expected=expected):
                        response = self.client.post("/api/v1/study/" + endpoint, json=body, headers=headers)
                        self.assertEqual(response.status_code, expected, response.text)
            for mock in mocks:
                mock.assert_not_called()

    def test_study_allows_owned_sources(self):
        async def stream(**kwargs):
            yield "data: ok\n\n"

        endpoints = {
            "summary": "generate_ai_summary", "summary/stream": "stream_ai_summary",
            "quiz": "generate_ai_quiz", "flashcards": "generate_ai_flashcards",
            "mindmap": "generate_ai_mindmap", "notes": "generate_ai_notes", "plan": "generate_ai_plan",
        }
        for endpoint, name in endpoints.items():
            mock = patch("app.api.study." + name, side_effect=stream) if endpoint == "summary/stream" else patch(
                "app.api.study." + name, new_callable=AsyncMock, return_value={"ok": True}
            )
            with self.subTest(endpoint=endpoint), mock:
                response = self.client.post(
                    "/api/v1/study/" + endpoint,
                    json={"workspace_id": "a", "document_ids": ["da"]},
                    headers=self.alice,
                )
                self.assertEqual(response.status_code, 200, response.text)

    def test_document_routes_require_owner(self):
        for suffix in ("", "/chunks", "/guide", "/chunks/0"):
            url = "/api/v1/documents/da" + suffix
            for headers, expected in [({}, 401), ({"Authorization": "Bearer invalid"}, 401), (self.bob, 404)]:
                with self.subTest(suffix=suffix, expected=expected):
                    response = self.client.get(url, headers=headers)
                    self.assertEqual(response.status_code, expected, response.text)
        self.assertEqual(self.client.get("/api/v1/documents/da", headers=self.alice).status_code, 200)
        with patch("app.api.workspaces.build_document_guide", return_value={"ok": True}):
            self.assertEqual(self.client.get("/api/v1/documents/da/guide", headers=self.alice).status_code, 200)

    def test_chunk_limits_and_pagination(self):
        url = "/api/v1/documents/da/chunks"
        for limit in (0, -1, 201, 999999):
            self.assertEqual(self.client.get(url, params={"limit": limit}, headers=self.alice).status_code, 422)
        response = self.client.get(url, headers=self.alice)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(len(response.json()["chunks"]), 200)
        self.assertEqual(response.json()["total_chunks"], 205)
        response = self.client.get(url, params={"limit": 10, "offset": 200}, headers=self.alice)
        self.assertEqual(len(response.json()["chunks"]), 5)

    def test_export_requires_auth_and_limits_content(self):
        url = "/api/v1/study/export"
        self.assertEqual(self.client.post(url, json={"content": "test"}).status_code, 401)
        self.assertEqual(
            self.client.post(url, json={"content": "x" * 200_001}, headers=self.alice).status_code, 422
        )
        response = self.client.post(url, json={"content": "x" * 200_000, "format": "md"}, headers=self.alice)
        self.assertEqual(response.status_code, 200, response.text[:100])

    def test_chat_rejects_cross_workspace_before_ai_or_write(self):
        with patch("app.api.chat.answer_query", new_callable=AsyncMock) as answer, \
             patch("app.api.chat.stream_query") as stream:
            for endpoint in ("query", "stream"):
                for extra in (
                    {"conversation_id": "cb"},
                    {"selected_document_id": "db"},
                    {"document_ids": ["da", "da2"]},
                ):
                    response = self.client.post(
                        "/api/v1/chat/" + endpoint,
                        json={"workspace_id": "a", "query": "Hello", **extra}, headers=self.alice,
                    )
                    self.assertEqual(response.status_code, 404, response.text)
            response = self.client.post(
                "/api/v1/chat/stream",
                json={"workspace_id": "a", "query": "Hello", "notebook_id": "nb"}, headers=self.alice,
            )
            self.assertEqual(response.status_code, 404)
            answer.assert_not_called()
            stream.assert_not_called()
        conn = db.get_db_connection()
        try:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM chat_messages WHERE session_id='cb'").fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT title FROM chat_sessions WHERE id='cb'").fetchone()[0], "Private")
        finally:
            conn.close()

    def test_chat_owned_conversation_and_notebook_references(self):
        with patch("app.api.chat.answer_query", new_callable=AsyncMock, return_value={"answer": "OK"}) as answer:
            response = self.client.post(
                "/api/v1/chat/query", json={"workspace_id": "a", "conversation_id": "ca", "query": "Hello"},
                headers=self.alice,
            )
            self.assertEqual(response.status_code, 200, response.text)
            self.assertNotIn("Private", str(answer.call_args))
        for notebook in ("nb", "na2", "missing"):
            self.assertEqual(self.client.post(
                "/api/v1/workspaces/a/conversations", json={"notebook_id": notebook}, headers=self.alice
            ).status_code, 404)
            self.assertEqual(self.client.patch(
                "/api/v1/conversations/ca", json={"notebook_id": notebook}, headers=self.alice
            ).status_code, 404)
        self.assertEqual(self.client.patch(
            "/api/v1/conversations/ca", json={"notebook_id": "na"}, headers=self.alice
        ).status_code, 200)

    def test_stream_persists_only_in_owned_conversation(self):
        async def stream(**kwargs):
            kwargs["collector"]["full_answer"] = "Stream answer"
            yield "data: [DONE]\n\n"

        with patch("app.api.chat.stream_query", side_effect=stream):
            response = self.client.post(
                "/api/v1/chat/stream",
                json={"workspace_id": "a", "conversation_id": "ca", "query": "Follow up", "notebook_id": "na"},
                headers=self.alice,
            )
        self.assertEqual(response.status_code, 200, response.text)
        conn = db.get_db_connection()
        try:
            self.assertTrue(conn.execute(
                "SELECT 1 FROM chat_messages WHERE session_id='ca' AND content='Stream answer'"
            ).fetchone())
            self.assertFalse(conn.execute(
                "SELECT 1 FROM chat_messages WHERE session_id='cb' AND content='Stream answer'"
            ).fetchone())
        finally:
            conn.close()

    def test_diff_and_foreign_keys_are_scoped(self):
        for old, new in (("da", "db"), ("db", "da"), ("da", "da2")):
            response = self.client.post(
                "/api/v1/workspaces/a/documents/diff",
                json={"old_document_id": old, "new_document_id": new, "include_ai_summary": False},
                headers=self.alice,
            )
            self.assertEqual(response.status_code, 404, response.text)
        for payload in ({"notebook_id": "nb"}, {"document_id": "db"}, {"document_id": "missing"}):
            response = self.client.post(
                "/api/v1/workspaces/a/notes", json={"title": "Note", "content": "Text", **payload},
                headers=self.alice,
            )
            self.assertEqual(response.status_code, 404, response.text)
        for field, value in (("notebook_id", "nb"), ("replace_document_id", "db")):
            response = self.client.post(
                "/api/v1/workspaces/a/documents/upload",
                files={"file": ("test.txt", b"hello", "text/plain")}, data={field: value}, headers=self.alice,
            )
            self.assertEqual(response.status_code, 404, response.text)

    def test_research_cannot_overwrite_other_workspace(self):
        from app.services.research_service import _finalize_project_record, _upsert_project_start

        for endpoint in ("research", "research/stream"):
            for extra in ({"project_id": "pb"}, {"notebook_id": "nb"}, {"document_ids": ["db"]}):
                response = self.client.post(
                    "/api/v1/workspaces/a/" + endpoint, json={"question": "Question", **extra}, headers=self.alice,
                )
                self.assertEqual(response.status_code, 404, response.text)
        self.assertIsNone(_finalize_project_record("pb", "a", "Overwrite", []))
        project = _upsert_project_start("pa", "a", "na", "Title", "Question", ["da"], False, "local")
        self.assertEqual(project["workspaceId"], "a")
        self.assertEqual(_finalize_project_record("pa", "a", "Report", [])["report"], "Report")
        conn = db.get_db_connection()
        try:
            self.assertEqual(conn.execute(
                "SELECT report_markdown FROM research_projects WHERE id='pb'"
            ).fetchone()[0], "Secret report")
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
