"""Independent offline backup bundles and verification-only staged recovery.

No tar extraction, source deletion, formatting or automatic database replacement.
The format is plain files with SHA-256 checksums, not encrypted/authenticated storage.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
from pathlib import Path, PurePosixPath

from ..config import HubConfig, get_config_path
from ..operations import progress
from .database_snapshot import create_postgres_dump
from .disk_service import resolve_physical_disks
from .protected_storage import assert_writable, filesystem_location
from .runner import run_cmd
from .stack_orchestrator import get_stacks_dir
from .verified_transfer import (MAX_ENTRIES, TransferError, _hash_file, _idle, build_transfer_plan,
                                data_roots, execute_transfer, inventory)

MANIFEST = "NAS-BACKUP.json"


def _has_entries(path: Path) -> bool:
    if path.is_symlink():
        return True  # Inventory will refuse the unsupported redirected source.
    if not path.exists():
        return False
    if not path.is_dir():
        return True
    return next(path.iterdir(),None) is not None


def has_immich_data(cfg: HubConfig) -> bool:
    live=Path(cfg.storage.live_path)
    return cfg.modules.immich.enabled or _has_entries(live/cfg.modules.immich.upload_subpath) or _has_entries(live/'immich/pgdata')


def selected_sources(cfg: HubConfig) -> dict[str, Path]:
    live = Path(cfg.storage.live_path)
    sources = {}
    if has_immich_data(cfg):
        sources["Immich"] = live / cfg.modules.immich.upload_subpath
    if cfg.modules.samba.enabled or cfg.modules.filebrowser.enabled or _has_entries(live/'CloudData'):
        sources["CloudData"] = live / "CloudData"
    if cfg.modules.filebrowser.enabled or _has_entries(live/'appdata'):
        sources["AppData"] = live / "appdata"
    if cfg.storage.pc_data_path:
        sources["PC_Data"] = Path(cfg.storage.pc_data_path)
    for i, watched in enumerate(cfg.storage.custom_watch_dirs):
        if watched.backup_to_mirror:
            sources[f"Watched_{i + 1}"] = Path(watched.path)
    if not sources:
        raise TransferError("No enabled data sources are configured for backup")
    return sources


def _control_files() -> dict[str, Path]:
    config = get_config_path()
    result = {"config.yaml": config} if config.is_file() else {}
    environment = config.parent / ".env"
    if environment.is_file():
        result["environment.env"] = environment
    stacks = get_stacks_dir()
    if stacks.is_dir():
        for item in inventory(stacks):
            if not item["directory"]:
                result[f"stacks/{item['path']}"] = stacks / item["path"]
    return result


def _database_identity(cfg: HubConfig) -> dict | None:
    if not has_immich_data(cfg):
        return None
    result = run_cmd(["docker", "inspect", cfg.modules.immich.postgres_container], timeout=10)
    try:
        rows = json.loads(result.stdout)
        row = rows[0]
        if result.returncode or len(rows) != 1 or row["State"]["Running"] is not True or not row.get("Image"):
            raise ValueError()
        expected=str((Path(cfg.storage.live_path)/'immich/pgdata').resolve())
        if not any(mount.get('Type')=='bind' and str(Path(mount.get('Source','')).resolve())==expected and mount.get('Destination')=='/var/lib/postgresql/data' for mount in row.get('Mounts',[])):
            raise ValueError()
        return {"image_id": row["Image"], "image_name": row.get("Config", {}).get("Image", ""), "container": cfg.modules.immich.postgres_container}
    except (ValueError, KeyError, TypeError, IndexError) as exc:
        raise TransferError("The photo database must be running and its storage mount must match the configured library for a full backup. Reconnect it or explicitly choose a files-only external backup.", "immich_database_unavailable") from exc


def backup_coverage(sources, includes_database: bool) -> str:
    if includes_database:
        return "immich_full"
    return "immich_files_only" if isinstance(sources, (dict, list)) and "Immich" in sources else "files"


def preview_external(cfg: HubConfig, parent: str, name: str, *, files_only: bool = False) -> dict:
    sources = selected_sources(cfg)
    database = None if files_only else _database_identity(cfg)
    plans = {key: build_transfer_plan(cfg, str(source), parent, name, allow_stopped_containers=True, external_backup=True)
             for key, source in sources.items()}
    physical = resolve_physical_disks(parent)
    host_disks = resolve_physical_disks(str(Path(Path(parent).anchor)))
    if not physical or not host_disks or physical & host_disks:
        raise TransferError("Select a confirmed disk physically separate from the operating-system disk", "external_independent_disk_required")
    for source in sources.values():
        disks = resolve_physical_disks(str(source))
        if not disks or physical & disks:
            raise TransferError("Backup destination must be on a separate physical disk from every source", "external_independent_disk_required")
    control = _control_files()
    control_hashes = {}
    for key, path in control.items():
        if path.is_symlink() or path.stat().st_size > 20 * 1024**2:
            raise TransferError("A configuration file needs manual review before backup")
        control_hashes[key] = _hash_file(path)
    size = sum(plan["bytes"] for plan in plans.values())
    # SQL size cannot be inferred from the upload library. Reserve current DB
    # storage size plus a margin, then enforce actual free space during writing.
    database_bytes = 0
    if database:
        pgdata = Path(cfg.storage.live_path) / "immich" / "pgdata"
        for entry in inventory(pgdata):
            if not entry["directory"]:
                database_bytes += entry["signature"][3]
    control_bytes = sum(path.stat().st_size for path in control.values())
    total_entries = sum(len(plans[key]["entries"]) for key in plans) + len(control) + (1 if database else 0) + 16
    if total_entries > MAX_ENTRIES:
        raise TransferError("Select fewer files for a single backup")
    extra = database_bytes + control_bytes + 64 * 1024**2
    required = sum(plan["bytes"] for plan in plans.values()) + max(plan["required_bytes"] - plan["bytes"] for plan in plans.values()) + extra
    free = min(plan["free_bytes"] for plan in plans.values())
    if required > free:
        raise TransferError("Insufficient space for all selected data and the database allowance", "transfer_insufficient_space")
    fingerprint = {"sources": {key: plan["version"] for key, plan in plans.items()}, "control": control_hashes,
                   "database": database, "files_only": files_only, "config": cfg.model_dump(mode="json")}
    version = hashlib.sha256(json.dumps(fingerprint, sort_keys=True).encode()).hexdigest()
    return {"version": version, "destination": str(Path(parent) / name), "bytes": size,
            "required_bytes": required, "free_bytes": free, "database_size_is_estimate": bool(database),
            "files": sum(plan["files"] for plan in plans.values()), "sources": list(plans),
            "encrypted": False, "independent_disk": True, "backup_coverage": backup_coverage(sources, bool(database)), "_plans": plans,
            "_control_hashes": control_hashes, "_database": database, "_staging_bytes": extra}


def _write_private(path: Path, content: bytes) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())


def create_external(cfg: HubConfig, parent: str, name: str, version: str, *, files_only: bool = False) -> dict:
    progress("inspecting_external_backup")
    plan = preview_external(cfg, parent, name, files_only=files_only)
    if plan["version"] != version:
        raise TransferError("Backup conditions changed; inspect the proposal again")
    bundle = Path(plan["destination"])
    bundle.mkdir(mode=0o700)
    try:
        data = bundle / "data"
        data.mkdir(mode=0o700)
        for key, source in selected_sources(cfg).items():
            if inventory(source) != plan["_plans"][key]["entries"]:
                raise TransferError("A source changed before its backup started")
            copy_plan = build_transfer_plan(cfg, str(source), str(data), key,
                                            allow_stopped_containers=True, external_backup=True)
            execute_transfer(cfg, str(source), str(data), key, copy_plan["version"],
                             allow_stopped_containers=True, external_backup=True)
        for key, source in selected_sources(cfg).items():
            _idle(source, bundle, allow_stopped_containers=True, external_backup_config=cfg)
            if inventory(source) != plan["_plans"][key]["entries"]:
                raise TransferError("A backup source changed during the operation")
        progress("backing_up_configuration")
        _write_private(bundle / "metadata" / "hub-config.json", json.dumps(cfg.model_dump(mode="json"), ensure_ascii=True).encode())
        controls = _control_files()
        if controls.keys() != plan["_control_hashes"].keys():
            raise TransferError("The configuration file set changed during backup")
        for key, source in controls.items():
            content = source.read_bytes()
            if hashlib.sha256(content).hexdigest() != plan["_control_hashes"].get(key):
                raise TransferError("Configuration changed during backup")
            _write_private(bundle / "metadata" / key, content)
        if plan["_database"]:
            progress("backing_up_database")
            if _database_identity(cfg) != plan["_database"]:
                raise TransferError("The database container identity changed during backup")
            create_postgres_dump(cfg.modules.immich.postgres_container, bundle / "metadata" / "postgres.sql.gz")
        progress("verifying_external_backup")
        entries = inventory(bundle)
        files = {entry["path"]: _hash_file(bundle / entry["path"], entry["signature"]) for entry in entries if not entry["directory"]}
        manifest = {"format": 1, "complete": True, "created_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                    "sources": {key: str(path) for key, path in selected_sources(cfg).items()},
                    "database": plan["_database"], "files": files,
                    "directories": [entry["path"] for entry in entries if entry["directory"]],
                    "encrypted": False}
        assert_writable(cfg, bundle)
        if os.name == "posix":
            for entry in reversed(entries):
                if entry["directory"]:
                    fd = os.open(bundle / entry["path"], os.O_RDONLY | os.O_DIRECTORY)
                    try:
                        os.fsync(fd)
                    finally:
                        os.close(fd)
        _write_private(bundle / MANIFEST, json.dumps(manifest, ensure_ascii=True).encode())
        if os.name == "posix":
            for directory in (bundle, bundle.parent):
                fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
        verified = verify_external(bundle)
        return {**verified, "destination": str(bundle), "source_deleted": False}
    except Exception as exc:
        raise TransferError(f"External backup not confirmed; original files retained. Incomplete destination: {bundle}. {exc}") from exc


def verify_external(bundle: Path) -> dict:
    bundle = bundle.resolve(strict=True)
    if not any(bundle.is_relative_to(root) for root in data_roots()):
        raise TransferError("Choose a backup folder on a connected data disk")
    identity = filesystem_location(bundle)
    if not identity:
        raise TransferError("The backup filesystem cannot be identified")
    manifest_path = bundle / MANIFEST
    if manifest_path.is_symlink() or manifest_path.stat().st_size > 32 * 1024**2:
        raise TransferError("Invalid backup manifest")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict) or manifest.get("format") != 1 or manifest.get("complete") is not True or not isinstance(manifest.get("files"), dict) or not isinstance(manifest.get("directories"), list):
        raise TransferError("This is not a completed supported backup")
    if not all(isinstance(path, str) for path in manifest["directories"]):
        raise TransferError("Invalid backup directory manifest")
    entries = inventory(bundle)
    actual_files = {entry["path"] for entry in entries if not entry["directory"]}
    if actual_files != set(manifest["files"]) | {MANIFEST} or {entry["path"] for entry in entries if entry["directory"]} != set(manifest["directories"]):
        raise TransferError("The backup has missing or unexpected entries")
    for relative, checksum in manifest["files"].items():
        rel = PurePosixPath(relative)
        if rel.is_absolute() or ".." in rel.parts or "\\" in relative or (os.name != "posix" and ":" in relative) or relative in (".", MANIFEST):
            raise TransferError("The backup contains an unsafe path")
        if not isinstance(checksum, str) or len(checksum) != 64 or _hash_file(bundle / relative) != checksum:
            raise TransferError(f"Backup checksum mismatch: {relative}")
    if filesystem_location(bundle) != identity:
        raise TransferError("The backup disk disconnected during verification")
    database_included = bool(manifest.get("database"))
    if database_included and "metadata/postgres.sql.gz" not in actual_files:
        raise TransferError("The backup is missing its declared database dump")
    return {"verified": True, "files": len(manifest["files"]), "database_included": database_included, "encrypted": False,
            "backup_coverage": backup_coverage(manifest.get("sources"), database_included)}


def restore_external(cfg: HubConfig, source: str, parent: str, name: str, version: str) -> dict:
    progress("verifying_external_backup")
    verify_external(Path(source))
    result = execute_transfer(cfg, source, parent, name, version, allow_stopped_containers=True)
    verified = verify_external(Path(result["destination"]))
    return {**result, **verified, "staged_only": True, "live_configuration_changed": False}
