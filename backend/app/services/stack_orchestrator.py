"""Dynamic Docker stack orchestration, safe existing-stack adoption, and directory skeleton."""

from __future__ import annotations

import os
import secrets
import threading
import time
from pathlib import Path
from typing import Any

import yaml

from ..config import ConfigConflictError, HubConfig, load_config, save_config
from ..operations import latest_operation, operation_history, progress, start_background
from .backup_service import ensure_restore_readme
from .hardware_profiler import get_hardware_profile, hardware_tier
from .runner import run_cmd
from .atomic_file import replace_bytes
from .immich_profile import SERVER_IMAGE, ML_IMAGE, DATABASE_IMAGE, REDIS_IMAGE, require_compatible_immich
from .filebrowser_profile import FILEBROWSER_IMAGE, data_directory as filebrowser_data_directory, require_compatible_filebrowser
from .storage_preflight import validate_storage_selection
from .capacity_guard import require_configured_capacity
from .published_port_guard import ensure_published_port_guard
from .protected_storage import assert_container_runtime_writable, assert_writable, storage_pool_available, validate_managed_scopes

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
    validate_managed_scopes(cfg)
    live = cfg.storage.live_path.strip()
    roles = role_filter or {"live", "pc", "backup"}

    if "live" in roles and live and not os.path.isdir(live) and not storage_pool_available(live, single_disk=cfg.storage.single_disk_mode, allow_create=True):
        raise ValueError("The selected storage filesystem is not available; no folders were created")
    if "live" in roles and live:
        live_p = Path(live)
        try:
            live_p.mkdir(parents=True, exist_ok=False)
        except FileExistsError:
            if not live_p.is_dir():
                raise ValueError('The selected live namespace is not a directory')
        else:
            # The core's private umask would otherwise make a fresh namespace
            # root-only and render every authenticated SMB share unreachable.
            # Traverse-only access exposes no directory listing or file data.
            os.chmod(live_p,0o711)
        ownership = inspect_stack_ownership(cfg)
        if cfg.modules.samba.enabled or cfg.modules.filebrowser.enabled:
            cloud_p = live_p / "CloudData"
            if not cloud_p.exists():
                cloud_p.mkdir(parents=True, exist_ok=True)
                for command in (["chown", "1000:sambashare", str(cloud_p)], ["chmod", "2775", str(cloud_p)]):
                    if run_cmd(command, timeout=4).returncode:
                        raise RuntimeError('New shared-folder permissions could not be confirmed')
        if cfg.modules.filebrowser.enabled and ownership.get("filebrowser") != "adopted_external":
            filebrowser_data_directory(cfg).mkdir(parents=True, exist_ok=True)
        if cfg.modules.immich.enabled and ownership.get("immich") != "adopted_external":
            for sub in ("immich/upload", "immich/pgdata", "immich/model-cache"):
                (live_p / sub).mkdir(parents=True, exist_ok=True)
        _safe_touch_marker(live_p, "selfhost-nas-pool\n")

    pc = cfg.storage.pc_data_path.strip()
    if "pc" in roles and pc and os.path.isdir(pc):
        _safe_touch_marker(Path(pc), "selfhost-nas-pc\n")

    bk = cfg.storage.backup_path.strip()
    if "backup" in roles and bk and os.path.isdir(bk):
        if cfg.modules.mirror_backup.enabled:
            Path(cfg.modules.mirror_backup.backup_root).mkdir(parents=True, exist_ok=True)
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
        if exists and wdir == str(get_stacks_dir()/key):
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
            "cacheDir": "/tmp/filebrowser",
            "database": {"path": "/home/filebrowser/data/database.sqlite"},
            "sources": sources,
        },
        "auth": {
            "methods": {
                "password": {"enabled": True, "minLength": 12, "signup": False},
            }
        },
    }
    return yaml.safe_dump(doc, sort_keys=False, allow_unicode=True)


