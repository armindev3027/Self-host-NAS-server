"""Dynamic Docker stack orchestration, safe existing-stack adoption, and directory skeleton."""

from __future__ import annotations

import os
import secrets
import threading
import time
from pathlib import Path
from typing import Any

import yaml

from ..config import HubConfig, save_config
from .backup_service import ensure_restore_readme
from .hardware_profiler import get_hardware_profile
from .runner import run_cmd

_LOGGING_LINES = [
    "    logging:",
    '      driver: "json-file"',
    "      options:",
    '        max-size: "10m"',
    '        max-file: "3"',
]

_DEPLOY_LOCK = threading.Lock()
_DEPLOY_STATE: dict[str, Any] = {
    "running": False,
    "phase": "",
    "message": "",
    "error": None,
    "ts": 0.0,
    "results": {},
}


def get_stacks_dir() -> Path:
    return Path(os.environ.get("SELFHOST_NAS_STACKS_DIR", "/etc/selfhost-nas/stacks"))


def _safe_touch_marker(pool: Path, content: str) -> None:
    try:
        marker = pool / ".nas_pool_ready"
        if not marker.exists():
            marker.write_text(content, encoding="utf-8")
    except OSError:
        pass


def _detect_existing_fb_data_dir(cfg: HubConfig) -> str:
    """Preserve adopted FileBrowser data path (e.g. filebrowser-quantum) if present."""
    live = cfg.storage.live_path.rstrip("/\\")
    res = run_cmd(
        [
            "docker", "inspect", cfg.modules.filebrowser.container, "--format",
            '{{range .Mounts}}{{if eq .Destination "/home/filebrowser/data"}}{{.Source}}{{end}}{{end}}',
        ],
        timeout=4,
    )
    if res.returncode == 0 and res.stdout.strip():
        return res.stdout.strip()
    quantum_dir = Path(live) / "appdata" / "filebrowser-quantum"
    if live and quantum_dir.is_dir():
        return str(quantum_dir)
    return f"{live}/appdata/filebrowser" if live else "/srv/selfhost-nas/appdata/filebrowser"


def prepare_storage_skeleton(cfg: HubConfig, role_filter: set[str] | None = None) -> None:
    """Create standard pool subdirectories safely only for Hub-managed enabled modules."""
    live = cfg.storage.live_path.strip()
    roles = role_filter or {"live", "pc", "backup"}

    if "live" in roles and live and (os.path.isdir(live) or live.startswith("/srv/")):
        live_p = Path(live)
        live_p.mkdir(parents=True, exist_ok=True)
        ownership = inspect_stack_ownership(cfg)
        if cfg.modules.samba.enabled or cfg.modules.filebrowser.enabled:
            cloud_p = live_p / "CloudData"
            if not cloud_p.exists():
                cloud_p.mkdir(parents=True, exist_ok=True)
                run_cmd(["chgrp", "sambashare", str(cloud_p)], timeout=4)
                run_cmd(["chmod", "2775", str(cloud_p)], timeout=4)
        if cfg.modules.filebrowser.enabled and ownership.get("filebrowser") != "adopted_external":
            Path(_detect_existing_fb_data_dir(cfg)).mkdir(parents=True, exist_ok=True)
        if cfg.modules.immich.enabled and ownership.get("immich") != "adopted_external":
            for sub in ("immich/upload", "immich/pgdata", "immich/model-cache"):
                (live_p / sub).mkdir(parents=True, exist_ok=True)
        _safe_touch_marker(live_p, "selfhost-nas-pool\n")

    pc = cfg.storage.pc_data_path.strip()
    if "pc" in roles and pc and os.path.isdir(pc):
        _safe_touch_marker(Path(pc), "selfhost-nas-pc\n")

    bk = cfg.storage.backup_path.strip()
    if "backup" in roles and bk and os.path.isdir(bk):
        (Path(bk) / "Server_Backups").mkdir(parents=True, exist_ok=True)
        _safe_touch_marker(Path(bk), "selfhost-nas-backup\n")
        if cfg.storage.archive_path:
            Path(cfg.storage.archive_path).mkdir(parents=True, exist_ok=True)
        if cfg.modules.mirror_backup.enabled:
            try:
                ensure_restore_readme(cfg)
            except OSError:
                pass


