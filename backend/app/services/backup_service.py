"""Backup mirror monitoring, scheduling, pruning, and MD5 verification."""

from __future__ import annotations

import datetime
import gzip
import os
import re
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any

from ..config import HubConfig, load_config, save_config
from .disk_service import fmt_bytes
from .runner import run_cmd

_STAT_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_VERIFY_LOCK = threading.Lock()
_VERIFY_STATE: dict[str, Any] = {"running": False, "phase": "", "ts": 0.0, "result": None, "error": None}


def dir_stats(path_str: str, ttl: float = 20.0) -> dict[str, Any]:
    now = time.time()
    cached = _STAT_CACHE.get(path_str)
    if cached and (now - cached[0]) < ttl:
        return cached[1]
    if not path_str or not os.path.isdir(path_str):
        res = {"exists": False, "bytes": 0, "human": "0 B", "files": 0}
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
    _STAT_CACHE[path_str] = (now, res)
    return res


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
    show = run_cmd(["systemctl", "show", t_unit, "--property=NextElapseUSecRealtime"], timeout=4)
    if "=" in show.stdout:
        next_run = show.stdout.strip().split("=", 1)[1]
    return {
        "enabled": enabled,
        "active": active,
        "running_now": running_now,
        "next_run": next_run,
        "mode": mb.schedule_mode,
        "times": mb.schedule_times,
        "single_time": mb.single_time,
        "retention_days": mb.retention_days,
    }


def get_backup_summary(cfg: HubConfig) -> dict[str, Any]:
    mb = cfg.modules.mirror_backup
    if not mb.enabled:
        return {"enabled": False}

    live = Path(cfg.storage.live_path)
    bk_root = Path(mb.backup_root)
    pairs: list[dict[str, Any]] = []

    if cfg.modules.immich.enabled:
        src = str(live / cfg.modules.immich.upload_subpath)
        dst = str(bk_root / "Immich_Mirror_Backup")
        s_st, d_st = dir_stats(src), dir_stats(dst)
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
        s_st, d_st = dir_stats(src_p), dir_stats(dst_p)
        synced = (s_st["files"] == d_st["files"] and s_st["bytes"] == d_st["bytes"]) if key == "clouddata" else (s_st["files"] <= d_st["files"])
        pairs.append({"key": key, "src_path": src_p, "dst_path": dst_p, "src": s_st, "dst": d_st, "synced": synced})

    if mb.include_pc_data and cfg.storage.pc_data_path:
        dst_pc = str(bk_root / "PC_Data_Mirror")
        s_st, d_st = dir_stats(cfg.storage.pc_data_path), dir_stats(dst_pc)
        pairs.append({
            "key": "pc_data",
            "src_path": cfg.storage.pc_data_path,
            "dst_path": dst_pc,
            "src": s_st,
            "dst": d_st,
            "synced": s_st["files"] == d_st["files"] and s_st["bytes"] == d_st["bytes"],
        })

    custom_dirs = [{"name": w.name, "path": w.path, **dir_stats(w.path)} for w in cfg.storage.custom_watch_dirs]
    with _VERIFY_LOCK:
        verify_copy = dict(_VERIFY_STATE)

    return {
        "enabled": True,
        "backup_root": str(bk_root),
        "timer": get_timer_status(cfg),
        "pairs": pairs,
        "custom_watch_dirs": custom_dirs,
        "db_dumps": list_files_meta(str(bk_root / "Immich_DB"), "immich-postgres-*.sql.gz"),
        "sys_tarballs": list_files_meta(str(bk_root / "System_Configs"), "system-configs-*.tar.gz"),
        "deleted_archive": list_deleted_archive(str(bk_root / "_Deleted_Archive")),
        "deleted_total": dir_stats(str(bk_root / "_Deleted_Archive")),
        "logs": read_log_tail(mb.log_file, 80),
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
        _STAT_CACHE.clear()
        return True, "Backup started"
    return False, res.stderr.strip() or "Failed to trigger backup"


def update_schedule(enabled: bool, mode: str, times: list[str], single_time: str) -> tuple[bool, str]:
    cfg = load_config()
    mb = cfg.modules.mirror_backup
    time_re = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")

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
    _STAT_CACHE.clear()
    return True, "Pruned expired archived files"
