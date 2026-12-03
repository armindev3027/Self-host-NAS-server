"""Backup mirror monitoring, scheduling, pruning, and content verification."""

from __future__ import annotations

import datetime
import hashlib
import os
import re
import shutil
import tarfile
import tempfile
import threading
import time
import uuid
from collections import deque
from pathlib import Path
from typing import Any

from ..config import HubConfig, get_config_path, load_config, save_config, save_managed_config
from ..operations import latest_operation, operation_history, progress, serialized, start_background
from .disk_service import fmt_bytes
from .runner import run_cmd
from .database_snapshot import create_postgres_dump
from .capacity_guard import require_capacity
from .atomic_file import replace_bytes
from .protected_storage import assert_writable, validate_managed_scopes, verify_pool_identities
from .samba_manager import get_smb_conf_path
from .stack_generator import get_caddyfile_path

_CACHE_LOCK = threading.Lock()
_STAT_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_REFRESHING_PATHS: set[str] = set()
_VERIFY_LOCK = threading.Lock()
_VERIFY_STATE: dict[str, Any] = {"running": False, "phase": "", "ts": 0.0, "result": None, "error": None}


def _scan_dir_now(path_str: str) -> dict[str, Any]:
    now = time.time()
    if not path_str or not os.path.isdir(path_str):
        res = {"exists": False, "bytes": 0, "human": "0 B", "files": 0}
        with _CACHE_LOCK:
            _STAT_CACHE[path_str] = (now, res)
        return res

    total_bytes = 0
    scan_error = False
    files = 0
    stack = [path_str]
    while stack:
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                for entry in it:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(entry.path)
                        elif entry.is_file(follow_symlinks=False):
                            files += 1
                            total_bytes += entry.stat(follow_symlinks=False).st_size
                    except OSError:
                        scan_error = True
        except OSError:
            scan_error = True
    res = {"exists": True, "bytes": total_bytes, "human": fmt_bytes(total_bytes), "files": files, "scan_error": scan_error}
    with _CACHE_LOCK:
        _STAT_CACHE[path_str] = (now, res)
    return res


def dir_stats(path_str: str, ttl: float = 120.0, *, allow_stale: bool = False) -> dict[str, Any]:
    now = time.time()
    with _CACHE_LOCK:
        cached = _STAT_CACHE.get(path_str)
    if cached and (now - cached[0]) < ttl:
        return cached[1]
    if allow_stale:
        should_spawn = False
        with _CACHE_LOCK:
            if path_str and path_str not in _REFRESHING_PATHS and not os.environ.get("SELFHOST_NAS_SKIP_BG_DEPLOY"):
                _REFRESHING_PATHS.add(path_str)
                should_spawn = True
        if should_spawn:
            def _bg() -> None:
                try:
                    _scan_dir_now(path_str)
                finally:
                    with _CACHE_LOCK:
                        _REFRESHING_PATHS.discard(path_str)

            threading.Thread(target=_bg, daemon=True).start()
        if cached:
            return cached[1]
        return {"exists": bool(path_str and os.path.isdir(path_str)), "bytes": 0, "human": "—", "files": 0, "pending": True}
    return _scan_dir_now(path_str)


def list_files_meta(directory: str, pattern: str, limit: int = 20) -> list[dict[str, Any]]:
    p = Path(directory)
    if not p.is_dir():
        return []
    rows = []
    for f in sorted(p.glob(pattern), key=lambda x: x.stat().st_mtime, reverse=True)[:limit]:
        st = f.stat()
        rows.append({
            "name": f.name,
            "size_h": fmt_bytes(st.st_size),
            "size": st.st_size,
            "mtime": datetime.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
        })
    return rows


def list_deleted_archive(del_root: str) -> list[dict[str, Any]]:
    p = Path(del_root)
    if not p.is_dir():
        return []
    out: list[dict[str, Any]] = []
    for cat in ("Immich", "CloudData", "PC_Data"):
        sub = p / cat
        if not sub.is_dir():
            continue
        for day_dir in sorted(sub.iterdir(), reverse=True):
            if day_dir.is_dir():
                st = dir_stats(str(day_dir), ttl=30.0)
                if st["files"] > 0:
                    out.append({"category": cat, "date": day_dir.name, **st})
    return out


def read_log_tail(log_file: str, lines: int = 80) -> list[str]:
    p = Path(log_file)
    if not p.is_file():
        return []
    try:
        with p.open("r", encoding="utf-8", errors="replace") as fh:
            return [ln.rstrip("\n") for ln in deque(fh, maxlen=lines)]
    except OSError:
        return []


