"""Background health guardian, daily digest scheduler, and two-way Telegram Bot assistant."""

from __future__ import annotations

import datetime
import logging
import os
import re
import threading
import time
from pathlib import Path
from typing import Any

from ..config import HubConfig, load_config
from .backup_service import get_backup_summary, trigger_backup_run
from .disk_service import fmt_bytes, get_mount_usage, get_smart_disks
from .docker_service import expected_container_names, list_containers, uses_native_proxy
from .health_monitor import collect_system_alerts
from .immich_service import get_immich_stats
from .notification_center import add_notification, list_notifications, reconcile_health_transitions
from .notifications import _build_client, send_telegram_text
from .runner import run_cmd

_STOP_EVENT = threading.Event()
_BG_THREAD: threading.Thread | None = None
_TG_THREAD: threading.Thread | None = None
_BOT_STARTED_AT: float = time.time()
_LOGGER = logging.getLogger(__name__)

_HEALTH_CHECK_INTERVAL_SECONDS = 600.0
_BOOT_HEALTH_GRACE_SECONDS = 180.0
_BOOT_STARTING_MAX_SECONDS = 300.0
_BOOT_STARTING_RETRY_SECONDS = 15.0


def _read_host_uptime_seconds() -> float | None:
    try:
        return float(Path("/proc/uptime").read_text().split()[0])
    except (OSError, ValueError, IndexError):
        return None


def _boot_grace_seconds() -> float:
    raw = os.environ.get("SELFHOST_NAS_BOOT_HEALTH_GRACE_SECONDS")
    if raw is not None:
        try:
            return max(0.0, float(raw))
        except ValueError:
            pass
    return _BOOT_HEALTH_GRACE_SECONDS


def _boot_containers_still_starting(
    cfg: HubConfig,
    containers: list[dict[str, Any]],
    *,
    uptime: float | None,
    grace: float,
) -> bool:
    if uptime is None or grace <= 0:
        return False
    if uptime >= max(grace, _BOOT_STARTING_MAX_SECONDS):
        return False
    expected = expected_container_names(cfg, native_proxy=uses_native_proxy())
    if not expected:
        return False
    if not containers:
        docker_state = run_cmd(["systemctl", "is-active", "docker.service"], timeout=4)
        return docker_state.stdout.strip() == "activating"
    c_map = {c.get("name"): c for c in containers}
    for cname in expected:
        c = c_map.get(cname)
        if not c:
            continue
        status_txt = str(c.get("status") or "").lower()
        if c.get("state") == "running" and re.search(r"\bstarting\b", status_txt):
            return True
    return False


def _run_guardian_health_step(cfg: HubConfig, *, initial: bool) -> tuple[bool, float]:
    """Run one background health check, deferring during early host boot startup.

    Returns ``(completed, next_delay_seconds)``. While boot startup settles,
    ``completed`` stays ``False`` so the initial reconciliation runs promptly
    once Docker and managed containers finish booting instead of firing
    transient ``container_down_*`` notifications.
    """
    uptime = _read_host_uptime_seconds() if initial else None
    grace = _boot_grace_seconds() if initial else 0.0
    if initial and uptime is not None and uptime < grace:
        return False, min(_BOOT_STARTING_RETRY_SECONDS, max(1.0, grace - uptime))

    containers = list_containers(cfg)
    if initial and _boot_containers_still_starting(cfg, containers, uptime=uptime, grace=grace):
        return False, _BOOT_STARTING_RETRY_SECONDS

    mounts = _collect_mounts(cfg)
    smart = get_smart_disks()
    alerts = collect_system_alerts(cfg, mounts, smart, containers)
    reconcile_health_transitions(cfg, alerts, dispatch_external=True)
    return True, _HEALTH_CHECK_INTERVAL_SECONDS


