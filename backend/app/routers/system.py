"""Host health overview and system journal routes."""

from __future__ import annotations

import datetime
import os
import platform
import re
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from ..config import HubConfig, load_config
from ..deps import require_auth, require_csrf, require_owner
from ..operations import serialized, start_background
from ..services.backup_service import get_backup_summary
from ..services.disk_service import fmt_bytes, get_mount_usage, get_smart_disks
from ..services.docker_service import expected_container_names, get_journal_tail, list_containers, uses_native_proxy
from ..services.hardware_profiler import get_hardware_profile, read_power_and_thermal
from ..services.health_monitor import collect_system_alerts
from ..services.hub_upgrade import installed_version
from ..services.immich_service import get_immich_stats
from ..services.notification_center import add_notification, get_unread_count
from ..services.runner import run_cmd
from ..services.samba_manager import parse_smb_conf
from ..services.samba_service import get_primary_lan_ip
from ..services.stack_generator import https_hostname

router = APIRouter(prefix="/api/system", tags=["system"], dependencies=[Depends(require_auth)])

_TELEMETRY_LOCK = threading.Lock()
_PREV_CPU: tuple[int, int] | None = None
_PREV_NET: tuple[float, int, int] | None = None
_HISTORY_LOCK = threading.Lock()
_TELEMETRY_HISTORY: deque[dict[str, Any]] = deque(maxlen=240)
_LAST_HISTORY_TS: float = 0.0
_SAMPLER_STOP = threading.Event()
_SAMPLER_THREAD: threading.Thread | None = None


def _collect_pool_mounts(cfg: HubConfig) -> list[dict[str, Any]]:
    subpool_ok = True  # Dedicated folders may live under a mounted data volume.
    mounts = [get_mount_usage("/", "OS Root", "os")]
    if cfg.storage.live_path:
        mounts.append(get_mount_usage(cfg.storage.live_path, "Live Pool", "live", allow_subpool=subpool_ok))
    if cfg.storage.pc_data_path:
        mounts.append(get_mount_usage(cfg.storage.pc_data_path, "PC Network Storage", "pc_data"))
    if cfg.storage.backup_path:
        mounts.append(get_mount_usage(cfg.storage.backup_path, "Backup & Archive", "backup"))
    return mounts


def _sample_cpu_and_net() -> dict[str, Any]:
    global _PREV_CPU, _PREV_NET

    def read_cpu() -> tuple[int, int] | None:
        try:
            first = Path("/proc/stat").read_text(encoding="utf-8").splitlines()[0]
            if first.startswith("cpu "):
                vals = [int(x) for x in first.split()[1:9]]
                if len(vals) >= 5:
                    idle = vals[3] + vals[4]
                    return idle, sum(vals)
        except (OSError, ValueError, IndexError):
            pass
        return None

    def read_net() -> tuple[int, int]:
        rx = tx = 0
        try:
            for ln in Path("/proc/net/dev").read_text(encoding="utf-8").splitlines()[2:]:
                if ":" not in ln:
                    continue
                iface, rest = ln.split(":", 1)
                name = iface.strip()
                if name == "lo" or name.startswith(("docker", "br-", "veth")):
                    continue
                cols = rest.split()
                if len(cols) >= 9:
                    rx += int(cols[0])
                    tx += int(cols[8])
        except (OSError, ValueError):
            pass
        return rx, tx

    with _TELEMETRY_LOCK:
        now = time.time()
        cur_cpu = read_cpu()
        if _PREV_CPU is None and cur_cpu is not None:
            _PREV_CPU = cur_cpu
            time.sleep(0.08)
            cur_cpu = read_cpu()
        cpu_pct = 0.0
        if _PREV_CPU is not None and cur_cpu is not None:
            d_idle = max(0, cur_cpu[0] - _PREV_CPU[0])
            d_total = max(1, cur_cpu[1] - _PREV_CPU[1])
            cpu_pct = round((1.0 - (d_idle / d_total)) * 100.0, 1)
            _PREV_CPU = cur_cpu

        cur_rx, cur_tx = read_net()
        rx_bps = tx_bps = 0.0
        if _PREV_NET is not None and now > _PREV_NET[0]:
            dt = now - _PREV_NET[0]
            rx_bps = max(0.0, (cur_rx - _PREV_NET[1]) / dt)
            tx_bps = max(0.0, (cur_tx - _PREV_NET[2]) / dt)
        _PREV_NET = (now, cur_rx, cur_tx)

    return {
        "cpu_pct": cpu_pct,
        "net_rx_bps": round(rx_bps, 1),
        "net_tx_bps": round(tx_bps, 1),
        "net_rx_h": f"{fmt_bytes(rx_bps)}/s",
        "net_tx_h": f"{fmt_bytes(tx_bps)}/s",
    }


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
    hostname = platform.node()
    return {
        "hostname": hostname,
        "mdns_host": f"{hostname}.local",
        "now": f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S}",
        "uptime_sec": uptime_sec,
        "uptime_human": f"{days}d {hours}h {mins}m" if days else f"{hours}h {mins}m",
        "load": [round(load_1, 2), round(load_5, 2), round(load_15, 2)],
        "mem_total_h": fmt_bytes(mem_total),
        "mem_used_h": fmt_bytes(mem_used),
        "mem_pct": mem_pct,
        **_sample_cpu_and_net(),
        **read_power_and_thermal(),
    }


