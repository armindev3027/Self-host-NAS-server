"""Docker container & systemd unit inspection and bounded control."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from ..config import HubConfig, load_config
from .protected_storage import assert_container_runtime_writable, verify_pool_identities, writer_pool_roles
from .runner import run_cmd
from .capacity_guard import require_configured_capacity

_NAME_RE = re.compile(r"^[a-zA-Z0-9_.-]+$")


def uses_native_proxy() -> bool:
    systemd = Path(os.environ.get("SELFHOST_NAS_SYSTEMD_DIR", "/etc/systemd/system"))
    return (systemd / "selfhost-nas-proxy.service").is_file()


def expected_container_names(cfg: HubConfig, *, native_proxy: bool) -> set[str]:
    """Container health tracks the enabled NAS services and their managed dependencies."""
    modules = cfg.modules
    names = set() if native_proxy else {"selfhost-nas-caddy"}
    if modules.filebrowser.enabled:
        names.add(modules.filebrowser.container)
    if modules.immich.enabled:
        immich = modules.immich
        if immich.managed_by_hub:
            names.update(immich.containers)
            if not immich.ml_enabled:
                names.discard("immich-machine-learning")
        names.update((immich.server_container, immich.postgres_container))
    return names


def list_containers(cfg: HubConfig) -> list[dict[str, Any]]:
    ps = run_cmd(["docker", "ps", "-a", "--format", "{{json .}}"], timeout=8)
    if ps.returncode != 0:
        return []

    stats_map: dict[str, dict[str, str]] = {}
    st = run_cmd(["docker", "stats", "--no-stream", "--format", "{{json .}}"], timeout=8)
    if st.returncode == 0:
        for line in st.stdout.splitlines():
            if not line.strip():
                continue
            try:
                row = json.loads(line)
                stats_map[row.get("Name", "")] = row
            except json.JSONDecodeError:
                pass

    managed = set()
    if cfg.modules.immich.enabled:
        managed.update(cfg.modules.immich.containers)
    if cfg.modules.filebrowser.enabled:
        managed.add(cfg.modules.filebrowser.container)

    native_proxy = uses_native_proxy()
    containers: list[dict[str, Any]] = []
    for line in ps.stdout.splitlines():
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        name = item.get("Names", "")
        stat = stats_map.get(name, {})
        status_txt = item.get("Status", "")
        state = item.get("State", "unknown")
        if name == "selfhost-nas-caddy" and native_proxy and state != "running":
            # The retired Docker proxy kept for rollback is not a failed service;
            # the native selfhost-nas-proxy.service serves the dashboard now.
            continue
        containers.append({
            "name": name,
            "id": item.get("ID", ""),
            "image": item.get("Image", ""),
            "state": state,
            "status": status_txt,
            "healthy": state == "running" and not re.search(r"\b(unhealthy|starting)\b", status_txt.lower()),
            "ports": item.get("Ports", ""),
            "cpu": stat.get("CPUPerc", "0%"),
            "mem": stat.get("MemUsage", "-"),
            "managed": name in managed or name == "selfhost-nas-caddy",
        })
    return containers


def control_container(name: str, action: str) -> tuple[bool, str]:
    if not _NAME_RE.match(name) or action not in ("start", "stop", "restart"):
        return False, "Invalid container name or action"
    cfg = load_config()
    allowed = {cfg.modules.filebrowser.container, cfg.modules.immich.server_container, cfg.modules.immich.postgres_container, *cfg.modules.immich.containers, "selfhost-nas-caddy"}
    if name not in allowed:
        return False, "Container is not registered with this NAS"
    if action in ("start", "restart"):
        roles = writer_pool_roles(cfg, "containers")
        verify_pool_identities(cfg, roles)
        assert_container_runtime_writable(cfg)
        require_configured_capacity(cfg, roles)
    stop_options = ["--time", "30"] if action == "stop" and name == cfg.modules.immich.server_container else []
    res = run_cmd(["docker", action, *stop_options, name], timeout=45)
    if res.returncode == 0:
        return True, f"Container '{name}' {action} succeeded"
    return False, (res.stderr or res.stdout or "Docker error").strip()


def get_container_logs(name: str, lines: int = 120) -> str:
    if not _NAME_RE.match(name):
        return "Invalid container name"
    n = max(10, min(500, lines))
    res = run_cmd(["docker", "logs", "--tail", str(n), name], timeout=10)
    return (res.stdout + "\n" + res.stderr).strip()


def list_systemd_units(units: list[str]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for unit in units:
        if not re.match(r"^[a-zA-Z0-9_.@-]+$", unit):
            continue
        active = run_cmd(["systemctl", "is-active", unit], timeout=4).stdout.strip() or "unknown"
        enabled = run_cmd(["systemctl", "is-enabled", unit], timeout=4).stdout.strip() or "unknown"
        rows.append({
            "unit": unit,
            "active": active == "active",
            "state": active,
            "enabled": enabled == "enabled",
        })
    return rows


def control_systemd_unit(unit: str, action: str, allowlist: list[str]) -> tuple[bool, str]:
    if unit not in allowlist or action not in ("start", "stop", "restart"):
        return False, "Unit not allowlisted or invalid action"
    if action in ("start", "restart"):
        cfg = load_config()
        roles = writer_pool_roles(cfg, "samba") if unit == "smbd.service" else None
        verify_pool_identities(cfg, roles)
        require_configured_capacity(cfg, roles)
    res = run_cmd(["systemctl", action, unit], timeout=25)
    if res.returncode == 0:
        return True, f"Unit '{unit}' {action} succeeded"
    return False, (res.stderr or "systemctl error").strip()


def get_journal_tail(unit: str | None = None, lines: int = 100) -> str:
    n = max(10, min(300, lines))
    cmd = ["journalctl", "-n", str(n), "--no-pager"]
    if unit and re.match(r"^[a-zA-Z0-9_.@-]+$", unit):
        cmd.extend(["-u", unit])
    res = run_cmd(cmd, timeout=8)
    return res.stdout.strip()