def _container_workdir(name: str) -> tuple[bool, str]:
    res = run_cmd(
        [
            "docker", "inspect", name, "--format",
            '{{index .Config.Labels "com.docker.compose.project.working_dir"}}',
        ],
        timeout=5,
    )
    if res.returncode != 0:
        return False, ""
    return True, res.stdout.strip()


def inspect_stack_ownership(cfg: HubConfig) -> dict[str, str]:
    """Detect whether Immich and FileBrowser are hub-managed, adopted-external, or absent."""
    stacks_prefix = str(get_stacks_dir())
    ownership: dict[str, str] = {}
    for key, cname, flag in (
        ("immich", cfg.modules.immich.server_container, cfg.modules.immich.managed_by_hub),
        ("filebrowser", cfg.modules.filebrowser.container, cfg.modules.filebrowser.managed_by_hub),
    ):
        exists, wdir = _container_workdir(cname)
        if flag or (wdir and wdir.startswith(stacks_prefix)):
            ownership[key] = "hub_managed"
        elif exists:
            ownership[key] = "adopted_external"
        else:
            ownership[key] = "uninstalled"
    return ownership


def render_filebrowser_config_yaml(cfg: HubConfig) -> str:
    """Build FileBrowser Quantum config.yaml scoped strictly to configured NAS pools."""
    fb = cfg.modules.filebrowser
    live = cfg.storage.live_path.rstrip("/\\")
    pc = cfg.storage.pc_data_path.rstrip("/\\")
    bk = cfg.storage.backup_path.rstrip("/\\")

    rules = [{"folderPath": "/lost+found"}, {"folderPath": "/", "ignoreHidden": True}] if fb.hide_system_dirs else []
    sources: list[dict[str, Any]] = []
    if live:
        sources.append({
            "path": "/srv",
            "name": "CloudData",
            "config": {"defaultEnabled": True, "rules": rules},
        })
    if pc:
        sources.append({
            "path": "/pc_data",
            "name": "PC_Data",
            "config": {"defaultEnabled": False, "rules": rules},
        })
    if cfg.storage.archive_path and bk:
        sources.append({
            "path": "/archive",
            "name": "Archive_Old",
            "config": {"defaultEnabled": False, "rules": rules},
        })
    if bk and cfg.modules.immich.enabled and cfg.modules.mirror_backup.enabled:
        sources.append({
            "path": "/immich_backup",
            "name": "Immich_Mirror_Backup",
            "config": {"defaultEnabled": False, "rules": rules},
        })

    doc = {
        "http": {
            "port": 80,
            "baseURL": fb.base_path.rstrip("/") or "/files",
            "trustProxyHeaders": True,
        },
        "server": {
            "database": {"path": "/home/filebrowser/data/database.sqlite"},
            "sources": sources,
        },
        "auth": {
            "methods": {
                "password": {"enabled": True, "minLength": 5, "signup": False},
            }
        },
    }
    return yaml.safe_dump(doc, sort_keys=False, allow_unicode=True)


def render_filebrowser_compose(cfg: HubConfig) -> str:
    live = cfg.storage.live_path.rstrip("/\\")
    pc = cfg.storage.pc_data_path.rstrip("/\\")
    bk = cfg.storage.backup_path.rstrip("/\\")
    fb = cfg.modules.filebrowser

    fb_data_dir = _detect_existing_fb_data_dir(cfg)
    vols = [
        f"      - {live}/CloudData:/srv",
        f"      - {fb_data_dir}:/home/filebrowser/data",
    ]
    if pc:
        vols.append(f"      - {pc}:/pc_data")
    if cfg.storage.archive_path and bk:
        vols.append(f"      - {cfg.storage.archive_path}:/archive")
    if bk and cfg.modules.immich.enabled and cfg.modules.mirror_backup.enabled:
        bk_root = (cfg.modules.mirror_backup.backup_root or f"{bk}/Server_Backups").rstrip("/\\")
        vols.append(f"      - {bk_root}/Immich_Mirror_Backup:/immich_backup:ro")

    return "\n".join([
        "name: filebrowser",
        "services:",
        "  filebrowser:",
        f"    container_name: {fb.container}",
        "    image: ghcr.io/gtsteffaniak/filebrowser:stable",
        "    restart: unless-stopped",
        "    ports:",
        f'      - "127.0.0.1:{fb.backend_port}:80"',
        "    volumes:",
        *vols,
        *_LOGGING_LINES,
        "",
    ])