def _record_telemetry_sample(
    host_metrics: dict[str, Any],
    max_disk_temp: int | None = None,
    min_interval: float = 15.0,
) -> list[dict[str, Any]]:
    global _LAST_HISTORY_TS
    now = time.time()
    cutoff = now - 3600.0
    with _HISTORY_LOCK:
        while _TELEMETRY_HISTORY and _TELEMETRY_HISTORY[0]["ts"] < cutoff:
            _TELEMETRY_HISTORY.popleft()
        if not _TELEMETRY_HISTORY or (now - _LAST_HISTORY_TS) >= min_interval:
            _LAST_HISTORY_TS = now
            _TELEMETRY_HISTORY.append({
                "ts": int(now),
                "time": datetime.datetime.now().strftime("%H:%M"),
                "cpu_pct": float(host_metrics.get("cpu_pct", 0.0) or 0.0),
                "mem_pct": float(host_metrics.get("mem_pct", 0.0) or 0.0),
                "net_rx_kbps": round(float(host_metrics.get("net_rx_bps", 0.0) or 0.0) / 1024.0, 1),
                "net_tx_kbps": round(float(host_metrics.get("net_tx_bps", 0.0) or 0.0) / 1024.0, 1),
                "temp_c": host_metrics.get("cpu_temp_c") if host_metrics.get("cpu_temp_c") is not None else max_disk_temp,
            })
        return list(_TELEMETRY_HISTORY)


def start_telemetry_sampler() -> None:
    global _SAMPLER_THREAD
    if os.environ.get("SELFHOST_NAS_SKIP_BG_DEPLOY") or _SAMPLER_THREAD is not None:
        return
    _SAMPLER_STOP.clear()

    def _loop() -> None:
        while not _SAMPLER_STOP.is_set():
            try:
                host = _read_host_metrics()
                _record_telemetry_sample(host, min_interval=28.0)
            except Exception:
                pass
            _SAMPLER_STOP.wait(30.0)

    _SAMPLER_THREAD = threading.Thread(target=_loop, daemon=True, name="nas-telemetry-sampler")
    _SAMPLER_THREAD.start()


def stop_telemetry_sampler() -> None:
    global _SAMPLER_THREAD
    _SAMPLER_STOP.set()
    _SAMPLER_THREAD = None


