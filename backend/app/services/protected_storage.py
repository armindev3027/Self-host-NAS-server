"""Protected user data is outside Hub-managed write and sharing scopes."""

from __future__ import annotations

import json
import os
import posixpath
import uuid
from pathlib import Path, PurePosixPath

from ..config import HubConfig, ProtectedPath
from .runner import run_cmd


class ProtectedDataError(ValueError):
    pass


class StorageIdentityError(ProtectedDataError):
    code = "storage_identity_changed"


class StorageIdentityReviewRequired(StorageIdentityError):
    code = "storage_identity_review_required"


POOL_ROLES = ("live", "pc_data", "backup")


def registered_pool_roles(cfg: HubConfig) -> list[str]:
    return [
        role for role in POOL_ROLES
        if getattr(cfg.storage, f"{role}_path") and getattr(cfg.storage, f"{role}_filesystem_uuid")
    ]


WRITERS = ("containers", "samba")


def pool_role_for_path(cfg: HubConfig, raw: str) -> str | None:
    """Return the configured pool whose mount path contains ``raw`` (longest match)."""
    target = posixpath.normpath(raw.strip()) if raw.strip() else ""
    best: tuple[str, str] | None = None
    for role in POOL_ROLES:
        base = getattr(cfg.storage, f"{role}_path").strip()
        if not base or not target:
            continue
        base = posixpath.normpath(base)
        inside = target == base or target.startswith(base.rstrip("/") + "/")
        if inside and (best is None or len(base) > len(best[1])):
            best = (role, base)
    return best[0] if best else None


def writer_pool_roles(cfg: HubConfig, writer: str) -> list[str]:
    """Pools a data writer can modify, so they must be present before it starts.

    Managed containers write only to the live pool, plus PC data through
    FileBrowser. Their backup-disk views (archive, Immich mirror) are read-only
    bind mounts, so a missing or full backup disk must not stop Docker. Samba
    needs every pool that holds one of its shares.
    """
    if writer not in WRITERS:
        raise ValueError(f"Unknown data writer: {writer}")
    roles = ["live"]
    if writer == "containers":
        if cfg.storage.pc_data_path and cfg.modules.filebrowser.enabled:
            roles.append("pc_data")
    else:
        if cfg.storage.pc_data_path:
            roles.append("pc_data")
        for share in cfg.modules.samba.shares:
            role = pool_role_for_path(cfg, share.path)
            if role:
                roles.append(role)
    return list(dict.fromkeys(roles))


def unregistered_pool_roles(cfg: HubConfig) -> list[str]:
    if not cfg.app.wizard_completed and not any(getattr(cfg.storage, f"{role}_filesystem_uuid") for role in POOL_ROLES):
        return []
    return [
        role for role in POOL_ROLES
        if getattr(cfg.storage, f"{role}_path")
        and not getattr(cfg.storage, f"{role}_filesystem_uuid")
        and (role != "backup" or cfg.modules.mirror_backup.enabled or cfg.storage.archive_path)
    ]


def overlaps(first, second) -> bool:
    return first.is_relative_to(second) or second.is_relative_to(first)


def filesystem_location(path: str | Path) -> dict | None:
    """Identify a location inside a filesystem, including bind mount aliases.

    Missing children are located from their nearest existing ancestor. The
    filesystem UUID avoids relying on /dev/sdX names or reboot-unstable st_dev.
    """
    target = Path(path).resolve()
    ancestor = target
    while not ancestor.exists() and ancestor != ancestor.parent:
        ancestor = ancestor.parent
    result = run_cmd(["findmnt", "-J", "-o", "TARGET,SOURCE,UUID,FSTYPE", "--target", str(ancestor)], timeout=5)
    if result.returncode != 0:
        return None


    try:
        rows = json.loads(result.stdout).get("filesystems", [])
        if len(rows) != 1:
            return None
        row = rows[0]
        mount = Path(row["target"]).resolve()
        fs_uuid = str(row.get("uuid") or "").strip()
        if not fs_uuid or not target.is_relative_to(mount):
            return None
        source = str(row.get("source") or "")
        prefix = source.rsplit("[", 1)[1][:-1] if "[" in source and source.endswith("]") else "/"
        relative = PurePosixPath(prefix) / target.relative_to(mount).as_posix()
        return {"uuid": fs_uuid, "path": str(relative), "mount": str(mount), "fstype": str(row.get("fstype") or "")}
    except (ValueError, KeyError, TypeError):
        return None


_VIRTUAL_NESTED_FSTYPES = {
    "overlay",
    "tmpfs",
    "proc",
    "sysfs",
    "devpts",
    "cgroup",
    "cgroup2",
    "mqueue",
    "nsfs",
    "devtmpfs",
    "autofs",
}