def get_timer_status(cfg: HubConfig) -> dict[str, Any]:
    mb = cfg.modules.mirror_backup
    t_unit = mb.timer_unit
    s_unit = mb.service_unit
    enabled = run_cmd(["systemctl", "is-enabled", t_unit], timeout=4).stdout.strip() == "enabled"
    active = run_cmd(["systemctl", "is-active", t_unit], timeout=4).stdout.strip() == "active"
    running_now = run_cmd(["systemctl", "is-active", s_unit], timeout=4).stdout.strip() == "active"
    next_run = ""
    last_trigger = ""
    show = run_cmd(["systemctl", "show", t_unit, "--property=NextElapseUSecRealtime,LastTriggerUSec"], timeout=4)
    for line in show.stdout.splitlines():
        if line.startswith("NextElapseUSecRealtime="):
            next_run = line.split("=", 1)[1].strip()
        elif line.startswith("LastTriggerUSec="):
            last_trigger = line.split("=", 1)[1].strip()
    if not last_trigger:
        svc_show = run_cmd(["systemctl", "show", s_unit, "--property=ExecMainExitTimestamp"], timeout=4)
        if "=" in svc_show.stdout:
            last_trigger = svc_show.stdout.strip().split("=", 1)[1].strip()
    return {
        "enabled": enabled,
        "active": active,
        "running_now": running_now,
        "next_run": next_run,
        "last_trigger": last_trigger,
        "mode": mb.schedule_mode,
        "times": mb.schedule_times,
        "single_time": mb.single_time,
        "retention_days": mb.retention_days,
    }


def get_local_snapshot_root(cfg: HubConfig) -> Path:
    mb = cfg.modules.mirror_backup
    if mb.enabled and mb.backup_root.strip():
        return Path(mb.backup_root.strip())
    live = cfg.storage.live_path.strip() or "/srv/selfhost-nas"
    return Path(live) / "_Local_Safety_Snapshots"


def run_local_db_config_snapshot(cfg: HubConfig) -> tuple[bool, str]:
    """Create a local PostgreSQL DB dump (if Immich running) and Hub/Samba config snapshot."""
    verify_pool_identities(cfg)
    assert_writable(cfg, get_local_snapshot_root(cfg))
    if cfg.modules.mirror_backup.enabled:
        backup_pool = cfg.storage.backup_path
        if not backup_pool or run_cmd(["mountpoint", "-q", backup_pool], timeout=4).returncode != 0:
            return False, "Backup pool is not mounted; snapshot stopped to avoid writing to the OS disk"
    else:
        if not cfg.storage.live_path.strip() or not Path(cfg.storage.live_path.strip()).is_dir():
            return False, "Live pool is not available; snapshot stopped"
    snap_root = get_local_snapshot_root(cfg)
    if cfg.modules.mirror_backup.enabled and not snap_root.resolve().is_relative_to(Path(cfg.storage.backup_path).resolve()):
        return False, "Snapshot root must be inside the mounted backup pool"
    require_capacity(cfg, snap_root, 64 * 1024**2)
    sys_dir = snap_root / "System_Configs"
    db_dir = snap_root / "Immich_DB"
    sys_dir.mkdir(parents=True, exist_ok=True)
    stamp = f"{datetime.datetime.now():%Y-%m-%d_%H%M%S_%f}"

    pinned_names: set[str] = set()
    if cfg.modules.mirror_backup.enabled:
        from .mirror_status import verified_snapshot
        from .external_backup import has_immich_data
        snap = verified_snapshot(snap_root, has_immich_data(cfg))
        if snap:
            pinned_names = {p.name for p in snap[1].values()}

    # 1. Archive NAS config, smb.conf, Caddyfile cleanly
    sys_tar = sys_dir / f"system-configs-{stamp}.tar.gz"
    sources = [p for p in (get_config_path(), get_smb_conf_path(), get_caddyfile_path()) if p.is_file()]
    fd, temp_name = tempfile.mkstemp(prefix=".system-configs-", suffix=".tmp", dir=sys_dir)
    staging = Path(temp_name)
    try:
        with os.fdopen(fd, "wb") as raw:
            with tarfile.open(fileobj=raw, mode="w:gz") as tf:
                for src_f in sources:
                    tf.add(src_f, arcname=src_f.name)
            raw.flush()
            os.fsync(raw.fileno())
        os.replace(staging, sys_tar)
    finally:
        staging.unlink(missing_ok=True)
    prune_files = sorted(sys_dir.glob("system-configs-*.tar.gz"), key=lambda x: x.stat().st_mtime, reverse=True)
    keep_sys = max(1, cfg.modules.mirror_backup.sys_configs_keep)
    retained_sys = {sys_tar} | {p for p in prune_files if p.name in pinned_names}
    for p in prune_files:
        if len(retained_sys) >= keep_sys + len(pinned_names):
            break
        retained_sys.add(p)
    for old in prune_files:
        if old not in retained_sys:
            old.unlink(missing_ok=True)

    # 2. Dump Immich PostgreSQL if enabled & running
    db_note = ""
    if cfg.modules.immich.enabled:
        pg = cfg.modules.immich.postgres_container
        ps = run_cmd(["docker", "inspect", "-f", "{{.State.Running}}", pg], timeout=4)
        if ps.returncode == 0 and ps.stdout.strip().lower() == "true":
            db_dir.mkdir(parents=True, exist_ok=True)
            db_file = db_dir / f"immich-postgres-{stamp}.sql.gz"
            try:
                create_postgres_dump(pg, db_file)
                if db_file.is_file():
                    try:
                        os.chmod(db_file, 0o600)
                    except OSError:
                        pass
                    old_dbs = sorted(db_dir.glob("immich-postgres-*.sql.gz"), key=lambda x: x.stat().st_mtime, reverse=True)
                    keep_db = max(1, cfg.modules.mirror_backup.db_dumps_keep)
                    retained_db = {db_file} | {p for p in old_dbs if p.name in pinned_names}
                    for p in old_dbs:
                        if len(retained_db) >= keep_db + len(pinned_names):
                            break
                        retained_db.add(p)
                    for old in old_dbs:
                        if old not in retained_db:
                            old.unlink(missing_ok=True)
                    db_note = " + Immich DB"
            except Exception as exc:
                return False, f"Config snapshot saved, but PostgreSQL backup failed: {exc}"
        else:
            return False, "Config snapshot saved, but PostgreSQL is not running or could not be inspected"

    try:
        ensure_restore_readme(cfg)
    except OSError:
        pass
    return True, f"Safety snapshot saved ({sys_tar.name}{db_note})"


