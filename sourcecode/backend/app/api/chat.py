import base64
import binascii
import json
import logging
import time
import uuid
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, model_validator

from app.api.auth import (
    get_current_user,
    get_current_user_optional,
    is_local_only_request,
    is_system_admin_user,
    require_system_admin_or_local,
)
from app.config import (
    DEFAULT_LLM_MODEL,
    EMBEDDING_MODEL,
    ENABLE_DENSE_RETRIEVAL,
    GOOGLE_CLIENT_ID,
    GOOGLE_CLIENT_SECRET,
    WEB_SEARCH_ENABLED,
)
from app.database import get_db_connection
from app.observability import get_request_id
from app.observability import get_observability_snapshot
from app.services.ai_router import answer_query, stream_query
from app.services.query_cache_service import query_answer_cache
from app.services.concurrency_service import format_sse_queue_event, ollama_queue
from app.services.embedding_service import get_embedding_runtime_status, unload_embedding_model
from app.services.hardware_profile_service import (
    get_hardware_profile_summary,
    get_memory_gb,
    set_selected_profile_mode,
    trim_process_memory,
)
from app.services.llm_service import (
    check_ollama_status,
    get_cloud_byok_config,
    is_vision_model_tag,
    mask_api_key,
    save_cloud_byok_config,
    unload_ollama_models,
)
from app.services.reranker_service import unload_reranker_model
from app.services.retrieval_service import invalidate_workspace_vector_cache
from app.services.resource_scope import assert_workspace_references
from app.services.web_search_service import search_web

router = APIRouter(prefix="/api/v1", tags=["Chat, Streaming & Conversations"])
logger = logging.getLogger(__name__)


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=12000)


