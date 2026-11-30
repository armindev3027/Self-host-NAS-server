"""Samba LAN share & WebDAV access helper service."""

from __future__ import annotations

import os
from typing import Any

from ..config import HubConfig
from .disk_service import get_mount_usage
from .immich_service import list_immich_users
from .runner import run_cmd
from .samba_manager import get_smb_conf_path, list_samba_users, parse_smb_conf, share_available
from .stack_generator import https_hostname


def _path_under(path_str: str, root: str) -> bool:
    if not path_str or not root:
        return False
    p = path_str.replace("\\", "/").rstrip("/")
    r = root.replace("\\", "/").rstrip("/")
    return p == r or p.startswith(r + "/")


def _share_visibility(path_str: str, cfg: HubConfig) -> tuple[bool, str | None, bool]:
    """Return (visible_in_filebrowser, web_source_name, covered_by_mirror_backup)."""
    live_root = cfg.storage.live_path.rstrip("/\\")
    cloud_root = f"{live_root}/CloudData" if live_root else ""
    pc_root = cfg.storage.pc_data_path.rstrip("/\\")
    bk_root = cfg.storage.backup_path.rstrip("/\\")

    web_source: str | None = None
    archive_root = cfg.storage.archive_path.rstrip("/\\")
    if cfg.modules.filebrowser.enabled:
        if cloud_root and _path_under(path_str, cloud_root):
            web_source = "CloudData"
        elif pc_root and _path_under(path_str, pc_root):
            web_source = "PC_Data"
        elif archive_root and _path_under(path_str, archive_root):
            web_source = "Archive_Old"

    mirror = cfg.modules.mirror_backup
    auto_backed_up = bool(
        mirror.enabled
        and bk_root
        and (
            (cloud_root and _path_under(path_str, cloud_root))
            or (mirror.include_pc_data and pc_root and _path_under(path_str, pc_root))
        )
    )
    return web_source is not None, web_source, auto_backed_up


def _build_share_locations(cfg: HubConfig) -> list[dict[str, Any]]:
    """Build ordered recommended storage roots for new Samba shares."""
    locations: list[dict[str, Any]] = []
    live_root = cfg.storage.live_path.rstrip("/\\")
    pc_root = cfg.storage.pc_data_path.rstrip("/\\")
    bk_root = cfg.storage.backup_path.rstrip("/\\")
    mirror = cfg.modules.mirror_backup
    fb_on = cfg.modules.filebrowser.enabled

    if live_root:
        usage = get_mount_usage(live_root, label="CloudData")
        locations.append({
            "key": "cloud",
            "base_path": f"{live_root}/CloudData",
            "web_source": "CloudData" if fb_on else None,
            "web_visible": fb_on,
            "auto_backed_up": bool(mirror.enabled and bk_root),
            "recommended": True,
            "free_h": usage["free_h"],
            "total_h": usage["total_h"],
        })
    if pc_root:
        usage = get_mount_usage(pc_root, label="PC-Data")
        locations.append({
            "key": "pc",
            "base_path": pc_root,
            "web_source": "PC_Data" if fb_on else None,
            "web_visible": fb_on,
            "auto_backed_up": bool(mirror.enabled and mirror.include_pc_data and bk_root),
            "recommended": False,
            "free_h": usage["free_h"],
            "total_h": usage["total_h"],
        })
    if bk_root and bk_root != live_root:
        usage = get_mount_usage(bk_root, label="HDD2")
        archive_root = cfg.storage.archive_path.rstrip("/\\")
        archive_visible = bool(fb_on and archive_root)
        locations.append({
            "key": "archive",
            "base_path": bk_root,
            "web_source": "Archive_Old" if archive_visible else None,
            "web_visible": archive_visible,
            "auto_backed_up": False,
            "recommended": False,
            "free_h": usage["free_h"],
            "total_h": usage["total_h"],
        })
    return locations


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
            web_visible, web_source, auto_backed_up = _share_visibility(meta["path"], cfg)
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
                "available": share_available(meta.get('extra_lines', [])),
                "in_smb_conf": True,
                "web_visible": web_visible,
                "web_source": web_source,
                "auto_backed_up": auto_backed_up,
            })

        for s in cfg.modules.samba.shares:
            if s.name in seen_names:
                continue
            usage = get_mount_usage(s.path, label=s.name)
            web_visible, web_source, auto_backed_up = _share_visibility(s.path, cfg)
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
                "available": False,
                "in_smb_conf": False,
                "web_visible": web_visible,
                "web_source": web_source,
                "auto_backed_up": auto_backed_up,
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
    scheme = "https" if cfg.modules.caddy_https else "http"
    web_host = https_hostname() if cfg.modules.caddy_https else ip
    webdav_url = None
    web_files_url = None
    if fb.enabled:
        prefix = fb.base_path.rstrip("/")
        web_files_url = f"{scheme}://{web_host}{prefix}/" if prefix else f"http://{ip}:{fb.backend_port}/"
        webdav_url = f"{scheme}://{web_host}{prefix}/dav/{fb.webdav_source}/" if prefix else f"http://{ip}:{fb.backend_port}/dav/{fb.webdav_source}/"

    immich_users = list_immich_users(cfg) if cfg.modules.immich.enabled else []

    return {
        "host_ip": ip,
        "samba_enabled": cfg.modules.samba.enabled,
        "smb_conf_path": str(get_smb_conf_path()),
        "shares": shares,
        "share_locations": _build_share_locations(cfg),
        "users": smb_users,
        "immich_users": immich_users,
        "immich_url": cfg.modules.immich.url or f"http://{ip}:{cfg.modules.immich.port}",
        "connections": connections,
        "filebrowser_enabled": fb.enabled,
        "web_files_url": web_files_url,
        "webdav_url": webdav_url,
    }
