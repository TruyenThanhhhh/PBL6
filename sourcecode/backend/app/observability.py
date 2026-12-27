"""
Observability primitives for structured logging, X-Request-ID propagation, and chat stage latency metrics.
"""
from contextvars import ContextVar, Token
import logging
import re
import time
import uuid
from typing import Any, Callable, Dict, Optional, Tuple

from starlette.datastructures import MutableHeaders

REQUEST_ID_HEADER = "X-Request-ID"
_SAFE_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")

request_id_var: ContextVar[str] = ContextVar("pbl6_request_id", default="-")
stage_metrics_var: ContextVar[Optional[Dict[str, float]]] = ContextVar(
    "pbl6_chat_stage_metrics", default=None
)

logger = logging.getLogger("app.observability")


def sanitize_request_id(raw: Optional[str]) -> str:
    """Validate incoming X-Request-ID against log injection/CRLF or generate a new UUID hex."""
    candidate = (raw or "").strip()
    if candidate and _SAFE_REQUEST_ID_RE.fullmatch(candidate):
        return candidate
    return uuid.uuid4().hex


def get_request_id() -> str:
    """Return the active request_id for the current async/thread context (or '-' outside HTTP)."""
    return request_id_var.get()


def init_stage_metrics() -> Tuple[Dict[str, float], Optional[Token[Optional[Dict[str, float]]]]]:
    """
    Initialize per-turn chat stage latency buckets (`retrieval_ms`, `rerank_ms`, `sandbox_ms`, `llm_ms`).
    If a parent call already initialized metrics in this context, reuse the existing dict and return token=None.
    """
    existing = stage_metrics_var.get()
    if existing is not None:
        return existing, None
    buckets: Dict[str, float] = {
        "retrieval_ms": 0.0,
        "rerank_ms": 0.0,
        "sandbox_ms": 0.0,
        "llm_ms": 0.0,
    }
    token = stage_metrics_var.set(buckets)
    return buckets, token


def reset_stage_metrics(token: Optional[Token[Optional[Dict[str, float]]]]) -> None:
    if token is not None:
        stage_metrics_var.reset(token)


def record_stage_latency(stage: str, elapsed_ms: float) -> None:
    """Accumulate elapsed milliseconds for a chat stage in the active ContextVar."""
    buckets = stage_metrics_var.get()
    if buckets is None:
        return
    if stage not in buckets:
        buckets[stage] = 0.0
    buckets[stage] = round(buckets[stage] + max(0.0, float(elapsed_ms)), 2)


def get_stage_metrics() -> Dict[str, float]:
    buckets = stage_metrics_var.get()
    if not buckets:
        return {
            "retrieval_ms": 0.0,
            "rerank_ms": 0.0,
            "sandbox_ms": 0.0,
            "llm_ms": 0.0,
        }
    return {
        "retrieval_ms": round(float(buckets.get("retrieval_ms", 0.0)), 2),
        "rerank_ms": round(float(buckets.get("rerank_ms", 0.0)), 2),
        "sandbox_ms": round(float(buckets.get("sandbox_ms", 0.0)), 2),
        "llm_ms": round(float(buckets.get("llm_ms", 0.0)), 2),
    }


class RequestIdLogFilter(logging.Filter):
    """Ensure every LogRecord carries a `request_id` attribute for structured formatters."""

    def filter(self, record: logging.LogRecord) -> bool:
        if not hasattr(record, "request_id"):
            record.request_id = get_request_id()
        return True


def configure_structured_logging() -> None:
    """Attach RequestIdLogFilter idempotently on the root logger and app logger."""
    root_logger = logging.getLogger()
    if not any(isinstance(f, RequestIdLogFilter) for f in root_logger.filters):
        root_logger.addFilter(RequestIdLogFilter())
    app_logger = logging.getLogger("app")
    if not any(isinstance(f, RequestIdLogFilter) for f in app_logger.filters):
        app_logger.addFilter(RequestIdLogFilter())


class RequestIdMiddleware:
    """
    Pure ASGI middleware (streaming/SSE-safe) that:
    1. Propagates or generates `X-Request-ID` in a ContextVar, `request.state.request_id`, and response header.
    2. Logs structured request completion metrics (`request_id`, `method`, `path`, `status`, `elapsed_ms`).
    """

    def __init__(self, app: Callable[..., Any]) -> None:
        self.app = app

    async def __call__(self, scope: Dict[str, Any], receive: Callable[..., Any], send: Callable[..., Any]) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        incoming_id: Optional[str] = None
        for key, value in scope.get("headers") or ():
            if key.lower() == b"x-request-id":
                incoming_id = value.decode("latin-1", errors="ignore")
                break

        req_id = sanitize_request_id(incoming_id)
        token = request_id_var.set(req_id)
        scope.setdefault("state", {})["request_id"] = req_id

        method = str(scope.get("method") or "GET")
        path = str(scope.get("path") or "/")
        status_code = 500
        started_at = time.perf_counter()

        async def send_wrapper(message: Dict[str, Any]) -> None:
            nonlocal status_code
            if message.get("type") == "http.response.start":
                status_code = int(message.get("status", 200))
                headers = MutableHeaders(scope=message)
                headers[REQUEST_ID_HEADER] = req_id
            await send(message)

        failed = False
        try:
            await self.app(scope, receive, send_wrapper)
        except Exception:
            failed = True
            elapsed_ms = (time.perf_counter() - started_at) * 1000.0
            logger.warning(
                "http_request_error request_id=%s method=%s path=%s status=%s elapsed_ms=%.2f",
                req_id,
                method,
                path,
                status_code,
                elapsed_ms,
                exc_info=True,
            )
            raise
        finally:
            if not failed:
                elapsed_ms = (time.perf_counter() - started_at) * 1000.0
                logger.info(
                    "http_request request_id=%s method=%s path=%s status=%s elapsed_ms=%.2f",
                    req_id,
                    method,
                    path,
                    status_code,
                    elapsed_ms,
                )
            request_id_var.reset(token)
