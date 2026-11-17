"""Samba LAN shares & WebDAV connection overview routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from ..config import load_config
from ..deps import require_auth
from ..services.samba_service import get_shares_overview

router = APIRouter(prefix="/api/shares", tags=["shares"], dependencies=[Depends(require_auth)])


@router.get("/overview")
def shares_overview(request: Request) -> dict:
    cfg = load_config()
    return get_shares_overview(cfg, request.headers.get("host", ""))
