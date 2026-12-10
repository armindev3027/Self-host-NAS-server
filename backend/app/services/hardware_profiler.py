"""Host CPU, RAM, Swap, port conflict, and smart storage-tier recommendations."""

from __future__ import annotations

import os
import platform
import re
import shutil
from pathlib import Path
from typing import Any

from .disk_service import fmt_bytes
from .runner import run_cmd

SINGLE_DISK_POOL = "/srv/selfhost-nas"


def read_mem_and_swap() -> dict[str, Any]:
    mem_total = mem_avail = swap_total = swap_free = 0
    try:
        for line in Path("/proc/meminfo").read_text(encoding="utf-8", errors="replace").splitlines():
            parts = line.split()
            if len(parts) < 2 or not parts[1].isdigit():
                continue
            val = int(parts[1]) * 1024
            if line.startswith("MemTotal:"):
                mem_total = val
            elif line.startswith("MemAvailable:"):
                mem_avail = val
            elif line.startswith("SwapTotal:"):
                swap_total = val
            elif line.startswith("SwapFree:"):
                swap_free = val
    except OSError:
        pass
    return {
        "ram_total": mem_total,
        "ram_total_h": fmt_bytes(mem_total),
        "ram_avail": mem_avail,
        "ram_avail_h": fmt_bytes(mem_avail),
        "swap_total": swap_total,
        "swap_total_h": fmt_bytes(swap_total),
        "swap_free": swap_free,
    }


def read_power_and_thermal() -> dict[str, Any]:
    """Read host CPU package/zone temperature and laptop battery/UPS status if present."""
    cpu_temp_c: int | None = None
    thermal_root = Path("/sys/class/thermal")
    if thermal_root.is_dir():
        temps: list[int] = []
        pkg_temps: list[int] = []
        for zone in thermal_root.glob("thermal_zone*"):
            try:
                raw_t = int((zone / "temp").read_text(encoding="utf-8").strip())
                c = round(raw_t / 1000) if raw_t > 200 else raw_t
                if 5 <= c <= 125:
                    ztype = ((zone / "type").read_text(encoding="utf-8").strip().lower() if (zone / "type").is_file() else "")
                    if any(k in ztype for k in ("x86_pkg", "cpu", "core", "k10temp", "soc")):
                        pkg_temps.append(c)
                    temps.append(c)
            except (OSError, ValueError):
                continue
        if pkg_temps:
            cpu_temp_c = max(pkg_temps)
        elif temps:
            cpu_temp_c = max(temps)

    battery: dict[str, Any] = {"present": False, "percent": None, "status": "AC", "on_battery": False}
    ps_root = Path("/sys/class/power_supply")
    if ps_root.is_dir():
        for bat in sorted(ps_root.glob("BAT*")):
            try:
                cap_file = bat / "capacity"
                stat_file = bat / "status"
                pct = int(cap_file.read_text(encoding="utf-8").strip()) if cap_file.is_file() else None
                status = stat_file.read_text(encoding="utf-8").strip() if stat_file.is_file() else "Unknown"
                battery = {
                    "present": True,
                    "percent": pct,
                    "status": status,
                    "on_battery": status.lower() == "discharging",
                }
                break
            except (OSError, ValueError):
                continue

    return {"cpu_temp_c": cpu_temp_c, "battery": battery}


def _check_listening_ports(ports: list[int]) -> dict[int, str]:
    """Return mapping of port -> process description for active TCP listeners."""
    res = run_cmd(["ss", "-tlnpH"], timeout=4)
    found: dict[int, str] = {}
    if res.returncode != 0:
        return found
    for line in res.stdout.splitlines():
        cols = line.split()
        if len(cols) < 2:
            continue
        local_addr = cols[3] if len(cols) >= 4 and ":" in cols[3] else next((c for c in cols if re.search(r":\d+$", c)), "")
        if ":" not in local_addr:
            continue
        port_str = local_addr.rsplit(":", 1)[-1]
        if not port_str.isdigit():
            continue
        port = int(port_str)
        if port in ports:
            m = re.search(r'users:\(\("([^"]+)"', line)
            found[port] = m.group(1) if m else "listening"
    return found


def docker_deployment_ready() -> bool:
    # While Docker unpacks large images on a slow disk, even `docker info`
    # can take tens of seconds. A short limit made setup report a missing
    # Compose on hosts where it was installed and working.
    if run_cmd(["docker", "info"], timeout=30).returncode != 0:
        return False
    compose = run_cmd(["docker", "compose", "version", "--short"], timeout=30)
    version = re.match(r"v?(\d+)\.", compose.stdout.strip())
    return bool(compose.returncode == 0 and version and int(version[1]) >= 2)


