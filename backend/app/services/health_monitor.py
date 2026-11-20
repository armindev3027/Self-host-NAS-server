"""Proactive NAS health monitoring across backups, disks, SMART, mounts, and containers."""

from __future__ import annotations

import os
from typing import Any

from ..config import HubConfig
from .backup_service import read_log_tail
from .hardware_profiler import read_power_and_thermal
from .runner import run_cmd


def _last_backup_failed(cfg: HubConfig) -> tuple[bool, str]:
    mb = cfg.modules.mirror_backup
    if not mb.enabled:
        return False, ""
    res = run_cmd(
        ["systemctl", "show", mb.service_unit, "--property=Result,ActiveState,SubState"],
        timeout=4,
    )
    if res.returncode == 0 and ("Result=exit-code" in res.stdout or "SubState=failed" in res.stdout):
        tail = read_log_tail(mb.log_file, lines=20)
        err_ln = next((ln for ln in reversed(tail) if "ERROR:" in ln or "[FATAL]" in ln), "Service exited with error")
        return True, err_ln
    return False, ""


def collect_system_alerts(
    cfg: HubConfig,
    mounts: list[dict[str, Any]],
    smart: list[dict[str, Any]],
    containers: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Evaluate active host health and emit prioritized actionable alerts."""
    alerts: list[dict[str, Any]] = []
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
    expected: list[str] = ["selfhost-nas-caddy"]
    if cfg.modules.filebrowser.enabled:
        expected.append(cfg.modules.filebrowser.container)
    if cfg.modules.immich.enabled:
        expected.append(cfg.modules.immich.server_container)
        expected.append(cfg.modules.immich.postgres_container)
    for cname in expected:
        c = c_map.get(cname)
        if c and (c["state"] != "running" or not c["healthy"]):
            alerts.append({
                "code": f"container_down_{cname}",
                "severity": "warn" if c["state"] == "running" else "error",
                "page": "services",
                "title_en": f"Service container issue: {cname}",
                "title_fa": f"اختلال در کانتینر {cname}",
                "detail_en": f"State: {c['status'] or c['state']}",
                "detail_fa": f"وضعیت فعلی: {c['status'] or c['state']}",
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