def get_backup_summary(cfg: HubConfig, *, include_dir_walk: bool = True) -> dict[str, Any]:
    operation_history(limit=1)
    latest_backup = latest_operation("backup")
    mb = cfg.modules.mirror_backup
    if not mb.enabled:
        snap_root = get_local_snapshot_root(cfg)
        return {
            "enabled": False,
            "snapshot_root": str(snap_root),
            "db_dumps": list_files_meta(str(snap_root / "Immich_DB"), "immich-postgres-*.sql.gz") if include_dir_walk else [],
            "sys_tarballs": list_files_meta(str(snap_root / "System_Configs"), "system-configs-*.tar.gz") if include_dir_walk else [],
        }

    succeeded = latest_backup if latest_backup and latest_backup["status"] == "succeeded" else latest_operation("backup", status="succeeded")
    live = Path(cfg.storage.live_path)
    bk_root = Path(mb.backup_root)
    stale = not include_dir_walk
    pairs: list[dict[str, Any]] = []

    if cfg.modules.immich.enabled:
        src = str(live / cfg.modules.immich.upload_subpath)
        dst = str(bk_root / "Immich_Mirror_Backup")
        s_st = dir_stats(src, allow_stale=stale)
        d_st = dir_stats(dst, allow_stale=stale)
        pairs.append({
            "key": "immich",
            "src_path": src,
            "dst_path": dst,
            "src": s_st,
            "dst": d_st,
            "synced": _stats_match(s_st, d_st),
        })

    for key, src_p, dst_p in (
        ("clouddata", str(live / "CloudData"), str(bk_root / "CloudData_Mirror" / "CloudData")),
        ("appdata", str(live / "appdata"), str(bk_root / "CloudData_Mirror" / "appdata")),
    ):
        required = (cfg.modules.filebrowser.enabled or cfg.modules.samba.enabled) if key == "clouddata" else cfg.modules.filebrowser.enabled
        if not required and not Path(src_p).exists() and not Path(dst_p).exists():
            continue
        s_st = dir_stats(src_p, allow_stale=stale)
        d_st = dir_stats(dst_p, allow_stale=stale)
        synced = _stats_match(s_st, d_st)
        pairs.append({"key": key, "src_path": src_p, "dst_path": dst_p, "src": s_st, "dst": d_st, "synced": synced})

    if mb.include_pc_data and cfg.storage.pc_data_path:
        dst_pc = str(bk_root / "PC_Data_Mirror")
        s_st = dir_stats(cfg.storage.pc_data_path, allow_stale=stale)
        d_st = dir_stats(dst_pc, allow_stale=stale)
        pairs.append({
            "key": "pc_data",
            "src_path": cfg.storage.pc_data_path,
            "dst_path": dst_pc,
            "src": s_st,
            "dst": d_st,
            "synced": _stats_match(s_st, d_st),
        })

    custom_dirs = [
        {"name": w.name, "path": w.path, "backup_to_mirror": w.backup_to_mirror, **dir_stats(w.path, allow_stale=stale)}
        for w in cfg.storage.custom_watch_dirs
    ]
    with _VERIFY_LOCK:
        verify_copy = dict(_VERIFY_STATE)
    if not verify_copy["running"] and not verify_copy["ts"] and not verify_copy["error"]:
        persisted = latest_operation("verification")
        if persisted:
            verify_copy = {"running": persisted["status"] == "running", "phase": persisted["phase"], "ts": persisted["updated_at"], "result": persisted["result"], "error": persisted["error"]}

    return {
        "enabled": True,
        "last_operation": latest_backup,
        "last_success_at": succeeded["finished_at"] if succeeded else None,
        "backup_root": str(bk_root),
        "timer": get_timer_status(cfg),
        "pairs": pairs,
        "custom_watch_dirs": custom_dirs,
        "db_dumps": list_files_meta(str(bk_root / "Immich_DB"), "immich-postgres-*.sql.gz") if include_dir_walk else [],
        "sys_tarballs": list_files_meta(str(bk_root / "System_Configs"), "system-configs-*.tar.gz") if include_dir_walk else [],
        "deleted_archive": list_deleted_archive(str(bk_root / "_Deleted_Archive")) if include_dir_walk else [],
        "deleted_total": dir_stats(str(bk_root / "_Deleted_Archive"), allow_stale=stale),
        "logs": read_log_tail(mb.log_file, 20 if stale else 80),
        "verify": verify_copy,
    }


