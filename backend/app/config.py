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
    wizard_completed: bool = False


class AuthConfig(BaseModel):
    username: str = "admin"
    password_hash: str = ""


class CustomWatchDir(BaseModel):
    name: str
    path: str


class StorageConfig(BaseModel):
    live_path: str = "/mnt/disk1"
    pc_data_path: str = ""
    backup_path: str = "/mnt/storage2"
    archive_path: str = ""
    custom_watch_dirs: list[CustomWatchDir] = Field(default_factory=list)


class ImmichModule(BaseModel):
    enabled: bool = True
    url: str = ""
    port: int = 2283
    upload_subpath: str = "immich/upload"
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


class ModulesConfig(BaseModel):
    immich: ImmichModule = Field(default_factory=ImmichModule)
    filebrowser: FileBrowserModule = Field(default_factory=FileBrowserModule)
    samba: SambaModule = Field(default_factory=SambaModule)
    mirror_backup: MirrorBackupModule = Field(default_factory=MirrorBackupModule)


class CustomApp(BaseModel):
    name: str
    url: str
    description: str = ""
    icon: str = "link"


class HubConfig(BaseModel):
    app: AppMeta = Field(default_factory=AppMeta)
    auth: AuthConfig = Field(default_factory=AuthConfig)
    storage: StorageConfig = Field(default_factory=StorageConfig)
    modules: ModulesConfig = Field(default_factory=ModulesConfig)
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
