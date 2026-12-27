"""Shared pytest configuration for backend tests."""
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

try:
    import pytest  # type: ignore
    from app.services.concurrency_service import auth_rate_limiter

    @pytest.fixture(autouse=True)
    def _reset_auth_rate_limiter():
        auth_rate_limiter.reset()
        yield
        auth_rate_limiter.reset()
except ImportError:
    pass
