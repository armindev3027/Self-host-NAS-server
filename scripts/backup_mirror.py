#!/usr/bin/env python3
"""Config-driven disk-to-disk backup & PostgreSQL mirror script."""

from __future__ import annotations

import datetime
import fcntl
import gzip
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import yaml

CONFIG_PATH = os.environ.get("SELFHOST_NAS_CONFIG", "/etc/selfhost-nas/config.yaml")
NOTIF_FILE = Path(os.environ.get("SELFHOST_NAS_NOTIF_FILE", "/etc/selfhost-nas/notifications.jsonl"))
LOCK_FILE = "/run/nas-mirror.lock"


def load_config() -> dict[str, Any]:
    with open(CONFIG_PATH, "r", encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def log(msg: str, log_file: Path) -> None:
    line = f"[{datetime.datetime.now():%Y-%m-%d %H:%M:%S}] {msg}"
    print(line, flush=True)
    log_file.parent.mkdir(parents=True, exist_ok=True)
    with log_file.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def run_checked(cmd: list[str], log_file: Path | None = None) -> subprocess.CompletedProcess[str]:
    if log_file:
        with log_file.open("a", encoding="utf-8") as fh:
            proc = subprocess.run(cmd, stdout=fh, stderr=subprocess.STDOUT, text=True, check=False)
    else:
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"Command failed ({proc.returncode}): {' '.join(cmd)}")
    return proc


def check_mount(path_str: str) -> bool:
    if not path_str or not os.path.isdir(path_str):
        return False
    res = subprocess.run(["mountpoint", "-q", path_str], check=False)
    return res.returncode == 0


def prune_old_files(directory: Path, pattern: str, keep: int) -> None:
    files = sorted(directory.glob(pattern), key=lambda p: p.stat().st_mtime, reverse=True)
    for old in files[keep:]:
        old.unlink(missing_ok=True)


def dump_postgres(container: str, db_dir: Path, latest_copy: Path | None, keep: int, log_file: Path) -> None:
    running = subprocess.run(
        ["docker", "ps", "--format", "{{.Names}}"],
        capture_output=True, text=True, check=False,
    )
    if container not in running.stdout.splitlines():
        raise RuntimeError(f"PostgreSQL container '{container}' is not running.")

    stamp = f"{datetime.datetime.now():%Y-%m-%d_%H%M}"
    tmp_path = Path(f"/tmp/immich-postgres-{stamp}.sql.gz")
    cmd = ["docker", "exec", container, "sh", "-c", 'PGPASSWORD="$POSTGRES_PASSWORD" pg_dumpall -U postgres']
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdout is not None
    with open(tmp_path, "wb") as raw_out:
        os.chmod(tmp_path, 0o600)
        with gzip.GzipFile(fileobj=raw_out, mode="wb") as gz_out:
            shutil.copyfileobj(proc.stdout, gz_out)
    stderr_txt = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
    if proc.wait() != 0:
        tmp_path.unlink(missing_ok=True)
        raise RuntimeError(f"pg_dumpall failed: {stderr_txt.strip()}")

    subprocess.run(["gzip", "-t", str(tmp_path)], check=True)
    db_dir.mkdir(parents=True, exist_ok=True)
    if latest_copy:
        latest_copy.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(tmp_path, latest_copy)
        os.chmod(latest_copy, 0o600)

    target = db_dir / f"immich-postgres-{stamp}.sql.gz"
    shutil.move(str(tmp_path), str(target))
    os.chmod(target, 0o600)
    prune_old_files(db_dir, "immich-postgres-*.sql.gz", keep)
    log(f"PostgreSQL dump verified -> {target.name}", log_file)


def rsync_mirror(src: str, dst: str, backup_dir: str, excludes: list[str], log_file: Path) -> None:
    if not os.path.isdir(src):
        log(f"Skipping missing source: {src}", log_file)
        return
    Path(dst).mkdir(parents=True, exist_ok=True)
    Path(backup_dir).mkdir(parents=True, exist_ok=True)
    cmd = ["rsync", "-a", "--delete", "--backup", f"--backup-dir={backup_dir}"]
    for pattern in excludes:
        cmd.extend(["--exclude", pattern])
    cmd.extend([src.rstrip("/") + "/", dst.rstrip("/") + "/"])
    run_checked(cmd, log_file=log_file)