def _set_verify_phase(phase: str) -> None:
    progress(phase)
    with _VERIFY_LOCK:
        _VERIFY_STATE["phase"] = phase


def _stats_match(src: dict[str, Any], dst: dict[str, Any]) -> bool:
    """Size/count equality is only a preliminary comparison, never proof of recovery."""
    return bool(
        src.get("exists") and dst.get("exists")
        and not src.get("pending") and not dst.get("pending")
        and not src.get("scan_error") and not dst.get("scan_error")
        and src["files"] == dst["files"] and src["bytes"] == dst["bytes"]
    )


def _verify_worker(cfg: HubConfig, deep: bool) -> None:
    started = time.time()
    try:
        validate_managed_scopes(cfg)
        mb = cfg.modules.mirror_backup
        live = Path(cfg.storage.live_path)
        bk_root = Path(mb.backup_root)
        from .external_backup import has_immich_data
        from .mirror_status import verified_generation, verified_snapshot
        photo_required=has_immich_data(cfg)
        snapshot=verified_snapshot(bk_root,photo_required)
        generation,snapshots=snapshot if snapshot else (None,{})
        flags = "-rcn" if deep else "-rt"
        extra = [] if deep else ["--dry-run"]
        t_out = 3600 if deep else 300

        immich_diff: list[str] = []
        if photo_required:
            if not (live / cfg.modules.immich.upload_subpath).is_dir() or not (bk_root / "Immich_Mirror_Backup").is_dir():
                raise RuntimeError("Immich source or backup directory is missing; verification stopped")
            _set_verify_phase("immich")
            r1 = run_cmd(
                ["rsync", flags, *extra, "--exclude=backups/immich-postgres-latest.sql.gz", "--itemize-changes", "--delete",
                 f"{live / cfg.modules.immich.upload_subpath}/", f"{bk_root / 'Immich_Mirror_Backup'}/"],
                timeout=t_out,
            )
            if r1.returncode != 0:
                raise RuntimeError(f"Immich verification failed ({r1.returncode}): {r1.stderr.strip()}")
            immich_diff = [ln.strip() for ln in r1.stdout.splitlines() if ln.strip() and not ln.strip().endswith("/")]

        cloud_diff: list[str] = []
        cloud_src, cloud_dst = live / "CloudData", bk_root / "CloudData_Mirror" / "CloudData"
        if cfg.modules.filebrowser.enabled or cfg.modules.samba.enabled or cloud_src.exists():
            _set_verify_phase("clouddata")
            if not cloud_src.is_dir() or not cloud_dst.is_dir():
                raise RuntimeError("CloudData source or backup directory is missing; verification stopped")
            r2 = run_cmd(
                ["rsync", flags, *extra, "--itemize-changes", "--delete", f"{cloud_src}/", f"{cloud_dst}/"],
                timeout=t_out,
            )
            if r2.returncode != 0:
                raise RuntimeError(f"CloudData verification failed ({r2.returncode}): {r2.stderr.strip()}")
            cloud_diff = [ln.strip() for ln in r2.stdout.splitlines() if ln.strip() and not ln.strip().endswith("/")]

        additional_diffs: dict[str, list[str]] = {}
        datasets = []
        app_src, app_dst = live / "appdata", bk_root / "CloudData_Mirror" / "appdata"
        if cfg.modules.filebrowser.enabled or app_src.exists():
            datasets.append(("appdata", app_src, app_dst, ["*/tmp/*"]))
        if mb.include_pc_data and cfg.storage.pc_data_path.strip():
            datasets.append(("pc_data", Path(cfg.storage.pc_data_path), bk_root / "PC_Data_Mirror", ["lost+found"]))
        for watch in cfg.storage.custom_watch_dirs:
            if watch.backup_to_mirror:
                slug = re.sub(r"[^A-Za-z0-9_-]", "_", watch.name)[:32] or "custom"
                datasets.append((f"watch:{watch.name}", Path(watch.path), bk_root / "Custom_Watch_Mirror" / slug, ["lost+found"]))
        for key, source, destination, excludes in datasets:
            _set_verify_phase(key)
            if not source.is_dir() or not destination.is_dir():
                raise RuntimeError(f"{key} source or backup directory is missing; verification stopped")
            exclude_args = [arg for pattern in excludes for arg in ("--exclude", pattern)]
            result = run_cmd(["rsync", flags, *extra, *exclude_args, "--itemize-changes", "--delete", f"{source}/", f"{destination}/"], timeout=t_out)
            if result.returncode != 0:
                raise RuntimeError(f"{key} verification failed ({result.returncode}): {result.stderr.strip()}")
            additional_diffs[key] = [line.strip() for line in result.stdout.splitlines() if line.strip() and not line.strip().endswith("/")]

        _set_verify_phase("archives")
        db_file,sys_file=snapshots.get('Immich_DB'),snapshots.get('System_Configs')
        db_ok = (run_cmd(["gzip", "-t", str(db_file)], timeout=30).returncode == 0) if db_file else None
        sys_ok = (run_cmd(["gzip", "-t", str(sys_file)], timeout=60).returncode == 0) if sys_file else None

        now_ts = time.time()
        complete_generation = bool(generation and generation==verified_generation(bk_root,photo_required))
        res = {
            "mode": "deep" if deep else "fast",
            "checked_at": f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S}",
            "duration_sec": round(now_ts - started, 1),
            "immich_diff_count": len(immich_diff),
            "cloud_diff_count": len(cloud_diff),
            "additional_diff_count": sum(len(lines) for lines in additional_diffs.values()),
            "dataset_diff_counts": {key: len(lines) for key, lines in additional_diffs.items()},
            "sample_diffs": (immich_diff + cloud_diff + [line for lines in additional_diffs.values() for line in lines])[:25],
            "db_ok": db_ok,
            "sys_ok": sys_ok,
            "complete_generation_confirmed": complete_generation,
            "status": "different" if immich_diff or cloud_diff or any(additional_diffs.values()) else (
                ("verified" if deep else "metadata_matched") if complete_generation and sys_ok is True and (not photo_required or db_ok is True) else "incomplete"
            ),
        }
        with _VERIFY_LOCK:
            _VERIFY_STATE["result"] = res
            _VERIFY_STATE["error"] = None
            _VERIFY_STATE["ts"] = now_ts
    except Exception as exc:
        with _VERIFY_LOCK:
            _VERIFY_STATE["error"] = str(exc)
            _VERIFY_STATE["result"] = None
    finally:
        with _VERIFY_LOCK:
            _VERIFY_STATE["running"] = False
            _VERIFY_STATE["phase"] = ""


