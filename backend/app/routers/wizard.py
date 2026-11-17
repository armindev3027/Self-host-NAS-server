"""Guided first-run NAS Setup Wizard API routes."""

from __future__ import annotations

import os
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from ..config import SambaShareDef, load_config, save_config
from ..deps import require_auth, require_csrf
from ..services.disk_service import check_backup_isolation, list_candidate_mounts
from ..services.docker_service import list_containers
from ..services.stack_generator import ensure_mount_guards, write_and_reload_caddy
from ..services.storage_preflight import analyze_storage_preflight

router = APIRouter(prefix="/api/wizard", tags=["wizard"], dependencies=[Depends(require_auth)])


class ValidateStorageRequest(BaseModel):
    live_path: str
    pc_data_path: str = ""
    backup_path: str = ""


class WizardApplyRequest(BaseModel):
    app_name: str = Field(default="Self-Host NAS", min_length=1, max_length=48)
    language: Literal["en", "fa"] = "en"
    theme: Literal["system", "dark", "light"] = "dark"
    live_path: str
    pc_data_path: str = ""
    backup_path: str = ""
    archive_path: str = ""
    enable_immich: bool = True
    immich_port: int = 2283
    enable_filebrowser: bool = True
    filebrowser_port: int = 8082
    enable_samba: bool = True
    enable_mirror_backup: bool = True
    include_pc_data_in_backup: bool = False
    schedule_mode: Literal["5x", "1x"] = "5x"
    single_time: str = "02:00"


@router.get("/state")
def get_wizard_state() -> dict:
    cfg = load_config()
    mounts = list_candidate_mounts()
    containers = [c["name"] for c in list_containers(cfg)]
    preflight = analyze_storage_preflight(cfg)
    return {
        "config": cfg.model_dump(exclude={"auth"}),
        "candidate_mounts": mounts,
        "detected_containers": containers,
        "isolation": preflight["isolation"],
        "topology": preflight["topology"],
        "alerts": preflight["alerts"],
    }


@router.post("/validate-storage", dependencies=[Depends(require_csrf)])
def validate_storage(body: ValidateStorageRequest) -> dict:
    cfg = load_config()
    checks = {
        "live_exists": os.path.isdir(body.live_path),
        "pc_data_exists": os.path.isdir(body.pc_data_path) if body.pc_data_path else True,
        "backup_exists": os.path.isdir(body.backup_path) if body.backup_path else True,
    }
    preflight = analyze_storage_preflight(cfg, body.live_path, body.pc_data_path, body.backup_path)
    return {
        "checks": checks,
        "isolation": preflight["isolation"],
        "topology": preflight["topology"],
        "alerts": preflight["alerts"],
    }


@router.post("/apply", dependencies=[Depends(require_csrf)])
def apply_wizard(body: WizardApplyRequest) -> dict:
    cfg = load_config()
    cfg.app.name = body.app_name.strip()
    cfg.app.language = body.language
    cfg.app.theme = body.theme
    cfg.app.wizard_completed = True

    cfg.storage.live_path = body.live_path.strip()
    cfg.storage.pc_data_path = body.pc_data_path.strip()
    cfg.storage.backup_path = body.backup_path.strip()
    cfg.storage.archive_path = body.archive_path.strip() or (
        f"{cfg.storage.backup_path.rstrip('/')}/Archive_Old" if cfg.storage.backup_path else ""
    )

    cfg.modules.immich.enabled = body.enable_immich
    cfg.modules.immich.port = body.immich_port
    cfg.modules.filebrowser.enabled = body.enable_filebrowser
    cfg.modules.filebrowser.backend_port = body.filebrowser_port
    cfg.modules.samba.enabled = body.enable_samba

    if body.enable_samba and not cfg.modules.samba.shares:
        shares = [SambaShareDef(name="CloudData", path=f"{cfg.storage.live_path.rstrip('/')}/CloudData", description="Private cloud space")]
        if cfg.storage.pc_data_path:
            shares.insert(0, SambaShareDef(name="PC-Data", path=cfg.storage.pc_data_path, description="Dedicated PC storage"))
        if cfg.storage.archive_path:
            shares.append(SambaShareDef(name="Archive-Old", path=cfg.storage.archive_path, description="Archived files"))
        cfg.modules.samba.shares = shares

    cfg.modules.mirror_backup.enabled = body.enable_mirror_backup and bool(cfg.storage.backup_path)
    cfg.modules.mirror_backup.include_pc_data = body.include_pc_data_in_backup
    cfg.modules.mirror_backup.schedule_mode = body.schedule_mode
    cfg.modules.mirror_backup.single_time = body.single_time
    if cfg.storage.backup_path:
        cfg.modules.mirror_backup.backup_root = f"{cfg.storage.backup_path.rstrip('/')}/Server_Backups"

    save_config(cfg)
    _, caddy_msg = write_and_reload_caddy(cfg)
    ensure_mount_guards(cfg)
    return {"ok": True, "caddy": caddy_msg}
