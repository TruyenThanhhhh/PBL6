"""
Endpoints API cho Bộ công cụ hỗ trợ học tập (Study Tools):
- POST /api/v1/study/summary
- POST /api/v1/study/quiz
- POST /api/v1/study/flashcards
- POST /api/v1/study/mindmap
- POST /api/v1/study/notes
- POST /api/v1/study/plan
- POST /api/v1/study/export
"""
import asyncio
from contextlib import suppress
from typing import Any, Awaitable, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from app.api.auth import get_current_user
from app.config import DEFAULT_LLM_MODEL
from app.database import get_db_connection
from app.services.concurrency_service import format_sse_queue_event, ollama_queue
from app.services.export_service import build_content_disposition, build_export_payload
from app.services.study_service import (
    generate_ai_summary,
    generate_ai_quiz,
    generate_ai_flashcards,
    generate_ai_mindmap,
    generate_ai_notes,
    generate_ai_plan,
    stream_ai_quiz,
    stream_ai_summary,
)

router = APIRouter(prefix="/api/v1/study", tags=["Study Tools (AI Learning)"])

class StudySummaryRequest(BaseModel):
    workspace_id: str
    document_id: Optional[str] = None
    document_ids: Optional[List[str]] = None
    focus_prompt: Optional[str] = None
    model: Optional[str] = None

class StudyQuizRequest(BaseModel):
    workspace_id: str
    document_id: Optional[str] = None
    document_ids: Optional[List[str]] = None
    difficulty: str = Field(default="medium", pattern="^(easy|medium|hard)$")
    question_count: int = Field(default=5, ge=1, le=20)
    focus_prompt: Optional[str] = None
    model: Optional[str] = None

class StudyFlashcardsRequest(BaseModel):
    workspace_id: str
    document_id: Optional[str] = None
    document_ids: Optional[List[str]] = None
    count: int = Field(default=10, ge=1, le=40)
    card_style: str = Field(
        default="term_definition",
        pattern="^(term_definition|qa|vocabulary|cloze)$",
    )
    focus_prompt: Optional[str] = None
    model: Optional[str] = None

class StudyMindmapRequest(BaseModel):
    workspace_id: str
    document_id: Optional[str] = None
    document_ids: Optional[List[str]] = None
    focus_prompt: Optional[str] = None
    max_depth: int = Field(default=3, ge=2, le=4)
    model: Optional[str] = None

class StudyNotesRequest(BaseModel):
    workspace_id: str
    document_id: Optional[str] = None
    document_ids: Optional[List[str]] = None
    focus_prompt: Optional[str] = None
    model: Optional[str] = None

class StudyPlanRequest(BaseModel):
    workspace_id: str
    document_id: Optional[str] = None
    document_ids: Optional[List[str]] = None
    start_date: Optional[str] = None
    day_span: int = Field(default=7, ge=1, le=30)
    focus_prompt: Optional[str] = None
    model: Optional[str] = None


class StudyExportRequest(BaseModel):
    title: str = Field(default="Tai_lieu_hoc_tap", max_length=200)
    content: str = Field(max_length=200_000)
    format: str = Field(default="md", pattern="^(md|docx|pdf)$")


def _assert_study_access(req, user: Dict[str, Any]) -> None:
    """Authorize the workspace and every supplied document before starting AI work."""
    conn = get_db_connection()
    try:
        workspace = conn.execute(
            "SELECT 1 FROM workspaces WHERE id = ? AND owner_user_id = ?",
            (req.workspace_id, user["id"]),
        ).fetchone()
        if not workspace:
            raise HTTPException(status_code=404, detail="Không tìm thấy workspace")

        document_ids = set(req.document_ids or [])
        if req.document_id is not None:
            document_ids.add(req.document_id)
        for document_id in document_ids:
            document = conn.execute(
                "SELECT 1 FROM documents WHERE id = ? AND workspace_id = ?",
                (document_id, req.workspace_id),
            ).fetchone()
            if not document:
                raise HTTPException(status_code=404, detail="Không tìm thấy tài liệu")
    finally:
        conn.close()


