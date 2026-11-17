"""Generate Caddyfile and apply systemd mount guards safely."""

from __future__ import annotations

import os
from pathlib import Path

from ..config import HubConfig
from .runner import run_cmd

def get_caddyfile_path() -> Path:
    return Path(os.environ.get("SELFHOST_NAS_CADDYFILE", "/etc/selfhost-nas/Caddyfile"))


def get_systemd_dir() -> Path:
    return Path(os.environ.get("SELFHOST_NAS_SYSTEMD_DIR", "/etc/systemd/system"))


def render_caddyfile(cfg: HubConfig) -> str:
    fb = cfg.modules.filebrowser
    blocks = [
        ":80 {",
        "    encode gzip zstd",
        "",
        "    handle /api/* {",
        "        reverse_proxy 127.0.0.1:8090 {",
        "            header_up Host {host}",
        "            header_up X-Real-IP {remote_host}",
        "            header_up X-Forwarded-For {remote_host}",
        "            header_up X-Forwarded-Proto {scheme}",
        "        }",
        "    }",
    ]
    if fb.enabled and fb.base_path.strip("/"):
        prefix = "/" + fb.base_path.strip("/")
        blocks.extend([
            "",
            f"    handle {prefix}* {{",
            f"        reverse_proxy 127.0.0.1:{fb.backend_port} {{",
            "            header_up Host {host}",
            "            header_up X-Real-IP {remote_host}",
            "            header_up X-Forwarded-For {remote_host}",
            "            header_up X-Forwarded-Proto {scheme}",
            "        }",
            "    }",
        ])
    blocks.extend([
        "",
        "    handle {",
        "        root * /srv/hub",
        "        @assets path /assets/* /fonts/*",
        '        header @assets Cache-Control "public, max-age=31536000, immutable"',
        "        @spa not path /assets/* /fonts/*",
        '        header @spa Cache-Control "no-cache, must-revalidate"',
        "        try_files {path} /index.html",
        "        file_server",
        "    }",
        "}",
        "",
    ])
    return "\n".join(blocks)


def write_and_reload_caddy(cfg: HubConfig) -> tuple[bool, str]:
    txt = render_caddyfile(cfg)
    caddyfile = get_caddyfile_path()
    caddyfile.parent.mkdir(parents=True, exist_ok=True)
    caddyfile.write_text(txt, encoding="utf-8")

    reload_res = run_cmd(
        ["docker", "exec", "selfhost-nas-caddy", "caddy", "reload", "--config", "/etc/caddy/Caddyfile"],
        timeout=10,
    )
    if reload_res.returncode == 0:
        return True, "Caddyfile synced and reloaded"
    return True, "Caddyfile saved (Caddy reload skipped or container offline)"


def ensure_mount_guards(cfg: HubConfig) -> None:
    """Keep docker & smbd guarded against booting onto unmounted rootfs dirs."""
    live = cfg.storage.live_path
    pc = cfg.storage.pc_data_path
    sys_dir = get_systemd_dir()
    docker_drop = sys_dir / "docker.service.d"
    if live and docker_drop.exists():
        (docker_drop / "mounts.conf").write_text(
            f"[Unit]\nRequiresMountsFor={live}\n", encoding="utf-8"
        )
    if cfg.modules.samba.enabled and live and sys_dir.exists():
        smbd_dir = sys_dir / "smbd.service.d"
        smbd_dir.mkdir(parents=True, exist_ok=True)
        mounts = " ".join(p for p in (live, pc) if p)
        (smbd_dir / "mounts.conf").write_text(
            f"[Unit]\nRequiresMountsFor={mounts}\n", encoding="utf-8"
        )
        run_cmd(["systemctl", "daemon-reload"], timeout=8)
