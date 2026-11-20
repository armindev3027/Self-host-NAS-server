"""API endpoints for persistent categorized Hub notifications."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from ..deps import require_auth, require_csrf
from ..services.notification_center import (
    clear_notifications,
    list_notifications,
    mark_notifications_read,
)

router = APIRouter(prefix="/api/notifications", tags=["notifications"], dependencies=[Depends(require_auth)])


class MarkReadRequest(BaseModel):
    ids: list[str] | None = None


@router.get("")
def get_notifications(
    category: str = Query(default="all"),
    severity: str = Query(default="all"),
    unread_only: bool = Query(default=False),
    limit: int = Query(default=100, ge=1, le=250),
) -> dict:
    return list_notifications(
        category=category,
        severity=severity,
        unread_only=unread_only,
        limit=limit,
    )


@router.post("/read", dependencies=[Depends(require_csrf)])
def mark_read(body: MarkReadRequest) -> dict:
    unread = mark_notifications_read(body.ids)
    return {"ok": True, "unread_count": unread}


@router.delete("", dependencies=[Depends(require_csrf)])
def remove_notifications(category: str = Query(default="all")) -> dict:
    remaining = clear_notifications(category=category)
    return {"ok": True, "remaining": remaining}
