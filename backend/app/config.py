"""Typed YAML configuration management for Self-Host NAS."""

from __future__ import annotations

import os
import hashlib
from ipaddress import ip_network
import threading
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, PrivateAttr, field_validator
from .services import storage_transaction
from .services.storage_transaction import reconcile_runtime as reconcile_storage_runtime
from .services.atomic_file import replace_bytes

_CONFIG_LOCK = threading.Lock()
RESERVED_HOST_PORTS = {22, 80, 443, 445, 5432, 6379, 8090}


class ConfigConflictError(RuntimeError):
    """The configuration changed after this request read it."""


class AppMeta(BaseModel):
    name: str = "Self-Host NAS"
    language: Literal["en", "fa"] = "en"
    theme: Literal["system", "dark", "light"] = "system"
    accent: Literal["blue", "red", "emerald", "violet", "amber", "rose"] = "blue"
    wizard_completed: bool = False
    trusted_networks: list[str] = Field(
        default_factory=lambda: ["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10", "fc00::/7", "fe80::/10"],
        max_length=32,
    )

    @field_validator("trusted_networks")
    @classmethod
    def normalize_trusted_networks(cls, entries: list[str]) -> list[str]:
        networks = [ip_network(entry) for entry in entries]
        if any(network.prefixlen == 0 for network in networks):
            raise ValueError("Use explicit LAN or VPN subnets instead of a default route")
        return list(dict.fromkeys(map(str, networks)))


class AdminUser(BaseModel):
    username: str
    password_hash: str
    role: Literal["owner", "admin"] = "admin"
    session_version: int = Field(default=0, ge=0)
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


class ProtectedPath(BaseModel):
    id: str
    label: str
    path: str
    resolved_path: str
    filesystem_uuid: str
    filesystem_path: str
    device_id: int
    inode: int


class StorageConfig(BaseModel):
    live_path: str = "/mnt/disk1"
    pc_data_path: str = ""
    backup_path: str = "/mnt/storage2"
    archive_path: str = ""
    single_disk_mode: bool = False
    disk_warn_pct: int = 85
    temp_warn_c: int = 52
    custom_watch_dirs: list[CustomWatchDir] = Field(default_factory=list)
    protected_paths: list[ProtectedPath] = Field(default_factory=list)
    system_reserve_gb: int = Field(default=15, ge=5, le=200)
    minimum_free_gb: float = Field(default=1, ge=0.25, le=200)
    capacity_guard_enabled: bool = True
    live_filesystem_uuid: str = ""
    pc_data_filesystem_uuid: str = ""
    backup_filesystem_uuid: str = ""
    live_filesystem_path: str = ""
    pc_data_filesystem_path: str = ""
    backup_filesystem_path: str = ""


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
    retention_days: int = Field(default=30, ge=1, le=3650)
    db_dumps_keep: int = Field(default=15, ge=1, le=10000)
    sys_configs_keep: int = Field(default=7, ge=1, le=10000)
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
    _revision: str | None = PrivateAttr(default=None)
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
    with _CONFIG_LOCK:
        if not path.is_file():
            cfg = HubConfig()
            cfg._revision = ""
            return cfg
        contents = path.read_bytes()
    cfg = HubConfig.model_validate(yaml.safe_load(contents) or {})
    cfg._revision = hashlib.sha256(contents).hexdigest()
    return cfg


def save_config(cfg: HubConfig) -> None:
    path = get_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    dumped = yaml.safe_dump(cfg.model_dump(mode="json"), allow_unicode=True, sort_keys=False)
    contents = dumped.encode("utf-8")
    with _CONFIG_LOCK:
        storage_transaction.require_settled()
        current = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else ""
        if cfg._revision is not None and current != cfg._revision:
            raise ConfigConflictError("Settings changed in another request. Refresh and try again.")
        replace_bytes(path, contents)
        cfg._revision = hashlib.sha256(contents).hexdigest()


def save_storage_config(cfg: HubConfig, files: dict) -> None:
    """Publish role settings, Samba and startup guards as one recoverable change."""
    from .operations import current_operation
    operation=current_operation()
    if operation is None or operation.kind!='storage':
        raise storage_transaction.StorageRecoveryError('Storage configuration requires the NAS storage-operation lock')
    save_managed_config(cfg,files)


def save_managed_config(cfg: HubConfig, files: dict, *, apply=None, rollback=None) -> None:
    from .operations import current_operation
    operation=current_operation()
    if operation is None or operation.kind not in ('storage','setup','settings','shares','backup_schedule'):
        raise storage_transaction.StorageRecoveryError('Managed configuration requires a journaled administrative operation')
    path = get_config_path()
    contents = yaml.safe_dump(cfg.model_dump(mode='json'), allow_unicode=True, sort_keys=False).encode('utf-8')
    with _CONFIG_LOCK:
        before = path.read_bytes() if path.is_file() else None
        revision = hashlib.sha256(before).hexdigest() if before is not None else ''
        if cfg._revision is not None and revision != cfg._revision:
            raise ConfigConflictError('Settings changed in another request. Refresh and try again.')
        if path in files:
            raise ValueError('Duplicate storage configuration destination')
        storage_transaction.publish({**files, path: (before, contents, 0o600)}, operation.id,apply=apply,rollback=rollback)
        cfg._revision = hashlib.sha256(contents).hexdigest()


def recover_storage_config() -> None:
    """Startup recovery; an orphaned child retaining the operation lock wins."""
    from .operations import _HostLock
    record = storage_transaction.read()
    if record and record['phase'] == 'prepared':
        lock = _HostLock()
        try:
            with _CONFIG_LOCK:
                storage_transaction.recover(reconcile=reconcile_storage_runtime)
        finally:
            lock.close()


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
