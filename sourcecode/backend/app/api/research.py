"""API router cho Chế độ Nghiên cứu Sâu đa tài liệu (Deep Research & Synthesis)."""
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.api.auth import get_current_user
from app.database import get_db_connection
from app.services.concurrency_service import format_sse_queue_event, ollama_queue
from app.services.resource_scope import assert_workspace_references
from app.services.research_service import (
    assert_research_project_scope,
    delete_research_project_record,
    list_workspace_research_projects,
    stream_research_synthesis,
    synthesize_research_project_sync,
    update_research_project_record,
)

router = APIRouter(prefix="/api/v1", tags=["Deep Research"])


class ResearchSynthesizeRequest(BaseModel):
    project_id: Optional[str] = Field(default=None, max_length=100)
    notebook_id: Optional[str] = Field(default=None, max_length=100)
    title: Optional[str] = Field(default=None, max_length=200)
    question: str = Field(min_length=2, max_length=6000)
    document_ids: Optional[List[str]] = None
    allow_web: bool = False
    mode: Literal["auto", "local", "web", "hybrid"] = "local"
    model: Optional[str] = None


class ResearchUpdateRequest(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=200)
    report: Optional[str] = Field(default=None, max_length=150000)


def _assert_workspace_owner(workspace_id: str, user_id: str, req: Optional[ResearchSynthesizeRequest] = None) -> None:
    conn = get_db_connection()
    try:
        owned = conn.execute(
            "SELECT 1 FROM workspaces WHERE id = ? AND owner_user_id = ?",
            (workspace_id, user_id),
        ).fetchone()
        if not owned:
            raise HTTPException(status_code=404, detail="Không tìm thấy workspace")
        if req is not None:
            assert_workspace_references(conn, workspace_id, notebook_id=req.notebook_id, document_ids=req.document_ids)
            assert_research_project_scope(conn, (req.project_id or "").strip() or None, workspace_id)
    finally:
        conn.close()


@router.get("/workspaces/{workspace_id}/research")
def get_workspace_research_projects(
    workspace_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: Dict[str, Any] = Depends(get_current_user),
):
    projects = list_workspace_research_projects(workspace_id, user["id"])
    if projects is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy workspace")
    total = len(projects)
    paged = projects[offset : offset + limit]
    return {
        "projects": paged,
        "total": total,
        "limit": limit,
        "offset": offset,
        "has_more": (offset + len(paged)) < total,
    }


@router.post("/workspaces/{workspace_id}/research/stream")
async def stream_workspace_research(
    workspace_id: str,
    req: ResearchSynthesizeRequest,
    request: Request,
    user: Dict[str, Any] = Depends(get_current_user),
):
    _assert_workspace_owner(workspace_id, user["id"], req)

    async def event_gen():
        reservation = ollama_queue.reserve()
        try:
            if reservation.queued:
                yield format_sse_queue_event(reservation.position, stream_kind="research")
            async with ollama_queue.acquire(
                is_disconnected=request.is_disconnected,
                reservation=reservation,
            ):
                async for chunk in stream_research_synthesis(
                    workspace_id=workspace_id,
                    question=req.question,
                    title=req.title,
                    project_id=req.project_id,
                    notebook_id=req.notebook_id,
                    document_ids=req.document_ids,
                    allow_web=req.allow_web,
                    mode=req.mode,
                    model=req.model,
                    is_disconnected=request.is_disconnected,
                ):
                    yield chunk
        finally:
            ollama_queue.release_reservation(reservation)

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/workspaces/{workspace_id}/research")
async def synthesize_workspace_research(
    workspace_id: str,
    req: ResearchSynthesizeRequest,
    request: Request,
    user: Dict[str, Any] = Depends(get_current_user),
):
    _assert_workspace_owner(workspace_id, user["id"], req)
    async with ollama_queue.acquire(is_disconnected=request.is_disconnected):
        project = await synthesize_research_project_sync(
            workspace_id=workspace_id,
            question=req.question,
            title=req.title,
            project_id=req.project_id,
            notebook_id=req.notebook_id,
            document_ids=req.document_ids,
            allow_web=req.allow_web,
            mode=req.mode,
            model=req.model,
        )
    return {"project": project}


@router.patch("/research/{project_id}")
def patch_research_project(
    project_id: str,
    req: ResearchUpdateRequest,
    user: Dict[str, Any] = Depends(get_current_user),
):
    updated = update_research_project_record(
        project_id=project_id,
        user_id=user["id"],
        title=req.title,
        report=req.report,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Không tìm thấy dự án nghiên cứu")
    return {"project": updated}


@router.delete("/research/{project_id}")
def delete_research_project(
    project_id: str,
    user: Dict[str, Any] = Depends(get_current_user),
):
    ok = delete_research_project_record(project_id, user["id"])
    if not ok:
        raise HTTPException(status_code=404, detail="Không tìm thấy dự án nghiên cứu")
    return {"deleted": True, "id": project_id}
