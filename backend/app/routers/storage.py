"""Storage, SMART, LVM, and cross-disk redundancy API routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from ..config import load_config
from ..deps import require_auth
from ..services.disk_service import (
    check_backup_isolation,
    get_lvm_summary,
    get_mount_usage,
    get_smart_disks,
    list_block_devices,
)

router = APIRouter(prefix="/api/storage", tags=["storage"], dependencies=[Depends(require_auth)])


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

    return {
        "mounts": mounts,
        "smart": get_smart_disks(force=refresh),
        "lvm": get_lvm_summary(),
        "block_devices": list_block_devices(),
        "isolation": check_backup_isolation(cfg.storage.live_path, cfg.storage.backup_path),
    }
