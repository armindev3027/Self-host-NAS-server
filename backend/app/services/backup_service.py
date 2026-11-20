"""Backup mirror monitoring, scheduling, pruning, and MD5 verification."""

from __future__ import annotations

import datetime
import gzip
import os
import re
import shutil
import subprocess
import tarfile
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any

from ..config import HubConfig, get_config_path, load_config, save_config
from .disk_service import fmt_bytes
from .runner import run_cmd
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
                        pass
        except OSError:
            pass
    res = {"exists": True, "bytes": total_bytes, "human": fmt_bytes(total_bytes), "files": files}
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
    snap_root = get_local_snapshot_root(cfg)
    sys_dir = snap_root / "System_Configs"
    db_dir = snap_root / "Immich_DB"
    sys_dir.mkdir(parents=True, exist_ok=True)
    stamp = f"{datetime.datetime.now():%Y-%m-%d_%H%M}"

    # 1. Archive NAS config, smb.conf, Caddyfile cleanly
    sys_tar = sys_dir / f"system-configs-{stamp}.tar.gz"
    sources = [p for p in (get_config_path(), get_smb_conf_path(), get_caddyfile_path()) if p.is_file()]
    with tarfile.open(sys_tar, "w:gz") as tf:
        for src_f in sources:
            tf.add(src_f, arcname=src_f.name)
    try:
        os.chmod(sys_tar, 0o600)
    except OSError:
        pass
    prune_files = sorted(sys_dir.glob("system-configs-*.tar.gz"), key=lambda x: x.stat().st_mtime, reverse=True)
    for old in prune_files[max(1, cfg.modules.mirror_backup.sys_configs_keep):]:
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
                proc = subprocess.Popen(
                    ["docker", "exec", pg, "sh", "-c", 'PGPASSWORD="$POSTGRES_PASSWORD" pg_dumpall -U postgres'],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )
                assert proc.stdout is not None
                with gzip.open(db_file, "wb") as gz_out:
                    shutil.copyfileobj(proc.stdout, gz_out)
                rc = proc.wait(timeout=120)
                if rc == 0:
                    try:
                        os.chmod(db_file, 0o600)
                    except OSError:
                        pass
                    old_dbs = sorted(db_dir.glob("immich-postgres-*.sql.gz"), key=lambda x: x.stat().st_mtime, reverse=True)
                    for old in old_dbs[max(1, cfg.modules.mirror_backup.db_dumps_keep):]:
                        old.unlink(missing_ok=True)
                    db_note = " + Immich DB"
                else:
                    db_file.unlink(missing_ok=True)
            except Exception:
                db_file.unlink(missing_ok=True)

    try:
        ensure_restore_readme(cfg)
    except OSError:
        pass
    return True, f"Safety snapshot saved ({sys_tar.name}{db_note})"


