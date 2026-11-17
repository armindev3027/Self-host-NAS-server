"""Settings, modular toggles, custom watch dirs, and custom app registry routes."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from ..config import CustomApp, CustomWatchDir, SambaShareDef, load_config, save_config
from ..deps import require_auth, require_csrf
from ..services.stack_generator import ensure_mount_guards, write_and_reload_caddy

router = APIRouter(prefix="/api/settings", tags=["settings"], dependencies=[Depends(require_auth)])


class SettingsUpdateRequest(BaseModel):
    app_name: str = Field(min_length=1, max_length=48)
    language: Literal["en", "fa"]
    theme: Literal["system", "dark", "light"]
    immich_enabled: bool
    immich_port: int = Field(ge=1, le=65535)
    filebrowser_enabled: bool
    filebrowser_base_path: str = "/files"
    filebrowser_port: int = Field(ge=1, le=65535)
    filebrowser_webdav_source: str = "CloudData"
    samba_enabled: bool
    samba_shares: list[SambaShareDef] = Field(default_factory=list)
    mirror_enabled: bool
    mirror_include_pc_data: bool = False
    custom_watch_dirs: list[CustomWatchDir] = Field(default_factory=list)
    custom_apps: list[CustomApp] = Field(default_factory=list)


@router.get("/config")
def get_settings() -> dict:
    cfg = load_config()
    return cfg.model_dump(exclude={"auth"})


@router.put("/config", dependencies=[Depends(require_csrf)])
def update_settings(body: SettingsUpdateRequest) -> dict:
    cfg = load_config()
    cfg.app.name = body.app_name.strip()
    cfg.app.language = body.language
    cfg.app.theme = body.theme

    cfg.modules.immich.enabled = body.immich_enabled
    cfg.modules.immich.port = body.immich_port

    cfg.modules.filebrowser.enabled = body.filebrowser_enabled
    cfg.modules.filebrowser.base_path = body.filebrowser_base_path.strip() or "/files"
    cfg.modules.filebrowser.backend_port = body.filebrowser_port
    cfg.modules.filebrowser.webdav_source = body.filebrowser_webdav_source.strip() or "CloudData"

    cfg.modules.samba.enabled = body.samba_enabled
    cfg.modules.samba.shares = body.samba_shares

    cfg.modules.mirror_backup.enabled = body.mirror_enabled
    cfg.modules.mirror_backup.include_pc_data = body.mirror_include_pc_data

    cfg.storage.custom_watch_dirs = body.custom_watch_dirs
    cfg.custom_apps = body.custom_apps

    save_config(cfg)
    _, caddy_msg = write_and_reload_caddy(cfg)
    ensure_mount_guards(cfg)
    return {"ok": True, "caddy": caddy_msg}


@router.post("/reset-wizard", dependencies=[Depends(require_csrf)])
def reset_wizard() -> dict:
    cfg = load_config()
    cfg.app.wizard_completed = False
    save_config(cfg)
    return {"ok": True}
