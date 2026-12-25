import asyncio
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from app import config as cfg_mod
from app import database as db_mod
from app.main import app
from app.services import ai_router as router_mod
from app.services import document_service as doc_mod
from app.services import retrieval_service as ret_mod
from app.services.embedding_service import pack_vector


class Sprint2OptimizationsTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        root = Path(self.tmp_dir.name)
        self.orig_db = db_mod.DATABASE_PATH
        self.orig_data = db_mod.DATA_DIR
        self.orig_upload = db_mod.UPLOAD_DIR
        self.orig_doc_upload = doc_mod.UPLOAD_DIR

        db_mod.DATA_DIR = root / "data"
        db_mod.UPLOAD_DIR = root / "data" / "uploads"
        db_mod.DATABASE_PATH = root / "data" / "test_opt.db"
        cfg_mod.DATABASE_PATH = db_mod.DATABASE_PATH
        doc_mod.UPLOAD_DIR = db_mod.UPLOAD_DIR
        db_mod.init_db()
        ret_mod.invalidate_workspace_vector_cache()

    def tearDown(self):
        ret_mod.invalidate_workspace_vector_cache()
        db_mod.DATABASE_PATH = self.orig_db
        db_mod.DATA_DIR = self.orig_data
        db_mod.UPLOAD_DIR = self.orig_upload
        cfg_mod.DATABASE_PATH = self.orig_db
        doc_mod.UPLOAD_DIR = self.orig_doc_upload
        self.tmp_dir.cleanup()

    def test_db_composite_indexes_migrations_and_safe_backup(self):
        conn = db_mod.get_db_connection()
        try:
            indexes = {
                row["name"]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'index'"
                ).fetchall()
            }
            self.assertIn("idx_chunks_doc_idx", indexes)
            self.assertIn("idx_chunks_ws_hash", indexes)
            self.assertIn("idx_messages_session_created", indexes)
            self.assertNotIn("idx_chunks_doc", indexes)
            self.assertNotIn("idx_messages_session", indexes)

            journal_mode = str(conn.execute("PRAGMA journal_mode").fetchone()[0]).lower()
            busy_timeout = int(conn.execute("PRAGMA busy_timeout").fetchone()[0])
            self.assertEqual(journal_mode, "wal")
            self.assertEqual(busy_timeout, 30000)

            migs = {
                row["version"]
                for row in conn.execute("SELECT version FROM schema_migrations").fetchall()
            }
            self.assertIn("2026.12.25_wal_composite_indexes_chunk_hash", migs)

            plan = " ".join(
                str(r["detail"])
                for r in conn.execute(
                    "EXPLAIN QUERY PLAN SELECT content FROM document_chunks WHERE document_id = 'd1' ORDER BY chunk_index ASC"
                ).fetchall()
            )
            self.assertIn("idx_chunks_doc_idx", plan)
            self.assertNotIn("TEMP B-TREE", plan.upper())
        finally:
            conn.close()

        backup_path = Path(self.tmp_dir.name) / "backups" / "snapshot.db"
        out_path = db_mod.backup_database_safe(backup_path)
        self.assertTrue(out_path.exists())
        bconn = sqlite3.connect(out_path)
        try:
            cnt = bconn.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0]
            self.assertGreaterEqual(cnt, 1)
        finally:
            bconn.close()

    def test_float16_normalized_vector_cache(self):
        import numpy as np

        conn = db_mod.get_db_connection()
        try:
            conn.execute(
                "INSERT INTO workspaces (id, name, description, category, icon) VALUES (?, ?, ?, ?, ?)",
                ("ws_f16", "WS F16", "", "Chung", "folder"),
            )
            conn.execute(
                """
                INSERT INTO documents (id, workspace_id, file_name, file_type, file_size, file_path, status, is_latest)
                VALUES (?, ?, ?, ?, ?, ?, ?, 1)
                """,
                ("doc_f16", "ws_f16", "a.txt", "txt", 10, "a.txt", "indexed"),
            )
            conn.execute(
                """
                INSERT INTO document_chunks (id, document_id, workspace_id, chunk_index, page_number, token_count, content, chunk_hash)
                VALUES (?, ?, ?, 0, 1, 5, 'hello world', 'h1')
                """,
                ("ch_f16", "doc_f16", "ws_f16"),
            )
            conn.execute(
                "INSERT INTO chunk_embeddings (chunk_id, model, dimensions, vector) VALUES (?, ?, ?, ?)",
                ("ch_f16", cfg_mod.EMBEDDING_MODEL, 4, pack_vector([3.0, 4.0, 0.0, 0.0])),
            )
            conn.commit()
            vec_idx = ret_mod._get_workspace_vector_index(conn.cursor(), "ws_f16")
            mat = vec_idx["buckets"][4]["matrix"]
            self.assertEqual(mat.dtype, np.float16)
            self.assertAlmostEqual(float(mat[0][0]), 0.6, places=2)
            self.assertAlmostEqual(float(mat[0][1]), 0.8, places=2)
        finally:
            conn.close()

    def test_chunk_hash_reuses_unchanged_vectors_on_v2_upload(self):
        conn = db_mod.get_db_connection()
        try:
            conn.execute(
                "INSERT INTO workspaces (id, name, description, category, icon) VALUES (?, ?, ?, ?, ?)",
                ("ws_dedup", "WS Dedup", "", "Chung", "folder"),
            )
            conn.commit()
        finally:
            conn.close()

        p1 = ("Chương 1: Tổng quan kiến trúc hệ thống tri thức cá nhân. " * 25).strip()
        p2_v1 = ("Chương 2: Quy định bảo mật phiên bản 1 năm 2025. " * 25).strip()
        p2_v2 = ("Chương 2: Quy định bảo mật phiên bản 2 năm 2026 đã cập nhật mới. " * 25).strip()

        embed_calls = []

        def _fake_embed(texts, **_kwargs):
            embed_calls.append(len(texts))
            return [[0.5, 0.5, 0.5, 0.5] for _ in texts]

        with patch.object(doc_mod, "embed_texts", side_effect=_fake_embed):
            v1_text = f"{p1}\n\n{p2_v1}".encode("utf-8")
            res1 = doc_mod.process_and_index_document(
                workspace_id="ws_dedup",
                file_name="policy.txt",
                file_bytes=v1_text,
            )
            v1_embedded = embed_calls[-1]
            self.assertGreaterEqual(v1_embedded, 2)

            v2_text = f"{p1}\n\n{p2_v2}".encode("utf-8")
            res2 = doc_mod.process_and_index_document(
                workspace_id="ws_dedup",
                file_name="policy.txt",
                file_bytes=v2_text,
                auto_version=True,
            )
            v2_embedded = embed_calls[-1]
            self.assertEqual(res2["version_number"], 2)
            # Chunk Chương 1 không đổi phải được tái sử dụng vector -> số chunk gọi embed_texts ở v2 ít hơn v1
            self.assertLess(v2_embedded, v1_embedded)

            conn2 = db_mod.get_db_connection()
            try:
                v2_emb_cnt = conn2.execute(
                    """
                    SELECT COUNT(*) FROM chunk_embeddings ce
                    JOIN document_chunks dc ON dc.id = ce.chunk_id
                    WHERE dc.document_id = ?
                    """,
                    (res2["document_id"],),
                ).fetchone()[0]
                self.assertEqual(v2_emb_cnt, res2["total_chunks"])
            finally:
                conn2.close()

    def test_parallel_hybrid_retrieval_runs_concurrently_and_isolates_web_error(self):
        async def _slow_local(**_kwargs):
            await asyncio.sleep(0.15)
            return [{"chunk_id": "c1", "document_id": "d1", "document_name": "a.pdf", "content": "Nội dung local", "page_number": 1}]

        async def _slow_web(_q):
            await asyncio.sleep(0.15)
            return [{"title": "Web 1", "url": "https://example.com", "snippet": "Nội dung web"}]

        async def _fake_gen(query, local_sources, model_name, web_sources, **_kw):
            return {
                "answer": "OK",
                "citations": [],
                "model_used": model_name,
                "engine": "ollama_local",
                "local_count": len(local_sources),
                "web_count": len(web_sources or []),
            }

        with patch.object(router_mod, "_retrieve_local_sources", side_effect=_slow_local), \
             patch.object(router_mod, "search_web", side_effect=_slow_web), \
             patch.object(router_mod, "generate_rag_answer", side_effect=_fake_gen):
            t0 = time.perf_counter()
            res = asyncio.run(
                router_mod.answer_query(
                    workspace_id="ws1",
                    query="Giải thích cơ chế hybrid RAG",
                    mode="hybrid",
                    include_web=True,
                )
            )
            dt = time.perf_counter() - t0
            # Chạy song song: tổng thời gian gần max(0.15, 0.15) thay vì tuần tự >= 0.30s
            self.assertLess(dt, 0.27)
            self.assertEqual(res["web_search"], "online")

        # Nếu Web Search ném lỗi, Local RAG vẫn hoạt động bình thường
        async def _failing_web(_q):
            raise RuntimeError("network down")

        with patch.object(router_mod, "_retrieve_local_sources", side_effect=_slow_local), \
             patch.object(router_mod, "search_web", side_effect=_failing_web), \
             patch.object(router_mod, "generate_rag_answer", side_effect=_fake_gen):
            res_err = asyncio.run(
                router_mod.answer_query(
                    workspace_id="ws1",
                    query="Giải thích cơ chế hybrid RAG",
                    mode="hybrid",
                    include_web=True,
                )
            )
            self.assertEqual(res_err["answer"], "OK")
            self.assertEqual(res_err["web_search"], "unavailable_or_no_results")

        # CancelledError (BaseException) phải được truyền thẳng ra ngoài thay vì bị nuốt
        async def _cancelled_web(_q):
            raise asyncio.CancelledError()

        with patch.object(router_mod, "_retrieve_local_sources", side_effect=_slow_local), \
             patch.object(router_mod, "search_web", side_effect=_cancelled_web), \
             patch.object(router_mod, "generate_rag_answer", side_effect=_fake_gen):
            with self.assertRaises(asyncio.CancelledError):
                asyncio.run(
                    router_mod.answer_query(
                        workspace_id="ws1",
                        query="Giải thích cơ chế hybrid RAG",
                        mode="hybrid",
                        include_web=True,
                    )
                )

    def test_gzip_middleware_compresses_large_json_and_skips_stream(self):
        client = TestClient(app)
        resp = client.get("/openapi.json", headers={"Accept-Encoding": "gzip"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.headers.get("content-encoding"), "gzip")

        # Kiểm tra middleware bỏ qua nén cho route /stream hoặc Accept: text/event-stream
        from fastapi import FastAPI
        from fastapi.responses import PlainTextResponse
        from app.main import _SSESafeGZipMiddleware

        mini_app = FastAPI()
        mini_app.add_middleware(_SSESafeGZipMiddleware, minimum_size=100)

        @mini_app.get("/api/test/stream")
        def _fake_stream_route():
            return PlainTextResponse("data: " + ("x" * 2000) + "\n\n", media_type="text/event-stream")

        mini_client = TestClient(mini_app)
        s_resp = mini_client.get("/api/test/stream", headers={"Accept-Encoding": "gzip"})
        self.assertEqual(s_resp.status_code, 200)
        self.assertIsNone(s_resp.headers.get("content-encoding"))


if __name__ == "__main__":
    unittest.main()