def hardware_tier(ram_gb: float | None = None) -> str:
    """Host class used for recommendations and Immich worker counts.

    Linux reports usable RAM after its reservation, slightly below the
    installed 4/8 GiB figures. Keep the vendor default container limits.
    """
    if ram_gb is None:
        total = read_mem_and_swap()["ram_total"]
        ram_gb = round(total / (1024**3), 2) if total else 0.0
    if ram_gb < 3.75:
        return "minimal"
    return "balanced" if ram_gb < 7.5 else "full"


def get_hardware_profile() -> dict[str, Any]:
    """Inspect host CPU, RAM, swap, rootfs space, Docker presence, and port readiness."""
    mem = read_mem_and_swap()
    ram_gb = round(mem["ram_total"] / (1024**3), 2) if mem["ram_total"] else 0.0
    cpu_cores = os.cpu_count() or 1
    arch = platform.machine() or "unknown"

    root_free = 0
    try:
        root_free = shutil.disk_usage("/").free
    except OSError:
        pass

    docker_ready = docker_deployment_ready()
    listeners = _check_listening_ports([80, 445, 2283, 8082, 8090])

    tier = hardware_tier(ram_gb)
    immich_recommended = tier != "minimal"
    ml_recommended = tier == "full"
    if tier == "minimal":
        summary_en = f"Detected {mem['ram_total_h']} of usable RAM. FileBrowser and Samba are suggested for this host."
        summary_fa = f"{mem['ram_total_h']} رم قابل استفاده شناسایی شد. برای این میزبان FileBrowser و Samba پیشنهاد می‌شوند."
    elif tier == "balanced":
        summary_en = f"Detected {mem['ram_total_h']} of usable RAM. Start Immich with local machine learning disabled."
        summary_fa = f"{mem['ram_total_h']} رم قابل استفاده شناسایی شد. برای شروع Immich، پردازش هوش مصنوعی محلی خاموش بماند."
    else:
        summary_en = f"Detected {mem['ram_total_h']} of usable RAM. This host meets the recommendation for Immich with local machine learning."
        summary_fa = f"{mem['ram_total_h']} رم قابل استفاده شناسایی شد. این میزبان رم پیشنهادی برای Immich همراه پردازش هوش مصنوعی محلی را دارد."

    advisories: list[dict[str, str]] = []
    if ram_gb < 6.0 and mem["swap_total"] < 512 * 1024 * 1024:
        advisories.append({
            "code": "no_swap_low_ram",
            "severity": "warn",
            "title_en": "No swap configured on low/medium-RAM host",
            "title_fa": "حافظه Swap روی سرور فعال نیست",
            "detail_en": "Swap can provide extra headroom under host memory pressure.",
            "detail_fa": "Swap در زمان کمبود حافظهٔ میزبان فضای موقت بیشتری فراهم می‌کند.",
            "command_hint": "sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile",
        })
    if not docker_ready:
        advisories.append({
            "code": "docker_missing",
            "severity": "error",
            "title_en": "Docker or Compose plugin not active",
            "title_fa": "سرویس Docker یا افزونه Compose فعال نیست",
            "detail_en": "Deploying Immich and FileBrowser requires Docker Engine and Compose v2 or newer.",
            "detail_fa": "راه‌اندازی Immich و FileBrowser به Docker و افزونهٔ Compose نسخهٔ ۲ یا جدیدتر نیاز دارد.",
            "command_hint": "sudo systemctl enable --now docker",
        })
    native_proxy_active = (
        run_cmd(["systemctl", "is-active", "selfhost-nas-proxy.service"], timeout=4).stdout.strip() == "active"
    )
    caddy_active = (
        native_proxy_active
        or run_cmd(["docker", "inspect", "-f", "{{.State.Running}}", "selfhost-nas-caddy"], timeout=4).stdout.strip().lower() == "true"
    )
    for p, proc in listeners.items():
        if p == 80 and not caddy_active and "docker" not in proc.lower() and "caddy" not in proc.lower():
            known_proc = proc not in ("listening", "unknown", "")
            advisories.append({
                "code": f"port_{p}_conflict",
                "severity": "warn",
                "title_en": f"Port {p} is already in use" + (f" by '{proc}'" if known_proc else ""),
                "title_fa": f"پورت {p} هم‌اکنون اشغال است" + (f" (توسط «{proc}»)" if known_proc else ""),
                "detail_en": "Caddy needs port 80 for single-URL Hub routing. Stop any conflicting web server (nginx/apache2) before starting Caddy.",
                "detail_fa": "Caddy برای آدرس واحد داشبورد به پورت 80 نیاز دارد؛ در صورت تداخل وب‌سرور دیگری مثل nginx یا apache2 آن را متوقف کنید.",
                "command_hint": f"sudo systemctl disable --now {proc}" if known_proc else "sudo ss -tlnp 'sport = :80'",
            })

    return {
        "tier": tier,
        "cpu_cores": cpu_cores,
        "arch": arch,
        "ram_gb": ram_gb,
        **mem,
        **read_power_and_thermal(),
        "root_free": root_free,
        "root_free_h": fmt_bytes(root_free),
        "docker_ready": docker_ready,
        "listening_ports": listeners,
        "immich_recommended": immich_recommended,
        "ml_recommended": ml_recommended,
        "recommended_immich_mem_mb": 0,
        "summary_en": summary_en,
        "summary_fa": summary_fa,
        "advisories": advisories,
    }


