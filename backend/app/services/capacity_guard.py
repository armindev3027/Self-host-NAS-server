"""Conservative headroom checks and an explicit-stop watchdog, never auto-resume."""
from __future__ import annotations

import os
import shutil
from pathlib import Path

from ..config import HubConfig, load_config
from ..operations import progress, serialized
from .runner import run_cmd
from .protected_storage import POOL_ROLES, WRITERS, StorageIdentityError, verify_pool_identities, writer_pool_roles

GIB = 1024**3


class CapacityError(ValueError):
    pass


def available_bytes(path: Path) -> int:
    if os.name == "posix":
        fs = os.statvfs(path)
        return fs.f_bavail * fs.f_frsize
    return shutil.disk_usage(path).free


def inspect_capacity(cfg: HubConfig, raw: str | Path, requested_bytes: int = 0) -> dict:
    target = Path(raw).resolve()
    ancestor = target
    while not ancestor.exists() and ancestor != ancestor.parent:
        ancestor = ancestor.parent
    free = available_bytes(ancestor)
    os_shared = ancestor.stat().st_dev == Path(ancestor.anchor).stat().st_dev
    reserve = int((cfg.storage.system_reserve_gb if os_shared else cfg.storage.minimum_free_gb) * GIB)
    return {"path": str(target), "free_bytes": free, "reserve_bytes": reserve,
            "requested_bytes": requested_bytes, "critical": free <= reserve + max(0, requested_bytes),
            "os_shared": os_shared}


def require_capacity(cfg: HubConfig, path: str | Path, requested_bytes: int = 0) -> None:
    # User-controlled disabling only affects automatic stopping, never the
    # conservative check before Hub-created writes.
    if inspect_capacity(cfg, path, requested_bytes)["critical"]:
        raise CapacityError("Insufficient free space including the safety reserve; clear space or choose another destination before writing")


def configured_capacity(cfg: HubConfig, roles: list[str] | None = None) -> list[dict]:
    """Headroom of the OS disk plus every configured pool, or only ``roles``."""
    pools = POOL_ROLES if roles is None else roles
    paths = ["/", *(getattr(cfg.storage, f"{role}_path") for role in pools)]
    return [inspect_capacity(cfg, path) for path in dict.fromkeys(paths) if path]


def require_configured_capacity(cfg: HubConfig, roles: list[str] | None = None) -> None:
    for item in configured_capacity(cfg, roles):
        if item["critical"]:
            raise CapacityError(f"Storage headroom is exhausted: {item['path']}. Service start was blocked")


def _managed_container_names(cfg: HubConfig) -> list[str]:
    names = []
    if cfg.modules.immich.enabled and cfg.modules.immich.managed_by_hub:
        ml_name = "immich-machine-learning"
        immich_containers = [
            name for name in cfg.modules.immich.containers
            if cfg.modules.immich.ml_enabled or name != ml_name
        ]
        names.extend([
            cfg.modules.immich.server_container,
            *[name for name in immich_containers if name != cfg.modules.immich.server_container],
        ])
    if cfg.modules.filebrowser.enabled and cfg.modules.filebrowser.managed_by_hub:
        names.append(cfg.modules.filebrowser.container)
    return list(dict.fromkeys(names))


def _any_writer_active(cfg: HubConfig, writers: set[str] | frozenset[str] = frozenset(WRITERS)) -> bool:
    if "samba" in writers and cfg.modules.samba.enabled:
        state = run_cmd(["systemctl", "is-active", "smbd.service"], timeout=5)
        if state.returncode == 0 and state.stdout.strip() == "active":
            return True
        if state.returncode not in (3, 4) or state.stdout.strip() not in ("inactive", "failed", "unknown"):
            return True
    names = _managed_container_names(cfg) if "containers" in writers else []
    if not names:
        return False
    docker_state = run_cmd(["systemctl", "is-active", "docker.service"], timeout=5)
    if docker_state.returncode in (3, 4) and docker_state.stdout.strip() in ("inactive", "failed"):
        return False
    for name in names:
        state = run_cmd(["docker", "inspect", "-f", "{{.State.Running}}", name], timeout=5)
        if state.returncode != 0 or state.stdout.strip() != "false":
            return True
    return False


@serialized("capacity_guard")
def _stop_writers(cfg: HubConfig) -> dict:
    at_risk = _writers_at_risk(cfg)
    if not at_risk:
        return {"ok": True, "actions": []}
    progress("stopping_writers_storage_unavailable_or_low_space")
    actions = []
    errors = []
    if "samba" in at_risk and cfg.modules.samba.enabled:
        state = run_cmd(["systemctl", "is-active", "smbd.service"], timeout=5)
        if state.returncode == 0 and state.stdout.strip() == "active":
            result = run_cmd(["systemctl", "stop", "smbd.service"], timeout=30)
            (errors if result.returncode else actions).append("smbd.service")
        elif state.returncode not in (3, 4) or state.stdout.strip() not in ("inactive", "failed", "unknown"):
            errors.append("smbd.service (state could not be inspected)")
    for name in _managed_container_names(cfg) if "containers" in at_risk else []:
        state = run_cmd(["docker", "inspect", "-f", "{{.State.Running}}", name], timeout=5)
        if state.returncode == 0 and state.stdout.strip() == "true":
            result = run_cmd(["docker", "stop", "--time", "30", name], timeout=40)
            (errors if result.returncode else actions).append(name)
        elif state.returncode or state.stdout.strip() != "false":
            errors.append(name + " (state could not be inspected)")
    if errors:
        raise CapacityError("Storage protection could not stop: " + ", ".join(errors))
    return {"ok": True, "actions": actions, "automatic_resume": False}


def enforce_capacity_guard(cfg: HubConfig) -> dict:
    at_risk = _writers_at_risk(cfg)
    if not at_risk or not _any_writer_active(cfg, at_risk):
        return {"ok": True, "actions": [], "automatic_resume": False}
    return _stop_writers(cfg)


def writer_at_risk(cfg: HubConfig, writer: str) -> bool:
    """True when a pool this writer can modify is missing, replaced or out of headroom."""
    roles = writer_pool_roles(cfg, writer)
    try:
        verify_pool_identities(cfg, roles)
    except (StorageIdentityError, OSError):
        return True  # A missing data disk must not look like a roomy OS folder.
    return cfg.storage.capacity_guard_enabled and any(item["critical"] for item in configured_capacity(cfg, roles))


def _writers_at_risk(cfg: HubConfig) -> set[str]:
    # Judge each writer by its own pools: a missing or full backup disk stops
    # Samba only when a share lives on it, and never the managed containers.
    return {writer for writer in WRITERS if writer_at_risk(cfg, writer)}
