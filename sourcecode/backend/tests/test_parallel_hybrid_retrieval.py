"""Unit tests for Issue #46: Parallel Local RAG + Web Search via asyncio.gather in Hybrid mode."""
import asyncio
import json
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

import app.services.ai_router as router_mod  # noqa: E402


class ParallelHybridRetrievalTestCase(unittest.TestCase):
    def test_answer_query_hybrid_runs_local_and_web_concurrently(self):
        async def _run():
            local_started = asyncio.Event()
            web_started = asyncio.Event()
            local_chunk = [{"document_id": "d1", "document_name": "doc.pdf", "content": "Nội dung cục bộ"}]
            web_item = [{"title": "Web Result", "url": "https://example.com", "snippet": "Nội dung web"}]

            async def fake_local(**_kwargs):
                local_started.set()
                # Chỉ vượt qua nếu search_web đang chạy SONG SONG (nếu tuần tự sẽ timeout)
                await asyncio.wait_for(web_started.wait(), timeout=1.0)
                await asyncio.sleep(0.08)
                return local_chunk

            async def fake_web(_q):
                web_started.set()
                await asyncio.wait_for(local_started.wait(), timeout=1.0)
                await asyncio.sleep(0.08)
                return web_item

            captured = {}

            async def fake_gen(query, local_sources, model, web_sources, **_kwargs):
                captured["local"] = local_sources
                captured["web"] = web_sources
                return {"answer": "Câu trả lời Hybrid", "citations": [], "model_used": model}

            t0 = time.perf_counter()
            with patch.object(router_mod, "_retrieve_local_sources", side_effect=fake_local), \
                 patch.object(router_mod, "search_web", side_effect=fake_web), \
                 patch.object(router_mod, "generate_rag_answer", side_effect=fake_gen):
                res = await router_mod.answer_query(
                    workspace_id="default",
                    query="So sánh chuẩn RAG mới nhất với tài liệu nội bộ",
                    mode="hybrid",
                )
            elapsed = time.perf_counter() - t0
            return res, captured, elapsed

        res, captured, elapsed = asyncio.run(_run())
        self.assertEqual(res["retrieval"], "hybrid")
        self.assertEqual(res["web_search"], "online")
        self.assertFalse(res["network_fallback"])
        self.assertEqual(len(captured["local"]), 1)
        self.assertEqual(len(captured["web"]), 1)
        # Chạy song song ~0.08s, phải thấp hơn rõ rệt so với chạy tuần tự (>= 0.16s)
        self.assertLess(elapsed, 0.5)

    def test_stream_query_hybrid_runs_local_and_web_concurrently(self):
        async def _run():
            local_started = asyncio.Event()
            web_started = asyncio.Event()
            local_chunk = [{"document_id": "d1", "document_name": "doc.pdf", "content": "Nội dung cục bộ"}]
            web_item = [{"title": "Web Result", "url": "https://example.com", "snippet": "Nội dung web"}]
            captured = {}

            async def fake_local(**_kwargs):
                local_started.set()
                await asyncio.wait_for(web_started.wait(), timeout=1.0)
                await asyncio.sleep(0.05)
                return local_chunk

            async def fake_web(_q):
                web_started.set()
                await asyncio.wait_for(local_started.wait(), timeout=1.0)
                await asyncio.sleep(0.05)
                return web_item

            async def fake_stream(query, local_sources, model, web_sources, **_kwargs):
                captured["local"] = local_sources
                captured["web"] = web_sources
                yield f"data: {json.dumps({'delta': 'OK Hybrid', 'done': True})}\n\n"
                yield "data: [DONE]\n\n"

            events = []
            with patch.object(router_mod, "_retrieve_local_sources", side_effect=fake_local), \
                 patch.object(router_mod, "search_web", side_effect=fake_web), \
                 patch.object(router_mod, "stream_rag_answer", side_effect=fake_stream):
                async for line in router_mod.stream_query(
                    workspace_id="default",
                    query="So sánh chuẩn RAG mới nhất với tài liệu nội bộ",
                    mode="hybrid",
                ):
                    events.append(line)
            return events, captured

        events, captured = asyncio.run(_run())
        self.assertEqual(len(captured["local"]), 1)
        self.assertEqual(len(captured["web"]), 1)
        self.assertTrue(any("song song" in e for e in events))
        self.assertTrue(any("OK Hybrid" in e for e in events))

    def test_hybrid_web_failure_preserves_local_rag_in_sync_and_stream(self):
        local_chunk = [{"document_id": "d1", "document_name": "doc.pdf", "content": "Nội dung cục bộ"}]

        async def _run():
            captured_sync = {}
            captured_stream = {}

            async def fake_gen(query, local_sources, model, web_sources, **_kwargs):
                captured_sync["local"] = local_sources
                captured_sync["web"] = web_sources
                return {"answer": "Trả lời từ Local RAG", "citations": [], "model_used": model}

            async def fake_stream(query, local_sources, model, web_sources, **_kwargs):
                captured_stream["local"] = local_sources
                captured_stream["web"] = web_sources
                yield f"data: {json.dumps({'delta': 'Local OK', 'done': True})}\n\n"

            with patch.object(router_mod, "_retrieve_local_sources", new=AsyncMock(return_value=local_chunk)), \
                 patch.object(router_mod, "search_web", new=AsyncMock(side_effect=RuntimeError("Web timeout"))), \
                 patch.object(router_mod, "generate_rag_answer", side_effect=fake_gen), \
                 patch.object(router_mod, "stream_rag_answer", side_effect=fake_stream):
                sync_res = await router_mod.answer_query("default", "Kiến trúc RAG là gì?", mode="hybrid")
                stream_events = [
                    ev async for ev in router_mod.stream_query("default", "Kiến trúc RAG là gì?", mode="hybrid")
                ]
            return sync_res, captured_sync, stream_events, captured_stream

        sync_res, captured_sync, stream_events, captured_stream = asyncio.run(_run())
        self.assertEqual(sync_res["retrieval"], "local")
        self.assertEqual(sync_res["web_search"], "unavailable_or_no_results")
        self.assertTrue(sync_res["network_fallback"])
        self.assertEqual(captured_sync["local"], local_chunk)
        self.assertEqual(captured_sync["web"], [])
        self.assertEqual(captured_stream["local"], local_chunk)
        self.assertEqual(captured_stream["web"], [])
        self.assertTrue(any("Local OK" in ev for ev in stream_events))

    def test_hybrid_local_failure_preserves_web_search_in_sync_and_stream(self):
        web_item = [{"title": "Tin tức mới", "url": "https://example.org", "snippet": "Kết quả Internet"}]

        async def _run():
            captured_sync = {}
            captured_stream = {}

            async def fake_gen(query, local_sources, model, web_sources, **_kwargs):
                captured_sync["local"] = local_sources
                captured_sync["web"] = web_sources
                return {"answer": "Trả lời từ Web", "citations": [], "model_used": model}

            async def fake_stream(query, local_sources, model, web_sources, **_kwargs):
                captured_stream["local"] = local_sources
                captured_stream["web"] = web_sources
                yield f"data: {json.dumps({'delta': 'Web OK', 'done': True})}\n\n"

            with patch.object(router_mod, "_retrieve_local_sources", new=AsyncMock(side_effect=RuntimeError("DB locked"))), \
                 patch.object(router_mod, "search_web", new=AsyncMock(return_value=web_item)), \
                 patch.object(router_mod, "generate_rag_answer", side_effect=fake_gen), \
                 patch.object(router_mod, "stream_rag_answer", side_effect=fake_stream):
                sync_res = await router_mod.answer_query("default", "Cập nhật công nghệ AI hôm nay", mode="hybrid")
                stream_events = [
                    ev async for ev in router_mod.stream_query("default", "Cập nhật công nghệ AI hôm nay", mode="hybrid")
                ]
            return sync_res, captured_sync, stream_events, captured_stream

        sync_res, captured_sync, stream_events, captured_stream = asyncio.run(_run())
        self.assertEqual(sync_res["retrieval"], "web")
        self.assertEqual(sync_res["web_search"], "online")
        self.assertFalse(sync_res["network_fallback"])
        self.assertEqual(captured_sync["local"], [])
        self.assertEqual(captured_sync["web"], web_item)
        self.assertEqual(captured_stream["local"], [])
        self.assertEqual(captured_stream["web"], web_item)
        self.assertTrue(any("Web OK" in ev for ev in stream_events))

    def test_hybrid_does_not_swallow_cancelled_error(self):
        async def _run():
            with patch.object(router_mod, "_retrieve_local_sources", new=AsyncMock(side_effect=asyncio.CancelledError())), \
                 patch.object(router_mod, "search_web", new=AsyncMock(return_value=[])):
                await router_mod._retrieve_sources_parallel(
                    workspace_id="default",
                    query="test",
                    history=[],
                    top_k=5,
                    selected_document_id=None,
                    document_ids=None,
                    should_local=True,
                    should_web=True,
                    is_chitchat=False,
                    image_base64=None,
                )

        with self.assertRaises(asyncio.CancelledError):
            asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()
