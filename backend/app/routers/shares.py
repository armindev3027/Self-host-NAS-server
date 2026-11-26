"""Samba LAN shares, user ACL management, and WebDAV overview routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from ..config import load_config
from ..deps import require_auth, require_csrf, require_owner
from ..operations import serialized
from ..services.filebrowser_sync import remove_filebrowser_user, sync_filebrowser_user, owner_sync_allowed
from ..services.samba_manager import (
    create_samba_user,
    delete_samba_share,
    delete_samba_user,
    update_samba_password,
    update_samba_user_access,
    upsert_samba_share,
)
from ..services.samba_service import get_shares_overview

router = APIRouter(prefix="/api/shares", tags=["shares"], dependencies=[Depends(require_auth)])


class UpsertShareRequest(BaseModel):
    name: str
    path: str
    comment: str = ""
    valid_users: list[str] = Field(default_factory=list)
    read_only: bool = False
    guest_ok: bool = False
    create_dir: bool = True


class CreateUserRequest(BaseModel):
    username: str
    password: str
    create_private_share: bool = False
    share_names: list[str] = Field(default_factory=list)
    sync_filebrowser: bool = False
    confirmed_reset_filebrowser_2fa: bool = False


class UpdatePasswordRequest(BaseModel):
    new_password: str
    sync_filebrowser: bool = False
    confirmed_reset_filebrowser_2fa: bool = False


class UpdateUserAccessRequest(BaseModel):
    share_names: list[str] = Field(default_factory=list)


@router.get("/overview")
def shares_overview(request: Request) -> dict:
    cfg = load_config()
    return get_shares_overview(cfg, request.headers.get("host", ""))


@router.post("/share", dependencies=[Depends(require_csrf), Depends(require_owner)])
@serialized("shares")
def save_share(body: UpsertShareRequest) -> dict:
    cfg = load_config()
    ok, msg = upsert_samba_share(
        cfg=cfg,
        name=body.name,
        path_str=body.path,
        comment=body.comment,
        valid_users=body.valid_users,
        read_only=body.read_only,
        guest_ok=body.guest_ok,
        create_dir=body.create_dir,
    )
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"ok": True, "message": msg}


@router.delete("/share/{share_name}", dependencies=[Depends(require_csrf), Depends(require_owner)])
@serialized("shares")
def remove_share(share_name: str) -> dict:
    cfg = load_config()
    ok, msg = delete_samba_share(cfg, share_name)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"ok": True, "message": msg}


@router.post("/users", dependencies=[Depends(require_csrf), Depends(require_owner)])
@serialized("shares")
def add_user(body: CreateUserRequest) -> dict:
    cfg = load_config()
    if body.sync_filebrowser and cfg.modules.filebrowser.enabled and not owner_sync_allowed(cfg,body.username.strip()):
        raise HTTPException(status_code=400,detail='Create this independent web account and select its folders in FileBrowser Settings. No LAN account was changed')
    if body.sync_filebrowser and cfg.modules.filebrowser.enabled and not body.confirmed_reset_filebrowser_2fa:
        raise HTTPException(status_code=400,detail='Owner web recovery resets FileBrowser two-factor authentication and needs explicit confirmation. No LAN account was changed')
    ok, msg = create_samba_user(
        cfg=cfg,
        username=body.username,
        password=body.password,
        create_private_share=body.create_private_share,
        share_names=body.share_names,
    )
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    fb_note = ""
    if body.sync_filebrowser and cfg.modules.filebrowser.enabled:
        fb_ok, fb_note = sync_filebrowser_user(cfg, body.username.strip(), body.password, confirmed_reset_2fa=body.confirmed_reset_filebrowser_2fa)
        if not fb_ok:
            raise HTTPException(status_code=503,detail='LAN account created, but FileBrowser account synchronization was not confirmed: '+fb_note)
    return {"ok": True, "message": f"{msg} · {fb_note}" if fb_note else msg}


@router.put("/users/{username}/password", dependencies=[Depends(require_csrf), Depends(require_owner)])
@serialized("shares")
def set_user_password(username: str, body: UpdatePasswordRequest) -> dict:
    cfg = load_config()
    if body.sync_filebrowser and cfg.modules.filebrowser.enabled and not owner_sync_allowed(cfg,username.strip()):
        raise HTTPException(status_code=400,detail='Change this independent web password in FileBrowser Settings. No LAN password was changed')
    if body.sync_filebrowser and cfg.modules.filebrowser.enabled and not body.confirmed_reset_filebrowser_2fa:
        raise HTTPException(status_code=400,detail='Owner web recovery resets FileBrowser two-factor authentication and needs explicit confirmation. No LAN password was changed')
    ok, msg = update_samba_password(username, body.new_password)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    fb_note = ""
    if body.sync_filebrowser:
        cfg = load_config()
        if cfg.modules.filebrowser.enabled:
            fb_ok, fb_note = sync_filebrowser_user(cfg, username.strip(), body.new_password, confirmed_reset_2fa=body.confirmed_reset_filebrowser_2fa)
            if not fb_ok:
                raise HTTPException(status_code=503,detail='LAN password changed, but FileBrowser password synchronization was not confirmed: '+fb_note)
    return {"ok": True, "message": f"{msg} · {fb_note}" if fb_note else msg}


@router.put("/users/{username}/access", dependencies=[Depends(require_csrf), Depends(require_owner)])
@serialized("shares")
def set_user_access(username: str, body: UpdateUserAccessRequest) -> dict:
    cfg = load_config()
    ok, msg = update_samba_user_access(cfg, username, body.share_names)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"ok": True, "message": msg}


@router.delete("/users/{username}", dependencies=[Depends(require_csrf), Depends(require_owner)])
@serialized("shares")
def remove_user(username: str, remove_filebrowser: bool = True) -> dict:
    cfg = load_config()
    ok, msg = delete_samba_user(cfg, username)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    fb_note = ""
    if remove_filebrowser and cfg.modules.filebrowser.enabled:
        fb_ok, fb_note = remove_filebrowser_user(cfg, username.strip())
        if not fb_ok:
            raise HTTPException(status_code=503,detail='LAN access removed, but FileBrowser access removal was not confirmed. Review that application before treating the account as revoked: '+fb_note)
    return {"ok": True, "message": f"{msg} · {fb_note}" if fb_note else msg}
