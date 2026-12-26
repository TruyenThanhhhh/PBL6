"""Tiện ích dùng chung hỗ trợ tương thích ngược mock/patch qua facade `app.services.retrieval_service`."""
import sys
from typing import Any

from app.services.embedding_service import embed_texts
from app.services.reranker_service import rerank_documents


def _resolve_ret_attr(name: str, default: Any) -> Any:
    """Ưu tiên thuộc tính đã được patch trên facade `app.services.retrieval_service`."""
    facade = sys.modules.get("app.services.retrieval_service")
    if facade is not None and hasattr(facade, name):
        return getattr(facade, name)
    return default


def _get_embed_texts():
    return _resolve_ret_attr("embed_texts", embed_texts)


def _get_rerank_documents():
    return _resolve_ret_attr("rerank_documents", rerank_documents)