def recommend_storage_roles(
    candidate_mounts: list[dict[str, Any]],
    topology: dict[str, Any],
    root_free_bytes: int,
) -> dict[str, Any]:
    """Recommend clean initial Live / PC-Data / Backup paths across 1-disk or multi-disk hosts."""
    if candidate_mounts:
        linux_mounts = [
            m for m in candidate_mounts
            if str(m.get("fstype", "")).lower() in ("ext4", "xfs", "btrfs", "zfs")
        ]
        pool_choices = linux_mounts or candidate_mounts
        best_live = str(pool_choices[0]["target"])
        live_disks = set(pool_choices[0].get("physical_disks") or [])

        backup_candidate = next(
            (
                str(m["target"])
                for m in pool_choices[1:]
                if set(m.get("physical_disks") or []) and not (set(m.get("physical_disks") or []) & live_disks)
            ),
            "",
        )
        return {
            "recommended_live_path": best_live,
            "recommended_backup_path": backup_candidate,
            "single_disk_mode": not bool(backup_candidate) and best_live.startswith("/srv/"),
            "single_disk_candidate": SINGLE_DISK_POOL if root_free_bytes >= 20 * 1024**3 else "",
            "mirror_recommended": bool(backup_candidate),
            "plan_mode": "dual_disk" if backup_candidate else "single_disk",
            "plan_title_en": (
                f"Dual-Disk Protected Setup ({best_live} -> {backup_candidate})"
                if backup_candidate
                else f"Single-Drive NAS Setup ({best_live})"
            ),
            "plan_title_fa": (
                f"چیدمان ایمن دو هارده ({best_live} ← بکاپ روی {backup_candidate})"
                if backup_candidate
                else f"راه‌اندازی تک‌دیسک روی {best_live} (بدون نیاز به هارد دوم)"
            ),
            "plan_desc_en": (
                "Isolated live storage and second physical backup drive detected automatically."
                if backup_candidate
                else "Runs Immich, FileBrowser, and Samba on this drive cleanly without requiring a second backup disk."
            ),
            "plan_desc_fa": (
                "هارد اصلی و هارد بکاپ روی دو دیسک فیزیکی مجزا تشخیص داده شدند؛ بکاپ خودکار آماده فعال‌سازی است."
                if backup_candidate
                else "تمام سرویس‌های اصلی روی همین درایو راه‌اندازی می‌شوند؛ در صورت اتصال هارد دوم در آینده، بکاپ آینه‌ای قابل فعال‌سازی است."
            ),
        }

    # No separate mounted /mnt|/srv|/media partition found -> single-disk / fallback if space permits
    can_use_root_pool = root_free_bytes >= 15 * 1024**3
    return {
        "recommended_live_path": SINGLE_DISK_POOL if can_use_root_pool else "",
        "recommended_backup_path": "",
        "single_disk_mode": True,
        "single_disk_candidate": SINGLE_DISK_POOL,
        "mirror_recommended": False,
        "plan_mode": "single_disk",
        "plan_title_en": f"Single-Disk Personal PC / Server Setup ({SINGLE_DISK_POOL})",
        "plan_title_fa": f"راه‌اندازی سریع تک‌دیسک ({SINGLE_DISK_POOL})",
        "plan_desc_en": "Uses a dedicated folder on your primary drive so you can run a full NAS on a single disk with zero formatting.",
        "plan_desc_fa": "از یک پوشه اختصاصی روی همین سیستم استفاده می‌کند تا بدون نیاز به هارد اضافه یا فرمت دیسک، سرور NAS کامل را بالا بیاورید.",
        "has_unmounted": any(v.get("is_unmounted") for v in topology.get("volumes", [])),
        "has_raw_disks": any(d.get("is_raw") for d in topology.get("drives", [])),
    }
