"""
Kiểm soát hàng đợi đồng thời cho Ollama (chống tràn 4GB VRAM / CPU) và Rate Limiting theo IP cho Auth.
"""
import asyncio
import json
import math
import threading
import time
import weakref
from collections import OrderedDict, deque
from contextlib import asynccontextmanager
from contextvars import ContextVar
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


class QueueReservation:
    """Phiếu đặt chỗ đồng bộ để loại bỏ TOCTOU race khi gửi SSE vị trí hàng đợi trước lúc acquire()."""

    def __init__(self, state: _LoopSemaphoreState, queued: bool, position: int) -> None:
        self.state = state
        self.queued = queued
        self.position = position
        self.consumed = False
        self.released = False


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
        # Theo dõi (owner_task, depth) theo ContextVar để cho phép re-entrant trong CÙNG coroutine/task
        # (tránh self-deadlock khi /chat/stream gọi nested service như summarize_diff_with_llm),
        # đồng thời vẫn chặn child task sinh ra qua asyncio.create_task() (copy context) vượt semaphore.
        self._reentrant_state: ContextVar[Tuple[Optional[asyncio.Task[Any]], int]] = ContextVar(
            f"ollama_queue_reentrant_{id(self)}",
            default=(None, 0),
        )

    def _current_reentrant_depth(self) -> Tuple[Optional[asyncio.Task[Any]], int]:
        current_task = asyncio.current_task()
        holder_task, depth = self._reentrant_state.get()
        if current_task is not None and holder_task is current_task and depth > 0:
            return current_task, depth
        return current_task, 0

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
        return state.semaphore.locked() or state.active >= state.limit or state.waiting > 0

    def next_queue_position(self) -> int:
        state = self._get_state()
        return state.waiting + 1

    def reserve(self) -> QueueReservation:
        """
        Đặt chỗ đồng bộ (không await) trước khi yield SSE 'Đang xếp hàng chờ AI...'.
        Đảm bảo các request đến gần nhau nhận vị trí #1, #2... chính xác không bị TOCTOU race.
        """
        state = self._get_state()
        _, depth = self._current_reentrant_depth()
        if depth > 0:
            return QueueReservation(state=state, queued=False, position=0)
        if state.semaphore.locked() or state.active >= state.limit or state.waiting > 0:
            state.waiting += 1
            return QueueReservation(state=state, queued=True, position=state.waiting)
        return QueueReservation(state=state, queued=False, position=0)

    def release_reservation(self, reservation: Optional[QueueReservation]) -> None:
        """Giải phóng phiếu đặt chỗ nếu coroutine thoát trước khi kịp vào acquire()."""
        if (
            reservation is not None
            and reservation.queued
            and not reservation.consumed
            and not reservation.released
        ):
            reservation.released = True
            reservation.state.waiting = max(0, reservation.state.waiting - 1)

    @asynccontextmanager
    async def acquire(
        self,
        is_disconnected: Optional[Callable[[], Awaitable[bool]]] = None,
        reservation: Optional[QueueReservation] = None,
    ) -> AsyncIterator[bool]:
        """
        Xin slot thực thi Ollama. Trả về `was_queued=True` nếu phải xếp hàng chờ.
        Nếu `is_disconnected` được truyền vào và client ngắt kết nối khi đang chờ hàng đợi, hủy chờ ngay.
        Hỗ trợ re-entrant trong cùng `asyncio.Task` để tránh self-deadlock khi OLLAMA_MAX_CONCURRENCY=1.
        """
        current_task, depth = self._current_reentrant_depth()
        if depth > 0:
            self.release_reservation(reservation)
            reentrant_token = self._reentrant_state.set((current_task, depth + 1))
            try:
                yield False
            finally:
                self._reentrant_state.reset(reentrant_token)
            return

        state = self._get_state()
        if (
            reservation is not None
            and reservation.state is state
            and reservation.queued
            and not reservation.consumed
            and not reservation.released
        ):
            reservation.consumed = True
            was_queued = True
        else:
            was_queued = state.semaphore.locked() or state.active >= state.limit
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
                    if (
                        not acquired
                        and acquire_task.done()
                        and not acquire_task.cancelled()
                        and acquire_task.exception() is None
                    ):
                        # Task đã kịp nhận permit ngay lúc bị cancel -> trả permit lập tức để chống deadlock
                        state.semaphore.release()
                    raise

            state.waiting = max(0, state.waiting - 1)
            state.active += 1
            depth_token = self._reentrant_state.set((current_task, 1))
            try:
                yield was_queued
            finally:
                self._reentrant_state.reset(depth_token)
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
    """
    Rate limiter cửa sổ trượt (sliding window) theo (bucket, IP) trong bộ nhớ, an toàn đa luồng.
    Tự động dọn các key đã hết hạn định kỳ và giới hạn số key tối đa theo LRU để chống rò rỉ bộ nhớ.
    """

    def __init__(
        self,
        max_requests: int = AUTH_RATE_LIMIT_MAX_REQUESTS,
        window_seconds: int = AUTH_RATE_LIMIT_WINDOW_SECONDS,
        max_keys: int = 10_000,
        prune_interval: int = 256,
    ) -> None:
        self._max_requests = max(1, int(max_requests))
        self._window_seconds = max(1, int(window_seconds))
        self._max_keys = max(16, int(max_keys))
        self._prune_interval = max(1, int(prune_interval))
        self._checks_since_prune = 0
        self._lock = threading.Lock()
        self._hits: "OrderedDict[Tuple[str, str], Deque[float]]" = OrderedDict()

    def configure(
        self,
        max_requests: int,
        window_seconds: int,
        max_keys: Optional[int] = None,
    ) -> None:
        with self._lock:
            self._max_requests = max(1, int(max_requests))
            self._window_seconds = max(1, int(window_seconds))
            if max_keys is not None:
                self._max_keys = max(16, int(max_keys))
            self._checks_since_prune = 0
            self._hits.clear()

    def reset(self) -> None:
        with self._lock:
            self._checks_since_prune = 0
            self._hits.clear()

    def tracked_keys_count(self) -> int:
        with self._lock:
            return len(self._hits)

    def _prune_expired_locked(self, cutoff: float) -> None:
        stale_keys = []
        for k, dq in self._hits.items():
            while dq and dq[0] <= cutoff:
                dq.popleft()
            if not dq:
                stale_keys.append(k)
        for k in stale_keys:
            del self._hits[k]

    def check(self, bucket: str, client_ip: str) -> Tuple[bool, int]:
        now = time.monotonic()
        cutoff = now - self._window_seconds
        key = (bucket, client_ip or "unknown")
        with self._lock:
            self._checks_since_prune += 1
            if self._checks_since_prune >= self._prune_interval or len(self._hits) >= self._max_keys:
                self._prune_expired_locked(cutoff)
                self._checks_since_prune = 0

            dq = self._hits.get(key)
            if dq is None:
                while len(self._hits) >= self._max_keys:
                    self._hits.popitem(last=False)
                dq = deque()
                self._hits[key] = dq
            else:
                self._hits.move_to_end(key)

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
