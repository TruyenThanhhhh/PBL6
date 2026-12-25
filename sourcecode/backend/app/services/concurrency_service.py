"""
Kiểm soát hàng đợi đồng thời cho Ollama (chống tràn 4GB VRAM / CPU) và Rate Limiting theo IP cho Auth.
"""
import asyncio
import json
import math
import threading
import time
import weakref
from collections import deque
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Awaitable, Callable, Deque, Dict, Optional, Tuple

from fastapi import HTTPException, Request

from app.config import (
    AUTH_RATE_LIMIT_MAX_REQUESTS,
    AUTH_RATE_LIMIT_WINDOW_SECONDS,
    OLLAMA_MAX_CONCURRENCY,
)


class _LoopSemaphoreState:
    def __init__(self, limit: int) -> None:
        self.limit = max(1, int(limit))
        self.semaphore = asyncio.Semaphore(self.limit)
        self.active = 0
        self.waiting = 0


class OllamaConcurrencyManager:
    """
    Giới hạn số lượt inference Ollama đồng thời bằng `asyncio.Semaphore` (mặc định 1 cho máy 4GB VRAM).
    Tự động gắn Semaphore theo event loop đang chạy để an toàn với cả uvicorn lẫn nhiều TestClient/asyncio.run().
    """

    def __init__(self, max_concurrency: int = OLLAMA_MAX_CONCURRENCY) -> None:
        self._limit = max(1, int(max_concurrency))
        self._lock = threading.Lock()
        self._loop_states: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, _LoopSemaphoreState]" = (
            weakref.WeakKeyDictionary()
        )

    @property
    def max_concurrency(self) -> int:
        return self._limit

    def set_max_concurrency(self, limit: int) -> None:
        with self._lock:
            self._limit = max(1, int(limit))
            self._loop_states.clear()

    def _get_state(self) -> _LoopSemaphoreState:
        loop = asyncio.get_running_loop()
        with self._lock:
            state = self._loop_states.get(loop)
            if state is None or state.limit != self._limit:
                state = _LoopSemaphoreState(self._limit)
                self._loop_states[loop] = state
            return state

    def get_status(self) -> Dict[str, int]:
        try:
            state = self._get_state()
            return {
                "max_concurrency": state.limit,
                "active": state.active,
                "waiting": state.waiting,
            }
        except RuntimeError:
            return {
                "max_concurrency": self._limit,
                "active": 0,
                "waiting": 0,
            }

    def is_busy(self) -> bool:
        state = self._get_state()
        return state.semaphore.locked()

    def next_queue_position(self) -> int:
        state = self._get_state()
        return state.waiting + 1

    @asynccontextmanager
    async def acquire(
        self,
        is_disconnected: Optional[Callable[[], Awaitable[bool]]] = None,
    ) -> AsyncIterator[bool]:
        """
        Xin slot thực thi Ollama. Trả về `was_queued=True` nếu phải xếp hàng chờ.
        Nếu `is_disconnected` được truyền vào và client ngắt kết nối khi đang chờ hàng đợi, hủy chờ ngay.
        """
        state = self._get_state()
        was_queued = state.semaphore.locked()
        state.waiting += 1
        acquired = False
        try:
            if is_disconnected is None:
                await state.semaphore.acquire()
                acquired = True
            else:
                acquire_task = asyncio.create_task(state.semaphore.acquire())
                try:
                    while not acquire_task.done():
                        if await is_disconnected():
                            acquire_task.cancel()
                            try:
                                await acquire_task
                            except asyncio.CancelledError:
                                pass
                            raise asyncio.CancelledError("Client disconnected while waiting in AI queue")
                        done, _ = await asyncio.wait({acquire_task}, timeout=0.2)
                        if done:
                            break
                    await acquire_task
                    acquired = True
                except BaseException:
                    if not acquire_task.done():
                        acquire_task.cancel()
                        try:
                            await acquire_task
                        except BaseException:
                            pass
                    elif not acquired and not acquire_task.cancelled() and acquire_task.exception() is None:
                        # Task acquired right as we were cancelled; release immediately
                        state.semaphore.release()
                    raise

            state.waiting = max(0, state.waiting - 1)
            state.active += 1
            yield was_queued
        finally:
            if acquired:
                state.active = max(0, state.active - 1)
                state.semaphore.release()
            else:
                state.waiting = max(0, state.waiting - 1)