def _read_quick_metrics() -> dict[str, Any]:
    load_1 = os.getloadavg()[0] if hasattr(os, "getloadavg") else 0.0
    uptime_h = "N/A"
    uptime_sec = _read_host_uptime_seconds()
    if uptime_sec is not None:
        sec = int(uptime_sec)
        days, rem = divmod(sec, 86400)
        hours, rem = divmod(rem, 3600)
        uptime_h = f"{days}d {hours}h {rem // 60}m" if days else f"{hours}h {rem // 60}m"
    mem_total = mem_avail = 0
    try:
        for ln in Path("/proc/meminfo").read_text().splitlines():
            if ln.startswith("MemTotal:"):
                mem_total = int(ln.split()[1]) * 1024
            elif ln.startswith("MemAvailable:"):
                mem_avail = int(ln.split()[1]) * 1024
    except OSError:
        pass
    mem_used = max(0, mem_total - mem_avail)
    mem_pct = round((mem_used / mem_total) * 100, 1) if mem_total else 0.0
    return {
        "load1": round(load_1, 2),
        "uptime": uptime_h,
        "mem_used_h": fmt_bytes(mem_used),
        "mem_total_h": fmt_bytes(mem_total),
        "mem_pct": mem_pct,
    }


def _collect_mounts(cfg: HubConfig) -> list[dict[str, Any]]:
    subpool_ok = True  # Dedicated folders may live under a mounted data volume.
    mounts = [get_mount_usage("/", "OS Root", "os")]
    if cfg.storage.live_path:
        mounts.append(get_mount_usage(cfg.storage.live_path, "Live Pool", "live", allow_subpool=subpool_ok))
    if cfg.storage.pc_data_path:
        mounts.append(get_mount_usage(cfg.storage.pc_data_path, "PC Data", "pc_data"))
    if cfg.storage.backup_path:
        mounts.append(get_mount_usage(cfg.storage.backup_path, "Backup Pool", "backup"))
    return mounts


def format_status_report(cfg: HubConfig, *, daily: bool = False) -> str:
    """Build a crisp status report for Telegram (/status or scheduled daily digest)."""
    fa = cfg.app.language == "fa"
    m = _read_quick_metrics()
    mounts = _collect_mounts(cfg)
    containers = list_containers(cfg)
    running_c = sum(1 for c in containers if c.get("state") == "running")
    smart = get_smart_disks()
    alerts = collect_system_alerts(cfg, mounts, smart, containers)

    header = (
        f"📊 گزارش روزانه سرور {cfg.app.name}" if (fa and daily)
        else f"📊 Daily Digest — {cfg.app.name}" if daily
        else f"🖥 وضعیت زنده {cfg.app.name}" if fa
        else f"🖥 Live Status — {cfg.app.name}"
    )
    lines = [header]
    if fa:
        lines.append(f"⏱ آپتایم: {m['uptime']} | بار CPU: {m['load1']}")
        lines.append(f"🧠 رم: {m['mem_used_h']} / {m['mem_total_h']} ({m['mem_pct']}٪)")
        lines.append(f"🐳 کانتینرها: {running_c}/{len(containers)} فعال")
    else:
        lines.append(f"⏱ Uptime: {m['uptime']} | Load: {m['load1']}")
        lines.append(f"🧠 RAM: {m['mem_used_h']} / {m['mem_total_h']} ({m['mem_pct']}%)")
        lines.append(f"🐳 Containers: {running_c}/{len(containers)} running")

    for mt in mounts:
        state_icon = "✅" if mt.get("mounted") else "❌"
        lines.append(f"{state_icon} {mt['label']}: {mt.get('free_h', '?')} free ({mt.get('pct', 0)}%)")

    if cfg.modules.immich.enabled:
        imm = get_immich_stats(cfg)
        if imm.get("healthy"):
            lines.append(
                f"📸 Immich: {imm.get('assets') or 0} items ({imm.get('albums') or 0} albums, {imm.get('users') or 0} users)"
            )

    if alerts:
        lines.append(f"⚠️ {'هشدار فعال' if fa else 'Active alerts'}: {len(alerts)}")
        for a in alerts[:3]:
            lines.append(f"  • {a['title_fa'] if fa else a['title_en']}")
    else:
        lines.append("✅ همه سرویس‌ها و دیسک‌ها در وضعیت سالم هستند" if fa else "✅ All systems healthy")
    return "\n".join(lines)


