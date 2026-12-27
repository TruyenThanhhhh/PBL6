"""
Service sinh tóm tắt học tập AI (đồng bộ và streaming SSE).
"""
import asyncio
import json
import logging
from contextlib import suppress
from typing import Any, AsyncIterator, Awaitable, Callable, Dict, List, Optional

from app.config import DEFAULT_LLM_MODEL, OLLAMA_BASE_URL, OLLAMA_TIMEOUT
from app.services.hardware_profile_service import get_recommended_keep_alive
from app.services.study.common import (
    _call_ollama_chat,
    _ensure_ollama_chat_model,
    _get_httpx,
    _get_study_runtime_budget,
    _resolve_facade_attr,
)
from app.services.study.context import (
    _get_document_context_items,
    _is_generic_focus_prompt,
)
from app.services.study.vocab_parser import _extract_vocab_entries

logger = logging.getLogger(__name__)


async def _lines_until_disconnect(lines, is_disconnected):
    if not is_disconnected:
        async for line in lines:
            yield line
        return
    iterator = lines.__aiter__()
    pending = None
    try:
        while True:
            pending = asyncio.ensure_future(iterator.__anext__())
            while not pending.done():
                await asyncio.wait({pending}, timeout=0.25)
                if await is_disconnected():
                    return
            try:
                yield pending.result()
            except StopAsyncIteration:
                return
    finally:
        if pending is not None:
            if not pending.done():
                pending.cancel()
            # Retrieve errors even if disconnect raced with completion.
            with suppress(asyncio.CancelledError, Exception):
                await pending


