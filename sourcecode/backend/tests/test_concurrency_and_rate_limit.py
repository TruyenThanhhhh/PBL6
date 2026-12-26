"""Unit & API tests for Issue #38: Ollama concurrency semaphore queue + SSE status & Auth IP rate limiting."""
import asyncio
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
from app.services.concurrency_service import (  # noqa: E402
    OllamaConcurrencyManager,
    QueueReservation,
    SlidingWindowRateLimiter,
    auth_rate_limiter,
    format_sse_queue_event,
    ollama_queue,
)


class ConcurrencyQueueTestCase(unittest.TestCase):
    def test_semaphore_limits_max_concurrent_ollama_calls(self):
        async def _run():
            mgr = OllamaConcurrencyManager(max_concurrency=1)
            active = 0
            peak_active = 0
            queued_flags = []

            async def worker(idx: int):
                nonlocal active, peak_active
                async with mgr.acquire() as was_queued:
                    queued_flags.append(was_queued)
                    active += 1
                    peak_active = max(peak_active, active)
                    await asyncio.sleep(0.05)
                    active -= 1

            await asyncio.gather(worker(1), worker(2), worker(3))
            self.assertEqual(peak_active, 1)
            self.assertEqual(queued_flags.count(True), 2)
            self.assertEqual(mgr.get_status()["active"], 0)
            self.assertEqual(mgr.get_status()["waiting"], 0)

        asyncio.run(_run())

    def test_semaphore_allows_two_concurrent_when_configured(self):
        async def _run():
            mgr = OllamaConcurrencyManager(max_concurrency=2)
            active = 0
            peak_active = 0

            async def worker():
                nonlocal active, peak_active
                async with mgr.acquire():
                    active += 1
                    peak_active = max(peak_active, active)
                    await asyncio.sleep(0.05)
                    active -= 1

            await asyncio.gather(worker(), worker(), worker(), worker())
            self.assertEqual(peak_active, 2)
            self.assertEqual(mgr.get_status()["active"], 0)

        asyncio.run(_run())

    def test_disconnected_client_cancels_queue_wait_without_leaking_permit(self):
        async def _run():
            mgr = OllamaConcurrencyManager(max_concurrency=1)
            holder_started = asyncio.Event()
            release_holder = asyncio.Event()

            async def holder():
                async with mgr.acquire():
                    holder_started.set()
                    await release_holder.wait()

            holder_task = asyncio.create_task(holder())
            await holder_started.wait()

            checks = 0

            async def fake_disconnected():
                nonlocal checks
                checks += 1
                return checks >= 2

            with self.assertRaises(asyncio.CancelledError):
                async with mgr.acquire(is_disconnected=fake_disconnected):
                    pass

            release_holder.set()
            await holder_task

            # Slot phải sạch hoàn toàn, có thể acquire ngay lập tức
            self.assertFalse(mgr.is_busy())
            async with mgr.acquire() as was_queued:
                self.assertFalse(was_queued)

        asyncio.run(_run())

    def test_reserve_assigns_unique_monotonic_positions_and_releases_on_abandon(self):
        async def _run():
            mgr = OllamaConcurrencyManager(max_concurrency=1)
            holder_started = asyncio.Event()
            release_holder = asyncio.Event()

            async def holder():
                async with mgr.acquire():
                    holder_started.set()
                    await release_holder.wait()

            holder_task = asyncio.create_task(holder())
            await holder_started.wait()

            # 2 request gọi reserve() đồng bộ liên tiếp trước khi yield SSE -> nhận đúng #1 và #2
            r1 = mgr.reserve()
            r2 = mgr.reserve()
            self.assertTrue(r1.queued)
            self.assertTrue(r2.queued)
            self.assertEqual(r1.position, 1)
            self.assertEqual(r2.position, 2)
            self.assertEqual(mgr.get_status()["waiting"], 2)

            # Nếu request 2 bỏ cuộc trước khi vào acquire(), release_reservation() phải giảm waiting
            mgr.release_reservation(r2)
            self.assertEqual(mgr.get_status()["waiting"], 1)

            async def waiter1():
                async with mgr.acquire(reservation=r1) as was_queued:
                    self.assertTrue(was_queued)

            w1_task = asyncio.create_task(waiter1())
            await asyncio.sleep(0.02)
            release_holder.set()
            await asyncio.gather(holder_task, w1_task)
            self.assertEqual(mgr.get_status()["active"], 0)
            self.assertEqual(mgr.get_status()["waiting"], 0)

        asyncio.run(_run())

    def test_cancel_race_when_acquire_task_completes_simultaneously_releases_permit(self):
        async def _run():
            mgr = OllamaConcurrencyManager(max_concurrency=1)
            holder_started = asyncio.Event()
            release_holder = asyncio.Event()

            async def holder():
                async with mgr.acquire():
                    holder_started.set()
                    await release_holder.wait()

            holder_task = asyncio.create_task(holder())
            await holder_started.wait()

            async def never_disconnected():
                return False

            async def waiter():
                async with mgr.acquire(is_disconnected=never_disconnected):
                    await asyncio.sleep(1)

            waiter_task = asyncio.create_task(waiter())
            await asyncio.sleep(0.03)

            # Giải phóng holder và hủy waiter cùng tick để mô phỏng race khi acquire_task vừa kịp nhận permit
            release_holder.set()
            waiter_task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await waiter_task
            await holder_task

            # Permit duy nhất không được rò rỉ -> acquire mới phải vào ngay lập tức
            self.assertFalse(mgr.is_busy())
            async with mgr.acquire() as was_queued:
                self.assertFalse(was_queued)
            self.assertEqual(mgr.get_status()["active"], 0)
            self.assertEqual(mgr.get_status()["waiting"], 0)

        asyncio.run(_run())

    def test_nested_reentrant_acquire_in_same_task_does_not_self_deadlock(self):
        async def _run():
            mgr = OllamaConcurrencyManager(max_concurrency=1)

            async def nested_work():
                async with mgr.acquire() as outer_queued:
                    self.assertFalse(outer_queued)
                    self.assertEqual(mgr.get_status()["active"], 1)
                    # Gọi reserve() + acquire() lồng nhau trong cùng coroutine phải pass-through ngay
                    nested_res = mgr.reserve()
                    self.assertFalse(nested_res.queued)
                    async with mgr.acquire(reservation=nested_res) as inner_queued:
                        self.assertFalse(inner_queued)
                        self.assertEqual(mgr.get_status()["active"], 1)
                        self.assertEqual(mgr.get_status()["waiting"], 0)
                    # Ra khỏi inner block vẫn giữ permit của outer block
                    self.assertEqual(mgr.get_status()["active"], 1)

            await asyncio.wait_for(nested_work(), timeout=1.0)
            self.assertEqual(mgr.get_status()["active"], 0)
            self.assertEqual(mgr.get_status()["waiting"], 0)
            self.assertFalse(mgr.is_busy())

        asyncio.run(_run())

    def test_child_task_spawned_inside_acquire_does_not_bypass_semaphore(self):
        async def _run():
            mgr = OllamaConcurrencyManager(max_concurrency=1)
            active = 0
            peak_active = 0
            child_entered = asyncio.Event()

            async def child():
                nonlocal active, peak_active
                async with mgr.acquire() as was_queued:
                    self.assertTrue(was_queued)
                    child_entered.set()
                    active += 1
                    peak_active = max(peak_active, active)
                    await asyncio.sleep(0.02)
                    active -= 1

            async with mgr.acquire():
                active += 1
                peak_active = max(peak_active, active)
                child_task = asyncio.create_task(child())
                await asyncio.sleep(0.04)
                # Child task (dù copy ContextVar từ parent) KHÔNG được phép vượt qua semaphore khi parent đang giữ slot
                self.assertFalse(child_entered.is_set())
                active -= 1

            await asyncio.wait_for(child_task, timeout=1.0)
            self.assertTrue(child_entered.is_set())
            self.assertEqual(peak_active, 1)
            self.assertEqual(mgr.get_status()["active"], 0)
            self.assertEqual(mgr.get_status()["waiting"], 0)

        asyncio.run(_run())

    def test_version_diff_nested_inside_chat_stream_does_not_deadlock(self):
        """Tái hiện kịch bản P0: /chat/stream giữ ollama_queue(1) rồi gọi summarize_diff_with_llm()."""
        from app.services.document_diff_service import summarize_diff_with_llm

        class _FakeResp:
            status_code = 200

            @staticmethod
            def json():
                return {"message": {"content": "Tóm tắt khác biệt từ LLM thành công"}}

        class _FakeAsyncClient:
            def __init__(self, *args, **kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, exc_type, exc, tb):
                return False

            async def post(self, *args, **kwargs):
                return _FakeResp()

        async def _run():
            orig_limit = ollama_queue.max_concurrency
            ollama_queue.set_max_concurrency(1)
            try:
                sample_diff = {
                    "ok": True,
                    "old_document": {"file_name": "v1.pdf", "version_number": 1},
                    "new_document": {"file_name": "v2.pdf", "version_number": 2},
                    "changes": [{"kind": "modified", "before": "Điều 1 cũ", "after": "Điều 1 mới"}],
                }
                with patch(
                    "app.services.document_diff_service.check_ollama_status",
                    return_value={"running": True, "available_models": ["gemma3:4b"]},
                ), patch(
                    "app.services.document_diff_service.resolve_available_chat_model",
                    return_value="gemma3:4b",
                ), patch("httpx.AsyncClient", _FakeAsyncClient):
                    async with ollama_queue.acquire():
                        result = await asyncio.wait_for(
                            summarize_diff_with_llm(sample_diff, model="gemma3:4b"),
                            timeout=2.0,
                        )
                self.assertEqual(result, "Tóm tắt khác biệt từ LLM thành công")
                self.assertEqual(ollama_queue.get_status()["active"], 0)
                self.assertEqual(ollama_queue.get_status()["waiting"], 0)
            finally:
                ollama_queue.set_max_concurrency(orig_limit)

        asyncio.run(_run())

    def test_sse_queue_event_formatting(self):
        chat_ev = format_sse_queue_event(2, stream_kind="chat")
        self.assertIn("Đang xếp hàng chờ AI...", chat_ev)
        self.assertIn('"stage": "queued"', chat_ev)
        self.assertIn('"queue_position": 2', chat_ev)

        summary_ev = format_sse_queue_event(1, stream_kind="summary")
        self.assertIn("Đang xếp hàng chờ AI...", summary_ev)
        self.assertIn('"type": "status"', summary_ev)

        research_ev = format_sse_queue_event(3, stream_kind="research")
        self.assertIn("Đang xếp hàng chờ AI...", research_ev)
        self.assertIn('"type": "step"', research_ev)


class AuthRateLimitAndSseQueueApiTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        tmp_path = Path(self.tmp_dir.name)
        self.orig_db_path = db_mod.DATABASE_PATH
        self.orig_data_dir = db_mod.DATA_DIR
        self.orig_db_upload = db_mod.UPLOAD_DIR

        db_mod.DATA_DIR = tmp_path / "data"
        db_mod.UPLOAD_DIR = db_mod.DATA_DIR / "uploads"
        db_mod.DATABASE_PATH = db_mod.DATA_DIR / "test_rl.db"
        db_mod.init_db()
        auth_rate_limiter.configure(max_requests=10, window_seconds=60)
        auth_rate_limiter.reset()

    def tearDown(self):
        auth_rate_limiter.configure(max_requests=10, window_seconds=60)
        auth_rate_limiter.reset()
        db_mod.DATABASE_PATH = self.orig_db_path
        db_mod.DATA_DIR = self.orig_data_dir
        db_mod.UPLOAD_DIR = self.orig_db_upload
        self.tmp_dir.cleanup()

    def test_sliding_window_rate_limiter_isolates_ips_and_buckets(self):
        limiter = SlidingWindowRateLimiter(max_requests=2, window_seconds=60)
        self.assertEqual(limiter.check("auth_login", "1.1.1.1")[0], True)
        self.assertEqual(limiter.check("auth_login", "1.1.1.1")[0], True)
        allowed, retry_after = limiter.check("auth_login", "1.1.1.1")
        self.assertFalse(allowed)
        self.assertGreaterEqual(retry_after, 1)

        # IP khác hoặc bucket khác không bị ảnh hưởng
        self.assertTrue(limiter.check("auth_login", "2.2.2.2")[0])
        self.assertTrue(limiter.check("auth_register", "1.1.1.1")[0])

    def test_sliding_window_rate_limiter_prunes_expired_keys_and_enforces_max_keys_lru(self):
        # 1. Giới hạn LRU max_keys chống botnet/IPv6 rotation phình bộ nhớ vô hạn
        limiter = SlidingWindowRateLimiter(max_requests=5, window_seconds=60, max_keys=20, prune_interval=100)
        for idx in range(60):
            allowed, _ = limiter.check("auth_login", f"10.0.0.{idx}")
            self.assertTrue(allowed)
        self.assertLessEqual(limiter.tracked_keys_count(), 20)

        # 2. Dọn định kỳ các key đã hết hạn
        with patch("app.services.concurrency_service.time.monotonic", return_value=1000.0):
            short_limiter = SlidingWindowRateLimiter(max_requests=5, window_seconds=10, max_keys=50, prune_interval=2)
            short_limiter.check("auth_login", "1.2.3.4")
            short_limiter.check("auth_login", "1.2.3.5")
            self.assertEqual(short_limiter.tracked_keys_count(), 2)
        with patch("app.services.concurrency_service.time.monotonic", return_value=1020.0):
            short_limiter.check("auth_login", "9.9.9.9")
            short_limiter.check("auth_login", "9.9.9.8")
            # 2 IP cũ đã hết cửa sổ 10s phải bị xóa sạch, chỉ còn 2 IP mới
            self.assertEqual(short_limiter.tracked_keys_count(), 2)

    def test_auth_login_and_register_enforce_10_req_per_minute_per_ip(self):
        with patch.dict(os.environ, {"DISABLE_MODEL_WARMUP": "1"}):
            client = TestClient(app, base_url="http://localhost")

            # 10 request đăng nhập đầu tiên được phép (trả 401 do sai mật khẩu)
            for _ in range(10):
                res = client.post(
                    "/api/v1/auth/login",
                    json={"email": "nobody@example.com", "password": "wrongpassword"},
                )
                self.assertEqual(res.status_code, 401)

            # Request thứ 11 trong cùng phút -> 429 Too Many Requests + Retry-After
            blocked = client.post(
                "/api/v1/auth/login",
                json={"email": "nobody@example.com", "password": "wrongpassword"},
            )
            self.assertEqual(blocked.status_code, 429)
            self.assertIn("Retry-After", blocked.headers)

            # Bucket /register độc lập với /login: 10 lần đầu được phép, lần 11 bị 429
            for i in range(10):
                reg_res = client.post(
                    "/api/v1/auth/register",
                    json={
                        "email": f"u{i}@example.com",
                        "password": "Password123!",
                        "name": f"User {i}",
                    },
                )
                self.assertEqual(reg_res.status_code, 201)

            reg_blocked = client.post(
                "/api/v1/auth/register",
                json={
                    "email": "u11@example.com",
                    "password": "Password123!",
                    "name": "User 11",
                },
            )
            self.assertEqual(reg_blocked.status_code, 429)
            self.assertIn("Retry-After", reg_blocked.headers)

    def test_chat_stream_emits_queued_sse_event_when_ollama_busy(self):
        with patch.dict(os.environ, {"DISABLE_MODEL_WARMUP": "1"}):
            client = TestClient(app, base_url="http://localhost")
            reg = client.post(
                "/api/v1/auth/register",
                json={"email": "queue@example.com", "password": "Password123!", "name": "Queue User"},
            )
            self.assertEqual(reg.status_code, 201)
            headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
            ws_id = client.post("/api/v1/workspaces", json={"name": "Queue WS"}, headers=headers).json()["workspace"]["id"]

            async def fake_stream(**kwargs):
                if kwargs.get("collector") is not None:
                    kwargs["collector"]["full_answer"] = "Xong rồi!"
                yield 'data: {"delta": "Xong rồi!"}\n\n'
                yield "data: [DONE]\n\n"

            def fake_reserve():
                state = ollama_queue._get_state()
                state.waiting += 1
                return QueueReservation(state=state, queued=True, position=1)

            with patch.object(ollama_queue, "reserve", side_effect=fake_reserve), \
                 patch("app.api.chat.stream_query", side_effect=fake_stream):
                resp = client.post(
                    "/api/v1/chat/stream",
                    json={"workspace_id": ws_id, "query": "Xin chào"},
                    headers=headers,
                )

            self.assertEqual(resp.status_code, 200)
            self.assertIn("Đang xếp hàng chờ AI...", resp.text)
            self.assertIn('"stage": "queued"', resp.text)
            self.assertIn("Xong rồi!", resp.text)


if __name__ == "__main__":
    unittest.main()
