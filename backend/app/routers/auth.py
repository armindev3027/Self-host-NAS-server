"""Authentication, multi-admin accounts, and login security audit routes."""

from __future__ import annotations

import datetime
import re
import threading
import time

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field, SecretStr

from ..config import AdminUser, ConfigConflictError, HubConfig, find_admin, get_all_admins, load_config, save_config, sync_primary_auth
from ..deps import require_auth, require_csrf, require_owner
from ..security import (
    SESSION_COOKIE,
    SESSION_TTL_SEC,
    create_session_token,
    hash_password,
    password_fingerprint,
    verify_password,
    verify_session_token_claims,
)
from ..services.notification_center import add_notification
from ..services import setup_pairing

router = APIRouter(prefix="/api/auth", tags=["auth"])

_RATE_LOCK = threading.Lock()
_LOGIN_FAILS: dict[str, list[float]] = {}
_LAST_TG_FAIL_ALERT: dict[str, float] = {}
_RESERVED_ADMIN_USERS = {"root", "daemon", "bin", "sys", "sync", "sshd", "www-data", "nobody", "postgres", "redis"}


def _sanitize_password(raw: str) -> str:
    if any(ch in raw for ch in ("\r", "\n", "\x00")):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Password contains unsupported control characters")
    if len(raw) < 12:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Use a password or passphrase of at least 12 characters")
    if len(raw.encode("utf-8")) > 72:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Password must not exceed 72 UTF-8 bytes")
    return raw


class SetupAccountRequest(BaseModel):
    username: str = Field(min_length=2, max_length=32, pattern=r"^[a-zA-Z0-9_-]+$")
    password: str = Field(min_length=12, max_length=128)
    setup_token: SecretStr = Field(default_factory=lambda:SecretStr(''),repr=False,max_length=128)


class CreateAdminRequest(BaseModel):
    username: str = Field(min_length=2, max_length=32, pattern=r"^[a-zA-Z0-9_-]+$")
    password: str = Field(min_length=12, max_length=128)


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=32)
    password: str = Field(min_length=1, max_length=128)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=12, max_length=128)


class ResetAdminPasswordRequest(BaseModel):
    new_password: str = Field(min_length=12, max_length=128)


def _client_ip(request: Request) -> str:
    peer_host = request.client.host if request.client else ""
    if peer_host in ("127.0.0.1", "::1"):
        fwd = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
        real_ip = (request.headers.get("x-real-ip") or "").strip()
        if fwd:
            return fwd
        if real_ip:
            return real_ip
    return peer_host


def _ensure_admins_list(cfg: HubConfig) -> None:
    if not cfg.auth.admins and cfg.auth.password_hash:
        cfg.auth.admins = [
            AdminUser(
                username=cfg.auth.username,
                password_hash=cfg.auth.password_hash,
                role="owner",
                created_at=datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
            )
        ]


# Only the API reads the session. A root-scoped cookie would also be sent to
# FileBrowser and owner-defined apps proxied on the same origin, handing them
# an owner (effectively root) session.
SESSION_COOKIE_PATH = "/api"
LEGACY_SESSION_COOKIE_PATH = "/"


def _write_session_cookie(response: Response, token: str, *, secure: bool) -> None:
    response.delete_cookie(key=SESSION_COOKIE, path=LEGACY_SESSION_COOKIE_PATH, secure=secure, httponly=True, samesite="lax")
    response.set_cookie(
        key=SESSION_COOKIE,
        value=token,
        max_age=SESSION_TTL_SEC,
        httponly=True,
        secure=secure,
        samesite="lax",
        path=SESSION_COOKIE_PATH,
    )


def _set_session_cookie(response: Response, username: str, password_hash: str = "", *, secure: bool = False) -> None:
    admin = find_admin(load_config(), username)
    token = create_session_token(username, password_hash=password_hash, session_version=admin.session_version if admin else 0)
    _write_session_cookie(response, token, secure=secure)


@router.get("/state")
def get_auth_state(request: Request, response: Response) -> dict:
    cfg = load_config()
    admins = get_all_admins(cfg)
    initialized = bool(admins)
    token = request.cookies.get(SESSION_COOKIE, "")
    user, ph = verify_session_token_claims(token) if initialized else (None, "")
    matched = find_admin(cfg, user or "") if user else None
    if matched and ((matched.session_version and not ph) or (ph and ph != password_fingerprint(matched.password_hash, matched.session_version))):
        matched = None
    authenticated = matched is not None
    if authenticated:
        # Move sessions issued before the cookie was scoped to /api. The token
        # and its signed expiry are unchanged; only the cookie path moves.
        _write_session_cookie(response, token, secure=cfg.modules.caddy_https)
    return {
        "initialized": initialized,
        "setup_token_required": not initialized and setup_pairing.required(),
        "authenticated": authenticated,
        "username": matched.username if matched else "",
        "role": matched.role if matched else "",
        "admins_count": len(admins),
        "wizard_completed": cfg.app.wizard_completed,
        "app_name": cfg.app.name,
        "default_language": cfg.app.language,
        "default_theme": cfg.app.theme,
        "default_accent": getattr(cfg.app, "accent", "blue"),
    }


