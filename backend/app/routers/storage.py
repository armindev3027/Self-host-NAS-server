"""Storage, SMART, LVM, preflight diagnostics, and safe mount API routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from ..config import load_config
from ..deps import require_auth, require_csrf
from ..services.disk_service import (
    check_backup_isolation,
    get_lvm_summary,
    get_mount_usage,
    get_smart_disks,
    list_block_devices,
    list_candidate_mounts,
)
from ..services.storage_preflight import analyze_storage_preflight, mount_partition_safely

router = APIRouter(prefix="/api/storage", tags=["storage"], dependencies=[Depends(require_auth)])


class MountPartitionRequest(BaseModel):
    dev_path: str
    mount_name: str
    add_fstab: bool = True


@router.get("/overview")
def get_storage_overview(refresh: bool = False) -> dict:
    cfg = load_config()
    mounts = [get_mount_usage("/", "OS Root", "os")]
    if cfg.storage.live_path:
        mounts.append(get_mount_usage(cfg.storage.live_path, "Live Data Pool", "live"))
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
