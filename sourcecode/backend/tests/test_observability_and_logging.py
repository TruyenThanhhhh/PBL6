"""Tests for Issue #43: Request-ID middleware, structured exception logging, and chat stage latency metrics."""
import ast
import asyncio
import logging
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from fastapi.testclient import TestClient  # noqa: E402

import app.database as db_mod  # noqa: E402
from app.main import app  # noqa: E402
from app.observability import (  # noqa: E402
    REQUEST_ID_HEADER,
    get_request_id,
    get_stage_metrics,
    init_stage_metrics,
    request_id_var,
    reset_stage_metrics,
    sanitize_request_id,
)
from app.services.ai_router import answer_query, stream_query  # noqa: E402
from app.services.document.indexing import _invalidate_vector_cache_safe  # noqa: E402
from app.services.retrieval.chunk_processing import _smart_rerank  # noqa: E402


class ObservabilityAndLoggingTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        tmp_path = Path(self.tmp_dir.name)
        self.orig_db_path = db_mod.DATABASE_PATH
        self.orig_data_dir = db_mod.DATA_DIR
        self.orig_db_upload = db_mod.UPLOAD_DIR

        db_mod.DATA_DIR = tmp_path / "data"
        db_mod.UPLOAD_DIR = db_mod.DATA_DIR / "uploads"
        db_mod.DATABASE_PATH = db_mod.DATA_DIR / "test_obs.db"
        db_mod.init_db()

    def tearDown(self):
        db_mod.DATABASE_PATH = self.orig_db_path
        db_mod.DATA_DIR = self.orig_data_dir
        db_mod.UPLOAD_DIR = self.orig_db_upload
        self.tmp_dir.cleanup()

    def test_request_id_sanitization_blocks_log_injection(self):
        self.assertEqual(sanitize_request_id("req-abc_123.45"), "req-abc_123.45")
        sanitized_crlf = sanitize_request_id("evil\r\nforged=true")
        self.assertNotIn("\r", sanitized_crlf)
        self.assertNotIn("\n", sanitized_crlf)
        self.assertEqual(len(sanitized_crlf), 32)
        self.assertEqual(len(sanitize_request_id("x" * 100)), 32)
        self.assertEqual(len(sanitize_request_id("")), 32)

    def test_request_id_middleware_attaches_header_and_logs_elapsed_ms(self):
        with patch.dict(os.environ, {"DISABLE_MODEL_WARMUP": "1"}):
            client = TestClient(app, base_url="http://localhost")
            try:
                with self.assertLogs("app.observability", level="INFO") as cm:
                    r1 = client.get("/")
                    r2 = client.get("/", headers={REQUEST_ID_HEADER: "trace-43-test"})
            finally:
                client.close()

        self.assertEqual(r1.status_code, 200)
        self.assertTrue(r1.headers.get(REQUEST_ID_HEADER))
        self.assertEqual(len(r1.headers[REQUEST_ID_HEADER]), 32)

        self.assertEqual(r2.status_code, 200)
        self.assertEqual(r2.headers.get(REQUEST_ID_HEADER), "trace-43-test")

        joined = "\n".join(cm.output)
        self.assertIn("http_request request_id=trace-43-test", joined)
        self.assertIn("method=GET path=/ status=200", joined)
        self.assertIn("elapsed_ms=", joined)
        # ContextVar phải được reset sạch sau request
        self.assertEqual(get_request_id(), "-")

    def test_answer_query_and_stream_query_log_stage_latency_metrics(self):
        async def _run():
            req_token = request_id_var.set("req-metrics-01")
            try:
                fake_chunks = [
                    {
                        "chunk_id": "c1",
                        "document_id": "d1",
                        "workspace_id": "ws1",
                        "document_name": "notes.md",
                        "page_number": 1,
                        "chunk_index": 0,
                        "content": "Hybrid RAG kết hợp BM25 và vector search.",
                        "rrf_score": 0.5,
                    }
                ]

                async def fake_retrieve(**kwargs):
                    # Mô phỏng có rerank xảy ra trong retrieval
                    _smart_rerank(
                        "hybrid rag",
                        [
                            {"chunk_id": "c1", "content": "alpha text", "rrf_score": 0.50},
                            {"chunk_id": "c2", "content": "beta text", "rrf_score": 0.49},
                            {"chunk_id": "c3", "content": "gamma text", "rrf_score": 0.48},
                        ],
                        limit=2,
                        profile={"rerank_enabled": True, "rerank_max_candidates": 5},
                    )
                    return fake_chunks

                async def fake_stream_rag(*args, **kwargs):
                    yield 'data: {"delta": "OK"}\n\n'
                    yield "data: [DONE]\n\n"

                with patch("app.services.ai_router._retrieve_local_sources", side_effect=fake_retrieve), \
                     patch("app.services.retrieval.chunk_processing._get_rerank_documents", return_value=lambda q, d, l, **kw: d[:l]), \
                     patch("app.services.ai_router.generate_rag_answer", new_callable=AsyncMock, return_value={"answer": "OK", "citations": [], "model_used": "gemma3:4b", "engine": "ollama_local"}):
                    with self.assertLogs("app.services.ai_router", level="INFO") as sync_logs:
                        await answer_query(
                            workspace_id="ws1",
                            query="Hybrid RAG hoạt động thế nào?",
                            mode="local",
                            model="gemma3:4b",
                        )

                sync_joined = "\n".join(sync_logs.output)
                self.assertIn("chat_stage_metrics request_id=req-metrics-01", sync_joined)
                self.assertIn("workspace_id=ws1", sync_joined)
                self.assertIn("retrieval_ms=", sync_joined)
                self.assertIn("rerank_ms=", sync_joined)
                self.assertIn("sandbox_ms=", sync_joined)
                self.assertIn("llm_ms=", sync_joined)
                self.assertIn("total_ms=", sync_joined)

                collector = {}
                with patch("app.services.ai_router._retrieve_local_sources", side_effect=fake_retrieve), \
                     patch("app.services.retrieval.chunk_processing._get_rerank_documents", return_value=lambda q, d, l, **kw: d[:l]), \
                     patch("app.services.ai_router.stream_rag_answer", side_effect=fake_stream_rag):
                    with self.assertLogs("app.services.ai_router", level="INFO") as stream_logs:
                        chunks = [
                            chunk
                            async for chunk in stream_query(
                                workspace_id="ws1",
                                query="Hybrid RAG hoạt động thế nào?",
                                mode="local",
                                model="gemma3:4b",
                                collector=collector,
                            )
                        ]

                self.assertTrue(chunks)
                self.assertIn("stage_metrics", collector)
                for key in ("retrieval_ms", "rerank_ms", "sandbox_ms", "llm_ms"):
                    self.assertIn(key, collector["stage_metrics"])
                    self.assertGreaterEqual(collector["stage_metrics"][key], 0.0)
                stream_joined = "\n".join(stream_logs.output)
                self.assertIn("chat_stage_metrics request_id=req-metrics-01", stream_joined)
                self.assertIn("retrieval_ms=", stream_joined)
                self.assertIn("rerank_ms=", stream_joined)
                self.assertIn("sandbox_ms=", stream_joined)
                self.assertIn("llm_ms=", stream_joined)
            finally:
                request_id_var.reset(req_token)

        asyncio.run(_run())

    def test_reasoning_sandbox_records_sandbox_ms(self):
        async def _run():
            _, token = init_stage_metrics()
            try:
                from app.services.reasoning_service import stream_autonomous_reasoning

                with patch(
                    "app.services.reasoning_service.check_ollama_status",
                    new_callable=AsyncMock,
                    return_value={"running": False, "available_models": []},
                ):
                    events = [
                        evt
                        async for evt in stream_autonomous_reasoning(
                            workspace_id="ws_math",
                            query="Tính thể tích hình nón cụt có bán kính 2 đáy 5cm và 3cm, chiều cao 6cm",
                            initial_chunks=[],
                            model_name="gemma3:4b",
                        )
                    ]
                self.assertTrue(events)
                metrics = get_stage_metrics()
                self.assertGreaterEqual(metrics["sandbox_ms"], 0.0)
                self.assertTrue(any("Python Sandbox" in e for e in events))
            finally:
                reset_stage_metrics(token)

        asyncio.run(_run())

    def test_warning_logged_with_context_instead_of_silent_pass(self):
        token = request_id_var.set("req-warn-99")
        try:
            with patch(
                "app.services.retrieval_service.invalidate_workspace_vector_cache",
                side_effect=RuntimeError("boom cache"),
            ):
                with self.assertLogs("app.services.document.indexing", level="WARNING") as cm:
                    _invalidate_vector_cache_safe("ws_err_1")
            joined = "\n".join(cm.output)
            self.assertIn("request_id=req-warn-99", joined)
            self.assertIn("workspace_id=ws_err_1", joined)
            self.assertIn("boom cache", joined)
        finally:
            request_id_var.reset(token)

    def test_critical_modules_have_no_silent_except_exception_pass(self):
        app_root = BACKEND_ROOT / "app"
        critical_files = [
            "main.py",
            "api/workspaces.py",
            "api/chat.py",
            "services/reasoning_service.py",
            "services/chat_action_service.py",
            "services/document/indexing.py",
            "services/document_diff_service.py",
            "services/llm/cloud_byok.py",
            "services/llm/ollama_client.py",
            "services/llm/rag_generation.py",
            "services/reranker_service.py",
        ]
        offenders = []
        for rel in critical_files:
            path = app_root / rel
            tree = ast.parse(path.read_text(encoding="utf-8"), str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.ExceptHandler):
                    is_broad_exc = (
                        node.type is None
                        or (isinstance(node.type, ast.Name) and node.type.id == "Exception")
                    )
                    is_silent_pass = len(node.body) == 1 and isinstance(node.body[0], ast.Pass)
                    if is_broad_exc and is_silent_pass:
                        offenders.append(f"{rel}:{node.lineno}")
        self.assertEqual(offenders, [], f"Found silent `except Exception: pass` in critical modules: {offenders}")


if __name__ == "__main__":
    unittest.main()