def current_mount_aliases() -> list[dict]:
    result = run_cmd(["findmnt", "-J", "-o", "TARGET,SOURCE,UUID,FSTYPE"], timeout=5)
    if result.returncode != 0:
        raise ProtectedDataError("Cannot inspect mounted filesystem aliases while data protection is enabled")
    try:
        rows = json.loads(result.stdout)["filesystems"]
        output = []
        def visit(nodes):
            for node in nodes:
                output.append(node)
                visit(node.get("children", []))
        visit(rows)
        return output
    except (ValueError, KeyError, TypeError) as exc:
        raise ProtectedDataError("Filesystem alias information could not be verified") from exc


def assert_writable(cfg: HubConfig, *paths: str | Path) -> None:
    if not cfg.storage.protected_paths:
        return
    for entry in cfg.storage.protected_paths:
        try:
            actual = Path(entry.resolved_path)
            identity = filesystem_location(actual)
            if not actual.exists() or Path(entry.path).resolve() != actual or actual.stat().st_ino != entry.inode or not identity or identity["uuid"] != entry.filesystem_uuid or identity["path"] != entry.filesystem_path:
                raise ProtectedDataError(f"Protected data is missing, renamed, or has a changed filesystem identity: {entry.label}. Review it before making changes")
        except OSError as exc:
            raise ProtectedDataError(f"Protected data cannot be inspected: {entry.label}") from exc
    aliases = current_mount_aliases()
    for raw in paths:
        if not str(raw):
            continue
        target = Path(raw).resolve()
        for entry in cfg.storage.protected_paths:
            if overlaps(target, Path(entry.path)) or overlaps(target, Path(entry.resolved_path)):
                raise ProtectedDataError(f"This operation overlaps protected data: {entry.label}")
        location = filesystem_location(target)
        if not location:
            raise ProtectedDataError("Cannot confirm filesystem identity while protected data is configured; this change has been stopped")
        for entry in cfg.storage.protected_paths:
            if location["uuid"] == entry.filesystem_uuid and overlaps(PurePosixPath(location["path"]), PurePosixPath(entry.filesystem_path)):
                raise ProtectedDataError(f"This operation overlaps protected data through a filesystem alias: {entry.label}")
        for mount in aliases:
            if not mount.get("target"):
                continue
            mount_target = Path(mount["target"]).resolve()
            if not mount_target.is_relative_to(target):
                continue
            if not mount.get("uuid"):
                fstype = str(mount.get("fstype") or "").strip().lower()
                if fstype in _VIRTUAL_NESTED_FSTYPES and mount_target != target:
                    continue
                raise ProtectedDataError("An unidentified nested filesystem is inside the selected write area")
            source = str(mount.get("source") or "")
            prefix = source.rsplit("[", 1)[1][:-1] if "[" in source and source.endswith("]") else "/"
            if any(mount["uuid"] == entry.filesystem_uuid and overlaps(PurePosixPath(prefix), PurePosixPath(entry.filesystem_path)) for entry in cfg.storage.protected_paths):
                raise ProtectedDataError("A nested mount exposes protected data inside the selected write area")


def assert_container_runtime_writable(cfg: HubConfig) -> None:
    if not cfg.storage.protected_paths:
        return
    result = run_cmd(["docker", "info", "--format", "{{.DockerRootDir}}"], timeout=5)
    path = result.stdout.strip()
    if result.returncode != 0 or not Path(path).is_absolute():
        raise ProtectedDataError("Docker's storage location could not be confirmed while data protection is enabled")
    assert_writable(cfg, path)


def storage_pool_available(raw: str, *, single_disk: bool = False, allow_create: bool = False) -> bool:
    path = Path(raw)
    if not raw or (not path.is_dir() and not allow_create):
        return False
    location = filesystem_location(path)
    if not location or location["fstype"] not in {"ext4", "xfs", "btrfs", "zfs"}:
        return False
    mount = Path(location["mount"]).resolve()
    if mount == Path(mount.anchor) and not (single_disk and path.resolve() == Path("/srv/selfhost-nas").resolve()):
        return False
    return run_cmd(["mountpoint", "-q", str(mount)], timeout=4).returncode == 0


