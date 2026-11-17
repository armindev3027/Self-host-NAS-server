"""Authentication and initial admin creation routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field

from ..config import load_config, save_config
from ..deps import require_auth, require_csrf
from ..security import (
    SESSION_COOKIE,
    SESSION_TTL_SEC,
    create_session_token,
    hash_password,
    verify_password,
    verify_session_token,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


class SetupAccountRequest(BaseModel):
    username: str = Field(min_length=2, max_length=32, pattern=r"^[a-zA-Z0-9_-]+$")
    password: str = Field(min_length=6, max_length=128)


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=32)
    password: str = Field(min_length=1, max_length=128)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=6, max_length=128)


def _set_session_cookie(response: Response, username: str) -> None:
    token = create_session_token(username)
    response.set_cookie(
        key=SESSION_COOKIE,
        value=token,
        max_age=SESSION_TTL_SEC,
        httponly=True,
        samesite="lax",
        path="/",
    )


@router.get("/state")
def get_auth_state(request: Request) -> dict:
    cfg = load_config()
    initialized = bool(cfg.auth.password_hash)
    token = request.cookies.get(SESSION_COOKIE, "")
    user = verify_session_token(token) if initialized else None
    authenticated = bool(user and user == cfg.auth.username)
    return {
        "initialized": initialized,
        "authenticated": authenticated,
        "username": cfg.auth.username if authenticated else "",
        "wizard_completed": cfg.app.wizard_completed,
        "app_name": cfg.app.name,
        "default_language": cfg.app.language,
        "default_theme": cfg.app.theme,
    }


@router.post("/setup", dependencies=[Depends(require_csrf)])
def setup_admin(body: SetupAccountRequest, response: Response) -> dict:
    cfg = load_config()
    if cfg.auth.password_hash:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Admin account is already initialized",
        )
    cfg.auth.username = body.username.strip()
    cfg.auth.password_hash = hash_password(body.password)
    save_config(cfg)
    _set_session_cookie(response, cfg.auth.username)
    return {"ok": True, "username": cfg.auth.username, "wizard_completed": cfg.app.wizard_completed}


@router.post("/login", dependencies=[Depends(require_csrf)])
def login(body: LoginRequest, response: Response) -> dict:
    cfg = load_config()
    if not cfg.auth.password_hash:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Setup required")
    if body.username.strip() != cfg.auth.username or not verify_password(body.password, cfg.auth.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")
    _set_session_cookie(response, cfg.auth.username)
    return {"ok": True, "username": cfg.auth.username, "wizard_completed": cfg.app.wizard_completed}


@router.post("/logout", dependencies=[Depends(require_csrf)])
def logout(response: Response) -> dict:
    response.delete_cookie(key=SESSION_COOKIE, path="/")
    return {"ok": True}


@router.post("/password", dependencies=[Depends(require_csrf), Depends(require_auth)])
def change_password(body: ChangePasswordRequest) -> dict:
    cfg = load_config()
    if not verify_password(body.current_password, cfg.auth.password_hash):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Current password is incorrect")
    cfg.auth.password_hash = hash_password(body.new_password)
    save_config(cfg)
    return {"ok": True}
