"""Guided first-run NAS Setup Wizard API routes."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..config import RESERVED_HOST_PORTS, SambaShareDef, load_config
from ..deps import require_auth, require_csrf, require_owner
from ..operations import serialized
from ..services.disk_service import list_candidate_mounts
from ..services.docker_service import list_containers
from ..services.hardware_profiler import docker_deployment_ready, get_hardware_profile, recommend_storage_roles
from ..services.samba_manager import create_samba_user, parse_smb_conf, USERNAME_RE, RESERVED_USERS
from ..services.samba_manager import get_smb_conf_path, render_smb_conf
from ..services.config_publication import publish_configuration
from ..services import stack_generator
from ..services.capacity_guard import require_configured_capacity
from ..services.backup_service import update_schedule
from ..services.stack_orchestrator import inspect_stack_ownership, prepare_storage_skeleton, trigger_reconcile_stacks
from ..services.storage_preflight import analyze_storage_preflight, check_existing_pool_data, validate_storage_selection
from ..services.storage_planner import backup_folder, build_storage_plan, validate_backup_folder
from ..services.protected_storage import filesystem_location, verify_pool_identities
from ..services.samba_runtime import resume_samba as resume_samba_runtime

router = APIRouter(prefix="/api/wizard", tags=["wizard"], dependencies=[Depends(require_auth)])


class ValidateStorageRequest(BaseModel):
    live_path: str
    pc_data_path: str = ""
    backup_path: str = ""


class WizardApplyRequest(BaseModel):
    first_run_only: bool = False
    plan_version: str = Field(default="", max_length=64)
    app_name: str = Field(default="Self-Host NAS", min_length=1, max_length=48)
    language: Literal["en", "fa"] = "en"
    theme: Literal["system", "dark", "light"] = "dark"
    live_path: str
    pc_data_path: str = ""
    backup_path: str = ""
    backup_root: str = Field(default="", max_length=4096)
    archive_path: str = ""
    single_disk_mode: bool = False
    enable_immich: bool = True
    immich_port: int = Field(default=2283, ge=1, le=65535)
    immich_ml_enabled: bool = True
    immich_memory_limit_mb: int = Field(default=0, ge=0, le=65536)
    enable_filebrowser: bool = True
    filebrowser_port: int = Field(default=8082, ge=1, le=65535)
    enable_samba: bool = True
    enable_mirror_backup: bool = True
    include_pc_data_in_backup: bool = False
    schedule_mode: Literal["5x", "1x"] = "5x"
    single_time: str = "02:00"
    deploy_stacks: bool = True
    sync_admin_to_lan: bool = False
    admin_lan_password: str = ""


def _initial_samba_defaults(cfg):
    shares=[SambaShareDef(name='CloudData',path=str(Path(cfg.storage.live_path)/'CloudData'),description='Private cloud space')]
    if cfg.storage.pc_data_path:
        shares.insert(0,SambaShareDef(name='PC-Data',path=cfg.storage.pc_data_path,description='Dedicated PC storage'))
    if cfg.storage.archive_path:
        shares.append(SambaShareDef(name='Archive-Old',path=cfg.storage.archive_path,description='Archived files'))
    return shares


def _validate_initial_samba_shares(defaults, existing):
    for share in defaults:
        old=existing.get(share.name)
        overrides=old and any(line.strip().lower().startswith(('force user','admin users')) for line in old.get('extra_lines',[]))
        if old and (Path(old.get('path','')).resolve()!=Path(share.path).resolve() or old.get('guest_ok') is not False or bool(old.get('read_only'))!=(share.name=='Archive-Old') or overrides):
            raise HTTPException(status_code=409,detail=f'Existing Samba share [{share.name}] has a different path or access policy. It was preserved. Disable automatic Samba setup and review that share separately')


@router.get("/state", dependencies=[Depends(require_owner)])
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
    plan = build_storage_plan(cfg)
    if not cfg.app.wizard_completed:
        storage_rec["recommended_live_path"] = plan["recommended_live_path"]
        storage_rec["recommended_backup_path"] = plan["recommended_backup_path"]
        storage_rec["mirror_recommended"] = plan["mirror_recommended"]
    return {
        "config": cfg_dump,
        "candidate_mounts": mounts,
        "detected_containers": containers,
        "isolation": preflight["isolation"],
        "topology": preflight["topology"],
        "alerts": preflight["alerts"],
        "hardware": hw,
        "storage_recommendation": storage_rec,
        "storage_plan": plan,
        "stack_ownership": inspect_stack_ownership(cfg),
    }


@router.post("/validate-storage", dependencies=[Depends(require_csrf), Depends(require_owner)])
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


@router.post("/apply", dependencies=[Depends(require_csrf), Depends(require_owner)])
@serialized("setup")
def apply_wizard(body: WizardApplyRequest, current_user: str = Depends(require_auth)) -> dict:
    cfg = load_config()
    if body.first_run_only:
        if cfg.app.wizard_completed:
            raise HTTPException(status_code=409, detail="Setup was already saved. Check the dashboard before making changes.")
        if body.deploy_stacks and (body.enable_immich or body.enable_filebrowser) and not docker_deployment_ready():
            raise HTTPException(status_code=409, detail="Docker or Docker Compose did not respond. If Docker is busy, wait a minute and try again. Otherwise check About & updates > Installation readiness, or continue setup without Immich and FileBrowser.")
    if body.sync_admin_to_lan:
        if not body.enable_samba or not USERNAME_RE.fullmatch(current_user) or current_user in RESERVED_USERS:
            raise HTTPException(status_code=400,detail='Automatic LAN setup requires an enabled Samba module and a supported non-reserved account name. Set up a separate LAN account from Shares instead')
        if len(body.admin_lan_password)<12 or any(c in body.admin_lan_password for c in '\r\n\x00'):
            raise HTTPException(status_code=400,detail='LAN password must contain at least 12 characters without line breaks')
    previous=cfg.model_copy(deep=True)
    samba_candidate=None
    resume_samba=False
    if body.plan_version:
        planning = cfg.model_copy(deep=True)
        for name in ("immich", "filebrowser", "samba"):
            getattr(planning.modules, name).enabled = getattr(body, f"enable_{name}")
        plan = build_storage_plan(planning, body.live_path.strip())
        if plan["version"] != body.plan_version or not plan["selected"] or not plan["selected"]["eligible"]:
            raise HTTPException(status_code=409, detail="Storage conditions changed or the selected proposal is not safe; refresh the proposal before applying")
    if body.immich_port in RESERVED_HOST_PORTS or body.filebrowser_port in RESERVED_HOST_PORTS or body.immich_port == body.filebrowser_port:
        raise HTTPException(status_code=400, detail="Choose distinct application ports that are not reserved by host services")
    body.single_time = body.single_time.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")).strip()
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", body.single_time):
        raise HTTPException(status_code=400, detail="Backup time must be HH:MM (00:00–23:59)")
    if (cfg.app.wizard_completed or cfg.storage.live_filesystem_uuid) and body.live_path.strip() != cfg.storage.live_path and check_existing_pool_data(cfg.storage.live_path)["has_data"]:
        raise HTTPException(status_code=409, detail="Existing live pool contains data; change pools through guarded storage migration")
    verify_pool_identities(cfg)
    try:
        validate_storage_selection(body.live_path.strip(), body.pc_data_path.strip(), body.backup_path.strip(), single_disk=body.single_disk_mode or body.live_path.startswith("/srv/"), mirror=body.enable_mirror_backup)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    bk = body.backup_path.strip()
    try:
        planned_backup_root = (body.backup_root.strip() or backup_folder(cfg, bk)) if bk else ""
        if bk:
            validate_backup_folder(cfg, bk, planned_backup_root)
        requested_archive = body.archive_path.strip()
        if requested_archive and not (cfg.app.wizard_completed and requested_archive == cfg.storage.archive_path):
            if not planned_backup_root or not Path(requested_archive).resolve().is_relative_to(Path(planned_backup_root).resolve()):
                raise ValueError("A new archive folder must be inside the dedicated backup folder")
    except (ValueError, OSError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    was_completed = cfg.app.wizard_completed
    previous_backup = cfg.storage.backup_path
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
    for raw, attribute in ((live, "live_filesystem_uuid"), (cfg.storage.pc_data_path, "pc_data_filesystem_uuid"), (cfg.storage.backup_path, "backup_filesystem_uuid")):
        location = filesystem_location(raw) if raw else None
        setattr(cfg.storage, attribute, location["uuid"] if location else "")
        setattr(cfg.storage, attribute.replace("_uuid", "_path"), location["path"] if location else "")
    cfg.storage.archive_path = body.archive_path.strip() or (
        (cfg.storage.archive_path if was_completed and cfg.storage.archive_path and bk == previous_backup else f"{planned_backup_root}/Archive_Old") if cfg.storage.backup_path else ""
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
        cfg.modules.mirror_backup.backup_root = planned_backup_root
    else:
        cfg.modules.mirror_backup.backup_root = ""

    defaults=None
    if body.enable_samba and not cfg.modules.samba.shares:
        defaults=_initial_samba_defaults(cfg)
        _validate_initial_samba_shares(defaults,parse_smb_conf()[1])
    prepare_storage_skeleton(cfg)

    if defaults is not None:
        cfg.modules.samba.shares = defaults

        global_lines, live_smb = parse_smb_conf()
        _validate_initial_samba_shares(defaults,live_smb)
        for sh in defaults:
            if sh.name not in live_smb and not os.environ.get("SELFHOST_NAS_SKIP_BG_DEPLOY"):
                live_smb[sh.name]={'name':sh.name,'path':sh.path,'comment':sh.description,'valid_users':[current_user],
                                   'read_only':sh.name=='Archive-Old','browseable':True,'guest_ok':False,
                                   'extra_lines':['   create mask = 0775','   directory mask = 0775']}
        if not os.environ.get('SELFHOST_NAS_SKIP_BG_DEPLOY'):
            path=get_smb_conf_path()
            samba_candidate=(path.read_bytes() if path.is_file() else None,render_smb_conf(global_lines,live_smb))
            state=stack_generator.run_cmd(['systemctl','is-active','smbd.service'],timeout=5)
            if state.returncode not in (0,3,4):
                raise HTTPException(status_code=503,detail='Cannot confirm Samba state; setup configuration was not published')
            resume_samba=state.returncode==0
            if resume_samba and stack_generator.run_cmd(['systemctl','stop','smbd.service'],timeout=20).returncode:
                raise HTTPException(status_code=503,detail='Samba could not be stopped safely; setup configuration was not published')

    caddy_msg=publish_configuration(cfg,previous,samba=samba_candidate)
    caddy_ok=True
    if (resume_samba or (not was_completed and body.enable_samba)) and not os.environ.get('SELFHOST_NAS_SKIP_BG_DEPLOY'):
        try:
            resume_samba_runtime(cfg)
        except (ValueError,RuntimeError,OSError):
            raise HTTPException(status_code=503,detail='Setup configuration committed, but Samba is stopped. Review storage before resuming the service')
    if not os.environ.get('SELFHOST_NAS_SKIP_BG_DEPLOY'):
        scheduled,message=update_schedule(cfg.modules.mirror_backup.enabled,cfg.modules.mirror_backup.schedule_mode,
                                          cfg.modules.mirror_backup.schedule_times,cfg.modules.mirror_backup.single_time)
        if not scheduled:
            raise HTTPException(status_code=503,detail='Setup configuration committed, but automatic backup scheduling was not confirmed: '+message)

    clean_lan_pw = re.sub(r"[\r\n\x00]+", "", body.admin_lan_password)
    if body.sync_admin_to_lan and not os.environ.get("SELFHOST_NAS_SKIP_BG_DEPLOY"):
        if body.enable_samba:
            lan_ok,lan_message=create_samba_user(
                cfg=cfg,
                username=current_user,
                password=clean_lan_pw,
                create_private_share=True,
                share_names=[s.name for s in cfg.modules.samba.shares],
            )
            if not lan_ok:
                raise HTTPException(status_code=503,detail='Setup configuration committed, but LAN account setup was not confirmed: '+lan_message)

    deploy_queued = False
    deploy_msg = ""
    if body.deploy_stacks and not os.environ.get("SELFHOST_NAS_SKIP_BG_DEPLOY"):
        ok_d, deploy_msg = trigger_reconcile_stacks(cfg, force_hub_manage=False)
        deploy_queued = ok_d

    return {"ok": True, "caddy": caddy_msg, "caddy_applied": caddy_ok, "deploy_queued": deploy_queued, "deploy_message": deploy_msg}
