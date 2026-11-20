"""Typed YAML configuration management for Self-Host NAS."""

from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field

_CONFIG_LOCK = threading.Lock()


class AppMeta(BaseModel):
    name: str = "Self-Host NAS"
    language: Literal["en", "fa"] = "en"
    theme: Literal["system", "dark", "light"] = "system"
    accent: Literal["blue", "red", "emerald", "violet", "amber", "rose"] = "blue"
    wizard_completed: bool = False


class AdminUser(BaseModel):
    username: str
    password_hash: str
    role: Literal["owner", "admin"] = "admin"
    created_at: str = ""
    last_login: str = ""
    last_ip: str = ""


class AuthConfig(BaseModel):
    username: str = "admin"
    password_hash: str = ""
    admins: list[AdminUser] = Field(default_factory=list)


class CustomWatchDir(BaseModel):
    name: str
    path: str
    backup_to_mirror: bool = False


class StorageConfig(BaseModel):
    live_path: str = "/mnt/disk1"
    pc_data_path: str = ""
    backup_path: str = "/mnt/storage2"
    archive_path: str = ""
    single_disk_mode: bool = False
    disk_warn_pct: int = 85
    temp_warn_c: int = 52
    custom_watch_dirs: list[CustomWatchDir] = Field(default_factory=list)


class ImmichModule(BaseModel):
    enabled: bool = True
    url: str = ""
    port: int = 2283
    upload_subpath: str = "immich/upload"
    ml_enabled: bool = True
    memory_limit_mb: int = 0
    managed_by_hub: bool = False
    postgres_container: str = "immich-postgres"
    server_container: str = "immich-server"
    containers: list[str] = Field(
        default_factory=lambda: [
            "immich-server",
            "immich-machine-learning",
            "immich-postgres",
            "immich-redis",
        ]
    )


class FileBrowserModule(BaseModel):
    enabled: bool = True
    base_path: str = "/files"
    backend_port: int = 8082
    container: str = "filebrowser"
    webdav_source: str = "CloudData"
    managed_by_hub: bool = False
    hide_system_dirs: bool = True


class SambaShareDef(BaseModel):
    name: str
    path: str
    description: str = ""


class SambaModule(BaseModel):
    enabled: bool = True
    shares: list[SambaShareDef] = Field(default_factory=list)


class MirrorBackupModule(BaseModel):
    enabled: bool = True
    include_pc_data: bool = False
    schedule_mode: Literal["5x", "1x"] = "5x"
    schedule_times: list[str] = Field(
        default_factory=lambda: ["02:00", "07:00", "12:00", "17:00", "22:00"]
    )
    single_time: str = "02:00"
    retention_days: int = 30
    db_dumps_keep: int = 15
    sys_configs_keep: int = 7
    backup_root: str = "/mnt/storage2/Server_Backups"
    log_file: str = "/var/log/nas-mirror.log"
    timer_unit: str = "nas-mirror.timer"
    service_unit: str = "nas-mirror.service"


class NotificationsConfig(BaseModel):
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    telegram_bot_enabled: bool = False
    telegram_proxy_url: str = ""
    webhook_url: str = ""
    notify_on_backup_fail: bool = True
    notify_on_backup_success: bool = False
    notify_on_health_warn: bool = True
    notify_on_security: bool = True
    daily_summary_enabled: bool = False
    daily_summary_time: str = "22:30"


class ModulesConfig(BaseModel):
    immich: ImmichModule = Field(default_factory=ImmichModule)
    filebrowser: FileBrowserModule = Field(default_factory=FileBrowserModule)
    samba: SambaModule = Field(default_factory=SambaModule)
    mirror_backup: MirrorBackupModule = Field(default_factory=MirrorBackupModule)
    caddy_https: bool = False


class CustomApp(BaseModel):
    name: str
    url: str
    description: str = ""
    icon: str = "link"
    proxy_path: str = ""


class HubConfig(BaseModel):
    app: AppMeta = Field(default_factory=AppMeta)
    auth: AuthConfig = Field(default_factory=AuthConfig)
    storage: StorageConfig = Field(default_factory=StorageConfig)
    modules: ModulesConfig = Field(default_factory=ModulesConfig)
    notifications: NotificationsConfig = Field(default_factory=NotificationsConfig)
    system_units: list[str] = Field(
        default_factory=lambda: ["docker.service", "smbd.service", "nmbd.service"]
    )
    custom_apps: list[CustomApp] = Field(default_factory=list)


def get_config_path() -> Path:
    return Path(os.environ.get("SELFHOST_NAS_CONFIG", "/etc/selfhost-nas/config.yaml"))


def load_config() -> HubConfig:
    path = get_config_path()
    if not path.is_file():
        return HubConfig()
    with _CONFIG_LOCK:
        with path.open("r", encoding="utf-8") as fh:
            raw = yaml.safe_load(fh) or {}
    return HubConfig.model_validate(raw)


def save_config(cfg: HubConfig) -> None:
    path = get_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(".yaml.tmp")
    dumped = yaml.safe_dump(cfg.model_dump(mode="json"), allow_unicode=True, sort_keys=False)
    with _CONFIG_LOCK:
        with tmp_path.open("w", encoding="utf-8") as fh:
            fh.write(dumped)
        os.replace(tmp_path, path)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass


def get_all_admins(cfg: HubConfig) -> list[AdminUser]:
    """Return configured Hub admin accounts, synthesizing primary legacy auth if needed."""
    if cfg.auth.admins:
        return list(cfg.auth.admins)
    if cfg.auth.password_hash:
        return [AdminUser(username=cfg.auth.username, password_hash=cfg.auth.password_hash, role="owner")]
    return []


def find_admin(cfg: HubConfig, username: str) -> AdminUser | None:
    """Lookup an admin account by exact trimmed username."""
    clean = username.strip()
    if not clean:
        return None
    for admin in get_all_admins(cfg):
        if admin.username == clean:
            return admin
    return None


def sync_primary_auth(cfg: HubConfig) -> None:
    """Keep legacy single auth.username / auth.password_hash synced with the owner admin."""
    admins = cfg.auth.admins
    if not admins:
        return
    owner = next((a for a in admins if a.role == "owner"), admins[0])
    cfg.auth.username = owner.username
    cfg.auth.password_hash = owner.password_hash