def get_backup_summary(cfg: HubConfig, *, include_dir_walk: bool = True) -> dict[str, Any]:
    mb = cfg.modules.mirror_backup
    if not mb.enabled:
        snap_root = get_local_snapshot_root(cfg)
        return {
            "enabled": False,
            "snapshot_root": str(snap_root),
            "db_dumps": list_files_meta(str(snap_root / "Immich_DB"), "immich-postgres-*.sql.gz") if include_dir_walk else [],
            "sys_tarballs": list_files_meta(str(snap_root / "System_Configs"), "system-configs-*.tar.gz") if include_dir_walk else [],
        }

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
            "synced": s_st["files"] == d_st["files"] and s_st["bytes"] == d_st["bytes"],
        })

    for key, src_p, dst_p in (
        ("clouddata", str(live / "CloudData"), str(bk_root / "CloudData_Mirror" / "CloudData")),
        ("appdata", str(live / "appdata"), str(bk_root / "CloudData_Mirror" / "appdata")),
    ):
        s_st = dir_stats(src_p, allow_stale=stale)
        d_st = dir_stats(dst_p, allow_stale=stale)
        synced = (s_st["files"] == d_st["files"] and s_st["bytes"] == d_st["bytes"]) if key == "clouddata" else (s_st["files"] <= d_st["files"])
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
            "synced": s_st["files"] == d_st["files"] and s_st["bytes"] == d_st["bytes"],
        })

    custom_dirs = [
        {"name": w.name, "path": w.path, "backup_to_mirror": w.backup_to_mirror, **dir_stats(w.path, allow_stale=stale)}
        for w in cfg.storage.custom_watch_dirs
    ]
    with _VERIFY_LOCK:
        verify_copy = dict(_VERIFY_STATE)

    return {
        "enabled": True,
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
    with _VERIFY_LOCK:
        _VERIFY_STATE["phase"] = phase


def _verify_worker(cfg: HubConfig, deep: bool) -> None:
    started = time.time()
    try:
        mb = cfg.modules.mirror_backup
        live = Path(cfg.storage.live_path)
        bk_root = Path(mb.backup_root)
        flags = "-rcn" if deep else "-rt"
        extra = [] if deep else ["--dry-run"]
        t_out = 240 if deep else 90

        immich_diff: list[str] = []
        if cfg.modules.immich.enabled:
            _set_verify_phase("immich")
            r1 = run_cmd(
                ["rsync", flags, *extra, "--itemize-changes", "--delete",
                 f"{live / cfg.modules.immich.upload_subpath}/", f"{bk_root / 'Immich_Mirror_Backup'}/"],
                timeout=t_out,
            )
            immich_diff = [ln.strip() for ln in r1.stdout.splitlines() if ln.strip() and not ln.strip().endswith("/")]

        _set_verify_phase("clouddata")
        r2 = run_cmd(
            ["rsync", flags, *extra, "--itemize-changes", "--delete",
             f"{live / 'CloudData'}/", f"{bk_root / 'CloudData_Mirror' / 'CloudData'}/"],
            timeout=t_out,
        )
        cloud_diff = [ln.strip() for ln in r2.stdout.splitlines() if ln.strip() and not ln.strip().endswith("/")]

        _set_verify_phase("archives")
        db_files = sorted((bk_root / "Immich_DB").glob("immich-postgres-*.sql.gz"), key=lambda x: x.stat().st_mtime, reverse=True)
        sys_files = sorted((bk_root / "System_Configs").glob("system-configs-*.tar.gz"), key=lambda x: x.stat().st_mtime, reverse=True)
        db_ok = (run_cmd(["gzip", "-t", str(db_files[0])], timeout=30).returncode == 0) if db_files else None
        sys_ok = (run_cmd(["gzip", "-t", str(sys_files[0])], timeout=60).returncode == 0) if sys_files else None

        now_ts = time.time()
        res = {
            "mode": "deep" if deep else "fast",
            "checked_at": f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S}",
            "duration_sec": round(now_ts - started, 1),
            "immich_diff_count": len(immich_diff),
            "cloud_diff_count": len(cloud_diff),
            "sample_diffs": (immich_diff + cloud_diff)[:25],
            "db_ok": db_ok,
            "sys_ok": sys_ok,
        }
        with _VERIFY_LOCK:
            _VERIFY_STATE["result"] = res
            _VERIFY_STATE["error"] = None
            _VERIFY_STATE["ts"] = now_ts
    except Exception as exc:
        with _VERIFY_LOCK:
            _VERIFY_STATE["error"] = str(exc)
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
    threading.Thread(target=_verify_worker, args=(cfg, deep), daemon=True).start()
    return True, "Verification started"


def trigger_backup_run(cfg: HubConfig) -> tuple[bool, str]:
    st = get_timer_status(cfg)
    if st["running_now"]:
        return False, "Backup already running"
    res = run_cmd(["systemctl", "start", "--no-block", cfg.modules.mirror_backup.service_unit], timeout=10)
    if res.returncode == 0:
        with _CACHE_LOCK:
            _STAT_CACHE.clear()
        return True, "Backup started"
    return False, res.stderr.strip() or "Failed to trigger backup"


