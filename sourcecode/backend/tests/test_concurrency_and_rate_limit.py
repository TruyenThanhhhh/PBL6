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

    def tearDown(self):
        auth_rate_limiter.configure(max_requests=10, window_seconds=60)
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

    def test_auth_login_and_register_enforce_10_req_per_minute_per_ip(self):
        with patch.dict(os.environ, {"DISABLE_MODEL_WARMUP": "1"}):
            client = TestClient(app)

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
            client = TestClient(app)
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

            with patch.object(ollama_queue, "is_busy", return_value=True), \
                 patch.object(ollama_queue, "next_queue_position", return_value=1), \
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
