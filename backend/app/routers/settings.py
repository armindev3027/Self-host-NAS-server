"""Settings, modular toggles, custom watch dirs, and custom app registry routes."""

from __future__ import annotations

import os
import re
from ipaddress import ip_address, ip_network
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from ..config import RESERVED_HOST_PORTS, AppMeta, CustomApp, CustomWatchDir, HubConfig, NotificationsConfig, SambaShareDef, find_admin, load_config, save_config
from ..deps import require_auth, require_csrf, require_owner
from ..operations import serialized
from ..services.protected_storage import validate_managed_scopes, verify_pool_identities
from ..services.notification_center import add_notification
from ..services.notifications import send_alert_notification
from ..services.config_publication import publish_configuration
from ..services.hardware_profiler import docker_deployment_ready
from ..services.stack_orchestrator import inspect_stack_ownership, trigger_reconcile_stacks
from ..services.stack_generator import https_hostname
from .auth import _client_ip

router = APIRouter(prefix="/api/settings", tags=["settings"], dependencies=[Depends(require_auth)])

_PERSIAN_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_UNSAFE_CTRL_RE = re.compile(r"[\r\n\x00]")


class SettingsUpdateRequest(BaseModel):
    app_name: str = Field(min_length=1, max_length=48)
    language: Literal["en", "fa"]
    theme: Literal["system", "dark", "light"]
    accent: Literal["blue", "red", "emerald", "violet", "amber", "rose"] = "blue"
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
    trusted_networks: list[str] | None = Field(default=None, max_length=32)
    disk_warn_pct: int = Field(default=85, ge=50, le=98)
    temp_warn_c: int = Field(default=52, ge=40, le=75)
    notifications: NotificationsConfig | None = None
    custom_watch_dirs: list[CustomWatchDir] = Field(default_factory=list)
    custom_apps: list[CustomApp] = Field(default_factory=list)
    reconcile_stacks: bool = False


@router.get("/config")
def get_settings(user: str = Depends(require_auth)) -> dict:
    cfg = load_config()
    result = cfg.model_dump(exclude={"auth"})
    admin = find_admin(cfg, user)
    if not admin or admin.role != "owner":
        for field in ("telegram_bot_token", "telegram_chat_id", "telegram_proxy_url", "webhook_url"):
            result["notifications"][field] = ""
    return result


def _docker_app_availability(cfg: HubConfig) -> dict[str, bool]:
    if docker_deployment_ready():
        return {"immich": True, "filebrowser": True}
    ownership = inspect_stack_ownership(cfg)
    return {name: ownership.get(name) == "adopted_external" for name in ("immich", "filebrowser")}


@router.get("/docker-app-availability", dependencies=[Depends(require_owner)])
def docker_app_availability() -> dict[str, bool]:
    return _docker_app_availability(load_config())


