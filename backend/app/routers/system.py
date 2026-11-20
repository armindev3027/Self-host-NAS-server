"""Host health overview and system journal routes."""

from __future__ import annotations

import datetime
import os
import platform
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Request

from ..config import HubConfig, load_config
from ..deps import require_auth
from ..services.backup_service import get_backup_summary
from ..services.disk_service import fmt_bytes, get_mount_usage, get_smart_disks
from ..services.docker_service import list_containers
from ..services.hardware_profiler import get_hardware_profile
from ..services.health_monitor import collect_system_alerts
from ..services.immich_service import get_immich_stats
from ..services.notification_center import get_unread_count
from ..services.samba_service import get_primary_lan_ip

router = APIRouter(prefix="/api/system", tags=["system"], dependencies=[Depends(require_auth)])


def _collect_pool_mounts(cfg: HubConfig) -> list[dict[str, Any]]:
    subpool_ok = cfg.storage.single_disk_mode or cfg.storage.live_path.startswith("/srv/")
    mounts = [get_mount_usage("/", "OS Root", "os")]
    if cfg.storage.live_path:
        mounts.append(get_mount_usage(cfg.storage.live_path, "Live Pool", "live", allow_subpool=subpool_ok))
    if cfg.storage.pc_data_path:
        mounts.append(get_mount_usage(cfg.storage.pc_data_path, "PC Network Storage", "pc_data"))
    if cfg.storage.backup_path:
        mounts.append(get_mount_usage(cfg.storage.backup_path, "Backup & Archive", "backup"))
    return mounts


def _read_host_metrics() -> dict[str, Any]:
    load_1, load_5, load_15 = os.getloadavg() if hasattr(os, "getloadavg") else (0.0, 0.0, 0.0)
    uptime_sec = 0
    try:
        uptime_sec = int(float(Path("/proc/uptime").read_text().split()[0]))
    except OSError:
        pass
    mem_total = mem_avail = 0
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemTotal:"):
                mem_total = int(line.split()[1]) * 1024
            elif line.startswith("MemAvailable:"):
                mem_avail = int(line.split()[1]) * 1024
    except OSError:
        pass
    mem_used = max(0, mem_total - mem_avail)
    mem_pct = round((mem_used / mem_total) * 100, 1) if mem_total else 0.0
    days, rem = divmod(uptime_sec, 86400)
    hours, rem = divmod(rem, 3600)
    mins = rem // 60
    return {
        "hostname": platform.node(),
        "now": f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S}",
        "uptime_sec": uptime_sec,
        "uptime_human": f"{days}d {hours}h {mins}m" if days else f"{hours}h {mins}m",
        "load": [round(load_1, 2), round(load_5, 2), round(load_15, 2)],
        "mem_total_h": fmt_bytes(mem_total),
        "mem_used_h": fmt_bytes(mem_used),
        "mem_pct": mem_pct,
    }


@router.get("/overview")
def get_overview(request: Request) -> dict[str, Any]:
    cfg = load_config()
    host_hdr = request.headers.get("host", "")
    ip = get_primary_lan_ip(host_hdr)
    with ThreadPoolExecutor(max_workers=5) as pool:
        f_mounts = pool.submit(_collect_pool_mounts, cfg)
        f_smart = pool.submit(get_smart_disks)
        f_cont = pool.submit(list_containers, cfg)
        f_immich = pool.submit(get_immich_stats, cfg, host_hdr)
        f_backup = pool.submit(get_backup_summary, cfg, include_dir_walk=False)
        mounts = f_mounts.result()
        smart = f_smart.result()
        containers = f_cont.result()
        immich = f_immich.result()
        backup = f_backup.result()
    alerts = collect_system_alerts(cfg, mounts, smart, containers)

    apps: list[dict[str, Any]] = []
    if cfg.modules.filebrowser.enabled:
        prefix = cfg.modules.filebrowser.base_path.rstrip("/")
        apps.append({
            "id": "filebrowser",
            "name": "Files & WebDAV",
            "url": f"http://{ip}{prefix}/" if prefix else f"http://{ip}:{cfg.modules.filebrowser.backend_port}/",
            "description": "Web file manager",
            "healthy": any(c["name"] == cfg.modules.filebrowser.container and c["healthy"] for c in containers),
            "builtin": True,
        })
    if immich.get("enabled"):
        apps.append({
            "id": "immich",
            "name": "Immich Photos",
            "url": immich["url"],
            "description": "Mobile photo backup & timeline",
            "healthy": immich["healthy"],
            "builtin": True,
        })
    for custom in cfg.custom_apps:
        apps.append({
            "id": f"custom-{custom.name}",
            "name": custom.name,
            "url": custom.url,
            "description": custom.description,
            "healthy": None,
            "builtin": False,
        })

    return {
        "host": _read_host_metrics(),
        "host_ip": ip,
        "mounts": mounts,
        "smart_summary": {
            "count": len(smart),
            "all_passed": bool(smart) and all(d["passed"] is not False for d in smart),
            "max_temp": max((d["temp_c"] for d in smart if d["temp_c"] is not None), default=None),
        },
        "containers_summary": {
            "total": len(containers),
            "running": sum(1 for c in containers if c["state"] == "running"),
        },
        "immich": immich,
        "backup": backup,
        "apps": apps,
        "alerts": alerts,
        "unread_notifications": get_unread_count(),
        "hardware": get_hardware_profile(),
        "modules": cfg.modules.model_dump(),
    }


@router.get("/alerts")
def get_alerts() -> dict[str, Any]:
    cfg = load_config()
    mounts = _collect_pool_mounts(cfg)
    smart = get_smart_disks()
    containers = list_containers(cfg)
    return {"alerts": collect_system_alerts(cfg, mounts, smart, containers)}


@router.get("/logs")
def read_logs(unit: str | None = None, lines: int = 100) -> dict[str, Any]:
    return {"lines": get_journal_tail(unit=unit, lines=lines).splitlines()}