def archive_configs(sys_dir: Path, keep: int, log_file: Path) -> None:
    stamp = f"{datetime.datetime.now():%Y-%m-%d_%H%M}"
    tmp_tar = Path(f"/tmp/system-configs-{stamp}.tar.gz")
    targets = [p for p in ["/etc", "/etc/selfhost-nas", "/var/lib/casaos", "/usr/local/bin", "/opt/selfhost-nas"] if os.path.exists(p)]
    cmd = [
        "tar", "--ignore-failed-read",
        "--exclude=*/node_modules/*",
        "--exclude=*/.venv/*",
        "--exclude=*/__pycache__/*",
        "-czf", str(tmp_tar),
        *targets,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode > 1:
        tmp_tar.unlink(missing_ok=True)
        raise RuntimeError(f"Config tar failed ({proc.returncode}): {proc.stderr.strip()}")
    os.chmod(tmp_tar, 0o600)
    subprocess.run(["gzip", "-t", str(tmp_tar)], check=True)
    sys_dir.mkdir(parents=True, exist_ok=True)
    final_tar = sys_dir / f"system-configs-{stamp}.tar.gz"
    shutil.move(str(tmp_tar), str(final_tar))
    os.chmod(final_tar, 0o600)
    prune_old_files(sys_dir, "system-configs-*.tar.gz", keep)


def prune_deleted_archive(del_root: Path, days: int) -> None:
    if not del_root.is_dir():
        return
    subprocess.run(
        ["find", str(del_root), "-mindepth", "2", "-maxdepth", "2", "-type", "d", f"-mtime", f"+{days}", "-exec", "rm", "-rf", "{}", "+"],
        check=False,
    )
    subprocess.run(["find", str(del_root), "-mindepth", "2", "-type", "d", "-empty", "-delete"], check=False)


def _append_notif_event(severity: str, title_en: str, title_fa: str, detail: str) -> None:
    try:
        NOTIF_FILE.parent.mkdir(parents=True, exist_ok=True)
        item = {
            "id": f"n_{int(datetime.datetime.now().timestamp() * 1000)}_{secrets.token_hex(3)}",
            "ts": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "category": "backups",
            "severity": severity,
            "code": f"backup_run_{severity}",
            "title_en": title_en,
            "title_fa": title_fa,
            "detail_en": detail,
            "detail_fa": detail,
            "source": "backup_mirror",
            "read": False,
        }
        with NOTIF_FILE.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(item, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _dispatch_external(cfg: dict[str, Any], title: str, message: str) -> None:
    notif = cfg.get("notifications") or {}
    app_name = (cfg.get("app") or {}).get("name", "Self-Host NAS")
    text = f"🖥 {app_name}\n🔔 {title}\n{message}"

    token = str(notif.get("telegram_bot_token") or "").strip()
    chat_id = str(notif.get("telegram_chat_id") or "").strip()
    proxy_url = str(notif.get("telegram_proxy_url") or "").strip()
    if token and chat_id:
        try:
            body = json.dumps({"chat_id": chat_id, "text": text, "disable_web_page_preview": True}).encode("utf-8")
            req = urllib.request.Request(
                f"https://api.telegram.org/bot{token}/sendMessage",
                data=body,
                headers={"Content-Type": "application/json"},
            )
            if proxy_url and not proxy_url.lower().startswith("socks"):
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({"https": proxy_url, "http": proxy_url}))
                opener.open(req, timeout=10)
            else:
                urllib.request.urlopen(req, timeout=10)
        except Exception:
            pass

    hook = str(notif.get("webhook_url") or "").strip()
    if hook:
        try:
            body = json.dumps({"app": app_name, "title": title, "message": message}).encode("utf-8")
            req = urllib.request.Request(hook, data=body, headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=8)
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


def main() -> int:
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
        live_ready = check_mount(live_path) or (subpool_ok and os.path.isdir(live_path))
        if not live_ready or not check_mount(backup_path):
            msg = f"ERROR: Required mountpoint missing (live={live_path}, backup={backup_path})."
            log(msg, log_file)
            send_failure_alert(cfg, msg)
            return 1

        try:
            log("=== Starting Scheduled NAS Backup Run ===", log_file)
            date_tag = f"{datetime.datetime.now():%Y-%m-%d}"
            bk_root = Path(mirror.get("backup_root") or Path(backup_path) / "Server_Backups")
            del_root = bk_root / "_Deleted_Archive"

            immich_mod = cfg.get("modules", {}).get("immich", {})
            if immich_mod.get("enabled", False):
                upload_src = Path(live_path) / immich_mod.get("upload_subpath", "immich/upload")
                dump_postgres(
                    immich_mod.get("postgres_container", "immich-postgres"),
                    bk_root / "Immich_DB",
                    upload_src / "backups" / "immich-postgres-latest.sql.gz",
                    int(mirror.get("db_dumps_keep", 15)),
                    log_file,
                )
                log("Mirroring Immich library...", log_file)
                rsync_mirror(str(upload_src), str(bk_root / "Immich_Mirror_Backup"), str(del_root / "Immich" / date_tag), [], log_file)

            log("Mirroring CloudData & appdata...", log_file)
            rsync_mirror(
                str(Path(live_path) / "CloudData"),
                str(bk_root / "CloudData_Mirror" / "CloudData"),
                str(del_root / "CloudData" / date_tag / "CloudData"),
                [],
                log_file,
            )
            rsync_mirror(
                str(Path(live_path) / "appdata"),
                str(bk_root / "CloudData_Mirror" / "appdata"),
                str(del_root / "CloudData" / date_tag / "appdata"),
                ["*/tmp/*", "*.db-wal", "*.db-shm"],
                log_file,
            )

            pc_path = storage.get("pc_data_path", "")
            if mirror.get("include_pc_data", False) and pc_path and check_mount(pc_path):
                log("Mirroring PC-Data...", log_file)
                rsync_mirror(
                    pc_path,
                    str(bk_root / "PC_Data_Mirror"),
                    str(del_root / "PC_Data" / date_tag),
                    ["lost+found"],
                    log_file,
                )

            for w in storage.get("custom_watch_dirs") or []:
                if not w.get("backup_to_mirror"):
                    continue
                w_path = str(w.get("path") or "").strip()
                w_name = re.sub(r"[^A-Za-z0-9_-]", "_", str(w.get("name") or "custom"))[:32] or "custom"
                if w_path and os.path.isdir(w_path):
                    log(f"Mirroring custom watch dir '{w_name}'...", log_file)
                    rsync_mirror(
                        w_path,
                        str(bk_root / "Custom_Watch_Mirror" / w_name),
                        str(del_root / "CloudData" / date_tag / f"_watch_{w_name}"),
                        ["lost+found"],
                        log_file,
                    )

            prune_deleted_archive(del_root, int(mirror.get("retention_days", 30)))
            archive_configs(bk_root / "System_Configs", int(mirror.get("sys_configs_keep", 7)), log_file)
            log("=== Scheduled NAS Backup Run Completed Successfully ===", log_file)
            send_success_alert(cfg, f"Immich DB + CloudData + Configs synced ({date_tag})")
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
