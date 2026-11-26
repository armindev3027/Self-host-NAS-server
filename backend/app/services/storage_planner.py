"""Read-only, explainable storage proposals. Never partitions or moves data."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

from ..config import HubConfig
from .disk_service import list_candidate_mounts, resolve_physical_disks
from .protected_storage import ProtectedDataError, filesystem_location, validate_managed_scopes

NATIVE_FILESYSTEMS = {"ext4", "xfs", "btrfs", "zfs"}
GIB = 1024 ** 3


def unused_folder(parent: str | Path, name: str) -> str:
    """Choose a fresh namespace, never take over a populated existing folder."""
    for index in range(100):
        candidate = Path(parent) / (name if not index else f"{name}-{index + 1}")
        if not candidate.exists() or (candidate.is_dir() and not any(candidate.iterdir())):
            return str(candidate)
    raise ValueError("No unoccupied application folder could be selected")


def backup_folder(cfg: HubConfig, parent: str) -> str:
    if cfg.app.wizard_completed and parent == cfg.storage.backup_path and cfg.modules.mirror_backup.backup_root:
        return cfg.modules.mirror_backup.backup_root
    return unused_folder(parent, "SelfHost-NAS-Backups")


def validate_backup_folder(cfg: HubConfig, parent: str, root: str) -> None:
    path, pool = Path(root).resolve(), Path(parent).resolve()
    if path == pool or not path.is_relative_to(pool):
        raise ValueError("Backup files need a dedicated folder inside the selected backup pool")
    known = cfg.app.wizard_completed and cfg.modules.mirror_backup.backup_root and path == Path(cfg.modules.mirror_backup.backup_root).resolve()
    if path.exists() and (not path.is_dir() or any(path.iterdir())) and not known:
        raise ValueError("This backup folder already contains information; choose a new empty folder")


def _existing_parent(path: Path) -> Path:
    while not path.exists() and path != path.parent:
        path = path.parent
    return path


def _shares_os_filesystem(path: Path) -> bool:
    return path.stat().st_dev == Path("/").stat().st_dev


def inspect_option(cfg: HubConfig, path: str, *, single_disk: bool = False, minimum_bytes: int = 5 * GIB) -> dict:
    option = {"path": path, "eligible": False, "single_disk": single_disk, "reasons": [], "actions": [], "free_bytes": None, "usable_bytes": None, "physical_disks": [], "filesystem_uuid": None}
    target = Path(path)
    if not target.is_absolute() or any(ch in path for ch in ("\r", "\n", "\x00")):
        option["reasons"].append("invalid_path")
        return option
    try:
        location = filesystem_location(target)
        if not location or location["fstype"] not in NATIVE_FILESYSTEMS:
            option["reasons"].append("filesystem_unconfirmed_or_unsupported")
            return option
        option["filesystem_uuid"] = location["uuid"]
        option["pool_mount"] = location["mount"]
        mount = Path(location["mount"]).resolve()
        if not single_disk and (mount == Path(mount.anchor) or not target.resolve().is_relative_to(mount)):
            option["reasons"].append("not_a_mounted_pool")
            return option
        if single_disk and not target.resolve().is_relative_to(Path("/srv").resolve()):
            option["reasons"].append("invalid_single_disk_folder")
            return option
        parent = _existing_parent(target)
        free = shutil.disk_usage(parent).free
        shared_with_os = _shares_os_filesystem(parent)
        reserve = cfg.storage.system_reserve_gb * GIB if shared_with_os else 0
        option.update(free_bytes=free, usable_bytes=max(0, free - reserve), shares_os_filesystem=shared_with_os, reserved_for_os_bytes=reserve)
        option["physical_disks"] = sorted(resolve_physical_disks(str(parent)))
        proposed = cfg.model_copy(deep=True)
        proposed.storage.live_path = path
        proposed.storage.single_disk_mode = single_disk
        proposed.storage.pc_data_path = ""
        proposed.storage.backup_path = ""
        proposed.storage.archive_path = ""
        proposed.storage.live_filesystem_uuid = location["uuid"]
        proposed.storage.live_filesystem_path = location["path"]
        proposed.storage.pc_data_filesystem_uuid = ""
        proposed.storage.backup_filesystem_uuid = ""
        proposed.modules.mirror_backup.enabled = False
        validate_managed_scopes(proposed)
        if option["usable_bytes"] < minimum_bytes:
            option["reasons"].append("insufficient_free_space")
        known_pool = cfg.app.wizard_completed and target.resolve() == Path(cfg.storage.live_path).resolve()
        folder_names = (["CloudData"] if cfg.modules.samba.enabled or cfg.modules.filebrowser.enabled else []) + (["appdata"] if cfg.modules.filebrowser.enabled else []) + (["immich"] if cfg.modules.immich.enabled else [])
        for name in folder_names:
            folder = target / name
            if not known_pool and folder.exists() and (not folder.is_dir() or any(folder.iterdir())):
                option["reasons"].append("existing_application_folders_need_review")
                break
        if not option["reasons"]:
            option["eligible"] = True
            option["reasons"] = ["existing_files_kept", "no_partition_changes"]
            if shared_with_os:
                option["reasons"].append("os_space_is_shared_not_a_quota")
            option["actions"] = [{"type": "create_folders", "path": path}]
    except ProtectedDataError:
        option["reasons"].append("protected_data_conflict")
    except (OSError, ValueError):
        option["reasons"].append("storage_inspection_failed")
    return option


def build_storage_plan(cfg: HubConfig, selected_path: str = "", *, minimum_bytes: int = 5 * GIB) -> dict:
    mounts = list_candidate_mounts()
    candidates = []
    for mounted in mounts:
        try:
            candidates.append(unused_folder(mounted["target"], "SelfHost-NAS"))
        except (OSError, ValueError):
            candidates.append(str(Path(mounted["target"]) / "SelfHost-NAS"))
    if cfg.app.wizard_completed and cfg.storage.live_path:
        candidates.insert(0, cfg.storage.live_path)
    candidates = list(dict.fromkeys(candidates + ["/srv/selfhost-nas"]))
    if selected_path and selected_path not in candidates:
        candidates.append(selected_path)
    options = [inspect_option(cfg, path, single_disk=path == "/srv/selfhost-nas", minimum_bytes=minimum_bytes) for path in candidates]
    eligible = [option for option in options if option["eligible"]]
    eligible.sort(key=lambda option: (not (cfg.app.wizard_completed and option["path"] == cfg.storage.live_path), option["shares_os_filesystem"], -(option["usable_bytes"] or 0), option["path"]))
    selected = next((option for option in options if option["path"] == selected_path), None) if selected_path else (eligible[0] if eligible else None)
    backup = None
    if selected and selected["eligible"] and selected["physical_disks"]:
        backup = next((option for option in eligible if option["path"] != selected["path"] and not option["single_disk"] and not option["shares_os_filesystem"] and option["physical_disks"] and not set(option["physical_disks"]) & set(selected["physical_disks"])), None)
    fingerprint = {"protected": [entry.model_dump() for entry in cfg.storage.protected_paths], "modules": {name: getattr(cfg.modules, name).enabled for name in ("immich", "filebrowser", "samba")}, "paths": [(o["path"], o["filesystem_uuid"], o["physical_disks"]) for o in options]}
    proposed_backup = ""
    if backup:
        try:
            proposed_backup = backup_folder(cfg, backup["pool_mount"])
            validate_backup_folder(cfg, backup["pool_mount"], proposed_backup)
            proposed = cfg.model_copy(deep=True)
            proposed.storage.live_path = selected["path"]
            proposed.storage.live_filesystem_uuid = selected["filesystem_uuid"]
            proposed.storage.live_filesystem_path = ""
            proposed.storage.backup_path = backup["pool_mount"]
            proposed.storage.backup_filesystem_uuid = backup["filesystem_uuid"]
            proposed.storage.backup_filesystem_path = ""
            proposed.storage.archive_path = str(Path(proposed_backup) / "Archive_Old")
            proposed.modules.mirror_backup.backup_root = proposed_backup
            proposed.modules.mirror_backup.enabled = True
            validate_managed_scopes(proposed)
        except (OSError, ValueError):
            backup, proposed_backup = None, ""
    fingerprint["backup_root"] = proposed_backup
    version = hashlib.sha256(json.dumps(fingerprint, sort_keys=True).encode()).hexdigest()
    return {
        "version": version, "read_only": True, "selected": selected, "options": options,
        "recommended_live_path": selected["path"] if selected and selected["eligible"] else "",
        "recommended_backup_path": backup["pool_mount"] if backup else "",
        "recommended_backup_root": proposed_backup,
        "mirror_recommended": backup is not None,
        "protected_paths": [entry.model_dump() for entry in cfg.storage.protected_paths],
        "requires_manual_review": not bool(selected and selected["eligible"]),
        "automatically_moves_data": False, "automatically_formats_disks": False,
    }