def render_immich_compose(cfg: HubConfig, hw: dict[str, Any]) -> str:
    live = cfg.storage.live_path.rstrip("/\\")
    im = cfg.modules.immich
    mem_mb = im.memory_limit_mb or hw.get("recommended_immich_mem_mb", 0)
    workers = "1" if hw.get("tier") in ("minimal", "balanced") else "2"

    lines = [
        "name: immich",
        "services:",
        "  immich-server:",
        f"    container_name: {im.server_container}",
        "    image: ghcr.io/immich-app/immich-server:release",
        "    restart: unless-stopped",
        "    ports:",
        f'      - "{im.port}:2283"',
        "    volumes:",
        f"      - {live}/{im.upload_subpath}:/usr/src/app/upload",
        "      - /etc/localtime:/etc/localtime:ro",
        "    environment:",
        "      DB_HOSTNAME: database",
        "      DB_DATABASE_NAME: immich",
        "      DB_USERNAME: postgres",
        '      DB_PASSWORD: "${IMMICH_DB_PASSWORD}"',
        "      REDIS_HOSTNAME: redis",
    ]
    if im.ml_enabled:
        lines.append("      IMMICH_MACHINE_LEARNING_URL: http://immich-machine-learning:3003")
    if mem_mb:
        lines.append(f"    mem_limit: {max(768, int(mem_mb * 0.55))}m")
    lines.extend([
        "    depends_on:",
        "      - redis",
        "      - database",
        "    networks:",
        "      - immich",
        *_LOGGING_LINES,
        "",
    ])

    if im.ml_enabled:
        lines.extend([
            "  immich-machine-learning:",
            "    container_name: immich-machine-learning",
            "    image: ghcr.io/immich-app/immich-machine-learning:release",
            "    restart: unless-stopped",
            "    volumes:",
            f"      - {live}/immich/model-cache:/cache",
            "    environment:",
            "      DB_HOSTNAME: database",
            "      DB_DATABASE_NAME: immich",
            "      DB_USERNAME: postgres",
            '      DB_PASSWORD: "${IMMICH_DB_PASSWORD}"',
            f'      MACHINE_LEARNING_WORKERS: "{workers}"',
            *(["    mem_limit: " + f"{max(768, int(mem_mb * 0.45))}m"] if mem_mb else []),
            "    networks:",
            "      - immich",
            *_LOGGING_LINES,
            "",
        ])

    lines.extend([
        "  redis:",
        "    container_name: immich-redis",
        "    image: docker.io/valkey/valkey:8-alpine",
        "    restart: unless-stopped",
        "    networks:",
        "      - immich",
        *_LOGGING_LINES,
        "",
        "  database:",
        f"    container_name: {im.postgres_container}",
        "    image: ghcr.io/immich-app/postgres:14-vectorchord0.4.3-pgvectors0.2.0",
        "    restart: unless-stopped",
        "    environment:",
        "      POSTGRES_USER: postgres",
        "      POSTGRES_DB: immich",
        '      POSTGRES_PASSWORD: "${IMMICH_DB_PASSWORD}"',
        '      POSTGRES_INITDB_ARGS: "--data-checksums"',
        "    volumes:",
        f"      - {live}/immich/pgdata:/var/lib/postgresql/data",
        "    networks:",
        "      - immich",
        *_LOGGING_LINES,
        "",
        "networks:",
        "  immich:",
        "    driver: bridge",
        "",
    ])
    return "\n".join(lines)


