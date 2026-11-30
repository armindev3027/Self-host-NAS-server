#!/usr/bin/env python3
"""Config-driven disk-to-disk backup & PostgreSQL mirror script."""

from __future__ import annotations

import datetime
import fnmatch
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

try:
    import fcntl
except ImportError:  # Allows offline policy tests on Windows; execution remains Linux-only.
    fcntl = None

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.services.path_safety import require_disjoint_paths
from app.config import HubConfig
from app.operations import progress, serialized, subprocess_lock_options
from app.services.protected_storage import assert_writable, validate_managed_scopes, storage_pool_available, verify_pool_identities
from app.services import mirror_status
from app.services.disk_service import check_backup_isolation
from app.services.database_snapshot import create_postgres_dump
from app.services.capacity_guard import require_capacity
from app.services.monitored_command import run_monitored
from app.services.backup_quiescence import quiet_writers
from app.services.external_backup import has_immich_data, _database_identity
from app.services.notification_center import add_notification
from app.services.notifications import send_alert_notification
from app.services.atomic_file import replace_bytes

import yaml

CONFIG_PATH = os.environ.get("SELFHOST_NAS_CONFIG", "/etc/selfhost-nas/config.yaml")
NOTIF_FILE = Path(os.environ.get("SELFHOST_NAS_NOTIF_FILE", "/etc/selfhost-nas/notifications.jsonl"))
LOCK_FILE = "/run/nas-mirror.lock"


def run_process(*args, **kwargs):
    return subprocess.run(*args, **kwargs, **subprocess_lock_options())


def backup_write_check(cfg, path, requested_bytes=0):
    verify_pool_identities(cfg)
    require_capacity(cfg,path,requested_bytes)


def load_config() -> dict[str, Any]:
    with open(CONFIG_PATH, "r", encoding="utf-8") as fh:
        return HubConfig.model_validate(yaml.safe_load(fh) or {}).model_dump(mode="json")


def log(msg: str, log_file: Path) -> None:
    line = f"[{datetime.datetime.now():%Y-%m-%d %H:%M:%S}] {msg}"
    print(line, flush=True)
    log_file.parent.mkdir(parents=True, exist_ok=True)
    with log_file.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def run_checked(cmd: list[str], log_file: Path | None = None) -> subprocess.CompletedProcess[str]:
    if log_file:
        with log_file.open("a", encoding="utf-8") as fh:
            proc = run_process(cmd, stdout=fh, stderr=subprocess.STDOUT, text=True, check=False)
    else:
        proc = run_process(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"Command failed ({proc.returncode}): {' '.join(cmd)}")
    return proc


def check_mount(path_str: str) -> bool:
    if not path_str or not os.path.isdir(path_str):
        return False
    res = run_process(["mountpoint", "-q", path_str], check=False)
    return res.returncode == 0


def prune_old_files(directory: Path, pattern: str, keep: int, *, current: Path) -> None:
    if keep < 1:
        raise ValueError("At least one backup version must be retained")
    files = sorted(directory.glob(pattern), key=lambda p: p.stat().st_mtime, reverse=True)
    if current.parent!=directory or current not in files or current.is_symlink():
        raise RuntimeError('Current backup snapshot is missing; retention was not applied')
    # A wall-clock correction must never evict the successfully published run.
    retained={current,*[path for path in files if path!=current][:keep-1]}
    for old in files:
        if old in retained:continue
        old.unlink(missing_ok=True)


def dump_postgres(container: str, db_dir: Path, log_file: Path, *, run_id: str) -> Path:
    running = run_process(
        ["docker", "ps", "--format", "{{.Names}}"],
        capture_output=True, text=True, check=False,
    )
    if container not in running.stdout.splitlines():
        raise RuntimeError(f"PostgreSQL container '{container}' is not running.")

    stamp = f"{datetime.datetime.now():%Y-%m-%d_%H%M%S_%f}"
    db_dir.mkdir(parents=True, exist_ok=True)
    target = db_dir / f"immich-postgres-{stamp}-{run_id}.sql.gz"
    create_postgres_dump(container, target)
    os.chmod(target, 0o600)
    log(f"PostgreSQL dump verified -> {target.name}", log_file)
    return target