def _format_smart_report(cfg: HubConfig) -> str:
    fa = cfg.app.language == "fa"
    smart = get_smart_disks()
    if not smart:
        return "اطلاعات SMART در دسترس نیست." if fa else "No SMART drive telemetry available."
    lines = ["🩺 وضعیت سلامت دیسک‌ها (SMART)" if fa else "🩺 SMART Drive Health"]
    for d in smart:
        ok_icon = "✅" if d.get("passed") is not False else "🚨"
        temp = f"{d['temp_c']}°C" if d.get("temp_c") is not None else "—"
        bad = d.get("reallocated", 0) + d.get("pending", 0) + d.get("uncorrectable", 0)
        lines.append(f"{ok_icon} {d['device']} ({d['model']}) — {temp} | bad sectors: {bad}")
    return "\n".join(lines)


def _format_backup_report(cfg: HubConfig) -> str:
    fa = cfg.app.language == "fa"
    if not cfg.modules.mirror_backup.enabled:
        return "ماژول بکاپ آینه‌ای غیرفعال است." if fa else "Mirror backup module is disabled."
    bk = get_backup_summary(cfg, include_dir_walk=False)
    timer = bk.get("timer", {})
    lines = ["🛡 وضعیت بکاپ آینه‌ای" if fa else "🛡 Mirror Backup Status"]
    lines.append(f"⏱ Next: {timer.get('next_run') or '—'} | Last: {timer.get('last_trigger') or '—'}")
    for p in bk.get("pairs", []):
        st = "✅" if p.get("synced") else "⏳"
        lines.append(f"{st} {p['key']}: {p['dst'].get('human', '?')} ({p['dst'].get('files', 0)} files)")
    logs = bk.get("logs") or []
    if logs:
        lines.append(f"📜 {logs[-1]}")
    return "\n".join(lines)


def _format_alerts_report(cfg: HubConfig) -> str:
    fa = cfg.app.language == "fa"
    mounts = _collect_mounts(cfg)
    alerts = collect_system_alerts(cfg, mounts, get_smart_disks(), list_containers(cfg))
    feed = list_notifications(limit=5)["items"]
    lines = ["🔔 هشدارها و اعلان‌های اخیر" if fa else "🔔 Active Alerts & Recent Events"]
    if alerts:
        for a in alerts[:5]:
            lines.append(f"🚨 {a['title_fa'] if fa else a['title_en']}")
    else:
        lines.append("✅ هشدار زنده فعالی وجود ندارد." if fa else "✅ No active live alerts.")
    if feed:
        lines.append("— — —")
        for item in feed[:4]:
            lines.append(f"[{item['ts'][-8:]}] {item['title_fa'] if fa else item['title_en']}")
    return "\n".join(lines)


