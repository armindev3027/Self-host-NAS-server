"""Storage, SMART, LVM, preflight diagnostics, and safe mount API routes."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from ..config import load_config, save_config
from ..deps import require_auth, require_csrf
from ..services.disk_service import (
    get_lvm_summary,
    get_mount_usage,
    get_smart_disks,
    list_block_devices,
    list_candidate_mounts,
)
from ..services.stack_generator import ensure_mount_guards
from ..services.stack_orchestrator import prepare_storage_skeleton
from ..services.storage_preflight import (
    analyze_storage_preflight,
    check_existing_pool_data,
    migrate_live_pool_data,
    mount_partition_safely,
    prepare_raw_disk_safely,
    unmount_partition_safely,
)

router = APIRouter(prefix="/api/storage", tags=["storage"], dependencies=[Depends(require_auth)])


class MountPartitionRequest(BaseModel):
    dev_path: str
    mount_name: str
    add_fstab: bool = True


class PrepareRawDiskRequest(BaseModel):
    dev_path: str
    mount_name: str
    label: str = "NAS_DATA"
    confirm_device_short: str
    confirm_wipe: bool = False


class AssignRoleRequest(BaseModel):
    mount_path: str = ""
    role: Literal["live", "pc", "backup", "clear_pc", "clear_backup"]
    migrate_existing: bool = False


class UnmountPartitionRequest(BaseModel):
    mountpoint: str


@router.get("/overview")
def get_storage_overview(refresh: bool = False) -> dict:
    cfg = load_config()
    subpool_ok = cfg.storage.single_disk_mode or cfg.storage.live_path.startswith("/srv/")
    mounts = [get_mount_usage("/", "OS Root", "os")]
    if cfg.storage.live_path:
        mounts.append(get_mount_usage(cfg.storage.live_path, "Live Data Pool", "live", allow_subpool=subpool_ok))
    if cfg.storage.pc_data_path:
        mounts.append(get_mount_usage(cfg.storage.pc_data_path, "PC Data Pool", "pc_data"))
    if cfg.storage.backup_path:
        mounts.append(get_mount_usage(cfg.storage.backup_path, "Backup & Archive HDD", "backup"))

    smart = get_smart_disks(force=refresh)
    preflight = analyze_storage_preflight(cfg)
    return {
        "mounts": mounts,
        "smart": smart,
        "lvm": get_lvm_summary(),
        "block_devices": list_block_devices(),
        "isolation": preflight["isolation"],
        "topology": preflight["topology"],
        "alerts": preflight["alerts"],
        "assigned_roles": {
            "live_path": cfg.storage.live_path,
            "pc_data_path": cfg.storage.pc_data_path,
            "backup_path": cfg.storage.backup_path,
            "archive_path": cfg.storage.archive_path,
            "single_disk_mode": cfg.storage.single_disk_mode,
        },
        "live_pool_data": check_existing_pool_data(cfg.storage.live_path),
    }


@router.post("/mount-partition", dependencies=[Depends(require_csrf)])
def mount_partition(body: MountPartitionRequest) -> dict:
    ok, msg, target = mount_partition_safely(body.dev_path, body.mount_name, body.add_fstab)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    cfg = load_config()
    preflight = analyze_storage_preflight(cfg)
    return {
        "ok": True,
        "message": msg,
        "target": target,
        "candidate_mounts": list_candidate_mounts(),
        "topology": preflight["topology"],
        "alerts": preflight["alerts"],
    }


@router.post("/prepare-raw-disk", dependencies=[Depends(require_csrf)])
def prepare_raw_disk(body: PrepareRawDiskRequest) -> dict:
    ok, msg, target = prepare_raw_disk_safely(
        dev_path=body.dev_path,
        mount_name=body.mount_name,
        confirm_device_short=body.confirm_device_short,
        confirm_wipe=body.confirm_wipe,
        label=body.label,
    )
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    cfg = load_config()
    preflight = analyze_storage_preflight(cfg)
    return {
        "ok": True,
        "message": msg,
        "target": target,
        "candidate_mounts": list_candidate_mounts(),
        "topology": preflight["topology"],
        "alerts": preflight["alerts"],
    }


@router.post("/assign-role", dependencies=[Depends(require_csrf)])
def assign_storage_role(body: AssignRoleRequest) -> dict:
    cfg = load_config()
    mp = body.mount_path.strip()
    if body.role == "live":
        if not mp:
            raise HTTPException(status_code=400, detail="Mount path is required")
        old_live = cfg.storage.live_path.strip()
        if body.migrate_existing and old_live and old_live != mp:
            ok_mig, msg_mig = migrate_live_pool_data(old_live, mp)
            if not ok_mig:
                raise HTTPException(status_code=400, detail=msg_mig)
        cfg.storage.live_path = mp
        cfg.storage.single_disk_mode = mp.startswith("/srv/")
    elif body.role == "pc":
        cfg.storage.pc_data_path = mp
    elif body.role == "clear_pc":
        cfg.storage.pc_data_path = ""
    elif body.role == "backup":
        if mp and mp == cfg.storage.live_path:
            raise HTTPException(status_code=400, detail="Backup path cannot equal Live pool path")
        cfg.storage.backup_path = mp
        cfg.storage.archive_path = f"{mp.rstrip('/')}/Archive_Old" if mp else ""
        cfg.modules.mirror_backup.backup_root = f"{mp.rstrip('/')}/Server_Backups" if mp else ""
        cfg.modules.mirror_backup.enabled = bool(mp)
    elif body.role == "clear_backup":
        cfg.storage.backup_path = ""
        cfg.storage.archive_path = ""
        cfg.modules.mirror_backup.backup_root = ""
        cfg.modules.mirror_backup.enabled = False

    if body.role in ("live", "pc", "backup"):
        prepare_storage_skeleton(cfg, role_filter={body.role})
    save_config(cfg)
    ensure_mount_guards(cfg)
    preflight = analyze_storage_preflight(cfg)
    return {
        "ok": True,
        "message": f"Storage role updated ({body.role})",
        "isolation": preflight["isolation"],
        "topology": preflight["topology"],
        "alerts": preflight["alerts"],
    }


@router.post("/unmount-partition", dependencies=[Depends(require_csrf)])
def unmount_partition(body: UnmountPartitionRequest) -> dict:
    cfg = load_config()
    ok, msg = unmount_partition_safely(cfg, body.mountpoint)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    preflight = analyze_storage_preflight(load_config())
    return {
        "ok": True,
        "message": msg,
        "topology": preflight["topology"],
        "alerts": preflight["alerts"],
    }