def trigger_verify(cfg: HubConfig, deep: bool) -> tuple[bool, str]:
    with _VERIFY_LOCK:
        if _VERIFY_STATE["running"]:
            return False, "Verification already running"
        _VERIFY_STATE["running"] = True
        _VERIFY_STATE["error"] = None
        _VERIFY_STATE["result"] = None
    def outcome():
        with _VERIFY_LOCK:
            return dict(_VERIFY_STATE)
    ok, message = start_background("verification", _verify_worker, (cfg, deep), outcome)
    if not ok:
        with _VERIFY_LOCK:
            _VERIFY_STATE["running"] = False
            _VERIFY_STATE["error"] = message
        return False, message
    return True, "Verification started"


@serialized("backup_request")
def trigger_backup_run(cfg: HubConfig) -> tuple[bool, str]:
    if not cfg.modules.mirror_backup.enabled:
        return False, "Mirror backup module is disabled"
    st = get_timer_status(cfg)
    if st["running_now"]:
        return False, "Backup already running"
    res = run_cmd(["systemctl", "start", "--no-block", cfg.modules.mirror_backup.service_unit], timeout=10)
    if res.returncode == 0:
        with _CACHE_LOCK:
            _STAT_CACHE.clear()
        return True, "Backup request submitted; completion will be reported separately"
    return False, res.stderr.strip() or "Failed to trigger backup"


