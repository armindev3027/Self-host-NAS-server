"""Proactive NAS health monitoring across backups, disks, SMART, mounts, and containers."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from ..config import HubConfig
from ..operations import latest_operation, operation_history
from .backup_service import read_log_tail
from .docker_service import expected_container_names, uses_native_proxy
from .hardware_profiler import read_power_and_thermal
from .runner import run_cmd
from .capacity_guard import configured_capacity
from .storage_transaction import public_status
from .protected_storage import unregistered_pool_roles


def _last_backup_failed(cfg: HubConfig) -> tuple[bool, str]:
    mb = cfg.modules.mirror_backup
    if not mb.enabled:
        return False, ""
    operation_history(limit=1)
    latest = latest_operation("backup")
    if latest and latest["status"] in ("failed", "interrupted"):
        return True, latest["error"] or "Backup did not finish successfully"
    res = run_cmd(
        ["systemctl", "show", mb.service_unit, "--property=Result,ActiveState,SubState"],
        timeout=4,
    )
    if res.returncode == 0 and ("Result=exit-code" in res.stdout or "SubState=failed" in res.stdout):
        tail = read_log_tail(mb.log_file, lines=20)
        err_ln = next((ln for ln in reversed(tail) if "ERROR:" in ln or "[FATAL]" in ln), "Service exited with error")
        return True, err_ln
    return False, ""


def _backup_quiescing_writers() -> dict[str, str]:
    """Return identities confirmed paused by the scheduled backup itself."""
    try:
        state = operation_history(limit=1)
    except Exception:
        return {}
    current = state.get("current") or {}
    if not (state.get("busy") and current.get("status") == "running" and current.get("kind") == "backup"):
        return {}
    result = current.get("result")
    writers = result.get("paused_writers") if isinstance(result, dict) else None
    return writers if isinstance(writers, dict) else {}


def collect_system_alerts(
    cfg: HubConfig,
    mounts: list[dict[str, Any]],
    smart: list[dict[str, Any]],
    containers: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Evaluate active host health and emit prioritized actionable alerts."""
    alerts: list[dict[str, Any]] = []
    if unregistered_pool_roles(cfg):
        alerts.append({
            "code": "storage_identity_review_required", "severity": "error", "page": "storage",
            "title_en": "Confirm the original disks",
            "title_fa": "تأیید دیسک‌های اصلی لازم است",
            "detail_en": "Review the displayed disk identities in Storage before starting services or writing data.",
            "detail_fa": "پیش از راه‌اندازی سرویس‌ها یا نوشتن داده، شناسه‌های نمایش‌داده‌شده را در صفحهٔ ذخیره‌سازی بررسی و تأیید کنید.",
        })
    try:
        from .stack_orchestrator import stacks_needing_sync
        stale_stacks = stacks_needing_sync(cfg)
    except Exception:
        stale_stacks = []  # A read-only hint must never hide the other alerts.
    if stale_stacks:
        names = ", ".join("Immich" if key == "immich" else "FileBrowser" for key in stale_stacks)
        alerts.append({
            "code": "stack_sync_available", "severity": "warn", "page": "services",
            "title_en": f"App settings update ready: {names}",
            "title_fa": f"به‌روزرسانی تنظیمات برنامه‌ها آماده است: {names}",
            "detail_en": "An update improved these apps' settings. To apply them, open Services > More Options and select Deploy / Sync Managed Stacks. The apps restart for a few seconds; your photos and files are not changed.",
            "detail_fa": "با آپدیت اخیر، تنظیمات این برنامه‌ها بهتر شده است. برای اعمال، به «سرویس‌ها» بروید، «گزینه‌های بیشتر» را باز کنید و «همگام‌سازی و استقرار استک‌ها» را بزنید. برنامه‌ها چند ثانیه ری‌استارت می‌شوند؛ عکس‌ها و فایل‌های شما تغییر نمی‌کنند.",
        })
    if public_status()['needs_recovery']:
        alerts.append({'code': 'storage_configuration_recovery', 'severity': 'error', 'page': 'storage',
                       'title_en': 'Storage configuration recovery required', 'title_fa': 'تنظیمات فضای ذخیره‌سازی نیاز به بازیابی دارد',
                       'detail_en': 'Data services and changes are blocked. Run the OS-root storage recovery tool and review the interrupted operation.',
                       'detail_fa': 'تغییرات و سرویس‌های داده مسدودند. ابزار بازیابی تنظیمات را با دسترسی مدیر لینوکس اجرا و عملیات قطع‌شده را بررسی کنید.'})
    if cfg.modules.mirror_backup.enabled:
        timer=run_cmd(['systemctl','is-active',cfg.modules.mirror_backup.timer_unit],timeout=5)
        if timer.returncode or timer.stdout.strip()!='active':
            alerts.append({'code':'backup_schedule_inactive','severity':'error','page':'backups',
                           'title_en':'Automatic backup is not running','title_fa':'بکاپ خودکار فعال نیست',
                           'detail_en':'Backup storage is configured, but its timer is inactive. Review storage and enable the backup schedule.',
                           'detail_fa':'فضای بکاپ تنظیم شده اما زمان‌بندی در حال اجرا نیست. وضعیت دیسک و زمان‌بندی بکاپ را بررسی کنید.'})
    try:
        for item in configured_capacity(cfg):
            if item["critical"]:
                alerts.append({"code": "storage_headroom_" + item["path"], "severity": "error", "page": "storage",
                    "title_en": "Storage safety reserve reached", "title_fa": "فضای ذخیره ایمنی دیسک رو به اتمام است",
                    "detail_en": f"Free space is below the safety reserve: {item['path']}. Managed writers may be stopped; clear space and restart manually.",
                    "detail_fa": f"فضای خالی از حاشیه ایمنی کمتر شده است: {item['path']}. پس از آزادکردن فضا، سرویس‌های متوقف‌شده را دستی راه‌اندازی کنید."})
    except OSError:
        alerts.append({"code": "capacity_unavailable", "severity": "error", "page": "storage", "title_en": "Storage capacity could not be inspected", "title_fa": "بررسی فضای خالی ناموفق بود", "detail_en": "Check disk access before writing", "detail_fa": "قبل از نوشتن، اتصال و دسترسی دیسک را بررسی کنید"})
    warn_pct = max(50, min(98, cfg.storage.disk_warn_pct))
    temp_warn = max(40, min(75, cfg.storage.temp_warn_c))

    bk_failed, bk_detail = _last_backup_failed(cfg)
    if bk_failed:
        alerts.append({
            "code": "backup_last_failed",
            "severity": "error",
            "page": "backups",
            "title_en": "Last scheduled backup run failed",
            "title_fa": "آخرین اجرای بکاپ خودکار با خطا متوقف شده است",
            "detail_en": bk_detail,
            "detail_fa": f"جزئیات خطا: {bk_detail}",
        })

    for m in mounts:
        if m["role"] != "os" and not m.get("mounted", True) and m.get("path"):
            alerts.append({
                "code": f"mount_offline_{m['role']}",
                "severity": "error",
                "page": "storage",
                "title_en": f"Storage mount offline: {m['path']}",
                "title_fa": f"مسیر ذخیره‌سازی مانت نیست: {m['path']}",
                "detail_en": f"{m['label']} is not mounted.",
                "detail_fa": f"دیسک یا پارتیشن «{m['label']}» متصل نیست؛ بکاپ و سرویس‌ها ممکن است متوقف شوند.",
            })
        elif m.get("mounted") and m.get("pct", 0) >= 95:
            alerts.append({
                "code": f"disk_critical_{m['role']}",
                "severity": "error",
                "page": "storage",
                "title_en": f"Critical disk usage on {m['label']} ({m['pct']}%)",
                "title_fa": f"پر شدن بحرانی دیسک {m['label']} ({m['pct']}٪)",
                "detail_en": f"Only {m['free_h']} free at {m['path']}.",
                "detail_fa": f"فقط {m['free_h']} فضای آزاد در {m['path']} باقی مانده است.",
            })
        elif m.get("mounted") and m.get("pct", 0) >= warn_pct:
            alerts.append({
                "code": f"disk_warn_{m['role']}",
                "severity": "warn",
                "page": "storage",
                "title_en": f"High disk usage on {m['label']} ({m['pct']}%)",
                "title_fa": f"فضای دیسک {m['label']} رو به اتمام است ({m['pct']}٪)",
                "detail_en": f"{m['free_h']} remaining at {m['path']}.",
                "detail_fa": f"تنها {m['free_h']} فضای خالی در {m['path']} باقی مانده است.",
            })

    for d in smart:
        bad = d.get("reallocated", 0) + d.get("pending", 0) + d.get("uncorrectable", 0)
        if d.get("passed") is None and bad == 0:
            alerts.append({
                "code": f"smart_unavailable_{d['name']}",
                "severity": "warn",
                "page": "storage",
                "title_en": f"Drive health could not be confirmed: {d['device']}",
                "title_fa": f"سلامت هارد قابل تأیید نیست: {d['device']}",
                "detail_en": "SMART status is unavailable. This does not prove a drive failure or a healthy drive.",
                "detail_fa": "اطلاعات SMART در دسترس نیست؛ سلامت یا خرابی دیسک تأیید نشده است.",
            })
        if d.get("passed") is False or bad > 0:
            alerts.append({
                "code": f"smart_warn_{d['name']}",
                "severity": "error",
                "page": "storage",
                "title_en": f"SMART hardware warning on {d['device']}",
                "title_fa": f"هشدار سلامت فیزیکی (SMART) روی {d['device']}",
                "detail_en": f"Bad sectors: {bad}. Back up data and plan drive replacement.",
                "detail_fa": f"بدسکتور ثبت‌شده: {bad}. فوراً از صحت بکاپ‌ها مطمئن شوید.",
            })
        temp = d.get("temp_c")
        if temp is not None and temp >= 60:
            alerts.append({
                "code": f"temp_critical_{d['name']}",
                "severity": "error",
                "page": "storage",
                "title_en": f"Drive overheating: {d['device']} ({temp}°C)",
                "title_fa": f"داغ شدن شدید هارد {d['device']} ({temp}°C)",
                "detail_en": "Improve case ventilation immediately.",
                "detail_fa": "دمای هارد بیش از حد مجاز است؛ خنک‌سازی کیس را بررسی کنید.",
            })
        elif temp is not None and temp >= temp_warn:
            alerts.append({
                "code": f"temp_warn_{d['name']}",
                "severity": "warn",
                "page": "storage",
                "title_en": f"Elevated drive temperature: {d['device']} ({temp}°C)",
                "title_fa": f"افزایش دمای هارد {d['device']} ({temp}°C)",
                "detail_en": f"Exceeds warning threshold ({temp_warn}°C).",
                "detail_fa": f"دما از آستانه هشدار ({temp_warn}°C) بالاتر رفته است.",
            })

    c_map = {c["name"]: c for c in containers}
    native_proxy = uses_native_proxy()
    expected = expected_container_names(cfg, native_proxy=native_proxy)
    if native_proxy:
        proxy_res = run_cmd(["systemctl", "is-active", "selfhost-nas-proxy.service"], timeout=4)
        proxy_state = proxy_res.stdout.strip() or "unknown"
        if proxy_res.returncode != 0 or proxy_state != "active":
            alerts.append({
                "code": "service_down_selfhost-nas-proxy",
                "severity": "error",
                "page": "services",
                "title_en": "Management proxy service issue: selfhost-nas-proxy.service",
                "title_fa": "اختلال در سرویس پروکسی مدیریت (selfhost-nas-proxy.service)",
                "detail_en": f"State: {proxy_state}",
                "detail_fa": f"وضعیت فعلی: {proxy_state}",
            })
    quiesced_writers = _backup_quiescing_writers()
    for cname in sorted(expected):
        c = c_map.get(cname)
        recorded_id = quiesced_writers.get(cname)
        observed_id = c.get("id", "") if c else ""
        paused_here = (
            isinstance(recorded_id, str) and isinstance(observed_id, str)
            and len(observed_id) >= 12 and recorded_id.startswith(observed_id)
        )
        if paused_here and c and c.get("state") == "exited":
            status_txt = str(c.get("status") or "")
            if status_txt.startswith(("Exited (0)", "Exited (143)")):
                continue
        if not c or c["state"] != "running" or not c["healthy"]:
            alerts.append({
                "code": f"container_down_{cname}",
                "severity": "warn" if c and c["state"] == "running" else "error",
                "page": "services",
                "title_en": f"Service container issue: {cname}",
                "title_fa": f"اختلال در کانتینر {cname}",
                "detail_en": f"State: {c['status'] or c['state']}" if c else "Expected container was not found or Docker could not be inspected.",
                "detail_fa": f"وضعیت فعلی: {c['status'] or c['state']}" if c else "کانتینر مورد انتظار یافت نشد یا بررسی Docker ناموفق بود.",
            })

    for w in cfg.storage.custom_watch_dirs:
        if w.path and not os.path.isdir(w.path):
            alerts.append({
                "code": f"watch_missing_{w.name}",
                "severity": "warn",
                "page": "backups",
                "title_en": f"Watched folder missing: {w.name}",
                "title_fa": f"مسیر پایش‌شده یافت نشد: {w.name}",
                "detail_en": f"Path not found on disk: {w.path}",
                "detail_fa": f"مسیر {w.path} روی دیسک پیدا نشد.",
            })

    bat = read_power_and_thermal().get("battery") or {}
    if bat.get("present") and bat.get("on_battery"):
        pct = bat.get("percent")
        pct_txt = f" ({pct}%)" if pct is not None else ""
        alerts.append({
            "code": "power_on_battery",
            "severity": "warn",
            "page": "overview",
            "title_en": f"AC power lost — running on battery{pct_txt}",
            "title_fa": f"برق شهری قطع شده — سرور روی باتری است{pct_txt}",
            "detail_en": "Connect AC power soon or shut down safely from Overview.",
            "detail_fa": "در صورت تداوم قطعی برق، از صفحه نمای کلی سرور را به‌صورت ایمن خاموش کنید.",
        })

    return alerts
