"""Điều phối sinh câu trả lời RAG đồng bộ (`generate_rag_answer`) và streaming SSE (`stream_rag_answer`)."""
import json
import logging
import re
from typing import Any, AsyncGenerator, Awaitable, Callable, Dict, List, Optional

from app.config import DEFAULT_LLM_MODEL, OLLAMA_BASE_URL, OLLAMA_TIMEOUT, VISION_MODEL
from app.observability import get_request_id
from app.services.hardware_profile_service import get_recommended_keep_alive, memory_coordinator
from app.services.llm.cloud_byok import (
    _call_cloud_chat,
    _stream_cloud_chat,
    get_cloud_byok_config,
    is_cloud_byok_active,
)
from app.services.llm.common import _get_httpx, _resolve_llm_attr
from app.services.llm.ollama_client import (
    _extract_image_ocr_text_fallback,
    _resolve_llm_runtime_budget,
    _resolve_model_for_chat,
    check_ollama_status,
    is_conversational_query,
    resolve_available_chat_model,
)
from app.services.llm.prompts import (
    _build_bounded_history_messages,
    _build_instant_followup_suggestions,
    _estimate_tokens,
    _prepare_rag_prompts_and_citations,
    _resolve_sampling_options,
)
from app.services.llm.sanitizer import _sanitize_rag_output
from app.services.llm.tabular_shortcuts import _try_build_exhaustive_tabular_list_answer

logger = logging.getLogger(__name__)

