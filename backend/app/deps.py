"""FastAPI dependencies for authentication and CSRF protection."""

from __future__ import annotations

from fastapi import HTTPException, Request, status

from .config import HubConfig, find_admin, get_all_admins, load_config
from .security import SESSION_COOKIE, verify_session_token


def get_cfg() -> HubConfig:
    return load_config()


def require_csrf(request: Request) -> None:
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        hdr = request.headers.get("X-Requested-With", "")
        if hdr != "SelfHostNAS":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Missing X-Requested-With security header",
            )


def require_auth(request: Request) -> str:
    cfg = load_config()
    if not get_all_admins(cfg):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Admin account not initialized",
        )
    token = request.cookies.get(SESSION_COOKIE, "")
    username = verify_session_token(token)
    admin = find_admin(cfg, username or "") if username else None
    if not admin:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )
    return admin.username