@serialized('backup_schedule')
def update_schedule(enabled: bool, mode: str, times: list[str], single_time: str) -> tuple[bool, str]:
    cfg = load_config()
    mb = cfg.modules.mirror_backup
    previous_enabled = mb.enabled
    previous_cfg=cfg.model_copy(deep=True)
    if mb.timer_unit!='nas-mirror.timer' or mb.service_unit!='nas-mirror.service':
        return False,'Custom backup units require OS-owner review; automatic scheduling only changes the installed NAS mirror units'
    if enabled:
        from .storage_preflight import validate_storage_selection
        from .storage_planner import validate_backup_folder
        try:
            validate_storage_selection(cfg.storage.live_path,cfg.storage.pc_data_path,cfg.storage.backup_path,single_disk=cfg.storage.single_disk_mode,mirror=True)
            validate_backup_folder(cfg,cfg.storage.backup_path,mb.backup_root)
        except (ValueError,OSError) as error:
            return False,'Choose and verify independent backup storage before enabling automatic backup: '+str(error)
    time_re = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")

    mb.enabled = enabled
    if mode == "5x":
        clean = list(dict.fromkeys(t.strip() for t in times if time_re.match(t.strip())))
        if not clean:
            return False, "Invalid time list"
        oncal = "".join(f"OnCalendar=*-*-* {t}:00\n" for t in clean)
        desc = f"Run NAS Mirror ({', '.join(clean)})"
        mb.schedule_mode = "5x"
        mb.schedule_times = clean
    else:
        st_time = single_time.strip()
        if not time_re.match(st_time):
            return False, "Invalid HH:MM time"
        oncal = f"OnCalendar=*-*-* {st_time}:00\n"
        desc = f"Run NAS Mirror daily at {st_time}"
        mb.schedule_mode = "1x"
        mb.single_time = st_time

    timer_txt = (
        f"[Unit]\nDescription={desc}\n\n"
        f"[Timer]\n{oncal}Persistent=true\n\n"
        f"[Install]\nWantedBy=timers.target\n"
    )
    timer_path = Path(os.environ.get("SELFHOST_NAS_SYSTEMD_DIR", "/etc/systemd/system")) / mb.timer_unit
    if not timer_path.parent.is_dir():
        return False, "System service directory is unavailable; schedule was not saved"
    if not timer_path.is_file() or timer_path.is_symlink():
        return False,'The installed NAS backup timer is missing or redirected; repair the installation before changing schedules'
    previous = timer_path.read_bytes()
    proposed=timer_txt.encode('utf-8')
    save_managed_config(cfg,{timer_path:(previous,proposed,0o644)})
    try:
        loaded = run_cmd(["systemctl", "daemon-reload"], timeout=8)
        if loaded.returncode:
            raise RuntimeError(loaded.stderr.strip() or "Timer reload failed")
        action = "enable" if enabled else "disable"
        applied = run_cmd(["systemctl", action, "--now", mb.timer_unit], timeout=8)
        if applied.returncode:
            raise RuntimeError(applied.stderr.strip() or "Timer activation failed")
    except Exception as exc:
        previous_cfg._revision=cfg._revision
        try:
            save_managed_config(previous_cfg,{timer_path:(proposed,previous,0o644)})
        except Exception:
            return False,f'Schedule activation failed: {exc}; configuration rollback was not confirmed. Review the timer and settings before retrying'
        reloaded = run_cmd(["systemctl", "daemon-reload"], timeout=8)
        reverted = run_cmd(["systemctl", "enable" if previous_enabled else "disable", "--now", mb.timer_unit], timeout=8)
        suffix = "previous timer restored" if not reloaded.returncode and not reverted.returncode else "previous file restored; timer runtime rollback was not confirmed"
        return False, f"Schedule update failed: {exc}; {suffix}"
    return True, "Schedule updated"


def prune_deleted_now(cfg: HubConfig) -> tuple[bool, str]:
    if not cfg.modules.mirror_backup.backup_root.strip():
        return False, "Backup root is not configured"
    verify_pool_identities(cfg)
    assert_writable(cfg, Path(cfg.modules.mirror_backup.backup_root) / "_Deleted_Archive")
    del_dir = Path(cfg.modules.mirror_backup.backup_root) / "_Deleted_Archive"
    if not del_dir.is_dir():
        return True, "Archive is empty"
    days = cfg.modules.mirror_backup.retention_days
    removed = run_cmd(["find", str(del_dir), "-mindepth", "2", "-maxdepth", "2", "-type", "d", "-mtime", f"+{days}", "-exec", "rm", "-rf", "{}", "+"], timeout=30)
    if removed.returncode:
        return False, removed.stderr.strip() or "Expired archive cleanup failed"
    emptied = run_cmd(["find", str(del_dir), "-mindepth", "2", "-type", "d", "-empty", "-delete"], timeout=15)
    if emptied.returncode:
        return False, emptied.stderr.strip() or "Empty archive folder cleanup failed"
    with _CACHE_LOCK:
        _STAT_CACHE.clear()
    return True, "Pruned expired archived files"