def _is_excluded(rel_posix: str, name: str, excludes: list[str]) -> bool:
    for pat in excludes:
        clean = pat.strip("/")
        if not clean:
            continue
        if fnmatch.fnmatch(rel_posix, clean) or fnmatch.fnmatch(name, clean) or fnmatch.fnmatch("/" + rel_posix, pat):
            return True
    return False


def _source_tree_digest(root: Path, excludes: list[str]) -> dict[str, tuple[int, int, int, int, int]]:
    snapshot: dict[str, tuple[int, int, int, int, int]] = {}
    stack: list[Path] = [root]
    while stack:
        cur = stack.pop()
        with os.scandir(cur) as it:
            for entry in it:
                full = Path(entry.path)
                rel = full.relative_to(root).as_posix()
                if _is_excluded(rel, entry.name, excludes):
                    continue
                st = entry.stat(follow_symlinks=False)
                snapshot[rel] = (st.st_mode, st.st_size, st.st_mtime_ns, st.st_ctime_ns, st.st_ino)
                if entry.is_dir(follow_symlinks=False):
                    stack.append(full)
    return snapshot


def estimate_mirror_space(src: str, dst: str, backup_dir: str, excludes: list[str]):
    if not os.path.isdir(src):
        raise RuntimeError(f"Required backup source is missing: {src}")
    require_disjoint_paths(src, dst, backup_dir)
    before = _source_tree_digest(Path(src), excludes)
    preview = ["rsync", "-a", "--checksum", "--dry-run", "--stats"]
    for pattern in excludes:
        preview.extend(["--exclude", pattern])
    # Dry run does not create its destination. Parent existence is confirmed by
    # the mounted-pool guard in main; isolated tests use temporary directories.
    preview_target = Path(dst)
    if not preview_target.parent.exists():
        ancestor = preview_target.parent
        while not ancestor.exists() and ancestor != ancestor.parent:
            ancestor = ancestor.parent
        preview_target = ancestor / f".nas-dry-run-{secrets.token_hex(8)}"
    preview.extend([src.rstrip("/") + "/", str(preview_target).rstrip("/") + "/"])
    checked = run_process(preview, capture_output=True, text=True, timeout=3600, env={**os.environ, "LC_ALL": "C"})
    match = re.search(r"Total transferred file size:\s*([\d,]+) bytes", checked.stdout)
    if checked.returncode != 0 or not match:
        raise RuntimeError("Could not estimate required mirror space; no copy was started")
    transferred = int(match.group(1).replace(",", ""))
    return before, transferred + max(64 * 1024**2, transferred // 20)


def rsync_mirror(src: str, dst: str, backup_dir: str, excludes: list[str], log_file: Path, *, plan=None) -> None:
    before, required = plan if plan is not None else estimate_mirror_space(src, dst, backup_dir, excludes)
    require_disjoint_paths(src, dst, backup_dir)
    if _source_tree_digest(Path(src), excludes) != before:
        raise RuntimeError("Source changed after the space estimate; no copy was started")
    cfg = HubConfig.model_validate(load_config())
    backup_write_check(cfg, Path(dst), required)
    Path(dst).mkdir(parents=True, exist_ok=True)
    Path(backup_dir).mkdir(parents=True, exist_ok=True)
    cmd = ["rsync", "-a", "--checksum", "--fsync", "--delete", "--backup", f"--backup-dir={backup_dir}"]
    for pattern in excludes:
        cmd.extend(["--exclude", pattern])
    cmd.extend([src.rstrip("/") + "/", dst.rstrip("/") + "/"])
    copied = run_monitored(cmd, lambda: backup_write_check(cfg, Path(dst)), timeout=12 * 3600)
    if copied.returncode:
        raise RuntimeError(copied.stderr.strip() or "Mirror copy failed")
    if _source_tree_digest(Path(src), excludes) != before:
        raise RuntimeError("Source changed during backup; completion cannot be confirmed")
    verify = ["rsync", "-anrc", "--delete", "--itemize-changes"]
    for pattern in excludes:
        verify.extend(["--exclude", pattern])
    verify.extend([src.rstrip("/")+"/", dst.rstrip("/")+"/"])
    checked = run_monitored(verify, lambda: backup_write_check(cfg, Path(dst)), timeout=12*3600)
    if checked.returncode or checked.stdout.strip() or _source_tree_digest(Path(src), excludes) != before:
        raise RuntimeError("Mirror checksum verification did not confirm an unchanged complete copy")


def archive_configs(sys_dir: Path, log_file: Path, *, run_id: str) -> Path:
    stamp = f"{datetime.datetime.now():%Y-%m-%d_%H%M%S_%f}"
    sys_dir.mkdir(parents=True, exist_ok=True)
    fd, temporary_name = tempfile.mkstemp(prefix=".system-configs-", suffix=".tar.gz", dir=sys_dir)
    os.close(fd)
    tmp_tar = Path(temporary_name)
    targets = [p for p in ["/etc", "/var/lib/casaos", "/usr/local/bin", "/opt/selfhost-nas"] if os.path.exists(p)]
    cmd = [
        "tar",
        "--exclude=*/node_modules/*",
        "--exclude=*/.venv/*",
        "--exclude=*/__pycache__/*",
        "-czf", str(tmp_tar),
        *targets,
    ]
    try:
        cfg = HubConfig.model_validate(load_config())
        proc = run_monitored(cmd, lambda: backup_write_check(cfg, sys_dir), timeout=3600)
    except Exception:
        tmp_tar.unlink(missing_ok=True)
        raise
    if proc.returncode == 1:
        warnings = [ln.strip() for ln in proc.stderr.splitlines() if ln.strip()]
        allowed_warn = all(("file changed as we read it" in ln or "Removing leading" in ln) for ln in warnings)
        if not allowed_warn:
            tmp_tar.unlink(missing_ok=True)
            raise RuntimeError(f"Config tar failed ({proc.returncode}): {proc.stderr.strip()}")
    elif proc.returncode != 0:
        tmp_tar.unlink(missing_ok=True)
        raise RuntimeError(f"Config tar failed ({proc.returncode}): {proc.stderr.strip()}")
    os.chmod(tmp_tar, 0o600)
    run_process(["gzip", "-t", str(tmp_tar)], check=True)
    sys_dir.mkdir(parents=True, exist_ok=True)
    final_tar = sys_dir / f"system-configs-{stamp}-{run_id}.tar.gz"
    shutil.move(str(tmp_tar), str(final_tar))
    os.chmod(final_tar, 0o600)
    return final_tar


def prune_deleted_archive(del_root: Path, days: int) -> None:
    if not del_root.is_dir():
        return
    run_process(
        ["find", str(del_root), "-mindepth", "2", "-maxdepth", "2", "-type", "d", f"-mtime", f"+{days}", "-exec", "rm", "-rf", "{}", "+"],
        check=False,
    )
    run_process(["find", str(del_root), "-mindepth", "2", "-type", "d", "-empty", "-delete"], check=False)


def _append_notif_event(severity: str, title_en: str, title_fa: str, detail: str) -> None:
    try:
        os.environ.setdefault("SELFHOST_NAS_NOTIF_FILE", str(NOTIF_FILE))
        add_notification(
            None,
            category="backups",
            severity="error" if severity == "error" else "resolved",
            code=f"backup_run_{severity}",
            title_en=title_en,
            title_fa=title_fa,
            detail_en=detail,
            detail_fa=detail,
            source="backup_mirror",
            dispatch_external=False,
        )
    except Exception:
        pass


def _dispatch_external(cfg: dict[str, Any], title: str, message: str) -> None:
    try:
        hub_cfg = HubConfig.model_validate(cfg)
        send_alert_notification(hub_cfg, title, message)
    except Exception:
        pass


def send_failure_alert(cfg: dict[str, Any], message: str) -> None:
    _append_notif_event(
        "error",
        "Scheduled mirror backup failed",
        "اجرای بکاپ آینه‌ای با خطا متوقف شد",
        message,
    )
    notif = cfg.get("notifications") or {}
    if notif.get("notify_on_backup_fail", True):
        _dispatch_external(cfg, "🚨 Backup Failed", message)


def send_success_alert(cfg: dict[str, Any], message: str) -> None:
    _append_notif_event(
        "resolved",
        "Scheduled mirror backup completed",
        "بکاپ آینه‌ای با موفقیت کامل شد",
        message,
    )
    notif = cfg.get("notifications") or {}
    if notif.get("notify_on_backup_success", False):
        _dispatch_external(cfg, "✅ Backup Completed", message)


@serialized("backup", wait_for_backup_request=True)
def main() -> int:
    if fcntl is None:
        raise RuntimeError("Scheduled backups require Linux file locking")
    cfg = load_config()
    mirror = cfg.get("modules", {}).get("mirror_backup", {})
    log_file = Path(mirror.get("log_file", "/var/log/nas-mirror.log"))

    with open(LOCK_FILE, "w", encoding="utf-8") as lock_fh:
        try:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            log("ERROR: Another backup run is already in progress.", log_file)
            return 1

        if not mirror.get("enabled", True):
            log("Mirror backup module disabled in config.", log_file)
            return 0

        storage = cfg.get("storage", {})
        live_path = storage.get("live_path", "")
        backup_path = storage.get("backup_path", "")
        subpool_ok = bool(storage.get("single_disk_mode")) or live_path.startswith("/srv/")
        live_ready = check_mount(live_path) or storage_pool_available(live_path, single_disk=subpool_ok)
        if not live_ready or not check_mount(backup_path):
            msg = f"ERROR: Required mountpoint missing (live={live_path}, backup={backup_path})."
            log(msg, log_file)
            send_failure_alert(cfg, msg)
            return 1

        try:
            hub_cfg = HubConfig.model_validate(cfg)
            validate_managed_scopes(hub_cfg)
            progress("checking_storage")
            isolation = check_backup_isolation(live_path, backup_path)
            if not isolation["isolated"]:
                raise RuntimeError("Cannot confirm live and backup pools are on separate physical disks")
            log("=== Starting Scheduled NAS Backup Run ===", log_file)
            date_tag = f"{datetime.datetime.now():%Y-%m-%d}"
            archive_tag = f"{date_tag}/run_{datetime.datetime.now():%H%M%S}_{secrets.token_hex(4)}"
            bk_root = Path(mirror.get("backup_root") or Path(backup_path) / "Server_Backups")
            assert_writable(hub_cfg, bk_root)
            if not bk_root.resolve().is_relative_to(Path(backup_path).resolve()):
                raise RuntimeError("Backup root must be inside the mounted backup pool")
            require_disjoint_paths(live_path, bk_root)
            del_root = bk_root / "_Deleted_Archive"
            verify_pool_identities(hub_cfg)
            datasets = []
            immich_required = has_immich_data(hub_cfg)
            immich = hub_cfg.modules.immich
            upload_src = Path(live_path) / immich.upload_subpath
            if immich_required:
                datasets.append(("Immich", upload_src, bk_root / "Immich_Mirror_Backup", del_root / "Immich" / archive_tag, ["backups/immich-postgres-latest.sql.gz"]))

            filebrowser_enabled = hub_cfg.modules.filebrowser.enabled
            for name, required, excludes in (
                ("CloudData", filebrowser_enabled or hub_cfg.modules.samba.enabled, []),
                ("appdata", filebrowser_enabled, ["*/tmp/*"]),
            ):
                source = Path(live_path) / name
                if required or source.exists():
                    datasets.append((name, source, bk_root / "CloudData_Mirror" / name, del_root / "CloudData" / archive_tag / name, excludes))

            pc_path = hub_cfg.storage.pc_data_path
            if hub_cfg.modules.mirror_backup.include_pc_data:
                if not pc_path or not check_mount(pc_path):
                    raise RuntimeError("PC backup is enabled but its source pool is not mounted")
                datasets.append(("PC_Data", Path(pc_path), bk_root / "PC_Data_Mirror", del_root / "PC_Data" / archive_tag, ["lost+found"]))

            watch_slugs: set[str] = set()
            for watch in hub_cfg.storage.custom_watch_dirs:
                if not watch.backup_to_mirror:
                    continue
                name = re.sub(r"[^A-Za-z0-9_-]", "_", watch.name or "custom")[:32] or "custom"
                if name.casefold() in watch_slugs:
                    raise RuntimeError("Watched backup folder identifiers collide; rename them before retrying")
                watch_slugs.add(name.casefold())
                if not watch.path or not os.path.isdir(watch.path):
                    raise RuntimeError(f"Required watched backup source is missing: {name}")
                require_disjoint_paths(watch.path, bk_root)
                datasets.append((f"watch_{name}", Path(watch.path), bk_root / "Custom_Watch_Mirror" / name, del_root / "CloudData" / archive_tag / f"_watch_{name}", ["lost+found"]))

            if not datasets:
                raise RuntimeError("No enabled data sources are configured for backup")
            snapshots = {}
            with quiet_writers(hub_cfg, (source for _, source, _, _, _ in datasets), bk_root):
                if immich_required:
                    _database_identity(hub_cfg)
                progress("estimating_mirror_space")
                plans = [
                    estimate_mirror_space(str(source), str(destination), str(archive), excludes)
                    for _, source, destination, archive, excludes in datasets
                ]
                backup_write_check(hub_cfg, bk_root, sum(required for _, required in plans))
                generation = mirror_status.begin(bk_root)
                if immich_required:
                    progress("database_snapshot")
                    snapshots["Immich_DB"] = dump_postgres(
                        immich.postgres_container, bk_root / "Immich_DB", log_file, run_id=generation["run_id"]
                    )

                for (name, source, destination, archive, excludes), plan in zip(datasets, plans, strict=True):
                    progress(f"copying_{name.lower()}")
                    log(f"Mirroring {name}...", log_file)
                    rsync_mirror(str(source), str(destination), str(archive), excludes, log_file, plan=plan)

                if immich_required:
                    latest = upload_src / "backups" / "immich-postgres-latest.sql.gz"
                    db = snapshots["Immich_DB"]
                    if latest.parent.resolve() != latest.parent.absolute():
                        raise RuntimeError("Review the redirected Immich backup folder before publishing the latest dump")
                    assert_writable(hub_cfg, latest)
                    backup_write_check(hub_cfg, latest, db.stat().st_size + 1024**2)
                    latest.parent.mkdir(parents=True, exist_ok=True)
                    replace_bytes(latest, db.read_bytes(), 0o600)

                progress("config_snapshot")
                snapshots['System_Configs']=archive_configs(bk_root / "System_Configs", log_file, run_id=generation['run_id'])
            verify_pool_identities(hub_cfg)
            mirror_status.complete(bk_root,generation,immich_required,snapshots)
            # Retention runs only after the new generation and writer resumption
            # are confirmed. Failed copies must not prune prior snapshots.
            for folder,current in snapshots.items():
                pattern,keep=('system-configs-*.tar.gz',int(mirror.get('sys_configs_keep',7))) if folder=='System_Configs' else ('immich-postgres-*.sql.gz',int(mirror.get('db_dumps_keep',15)))
                prune_old_files(bk_root/folder,pattern,keep,current=current)
            prune_deleted_archive(del_root, int(mirror.get("retention_days", 30)))
            log("=== Scheduled NAS Backup Run Completed Successfully ===", log_file)
            coverage = [name for name, *_ in datasets] + list(snapshots)
            send_success_alert(cfg, f"{', '.join(coverage)} synced ({date_tag})")
            return 0
        except Exception as exc:
            err_msg = f"ERROR: {exc}"
            log(err_msg, log_file)
            send_failure_alert(cfg, err_msg)
            raise


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(f"[FATAL] {exc}", file=sys.stderr)
        sys.exit(1)