def managed_scopes(cfg: HubConfig) -> list[Path]:
    """Include writable application mounts, not the entire parent data disk."""
    scopes: list[Path] = []
    if cfg.storage.live_path:
        live = Path(cfg.storage.live_path)
        scopes.append(live / ".nas_pool_ready")
        if cfg.modules.immich.enabled:
            scopes.append(live / "immich")
            scopes.append(live / cfg.modules.immich.upload_subpath)
        if cfg.modules.filebrowser.enabled:
            scopes.extend([live / "CloudData", live / "appdata"])
        if cfg.modules.samba.enabled:
            scopes.append(live / "CloudData")
    if cfg.storage.pc_data_path and (cfg.modules.samba.enabled or cfg.modules.filebrowser.enabled):
        scopes.append(Path(cfg.storage.pc_data_path))
    if cfg.storage.archive_path:
        scopes.append(Path(cfg.storage.archive_path))
    if cfg.modules.mirror_backup.enabled and cfg.modules.mirror_backup.backup_root:
        scopes.append(Path(cfg.modules.mirror_backup.backup_root))
    if cfg.modules.samba.enabled:
        scopes.extend(Path(share.path) for share in cfg.modules.samba.shares)
    return scopes


def validate_managed_scopes(cfg: HubConfig) -> None:
    verify_pool_identities(cfg)
    assert_writable(cfg, *managed_scopes(cfg))
    for watch in cfg.storage.custom_watch_dirs:
        if watch.backup_to_mirror:
            assert_writable(cfg, watch.path)


def verify_pool_identities(cfg: HubConfig, roles: list[str] | None = None) -> None:
    """Check registered pool identities; ``roles`` limits the check to those pools."""
    pending = unregistered_pool_roles(cfg)
    if pending:
        raise StorageIdentityReviewRequired(f"Confirm the original disks in Storage before writing data: {', '.join(pending)}")
    for role in registered_pool_roles(cfg):
        if roles is not None and role not in roles:
            continue
        raw = getattr(cfg.storage, f"{role}_path")
        expected = getattr(cfg.storage, f"{role}_filesystem_uuid")
        expected_path = getattr(cfg.storage, f"{role}_filesystem_path")
        location = filesystem_location(raw)
        if not location or location["uuid"] != expected or (expected_path and location["path"] != expected_path):
            raise StorageIdentityError(f"Storage identity changed or the original disk is missing: {role}. Reconnect it before writing data.")


def protect_existing_path(cfg: HubConfig, label: str, raw: str) -> ProtectedPath:
    path = Path(raw)
    if not path.is_absolute() or any(ch in raw for ch in ("\r", "\n", "\x00")):
        raise ValueError("Choose an absolute existing file or folder path")
    resolved = path.resolve(strict=True)
    if not resolved.is_dir() and not resolved.is_file():
        raise ValueError("Only existing regular files and folders can be protected")
    if os.name == "posix":
        roots = [Path(root).resolve() for root in ("/mnt", "/media", "/srv", "/data", "/home", os.environ.get("SELFHOST_NAS_MNT_BASE", "/mnt"))]
        if not any(resolved.is_relative_to(root) for root in roots):
            raise ValueError("Operating-system and application configuration locations cannot be enrolled as personal data")
    if any(overlaps(resolved, Path(entry.resolved_path)) for entry in cfg.storage.protected_paths):
        raise ValueError("This location is already covered by a protected area")
    if len(cfg.storage.protected_paths) >= 64:
        raise ValueError("Use at most 64 protected areas; protect a parent folder to cover its children")
    location = filesystem_location(resolved)
    if not location:
        raise ValueError("Filesystem identity could not be confirmed; connect and mount the data disk first")
    stat = resolved.stat()
    entry = ProtectedPath(id=uuid.uuid4().hex, label=label, path=str(path), resolved_path=str(resolved), filesystem_uuid=location["uuid"], filesystem_path=location["path"], device_id=stat.st_dev, inode=stat.st_ino)
    proposed = cfg.model_copy(deep=True)
    proposed.storage.protected_paths.append(entry)
    # Existing application mounts/shares would let clients write into the area.
    # Do not claim protection until those conflicts have been removed explicitly.
    if cfg.app.wizard_completed or cfg.modules.immich.managed_by_hub or cfg.modules.filebrowser.managed_by_hub:
        validate_managed_scopes(proposed)
    return entry


def assert_device_change_allowed(cfg: HubConfig, drive: dict, topology: dict) -> None:
    if not cfg.storage.protected_paths:
        return
    protected_uuids = {entry.filesystem_uuid for entry in cfg.storage.protected_paths}
    known = {v.get("uuid") for v in topology.get("volumes", []) if v.get("uuid")}
    if not protected_uuids.issubset(known):
        raise ProtectedDataError("A protected filesystem is disconnected or cannot be identified; disk preparation is blocked")
    if any(v.get("uuid") in protected_uuids for v in drive.get("volumes", [])):
        raise ProtectedDataError("This disk contains protected data")
