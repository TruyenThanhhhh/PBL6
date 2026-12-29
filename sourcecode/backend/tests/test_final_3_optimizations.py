"""Unit tests for Issues #47 (float16 L2 vector cache), #48 (version-invalidated TTL/LRU query cache), and #50 (SSE-safe GZip)."""
import asyncio
import sqlite3
import struct
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi import FastAPI
from fastapi.responses import PlainTextResponse
from fastapi.testclient import TestClient

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

import app.database as db_mod
from app.config import EMBEDDING_MODEL
from app.main import _SSESafeGZipMiddleware, app
from app.services import ai_router as router_mod
from app.services.query_cache_service import QueryAnswerCache, query_answer_cache
from app.services.retrieval import vector_cache as vc_mod


class FinalThreeOptimizationsTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.orig_db_path = db_mod.DATABASE_PATH
        db_mod.DATABASE_PATH = Path(self.tmp_dir.name) / "opt_test.db"
        db_mod.init_db()
        vc_mod.invalidate_workspace_vector_cache()
        query_answer_cache.clear()

    def tearDown(self):
        vc_mod.invalidate_workspace_vector_cache()
        query_answer_cache.clear()
        db_mod.DATABASE_PATH = self.orig_db_path
        self.tmp_dir.cleanup()

    def test_issue47_float16_l2_normalized_vector_cache_halves_ram_and_preserves_cosine(self):
        import numpy as np

        conn = db_mod.get_db_connection()
        try:
            conn.execute(
                "INSERT INTO workspaces (id, name, description, category, icon) VALUES (?, ?, ?, ?, ?)",
                ("ws_f16", "WS Float16", "", "Chung", "folder"),
            )
            conn.execute(
                """
                INSERT INTO documents (id, workspace_id, file_name, file_type, file_size, file_path, status, is_latest)
                VALUES (?, ?, ?, ?, ?, ?, ?, 1)
                """,
                ("doc_f16", "ws_f16", "math.txt", "txt", 10, "math.txt", "indexed"),
            )
            conn.execute(
                """
                INSERT INTO document_chunks (id, document_id, workspace_id, chunk_index, page_number, token_count, content)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                ("chunk_f16", "doc_f16", "ws_f16", 0, 1, 8, "Noi dung kiem thu float16"),
            )
            # Vector [3, 4, 0, 0] -> L2 normalized = [0.6, 0.8, 0.0, 0.0]
            blob = struct.pack("<4f", 3.0, 4.0, 0.0, 0.0)
            conn.execute(
                "INSERT INTO chunk_embeddings (chunk_id, model, dimensions, vector) VALUES (?, ?, ?, ?)",
                ("chunk_f16", EMBEDDING_MODEL, 4, blob),
            )
            conn.commit()

            vec_idx = vc_mod._get_workspace_vector_index(conn.cursor(), "ws_f16")
            mat = vec_idx["buckets"][4]["matrix"]
            self.assertEqual(mat.dtype, np.float16)
            self.assertEqual(mat.nbytes, 4 * 2)  # 50% of float32 (16 bytes)
            self.assertAlmostEqual(float(mat[0][0]), 0.6, places=2)
            self.assertAlmostEqual(float(mat[0][1]), 0.8, places=2)

            with patch.object(vc_mod, "_get_embed_texts", return_value=lambda _q: [[3.0, 4.0, 0.0, 0.0]]):
                hits = vc_mod._search_dense_candidates(conn.cursor(), "ws_f16", "kiem thu", 5, None, None)
                self.assertEqual(len(hits), 1)
                self.assertAlmostEqual(hits[0]["score"], 1.0, places=2)
        finally:
            conn.close()

    def test_issue48_query_cache_hits_under_100ms_and_invalidates_on_doc_change_or_bypass(self):
        retrieval_calls = 0
        llm_calls = 0

        async def _fake_retrieve(**_kwargs):
            nonlocal retrieval_calls
            retrieval_calls += 1
            return [
                {
                    "chunk_id": "c1",
                    "document_id": "d1",
                    "document_name": "doc.pdf",
                    "content": "Kien truc RAG cuc bo",
                    "page_number": 1,
                }
            ], []

        async def _fake_gen(query, local_sources, model_name, web_sources, **_kw):
            nonlocal llm_calls
            llm_calls += 1
            return {
                "answer": f"Tra loi #{llm_calls} cho {query}",
                "citations": [{"ref_id": 1, "document_id": "d1", "document_name": "doc.pdf"}],
                "model_used": model_name,
                "engine": "ollama_local",
            }

        with patch.object(router_mod, "_retrieve_sources_parallel", side_effect=_fake_retrieve), \
             patch.object(router_mod, "generate_rag_answer", side_effect=_fake_gen):
            # 1st call -> cache miss
            r1 = asyncio.run(
                router_mod.answer_query(
                    workspace_id="ws_cache",
                    query="  Kien truc RAG la gi?  ",
                    mode="local",
                    user_id="user_1",
                )
            )
            self.assertFalse(r1.get("cache_hit"))
            self.assertEqual(llm_calls, 1)

            # 2nd identical call (normalized whitespace/case) -> cache hit < 100ms
            t0 = time.perf_counter()
            r2 = asyncio.run(
                router_mod.answer_query(
                    workspace_id="ws_cache",
                    query="kien truc rag la gi?",
                    mode="local",
                    user_id="user_1",
                )
            )
            dt_ms = (time.perf_counter() - t0) * 1000.0
            self.assertTrue(r2.get("cache_hit"))
            self.assertLess(dt_ms, 100.0)
            self.assertEqual(r2["answer"], r1["answer"])
            self.assertEqual(llm_calls, 1)

            # 3rd call with bypass_cache=True (Regenerate) -> bypasses cache
            r3 = asyncio.run(
                router_mod.answer_query(
                    workspace_id="ws_cache",
                    query="kien truc rag la gi?",
                    mode="local",
                    user_id="user_1",
                    bypass_cache=True,
                )
            )
            self.assertFalse(r3.get("cache_hit"))
            self.assertEqual(llm_calls, 2)

            # 4th call after document mutation (invalidate_workspace_vector_cache) -> cache invalidated
            vc_mod.invalidate_workspace_vector_cache("ws_cache")
            r4 = asyncio.run(
                router_mod.answer_query(
                    workspace_id="ws_cache",
                    query="kien truc rag la gi?",
                    mode="local",
                    user_id="user_1",
                )
            )
            self.assertFalse(r4.get("cache_hit"))
            self.assertEqual(llm_calls, 3)

            # 5th call with conversation history -> bypasses cache
            r5 = asyncio.run(
                router_mod.answer_query(
                    workspace_id="ws_cache",
                    query="kien truc rag la gi?",
                    mode="local",
                    user_id="user_1",
                    history=[{"role": "user", "content": "Cau truoc"}],
                )
            )
            self.assertFalse(r5.get("cache_hit"))
            self.assertEqual(llm_calls, 4)

    def test_issue48_stream_query_caches_and_replays_instantly(self):
        stream_calls = 0

        async def _fake_retrieve(**_kwargs):
            return [{"chunk_id": "c1", "document_id": "d1", "document_name": "a.pdf", "content": "Text", "page_number": 1}], []

        async def _fake_stream(query, local_sources, selected_model, web_sources, collector=None, **_kw):
            nonlocal stream_calls
            stream_calls += 1
            if collector is not None:
                collector["full_answer"] = "Noi dung stream da cache"
                collector["citations"] = [{"ref_id": 1, "document_id": "d1", "document_name": "a.pdf"}]
                collector["model_used"] = selected_model
                collector["engine"] = "ollama_local"
            yield 'data: {"token": "Noi dung stream da cache"}\n\n'
            yield "data: [DONE]\n\n"

        async def _collect(bypass=False):
            out = []
            col = {}
            async for chunk in router_mod.stream_query(
                workspace_id="ws_stream",
                query="Tom tat noi dung",
                mode="local",
                user_id="u1",
                collector=col,
                bypass_cache=bypass,
            ):
                out.append(chunk)
            return out, col

        with patch.object(router_mod, "_retrieve_sources_parallel", side_effect=_fake_retrieve), \
             patch.object(router_mod, "stream_rag_answer", side_effect=_fake_stream):
            _, c1 = asyncio.run(_collect(False))
            self.assertEqual(stream_calls, 1)
            self.assertEqual(c1["full_answer"], "Noi dung stream da cache")

            t0 = time.perf_counter()
            chunks2, c2 = asyncio.run(_collect(False))
            self.assertLess((time.perf_counter() - t0) * 1000.0, 100.0)
            self.assertEqual(stream_calls, 1)
            self.assertTrue(c2.get("cache_hit"))
            self.assertTrue(any('"cache_hit": true' in ch for ch in chunks2))

            # bypass_cache=True (Regenerate) trên stream_query phải bỏ qua cache
            _, c3 = asyncio.run(_collect(True))
            self.assertEqual(stream_calls, 2)
            self.assertFalse(c3.get("cache_hit"))

            # Invalidation workspace phải làm mất cache trên stream_query
            vc_mod.invalidate_workspace_vector_cache("ws_stream")
            _, c4 = asyncio.run(_collect(False))
            self.assertEqual(stream_calls, 3)
            self.assertFalse(c4.get("cache_hit"))

    def test_issue48_fallback_pipeline_not_cached_and_ttl_lru_global_invalidation(self):
        calls = 0

        async def _fake_retrieve(**_kwargs):
            return [{"chunk_id": "c1", "document_id": "d1", "document_name": "a.pdf", "content": "Text", "page_number": 1}], []

        async def _fallback_gen(query, local_sources, model_name, web_sources, **_kw):
            nonlocal calls
            calls += 1
            return {
                "answer": f"Fallback #{calls}: Ollama dang ban",
                "citations": [],
                "model_used": model_name,
                "engine": "fallback_pipeline",
            }

        with patch.object(router_mod, "_retrieve_sources_parallel", side_effect=_fake_retrieve), \
             patch.object(router_mod, "generate_rag_answer", side_effect=_fallback_gen):
            r1 = asyncio.run(router_mod.answer_query(workspace_id="ws_fb", query="Hoi test", mode="local", user_id="u1"))
            r2 = asyncio.run(router_mod.answer_query(workspace_id="ws_fb", query="Hoi test", mode="local", user_id="u1"))
            self.assertFalse(r1.get("cache_hit"))
            self.assertFalse(r2.get("cache_hit"))
            self.assertEqual(calls, 2)

        # Kiểm tra TTL expiry, LRU eviction, top_k isolation và global invalidation cho in-flight request
        small_cache = QueryAnswerCache(max_entries=16, ttl_seconds=5.0)
        k_top5 = small_cache.build_key(
            user_id="u1", workspace_id="ws_a", selected_document_id=None, document_ids=None,
            mode="local", model="m1", reasoning_mode="auto", query="q", top_k=5,
        )
        k_top10 = small_cache.build_key(
            user_id="u1", workspace_id="ws_a", selected_document_id=None, document_ids=None,
            mode="local", model="m1", reasoning_mode="auto", query="q", top_k=10,
        )
        self.assertNotEqual(k_top5, k_top10)

        # Global invalidation chặn in-flight request chưa từng bump workspace ghi dữ liệu cũ
        inflight_key = small_cache.build_key(
            user_id="u1", workspace_id="ws_new", selected_document_id=None, document_ids=None,
            mode="local", model="m1", reasoning_mode="auto", query="inflight", top_k=8,
        )
        small_cache.bump_workspace_version(None)
        small_cache.set(inflight_key, {"answer": "stale"})
        self.assertIsNone(small_cache.get(inflight_key))

        # LRU eviction khi vượt max_entries=16
        keys = []
        for i in range(18):
            k = small_cache.build_key(
                user_id="u1", workspace_id="ws_lru", selected_document_id=None, document_ids=None,
                mode="local", model="m1", reasoning_mode="auto", query=f"query {i}", top_k=8,
            )
            small_cache.set(k, {"answer": f"ans {i}"})
            keys.append(k)
        self.assertIsNone(small_cache.get(keys[0]))
        self.assertIsNone(small_cache.get(keys[1]))
        self.assertIsNotNone(small_cache.get(keys[-1]))

        # TTL expiry
        with patch("app.services.query_cache_service.time.monotonic", side_effect=[1000.0, 1006.0]):
            k_ttl = small_cache.build_key(
                user_id="u1", workspace_id="ws_ttl", selected_document_id=None, document_ids=None,
                mode="local", model="m1", reasoning_mode="auto", query="ttl q", top_k=8,
            )
            small_cache.set(k_ttl, {"answer": "short lived"})
            self.assertIsNone(small_cache.get(k_ttl))

    def test_issue50_gzip_compresses_large_json_and_skips_sse_stream(self):
        client = TestClient(app, base_url="http://localhost")
        resp = client.get("/openapi.json", headers={"Accept-Encoding": "gzip"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.headers.get("content-encoding"), "gzip")

        mini_app = FastAPI()
        mini_app.add_middleware(_SSESafeGZipMiddleware, minimum_size=100)

        @mini_app.get("/api/v1/chat/stream")
        def _fake_stream():
            return PlainTextResponse("data: " + ("x" * 2000) + "\n\n", media_type="text/event-stream")

        @mini_app.get("/api/v1/notes")
        def _fake_sse_accept():
            return PlainTextResponse("data: " + ("y" * 2000) + "\n\n", media_type="text/event-stream")

        mini_client = TestClient(mini_app)
        s_resp = mini_client.get("/api/v1/chat/stream", headers={"Accept-Encoding": "gzip"})
        self.assertEqual(s_resp.status_code, 200)
        self.assertIsNone(s_resp.headers.get("content-encoding"))

        a_resp = mini_client.get(
            "/api/v1/notes",
            headers={"Accept-Encoding": "gzip", "Accept": "text/event-stream"},
        )
        self.assertEqual(a_resp.status_code, 200)
        self.assertIsNone(a_resp.headers.get("content-encoding"))


if __name__ == "__main__":
    unittest.main()
