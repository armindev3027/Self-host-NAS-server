"""Storage, SMART, LVM, preflight diagnostics, and safe mount API routes."""

from __future__ import annotations

import hashlib
import json
from typing import Literal
import os
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from ..config import HubConfig, find_admin, load_config, save_config, save_storage_config
from ..services.protected_storage import filesystem_location, protect_existing_path, storage_pool_available, unregistered_pool_roles, verify_pool_identities
from ..services.storage_planner import backup_folder, build_storage_plan, validate_backup_folder
from ..deps import require_auth, require_csrf, require_owner
from ..operations import read_operation, serialized, start_background, state_dir
from ..services.verified_transfer import TransferError, build_transfer_plan, execute_transfer
from ..services.live_relocation import plan_relocation, validate_relocation
from ..services.storage_browse import folder_page
from ..services.disk_service import (
    get_lvm_summary,
    get_mount_usage,
    get_smart_disks,
    list_block_devices,
    list_candidate_mounts,
)
from ..services.stack_generator import render_mount_guards
from ..services.runner import run_cmd
from ..services.stack_orchestrator import prepare_storage_skeleton
from ..services.storage_preflight import (
    analyze_storage_preflight,
    check_existing_pool_data,
    migrate_live_pool_data,
    mount_partition_safely,
    prepare_raw_disk_safely,
    unmount_partition_safely,
    validate_storage_selection,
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


class ConfirmIdentitiesRequest(BaseModel):
    version: str = Field(min_length=64, max_length=64)


def _identity_review(cfg: HubConfig) -> dict:
    disks = []
    for role in unregistered_pool_roles(cfg):
        path = getattr(cfg.storage, f"{role}_path")
        single_disk = role == "live" and cfg.storage.single_disk_mode
        identity = filesystem_location(path) if storage_pool_available(path, single_disk=single_disk) else None
        disks.append({"role": role, "path": path, "identity": identity})
    ready = bool(disks) and all(disk["identity"] for disk in disks)
    version = hashlib.sha256(json.dumps(disks, sort_keys=True).encode()).hexdigest() if ready else None
    return {"disks": disks, "version": version}


@router.post("/confirm-identities", dependencies=[Depends(require_csrf), Depends(require_owner)])
@serialized("storage")
def confirm_storage_identities(body: ConfirmIdentitiesRequest) -> dict:
    cfg = load_config()
    review = _identity_review(cfg)
    if review["version"] != body.version:
        raise HTTPException(status_code=409, detail="The mounted disks changed or are unavailable. Review Storage again before confirming.")
    for disk in review["disks"]:
        role, identity = disk["role"], disk["identity"]
        setattr(cfg.storage, f"{role}_filesystem_uuid", identity["uuid"])
        setattr(cfg.storage, f"{role}_filesystem_path", identity["path"])
    verify_pool_identities(cfg)
    save_storage_config(cfg, {})
    return {"ok": True}


class UnmountPartitionRequest(BaseModel):
    mountpoint: str


class StoragePlanRequest(BaseModel):
    selected_path: str = Field(default="", max_length=4096)
    enable_immich: bool | None = None
    enable_filebrowser: bool | None = None
    enable_samba: bool | None = None


class TransferRequest(BaseModel):
    source: str = Field(min_length=1, max_length=4096)
    destination_parent: str = Field(min_length=1, max_length=4096)
    folder_name: str = Field(min_length=1, max_length=64)
    version: str = Field(default="", max_length=64)
    confirmed: bool = False


@router.post("/transfer/preview", dependencies=[Depends(require_csrf), Depends(require_owner)])
def preview_transfer(body: TransferRequest, user: str = Depends(require_auth)) -> dict:
    cfg = load_config()
    _owner(cfg, user)
    try:
        plan = build_transfer_plan(cfg, body.source, body.destination_parent, body.folder_name)
        return {k: v for k, v in plan.items() if k != "entries" and not k.startswith("_")}
    except TransferError as exc:
        return JSONResponse(status_code=400, content={"code": exc.code, "detail": str(exc)})
    except (ValueError, OSError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/transfer/start", dependencies=[Depends(require_csrf), Depends(require_owner)])
@serialized("storage")
def start_transfer(body: TransferRequest, user: str = Depends(require_auth)) -> dict:
    cfg = load_config()
    _owner(cfg, user)
    if not body.confirmed or not body.version:
        raise HTTPException(status_code=400, detail="Inspect and confirm the copy proposal before starting")
    result = {}

    def worker():
        result.update(execute_transfer(cfg, body.source, body.destination_parent, body.folder_name, body.version))

    ok, identifier = start_background("storage", worker, outcome=lambda: {"result": result})
    if not ok:
        raise HTTPException(status_code=409, detail=identifier)
    return {"ok": True, "operation_id": identifier}


@router.get("/transfer/report/{operation_id}")
def download_transfer_report(operation_id: str, user: str = Depends(require_auth)):
    _owner(load_config(), user)
    operation = read_operation(operation_id)
    result = operation.get("result") if operation and operation["status"] == "succeeded" else None
    if not result or not result.get("verified") or not result.get("report_path"):
        raise HTTPException(status_code=404, detail="A verified copy report is not available")
    report = Path(result["report_path"]).resolve()
    if report.parent != (state_dir() / "transfers").resolve() or not report.is_file():
        raise HTTPException(status_code=404, detail="Copy report could not be found")
    return FileResponse(report, media_type="application/json", filename="copy-verification.json", headers={"Cache-Control": "no-store"})


@router.post("/plan", dependencies=[Depends(require_csrf), Depends(require_owner)])
def storage_plan(body: StoragePlanRequest) -> dict:
    cfg = load_config()
    for name in ("immich", "filebrowser", "samba"):
        value = getattr(body, f"enable_{name}")
        if value is not None:
            getattr(cfg.modules, name).enabled = value
    return build_storage_plan(cfg, body.selected_path.strip())


@router.get("/protected")
def protected_areas() -> dict:
    entries = []
    for entry in load_config().storage.protected_paths:
        confirmed = False
        try:
            location = filesystem_location(entry.resolved_path)
            confirmed = bool(location and location["uuid"] == entry.filesystem_uuid and location["path"] == entry.filesystem_path and Path(entry.resolved_path).stat().st_ino == entry.inode and Path(entry.path).resolve() == Path(entry.resolved_path))
        except OSError:
            pass
        entries.append({**entry.model_dump(), "identity_confirmed": confirmed})
    return {"items": entries}


class ProtectPathRequest(BaseModel):
    label: str = Field(min_length=1, max_length=64)
    path: str = Field(min_length=1, max_length=4096)


def _owner(cfg, username: str):
    admin = find_admin(cfg, username)
    if not admin or admin.role != "owner":
        raise HTTPException(status_code=403, detail="Only the owner can change protected data areas")


@router.post("/protected", dependencies=[Depends(require_csrf), Depends(require_owner)])
@serialized("settings")
def add_protected_area(body: ProtectPathRequest, username: str = Depends(require_auth)) -> dict:
    cfg = load_config()
    _owner(cfg, username)
    label = body.label.strip()
    if not label or any(ch in label for ch in ("\r", "\n", "\x00")):
        raise HTTPException(status_code=400, detail="Choose a short name for this protected area")
    try:
        entry = protect_existing_path(cfg, label, body.path.strip())
    except (ValueError, OSError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    cfg.storage.protected_paths.append(entry)
    save_config(cfg)
    return {"ok": True, "item": entry.model_dump()}


class RemoveProtectionRequest(BaseModel):
    confirmed: bool = False
    path: str


@router.delete("/protected/{entry_id}", dependencies=[Depends(require_csrf), Depends(require_owner)])
@serialized("settings")
def remove_protected_area(entry_id: str, body: RemoveProtectionRequest, username: str = Depends(require_auth)) -> dict:
    cfg = load_config()
    _owner(cfg, username)
    entry = next((entry for entry in cfg.storage.protected_paths if entry.id == entry_id), None)
    if not entry:
        raise HTTPException(status_code=404, detail="Protected area was not found")
    if not body.confirmed or body.path != entry.path:
        raise HTTPException(status_code=400, detail="Confirm the exact protected area before removing protection")
    cfg.storage.protected_paths = [entry for entry in cfg.storage.protected_paths if entry.id != entry_id]
    save_config(cfg)
    return {"ok": True, "files_deleted": False}


@router.get("/folders")
def browse_storage_folders(path: str = "", cursor: str = "") -> dict:
    roots = [Path(m["target"]).resolve() for m in list_candidate_mounts()]
    roots.extend(Path(p) for p in ("/home", "/srv/selfhost-nas") if Path(p).is_dir())
    roots = list(dict.fromkeys(p for p in roots if p != Path(p.anchor)))
    if not path:
        return {"roots": [str(p) for p in roots], "path": "", "parent": None, "items": [], "has_more": False}
    target = Path(path).resolve()
    root = next((root for root in roots if target.is_relative_to(root)), None)
    if root is None or not target.is_dir():
        raise HTTPException(status_code=400, detail="Choose a folder on an available data volume")
    try:
        page = folder_page(target,cursor)
    except ValueError as exc:
        raise HTTPException(status_code=409,detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=400, detail="This folder could not be read; check disk access") from exc
    return {"roots": [str(p) for p in roots], "path": str(target), "parent": str(target.parent) if target != root else None, **page}


@router.get("/overview")
def get_storage_overview(refresh: bool = False) -> dict:
    cfg = load_config()
    subpool_ok = True  # Dedicated folders may live under a mounted data volume.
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
        "identity_review": _identity_review(cfg),
    }


@router.post("/mount-partition", dependencies=[Depends(require_csrf), Depends(require_owner)])
@serialized("storage")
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


@router.post("/prepare-raw-disk", dependencies=[Depends(require_csrf), Depends(require_owner)])
@serialized("storage")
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


@router.post("/assign-role", dependencies=[Depends(require_csrf), Depends(require_owner)])
@serialized("storage")
def assign_storage_role(body: AssignRoleRequest) -> dict:
    cfg = load_config()
    relocation = None
    mp = body.mount_path.strip()
    role = "pc_data" if body.role == "pc" else body.role
    if role in ("live", "pc_data", "backup") and mp and mp == getattr(cfg.storage, f"{role}_path"):
        if role in unregistered_pool_roles(cfg):
            raise HTTPException(status_code=409, detail="Review and confirm the original disks before reassigning this path.")
        verify_pool_identities(cfg)
    if body.role in ("live", "pc", "backup"):
        live = mp if body.role == "live" else cfg.storage.live_path
        pc = mp if body.role == "pc" else cfg.storage.pc_data_path
        bk = mp if body.role == "backup" else cfg.storage.backup_path
        try:
            validate_storage_selection(live, pc, bk, single_disk=live.startswith("/srv/"), mirror=body.role == "backup")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    if body.role == "live":
        if not mp:
            raise HTTPException(status_code=400, detail="Mount path is required")
        old_live = cfg.storage.live_path.strip()
        if old_live and old_live != mp and not body.migrate_existing and check_existing_pool_data(old_live)["has_data"]:
            raise HTTPException(status_code=409, detail="Existing live pool contains data; use the guarded migration workflow before changing its role")
        if body.migrate_existing and old_live and old_live != mp:
            verify_pool_identities(cfg)
            try:
                relocation = plan_relocation(cfg, old_live, mp)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            ok_mig, msg_mig = migrate_live_pool_data(old_live, mp)
            if not ok_mig:
                raise HTTPException(status_code=400, detail=msg_mig)
        cfg.storage.live_path = mp
        location = filesystem_location(mp)
        cfg.storage.live_filesystem_uuid = location["uuid"] if location else ""
        cfg.storage.live_filesystem_path = location["path"] if location else ""
        cfg.storage.single_disk_mode = mp.startswith("/srv/")
    elif body.role == "pc":
        cfg.storage.pc_data_path = mp
        location = filesystem_location(mp) if mp else None
        cfg.storage.pc_data_filesystem_uuid = location["uuid"] if location else ""
        cfg.storage.pc_data_filesystem_path = location["path"] if location else ""
    elif body.role == "clear_pc":
        cfg.storage.pc_data_path = ""
        cfg.storage.pc_data_filesystem_uuid = ""
        cfg.storage.pc_data_filesystem_path = ""
    elif body.role == "backup":
        if mp and mp == cfg.storage.live_path:
            raise HTTPException(status_code=400, detail="Backup path cannot equal Live pool path")
        root = backup_folder(cfg, mp) if mp else ""
        if mp:
            try:
                validate_backup_folder(cfg, mp, root)
            except (ValueError, OSError) as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        old_backup_path = cfg.storage.backup_path
        cfg.storage.backup_path = mp
        location = filesystem_location(mp) if mp else None
        cfg.storage.backup_filesystem_uuid = location["uuid"] if location else ""
        cfg.storage.backup_filesystem_path = location["path"] if location else ""
        cfg.storage.archive_path = (cfg.storage.archive_path if mp == old_backup_path and cfg.storage.archive_path else f"{root}/Archive_Old") if mp else ""
        cfg.modules.mirror_backup.backup_root = root
        cfg.modules.mirror_backup.enabled = bool(mp)
    elif body.role == "clear_backup":
        cfg.storage.backup_path = ""
        cfg.storage.backup_filesystem_uuid = ""
        cfg.storage.backup_filesystem_path = ""
        cfg.storage.archive_path = ""
        cfg.modules.mirror_backup.backup_root = ""
        cfg.modules.mirror_backup.enabled = False

    files = {}
    if relocation is not None:
        validate_relocation(relocation)
        cfg.modules.samba.shares = relocation.shares
        cfg.storage.custom_watch_dirs = relocation.watches
        if relocation.before is not None and relocation.after != relocation.before:
            files[relocation.path] = (relocation.before, relocation.after, relocation.path.stat().st_mode & 0o777)
    if body.role in ("live", "pc", "backup"):
        prepare_storage_skeleton(cfg, role_filter={body.role})
    for path, content in render_mount_guards(cfg).items():
        files[path] = (path.read_bytes() if path.is_file() else None, content, 0o644)
    save_storage_config(cfg, files)
    # Publish all files before asking systemd to read them. A boot/startup
    # recovery rolls back an uncommitted bundle; it never resumes data writers.
    reloaded = run_cmd(["systemctl", "daemon-reload"], timeout=8)
    if reloaded.returncode:
        raise HTTPException(status_code=503, detail="Storage configuration was committed, but systemd reload failed. Review service status before resuming writers.")
    preflight = analyze_storage_preflight(cfg)
    return {
        "ok": True,
        "message": f"Storage role updated ({body.role})",
        "isolation": preflight["isolation"],
        "topology": preflight["topology"],
        "alerts": preflight["alerts"],
    }


@router.post("/unmount-partition", dependencies=[Depends(require_csrf), Depends(require_owner)])
@serialized("storage")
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