def _validate_image_fields(image_base64: Optional[str], image_mime_type: Optional[str]) -> None:
    if image_base64:
        if not image_mime_type:
            raise ValueError("Thiếu loại ảnh")
        try:
            raw = base64.b64decode(image_base64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError("Ảnh gửi lên không hợp lệ") from exc
        if len(raw) > 5 * 1024 * 1024:
            raise ValueError("Ảnh tối đa 5 MB")
    elif image_mime_type:
        raise ValueError("Thiếu dữ liệu ảnh")


class ChatQueryRequest(BaseModel):
    workspace_id: str = "default"
    conversation_id: Optional[str] = None
    query: str = Field(min_length=1, max_length=12000)
    model: Optional[str] = None
    mode: Optional[Literal["auto", "local", "web", "hybrid"]] = "auto"
    reasoning_mode: Optional[Literal["auto", "fast", "deep"]] = "auto"
    web_search: bool = False
    top_k: int = Field(default=8, ge=1, le=30)
    selected_document_id: Optional[str] = Field(default=None, max_length=100)
    document_ids: Optional[List[str]] = None
    history: list[ChatTurn] = Field(default_factory=list, max_length=12)
    image_base64: Optional[str] = Field(default=None, max_length=7_000_000)
    image_mime_type: Optional[Literal["image/png", "image/jpeg", "image/webp"]] = None
    bypass_cache: bool = False

    @model_validator(mode="after")
    def validate_image_payload(self):
        _validate_image_fields(self.image_base64, self.image_mime_type)
        return self


class ChatStreamRequest(BaseModel):
    workspace_id: str = "default"
    conversation_id: Optional[str] = None
    notebook_id: Optional[str] = None
    document_ids: Optional[List[str]] = None
    selected_document_id: Optional[str] = None
    query: str = Field(min_length=1, max_length=12000)
    model: Optional[str] = None
    mode: Optional[Literal["auto", "local", "web", "hybrid"]] = "auto"
    reasoning_mode: Optional[Literal["auto", "fast", "deep"]] = "auto"
    top_k: int = Field(default=8, ge=1, le=30)
    history: list[ChatTurn] = Field(default_factory=list, max_length=12)
    image_base64: Optional[str] = Field(default=None, max_length=7_000_000)
    image_mime_type: Optional[Literal["image/png", "image/jpeg", "image/webp"]] = None
    bypass_cache: bool = False

    @model_validator(mode="after")
    def validate_image_payload(self):
        _validate_image_fields(self.image_base64, self.image_mime_type)
        return self


class ConversationCreateRequest(BaseModel):
    title: str = Field(default="Cuộc trò chuyện mới", min_length=1, max_length=200)
    notebook_id: Optional[str] = None
    mode: str = "auto"
    model_name: Optional[str] = DEFAULT_LLM_MODEL


class ConversationUpdateRequest(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=200)
    notebook_id: Optional[str] = None
    mode: Optional[str] = None


class MessageCreateRequest(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1)
    citations: Optional[List[Dict[str, Any]]] = None
    mode_used: Optional[str] = None


class CloudConfigUpdateRequest(BaseModel):
    provider: Literal["gemini", "openai"] = "gemini"
    model: str = Field(default="gemini-2.5-flash", min_length=1, max_length=120)
    api_key: Optional[str] = Field(default=None, max_length=300)
    base_url: Optional[str] = Field(default=None, max_length=300)
    enabled: bool = False


def _assert_workspace_ownership(conn, workspace_id: str, user_id: str) -> None:
    owned = conn.execute(
        "SELECT 1 FROM workspaces WHERE id = ? AND owner_user_id = ?",
        (workspace_id, user_id),
    ).fetchone()
    if not owned:
        raise HTTPException(status_code=404, detail="Không tìm thấy workspace")


def _ensure_conversation_record(
    conn,
    conversation_id: str,
    workspace_id: str,
    title: str,
    mode: str,
    model_name: str,
    notebook_id: Optional[str] = None,
) -> None:
    assert_workspace_references(conn, workspace_id, notebook_id=notebook_id)
    row = conn.execute(
        "SELECT id FROM chat_sessions WHERE id = ? AND workspace_id = ?",
        (conversation_id, workspace_id),
    ).fetchone()
    if not row:
        inserted = conn.execute(
            """
            INSERT INTO chat_sessions (id, workspace_id, notebook_id, title, mode, model_name)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO NOTHING
            """,
            (conversation_id, workspace_id, notebook_id, title[:200], mode, model_name or DEFAULT_LLM_MODEL),
        )
        if inserted.rowcount != 1:
            raise HTTPException(status_code=404, detail="Không tìm thấy cuộc trò chuyện trong workspace")


class HardwareProfileUpdateRequest(BaseModel):
    mode: Literal["auto", "eco", "balanced", "performance"]


@router.get("/status")
async def get_system_status(
    request: Request,
    user: Optional[Dict[str, Any]] = Depends(get_current_user_optional),
):
    ollama_info = await check_ollama_status()
    cloud_cfg = (
        get_cloud_byok_config(user_id=user["id"])
        if user and user.get("id")
        else {"enabled": False, "provider": "gemini", "model": "gemini-2.5-flash", "api_key": ""}
    )
    hardware_profile = get_hardware_profile_summary()
    available_models = ollama_info.get("available_models") or []
    return {
        "status": "online",
        "database": "SQLite FTS5 Local",
        "ollama": {
            **ollama_info,
            "vision_available": any(is_vision_model_tag(str(m)) for m in available_models),
        },
        "cloud_byok": {
            "enabled": bool(cloud_cfg.get("enabled") and cloud_cfg.get("api_key")),
            "provider": cloud_cfg.get("provider", "gemini"),
            "model": cloud_cfg.get("model", "gemini-2.5-flash"),
        },
        "dense_retrieval": {
            "enabled": ENABLE_DENSE_RETRIEVAL,
            "model": EMBEDDING_MODEL,
            "rerank_enabled": hardware_profile["runtime"]["rerank_enabled"],
            "fts_first_shortcut": hardware_profile["runtime"]["fts_first_shortcut"],
            **get_embedding_runtime_status(),
        },
        "hardware_profile": hardware_profile,
        "memory_status": hardware_profile.get("memory_status"),
        "ai_queue": ollama_queue.get_status(),
        "observability": {
            **get_observability_snapshot(),
            "query_cache": query_answer_cache.stats(),
        },
        "web_search_enabled": WEB_SEARCH_ENABLED,
        "google_auth_enabled": bool(GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET),
        "can_manage_system": bool(
            user and (is_system_admin_user(user) or is_local_only_request(request))
        ),
    }


@router.get("/system/cloud-config")
async def get_cloud_byok_config_endpoint(user: Dict[str, Any] = Depends(get_current_user)):
    """Lấy cấu hình BYOK Cloud API theo user hiện tại (ẩn khóa API khi trả về client)."""
    cfg = get_cloud_byok_config(user_id=user["id"])
    raw_key = str(cfg.get("api_key") or "")
    return {
        "provider": cfg.get("provider", "gemini"),
        "model": cfg.get("model", "gemini-2.5-flash"),
        "base_url": cfg.get("base_url", ""),
        "enabled": bool(cfg.get("enabled") and raw_key),
        "has_api_key": bool(raw_key),
        "masked_api_key": mask_api_key(raw_key),
    }


@router.put("/system/cloud-config")
async def update_cloud_byok_config_endpoint(
    req: CloudConfigUpdateRequest,
    user: Dict[str, Any] = Depends(get_current_user),
):
    """Cập nhật cấu hình BYOK Cloud API cô lập theo user (mặc định Local-First nếu tắt hoặc chưa nhập key)."""
    try:
        return save_cloud_byok_config(
            provider=req.provider,
            model=req.model,
            api_key=req.api_key,
            base_url=req.base_url,
            enabled=req.enabled,
            user_id=user["id"],
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.patch("/system/hardware-profile")
async def update_hardware_profile(
    req: HardwareProfileUpdateRequest,
    user: Dict[str, Any] = Depends(require_system_admin_or_local),
):
    """Chuyển đổi hồ sơ hiệu năng AI (Auto / Eco / Balanced / Performance) — chỉ admin hoặc chế độ local-only."""
    try:
        profile = set_selected_profile_mode(req.mode)
        return {"hardware_profile": profile, "message": f"Đã chuyển sang chế độ {profile['active_label']}"}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/system/free-memory")
async def free_system_memory(
    user: Dict[str, Any] = Depends(require_system_admin_or_local),
):
    """Dỡ ngay các model Embedding, Reranker, Vector Cache và Ollama đang chiếm RAM/VRAM."""
    before_avail = get_memory_gb()[1]
    freed_rerank = unload_reranker_model(trim_os=False)
    freed_embed = unload_embedding_model(trim_os=False)
    invalidate_workspace_vector_cache()
    unloaded_ollama = await unload_ollama_models()
    trim_process_memory()
    after_avail = get_memory_gb()[1]
    profile = get_hardware_profile_summary()
    return {
        "freed_embedding": freed_embed,
        "freed_reranker": freed_rerank,
        "unloaded_ollama_models": unloaded_ollama,
        "available_ram_gb_before": before_avail,
        "available_ram_gb_after": after_avail,
        "hardware_profile": profile,
        "message": (
            f"Đã giải phóng bộ nhớ AI (RAM trống: {before_avail:.2f} GB → {after_avail:.2f} GB)."
        ),
    }
# =============================================================================
# 1. CHAT STREAMING & SYNCHRONOUS QUERY
# =============================================================================

def _load_recent_history_from_db(conn, session_id: str, workspace_id: str, limit: int = 8) -> List[Dict[str, Any]]:
    """Tải các lượt hội thoại gần nhất kèm chunk_refs trích dẫn từ SQLite để khóa ngữ cảnh câu hỏi nối tiếp."""
    rows = conn.execute(
        """
        SELECT sender, content, citations_json
        FROM chat_messages m JOIN chat_sessions s ON s.id = m.session_id
        WHERE m.session_id = ? AND s.workspace_id = ? AND m.content IS NOT NULL AND TRIM(m.content) != ''
        ORDER BY m.created_at DESC, m.rowid DESC
        LIMIT ?
        """,
        (session_id, workspace_id, limit),
    ).fetchall()
    turns: List[Dict[str, Any]] = []
    for r in reversed(rows):
        role = "assistant" if r["sender"] == "assistant" else "user"
        turn_obj: Dict[str, Any] = {"role": role, "content": str(r["content"])}
        if role == "assistant" and r["citations_json"]:
            try:
                raw_cits = json.loads(r["citations_json"]) or []
                refs = [
                    {"document_id": c["document_id"], "chunk_index": c["chunk_index"]}
                    for c in raw_cits
                    if isinstance(c, dict) and c.get("document_id") and c.get("chunk_index") is not None
                ][:4]
                if refs:
                    turn_obj["chunk_refs"] = refs
            except Exception:
                logger.warning(
                    "Failed to parse history citations_json request_id=%s workspace_id=%s session_id=%s",
                    get_request_id(),
                    workspace_id,
                    session_id,
                    exc_info=True,
                )
        turns.append(turn_obj)
    return turns


@router.post("/chat/stream")
async def stream_chat_knowledge_base(
    req: ChatStreamRequest,
    request: Request,
    user: Dict[str, Any] = Depends(get_current_user),
):
    """
    Endpoint sinh phản hồi RAG dạng luồng (Server-Sent Events) theo thời gian thực.
    Đồng thời tự động lưu phiên hội thoại và tin nhắn vào cơ sở dữ liệu SQLite.
    """
    conn = get_db_connection()
    history_turns: List[Dict[str, str]] = [turn.model_dump() for turn in req.history]
    try:
        _assert_workspace_ownership(conn, req.workspace_id, user["id"])
        assert_workspace_references(
            conn, req.workspace_id, notebook_id=req.notebook_id,
            document_ids=[*(req.document_ids or []), *([req.selected_document_id] if req.selected_document_id is not None else [])],
        )
        conv_id = req.conversation_id or str(uuid.uuid4())
        _ensure_conversation_record(
            conn,
            conv_id,
            req.workspace_id,
            req.query[:60],
            req.mode or "auto",
            req.model or DEFAULT_LLM_MODEL,
            req.notebook_id,
        )
        if not history_turns and req.conversation_id:
            history_turns = _load_recent_history_from_db(conn, conv_id, req.workspace_id)

        user_msg_id = str(uuid.uuid4())
        conn.execute(
            """
            INSERT INTO chat_messages (id, session_id, sender, content, mode_used)
            VALUES (?, ?, 'user', ?, ?)
            """,
            (user_msg_id, conv_id, req.query, req.mode or "auto"),
        )
        conn.commit()
    finally:
        conn.close()

    collector: Dict[str, Any] = {
        "full_answer": "",
        "citations": [],
        "model_used": req.model or DEFAULT_LLM_MODEL,
        "engine": "ollama_local",
        "latency_seconds": None,
    }
    started_at = time.perf_counter()

    async def sse_event_stream():
        reservation = ollama_queue.reserve()
        try:
            if reservation.queued:
                yield format_sse_queue_event(reservation.position, stream_kind="chat")
            async with ollama_queue.acquire(
                is_disconnected=request.is_disconnected,
                reservation=reservation,
            ):
                async for chunk in stream_query(
                    workspace_id=req.workspace_id,
                    query=req.query,
                    model=req.model,
                    mode=req.mode or "auto",
                    include_web=(req.mode in ["web", "hybrid"]),
                    top_k=req.top_k,
                    history=history_turns,
                    image_base64=req.image_base64,
                    selected_document_id=req.selected_document_id,
                    document_ids=req.document_ids,
                    collector=collector,
                    is_disconnected=request.is_disconnected,
                    reasoning_mode=req.reasoning_mode or "auto",
                    user_id=user["id"],
                    bypass_cache=req.bypass_cache,
                ):
                    if chunk.strip() == "data: [DONE]":
                        elapsed = round(max(0.01, time.perf_counter() - started_at), 2)
                        collector["latency_seconds"] = elapsed
                        tail_payload = {
                            "latency_seconds": elapsed,
                            "model_used": collector.get("model_used", req.model or DEFAULT_LLM_MODEL),
                            "engine": collector.get("engine", "ollama_local"),
                        }
                        yield f"data: {json.dumps(tail_payload, ensure_ascii=False)}\n\n"
                    yield chunk
        finally:
            ollama_queue.release_reservation(reservation)
            full_ans = collector.get("full_answer", "")
            citations = collector.get("citations", [])
            action_res = collector.get("action_result")
            asst_model = collector.get("model_used", req.model or DEFAULT_LLM_MODEL)
            elapsed = collector.get("latency_seconds")
            if elapsed is None:
                elapsed = round(max(0.01, time.perf_counter() - started_at), 2)
            if full_ans:
                db = get_db_connection()
                try:
                    asst_msg_id = str(uuid.uuid4())
                    action_json = json.dumps(action_res, ensure_ascii=False) if action_res else None
                    db.execute(
                        """
                        INSERT INTO chat_messages (id, session_id, sender, content, citations_json, action_json, mode_used, latency_seconds, model_used)
                        SELECT ?, ?, 'assistant', ?, ?, ?, ?, ?, ?
                        WHERE EXISTS (SELECT 1 FROM chat_sessions WHERE id = ? AND workspace_id = ?)
                        """,
                        (asst_msg_id, conv_id, full_ans, json.dumps(citations, ensure_ascii=False), action_json, req.mode or "auto", elapsed, asst_model, conv_id, req.workspace_id),
                    )
                    db.execute(
                        """
                        UPDATE chat_sessions
                        SET updated_at = CURRENT_TIMESTAMP,
                            title = CASE WHEN title = 'Cuộc trò chuyện mới' THEN ? ELSE title END
                        WHERE id = ? AND workspace_id = ?
                        """,
                        (req.query[:60], conv_id, req.workspace_id),
                    )
                    db.commit()
                except Exception:
                    logger.exception("Failed to persist streamed assistant message")
                finally:
                    db.close()

    return StreamingResponse(
        sse_event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/chat/query")
async def query_knowledge_base(
    req: ChatQueryRequest,
    request: Request,
    user: Dict[str, Any] = Depends(get_current_user),
):
    """
    Endpoint truy vấn RAG đồng bộ (không streaming), hỗ trợ đa nguồn và đa phương thức.
    """
    conn = get_db_connection()
    history_turns: List[Dict[str, str]] = [turn.model_dump() for turn in req.history]
    try:
        _assert_workspace_ownership(conn, req.workspace_id, user["id"])
        assert_workspace_references(
            conn, req.workspace_id,
            document_ids=[*(req.document_ids or []), *([req.selected_document_id] if req.selected_document_id is not None else [])],
        )
        conv_id = req.conversation_id
        if conv_id:
            _ensure_conversation_record(
                conn,
                conv_id,
                req.workspace_id,
                req.query[:60],
                req.mode or "auto",
                req.model or DEFAULT_LLM_MODEL,
            )
            if not history_turns:
                history_turns = _load_recent_history_from_db(conn, conv_id, req.workspace_id)
            user_msg_id = str(uuid.uuid4())
            conn.execute(
                """
                INSERT INTO chat_messages (id, session_id, sender, content, mode_used)
                VALUES (?, ?, 'user', ?, ?)
                """,
                (user_msg_id, conv_id, req.query, req.mode or "auto"),
            )
            conn.commit()
    finally:
        conn.close()

    started_at = time.perf_counter()
    async with ollama_queue.acquire(is_disconnected=request.is_disconnected):
        result = await answer_query(
            workspace_id=req.workspace_id,
            query=req.query,
            model=req.model,
            include_web=(req.web_search or req.mode in ["web", "hybrid"]),
            top_k=req.top_k,
            history=history_turns,
            image_base64=req.image_base64,
            selected_document_id=req.selected_document_id,
            document_ids=req.document_ids,
            mode=req.mode or "auto",
            reasoning_mode=req.reasoning_mode or "auto",
            user_id=user["id"],
            bypass_cache=req.bypass_cache,
        )
    elapsed = round(max(0.01, time.perf_counter() - started_at), 2)
    result["latency_seconds"] = elapsed

    if req.conversation_id and result.get("answer"):
        conn = get_db_connection()
        try:
            asst_msg_id = str(uuid.uuid4())
            action_res = result.get("action_result")
            action_json = json.dumps(action_res, ensure_ascii=False) if action_res else None
            conn.execute(
                """
                INSERT INTO chat_messages (id, session_id, sender, content, citations_json, action_json, mode_used, latency_seconds, model_used)
                SELECT ?, ?, 'assistant', ?, ?, ?, ?, ?, ?
                WHERE EXISTS (SELECT 1 FROM chat_sessions WHERE id = ? AND workspace_id = ?)
                """,
                (
                    asst_msg_id,
                    req.conversation_id,
                    result["answer"],
                    json.dumps(result.get("citations", []), ensure_ascii=False),
                    action_json,
                    req.mode or "auto",
                    elapsed,
                    result.get("model_used"),
                    req.conversation_id,
                    req.workspace_id,
                ),
            )
            conn.execute(
                """
                UPDATE chat_sessions
                SET updated_at = CURRENT_TIMESTAMP,
                    title = CASE WHEN title = 'Cuộc trò chuyện mới' THEN ? ELSE title END
                WHERE id = ? AND workspace_id = ?
                """,
                (req.query[:60], req.conversation_id, req.workspace_id),
            )
            conn.commit()
        finally:
            conn.close()

    return result


class WebSearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=1000)
    limit: int = Field(default=5, ge=1, le=10)


@router.post("/search/web")
async def web_search(req: WebSearchRequest, user: Dict[str, Any] = Depends(get_current_user)):
    return {"results": await search_web(req.query, req.limit)}


# =============================================================================
# 2. CRUD QUẢN LÝ LỊCH SỬ HỘI THOẠI & TIN NHẮN (CONVERSATIONS)
# =============================================================================

@router.get("/workspaces/{workspace_id}/conversations")
def list_conversations(
    workspace_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: Dict[str, Any] = Depends(get_current_user),
):
    """
    Lấy danh sách các phiên hỏi đáp trong Workspace hiện tại (hỗ trợ phân trang limit/offset).
    """
    conn = get_db_connection()
    try:
        _assert_workspace_ownership(conn, workspace_id, user["id"])
        total_row = conn.execute(
            "SELECT COUNT(*) AS cnt FROM chat_sessions WHERE workspace_id = ?",
            (workspace_id,),
        ).fetchone()
        total = int(total_row["cnt"]) if total_row else 0
        rows = conn.execute(
            """
            SELECT s.id, s.workspace_id, s.notebook_id, s.title, s.mode, s.model_name,
                   s.created_at, s.updated_at,
                   (SELECT COUNT(*) FROM chat_messages m WHERE m.session_id = s.id) AS message_count,
                   (SELECT m.content FROM chat_messages m WHERE m.session_id = s.id ORDER BY m.created_at DESC, m.rowid DESC LIMIT 1) AS last_message
            FROM chat_sessions s
            WHERE s.workspace_id = ?
            ORDER BY s.updated_at DESC, s.id ASC
            LIMIT ? OFFSET ?
            """,
            (workspace_id, limit, offset),
        ).fetchall()

        conversations = []
        for r in rows:
            conversations.append({
                "id": r["id"],
                "workspaceId": r["workspace_id"],
                "notebookId": r["notebook_id"],
                "title": r["title"],
                "mode": r["mode"],
                "modelName": r["model_name"],
                "createdAt": r["created_at"],
                "updatedAt": r["updated_at"],
                "messageCount": r["message_count"] or 0,
                "lastMessage": (r["last_message"] or "")[:100],
            })
        return {
            "conversations": conversations,
            "total": total,
            "limit": limit,
            "offset": offset,
            "has_more": (offset + len(conversations)) < total,
        }
    finally:
        conn.close()


@router.post("/workspaces/{workspace_id}/conversations", status_code=201)
def create_conversation(
    workspace_id: str,
    req: ConversationCreateRequest,
    user: Dict[str, Any] = Depends(get_current_user),
):
    """
    Khởi tạo một cuộc trò chuyện mới trong Workspace.
    """
    conn = get_db_connection()
    try:
        _assert_workspace_ownership(conn, workspace_id, user["id"])
        assert_workspace_references(conn, workspace_id, notebook_id=req.notebook_id)
        conv_id = str(uuid.uuid4())
        conn.execute(
            """
            INSERT INTO chat_sessions (id, workspace_id, notebook_id, title, mode, model_name)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (conv_id, workspace_id, req.notebook_id, req.title.strip(), req.mode, req.model_name or DEFAULT_LLM_MODEL),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM chat_sessions WHERE id = ? AND workspace_id = ?", (conv_id, workspace_id)).fetchone()
        return {
            "conversation": {
                "id": row["id"],
                "workspaceId": row["workspace_id"],
                "notebookId": row["notebook_id"],
                "title": row["title"],
                "mode": row["mode"],
                "modelName": row["model_name"],
                "createdAt": row["created_at"],
                "updatedAt": row["updated_at"],
                "messages": [],
            }
        }
    finally:
        conn.close()


@router.get("/conversations/{conversation_id}")
def get_conversation_details(
    conversation_id: str,
    user: Dict[str, Any] = Depends(get_current_user),
):
    conn = get_db_connection()
    try:
        row = conn.execute(
            """
            SELECT s.*
            FROM chat_sessions s
            JOIN workspaces w ON w.id = s.workspace_id
            WHERE s.id = ? AND w.owner_user_id = ?
            """,
            (conversation_id, user["id"]),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Không tìm thấy cuộc trò chuyện")
        return {
            "conversation": {
                "id": row["id"],
                "workspaceId": row["workspace_id"],
                "notebookId": row["notebook_id"],
                "title": row["title"],
                "mode": row["mode"],
                "modelName": row["model_name"],
                "createdAt": row["created_at"],
                "updatedAt": row["updated_at"],
            }
        }
    finally:
        conn.close()


@router.get("/conversations/{conversation_id}/messages")
def get_conversation_messages(
    conversation_id: str,
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    order: Literal["asc", "desc"] = Query(default="asc"),
    user: Dict[str, Any] = Depends(get_current_user),
):
    """
    Lấy lịch sử tin nhắn và trích dẫn bằng chứng của một cuộc trò chuyện (hỗ trợ phân trang limit/offset).
    - `order=asc` (mặc định): duyệt từ cũ đến mới.
    - `order=desc`: lấy trang tin nhắn mới nhất tính từ cuối (offset=0 là N tin mới nhất) rồi đảo lại theo thứ tự thời gian ASC để hiển thị mượt trên UI chat.
    """
    conn = get_db_connection()
    try:
        session = conn.execute(
            """
            SELECT s.id, s.workspace_id
            FROM chat_sessions s
            JOIN workspaces w ON w.id = s.workspace_id
            WHERE s.id = ? AND w.owner_user_id = ?
            """,
            (conversation_id, user["id"]),
        ).fetchone()
        if not session:
            raise HTTPException(status_code=404, detail="Không tìm thấy cuộc trò chuyện")

        total_row = conn.execute(
            """
            SELECT COUNT(*) AS cnt
            FROM chat_messages m JOIN chat_sessions s ON s.id = m.session_id
            WHERE m.session_id = ? AND s.workspace_id = ?
            """,
            (conversation_id, session["workspace_id"]),
        ).fetchone()
        total = int(total_row["cnt"]) if total_row else 0

        if order == "desc":
            rows = list(
                reversed(
                    conn.execute(
                        """
                        SELECT m.id, m.sender, m.content, m.citations_json, m.action_json, m.mode_used,
                               m.latency_seconds, m.model_used, m.created_at
                        FROM chat_messages m JOIN chat_sessions s ON s.id = m.session_id
                        WHERE m.session_id = ? AND s.workspace_id = ?
                        ORDER BY m.created_at DESC, m.rowid DESC
                        LIMIT ? OFFSET ?
                        """,
                        (conversation_id, session["workspace_id"], limit, offset),
                    ).fetchall()
                )
            )
        else:
            rows = conn.execute(
                """
                SELECT m.id, m.sender, m.content, m.citations_json, m.action_json, m.mode_used,
                       m.latency_seconds, m.model_used, m.created_at
                FROM chat_messages m JOIN chat_sessions s ON s.id = m.session_id
                WHERE m.session_id = ? AND s.workspace_id = ?
                ORDER BY m.created_at ASC, m.rowid ASC
                LIMIT ? OFFSET ?
                """,
                (conversation_id, session["workspace_id"], limit, offset),
            ).fetchall()

        messages = []
        for r in rows:
            try:
                citations = json.loads(r["citations_json"]) if r["citations_json"] else []
            except Exception:
                logger.warning(
                    "Failed to parse message citations_json request_id=%s conversation_id=%s message_id=%s",
                    get_request_id(),
                    conversation_id,
                    r["id"],
                    exc_info=True,
                )
                citations = []
            try:
                action_result = json.loads(r["action_json"]) if r["action_json"] else None
            except Exception:
                logger.warning(
                    "Failed to parse message action_json request_id=%s conversation_id=%s message_id=%s",
                    get_request_id(),
                    conversation_id,
                    r["id"],
                    exc_info=True,
                )
                action_result = None
            formatted_citations = []
            for idx, c in enumerate(citations):
                formatted_citations.append({
                    "refId": c.get("ref_id", idx + 1),
                    "documentId": c.get("document_id"),
                    "documentName": c.get("document_name") or c.get("title") or "Tài liệu",
                    "pageNumber": c.get("page_number"),
                    "pageLabel": c.get("page_label") or (f"Trang {c['page_number']}" if c.get("page_number") is not None else None),
                    "chunkIndex": c.get("chunk_index"),
                    "snippet": c.get("snippet", ""),
                    "fullText": c.get("full_text") or c.get("snippet", ""),
                    "sourceKind": "local" if c.get("document_id") else "web",
                    "url": c.get("url"),
                })

            messages.append({
                "id": r["id"],
                "role": r["sender"],
                "content": r["content"],
                "createdAt": r["created_at"],
                "citations": formatted_citations,
                **({"actionArtifact": action_result} if action_result else {}),
                **({"latencySeconds": r["latency_seconds"]} if r["latency_seconds"] is not None else {}),
                **({"modelId": r["model_used"]} if r["model_used"] else {}),
                "modeUsed": r["mode_used"] or "auto",
                "streaming": False,
            })

        return {
            "messages": messages,
            "total": total,
            "limit": limit,
            "offset": offset,
            "has_more": (offset + len(messages)) < total,
        }
    finally:
        conn.close()


@router.post("/conversations/{conversation_id}/messages", status_code=201)
def add_conversation_message(
    conversation_id: str,
    req: MessageCreateRequest,
    user: Dict[str, Any] = Depends(get_current_user),
):
    """
    Lưu một tin nhắn mới vào cuộc trò chuyện.
    """
    conn = get_db_connection()
    try:
        session = conn.execute(
            """
            SELECT s.id, s.workspace_id
            FROM chat_sessions s
            JOIN workspaces w ON w.id = s.workspace_id
            WHERE s.id = ? AND w.owner_user_id = ?
            """,
            (conversation_id, user["id"]),
        ).fetchone()
        if not session:
            raise HTTPException(status_code=404, detail="Không tìm thấy cuộc trò chuyện")

        msg_id = str(uuid.uuid4())
        citations_json = json.dumps(req.citations or [], ensure_ascii=False) if req.citations else None
        conn.execute(
            """
            INSERT INTO chat_messages (id, session_id, sender, content, citations_json, mode_used)
            SELECT ?, ?, ?, ?, ?, ?
            WHERE EXISTS (SELECT 1 FROM chat_sessions WHERE id = ? AND workspace_id = ?)
            """,
            (msg_id, conversation_id, req.role, req.content, citations_json, req.mode_used, conversation_id, session["workspace_id"]),
        )
        conn.execute(
            "UPDATE chat_sessions SET updated_at = CURRENT_TIMESTAMP WHERE id = ? AND workspace_id = ?",
            (conversation_id, session["workspace_id"]),
        )
        conn.commit()
        return {"message_id": msg_id, "status": "saved"}
    finally:
        conn.close()


@router.patch("/conversations/{conversation_id}")
def update_conversation(
    conversation_id: str,
    req: ConversationUpdateRequest,
    user: Dict[str, Any] = Depends(get_current_user),
):
    """
    Đổi tên hoặc cập nhật metadata của cuộc trò chuyện.
    """
    conn = get_db_connection()
    try:
        session = conn.execute(
            """
            SELECT s.id, s.workspace_id, s.title, s.mode, s.notebook_id
            FROM chat_sessions s
            JOIN workspaces w ON w.id = s.workspace_id
            WHERE s.id = ? AND w.owner_user_id = ?
            """,
            (conversation_id, user["id"]),
        ).fetchone()
        if not session:
            raise HTTPException(status_code=404, detail="Không tìm thấy cuộc trò chuyện")

        assert_workspace_references(conn, session["workspace_id"], notebook_id=req.notebook_id)
        new_title = req.title.strip() if req.title is not None else session["title"]
        new_mode = req.mode if req.mode is not None else session["mode"]
        notebook_id = req.notebook_id if "notebook_id" in req.model_fields_set else session["notebook_id"]
        conn.execute(
            """
            UPDATE chat_sessions
            SET title = ?, mode = ?, notebook_id = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ? AND workspace_id = ?
            """,
            (new_title, new_mode, notebook_id, conversation_id, session["workspace_id"]),
        )
        conn.commit()
        return {"message": "Đã cập nhật cuộc trò chuyện", "title": new_title}
    finally:
        conn.close()


@router.delete("/conversations/{conversation_id}")
def delete_conversation(
    conversation_id: str,
    user: Dict[str, Any] = Depends(get_current_user),
):
    """
    Xóa toàn bộ cuộc trò chuyện và lịch sử tin nhắn liên quan.
    """
    conn = get_db_connection()
    try:
        session = conn.execute(
            """
            SELECT s.id, s.workspace_id, s.title
            FROM chat_sessions s
            JOIN workspaces w ON w.id = s.workspace_id
            WHERE s.id = ? AND w.owner_user_id = ?
            """,
            (conversation_id, user["id"]),
        ).fetchone()
        if not session:
            raise HTTPException(status_code=404, detail="Không tìm thấy cuộc trò chuyện")

        conn.execute(
            "DELETE FROM chat_messages WHERE session_id IN (SELECT id FROM chat_sessions WHERE id = ? AND workspace_id = ?)",
            (conversation_id, session["workspace_id"]),
        )
        conn.execute("DELETE FROM chat_sessions WHERE id = ? AND workspace_id = ?", (conversation_id, session["workspace_id"]))
        conn.commit()
        return {"message": f"Đã xóa cuộc trò chuyện '{session['title']}'"}
    finally:
        conn.close()


@router.delete("/conversations/{conversation_id}/messages")
def clear_conversation_messages(
    conversation_id: str,
    user: Dict[str, Any] = Depends(get_current_user),
):
    """
    Xóa sạch lịch sử tin nhắn bên trong một cuộc trò chuyện mà giữ nguyên phiên hội thoại.
    """
    conn = get_db_connection()
    try:
        session = conn.execute(
            """
            SELECT s.id, s.workspace_id
            FROM chat_sessions s
            JOIN workspaces w ON w.id = s.workspace_id
            WHERE s.id = ? AND w.owner_user_id = ?
            """,
            (conversation_id, user["id"]),
        ).fetchone()
        if not session:
            raise HTTPException(status_code=404, detail="Không tìm thấy cuộc trò chuyện")

        conn.execute(
            "DELETE FROM chat_messages WHERE session_id IN (SELECT id FROM chat_sessions WHERE id = ? AND workspace_id = ?)",
            (conversation_id, session["workspace_id"]),
        )
        conn.commit()
        return {"message": "Đã xóa sạch lịch sử tin nhắn của cuộc trò chuyện"}
    finally:
        conn.close()