def _prepare_summary_prompts(
    workspace_id: str,
    document_id: Optional[str] = None,
    document_ids: Optional[List[str]] = None,
    focus_prompt: Optional[str] = None,
) -> tuple[str, str, str]:
    """Chuẩn bị ngữ cảnh tinh gọn theo hồ sơ phần cứng và cặp system/user prompt cho Tóm tắt AI."""
    budget = _get_study_runtime_budget()
    summary_max_chars = int(budget["summary_max_chars"])
    context, source_refs = _get_document_context_items(
        workspace_id=workspace_id,
        document_id=document_id,
        document_ids=document_ids,
        max_chunks=int(budget["summary_max_chunks"]),
        max_chars=summary_max_chars,
        focus_prompt=focus_prompt,
        numbered_sources=False,
    )
    clean_focus = (focus_prompt or "").strip()
    semantic_focus = clean_focus if clean_focus and not _is_generic_focus_prompt(clean_focus) else None
    primary_doc = source_refs[0]["documentName"] if source_refs else "Tài liệu học tập"
    title_label = semantic_focus or clean_focus or primary_doc
    title_suffix = (title_label[:42] + "...") if len(title_label) > 42 else title_label
    summary_title = f"Tóm tắt AI · {title_suffix}"

    if not context:
        return "", "", summary_title

    vocab_entries = _extract_vocab_entries(source_refs)
    if len(vocab_entries) >= 8:
        sampled_lines: List[str] = [f"Tài liệu từ vựng: {primary_doc} (mẫu từ vựng tiêu biểu):"]
        step = max(1, len(vocab_entries) // 12)
        for idx in range(0, len(vocab_entries), step):
            ve = vocab_entries[idx]
            sampled_lines.append(f"- {ve['term']} ({ve['reading']}): {ve['meaning']}")
            if len(sampled_lines) >= 13:
                break
        effective_context = "\n".join(sampled_lines)
    else:
        effective_context = context[:summary_max_chars]

    system_prompt = (
        "Bạn là Trợ lý Học tập AI. Tóm tắt ngắn gọn tài liệu bằng tiếng Việt (Markdown) theo 3 mục:\n"
        "# 📌 Tổng Quan Cốt Lõi\n"
        "## 🔑 Các Luận Điểm & Kiến Thức Chính\n"
        "## 🎯 Ghi Nhớ & Ứng Dụng"
    )

    user_prompt = f"TÀI LIỆU:\n{effective_context}\n\n"
    if semantic_focus:
        user_prompt += f"TRỌNG TÂM: {semantic_focus}\n\n"
    user_prompt += "Tóm tắt súc tích bằng tiếng Việt:"
    return system_prompt, user_prompt, summary_title


async def generate_ai_summary(
    workspace_id: str,
    document_id: Optional[str] = None,
    document_ids: Optional[List[str]] = None,
    focus_prompt: Optional[str] = None,
    model: str = DEFAULT_LLM_MODEL,
) -> Dict[str, Any]:
    """
    Sinh bản tóm tắt học tập có cấu trúc Markdown từ tài liệu thực (tối ưu tốc độ phản hồi trên CPU).
    """
    system_prompt, user_prompt, summary_title = _prepare_summary_prompts(
        workspace_id, document_id, document_ids, focus_prompt
    )
    if not user_prompt:
        return {
            "title": "Tóm tắt tài liệu",
            "markdown": "Chưa tìm thấy nội dung văn bản từ các tài liệu được chọn. Vui lòng kiểm tra lại tài liệu đã tải lên.",
            "is_mock": False,
        }

    ensure_fn = _resolve_facade_attr("_ensure_ollama_chat_model", _ensure_ollama_chat_model)
    chosen_model, model_error = await ensure_fn(model)
    if model_error or not chosen_model:
        return {
            "title": "Tóm tắt tài liệu",
            "markdown": "",
            "error": model_error or "Dịch vụ AI Ollama chưa chạy.",
            "is_mock": True,
        }

    call_fn = _resolve_facade_attr("_call_ollama_chat", _call_ollama_chat)
    budget = _get_study_runtime_budget()
    try:
        markdown_res = await call_fn(
            system_prompt,
            user_prompt,
            model=chosen_model,
            num_predict=int(budget["summary_num_predict"]),
        )
        return {
            "title": summary_title,
            "markdown": markdown_res,
            "is_mock": False,
        }
    except Exception as exc:
        logger.exception("Lỗi khi sinh tóm tắt bằng AI: %s", exc)
        return {
            "title": "Tóm tắt tài liệu",
            "markdown": "",
            "error": f"Quá trình sinh tóm tắt gặp lỗi: {str(exc)}",
            "is_mock": True,
        }


async def stream_ai_summary(
    workspace_id: str,
    document_id: Optional[str] = None,
    document_ids: Optional[List[str]] = None,
    focus_prompt: Optional[str] = None,
    model: str = DEFAULT_LLM_MODEL,
    is_disconnected: Optional[Callable[[], Awaitable[bool]]] = None,
) -> AsyncIterator[str]:
    """
    Stream bản tóm tắt học tập theo thời gian thực (SSE) để hiển thị tức thì từng câu ngay khi AI đang viết.
    """
    if is_disconnected and await is_disconnected():
        return
    system_prompt, user_prompt, summary_title = _prepare_summary_prompts(
        workspace_id, document_id, document_ids, focus_prompt
    )
    if not user_prompt:
        yield f"data: {json.dumps({'type': 'done', 'title': 'Tóm tắt tài liệu', 'markdown': 'Chưa tìm thấy nội dung văn bản từ các tài liệu được chọn.', 'is_mock': False}, ensure_ascii=False)}\n\n"
        return

    ensure_fn = _resolve_facade_attr("_ensure_ollama_chat_model", _ensure_ollama_chat_model)
    chosen_model, model_error = await ensure_fn(model)
    if is_disconnected and await is_disconnected():
        return
    if model_error or not chosen_model:
        yield f"data: {json.dumps({'type': 'error', 'title': 'Tóm tắt tài liệu', 'error': model_error or 'Dịch vụ AI Ollama chưa chạy.', 'is_mock': True}, ensure_ascii=False)}\n\n"
        return

    yield f"data: {json.dumps({'type': 'meta', 'title': summary_title, 'is_mock': False}, ensure_ascii=False)}\n\n"

    budget = _get_study_runtime_budget()
    payload: Dict[str, Any] = {
        "model": chosen_model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "stream": True,
        "keep_alive": get_recommended_keep_alive(),
        "options": {
            "temperature": 0.7,
            "top_p": 0.9,
            "num_predict": int(budget["summary_num_predict"]),
            "num_ctx": int(budget["num_ctx"]),
        },
    }

    collected: List[str] = []
    httpx_mod = _get_httpx()
    timeout = httpx_mod.Timeout(OLLAMA_TIMEOUT, connect=10.0)
    try:
        async with httpx_mod.AsyncClient(timeout=timeout) as client:
            async with client.stream("POST", f"{OLLAMA_BASE_URL}/api/chat", json=payload) as resp:
                if resp.status_code >= 400:
                    body_bytes = await resp.aread()
                    detail = body_bytes.decode("utf-8", errors="ignore").strip()[:300]
                    raise RuntimeError(f"Ollama trả về lỗi {resp.status_code}: {detail or resp.reason_phrase}")

                async for line in _lines_until_disconnect(resp.aiter_lines(), is_disconnected):
                    if is_disconnected and await is_disconnected():
                        return
                    if not line:
                        continue
                    try:
                        chunk_data = json.loads(line)
                    except Exception:
                        continue
                    token = str(chunk_data.get("message", {}).get("content") or "")
                    if token:
                        collected.append(token)
                        yield f"data: {json.dumps({'type': 'token', 'content': token}, ensure_ascii=False)}\n\n"
                    if chunk_data.get("done"):
                        break

        full_md = "".join(collected).strip()
        yield f"data: {json.dumps({'type': 'done', 'title': summary_title, 'markdown': full_md, 'is_mock': False}, ensure_ascii=False)}\n\n"
    except Exception as exc:
        logger.exception("Lỗi khi stream tóm tắt bằng AI: %s", exc)
        yield f"data: {json.dumps({'type': 'error', 'title': 'Tóm tắt tài liệu', 'error': f'Quá trình sinh tóm tắt gặp lỗi: {str(exc)}', 'is_mock': True}, ensure_ascii=False)}\n\n"
