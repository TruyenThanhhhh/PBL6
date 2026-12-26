"""Tiện ích dùng chung và biểu thức chính quy chia sẻ cho gói `app.services.llm`."""
import re
import sys
from typing import Any

import httpx


def _resolve_llm_attr(name: str, default: Any) -> Any:
    """Ưu tiên thuộc tính đã được patch trên facade `app.services.llm_service` (tương thích ngược mock/test)."""
    facade = sys.modules.get("app.services.llm_service")
    if facade is not None and hasattr(facade, name):
        return getattr(facade, name)
    return default


def _get_httpx():
    return _resolve_llm_attr("httpx", httpx)


_GLOBAL_SUMMARY_CUE_RE = re.compile(
    r"(?:\b(?:tóm\s*tắt|tổng\s*hợp|toàn\s*bộ|các\s*bài|các\s*chương|liệt\s*kê|overview|summary)\b|"
    r"(?:chứa\s*(?:nội\s*dung\s*)?gì|gồm\s*những\s*gì|có\s*những\s*gì|nói\s*(?:về\s*)?gì|"
    r"(?:file|tệp|tài\s*liệu)\s*(?:này\s*)?(?:chứa|có|gồm|viết|nói)\s*(?:nội\s*dung\s*)?gì|"
    r"nội\s*dung\s*(?:chi\s*tiết\s*)?(?:của\s*)?(?:file|tệp|tài\s*liệu)))",
    re.IGNORECASE | re.UNICODE,
)


_COMPARE_CUE_RE = re.compile(
    r"\b(?:so\s*sánh|khác\s*(?:nhau\s*)?gì|giống\s*và\s*khác|ưu\s*(?:và\s*)?nhược|đối\s*chiếu|compare|versus|vs)\b",
    re.IGNORECASE | re.UNICODE,
)