def render_restore_readme(cfg: HubConfig) -> str:
    """Build a guide without writing to a possibly disconnected storage path."""
    bk_root = get_local_snapshot_root(cfg)
    live = cfg.storage.live_path or "/mnt/disk1"
    return (
        f"{cfg.app.name} — Disaster Recovery & Backup Restore Guide\n"
        "راهنمای بازیابی فایل‌ها و دیتابیس\n\n"
        f"Backup Root: {bk_root}\nLive Pool: {live}\n\n"
        "1) Deleted files / فایل‌های حذف‌شده:\n"
        "Open Hub -> Backups -> Deleted Archive -> Browse & Restore.\n"
        "Restore into a separate folder first and inspect the files.\n"
        "ابتدا فایل‌ها را در پوشه‌ای جدا بازیابی و بررسی کنید.\n\n"
        "2) Immich and PostgreSQL recovery / بازیابی کامل:\n"
        "Select exactly ONE verified database dump and its corresponding media backup.\n"
        "Restore to a clean isolated instance with compatible Immich/PostgreSQL versions.\n"
        "Verify photos, videos, users, and metadata before replacing production data.\n"
        "Never pipe all database dumps using a wildcard into the database.\n"
        "فقط یک نسخه دیتابیس را انتخاب کنید؛ چند نسخه را با هم وارد دیتابیس نکنید.\n"
        "بازیابی باید ابتدا در محیط جدا انجام و نتیجه آن بررسی شود.\n\n"
        "3) Other data / سایر اطلاعات:\n"
        f"CloudData and app data: {bk_root}/CloudData_Mirror/\n"
        f"System configuration snapshots: {bk_root}/System_Configs/\n"
        "Stop writers before restoring application data; do not overwrite running databases.\n"
        "پیش از بازیابی اطلاعات برنامه‌ها، سرویس‌های نویسنده را متوقف کنید.\n"
    )


def ensure_restore_readme(cfg: HubConfig) -> Path:
    """Publish the current generated guide during a guarded write operation."""
    bk_root = get_local_snapshot_root(cfg)
    assert_writable(cfg, bk_root / "README_RESTORE.txt")
    readme_file = bk_root / "README_RESTORE.txt"
    content = render_restore_readme(cfg)
    if not readme_file.is_file() or readme_file.read_text(encoding="utf-8") != content:
        bk_root.mkdir(parents=True, exist_ok=True)
        readme_file.write_text(content, encoding="utf-8")
    return readme_file


def _validate_archive_day_dir(cfg: HubConfig, category: str, date_tag: str) -> Path | None:
    if category not in ("Immich", "CloudData", "PC_Data"):
        return None
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", date_tag):
        return None
    base = Path(cfg.modules.mirror_backup.backup_root).resolve() / "_Deleted_Archive" / category
    day_dir = (base / date_tag).resolve()
    if not day_dir.is_relative_to(base) or not day_dir.is_dir():
        return None
    return day_dir


def list_archive_entries(cfg: HubConfig, category: str, date_tag: str, limit: int = 200) -> list[dict[str, Any]]:
    """List files stored under a specific _Deleted_Archive/<category>/<date> folder safely."""
    day_dir = _validate_archive_day_dir(cfg, category, date_tag)
    if not day_dir:
        return []
    items: list[dict[str, Any]] = []
    for root, _, files in os.walk(day_dir):
        for fname in files:
            full = Path(root) / fname
            try:
                st = full.stat()
                rel = full.relative_to(day_dir).as_posix()
                items.append({
                    "rel_path": rel,
                    "name": fname,
                    "size": st.st_size,
                    "size_h": fmt_bytes(st.st_size),
                    "mtime": datetime.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
                })
            except OSError:
                continue
            if len(items) >= limit:
                return sorted(items, key=lambda x: x["rel_path"])
    return sorted(items, key=lambda x: x["rel_path"])