ollama_queue = OllamaConcurrencyManager(max_concurrency=OLLAMA_MAX_CONCURRENCY)


def format_sse_queue_event(queue_position: int, stream_kind: str = "chat") -> str:
    """Tạo gói tin SSE thông báo trạng thái 'Đang xếp hàng chờ AI...' phù hợp từng loại luồng."""
    pos = max(1, int(queue_position))
    label = f"Đang xếp hàng chờ AI... (vị trí #{pos})"
    if stream_kind == "summary":
        payload: Dict[str, Any] = {
            "type": "status",
            "stage": "queued",
            "stage_label": label,
            "queue_position": pos,
        }
    elif stream_kind == "research":
        payload = {
            "type": "step",
            "step": 0,
            "stage": "queued",
            "label": "Đang xếp hàng chờ AI...",
            "detail": f"Hệ thống đang xử lý yêu cầu AI khác (vị trí hàng đợi #{pos}).",
            "queue_position": pos,
        }
    else:
        payload = {
            "stage": "queued",
            "stage_label": label,
            "queue_position": pos,
        }
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


class SlidingWindowRateLimiter:
    """Rate limiter cửa sổ trượt (sliding window) theo (bucket, IP) trong bộ nhớ, an toàn đa luồng."""

    def __init__(
        self,
        max_requests: int = AUTH_RATE_LIMIT_MAX_REQUESTS,
        window_seconds: int = AUTH_RATE_LIMIT_WINDOW_SECONDS,
    ) -> None:
        self._max_requests = max(1, int(max_requests))
        self._window_seconds = max(1, int(window_seconds))
        self._lock = threading.Lock()
        self._hits: Dict[Tuple[str, str], Deque[float]] = {}
        self._db_scope: Optional[str] = None

    def configure(self, max_requests: int, window_seconds: int) -> None:
        with self._lock:
            self._max_requests = max(1, int(max_requests))
            self._window_seconds = max(1, int(window_seconds))
            self._hits.clear()

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()

    def check(self, bucket: str, client_ip: str) -> Tuple[bool, int]:
        from app import database as db_mod

        current_db = str(db_mod.DATABASE_PATH)
        now = time.monotonic()
        cutoff = now - self._window_seconds
        key = (bucket, client_ip or "unknown")
        with self._lock:
            if self._db_scope is not None and self._db_scope != current_db:
                self._hits.clear()
            self._db_scope = current_db

            dq = self._hits.get(key)
            if dq is None:
                dq = deque()
                self._hits[key] = dq
            while dq and dq[0] <= cutoff:
                dq.popleft()
            if len(dq) >= self._max_requests:
                retry_after = max(1, int(math.ceil(self._window_seconds - (now - dq[0]))))
                return False, retry_after
            dq.append(now)
            return True, 0


auth_rate_limiter = SlidingWindowRateLimiter(
    max_requests=AUTH_RATE_LIMIT_MAX_REQUESTS,
    window_seconds=AUTH_RATE_LIMIT_WINDOW_SECONDS,
)


def get_client_ip(request: Request) -> str:
    """Lấy địa chỉ IP thực từ kết nối client (không tin X-Forwarded-For giả mạo để chống bypass rate limit)."""
    if request.client and request.client.host:
        return str(request.client.host)
    return "unknown"


def enforce_auth_rate_limit(bucket: str) -> Callable[[Request], None]:
    """Dependency FastAPI giới hạn tần suất gọi các endpoint xác thực (login / register)."""

    def _dependency(request: Request) -> None:
        client_ip = get_client_ip(request)
        allowed, retry_after = auth_rate_limiter.check(bucket, client_ip)
        if not allowed:
            raise HTTPException(
                status_code=429,
                detail=(
                    f"Quá nhiều yêu cầu xác thực từ địa chỉ IP của bạn. "
                    f"Vui lòng thử lại sau {retry_after} giây."
                ),
                headers={"Retry-After": str(retry_after)},
            )

    return _dependency