async def generate_rag_answer(
    query: str,
    context_chunks: List[Dict[str, Any]],
    model_name: str = DEFAULT_LLM_MODEL,
    web_sources: Optional[List[Dict[str, Any]]] = None,
    history: Optional[List[Dict[str, str]]] = None,
    image_base64: Optional[str] = None,
    task_tier: str = "standard",
    user_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Tạo câu trả lời thông minh đồng bộ: trò chuyện tự nhiên, tổng hợp ý nghĩa sâu sắc, kèm trích dẫn
    """
    cloud_cfg = get_cloud_byok_config(user_id=user_id)
    cloud_active = is_cloud_byok_active(cloud_cfg, user_id=user_id)

    ollama_status = await _resolve_llm_attr("check_ollama_status", check_ollama_status)()
    model_name, model_available = _resolve_model_for_chat(model_name, ollama_status, image_base64, task_tier=task_tier)
    _, _, num_ctx, max_predict = _resolve_llm_runtime_budget()
    history_messages = _build_bounded_history_messages(history, current_query=query)

    # 1. Chitchat
    if is_conversational_query(query) and not image_base64:
        chitchat_prompt = (
            "Bạn là Personal AI Knowledge Assistant - Trợ lý tri thức cá nhân thông minh, thân thiện và am hiểu sâu sắc. "
            "Hãy chào hỏi và trò chuyện với người dùng một cách ấm áp, tự nhiên bằng tiếng Việt. "
            "Giới thiệu ngắn gọn rằng bạn có thể giúp người dùng đọc hiểu tài liệu, tổng hợp ý nghĩa, giải thích kiến thức "
            "và tạo các công cụ học tập như quiz, tóm tắt."
        )
        if cloud_active:
            try:
                ans = await _resolve_llm_attr("_call_cloud_chat", _call_cloud_chat)(
                    chitchat_prompt,
                    query,
                    history_messages,
                    cloud_cfg,
                    max_tokens=256,
                    temperature=0.6,
                )
                return {
                    "answer": ans,
                    "citations": [],
                    "model_used": cloud_cfg["model"],
                    "engine": f"cloud_{cloud_cfg['provider']}",
                }
            except Exception:
                logger.warning("BYOK Cloud chitchat thất bại, tự động fallback về Ollama cục bộ", exc_info=True)
        if ollama_status["running"] and model_available:
            try:
                await memory_coordinator.aprepare_for_ollama_inference(reason="chitchat_sync")
                timeout = _get_httpx().Timeout(connect=15.0, read=OLLAMA_TIMEOUT, write=60.0, pool=60.0)
                async with _get_httpx().AsyncClient(timeout=timeout) as client:
                    resp = await client.post(f"{OLLAMA_BASE_URL}/api/chat", json={
                        "model": model_name,
                        "messages": [
                            {"role": "system", "content": chitchat_prompt},
                            *history_messages,
                            {"role": "user", "content": query}
                        ],
                        "stream": False,
                        "keep_alive": get_recommended_keep_alive(),
                        "options": {"num_predict": 256, "num_ctx": min(num_ctx, 2048)},
                    })
                    if resp.status_code == 200:
                        ans = resp.json().get("message", {}).get("content", "")
                        return {
                            "answer": ans,
                            "citations": [],
                            "model_used": model_name,
                            "engine": "conversational_llm"
                        }
            except Exception:
                logger.exception("Conversational Ollama request failed")
        reason = "ollama_unavailable" if model_available else ("model_unavailable" if ollama_status["running"] else "ollama_offline")
        readiness = ("Ollama chưa có model sẵn sàng" if ollama_status["running"] and not model_available
                     else "Ollama hiện chưa sẵn sàng")
        return {
            "answer": f"Chào bạn! Mình là trợ lý tri thức cá nhân. Bạn có thể tải tài liệu lên, rồi hỏi mình về nội dung trong đó. {readiness} để tạo câu trả lời AI.",
            "citations": [],
            "model_used": "conversation_fallback",
            "engine": "fallback_pipeline",
            "fallback_reason": reason,
        }

    # 2. RAG Prompt & Citations
    system_prompt, user_prompt, citations = _prepare_rag_prompts_and_citations(
        query, context_chunks, web_sources, image_base64
    )

    if not image_base64:
        from starlette.concurrency import run_in_threadpool
        direct_list_ans = await run_in_threadpool(_try_build_exhaustive_tabular_list_answer, query, context_chunks)
        if direct_list_ans:
            instant_sugs = _build_instant_followup_suggestions(query, citations, context_chunks)
            if instant_sugs:
                sug_block = "\n".join(f"- {s}" for s in instant_sugs)
                direct_list_ans = f"{direct_list_ans.rstrip()}\n\n---GỢI Ý TIẾP THEO---\n{sug_block}"
            return {
                "answer": direct_list_ans,
                "citations": citations,
                "model_used": model_name if model_available else "direct_tabular_extractor",
                "engine": "ollama_local" if model_available else "direct_tabular_extractor",
            }

    if cloud_active:
        try:
            answer = await _resolve_llm_attr("_call_cloud_chat", _call_cloud_chat)(
                system_prompt,
                user_prompt,
                history_messages,
                cloud_cfg,
                image_base64=image_base64,
                max_tokens=1024 if image_base64 else 2048,
                temperature=0.5,
            )
            return {
                "answer": answer,
                "citations": citations,
                "model_used": cloud_cfg["model"],
                "engine": f"cloud_{cloud_cfg['provider']}",
            }
        except Exception:
            logger.warning("BYOK Cloud RAG generation thất bại, tự động fallback về Ollama cục bộ", exc_info=True)

    if image_base64 and not model_available:
        from starlette.concurrency import run_in_threadpool
        ocr_text = await run_in_threadpool(_extract_image_ocr_text_fallback, image_base64)
        text_fallback_model = (
            resolve_available_chat_model(DEFAULT_LLM_MODEL, ollama_status.get("available_models") or [])
            if ollama_status.get("running")
            else None
        )
        if ocr_text and text_fallback_model:
            model_name = text_fallback_model
            model_available = True
            image_base64 = None
            user_prompt = (
                f"{user_prompt}\n\n"
                f"[VĂN BẢN TRÍCH XUẤT TỪ ẢNH QUA LOCAL OCR]:\n{ocr_text}\n\n"
                "Hãy dựa vào nội dung văn bản trích xuất từ ảnh ở trên để trả lời trực tiếp câu hỏi của người dùng."
            )
        else:
            missing_model_message = (
                "Ollama hiện chưa chạy. Hãy khởi động Ollama rồi gửi lại ảnh."
                if not ollama_status["running"]
                else f"Đã nhận ảnh, nhưng chưa cài model vision. Hãy chạy `ollama pull {VISION_MODEL}` rồi gửi lại ảnh."
            )
            return {
                "answer": missing_model_message,
                "citations": citations,
                "model_used": "none",
                "engine": "fallback_pipeline",
                "fallback_reason": "vision_model_unavailable",
            }

    if ollama_status["running"] and model_available:
        try:
            await memory_coordinator.aprepare_for_ollama_inference(reason="rag_sync")
            timeout = _get_httpx().Timeout(180.0 if image_base64 else OLLAMA_TIMEOUT, connect=10.0)
            async with _get_httpx().AsyncClient(timeout=timeout) as client:
                user_message: Dict[str, Any] = {"role": "user", "content": user_prompt}
                if image_base64:
                    user_message["images"] = [image_base64]
                est_tokens = _estimate_tokens(system_prompt) + _estimate_tokens(user_prompt) + sum(
                    _estimate_tokens(m.get("content", "")) for m in history_messages
                )
                payload = {
                    "model": model_name,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        *history_messages,
                        user_message
                    ],
                    "stream": False,
                    "keep_alive": get_recommended_keep_alive(),
                    "options": _resolve_sampling_options(
                        query, num_ctx, max_predict, image_base64, estimated_input_tokens=est_tokens
                    ),
                }
                resp = await client.post(f"{OLLAMA_BASE_URL}/api/chat", json=payload)
                if resp.status_code == 200:
                    raw_answer = resp.json().get("message", {}).get("content", "")
                    answer = _sanitize_rag_output(raw_answer, len(citations))
                    if "---GỢI Ý TIẾP THEO---" not in answer:
                        instant_sugs = _build_instant_followup_suggestions(query, citations, context_chunks)
                        if instant_sugs:
                            sug_block = "\n".join(f"- {s}" for s in instant_sugs)
                            answer = f"{answer.rstrip()}\n\n---GỢI Ý TIẾP THEO---\n{sug_block}"
                    return {
                        "answer": answer,
                        "citations": citations,
                        "model_used": model_name,
                        "engine": "ollama_local"
                    }
        except Exception:
            logger.exception("Ollama generation failed")

    # Fallback response
    if citations:
        if not ollama_status["running"]:
            reason = "Ollama hiện chưa chạy"
            fallback_reason = "ollama_offline"
        elif not model_available:
            reason = f"Model Ollama `{model_name}` chưa được cài"
            fallback_reason = "model_unavailable"
        else:
            reason = "Ollama hiện không phản hồi"
            fallback_reason = "ollama_unavailable"
        fallback_answer = (
            f"Mình tìm thấy **{len(context_chunks)} đoạn tài liệu liên quan**. "
            f"{reason}, nên mình chưa thể tổng hợp nội dung thành câu trả lời AI.\n\n"
            "Bạn có thể mở từng trích dẫn để xem đoạn gốc:"
        )
    else:
        fallback_answer = "Mình chưa tìm thấy đoạn tài liệu phù hợp. Hãy thử diễn đạt câu hỏi khác hoặc tải tài liệu vào kho tri thức."
        fallback_reason = "no_sources"

    return {
        "answer": fallback_answer,
        "citations": citations,
        "model_used": "direct_context_extractor",
        "engine": "fallback_pipeline",
        "fallback_reason": fallback_reason,
    }


async def _stream_ollama_chat(
    payload: Dict[str, Any],
    citations: List[Dict[str, Any]],
    model_name: str,
    engine_name: str,
    collector: Optional[Dict[str, Any]] = None,
    is_disconnected: Optional[Callable[[], Awaitable[bool]]] = None,
    followup_suggestions: Optional[List[str]] = None,
) -> AsyncGenerator[str, None]:
    """Stream phản hồi từ Ollama /api/chat, tự mở rộng num_ctx nếu gặp lỗi 400 vượt context và ngắt ngay nếu client đóng kết nối."""
    full_answer = ""
    timeout = _get_httpx().Timeout(connect=15.0, read=OLLAMA_TIMEOUT, write=60.0, pool=60.0)
    active_payload = dict(payload)

    async with _get_httpx().AsyncClient(timeout=timeout) as client:
        for attempt in range(2):
            async with client.stream("POST", f"{OLLAMA_BASE_URL}/api/chat", json=active_payload) as resp:
                if resp.status_code != 200:
                    err_body = ""
                    try:
                        err_body = (await resp.aread()).decode("utf-8", errors="ignore")[:400]
                    except Exception:
                        logger.warning(
                            "Failed to read Ollama error response body request_id=%s model=%s status=%s",
                            get_request_id(),
                            model_name,
                            resp.status_code,
                            exc_info=True,
                        )
                    if attempt == 0 and resp.status_code == 400 and "context length" in err_body.lower():
                        logger.warning("Ollama 400 context length exceeded for %s; retrying with expanded num_ctx=8192", model_name)
                        retry_opts = dict(active_payload.get("options") or {})
                        retry_opts["num_ctx"] = max(int(retry_opts.get("num_ctx") or 4096), 8192)
                        active_payload = {**active_payload, "options": retry_opts}
                        continue
                    logger.error("Ollama stream HTTP %s for %s: %s", resp.status_code, model_name, err_body)
                    raise RuntimeError(f"Ollama stream status {resp.status_code}: {err_body}")

                yield f"data: {json.dumps({'stage': 'generating', 'stage_label': 'AI đang viết câu trả lời...'}, ensure_ascii=False)}\n\n"
                pending_buf = ""

                def _clean_stream_chunk(chunk_str: str) -> str:
                    return re.sub(
                        r"\[\s*(?:Tài\s*liệu|Nguồn(?:\s*web)?)\s*\[?\s*(\d{1,3})\s*\]?\s*\]?",
                        r"[\1]",
                        chunk_str,
                        flags=re.IGNORECASE | re.UNICODE,
                    )

                async for line in resp.aiter_lines():
                    if is_disconnected and await is_disconnected():
                        logger.info("Client disconnected during Ollama stream; cancelling generation")
                        if collector is not None and full_answer:
                            collector["full_answer"] = full_answer
                            collector["citations"] = citations
                            collector["model_used"] = model_name
                            collector["engine"] = engine_name
                        return
                    if not line:
                        continue
                    try:
                        chunk_data = json.loads(line)
                        delta = chunk_data.get("message", {}).get("content", "")
                        if delta:
                            full_answer += delta
                            pending_buf += delta
                            # Buffer nhẹ khi đang mở thẻ '[' (< 48 ký tự) để chuẩn hóa '[Tài liệu 1]' -> '[1]' mượt không bị nháy
                            if "[" in pending_buf and "]" not in pending_buf.rsplit("[", 1)[-1] and "\n" not in pending_buf.rsplit("[", 1)[-1] and len(pending_buf.rsplit("[", 1)[-1]) < 48:
                                continue
                            emit_str = _clean_stream_chunk(pending_buf)
                            pending_buf = ""
                            if emit_str:
                                yield f"data: {json.dumps({'delta': emit_str}, ensure_ascii=False)}\n\n"
                    except Exception:
                        continue
                if pending_buf:
                    emit_str = _clean_stream_chunk(pending_buf)
                    if emit_str:
                        yield f"data: {json.dumps({'delta': emit_str}, ensure_ascii=False)}\n\n"

                sanitized_answer = _sanitize_rag_output(full_answer, len(citations))
                if followup_suggestions and "---GỢI Ý TIẾP THEO---" not in sanitized_answer:
                    sug_block = "\n".join(f"- {s}" for s in followup_suggestions)
                    sanitized_answer = f"{sanitized_answer.rstrip()}\n\n---GỢI Ý TIẾP THEO---\n{sug_block}"
                if collector is not None:
                    collector["full_answer"] = sanitized_answer
                    collector["citations"] = citations
                    collector["model_used"] = model_name
                    collector["engine"] = engine_name
                yield f"data: {json.dumps({'answer': sanitized_answer, 'done': True}, ensure_ascii=False)}\n\n"
                yield "data: [DONE]\n\n"
                return


async def stream_rag_answer(
    query: str,
    context_chunks: List[Dict[str, Any]],
    model_name: str = DEFAULT_LLM_MODEL,
    web_sources: Optional[List[Dict[str, Any]]] = None,
    history: Optional[List[Dict[str, str]]] = None,
    image_base64: Optional[str] = None,
    collector: Optional[Dict[str, Any]] = None,
    is_disconnected: Optional[Callable[[], Awaitable[bool]]] = None,
    task_tier: str = "standard",
    user_id: Optional[str] = None,
) -> AsyncGenerator[str, None]:
    """
    Sinh câu trả lời RAG dạng luồng (Server-Sent Events) theo thời gian thực từ Ollama cục bộ.
    """
    cloud_cfg = get_cloud_byok_config(user_id=user_id)
    cloud_active = is_cloud_byok_active(cloud_cfg, user_id=user_id)

    ollama_status = await _resolve_llm_attr("check_ollama_status", check_ollama_status)()
    model_name, model_available = _resolve_model_for_chat(model_name, ollama_status, image_base64, task_tier=task_tier)
    _, _, num_ctx, max_predict = _resolve_llm_runtime_budget()
    history_messages = _build_bounded_history_messages(history, current_query=query)

    # 1. Chitchat stream
    if is_conversational_query(query) and not image_base64:
        chitchat_prompt = (
            "Bạn là Personal AI Knowledge Assistant - Trợ lý tri thức cá nhân thông minh, thân thiện và am hiểu sâu sắc. "
            "Hãy chào hỏi và trò chuyện với người dùng một cách ấm áp, tự nhiên bằng tiếng Việt. "
            "Giới thiệu ngắn gọn rằng bạn có thể giúp người dùng đọc hiểu tài liệu, tổng hợp ý nghĩa, giải thích kiến thức "
            "và tạo các công cụ học tập như quiz, tóm tắt."
        )
        if cloud_active:
            cloud_engine = f"cloud_{cloud_cfg['provider']}"
            full_text = ""
            meta_sent = False
            try:
                async for delta in _resolve_llm_attr("_stream_cloud_chat", _stream_cloud_chat)(
                    chitchat_prompt,
                    query,
                    history_messages,
                    cloud_cfg,
                    max_tokens=256,
                    temperature=0.6,
                ):
                    if not meta_sent:
                        meta = {
                            "citations": [],
                            "model_used": cloud_cfg["model"],
                            "engine": cloud_engine,
                        }
                        yield f"data: {json.dumps(meta, ensure_ascii=False)}\n\n"
                        meta_sent = True
                    full_text += delta
                    yield f"data: {json.dumps({'delta': delta}, ensure_ascii=False)}\n\n"
                if full_text:
                    if collector is not None:
                        collector["full_answer"] = full_text
                        collector["citations"] = []
                        collector["model_used"] = cloud_cfg["model"]
                        collector["engine"] = cloud_engine
                    yield f"data: {json.dumps({'answer': full_text, 'done': True}, ensure_ascii=False)}\n\n"
                    yield "data: [DONE]\n\n"
                    return
            except Exception:
                logger.warning("BYOK Cloud chitchat stream thất bại, fallback về Ollama cục bộ", exc_info=True)
                if meta_sent and full_text:
                    if collector is not None:
                        collector["full_answer"] = full_text
                        collector["citations"] = []
                        collector["model_used"] = cloud_cfg["model"]
                        collector["engine"] = cloud_engine
                    yield f"data: {json.dumps({'answer': full_text, 'done': True}, ensure_ascii=False)}\n\n"
                    yield "data: [DONE]\n\n"
                    return
        if ollama_status["running"] and model_available:
            meta = {
                "citations": [],
                "model_used": model_name,
                "engine": "conversational_llm",
                "stage": "generating",
                "stage_label": "Đang phản hồi...",
            }
            yield f"data: {json.dumps(meta, ensure_ascii=False)}\n\n"
            try:
                await memory_coordinator.aprepare_for_ollama_inference(reason="chitchat_stream")
                async for sse_line in _stream_ollama_chat(
                    payload={
                        "model": model_name,
                        "messages": [
                            {"role": "system", "content": chitchat_prompt},
                            *history_messages,
                            {"role": "user", "content": query},
                        ],
                        "stream": True,
                        "keep_alive": get_recommended_keep_alive(),
                        "options": {"num_predict": 256, "num_ctx": min(num_ctx, 2048)},
                    },
                    citations=[],
                    model_name=model_name,
                    engine_name="conversational_llm",
                    collector=collector,
                    is_disconnected=is_disconnected,
                ):
                    yield sse_line
                return
            except Exception:
                logger.exception("Stream chitchat failed")

        fallback_chitchat = (
            "Chào bạn! Mình là trợ lý tri thức cá nhân. Bạn có thể tải tài liệu lên, "
            "rồi hỏi mình về nội dung trong đó. Mình luôn sẵn sàng đồng hành cùng bạn!"
        )
        yield f"data: {json.dumps({'citations': [], 'model_used': 'conversation_fallback', 'engine': 'fallback_pipeline'}, ensure_ascii=False)}\n\n"
        yield f"data: {json.dumps({'delta': fallback_chitchat}, ensure_ascii=False)}\n\n"
        if collector is not None:
            collector["full_answer"] = fallback_chitchat
            collector["citations"] = []
            collector["model_used"] = "conversation_fallback"
            collector["engine"] = "fallback_pipeline"
        yield f"data: {json.dumps({'answer': fallback_chitchat, 'done': True}, ensure_ascii=False)}\n\n"
        yield "data: [DONE]\n\n"
        return

    # 2. RAG stream
    system_prompt, user_prompt, citations = _prepare_rag_prompts_and_citations(
        query, context_chunks, web_sources, image_base64
    )

    if not image_base64:
        from starlette.concurrency import run_in_threadpool
        direct_list_ans = await run_in_threadpool(_try_build_exhaustive_tabular_list_answer, query, context_chunks)
        if direct_list_ans:
            instant_sugs = _build_instant_followup_suggestions(query, citations, context_chunks)
            if instant_sugs:
                sug_block = "\n".join(f"- {s}" for s in instant_sugs)
                direct_list_ans = f"{direct_list_ans.rstrip()}\n\n---GỢI Ý TIẾP THEO---\n{sug_block}"
            used_m = model_name if (ollama_status["running"] and model_available) else "direct_tabular_extractor"
            eng = "ollama_local" if (ollama_status["running"] and model_available) else "direct_tabular_extractor"
            yield f"data: {json.dumps({'citations': citations, 'model_used': used_m, 'engine': eng, 'stage': 'generating', 'stage_label': 'Đang trích xuất đầy đủ danh sách từ tài liệu...'}, ensure_ascii=False)}\n\n"
            yield f"data: {json.dumps({'delta': direct_list_ans}, ensure_ascii=False)}\n\n"
            if collector is not None:
                collector["full_answer"] = direct_list_ans
                collector["citations"] = citations
                collector["model_used"] = used_m
                collector["engine"] = eng
            yield f"data: {json.dumps({'answer': direct_list_ans, 'done': True}, ensure_ascii=False)}\n\n"
            yield "data: [DONE]\n\n"
            return

    if cloud_active:
        cloud_engine = f"cloud_{cloud_cfg['provider']}"
        full_answer = ""
        meta_sent = False
        try:
            async for delta in _resolve_llm_attr("_stream_cloud_chat", _stream_cloud_chat)(
                system_prompt,
                user_prompt,
                history_messages,
                cloud_cfg,
                image_base64=image_base64,
                max_tokens=1024 if image_base64 else 2048,
                temperature=0.5,
            ):
                if not meta_sent:
                    initial_meta = {
                        "citations": citations,
                        "model_used": cloud_cfg["model"],
                        "engine": cloud_engine,
                    }
                    yield f"data: {json.dumps(initial_meta, ensure_ascii=False)}\n\n"
                    meta_sent = True
                full_answer += delta
                yield f"data: {json.dumps({'delta': delta}, ensure_ascii=False)}\n\n"
            if full_answer:
                if collector is not None:
                    collector["full_answer"] = full_answer
                    collector["citations"] = citations
                    collector["model_used"] = cloud_cfg["model"]
                    collector["engine"] = cloud_engine
                yield f"data: {json.dumps({'answer': full_answer, 'done': True}, ensure_ascii=False)}\n\n"
                yield "data: [DONE]\n\n"
                return
        except Exception:
            logger.warning("BYOK Cloud RAG stream thất bại, tự động fallback về Ollama cục bộ", exc_info=True)
            if meta_sent and full_answer:
                if collector is not None:
                    collector["full_answer"] = full_answer
                    collector["citations"] = citations
                    collector["model_used"] = cloud_cfg["model"]
                    collector["engine"] = cloud_engine
                yield f"data: {json.dumps({'answer': full_answer, 'done': True}, ensure_ascii=False)}\n\n"
                yield "data: [DONE]\n\n"
                return

    engine_name = "ollama_local" if (ollama_status["running"] and model_available) else "fallback_pipeline"
    stage_label = (
        f"Đã tìm thấy {len(citations)} nguồn liên quan — Đang chuẩn bị câu trả lời..."
        if citations
        else "Đang phân tích và tạo câu trả lời..."
    )
    initial_meta = {
        "citations": citations,
        "model_used": model_name if (ollama_status["running"] and model_available) else "direct_context_extractor",
        "engine": engine_name,
        "stage": "found_sources" if citations else "preparing",
        "stage_label": stage_label,
    }
    yield f"data: {json.dumps(initial_meta, ensure_ascii=False)}\n\n"

    if image_base64 and not model_available:
        from starlette.concurrency import run_in_threadpool
        ocr_text = await run_in_threadpool(_extract_image_ocr_text_fallback, image_base64)
        text_fallback_model = (
            resolve_available_chat_model(DEFAULT_LLM_MODEL, ollama_status.get("available_models") or [])
            if ollama_status.get("running")
            else None
        )
        if ocr_text and text_fallback_model:
            model_name = text_fallback_model
            model_available = True
            image_base64 = None
            user_prompt = (
                f"{user_prompt}\n\n"
                f"[VĂN BẢN TRÍCH XUẤT TỪ ẢNH QUA LOCAL OCR]:\n{ocr_text}\n\n"
                "Hãy dựa vào nội dung văn bản trích xuất từ ảnh ở trên để trả lời trực tiếp câu hỏi của người dùng."
            )
        else:
            missing_msg = (
                "Ollama hiện chưa chạy. Hãy khởi động Ollama rồi gửi lại ảnh."
                if not ollama_status["running"]
                else f"Đã nhận ảnh, nhưng chưa cài model vision. Hãy chạy `ollama pull {VISION_MODEL}` rồi gửi lại ảnh."
            )
            yield f"data: {json.dumps({'delta': missing_msg}, ensure_ascii=False)}\n\n"
            if collector is not None:
                collector["full_answer"] = missing_msg
                collector["citations"] = citations
                collector["model_used"] = "none"
                collector["engine"] = "fallback_pipeline"
            yield f"data: {json.dumps({'answer': missing_msg, 'done': True}, ensure_ascii=False)}\n\n"
            yield "data: [DONE]\n\n"
            return

    if ollama_status["running"] and model_available:
        try:
            await memory_coordinator.aprepare_for_ollama_inference(reason="rag_stream")
            user_message: Dict[str, Any] = {"role": "user", "content": user_prompt}
            if image_base64:
                user_message["images"] = [image_base64]
            est_tokens = _estimate_tokens(system_prompt) + _estimate_tokens(user_prompt) + sum(
                _estimate_tokens(m.get("content", "")) for m in history_messages
            )
            instant_sugs = _build_instant_followup_suggestions(query, citations, context_chunks)
            payload = {
                "model": model_name,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    *history_messages,
                    user_message,
                ],
                "stream": True,
                "keep_alive": get_recommended_keep_alive(),
                "options": _resolve_sampling_options(
                    query, num_ctx, max_predict, image_base64, estimated_input_tokens=est_tokens
                ),
            }
            async for sse_line in _stream_ollama_chat(
                payload=payload,
                citations=citations,
                model_name=model_name,
                engine_name="ollama_local",
                collector=collector,
                is_disconnected=is_disconnected,
                followup_suggestions=instant_sugs,
            ):
                yield sse_line
            return
        except Exception:
            logger.exception("Stream RAG generation failed")

    # Fallback khi Ollama không khả dụng
    if citations:
        fallback_answer = (
            f"Mình tìm thấy **{len(context_chunks)} đoạn tài liệu liên quan**. "
            "Hiện tại Ollama đang bận hoặc chưa chạy, bạn có thể xem các trích dẫn tài liệu ở cột bên phải."
        )
    else:
        fallback_answer = "Mình chưa tìm thấy đoạn tài liệu phù hợp trong kho tri thức của bạn."

    yield f"data: {json.dumps({'delta': fallback_answer}, ensure_ascii=False)}\n\n"
    if collector is not None:
        collector["full_answer"] = fallback_answer
        collector["citations"] = citations
        collector["model_used"] = "direct_context_extractor"
        collector["engine"] = "fallback_pipeline"
    yield f"data: {json.dumps({'answer': fallback_answer, 'done': True}, ensure_ascii=False)}\n\n"
    yield "data: [DONE]\n\n"