def handle_bot_command(cfg: HubConfig, text: str) -> str:
    """Process a Telegram command strictly from the authorized chat and return reply text."""
    cmd = (text or "").strip().split()[0].split("@")[0].lower() if text and text.strip() else ""
    fa = cfg.app.language == "fa"

    if cmd in ("/start", "/help"):
        if fa:
            return (
                f"🤖 دستیار {cfg.app.name}\n"
                "/status — وضعیت کلی سرور، رم، فضا و کانتینرها\n"
                "/smart — سلامت و دمای هاردها (SMART)\n"
                "/backup — وضعیت آخرین بکاپ و آرشیو\n"
                "/run_backup — اجرای فوری بکاپ آینه‌ای\n"
                "/alerts — مشاهده هشدارهای فعال و اعلان‌های اخیر\n"
                "/help — نمایش این راهنما"
            )
        return (
            f"🤖 {cfg.app.name} Assistant\n"
            "/status — CPU, RAM, disk mounts & containers\n"
            "/smart — Drive SMART health & temperatures\n"
            "/backup — Mirror backup status & schedule\n"
            "/run_backup — Trigger mirror backup immediately\n"
            "/alerts — Active alerts & recent feed events\n"
            "/help — Show command list"
        )
    if cmd == "/status":
        return format_status_report(cfg, daily=False)
    if cmd == "/smart":
        return _format_smart_report(cfg)
    if cmd == "/backup":
        return _format_backup_report(cfg)
    if cmd == "/alerts":
        return _format_alerts_report(cfg)
    if cmd == "/run_backup":
        try:
            ok, msg = trigger_backup_run(cfg)
        except Exception as exc:
            ok, msg = False, str(exc)
        add_notification(
            cfg,
            category="backups",
            severity="info" if ok else "warn",
            code="telegram_run_backup",
            title_en="Backup triggered from Telegram Bot" if ok else "Telegram backup trigger skipped",
            title_fa="بکاپ فوری از طریق ربات تلگرام شروع شد" if ok else "درخواست اجرای بکاپ از تلگرام انجام نشد",
            detail_en=msg,
            detail_fa=msg,
            source="telegram_bot",
            dispatch_external=False,
        )
        if fa:
            return "✅ بکاپ فوری آینه‌ای استارت خورد!" if ok else f"⚠️ امکان شروع نبود: {msg}"
        return f"✅ Mirror backup triggered: {msg}" if ok else f"⚠️ Skipped: {msg}"

    return (
        "دستور نامعتبر بود. /help را بفرستید." if fa else "Unknown command. Send /help for options."
    )


def process_telegram_update(cfg: HubConfig, update: dict[str, Any]) -> bool:
    """Validate chat_id against allowlist and respond if authorized."""
    msg = update.get("message") or {}
    chat = msg.get("chat") or {}
    chat_id = str(chat.get("id", "")).strip()
    allowed_chat = cfg.notifications.telegram_chat_id.strip()
    text = str(msg.get("text") or "").strip()
    if not allowed_chat or chat_id != allowed_chat or not text.startswith("/"):
        return False
    msg_date = msg.get("date")
    if isinstance(msg_date, (int, float)) and not isinstance(msg_date, bool) and msg_date < (_BOT_STARTED_AT - 60):
        return False
    cmd = text.split()[0].split("@")[0].lower()
    chat_type = str(chat.get("type") or "").strip().lower()
    is_group = chat_type in ("group", "supergroup") or allowed_chat.startswith("-")
    if is_group and cmd == "/run_backup":
        fa = cfg.app.language == "fa"
        reply = (
            "⚠️ دستور /run_backup در چت گروهی غیرفعال است؛ فقط از چت خصوصی مالک مجاز است."
            if fa
            else "⚠️ /run_backup is disabled in group chats; use the private owner chat."
        )
    else:
        reply = handle_bot_command(cfg, text)
    ok, _ = send_telegram_text(
        cfg.notifications.telegram_bot_token,
        allowed_chat,
        reply,
        proxy_url=cfg.notifications.telegram_proxy_url,
    )
    return ok


