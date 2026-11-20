"""Generate Caddyfile and apply systemd mount guards safely."""

from __future__ import annotations

import os
import re
from pathlib import Path

from ..config import HubConfig
from .runner import run_cmd

_PATH_SEG_RE = re.compile(r"^/[A-Za-z0-9_/-]+$")
_LOCAL_URL_RE = re.compile(r"^http://(?:127\.0\.0\.1|localhost):\d{1,5}(?:/[A-Za-z0-9_./-]*)?$")

def get_caddyfile_path() -> Path:
    return Path(os.environ.get("SELFHOST_NAS_CADDYFILE", "/etc/selfhost-nas/Caddyfile"))


def get_systemd_dir() -> Path:
    return Path(os.environ.get("SELFHOST_NAS_SYSTEMD_DIR", "/etc/systemd/system"))


def render_caddyfile(cfg: HubConfig) -> str:
    fb = cfg.modules.filebrowser
    site_addr = ":443" if cfg.modules.caddy_https else ":80"
    blocks = [f"{site_addr} {{"]
    if cfg.modules.caddy_https:
        blocks.append("    tls internal")
    blocks.extend([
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
    ])
    if fb.enabled and fb.base_path.strip("/"):
        prefix = "/" + fb.base_path.strip("/")
        if _PATH_SEG_RE.match(prefix):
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
    for app in cfg.custom_apps:
        p = app.proxy_path.strip("/")
        clean_url = app.url.strip()
        if p and _PATH_SEG_RE.match(f"/{p}") and _LOCAL_URL_RE.match(clean_url):
            upstream = clean_url.replace("http://", "").rstrip("/")
            blocks.extend([
                "",
                f"    handle /{p}* {{",
                f"        reverse_proxy {upstream} {{",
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
    """Keep docker, smbd, and nas-mirror guarded against booting onto unmounted rootfs dirs."""
    live = cfg.storage.live_path.strip()
    pc = cfg.storage.pc_data_path.strip()
    bk = cfg.storage.backup_path.strip()
    sys_dir = get_systemd_dir()
    if not sys_dir.exists():
        return

    is_subpool = cfg.storage.single_disk_mode or live.startswith("/srv/")
    wrote = False

    if live and not is_subpool:
        docker_drop = sys_dir / "docker.service.d"
        docker_drop.mkdir(parents=True, exist_ok=True)
        (docker_drop / "mounts.conf").write_text(
            f"[Unit]\nRequiresMountsFor={live}\n", encoding="utf-8"
        )
        wrote = True

    if cfg.modules.samba.enabled and (live or pc):
        smbd_mounts = [p for p in (([] if is_subpool else [live]), [pc]) for p in p if p]
        if smbd_mounts:
            smbd_dir = sys_dir / "smbd.service.d"
            smbd_dir.mkdir(parents=True, exist_ok=True)
            (smbd_dir / "mounts.conf").write_text(
                f"[Unit]\nRequiresMountsFor={' '.join(smbd_mounts)}\n", encoding="utf-8"
            )
            wrote = True

    if cfg.modules.mirror_backup.enabled and bk:
        mirror_mounts = [p for p in ([live] if not is_subpool else []) + [bk, pc] if p]
        if mirror_mounts:
            m_dir = sys_dir / f"{cfg.modules.mirror_backup.service_unit}.d"
            m_dir.mkdir(parents=True, exist_ok=True)
            (m_dir / "mounts.conf").write_text(
                f"[Unit]\nRequiresMountsFor={' '.join(mirror_mounts)}\n", encoding="utf-8"
            )
            wrote = True

    if wrote:
        run_cmd(["systemctl", "daemon-reload"], timeout=8)