def write_stack_manifests(cfg: HubConfig, hw: dict[str, Any] | None = None) -> dict[str, Path]:
    """Generate clean stack compose files & random DB password without clobbering existing secrets."""
    hw_info = hw or get_hardware_profile()
    stacks_dir = get_stacks_dir()
    written: dict[str, Path] = {}

    if cfg.modules.filebrowser.enabled and cfg.storage.live_path:
        fb_dir = stacks_dir / "filebrowser"
        fb_dir.mkdir(parents=True, exist_ok=True)
        compose_p = fb_dir / "docker-compose.yml"
        compose_p.write_text(render_filebrowser_compose(cfg), encoding="utf-8")
        if os.path.isdir(cfg.storage.live_path):
            cfg_target = Path(_detect_existing_fb_data_dir(cfg)) / "config.yaml"
            if not cfg_target.exists():
                cfg_target.parent.mkdir(parents=True, exist_ok=True)
                cfg_target.write_text(render_filebrowser_config_yaml(cfg), encoding="utf-8")
        written["filebrowser"] = compose_p

    if cfg.modules.immich.enabled and cfg.storage.live_path:
        im_dir = stacks_dir / "immich"
        im_dir.mkdir(parents=True, exist_ok=True)
        env_p = im_dir / ".env"
        if not env_p.exists():
            env_p.write_text(f"IMMICH_DB_PASSWORD={secrets.token_urlsafe(24)}\n", encoding="utf-8")
            try:
                os.chmod(env_p, 0o600)
            except OSError:
                pass
        compose_p = im_dir / "docker-compose.yml"
        compose_p.write_text(render_immich_compose(cfg, hw_info), encoding="utf-8")
        written["immich"] = compose_p

    return written


def _set_deploy_status(phase: str, message: str, error: str | None = None) -> None:
    with _DEPLOY_LOCK:
        _DEPLOY_STATE["phase"] = phase
        _DEPLOY_STATE["message"] = message
        if error is not None:
            _DEPLOY_STATE["error"] = error


def _reconcile_worker(cfg: HubConfig, force_hub_manage: bool) -> None:
    results: dict[str, str] = {}
    try:
        _set_deploy_status("skeleton", "Preparing pool folders & permissions")
        prepare_storage_skeleton(cfg)
        ownership = inspect_stack_ownership(cfg)
        hw = get_hardware_profile()
        manifests = write_stack_manifests(cfg, hw)

        for key in ("filebrowser", "immich"):
            mod_enabled = getattr(cfg.modules, key).enabled
            state = ownership.get(key, "uninstalled")
            if not mod_enabled:
                if state == "hub_managed" and key in manifests:
                    _set_deploy_status(key, f"Stopping {key} stack")
                    run_cmd(["docker", "compose", "-f", str(manifests[key]), "stop"], timeout=60)
                    results[key] = "stopped"
                else:
                    results[key] = "disabled"
                continue

            if state == "adopted_external" and not force_hub_manage:
                results[key] = "adopted_external"
                continue

            if key in manifests:
                _set_deploy_status(key, f"Pulling & starting {key} containers")
                up = run_cmd(
                    ["docker", "compose", "-f", str(manifests[key]), "up", "-d"],
                    timeout=900,
                )
                if up.returncode != 0:
                    raise RuntimeError(up.stderr.strip() or f"Failed to deploy {key}")
                getattr(cfg.modules, key).managed_by_hub = True
                results[key] = "deployed"

        save_config(cfg)
        with _DEPLOY_LOCK:
            _DEPLOY_STATE["results"] = results
            _DEPLOY_STATE["phase"] = "done"
            _DEPLOY_STATE["message"] = "Stacks reconciled"
            _DEPLOY_STATE["ts"] = time.time()
    except Exception as exc:
        with _DEPLOY_LOCK:
            _DEPLOY_STATE["error"] = str(exc)
            _DEPLOY_STATE["phase"] = "error"
            _DEPLOY_STATE["message"] = str(exc)
    finally:
        with _DEPLOY_LOCK:
            _DEPLOY_STATE["running"] = False