@router.put("/config", dependencies=[Depends(require_csrf), Depends(require_owner)])
@serialized("settings")
def update_settings(body: SettingsUpdateRequest, request: Request) -> dict:
    cfg = load_config()
    previous=cfg.model_copy(deep=True)
    clean_app_name = _UNSAFE_CTRL_RE.sub(" ", body.app_name).strip()
    if not clean_app_name:
        raise HTTPException(status_code=400, detail="Hub display name is required")
    if body.immich_port in RESERVED_HOST_PORTS or body.filebrowser_port in RESERVED_HOST_PORTS:
        raise HTTPException(status_code=400, detail="Ports 22, 80, 443, 445, 5432, 6379, and 8090 are reserved by host services")
    if body.immich_port == body.filebrowser_port:
        raise HTTPException(status_code=400, detail="Immich port and FileBrowser port must differ")
    if body.caddy_https:
        try:
            https_hostname()
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    if body.trusted_networks is not None and body.trusted_networks != cfg.app.trusted_networks:
        try:
            networks = AppMeta.normalize_trusted_networks(body.trusted_networks)
            client = ip_address(_client_ip(request))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="Use valid CIDR networks and connect directly through the management proxy") from exc
        if not client.is_loopback and not any(client in ip_network(network) for network in networks):
            raise HTTPException(status_code=400, detail="The proposed networks do not include this connection. Reconnect from a network you intend to allow before applying changes.")
        cfg.app.trusted_networks = networks

    clean_watches: list[CustomWatchDir] = []
    watch_slugs: set[str] = set()
    for w in body.custom_watch_dirs:
        w_name = _UNSAFE_CTRL_RE.sub(" ", w.name).strip()
        w_path = _UNSAFE_CTRL_RE.sub("", w.path).strip()
        if not w_name or not w_path:
            continue
        slug = re.sub(r"[^A-Za-z0-9_-]", "_", w_name)[:32] or "custom"
        if slug.casefold() in watch_slugs:
            raise HTTPException(status_code=400, detail="Watched folder names must have distinct backup identifiers; use distinct Latin letters or digits in their names")
        watch_slugs.add(slug.casefold())
        if ".." in w_path.replace("\\", "/").split("/") or not w_path.startswith(("/mnt/", "/srv/", "/media/", "/data/")):
            raise HTTPException(status_code=400, detail=f"Watched folder path must be under /mnt/, /srv/, /media/, or /data/: {w_path}")
        clean_watches.append(CustomWatchDir(name=w_name, path=w_path, backup_to_mirror=w.backup_to_mirror))

    clean_apps: list[CustomApp] = []
    for a in body.custom_apps:
        a_name = _UNSAFE_CTRL_RE.sub(" ", a.name).strip()
        a_url = _UNSAFE_CTRL_RE.sub("", a.url).strip()
        a_desc = _UNSAFE_CTRL_RE.sub(" ", a.description).strip()
        if not a_name or not a_url:
            continue
        if not a_url.startswith(("http://", "https://", "/")) or any(ch.isspace() for ch in a_url):
            raise HTTPException(status_code=400, detail=f"Invalid shortcut URL: {a_url}")
        clean_apps.append(CustomApp(name=a_name, url=a_url, description=a_desc, icon=a.icon, proxy_path=a.proxy_path))

    cfg.app.name = clean_app_name
    cfg.app.language = body.language
    cfg.app.theme = body.theme
    cfg.app.accent = body.accent

    cfg.modules.immich.enabled = body.immich_enabled
    cfg.modules.immich.port = body.immich_port
    cfg.modules.immich.ml_enabled = body.immich_ml_enabled
    cfg.modules.immich.memory_limit_mb = body.immich_memory_limit_mb

    cfg.modules.filebrowser.enabled = body.filebrowser_enabled
    fb_base = "/" + _UNSAFE_CTRL_RE.sub("", body.filebrowser_base_path).strip().lstrip("/")
    if any(ch.isspace() for ch in fb_base) or ".." in fb_base:
        raise HTTPException(status_code=400, detail="Invalid FileBrowser base path")
    cfg.modules.filebrowser.base_path = fb_base if fb_base != "/" else "/files"
    cfg.modules.filebrowser.backend_port = body.filebrowser_port
    cfg.modules.filebrowser.webdav_source = _UNSAFE_CTRL_RE.sub("", body.filebrowser_webdav_source).strip() or "CloudData"
    cfg.modules.filebrowser.hide_system_dirs = body.filebrowser_hide_system_dirs

    cfg.modules.samba.enabled = body.samba_enabled
    cfg.modules.samba.shares = body.samba_shares

    cfg.modules.mirror_backup.enabled = body.mirror_enabled
    cfg.modules.mirror_backup.include_pc_data = body.mirror_include_pc_data
    cfg.modules.caddy_https = body.caddy_https

    cfg.storage.disk_warn_pct = body.disk_warn_pct
    cfg.storage.temp_warn_c = body.temp_warn_c
    cfg.storage.custom_watch_dirs = clean_watches
    cfg.custom_apps = clean_apps
    if body.notifications is not None:
        n = body.notifications.model_copy()
        n.telegram_bot_token = _UNSAFE_CTRL_RE.sub("", n.telegram_bot_token).strip()
        n.telegram_chat_id = _UNSAFE_CTRL_RE.sub("", n.telegram_chat_id).strip().translate(_PERSIAN_DIGITS)
        n.telegram_proxy_url = _UNSAFE_CTRL_RE.sub("", n.telegram_proxy_url).strip()
        if n.telegram_proxy_url and not n.telegram_proxy_url.startswith(("http://", "https://", "socks5://", "socks5h://")):
            raise HTTPException(status_code=400, detail="Telegram proxy must start with http://, https://, or socks5://")
        n.webhook_url = _UNSAFE_CTRL_RE.sub("", n.webhook_url).strip()
        if n.webhook_url and not n.webhook_url.startswith(("http://", "https://")):
            raise HTTPException(status_code=400, detail="Webhook URL must start with http:// or https://")
        t_clean = _UNSAFE_CTRL_RE.sub("", n.daily_summary_time).strip().translate(_PERSIAN_DIGITS)
        if not re.match(r"^([01]\d|2[0-3]):[0-5]\d$", t_clean):
            raise HTTPException(status_code=400, detail="Daily digest time must be HH:MM (00:00–23:59)")
        n.daily_summary_time = t_clean
        cfg.notifications = n

    enabling_immich = cfg.modules.immich.enabled and not previous.modules.immich.enabled
    enabling_filebrowser = cfg.modules.filebrowser.enabled and not previous.modules.filebrowser.enabled
    if enabling_immich or enabling_filebrowser:
        available = _docker_app_availability(previous)
        if (enabling_immich and not available["immich"]) or (enabling_filebrowser and not available["filebrowser"]):
            raise HTTPException(
                status_code=409,
                detail=(
                    "برای فعال‌سازی برنامه، Docker Engine و افزونهٔ Compose نسخهٔ ۲ یا جدیدتر را آماده کنید و وضعیت را دوباره بررسی کنید."
                    if body.language == "fa" else
                    "Docker Engine and Compose v2 or newer must be ready before enabling the app. Check Docker again after preparing them."
                ),
            )

    validate_managed_scopes(cfg)
    caddy_msg=publish_configuration(cfg,previous)
    caddy_ok=True
    deploy_queued = False
    if body.reconcile_stacks and not os.environ.get("SELFHOST_NAS_SKIP_BG_DEPLOY"):
        deploy_queued, _ = trigger_reconcile_stacks(cfg, force_hub_manage=False)
    return {"ok": True, "caddy": caddy_msg, "caddy_applied": caddy_ok, "deploy_queued": deploy_queued}


@router.post("/test-notification", dependencies=[Depends(require_csrf), Depends(require_owner)])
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


@router.post("/reset-wizard", dependencies=[Depends(require_csrf), Depends(require_owner)])
@serialized("settings")
def reset_wizard() -> dict:
    cfg = load_config()
    verify_pool_identities(cfg)
    cfg.app.wizard_completed = False
    save_config(cfg)
    return {"ok": True}
