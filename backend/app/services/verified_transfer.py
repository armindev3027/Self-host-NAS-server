"""Copy personal data to a fresh private folder; never remove or switch sources.

This is an offline file import, not a live database snapshot or a partition tool.
Symlinks, special files and nested mounts need manual review instead of guesses.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import uuid
from pathlib import Path, PurePosixPath

from ..config import HubConfig
from ..operations import progress, state_dir
from .backup_quiescence import clean_writer_stop, owns_compose_writer
from .disk_service import list_candidate_mounts
from .immich_profile import SERVER_IMAGE
from .path_safety import require_disjoint_paths
from .protected_storage import (assert_writable, current_mount_aliases, filesystem_location,
                                storage_pool_available, verify_pool_identities)
from .runner import run_cmd
from .capacity_guard import require_capacity

GIB = 1024 ** 3
MAX_ENTRIES = 100_000


class TransferError(ValueError):
    def __init__(self, message: str, code: str = "transfer_review_required"):
        super().__init__(message)
        self.code = code


def data_roots() -> list[Path]:
    roots = [Path(m["target"]).resolve() for m in list_candidate_mounts()]
    roots.extend(Path(p) for p in ("/home", "/srv/selfhost-nas") if Path(p).is_dir())
    return list(dict.fromkeys(p for p in roots if p != Path(p.anchor)))


def _signature(info) -> list[int]:
    # Windows stat/fstat expose different creation-time semantics. Linux ctime
    # is the metadata-change counter used by the supported production target.
    return [info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns if os.name == "posix" else 0]


def inventory(root: Path) -> list[dict]:
    """Bounded metadata scan. Reject unsupported entries before creating anything."""
    initial = root.lstat()
    if not stat.S_ISDIR(initial.st_mode) and not stat.S_ISREG(initial.st_mode):
        raise TransferError("Only ordinary files and folders can be copied; links and special files need review")
    for mount in current_mount_aliases():
        raw = mount.get("target")
        if raw and Path(raw).resolve() != root and Path(raw).resolve().is_relative_to(root):
            raise TransferError("The source contains a nested mounted filesystem; copy it separately")
    entries = []
    pending = [(root, ".")]
    while pending:
        path, relative = pending.pop()
        info = path.lstat()
        if info.st_dev != initial.st_dev or not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
            raise TransferError("Links, special files or another filesystem were found; no automatic copy is allowed")
        directory = stat.S_ISDIR(info.st_mode)
        entries.append({"path": relative, "directory": directory, "signature": _signature(info)})
        if len(entries) > MAX_ENTRIES:
            raise TransferError("This selection is too large to inspect safely; select smaller subfolders")
        if directory:
            with os.scandir(path) as children:
                for child in children:
                    if len(entries) + len(pending) >= MAX_ENTRIES:
                        raise TransferError("This selection has too many entries; select smaller subfolders")
                    rel = child.name if relative == "." else f"{relative}/{child.name}"
                    pending.append((Path(child.path), rel))
    return sorted(entries, key=lambda entry: entry["path"])


def _is_backup_immich_mount(cfg: HubConfig, container: dict, mount: dict, source: Path) -> bool:
    from .stack_orchestrator import get_stacks_dir

    if not cfg.storage.live_path:
        return False
    library = Path(cfg.storage.live_path) / cfg.modules.immich.upload_subpath
    return (
        source == library
        and mount.get("Type") == "bind"
        and mount.get("Source") == str(library)
        and mount.get("Destination") == "/data"
        and container.get("Name") == f"/{cfg.modules.immich.server_container}"
        and container.get("Config", {}).get("Image") == SERVER_IMAGE
        and owns_compose_writer(container, "immich", get_stacks_dir() / "immich")
    )


def _idle(
    source: Path, destination: Path, *, allow_stopped_containers: bool = False,
    external_backup_config: HubConfig | None = None,
) -> None:
    containers = run_cmd(["docker", "ps", "-aq"], timeout=10)
    if containers.returncode != 0:
        raise TransferError("Cannot inspect application access; check Docker before copying")
    if containers.stdout.strip():
        inspected = run_cmd(["docker", "inspect", *containers.stdout.split()], timeout=15)
        try:
            if inspected.returncode != 0:
                raise ValueError()
            rows = json.loads(inspected.stdout)
            if not isinstance(rows, list) or len(rows) != len(containers.stdout.split()):
                raise ValueError()
            for container in rows:
                if not isinstance(container.get("Mounts"), list):
                    raise ValueError()
                for mount in container["Mounts"]:
                    if mount.get("Source"):
                        p = Path(mount["Source"]).resolve()
                        if any(p.is_relative_to(t) or t.is_relative_to(p) for t in (source, destination)):
                            state = container.get("State", {})
                            backup_immich = (
                                allow_stopped_containers
                                and external_backup_config is not None
                                and _is_backup_immich_mount(external_backup_config, container, mount, source)
                            )
                            if backup_immich:
                                if (state.get("Status") == "exited" and not state.get("Restarting")
                                        and not state.get("Paused") and not state.get("Dead") and clean_writer_stop(container)):
                                    continue
                                if state.get("Running") is True:
                                    raise TransferError(
                                        "Stop the Immich server in Services and leave PostgreSQL running for a full backup.",
                                        "backup_immich_running",
                                    )
                                raise TransferError(
                                    "Immich did not stop cleanly. Check its status and logs in Services before retrying.",
                                    "backup_immich_stop_unconfirmed",
                                )
                            if allow_stopped_containers and state.get("Running") is False and state.get("ExitCode") == 0 and state.get("OOMKilled") is False:
                                continue
                            raise TransferError("An existing container references this area; copying active application data is not supported", "transfer_application_active")
        except (ValueError, TypeError, AttributeError, KeyError) as exc:
            if isinstance(exc, TransferError):
                raise
            raise TransferError("Cannot verify container access; copying was stopped") from exc
    samba = run_cmd(["systemctl", "is-active", "smbd.service"], timeout=5)
    if samba.returncode not in (3, 4) or samba.stdout.strip() not in ("inactive", "failed", "unknown"):
        raise TransferError("Stop Samba before copying previous data, so network clients cannot change the files", "transfer_samba_active")


def build_transfer_plan(
    cfg: HubConfig, source_raw: str, parent_raw: str, name: str, *,
    allow_stopped_containers: bool = False, guard_parent: bool = False, external_backup: bool = False,
) -> dict:
    if not name or name in (".", "..") or len(name) > 64 or any(c in name for c in '/\\\r\n\x00:'):
        raise TransferError("Choose a simple new folder name without path separators")
    if not Path(source_raw).is_absolute() or not Path(parent_raw).is_absolute():
        raise TransferError("Choose absolute source and destination paths")
    if any(c in source_raw + parent_raw for c in "\r\n\x00"):
        raise TransferError("Invalid storage path")
    if Path(source_raw).is_symlink() or Path(parent_raw).is_symlink():
        raise TransferError("Choose the original folder instead of a symbolic link")
    source = Path(source_raw).resolve(strict=True)
    parent = Path(parent_raw).resolve(strict=True)
    roots = data_roots()
    if not any(source.is_relative_to(root) for root in roots) or not any(parent.is_relative_to(root) for root in roots):
        raise TransferError("Choose source and destination on the available data locations")
    if not parent.is_dir():
        raise TransferError("The destination parent must be an existing folder")
    destination = parent / name
    require_disjoint_paths(source, destination)
    if os.path.lexists(destination):
        raise TransferError("The destination already exists; choose a new folder name. Existing copies are never overwritten", "transfer_destination_exists")
    verify_pool_identities(cfg)
    assert_writable(cfg, destination)
    source_fs, target_fs = filesystem_location(source), filesystem_location(parent)
    if not source_fs or not target_fs:
        raise TransferError("Source or destination filesystem identity could not be confirmed", "transfer_storage_unavailable")
    if source_fs["uuid"] == target_fs["uuid"]:
        original_area = PurePosixPath(source_fs["path"])
        target_area = PurePosixPath(target_fs["path"]) / name
        if original_area.is_relative_to(target_area) or target_area.is_relative_to(original_area):
            raise TransferError("Source and destination overlap through a filesystem alias; choose a separate area")
    os_fallback = cfg.storage.single_disk_mode and Path(cfg.storage.live_path).resolve() == Path("/srv/selfhost-nas").resolve() and parent.is_relative_to(Path("/srv/selfhost-nas").resolve())
    if not storage_pool_available(str(parent)) and not (os_fallback and storage_pool_available(cfg.storage.live_path, single_disk=True)):
        raise TransferError("The destination data filesystem is unavailable or unsupported", "transfer_storage_unavailable")
    _idle(source, parent if guard_parent else destination, allow_stopped_containers=allow_stopped_containers,
          external_backup_config=cfg if external_backup else None)
    entries = inventory(source)
    size = sum(e["signature"][3] for e in entries if not e["directory"])
    os_allowance = cfg.storage.system_reserve_gb * GIB if parent.stat().st_dev == Path(parent.anchor).stat().st_dev else 0
    allowance = os_allowance + max(64 * 1024 ** 2, size // 20, len(entries) * 4096)
    free = shutil.disk_usage(parent).free
    if free < size + allowance:
        raise TransferError("There is not enough destination space including safety allowance; no files were copied", "transfer_insufficient_space")
    fingerprint = {"source": str(source), "destination": str(destination), "source_fs": source_fs,
                   "target_fs": target_fs, "parent": _signature(parent.stat())[:3], "entries": entries}
    version = hashlib.sha256(json.dumps(fingerprint, sort_keys=True).encode()).hexdigest()
    return {"version": version, "source": str(source), "destination": str(destination), "bytes": size,
            "files": sum(not e["directory"] for e in entries), "folders": sum(e["directory"] for e in entries),
            "free_bytes": free, "required_bytes": size + allowance, "source_deleted": False,
            "entries": entries, "_source_fs": source_fs, "_target_fs": target_fs}


def _read_file(path: Path, expected: list[int] | None = None):
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0))
    handle = os.fdopen(fd, "rb")
    if not stat.S_ISREG(os.fstat(fd).st_mode) or (expected and _signature(os.fstat(fd)) != expected):
        handle.close()
        raise TransferError("A source file changed during copying; completion cannot be confirmed")
    return handle


def _hash_file(path: Path, expected: list[int] | None = None) -> str:
    digest = hashlib.sha256()
    with _read_file(path, expected) as handle:
        initial = _signature(os.fstat(handle.fileno()))
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
        if _signature(os.fstat(handle.fileno())) != initial or _signature(path.lstat()) != initial:
            raise TransferError("A file changed during verification")
    return digest.hexdigest()


def execute_transfer(
    cfg: HubConfig, source: str, parent: str, name: str, version: str, *,
    allow_stopped_containers: bool = False, external_backup: bool = False,
) -> dict:
    progress("inspecting_transfer")
    plan = build_transfer_plan(cfg, source, parent, name, allow_stopped_containers=allow_stopped_containers,
                               external_backup=external_backup)
    if plan["version"] != version:
        raise TransferError("The source or storage conditions changed; inspect the proposal again before copying")
    source_path, destination = Path(plan["source"]), Path(plan["destination"])
    entries = plan["entries"]
    checksums = {}
    verified_destination_signatures = {}
    # Exclusive mkdir is the commitment point. On any failure keep the partial
    # folder for review, never reuse it and never delete any original file.
    destination.mkdir(mode=0o700)
    try:
        root_identity = destination.stat()
        progress("copying_files")
        for entry in entries:
            relative = entry["path"]
            target = destination / ("" if relative == "." and entry["directory"] else source_path.name if relative == "." else relative)
            if entry["directory"]:
                if target != destination:
                    target.mkdir(mode=0o700, parents=True, exist_ok=True)
                continue
            target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            assert_writable(cfg, target)
            if filesystem_location(Path(parent)) != plan["_target_fs"]:
                raise TransferError("The destination filesystem changed or disconnected")
            if (destination.stat().st_dev, destination.stat().st_ino) != (root_identity.st_dev, root_identity.st_ino):
                raise TransferError("The destination folder identity changed")
            digest = hashlib.sha256()
            src = source_path if relative == "." else source_path / relative
            with _read_file(src, entry["signature"]) as reader:
                fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
                with os.fdopen(fd, "wb") as writer:
                    for block in iter(lambda: reader.read(1024 * 1024), b""):
                        require_capacity(cfg, target.parent, len(block))
                        writer.write(block)
                        digest.update(block)
                    writer.flush()
                    timestamp_target = writer.fileno() if os.utime in os.supports_fd else target
                    os.utime(timestamp_target, ns=(entry["signature"][4], entry["signature"][4]))
                    os.fsync(writer.fileno())
                if _signature(os.fstat(reader.fileno())) != entry["signature"]:
                    raise TransferError("A source file changed during copying")
            checksums[target.relative_to(destination).as_posix()] = digest.hexdigest()
        progress("verifying_file_contents")
        for entry in entries:
            if entry["directory"]:
                continue
            relative = entry["path"]
            src = source_path if relative == "." else source_path / relative
            target_rel = source_path.name if relative == "." else relative
            expected_hash = checksums[target_rel]
            destination_signature = _signature((destination / target_rel).lstat())
            if destination_signature[3] != entry["signature"][3] or _hash_file(src, entry["signature"]) != expected_hash or _hash_file(destination / target_rel, destination_signature) != expected_hash:
                raise TransferError("File content verification failed; the copy is not confirmed")
            verified_destination_signatures[target_rel] = destination_signature
        if inventory(source_path) != entries:
            raise TransferError("The source changed during copying; the copy is not confirmed")
        copied = inventory(destination)
        expected_files = set(checksums)
        expected_dirs = {e["path"] for e in entries if e["directory"]} | {"."}
        if {e["path"] for e in copied if not e["directory"]} != expected_files or {e["path"] for e in copied if e["directory"]} != expected_dirs:
            raise TransferError("The destination contents changed during verification")
        if any(entry["signature"] != verified_destination_signatures[entry["path"]] for entry in copied if not entry["directory"]):
            raise TransferError("The destination changed after content verification")
        verify_pool_identities(cfg)
        assert_writable(cfg, destination)
        if filesystem_location(source_path) != plan["_source_fs"] or filesystem_location(Path(parent)) != plan["_target_fs"]:
            raise TransferError("A source or destination filesystem changed")
        _idle(source_path, destination, allow_stopped_containers=allow_stopped_containers,
              external_backup_config=cfg if external_backup else None)
        if os.name == "posix":
            for entry in reversed(copied):
                if entry["directory"]:
                    fd = os.open(destination / entry["path"], os.O_RDONLY | os.O_DIRECTORY)
                    try:
                        os.fsync(fd)
                    finally:
                        os.close(fd)
            fd = os.open(destination.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        progress("saving_transfer_report")
        report = {k: v for k, v in plan.items() if k != "entries" and not k.startswith("_")}
        report.update(verified=True, checksums=checksums, source_deleted=False)
        reports = state_dir() / "transfers"
        reports.mkdir(mode=0o700, parents=True, exist_ok=True)
        report_path = reports / f"{uuid.uuid4().hex}.json"
        with report_path.open("x", encoding="utf-8") as handle:
            if os.name == "posix":
                os.fchmod(handle.fileno(), 0o600)
            json.dump(report, handle, ensure_ascii=True)
            handle.flush()
            os.fsync(handle.fileno())
        if os.name == "posix":
            fd = os.open(reports, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        report.pop("checksums")
        report["report_path"] = str(report_path)
        return report
    except Exception as exc:
        raise TransferError(f"Copy not confirmed. Original files were retained. Partial destination: {destination}. {exc}") from exc