def _container_summary(cfg: HubConfig, containers: list[dict[str, Any]], alerts: list[dict[str, Any]]) -> dict[str, int]:
    expected = expected_container_names(cfg, native_proxy=uses_native_proxy())
    observed = [item for item in containers if item["name"] in expected]
    healthy = sum(item["state"] == "running" and item["healthy"] for item in observed)
    unavailable = sum(any(alert["code"] == f"container_down_{name}" for alert in alerts) for name in expected)
    return {
        "total": len(expected),
        "running": sum(item["state"] == "running" for item in observed),
        "healthy": healthy,
        "unavailable": unavailable,
        "paused": max(0, len(expected) - healthy - unavailable),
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

    scheme = "https" if cfg.modules.caddy_https else "http"
    web_host = https_hostname() if cfg.modules.caddy_https else ip
    apps: list[dict[str, Any]] = []
    if cfg.modules.filebrowser.enabled:
        prefix = cfg.modules.filebrowser.base_path.rstrip("/")
        apps.append({
            "id": "filebrowser",
            "name": "Files & WebDAV",
            "url": f"{scheme}://{web_host}{prefix}/" if prefix else f"http://{ip}:{cfg.modules.filebrowser.backend_port}/",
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

    host_metrics = _read_host_metrics()
    max_disk_temp = max((d["temp_c"] for d in smart if d["temp_c"] is not None), default=None)
    telemetry_history = _record_telemetry_sample(host_metrics, max_disk_temp)
    try:
        _, live_smb = parse_smb_conf()
        shares_quick = [
            {"name": name, "unc": f"\\\\{ip}\\{name}", "description": info.get("comment", "")}
            for name, info in live_smb.items()
        ]
    except Exception:
        shares_quick = []

    return {
        "host": host_metrics,
        "host_ip": ip,
        "mounts": mounts,
        "smart_summary": {
            "count": len(smart),
            "all_passed": bool(smart) and all(d["passed"] is True for d in smart),
            "max_temp": max_disk_temp,
        },
        "installed_version": installed_version(),
        "containers_summary": _container_summary(cfg, containers, alerts),
        "immich": immich,
        "backup": backup,
        "apps": apps,
        "shares": shares_quick,
        "alerts": alerts,
        "unread_notifications": get_unread_count(),
        "hardware": get_hardware_profile(),
        "modules": cfg.modules.model_dump(),
        "telemetry_history": telemetry_history,
    }


@router.get("/alerts")
def get_alerts() -> dict[str, Any]:
    cfg = load_config()
    mounts = _collect_pool_mounts(cfg)
    smart = get_smart_disks()
    containers = list_containers(cfg)
    return {"alerts": collect_system_alerts(cfg, mounts, smart, containers)}


@router.get("/logs",dependencies=[Depends(require_owner)])
def read_logs(unit: str | None = None, lines: int = 100) -> dict[str, Any]:
    return {"lines": get_journal_tail(unit=unit, lines=lines).splitlines()}


@router.get("/network-info")
def get_network_info(request: Request) -> dict[str, Any]:
    hostname = platform.node()
    mdns_host = f"{hostname}.local"
    ip = get_primary_lan_ip(request.headers.get("host", ""))
    iface = "eth0"
    gateway = ""
    cidr = f"{ip}/24"

    r_route = run_cmd(["ip", "route", "get", "1.1.1.1"], timeout=4)
    if r_route.returncode == 0:
        m_gw = re.search(r"\bvia\s+([0-9.]+)", r_route.stdout)
        m_dev = re.search(r"\bdev\s+(\S+)", r_route.stdout)
        m_src = re.search(r"\bsrc\s+([0-9.]+)", r_route.stdout)
        if m_gw:
            gateway = m_gw.group(1)
        if m_dev:
            iface = m_dev.group(1)
        if m_src:
            ip = m_src.group(1)
            cidr = f"{ip}/24"

    r_addr = run_cmd(["ip", "-o", "-4", "addr", "show", "dev", iface], timeout=4)
    if r_addr.returncode == 0:
        m_cidr = re.search(r"\binet\s+([0-9.]+/\d+)", r_addr.stdout)
        if m_cidr:
            cidr = m_cidr.group(1)

    gw_val = gateway or f"{'.'.join(ip.split('.')[:3])}.1"
    netplan_yaml = "\n".join([
        "network:",
        "  version: 2",
        "  ethernets:",
        f"    {iface}:",
        "      dhcp4: false",
        f"      addresses: [{cidr}]",
        "      routes:",
        "        - to: default",
        f"          via: {gw_val}",
        "      nameservers:",
        f"        addresses: [{gw_val}, 1.1.1.1]",
    ])
    cfg = load_config()
    scheme = "https" if cfg.modules.caddy_https else "http"
    return {
        "hostname": hostname,
        "mdns_host": mdns_host,
        "mdns_url": f"{scheme}://{mdns_host}/",
        "ip": ip,
        "interface": iface,
        "gateway": gw_val,
        "cidr": cidr,
        "netplan_yaml": netplan_yaml,
    }


class PowerActionRequest(BaseModel):
    action: Literal["reboot", "poweroff"]


@router.post("/power", dependencies=[Depends(require_csrf), Depends(require_owner)])
@serialized("power")
def trigger_power_action(body: PowerActionRequest, current_user: str = Depends(require_auth)) -> dict[str, Any]:
    cfg = load_config()
    add_notification(
        cfg,
        category="services",
        severity="warn",
        code=f"system_{body.action}",
        title_en=f"Server {body.action} initiated",
        title_fa="فرمان ریستارت سرور ثبت شد" if body.action == "reboot" else "فرمان خاموش کردن ایمن سرور ثبت شد",
        detail_en=f"Requested by {current_user}",
        detail_fa=f"توسط کاربر {current_user}",
        source="power",
        dispatch_external=True,
    )

    if not os.environ.get("SELFHOST_NAS_SKIP_BG_DEPLOY"):
        def _exec_power() -> None:
            time.sleep(1.2)
            if cfg.modules.immich.enabled:
                stopped = run_cmd(["docker", "stop", cfg.modules.immich.server_container, cfg.modules.immich.postgres_container], timeout=60)
                if stopped.returncode != 0:
                    raise RuntimeError(stopped.stderr.strip() or "Could not stop the database safely; power action was cancelled")
            synced = run_cmd(["sync"], timeout=30)
            if synced.returncode != 0:
                raise RuntimeError("Could not flush filesystem writes; power action was cancelled")
            powered = run_cmd(["systemctl", body.action], timeout=10)
            if powered.returncode != 0:
                raise RuntimeError(powered.stderr.strip() or "Power action failed")

        start_background("power", _exec_power)

    return {"ok": True, "action": body.action, "message": f"Safe {body.action} scheduled"}