def render_filebrowser_compose(cfg: HubConfig) -> str:
    live = cfg.storage.live_path.rstrip("/\\")
    pc = cfg.storage.pc_data_path.rstrip("/\\")
    bk = cfg.storage.backup_path.rstrip("/\\")
    fb = cfg.modules.filebrowser

    fb_data_dir = str(filebrowser_data_directory(cfg))
    vols = [
        f"      - {live}/CloudData:/srv",
        f"      - {fb_data_dir}:/home/filebrowser/data",
    ]
    if pc:
        vols.append(f"      - {pc}:/pc_data")
    if cfg.storage.archive_path and bk:
        vols.append(f"      - {cfg.storage.archive_path}:/archive:ro")
    if bk and cfg.modules.immich.enabled and cfg.modules.mirror_backup.enabled:
        bk_root = (cfg.modules.mirror_backup.backup_root or f"{bk}/Server_Backups").rstrip("/\\")
        vols.append(f"      - {bk_root}/Immich_Mirror_Backup:/immich_backup:ro")

    return "\n".join([
        "name: filebrowser",
        "services:",
        "  filebrowser:",
        f"    container_name: {fb.container}",
        f"    image: {FILEBROWSER_IMAGE}",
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
    mem_mb = im.memory_limit_mb
    workers = "1" if hw.get("tier") in ("minimal", "balanced") else "2"

    lines = [
        "name: immich",
        "services:",
        "  immich-server:",
        f"    container_name: {im.server_container}",
        f"    image: {SERVER_IMAGE}",
        "    restart: unless-stopped",
        "    ports:",
        # IPv4 only: the published-port policy (iptables DOCKER-USER) limits
        # it to trusted networks, because Docker bypasses UFW.
        f'      - "0.0.0.0:{im.port}:2283"',
        "    volumes:",
        f"      - {live}/{im.upload_subpath}:/data",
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
        server_mem_mb = max(768, int(mem_mb * 0.55)) if im.ml_enabled else mem_mb
        lines.append(f"    mem_limit: {server_mem_mb}m")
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
            f"    image: {ML_IMAGE}",
            "    restart: unless-stopped",
            "    volumes:",
            f"      - {live}/immich/model-cache:/cache",
            "    environment:",
            "      MACHINE_LEARNING_MODEL_REVISION: v2",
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
        f"    image: {REDIS_IMAGE}",
        "    restart: unless-stopped",
        "    networks:",
        "      - immich",
        *_LOGGING_LINES,
        "",
        "  database:",
        f"    container_name: {im.postgres_container}",
        f"    image: {DATABASE_IMAGE}",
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


def write_stack_manifests(cfg: HubConfig, hw: dict[str, Any] | None = None, managed_keys: set[str] | None = None) -> dict[str, Path]:
    """Generate clean stack compose files & random DB password without clobbering existing secrets."""
    validate_managed_scopes(cfg)
    assert_writable(cfg, get_stacks_dir())
    hw_info = hw or get_hardware_profile()
    stacks_dir = get_stacks_dir()
    written: dict[str, Path] = {}

    keys = managed_keys if managed_keys is not None else {'filebrowser','immich'}
    if 'filebrowser' in keys and cfg.modules.filebrowser.enabled and cfg.storage.live_path:
        fb_dir = stacks_dir / "filebrowser"
        fb_dir.mkdir(parents=True, exist_ok=True)
        compose_p = fb_dir / "docker-compose.yml"
        replace_bytes(compose_p, render_filebrowser_compose(cfg).encode('utf-8'))
        if os.path.isdir(cfg.storage.live_path):
            cfg_target = filebrowser_data_directory(cfg) / "config.yaml"
            assert_writable(cfg, cfg_target)
            rendered_fb_cfg = render_filebrowser_config_yaml(cfg).encode('utf-8')
            existing_fb_cfg = cfg_target.read_bytes() if cfg_target.is_file() else None
            if existing_fb_cfg != rendered_fb_cfg:
                cfg_target.parent.mkdir(parents=True, exist_ok=True)
                replace_bytes(cfg_target, rendered_fb_cfg, 0o644)
                # Only managed FileBrowser metadata is assigned to the image's
                # documented UID. Never recursively change user-file ownership.
                if os.name == 'posix':
                    os.chown(cfg_target.parent, 1000, 1000)
                    os.chmod(cfg_target.parent, 0o750)
                    os.chown(cfg_target, 1000, 1000)
        written["filebrowser"] = compose_p

    if 'immich' in keys and cfg.modules.immich.enabled and cfg.storage.live_path:
        im_dir = stacks_dir / "immich"
        im_dir.mkdir(parents=True, exist_ok=True)
        env_p = im_dir / ".env"
        if not env_p.exists():
            replace_bytes(env_p, f"IMMICH_DB_PASSWORD={secrets.token_urlsafe(24)}\n".encode("utf-8"), 0o600)
        compose_p = im_dir / "docker-compose.yml"
        replace_bytes(compose_p, render_immich_compose(cfg, hw_info).encode("utf-8"), 0o644)
        written["immich"] = compose_p

    return written


def stacks_needing_sync(cfg: HubConfig) -> list[str]:
    """Hub-managed stacks whose compose file differs from what this release generates.

    Upgrades never restart applications on their own, so improved app settings
    (for example image sources or published ports) only take effect after the
    owner runs Deploy / Sync. Read-only: nothing is written or restarted here.
    """
    stacks_dir = get_stacks_dir()
    candidates = []
    if cfg.modules.immich.enabled and cfg.modules.immich.managed_by_hub and cfg.storage.live_path:
        candidates.append(("immich", lambda: render_immich_compose(cfg, {"tier": hardware_tier()})))
    if cfg.modules.filebrowser.enabled and cfg.modules.filebrowser.managed_by_hub and cfg.storage.live_path:
        candidates.append(("filebrowser", lambda: render_filebrowser_compose(cfg)))
    stale = []
    for key, render in candidates:
        compose_path = stacks_dir / key / "docker-compose.yml"
        try:
            current = compose_path.read_text(encoding="utf-8")
        except OSError:
            continue  # Not deployed by the Hub yet; setup handles first deployment.
        # A sync that rewrote the file but failed to recreate containers (for
        # example an image download error) leaves old containers running.
        if current != render() or _running_containers_differ(compose_path, key):
            stale.append(key)
    return stale


def _running_containers_differ(compose_path: Path, project: str) -> bool:
    """Compare Compose's per-service config hash with the running containers' labels."""
    expected = run_cmd(["docker", "compose", "-f", str(compose_path), "config", "--hash", "*"], timeout=30)
    if expected.returncode != 0:
        return False  # Cannot tell; never nag on a Docker hiccup.
    want = dict(line.split(None, 1) for line in expected.stdout.splitlines() if len(line.split()) == 2)
    listed = run_cmd(["docker", "ps", "-a", "--filter", f"label=com.docker.compose.project={project}", "--format",
                      '{{.Label "com.docker.compose.service"}} {{.Label "com.docker.compose.config-hash"}}'], timeout=15)
    if listed.returncode != 0 or not want:
        return False
    have = dict(line.split(None, 1) for line in listed.stdout.splitlines() if len(line.split()) == 2)
    return any(have.get(service, "").strip() != digest.strip() for service, digest in want.items())


def _set_deploy_status(phase: str, message: str, error: str | None = None) -> None:
    progress(phase)
    with _DEPLOY_LOCK:
        _DEPLOY_STATE["phase"] = phase
        _DEPLOY_STATE["message"] = message
        if error is not None:
            _DEPLOY_STATE["error"] = error


def _wait_for_app_health(container: str, timeout: float = 180) -> None:
    deadline = time.monotonic() + timeout
    observed = "unavailable"
    while time.monotonic() < deadline:
        state = run_cmd(
            ["docker", "inspect", "--format",
             "{{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{else}}no-healthcheck{{end}}",
             "--", container],
            timeout=5,
        )
        if state.returncode == 0:
            observed = state.stdout.strip()
            if observed == "running healthy":
                return
            if observed == "running no-healthcheck":
                break
        time.sleep(min(2, max(0, deadline - time.monotonic())))
    raise RuntimeError(f"Health was not confirmed for {container} ({observed}). Check the container logs in Services.")


def _reconcile_worker(cfg: HubConfig, force_hub_manage: bool) -> None:
    results: dict[str, str] = {}
    try:
        require_configured_capacity(cfg)
        assert_container_runtime_writable(cfg)
        validate_storage_selection(cfg.storage.live_path, cfg.storage.pc_data_path, cfg.storage.backup_path if cfg.modules.mirror_backup.enabled else "", single_disk=cfg.storage.single_disk_mode, mirror=cfg.modules.mirror_backup.enabled)
        _set_deploy_status("skeleton", "Preparing pool folders & permissions")
        ownership = inspect_stack_ownership(cfg)
        if cfg.modules.immich.enabled and (ownership.get("immich") != "adopted_external" or force_hub_manage):
            require_compatible_immich(cfg)
        if cfg.modules.filebrowser.enabled and (ownership.get("filebrowser") != "adopted_external" or force_hub_manage):
            require_compatible_filebrowser(cfg)
        prepare_storage_skeleton(cfg)
        hw = get_hardware_profile()
        managed_keys={key for key in ('immich','filebrowser') if ownership.get(key)!='adopted_external' or force_hub_manage}
        manifests = write_stack_manifests(cfg, hw, managed_keys=managed_keys)

        for key in ("filebrowser", "immich"):
            mod_enabled = getattr(cfg.modules, key).enabled
            state = ownership.get(key, "uninstalled")
            if not mod_enabled:
                if state == "hub_managed":
                    existing_manifest = get_stacks_dir() / key / "docker-compose.yml"
                    if not existing_manifest.is_file():
                        raise RuntimeError(f"Cannot safely stop {key}: its managed compose file is missing")
                    _set_deploy_status(key, f"Stopping {key} stack")
                    stopped = run_cmd(["docker", "compose", "-f", str(existing_manifest), "stop"], timeout=60)
                    if stopped.returncode != 0:
                        raise RuntimeError(stopped.stderr.strip() or f"Failed to stop {key}")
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
                _set_deploy_status(key, f"Waiting for {key} to become healthy")
                container = cfg.modules.immich.server_container if key == "immich" else cfg.modules.filebrowser.container
                _wait_for_app_health(container)
                getattr(cfg.modules, key).managed_by_hub = True
                if key == "immich":
                    ensure_published_port_guard(cfg)
                results[key] = "deployed"

        deployed_keys = [k for k, v in results.items() if v == "deployed"]
        if deployed_keys:
            for attempt in range(3):
                latest_cfg = load_config()
                for dk in deployed_keys:
                    getattr(latest_cfg.modules, dk).managed_by_hub = True
                try:
                    save_config(latest_cfg)
                    break
                except ConfigConflictError:
                    if attempt == 2:
                        raise
        with _DEPLOY_LOCK:
            _DEPLOY_STATE["results"] = results
            _DEPLOY_STATE["phase"] = "done"
            _DEPLOY_STATE["message"] = "Stacks reconciled"
            _DEPLOY_STATE["ts"] = time.time()
    except Exception as exc:
        with _DEPLOY_LOCK:
            _DEPLOY_STATE["results"] = results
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
    ok, message = start_background("deployment", _reconcile_worker, (cfg, force_hub_manage), get_deploy_status)
    if not ok:
        with _DEPLOY_LOCK:
            _DEPLOY_STATE["running"] = False
            _DEPLOY_STATE["error"] = message
        return False, message
    return True, "Stack deployment queued"


def get_deploy_status() -> dict[str, Any]:
    with _DEPLOY_LOCK:
        state = dict(_DEPLOY_STATE)
    if not state["running"] and not state["phase"] and not state["error"] and not state["ts"]:
        operation_history(limit=1)
        latest = latest_operation("deployment")
        if latest:
            return {"running": latest["status"] == "running", "phase": latest["phase"], "message": latest["error"] or latest["status"], "error": latest["error"], "ts": latest["updated_at"], "results": latest["result"] or {}}
    return state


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
        require_configured_capacity(cfg)
        assert_container_runtime_writable(cfg)
        validate_storage_selection(cfg.storage.live_path, cfg.storage.pc_data_path, cfg.storage.backup_path if cfg.modules.mirror_backup.enabled else "", single_disk=cfg.storage.single_disk_mode, mirror=cfg.modules.mirror_backup.enabled)
        targets: list[tuple[str, str]] = []
        if cfg.modules.filebrowser.enabled:
            targets.append(("filebrowser", cfg.modules.filebrowser.container))
        if cfg.modules.immich.enabled:
            targets.append(("immich", cfg.modules.immich.server_container))

        for key, cname in targets:
            cfile = _find_compose_file(key, cname)
            if not cfile:
                raise RuntimeError(f"Cannot update {key}: its compose configuration was not found")
            if key == "immich":
                require_compatible_immich(cfg, cfile)
            if key == "filebrowser":
                require_compatible_filebrowser(cfg, cfile)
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
            _DEPLOY_STATE["results"] = results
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
    ok, message = start_background("deployment", _update_worker, (cfg,), get_deploy_status)
    if not ok:
        with _DEPLOY_LOCK:
            _DEPLOY_STATE["running"] = False
            _DEPLOY_STATE["error"] = message
        return False, message
    return True, "Container update started"


def cleanup_system_space() -> tuple[bool, str]:
    """Prune dangling Docker images and vacuum old systemd journal logs safely."""
    assert_container_runtime_writable(load_config())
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