def update_schedule(enabled: bool, mode: str, times: list[str], single_time: str) -> tuple[bool, str]:
    cfg = load_config()
    mb = cfg.modules.mirror_backup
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
    if timer_path.parent.is_dir():
        timer_path.write_text(timer_txt, encoding="utf-8")
        run_cmd(["systemctl", "daemon-reload"], timeout=8)
        action = "enable" if enabled else "disable"
        run_cmd(["systemctl", action, "--now", mb.timer_unit], timeout=8)
    save_config(cfg)
    return True, "Schedule updated"


def prune_deleted_now(cfg: HubConfig) -> tuple[bool, str]:
    del_dir = Path(cfg.modules.mirror_backup.backup_root) / "_Deleted_Archive"
    if not del_dir.is_dir():
        return True, "Archive is empty"
    days = cfg.modules.mirror_backup.retention_days
    run_cmd(["find", str(del_dir), "-mindepth", "2", "-maxdepth", "2", "-type", "d", "-mtime", f"+{days}", "-exec", "rm", "-rf", "{}", "+"], timeout=30)
    run_cmd(["find", str(del_dir), "-mindepth", "2", "-type", "d", "-empty", "-delete"], timeout=15)
    with _CACHE_LOCK:
        _STAT_CACHE.clear()
    return True, "Pruned expired archived files"


def ensure_restore_readme(cfg: HubConfig) -> Path:
    """Ensure a bilingual disaster-recovery guide exists inside backup_root."""
    bk_root = get_local_snapshot_root(cfg)
    readme_file = bk_root / "README_RESTORE.txt"
    if not readme_file.is_file():
        bk_root.mkdir(parents=True, exist_ok=True)
        live = cfg.storage.live_path or "/mnt/disk1"
        pg = cfg.modules.immich.postgres_container
        im_sub = cfg.modules.immich.upload_subpath
        content = (
            f"================================================================\n"
            f"  {cfg.app.name} — Disaster Recovery & Backup Restore Guide\n"
            f"  راهنمای بازیابی بکاپ آینه‌ای و دیتابیس پس از تعویض هارد یا سیستم‌عامل\n"
            f"================================================================\n\n"
            f"Backup Root : {bk_root}\n"
            f"Live Pool   : {live}\n\n"
            f"1) Restore Deleted Files (سطل بازیافت ۳۰ روزه):\n"
            f"   - Open Hub -> Backups -> 30-Day Deleted Archive -> Browse & Restore.\n"
            f"   - Or copy manually from: {bk_root}/_Deleted_Archive/\n\n"
            f"2) Restore Immich Media & PostgreSQL Database (بازیابی کامل Immich):\n"
            f"   a. Stop Immich server & ML:\n"
            f"      docker stop {cfg.modules.immich.server_container} immich-machine-learning\n"
            f"   b. Sync photos/videos back to live pool:\n"
            f"      rsync -av {bk_root}/Immich_Mirror_Backup/ {live}/{im_sub}/\n"
            f"   c. Restore latest PostgreSQL dump:\n"
            f"      gunzip -c {bk_root}/Immich_DB/immich-postgres-*.sql.gz | docker exec -i {pg} psql -U postgres\n"
            f"   d. Start Immich stack again:\n"
            f"      docker start {cfg.modules.immich.server_container} immich-machine-learning\n\n"
            f"3) Restore CloudData & AppData:\n"
            f"   rsync -av {bk_root}/CloudData_Mirror/CloudData/ {live}/CloudData/\n"
            f"   rsync -av {bk_root}/CloudData_Mirror/appdata/ {live}/appdata/\n\n"
            f"4) System Config Snapshots (Samba, Hub YAML, Caddyfile):\n"
            f"   Archive location: {bk_root}/System_Configs/system-configs-*.tar.gz\n"
        )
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
    if mode == "original":
        if category == "Immich":
            dest_root = live / cfg.modules.immich.upload_subpath
        elif category == "PC_Data" and cfg.storage.pc_data_path:
            dest_root = Path(cfg.storage.pc_data_path)
        elif category == "CloudData" and clean_rel.startswith("_watch_"):
            parts = clean_rel.split("/", 1)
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
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        stem = dest.stem
        suf = dest.suffix
        dest = dest.with_name(f"{stem}.restored_{int(time.time())}{suf}")
    shutil.copy2(src, dest)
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
