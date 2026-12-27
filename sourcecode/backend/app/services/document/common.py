"""Tiện ích dùng chung hỗ trợ tương thích ngược mock/patch qua facade `app.services.document_service`."""
import sys
from pathlib import Path
from typing import Any

import httpx

from app.config import UPLOAD_DIR
from app.services.embedding_service import embed_texts


def _resolve_doc_attr(name: str, default: Any) -> Any:
    """Ưu tiên thuộc tính đã được patch/ghi đè trên facade `app.services.document_service`."""
    facade = sys.modules.get("app.services.document_service")
    if facade is not None and hasattr(facade, name):
        return getattr(facade, name)
    return default


def _get_httpx():
    return _resolve_doc_attr("httpx", httpx)


def _get_upload_dir() -> Path:
    return Path(_resolve_doc_attr("UPLOAD_DIR", UPLOAD_DIR))


def _get_embed_texts():
    return _resolve_doc_attr("embed_texts", embed_texts)