def trigger_reconcile_stacks(cfg: HubConfig, force_hub_manage: bool = False) -> tuple[bool, str]:
    with _DEPLOY_LOCK:
        if _DEPLOY_STATE["running"]:
            return False, "Deployment already in progress"
        _DEPLOY_STATE["running"] = True
        _DEPLOY_STATE["error"] = None
        _DEPLOY_STATE["phase"] = "starting"
        _DEPLOY_STATE["message"] = "Preparing deployment"
        _DEPLOY_STATE["results"] = {}
    threading.Thread(target=_reconcile_worker, args=(cfg, force_hub_manage), daemon=True).start()
    return True, "Stack deployment queued"


def get_deploy_status() -> dict[str, Any]:
    with _DEPLOY_LOCK:
        return dict(_DEPLOY_STATE)


def _find_compose_file(key: str, container_name: str) -> Path | None:
    hub_file = get_stacks_dir() / key / "docker-compose.yml"
    if hub_file.is_file():
        return hub_file
    res = run_cmd(
        [
            "docker", "inspect", container_name, "--format",
            '{{index .Config.Labels "com.docker.compose.project.config_files"}}',
        ],
        timeout=5,
    )
    if res.returncode == 0 and res.stdout.strip():
        first = res.stdout.strip().split(",")[0].strip()
        p = Path(first)
        if p.is_file():
            return p
    return None


def _update_worker(cfg: HubConfig) -> None:
    results: dict[str, str] = {}
    try:
        targets: list[tuple[str, str]] = []
        if cfg.modules.filebrowser.enabled:
            targets.append(("filebrowser", cfg.modules.filebrowser.container))
        if cfg.modules.immich.enabled:
            targets.append(("immich", cfg.modules.immich.server_container))

        for key, cname in targets:
            cfile = _find_compose_file(key, cname)
            if not cfile:
                results[key] = "skipped"
                continue
            _set_deploy_status(key, f"Pulling latest {key} image")
            pull = run_cmd(["docker", "compose", "-f", str(cfile), "pull"], timeout=900)
            if pull.returncode != 0:
                raise RuntimeError(pull.stderr.strip() or f"Pull failed for {key}")
            _set_deploy_status(key, f"Recreating {key} containers")
            up = run_cmd(["docker", "compose", "-f", str(cfile), "up", "-d"], timeout=300)
            if up.returncode != 0:
                raise RuntimeError(up.stderr.strip() or f"Restart failed for {key}")
            results[key] = "updated"

        with _DEPLOY_LOCK:
            _DEPLOY_STATE["results"] = results
            _DEPLOY_STATE["phase"] = "done"
            _DEPLOY_STATE["message"] = "Containers updated"
            _DEPLOY_STATE["ts"] = time.time()
    except Exception as exc:
        with _DEPLOY_LOCK:
            _DEPLOY_STATE["error"] = str(exc)
            _DEPLOY_STATE["phase"] = "error"
            _DEPLOY_STATE["message"] = str(exc)
    finally:
        with _DEPLOY_LOCK:
            _DEPLOY_STATE["running"] = False


def trigger_update_containers(cfg: HubConfig) -> tuple[bool, str]:
    with _DEPLOY_LOCK:
        if _DEPLOY_STATE["running"]:
            return False, "Another deployment or update is already in progress"
        _DEPLOY_STATE["running"] = True
        _DEPLOY_STATE["error"] = None
        _DEPLOY_STATE["phase"] = "updating"
        _DEPLOY_STATE["message"] = "Checking & pulling container updates"
        _DEPLOY_STATE["results"] = {}
    threading.Thread(target=_update_worker, args=(cfg,), daemon=True).start()
    return True, "Container update started"


def cleanup_system_space() -> tuple[bool, str]:
    """Prune dangling Docker images and vacuum old systemd journal logs safely."""
    notes: list[str] = []
    img_res = run_cmd(["docker", "image", "prune", "-f"], timeout=60)
    if img_res.returncode == 0:
        last = next((ln.strip() for ln in reversed(img_res.stdout.splitlines()) if ln.strip()), "Docker pruned")
        notes.append(last)
    j_res = run_cmd(["journalctl", "--vacuum-size=100M"], timeout=30)
    if j_res.returncode == 0:
        notes.append("System journal capped at 100 MB")
    if not notes:
        return False, img_res.stderr.strip() or "Cleanup unavailable"
    return True, " · ".join(notes)
