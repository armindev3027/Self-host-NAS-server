"""Optional non-blocking FileBrowser Quantum user synchronization."""

from __future__ import annotations

from ..config import HubConfig
from .runner import run_cmd


def _container_running(name: str) -> bool:
    res = run_cmd(["docker", "inspect", "-f", "{{.State.Running}}", name], timeout=4)
    return res.returncode == 0 and res.stdout.strip().lower() == "true"


def sync_filebrowser_user(cfg: HubConfig, username: str, password: str) -> tuple[bool, str]:
    """Create or update a FileBrowser Quantum user cleanly if container is active."""
    fb = cfg.modules.filebrowser
    if not fb.enabled:
        return False, "FileBrowser module disabled"
    if not _container_running(fb.container):
        return False, f"Container '{fb.container}' is offline"

    for cfg_flag in (["-c", "/home/filebrowser/data/config.yaml"], []):
        res = run_cmd(
            ["docker", "exec", fb.container, "./filebrowser", "user", "set", username, f"--password={password}", "--no-input", *cfg_flag],
            timeout=10,
        )
        if res.returncode == 0:
            return True, f"Web/WebDAV account '{username}' synced"
    return False, f"Could not update FileBrowser CLI user '{username}' (sync manually in Web UI)"


def remove_filebrowser_user(cfg: HubConfig, username: str) -> tuple[bool, str]:
    fb = cfg.modules.filebrowser
    if not fb.enabled or not _container_running(fb.container):
        return False, "FileBrowser offline"
    for cfg_flag in (["-c", "/home/filebrowser/data/config.yaml"], []):
        res = run_cmd(
            ["docker", "exec", fb.container, "./filebrowser", "user", "rm", username, *cfg_flag],
            timeout=10,
        )
        if res.returncode == 0:
            return True, f"Web/WebDAV account '{username}' removed"
    return False, f"Remove web user '{username}' via FileBrowser Settings -> Users if applicable"
