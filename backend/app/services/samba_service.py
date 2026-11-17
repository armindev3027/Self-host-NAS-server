"""Samba LAN share & WebDAV access helper service."""

from __future__ import annotations

import os
from typing import Any

from ..config import HubConfig
from .disk_service import get_mount_usage
from .runner import run_cmd


def get_primary_lan_ip(request_host: str = "") -> str:
    host_only = request_host.split(":")[0].strip()
    if host_only and host_only not in ("localhost", "127.0.0.1"):
        return host_only
    res = run_cmd(["hostname", "-I"], timeout=3)
    if res.returncode == 0 and res.stdout.strip():
        return res.stdout.strip().split()[0]
    return "127.0.0.1"


def get_shares_overview(cfg: HubConfig, request_host: str = "") -> dict[str, Any]:
    ip = get_primary_lan_ip(request_host)
    shares: list[dict[str, Any]] = []
    if cfg.modules.samba.enabled:
        for s in cfg.modules.samba.shares:
            usage = get_mount_usage(s.path, label=s.name)
            shares.append({
                "name": s.name,
                "path": s.path,
                "description": s.description,
                "unc": f"\\\\{ip}\\{s.name}",
                "exists": os.path.isdir(s.path),
                "free_h": usage["free_h"],
                "total_h": usage["total_h"],
                "pct": usage["pct"],
            })

    connections: list[dict[str, str]] = []
    if cfg.modules.samba.enabled:
        st = run_cmd(["smbstatus", "--brief", "-n"], timeout=5)
        if st.returncode == 0:
            lines = st.stdout.splitlines()
            sep_seen = False
            for ln in lines:
                if ln.startswith("---"):
                    sep_seen = True
                    continue
                if sep_seen and ln.strip():
                    cols = ln.split()
                    if len(cols) >= 4:
                        connections.append({
                            "pid": cols[0],
                            "user": cols[1],
                            "group": cols[2],
                            "machine": cols[3],
                        })

    fb = cfg.modules.filebrowser
    webdav_url = None
    web_files_url = None
    if fb.enabled:
        prefix = fb.base_path.rstrip("/")
        web_files_url = f"http://{ip}{prefix}/" if prefix else f"http://{ip}:{fb.backend_port}/"
        webdav_url = f"http://{ip}{prefix}/dav/{fb.webdav_source}/" if prefix else f"http://{ip}:{fb.backend_port}/dav/{fb.webdav_source}/"

    return {
        "host_ip": ip,
        "samba_enabled": cfg.modules.samba.enabled,
        "shares": shares,
        "connections": connections,
        "filebrowser_enabled": fb.enabled,
        "web_files_url": web_files_url,
        "webdav_url": webdav_url,
    }