def _guardian_loop() -> None:
    next_health_check = float("-inf")
    health_initialized = False
    last_capacity_check = float("-inf")
    last_port_check = float("-inf")
    last_digest_date = ""

    while not _STOP_EVENT.is_set():
        try:
            cfg = load_config()
        except Exception:
            _LOGGER.exception("Guardian failed loading configuration; retrying")
            _STOP_EVENT.wait(5.0)
            continue
        now = time.monotonic()
        if cfg.app.wizard_completed and now - last_capacity_check >= 20:
            last_capacity_check = now
            try:
                from .capacity_guard import enforce_capacity_guard
                enforce_capacity_guard(cfg)
            except Exception:
                # The operation journal records guarded stop failures. Health
                # alerts continue to report low headroom; never auto-resume.
                pass
        if cfg.app.wizard_completed and now - last_port_check >= 60:
            last_port_check = now
            from .published_port_guard import ensure_published_port_guard
            ensure_published_port_guard(cfg)  # Never raises; logs state changes.

        # 1. Periodic health monitoring (every 10 minutes, after host boot settles)
        if cfg.app.wizard_completed and now >= next_health_check:
            try:
                completed, delay = _run_guardian_health_step(cfg, initial=not health_initialized)
                if completed:
                    health_initialized = True
                next_health_check = now + delay
            except Exception:
                next_health_check = now + (
                    _BOOT_STARTING_RETRY_SECONDS if not health_initialized else _HEALTH_CHECK_INTERVAL_SECONDS
                )

        # 2. Daily digest check (once per day within a 15-minute window of target HH:MM)
        notif = cfg.notifications
        if (
            notif.daily_summary_enabled
            and notif.telegram_bot_token.strip()
            and notif.telegram_chat_id.strip()
        ):
            now_dt = datetime.datetime.now()
            today_str = now_dt.strftime("%Y-%m-%d")
            target_hm = notif.daily_summary_time.strip() or "22:30"
            try:
                t_hour, t_min = map(int, target_hm.split(":", 1))
                now_mins = now_dt.hour * 60 + now_dt.minute
                target_mins = t_hour * 60 + t_min
                in_window = 0 <= (now_mins - target_mins) <= 15
            except ValueError:
                in_window = False
            if last_digest_date != today_str and in_window:
                last_digest_date = today_str
                try:
                    report = format_status_report(cfg, daily=True)
                    send_telegram_text(
                        notif.telegram_bot_token,
                        notif.telegram_chat_id,
                        report,
                        proxy_url=notif.telegram_proxy_url,
                    )
                except Exception:
                    pass

        _STOP_EVENT.wait(5.0)


def _telegram_poll_loop() -> None:
    offset: int | None = None
    while not _STOP_EVENT.is_set():
        try:
            cfg = load_config()
        except Exception:
            _STOP_EVENT.wait(5.0)
            continue
        notif = cfg.notifications
        token = notif.telegram_bot_token.strip()
        if not (notif.telegram_bot_enabled and token and notif.telegram_chat_id.strip()):
            _STOP_EVENT.wait(5.0)
            continue
        payload: dict[str, Any] = {"timeout": 12, "allowed_updates": ["message"]}
        if offset is not None:
            payload["offset"] = offset
        try:
            with _build_client(proxy_url=notif.telegram_proxy_url, timeout=18.0) as client:
                resp = client.post(f"https://api.telegram.org/bot{token}/getUpdates", json=payload)
            if resp.is_success:
                data = resp.json()
                for upd in data.get("result") or []:
                    uid = int(upd.get("update_id", 0))
                    if offset is None or uid >= offset:
                        offset = uid + 1
                    try:
                        process_telegram_update(cfg, upd)
                    except Exception:
                        _LOGGER.exception("Failed handling Telegram update %s", uid)
                continue
            _LOGGER.warning("Telegram getUpdates returned HTTP %s", resp.status_code)
            _STOP_EVENT.wait(5.0)
        except Exception:
            _STOP_EVENT.wait(8.0)


def start_background_guardian() -> None:
    global _BG_THREAD, _TG_THREAD, _BOT_STARTED_AT
    if os.environ.get("SELFHOST_NAS_SKIP_BG_DEPLOY"):
        return
    _STOP_EVENT.clear()
    _BOT_STARTED_AT = time.time()
    if _BG_THREAD is None or not _BG_THREAD.is_alive():
        _BG_THREAD = threading.Thread(target=_guardian_loop, name="nas-guardian", daemon=True)
        _BG_THREAD.start()
    if _TG_THREAD is None or not _TG_THREAD.is_alive():
        _TG_THREAD = threading.Thread(target=_telegram_poll_loop, name="nas-telegram-poll", daemon=True)
        _TG_THREAD.start()


def stop_background_guardian() -> None:
    _STOP_EVENT.set()
