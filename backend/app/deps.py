"""FastAPI dependencies for authentication and CSRF protection."""

from __future__ import annotations

from fastapi import Depends, HTTPException, Request, status
from urllib.parse import urlsplit

from .config import HubConfig, find_admin, get_all_admins, load_config
from .security import SESSION_COOKIE, password_fingerprint, verify_session_token_claims


def get_cfg() -> HubConfig:
    return load_config()


def require_csrf(request: Request) -> None:
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        origin = request.headers.get("origin")
        if origin:
            try:
                parsed = urlsplit(origin)
            except ValueError:
                raise HTTPException(status_code=403, detail="Invalid origin")
            if parsed.scheme not in ("http", "https") or parsed.netloc.casefold() != request.headers.get("host", "").casefold():
                raise HTTPException(status_code=403, detail="Cross-origin changes are not allowed")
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
    username, ph = verify_session_token_claims(token)
    admin = find_admin(cfg, username or "") if username else None
    if not admin or (admin.session_version and not ph) or (ph and ph != password_fingerprint(admin.password_hash, admin.session_version)):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )
    return admin.username


def require_owner(user: str = Depends(require_auth)) -> str:
    admin = find_admin(load_config(), user)
    if not admin or admin.role != "owner":
        raise HTTPException(status_code=403, detail="Only the owner can change host services, storage, settings or recovery data")
    return user
