"""Guided first-run NAS Setup Wizard API routes."""

from __future__ import annotations

import os
import re
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from ..config import SambaShareDef, load_config, save_config
from ..deps import require_auth, require_csrf
from ..services.disk_service import list_candidate_mounts
from ..services.docker_service import list_containers
from ..services.filebrowser_sync import sync_filebrowser_user
from ..services.hardware_profiler import get_hardware_profile, recommend_storage_roles
from ..services.samba_manager import create_samba_user, parse_smb_conf, upsert_samba_share
from ..services.stack_generator import ensure_mount_guards, write_and_reload_caddy
from ..services.stack_orchestrator import inspect_stack_ownership, prepare_storage_skeleton, trigger_reconcile_stacks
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
    single_disk_mode: bool = False
    enable_immich: bool = True
    immich_port: int = 2283
    immich_ml_enabled: bool = True
    immich_memory_limit_mb: int = 0
    enable_filebrowser: bool = True
    filebrowser_port: int = 8082
    enable_samba: bool = True
    enable_mirror_backup: bool = True
    include_pc_data_in_backup: bool = False
    schedule_mode: Literal["5x", "1x"] = "5x"
    single_time: str = "02:00"
    deploy_stacks: bool = True
    sync_admin_to_lan: bool = False
    admin_lan_password: str = ""


@router.get("/state")
def get_wizard_state() -> dict:
    cfg = load_config()
    mounts = list_candidate_mounts()
    containers = [c["name"] for c in list_containers(cfg)]
    hw = get_hardware_profile()
    raw_live = cfg.storage.live_path
    raw_bk = cfg.storage.backup_path
    if not cfg.app.wizard_completed:
        if raw_live and not os.path.isdir(raw_live):
            raw_live = ""
        if raw_bk and not os.path.isdir(raw_bk):
            raw_bk = ""
    prelim = analyze_storage_preflight(
        cfg,
        live_path=raw_live,
        pc_data_path=cfg.storage.pc_data_path,
        backup_path=raw_bk,
    )
    storage_rec = recommend_storage_roles(mounts, prelim["topology"], hw["root_free"])
    if not cfg.app.wizard_completed:
        eff_live = raw_live or storage_rec["recommended_live_path"]
        eff_bk = raw_bk or storage_rec["recommended_backup_path"]
        preflight = analyze_storage_preflight(
            cfg,
            live_path=eff_live,
            pc_data_path=cfg.storage.pc_data_path,
            backup_path=eff_bk,
        )
        cfg_dump = cfg.model_dump(exclude={"auth"})
        cfg_dump["storage"]["live_path"] = eff_live
        cfg_dump["storage"]["backup_path"] = eff_bk
        cfg_dump["storage"]["single_disk_mode"] = bool(
            storage_rec.get("single_disk_mode") or (eff_live or "").startswith("/srv/")
        )
    else:
        preflight = prelim
        cfg_dump = cfg.model_dump(exclude={"auth"})
    return {
        "config": cfg_dump,
        "candidate_mounts": mounts,
        "detected_containers": containers,
        "isolation": preflight["isolation"],
        "topology": preflight["topology"],
        "alerts": preflight["alerts"],
        "hardware": hw,
        "storage_recommendation": storage_rec,
        "stack_ownership": inspect_stack_ownership(cfg),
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
def apply_wizard(body: WizardApplyRequest, current_user: str = Depends(require_auth)) -> dict:
    cfg = load_config()
    was_completed = cfg.app.wizard_completed
    cfg.app.name = body.app_name.strip()
    cfg.app.language = body.language
    cfg.app.theme = body.theme
    cfg.app.wizard_completed = True

    live = body.live_path.strip()
    pc = body.pc_data_path.strip()
    bk = body.backup_path.strip()
    cfg.storage.live_path = live
    cfg.storage.pc_data_path = "" if pc == live else pc
    cfg.storage.backup_path = "" if bk == live else bk
    cfg.storage.single_disk_mode = body.single_disk_mode or live.startswith("/srv/")
    cfg.storage.archive_path = body.archive_path.strip() or (
        f"{cfg.storage.backup_path.rstrip('/')}/Archive_Old" if cfg.storage.backup_path else ""
    )

    cfg.modules.immich.enabled = body.enable_immich
    cfg.modules.immich.port = body.immich_port
    cfg.modules.immich.ml_enabled = body.immich_ml_enabled
    cfg.modules.immich.memory_limit_mb = body.immich_memory_limit_mb
    cfg.modules.filebrowser.enabled = body.enable_filebrowser
    cfg.modules.filebrowser.backend_port = body.filebrowser_port
    cfg.modules.samba.enabled = body.enable_samba

    cfg.modules.mirror_backup.enabled = body.enable_mirror_backup and bool(cfg.storage.backup_path)
    cfg.modules.mirror_backup.include_pc_data = body.include_pc_data_in_backup
    cfg.modules.mirror_backup.schedule_mode = body.schedule_mode
    cfg.modules.mirror_backup.single_time = body.single_time
    if cfg.storage.backup_path:
        cfg.modules.mirror_backup.backup_root = f"{cfg.storage.backup_path.rstrip('/')}/Server_Backups"
    else:
        cfg.modules.mirror_backup.backup_root = ""

    prepare_storage_skeleton(cfg)

    if body.enable_samba and (not was_completed or not cfg.modules.samba.shares):
        defaults = [
            SambaShareDef(name="CloudData", path=f"{live.rstrip('/')}/CloudData", description="Private cloud space")
        ]
        if cfg.storage.pc_data_path:
            defaults.insert(0, SambaShareDef(name="PC-Data", path=cfg.storage.pc_data_path, description="Dedicated PC storage"))
        if cfg.storage.archive_path:
            defaults.append(SambaShareDef(name="Archive-Old", path=cfg.storage.archive_path, description="Archived files"))
        cfg.modules.samba.shares = defaults

        _, live_smb = parse_smb_conf()
        for sh in defaults:
            if sh.name not in live_smb and not os.environ.get("SELFHOST_NAS_SKIP_BG_DEPLOY"):
                upsert_samba_share(
                    cfg=cfg,
                    name=sh.name,
                    path_str=sh.path,
                    comment=sh.description,
                    valid_users=[],
                    read_only=False,
                    guest_ok=False,
                    create_dir=True,
                )

    save_config(cfg)
    _, caddy_msg = write_and_reload_caddy(cfg)
    ensure_mount_guards(cfg)

    clean_lan_pw = re.sub(r"[\r\n\x00]+", "", body.admin_lan_password)
    if body.sync_admin_to_lan and len(clean_lan_pw) >= 3 and not os.environ.get("SELFHOST_NAS_SKIP_BG_DEPLOY"):
        if body.enable_samba:
            create_samba_user(
                cfg=cfg,
                username=current_user,
                password=clean_lan_pw,
                create_private_share=True,
                share_names=[s.name for s in cfg.modules.samba.shares],
            )
        if body.enable_filebrowser:
            sync_filebrowser_user(cfg, current_user, clean_lan_pw)

    deploy_queued = False
    if body.deploy_stacks and not os.environ.get("SELFHOST_NAS_SKIP_BG_DEPLOY"):
        ok_d, _ = trigger_reconcile_stacks(cfg, force_hub_manage=False)
        deploy_queued = ok_d

    return {"ok": True, "caddy": caddy_msg, "deploy_queued": deploy_queued}