async def _run_until_disconnect(
    request: Request,
    coro: Awaitable[Dict[str, Any]],
) -> Dict[str, Any]:
    """Chạy tác vụ AI nhưng hủy ngay nếu client ngắt kết nối (AbortController)."""
    task = asyncio.create_task(coro)
    try:
        while not task.done():
            if await request.is_disconnected():
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task
                raise HTTPException(status_code=499, detail="Yêu cầu đã bị hủy bởi người dùng.")
            done, _ = await asyncio.wait({task}, timeout=0.25)
            if done:
                break
        return await task
    except asyncio.CancelledError:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
        raise


@router.post("/summary")
async def create_study_summary(
    req: StudySummaryRequest,
    request: Request,
    user: Dict[str, Any] = Depends(get_current_user),
):
    """
    Sinh bản tóm tắt học tập định dạng Markdown bằng LLM AI từ tài liệu nguồn thực tế.
    """
    _assert_study_access(req, user)

    async def _run():
        async with ollama_queue.acquire(is_disconnected=request.is_disconnected):
            return await generate_ai_summary(
                workspace_id=req.workspace_id,
                document_id=req.document_id,
                document_ids=req.document_ids,
                focus_prompt=req.focus_prompt,
                model=req.model or DEFAULT_LLM_MODEL,
            )

    return await _run_until_disconnect(request, _run())


@router.post("/summary/stream")
async def create_study_summary_stream(
    req: StudySummaryRequest,
    request: Request,
    user: Dict[str, Any] = Depends(get_current_user),
):
    """
    Stream bản tóm tắt học tập định dạng Markdown theo thời gian thực (SSE).
    """
    _assert_study_access(req, user)

    async def queued_summary_stream():
        reservation = ollama_queue.reserve()
        try:
            if reservation.queued:
                yield format_sse_queue_event(reservation.position, stream_kind="summary")
            async with ollama_queue.acquire(
                is_disconnected=request.is_disconnected,
                reservation=reservation,
            ):
                async for chunk in stream_ai_summary(
                    workspace_id=req.workspace_id,
                    document_id=req.document_id,
                    document_ids=req.document_ids,
                    focus_prompt=req.focus_prompt,
                    model=req.model or DEFAULT_LLM_MODEL,
                    is_disconnected=request.is_disconnected,
                ):
                    yield chunk
        finally:
            ollama_queue.release_reservation(reservation)

    return StreamingResponse(
        queued_summary_stream(),
        media_type="text/event-stream",
    )


@router.post("/quiz")
async def create_study_quiz(
    req: StudyQuizRequest,
    request: Request,
    user: Dict[str, Any] = Depends(get_current_user),
):
    """
    Sinh bài trắc nghiệm trắc nghiệm nhiều lựa chọn (Multiple Choice) bằng AI kèm lời giải thích.
    """
    _assert_study_access(req, user)
    async def _run():
        async with ollama_queue.acquire(is_disconnected=request.is_disconnected):
            return await generate_ai_quiz(
                workspace_id=req.workspace_id,
                document_id=req.document_id,
                document_ids=req.document_ids,
                difficulty=req.difficulty,
                question_count=req.question_count,
                focus_prompt=req.focus_prompt,
                model=req.model or DEFAULT_LLM_MODEL,
            )

    return await _run_until_disconnect(request, _run())


