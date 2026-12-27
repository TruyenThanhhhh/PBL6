"""Validate resource references against their containing workspace."""
from typing import Iterable, Optional

from fastapi import HTTPException


def assert_workspace_references(
    conn,
    workspace_id: str,
    *,
    notebook_id: Optional[str] = None,
    document_ids: Optional[Iterable[str]] = None,
) -> None:
    if notebook_id is not None and not conn.execute(
        "SELECT 1 FROM notebooks WHERE id = ? AND workspace_id = ?",
        (notebook_id, workspace_id),
    ).fetchone():
        raise HTTPException(status_code=404, detail="Không tìm thấy notebook trong workspace")
    for document_id in set(document_ids or []):
        if not conn.execute(
            "SELECT 1 FROM documents WHERE id = ? AND workspace_id = ?",
            (document_id, workspace_id),
        ).fetchone():
            raise HTTPException(status_code=404, detail="Không tìm thấy tài liệu trong workspace")
