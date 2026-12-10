"""Generate Caddyfile and apply systemd mount guards safely."""

from __future__ import annotations

import os
import re
import socket
from pathlib import Path

from ..config import HubConfig, get_config_path
from .atomic_file import replace_bytes
from .protected_storage import writer_pool_roles
from .runner import run_cmd

_PATH_SEG_RE = re.compile(r"^/[A-Za-z0-9_/-]+$")
_LOCAL_URL_RE = re.compile(r"^http://(?:127\.0\.0\.1|localhost):\d{1,5}(?:/[A-Za-z0-9_./-]*)?$")
_HOST_LABEL_RE = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")

def get_caddyfile_path() -> Path:
    return Path(os.environ.get("SELFHOST_NAS_CADDYFILE", "/etc/selfhost-nas/Caddyfile"))


def get_systemd_dir() -> Path:
    return Path(os.environ.get("SELFHOST_NAS_SYSTEMD_DIR", "/etc/systemd/system"))


def https_hostname() -> str:
    name = socket.gethostname().partition(".")[0].lower()
    if not _HOST_LABEL_RE.fullmatch(name):
        raise ValueError("Use a valid system hostname before enabling local HTTPS.")
    return f"{name}.local"


def render_caddyfile(cfg: HubConfig, *, legacy: bool = False) -> str:
    fb = cfg.modules.filebrowser
    site_addr = ":443" if cfg.modules.caddy_https else ":80"
    globals_ = ['{', '    admin unix//run/selfhost-nas-proxy/admin.sock']
    if cfg.modules.caddy_https and not legacy:
        globals_.extend(["    auto_https disable_redirects", "    skip_install_trust"])
        site_addr = f"https://{https_hostname()}, https://localhost"
    blocks = [*globals_, '}', '', f"{site_addr} {{"]
    if cfg.modules.caddy_https:
        blocks.append("    tls internal")
    route_at = len(blocks)
    blocks.extend([
        "    encode gzip zstd",
        "",
        "    handle /api/* {",
        "        reverse_proxy 127.0.0.1:8090 {",
        "            header_up Host {hostport}",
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
                "            header_up Host {hostport}",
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
                "            header_up Host {hostport}",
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
    if not legacy:
        networks = " ".join(("127.0.0.0/8", "::1", *cfg.app.trusted_networks))
        restriction = [
            f"        @outside not remote_ip {networks}",
            '        respond @outside "Self-Host NAS is restricted to trusted networks" 403',
        ]
        blocks[route_at:-2] = [
            "    route {",
            *restriction,
            *["    " + line if line else "" for line in blocks[route_at:-2]],
            "    }",
        ]
        if cfg.modules.caddy_https:
            blocks.extend([
                "http:// {",
                "    route {",
                *restriction,
                f"        redir https://{https_hostname()}{{uri}} 308",
                "    }",
                "}",
                "",
            ])
    return "\n".join(blocks)


def legacy_caddyfiles(cfg: HubConfig) -> list[str]:
    """Recognize stock proxy files even when the saved HTTPS flag differs."""
    previous = cfg.model_copy(deep=True)
    candidates = [render_caddyfile(HubConfig(), legacy=True)]
    for enabled in (False, True):
        previous.modules.caddy_https = enabled
        candidates.append(render_caddyfile(previous, legacy=True))
    return candidates


def reload_caddy_content(txt: str):
    native = Path("/opt/selfhost-nas/bin/caddy")
    command = ([str(native)] if native.is_file() else ["docker", "exec", "-i", "selfhost-nas-caddy", "caddy"])
    reload_args = [*command, "reload", "--address", "unix//run/selfhost-nas-proxy/admin.sock", "--config", "-", "--adapter", "caddyfile"]
    return run_cmd(
        reload_args,
        timeout=10,
        input_text=txt,
    )


def write_and_reload_caddy(cfg: HubConfig) -> tuple[bool, str]:
    txt = render_caddyfile(cfg)
    caddyfile = get_caddyfile_path()
    caddyfile.parent.mkdir(parents=True, exist_ok=True)
    previous = caddyfile.read_text(encoding="utf-8") if caddyfile.is_file() else None
    replace_bytes(caddyfile, txt.encode("utf-8"))
    reload_res = reload_caddy_content(txt)
    if reload_res.returncode == 0:
        return True, "Caddyfile synced and reloaded"
    if previous is not None:
        replace_bytes(caddyfile, previous.encode("utf-8"))
        rollback = reload_caddy_content(previous)
        if rollback.returncode:
            return False, f"Proxy reload failed: {reload_res.stderr.strip() or 'reload unavailable'}; previous file restored, but runtime rollback could not be confirmed"
    return False, f"Proxy changes were not applied: {(reload_res.stderr or reload_res.stdout).strip() or 'Caddy is unavailable'}. Previous proxy configuration retained."


def render_mount_guards(cfg: HubConfig) -> dict[Path, bytes]:
    """Prepare mount guards without changing any live service configuration."""
    live = cfg.storage.live_path.strip()
    pc = cfg.storage.pc_data_path.strip()
    bk = cfg.storage.backup_path.strip()
    sys_dir = get_systemd_dir()
    if not sys_dir.exists():
        return {}
    if cfg.modules.mirror_backup.service_unit in ("docker.service", "smbd.service") or cfg.modules.mirror_backup.service_unit.startswith('selfhost-nas'):
        raise ValueError("The mirror service must not replace a management or storage-runtime service")

    def quoted(raw: str) -> str:
        if any(ch in raw for ch in ("\n", "\r", "\x00")):
            raise ValueError("Invalid storage path for a startup guard")
        return '"' + raw.replace('\\', '\\\\').replace('"', '\\"').replace('%', '%%') + '"'

    def pool_paths(writer: str) -> list[str]:
        return [getattr(cfg.storage, f"{role}_path").strip() for role in writer_pool_roles(cfg, writer)]

    groups = {
        # Docker hosts unrelated containers too: require only the pools the
        # managed containers write to, never the backup disk they view read-only.
        "docker.service": ("live", pool_paths("containers")),
        "smbd.service": ("samba", pool_paths("samba") if cfg.modules.samba.enabled else []),
        cfg.modules.mirror_backup.service_unit: ("mirror", [live, pc, bk] if cfg.modules.mirror_backup.enabled else []),
    }
    files = {}
    for unit, (role, paths) in groups.items():
        if not re.fullmatch(r"[A-Za-z0-9_.@-]+", unit):
            raise ValueError("Invalid guarded service unit")
        # The runtime watchdog checks the same per-writer pools. Ask systemd to
        # mount them before starting writers that it would otherwise stop.
        paths = list(dict.fromkeys(filter(None, paths)))
        directory = sys_dir / f"{unit}.d"
        # Reset our previous dependency when an old pool is reassigned. Check
        # actual mount identity as well: RequiresMountsFor alone cannot detect
        # an unplugged disk that was mounted manually without an fstab entry.
        text = "[Unit]\nRequiresMountsFor=\n"
        if paths:
            text += "RequiresMountsFor=" + " ".join(quoted(path) for path in paths) + "\n"
            text += "[Service]\nEnvironmentFile=-/etc/selfhost-nas/.env\nEnvironment=" + quoted("SELFHOST_NAS_CONFIG=" + str(get_config_path())) + "\n"
            text += f"ExecStartPre=/opt/selfhost-nas/.venv/bin/python /opt/selfhost-nas/scripts/storage_guard.py --role {role}\n"
            if unit == "docker.service" and cfg.modules.immich.enabled:
                # Docker bypasses UFW: limit published app ports to trusted
                # networks right after start. "-": never block Docker on it.
                text += "ExecStartPost=-/opt/selfhost-nas/.venv/bin/python /opt/selfhost-nas/scripts/port_guard.py\n"
        files[directory / "mounts.conf"] = text.encode("utf-8")
    return files


def ensure_mount_guards(cfg: HubConfig) -> None:
    """Keep docker, smbd, and nas-mirror guarded against missing mounts."""
    for path, content in render_mount_guards(cfg).items():
        replace_bytes(path, content, 0o644)
    run_cmd(["systemctl", "daemon-reload"], timeout=8)