@router.post("/setup", dependencies=[Depends(require_csrf)])
def setup_admin(body: SetupAccountRequest, request: Request, response: Response) -> dict:
    cfg = load_config()
    if get_all_admins(cfg):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Admin account is already initialized",
        )
    if setup_pairing.required():
        try:
            # Accept the code as typed from the installer output: grouped with
            # spaces or dashes, any letter case.
            valid=setup_pairing.verify_token(re.sub(r"[\s-]", "", body.setup_token.get_secret_value()).lower())
        except RuntimeError as error:
            raise HTTPException(status_code=503,detail=str(error)) from error
        if not valid:
            raise HTTPException(status_code=403,detail='Use the installation code shown in the local installer to create the first owner')
    uname = body.username.strip()
    if uname.lower() in _RESERVED_ADMIN_USERS:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Reserved system username cannot be used")
    clean_pw = _sanitize_password(body.password)
    now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    owner = AdminUser(
        username=uname,
        password_hash=hash_password(clean_pw),
        role="owner",
        created_at=now_str,
        last_login=now_str,
        last_ip=_client_ip(request),
    )
    cfg.auth.admins = [owner]
    sync_primary_auth(cfg)
    save_config(cfg)
    if setup_pairing.required():
        setup_pairing.consume_token()
    _set_session_cookie(response, uname, owner.password_hash, secure=cfg.modules.caddy_https)
    return {"ok": True, "username": uname, "wizard_completed": cfg.app.wizard_completed}


@router.post("/login", dependencies=[Depends(require_csrf)])
def login(body: LoginRequest, request: Request, response: Response) -> dict:
    cfg = load_config()
    if not get_all_admins(cfg):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Setup required")
    _ensure_admins_list(cfg)
    uname = body.username.strip()
    ip = _client_ip(request) or "unknown"
    now_ts = time.time()
    with _RATE_LOCK:
        recent = [ts for ts in _LOGIN_FAILS.get(ip, []) if (now_ts - ts) < 60.0]
        _LOGIN_FAILS[ip] = recent
        if len(recent) >= 10:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many failed login attempts. Please wait a minute.",
            )

    admin = next((a for a in cfg.auth.admins if a.username == uname), None)

    if not admin or not verify_password(body.password, admin.password_hash):
        dispatch_tg = False
        with _RATE_LOCK:
            _LOGIN_FAILS.setdefault(ip, []).append(now_ts)
            if (now_ts - _LAST_TG_FAIL_ALERT.get(ip, 0.0)) >= 120.0:
                _LAST_TG_FAIL_ALERT[ip] = now_ts
                dispatch_tg = True
        add_notification(
            cfg,
            category="security",
            severity="warn",
            code="auth_login_failed",
            title_en=f"Failed login attempt for '{uname or '?'}'",
            title_fa=f"تلاش ناموفق برای ورود با نام کاربری «{uname or '?'}»",
            detail_en=f"Source IP: {ip}",
            detail_fa=f"آدرس IP مبدا: {ip}",
            source="auth",
            dispatch_external=dispatch_tg,
        )
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")

    with _RATE_LOCK:
        _LOGIN_FAILS.pop(ip, None)

    admin.last_login = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    admin.last_ip = ip
    sync_primary_auth(cfg)
    # Failed storage recovery must not prevent an authenticated owner reaching
    # management. Login metadata is optional; credentials are not changed here.
    from ..services.storage_transaction import StorageRecoveryError
    try:
        save_config(cfg)
    except StorageRecoveryError:
        pass
    _set_session_cookie(response, admin.username, admin.password_hash, secure=cfg.modules.caddy_https)

    add_notification(
        cfg,
        category="security",
        severity="info",
        code="auth_login_ok",
        title_en=f"Admin login: {admin.username}",
        title_fa=f"ورود ادمین به داشبورد: {admin.username}",
        detail_en=f"IP: {ip or 'LAN'}",
        detail_fa=f"از آدرس: {ip or 'شبکه داخلی'}",
        source="auth",
        dispatch_external=False,
    )
    return {"ok": True, "username": admin.username, "wizard_completed": cfg.app.wizard_completed}


@router.post("/logout", dependencies=[Depends(require_csrf)])
def logout(request: Request, response: Response) -> dict:
    user, fingerprint = verify_session_token_claims(request.cookies.get(SESSION_COOKIE, ""))
    if user:
        for attempt in range(3):
            cfg = load_config()
            _ensure_admins_list(cfg)
            admin = find_admin(cfg, user)
            if not admin or fingerprint != password_fingerprint(admin.password_hash, admin.session_version):
                break
            admin.session_version += 1
            try:
                save_config(cfg)
                break
            except ConfigConflictError:
                if attempt == 2:
                    raise
    secure = load_config().modules.caddy_https
    for path in (SESSION_COOKIE_PATH, LEGACY_SESSION_COOKIE_PATH):
        response.delete_cookie(key=SESSION_COOKIE, path=path, secure=secure, httponly=True, samesite="lax")
    return {"ok": True}


