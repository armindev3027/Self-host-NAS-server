"""Settings, modular toggles, custom watch dirs, and custom app registry routes."""

from __future__ import annotations

import os
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..config import CustomApp, CustomWatchDir, NotificationsConfig, SambaShareDef, load_config, save_config
from ..deps import require_auth, require_csrf
from ..services.notification_center import add_notification
from ..services.notifications import send_alert_notification
from ..services.stack_generator import ensure_mount_guards, write_and_reload_caddy
from ..services.stack_orchestrator import trigger_reconcile_stacks

router = APIRouter(prefix="/api/settings", tags=["settings"], dependencies=[Depends(require_auth)])


class SettingsUpdateRequest(BaseModel):
    app_name: str = Field(min_length=1, max_length=48)
    language: Literal["en", "fa"]
    theme: Literal["system", "dark", "light"]
    immich_enabled: bool
    immich_port: int = Field(ge=1, le=65535)
    immich_ml_enabled: bool = True
    immich_memory_limit_mb: int = Field(default=0, ge=0, le=65536)
    filebrowser_enabled: bool
    filebrowser_base_path: str = "/files"
    filebrowser_port: int = Field(ge=1, le=65535)
    filebrowser_webdav_source: str = "CloudData"
    filebrowser_hide_system_dirs: bool = True
    samba_enabled: bool
    samba_shares: list[SambaShareDef] = Field(default_factory=list)
    mirror_enabled: bool
    mirror_include_pc_data: bool = False
    caddy_https: bool = False
    disk_warn_pct: int = Field(default=85, ge=50, le=98)
    temp_warn_c: int = Field(default=52, ge=40, le=75)
    notifications: NotificationsConfig | None = None
    custom_watch_dirs: list[CustomWatchDir] = Field(default_factory=list)
    custom_apps: list[CustomApp] = Field(default_factory=list)
    reconcile_stacks: bool = False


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
    cfg.modules.immich.ml_enabled = body.immich_ml_enabled
    cfg.modules.immich.memory_limit_mb = body.immich_memory_limit_mb

    cfg.modules.filebrowser.enabled = body.filebrowser_enabled
    cfg.modules.filebrowser.base_path = body.filebrowser_base_path.strip() or "/files"
    cfg.modules.filebrowser.backend_port = body.filebrowser_port
    cfg.modules.filebrowser.webdav_source = body.filebrowser_webdav_source.strip() or "CloudData"
    cfg.modules.filebrowser.hide_system_dirs = body.filebrowser_hide_system_dirs

    cfg.modules.samba.enabled = body.samba_enabled
    cfg.modules.samba.shares = body.samba_shares

    cfg.modules.mirror_backup.enabled = body.mirror_enabled
    cfg.modules.mirror_backup.include_pc_data = body.mirror_include_pc_data
    cfg.modules.caddy_https = body.caddy_https

    cfg.storage.disk_warn_pct = body.disk_warn_pct
    cfg.storage.temp_warn_c = body.temp_warn_c
    cfg.storage.custom_watch_dirs = body.custom_watch_dirs
    cfg.custom_apps = body.custom_apps
    if body.notifications is not None:
        cfg.notifications = body.notifications

    save_config(cfg)
    _, caddy_msg = write_and_reload_caddy(cfg)
    ensure_mount_guards(cfg)
    deploy_queued = False
    if body.reconcile_stacks and not os.environ.get("SELFHOST_NAS_SKIP_BG_DEPLOY"):
        deploy_queued, _ = trigger_reconcile_stacks(cfg, force_hub_manage=False)
    return {"ok": True, "caddy": caddy_msg, "deploy_queued": deploy_queued}


@router.post("/test-notification", dependencies=[Depends(require_csrf)])
def test_notification() -> dict:
    cfg = load_config()
    fa = cfg.app.language == "fa"
    title = "تست اعلان سرور" if fa else "Test Notification"
    msg_body = (
        "اتصال مرکز اعلان‌ها و ربات تلگرام به درستی برقرار است."
        if fa
        else "Alerts and bot delivery are working cleanly from Self-Host NAS Hub."
    )
    ok, msg = send_alert_notification(cfg, title, msg_body)
    add_notification(
        cfg,
        category="services",
        severity="info" if ok else "warn",
        code="notif_test",
        title_en="Test Notification",
        title_fa="ارسال اعلان آزمایشی",
        detail_en=msg,
        detail_fa=msg,
        source="settings",
        dispatch_external=False,
    )
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"ok": True, "message": msg}


@router.post("/reset-wizard", dependencies=[Depends(require_csrf)])
def reset_wizard() -> dict:
    cfg = load_config()
    cfg.app.wizard_completed = False
    save_config(cfg)
    return {"ok": True}