@router.post("/quiz/stream")
async def create_study_quiz_stream(
    req: StudyQuizRequest,
    request: Request,
    user: Dict[str, Any] = Depends(get_current_user),
):
    """
    Stream tiến độ và từng lô câu hỏi Quiz theo thời gian thực (SSE).
    """
    _assert_study_access(req, user)

    async def queued_quiz_stream():
        reservation = ollama_queue.reserve()
        try:
            if reservation.queued:
                yield format_sse_queue_event(reservation.position, stream_kind="quiz")
            async with ollama_queue.acquire(
                is_disconnected=request.is_disconnected,
                reservation=reservation,
            ):
                async for chunk in stream_ai_quiz(
                    workspace_id=req.workspace_id,
                    document_id=req.document_id,
                    document_ids=req.document_ids,
                    difficulty=req.difficulty,
                    question_count=req.question_count,
                    focus_prompt=req.focus_prompt,
                    model=req.model or DEFAULT_LLM_MODEL,
                    is_disconnected=request.is_disconnected,
                ):
                    yield chunk
        finally:
            ollama_queue.release_reservation(reservation)

    return StreamingResponse(
        queued_quiz_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/flashcards")
async def create_study_flashcards(
    req: StudyFlashcardsRequest,
    request: Request,
    user: Dict[str, Any] = Depends(get_current_user),
):
    """
    Trích xuất danh sách thẻ học tập Flashcards (thuật ngữ & định nghĩa, hỏi đáp, từ vựng, điền khuyết) bằng AI từ tài liệu.
    """
    _assert_study_access(req, user)

    async def _run():
        async with ollama_queue.acquire(is_disconnected=request.is_disconnected):
            return await generate_ai_flashcards(
                workspace_id=req.workspace_id,
                document_id=req.document_id,
                document_ids=req.document_ids,
                count=req.count,
                focus_prompt=req.focus_prompt,
                model=req.model or DEFAULT_LLM_MODEL,
                card_style=req.card_style,
            )

    return await _run_until_disconnect(request, _run())


@router.post("/mindmap")
async def create_study_mindmap(
    req: StudyMindmapRequest,
    request: Request,
    user: Dict[str, Any] = Depends(get_current_user),
):
    """
    Sinh sơ đồ tư duy (Mindmap) phân cấp bằng AI từ tài liệu nguồn.
    """
    _assert_study_access(req, user)
    async def _run():
        async with ollama_queue.acquire(is_disconnected=request.is_disconnected):
            return await generate_ai_mindmap(
                workspace_id=req.workspace_id,
                document_id=req.document_id,
                document_ids=req.document_ids,
                focus_prompt=req.focus_prompt,
                max_depth=req.max_depth,
                model=req.model or DEFAULT_LLM_MODEL,
            )

    return await _run_until_disconnect(request, _run())


@router.post("/notes")
async def create_study_notes(
    req: StudyNotesRequest,
    request: Request,
    user: Dict[str, Any] = Depends(get_current_user),
):
    """
    Sinh ghi chú học tập có cấu trúc Markdown bằng AI từ tài liệu nguồn.
    """
    _assert_study_access(req, user)
    async def _run():
        async with ollama_queue.acquire(is_disconnected=request.is_disconnected):
            return await generate_ai_notes(
                workspace_id=req.workspace_id,
                document_id=req.document_id,
                document_ids=req.document_ids,
                focus_prompt=req.focus_prompt,
                model=req.model or DEFAULT_LLM_MODEL,
            )

    return await _run_until_disconnect(request, _run())


@router.post("/plan")
async def create_study_plan(
    req: StudyPlanRequest,
    request: Request,
    user: Dict[str, Any] = Depends(get_current_user),
):
    """
    Sinh lộ trình học tập (danh sách nhiệm vụ kèm hạn) bằng AI từ tài liệu nguồn.
    """
    _assert_study_access(req, user)
    async def _run():
        async with ollama_queue.acquire(is_disconnected=request.is_disconnected):
            return await generate_ai_plan(
                workspace_id=req.workspace_id,
                document_id=req.document_id,
                document_ids=req.document_ids,
                start_date=req.start_date,
                day_span=req.day_span,
                focus_prompt=req.focus_prompt,
                model=req.model or DEFAULT_LLM_MODEL,
            )

    return await _run_until_disconnect(request, _run())


@router.post("/export")
async def export_study_document(
    req: StudyExportRequest,
    user: Dict[str, Any] = Depends(get_current_user),
):
    """
    Xuất nội dung học tập / báo cáo Markdown sang định dạng .md, .docx hoặc .pdf.
    """
    if not req.content or not req.content.strip():
        raise HTTPException(status_code=400, detail="Không có nội dung để xuất file.")

    try:
        payload_bytes, media_type, ascii_name, utf8_name = await run_in_threadpool(
            build_export_payload,
            title=req.title,
            content=req.content,
            fmt=req.format,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Không thể tạo file {req.format}: {str(exc)}") from exc

    return Response(
        content=payload_bytes,
        media_type=media_type,
        headers={
            "Content-Disposition": build_content_disposition(ascii_name, utf8_name),
        },
    )