@router.post("/password", dependencies=[Depends(require_csrf)])
def change_password(
    body: ChangePasswordRequest,
    response: Response,
    current_user: str = Depends(require_auth),
) -> dict:
    cfg = load_config()
    _ensure_admins_list(cfg)
    admin = next((a for a in cfg.auth.admins if a.username == current_user), None)
    if not admin or not verify_password(body.current_password, admin.password_hash):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Current password is incorrect")
    admin.password_hash = hash_password(_sanitize_password(body.new_password))
    sync_primary_auth(cfg)
    save_config(cfg)
    _set_session_cookie(response, admin.username, admin.password_hash, secure=cfg.modules.caddy_https)
    return {"ok": True}


@router.get("/admins")
def list_admins(current_user: str = Depends(require_auth)) -> dict:
    cfg = load_config()
    admins = get_all_admins(cfg)
    return {
        "current_user": current_user,
        "admins": [
            {
                "username": a.username,
                "role": a.role,
                "created_at": a.created_at,
                "last_login": a.last_login,
                "last_ip": a.last_ip,
                "is_current": a.username == current_user,
            }
            for a in admins
        ],
    }


@router.post("/admins", dependencies=[Depends(require_csrf), Depends(require_owner)])
def create_admin(body: CreateAdminRequest, current_user: str = Depends(require_owner)) -> dict:
    cfg = load_config()
    _ensure_admins_list(cfg)
    uname = body.username.strip()
    if uname.lower() in _RESERVED_ADMIN_USERS:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Reserved system username cannot be used")
    if any(a.username.lower() == uname.lower() for a in cfg.auth.admins):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Admin username already exists")
    clean_pw = _sanitize_password(body.password)
    now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cfg.auth.admins.append(
        AdminUser(
            username=uname,
            password_hash=hash_password(clean_pw),
            role="admin",
            created_at=now_str,
        )
    )
    save_config(cfg)
    add_notification(
        cfg,
        category="security",
        severity="info",
        code="admin_added",
        title_en=f"New Hub admin created: {uname}",
        title_fa=f"ادمین جدید در داشبورد ایجاد شد: {uname}",
        detail_en=f"Added by {current_user}",
        detail_fa=f"ایجاد شده توسط {current_user}",
        source="auth",
        dispatch_external=True,
    )
    return {"ok": True, "username": uname}


@router.put("/admins/{username}/password", dependencies=[Depends(require_csrf)])
def update_admin_password(
    username: str,
    body: ResetAdminPasswordRequest,
    response: Response,
    current_user: str = Depends(require_auth),
) -> dict:
    cfg = load_config()
    _ensure_admins_list(cfg)
    actor = next((a for a in cfg.auth.admins if a.username == current_user), None)
    target = next((a for a in cfg.auth.admins if a.username == username), None)
    if not target:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Admin not found")
    if target.role == "owner" and current_user != target.username:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only the primary owner can change the owner password")
    if actor and actor.role != "owner" and current_user != target.username:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only the primary owner can reset other admin passwords")
    target.password_hash = hash_password(_sanitize_password(body.new_password))
    sync_primary_auth(cfg)
    save_config(cfg)
    if current_user == target.username:
        _set_session_cookie(response, target.username, target.password_hash, secure=cfg.modules.caddy_https)
    add_notification(
        cfg,
        category="security",
        severity="info",
        code="admin_pw_reset",
        title_en=f"Password updated for admin '{username}'",
        title_fa=f"رمز عبور ادمین «{username}» تغییر یافت",
        detail_en=f"Updated by {current_user}",
        detail_fa=f"توسط {current_user}",
        source="auth",
        dispatch_external=False,
    )
    return {"ok": True}


@router.delete("/admins/{username}", dependencies=[Depends(require_csrf)])
def remove_admin(username: str, current_user: str = Depends(require_auth)) -> dict:
    cfg = load_config()
    _ensure_admins_list(cfg)
    if username == current_user:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot delete your own active session account")
    target = next((a for a in cfg.auth.admins if a.username == username), None)
    if not target:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Admin not found")
    if target.role == "owner":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot delete primary owner admin")
    actor = next((a for a in cfg.auth.admins if a.username == current_user), None)
    if actor and actor.role != "owner":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only the primary owner can remove other admins")
    if len(cfg.auth.admins) <= 1:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="At least one admin must remain")
    cfg.auth.admins = [a for a in cfg.auth.admins if a.username != username]
    sync_primary_auth(cfg)
    save_config(cfg)
    add_notification(
        cfg,
        category="security",
        severity="warn",
        code="admin_removed",
        title_en=f"Hub admin removed: {username}",
        title_fa=f"دسترسی ادمین حذف شد: {username}",
        detail_en=f"Removed by {current_user}",
        detail_fa=f"توسط {current_user}",
        source="auth",
        dispatch_external=True,
    )
    return {"ok": True}
