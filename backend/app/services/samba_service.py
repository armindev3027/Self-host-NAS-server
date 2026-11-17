"""Samba LAN share & WebDAV access helper service."""

from __future__ import annotations

import os
from typing import Any

from ..config import HubConfig
from .disk_service import get_mount_usage
from .immich_service import list_immich_users
from .runner import run_cmd
from .samba_manager import get_smb_conf_path, list_samba_users, parse_smb_conf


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
    _, live_shares = parse_smb_conf()
    smb_users = list_samba_users(live_shares) if cfg.modules.samba.enabled else []

    shares: list[dict[str, Any]] = []
    seen_names: set[str] = set()
    if cfg.modules.samba.enabled:
        for s_name, meta in live_shares.items():
            seen_names.add(s_name)
            usage = get_mount_usage(meta["path"], label=s_name)
            cfg_match = next((x for x in cfg.modules.samba.shares if x.name == s_name), None)
            shares.append({
                "name": s_name,
                "path": meta["path"],
                "description": meta.get("comment") or (cfg_match.description if cfg_match else ""),
                "unc": f"\\\\{ip}\\{s_name}",
                "exists": os.path.isdir(meta["path"]),
                "free_h": usage["free_h"],
                "total_h": usage["total_h"],
                "pct": usage["pct"],
                "read_only": bool(meta.get("read_only", False)),
                "guest_ok": bool(meta.get("guest_ok", False)),
                "valid_users": list(meta.get("valid_users") or []),
                "in_smb_conf": True,
            })

        for s in cfg.modules.samba.shares:
            if s.name in seen_names:
                continue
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
                "read_only": False,
                "guest_ok": False,
                "valid_users": [],
                "in_smb_conf": False,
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

    immich_users = list_immich_users(cfg) if cfg.modules.immich.enabled else []

    return {
        "host_ip": ip,
        "samba_enabled": cfg.modules.samba.enabled,
        "smb_conf_path": str(get_smb_conf_path()),
        "shares": shares,
        "users": smb_users,
        "immich_users": immich_users,
        "immich_url": cfg.modules.immich.url or f"http://{ip}:{cfg.modules.immich.port}",
        "connections": connections,
        "filebrowser_enabled": fb.enabled,
        "web_files_url": web_files_url,
        "webdav_url": webdav_url,
    }