def restore_archive_entry(
    cfg: HubConfig,
    category: str,
    date_tag: str,
    rel_path: str,
    mode: str = "restored_folder",
) -> tuple[bool, str, str]:
    """Safely copy an archived deleted file back to a recovery directory or live location."""
    verify_pool_identities(cfg)
    day_dir = _validate_archive_day_dir(cfg, category, date_tag)
    if not day_dir:
        return False, "Invalid archive category or date", ""
    clean_rel = rel_path.strip().lstrip("/\\")
    if not clean_rel or ".." in clean_rel.split("/") or ".." in clean_rel.split("\\"):
        return False, "Invalid archive relative path", ""
    src = (day_dir / clean_rel).resolve()
    if not src.is_relative_to(day_dir) or not src.is_file():
        return False, "Archived file not found", ""

    live = Path(cfg.storage.live_path)
    effective_rel = clean_rel
    # New archives retain every run, including multiple changes to one file per day.
    parts = clean_rel.split("/", 1)
    if len(parts) == 2 and re.fullmatch(r"run_\d{6}_[0-9a-f]{8}", parts[0]):
        effective_rel = parts[1]
    if mode == "original":
        if category == "Immich":
            dest_root = live / cfg.modules.immich.upload_subpath
        elif category == "PC_Data":
            if not cfg.storage.pc_data_path:
                return False, "PC Data pool is not configured; restore into the restored folder instead", ""
            dest_root = Path(cfg.storage.pc_data_path)
        elif category == "CloudData" and effective_rel.startswith("_watch_"):
            parts = effective_rel.split("/", 1)
            watch_slug = parts[0][len("_watch_"):]
            matched_watch = next(
                (
                    w for w in cfg.storage.custom_watch_dirs
                    if (re.sub(r"[^A-Za-z0-9_-]", "_", w.name)[:32] or "custom") == watch_slug
                ),
                None,
            )
            if matched_watch and matched_watch.path and len(parts) == 2:
                dest_root = Path(matched_watch.path)
                effective_rel = parts[1]
            else:
                dest_root = live
        else:
            dest_root = live
    else:
        dest_root = live / "CloudData" / "_Restored_From_Backup" / category / date_tag

    dest = (dest_root / effective_rel).resolve()
    if not dest.is_relative_to(dest_root.resolve()):
        return False, "Target path validation failed", ""
    assert_writable(cfg, dest)
    require_capacity(cfg, dest.parent, src.stat().st_size + 1024**2)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        stem = dest.stem
        suf = dest.suffix
        dest = dest.with_name(f"{stem}.restored_{uuid.uuid4().hex}{suf}")
    before = src.stat()
    fd, name = tempfile.mkstemp(prefix=".restore-", suffix=".tmp", dir=dest.parent)
    staged = Path(name)
    try:
        original_hash = hashlib.sha256()
        with src.open("rb") as reader, os.fdopen(fd, "wb") as writer:
            for block in iter(lambda: reader.read(1024**2), b""):
                require_capacity(cfg, dest.parent, len(block))
                writer.write(block)
                original_hash.update(block)
            writer.flush()
            os.fsync(writer.fileno())
        verified_hash = hashlib.sha256()
        with staged.open("rb") as copied:
            for block in iter(lambda: copied.read(1024**2), b""):
                verified_hash.update(block)
        after = src.stat()
        if (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns) or original_hash.digest() != verified_hash.digest():
            return False, "Restore content verification failed; original archive retained", ""
        shutil.copystat(src, staged)
        os.chmod(staged, before.st_mode & 0o777)
        # A hard-link publication fails if another writer has created the name;
        # it never replaces an existing user file, even on a concurrent click.
        os.link(staged, dest)
        if os.name == "posix":
            directory = os.open(dest.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
    finally:
        staged.unlink(missing_ok=True)
    return True, f"Restored to {dest}", str(dest)


def resolve_safe_backup_download(cfg: HubConfig, kind: str, filename: str) -> Path | None:
    """Resolve a PostgreSQL dump or system config tarball safely without path traversal."""
    if kind == "db":
        sub = "Immich_DB"
        pat = re.compile(r"^immich-postgres-[A-Za-z0-9_.-]+\.sql\.gz$")
    elif kind == "sys":
        sub = "System_Configs"
        pat = re.compile(r"^system-configs-[A-Za-z0-9_.-]+\.tar\.gz$")
    else:
        return None
    if not pat.match(filename):
        return None

    roots: list[Path] = []
    if cfg.modules.mirror_backup.backup_root.strip():
        roots.append(Path(cfg.modules.mirror_backup.backup_root.strip()))
    if cfg.storage.live_path.strip():
        roots.append(Path(cfg.storage.live_path.strip()) / "_Local_Safety_Snapshots")

    for root in roots:
        base = root.resolve() / sub
        target = (base / filename).resolve()
        if target.is_relative_to(base) and target.is_file():
            return target
    return None
