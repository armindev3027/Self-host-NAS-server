"""Shared pytest fixtures for Self-Host NAS backend tests."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture(autouse=True)
def operation_state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("SELFHOST_NAS_STATE_DIR", str(tmp_path / "operation-state"))
    monkeypatch.setattr("app.services.capacity_guard.available_bytes", lambda _: 100 * 1024**3)
    monkeypatch.setattr('app.config.reconcile_storage_runtime',lambda record: None)
    from app.services import backup_service, stack_orchestrator
    monkeypatch.setattr(backup_service, "_VERIFY_STATE", {"running": False, "phase": "", "ts": 0.0, "result": None, "error": None})
    monkeypatch.setattr(stack_orchestrator, "_DEPLOY_STATE", {"running": False, "phase": "", "message": "", "error": None, "ts": 0.0, "results": {}})


@pytest.fixture()
def cfg_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    cfg_file = tmp_path / "config.yaml"
    caddy_file = tmp_path / "Caddyfile"
    systemd_dir = tmp_path / "systemd"
    mnt_base = tmp_path / "mnt"
    smb_conf = tmp_path / "smb.conf"
    fstab_file = tmp_path / "fstab"
    systemd_dir.mkdir(parents=True, exist_ok=True)
    mnt_base.mkdir(parents=True, exist_ok=True)
    fstab_file.write_text("# test fstab\n", encoding="utf-8")
    monkeypatch.setenv("SELFHOST_NAS_CONFIG", str(cfg_file))
    monkeypatch.setenv("SELFHOST_NAS_CADDYFILE", str(caddy_file))
    monkeypatch.setenv("SELFHOST_NAS_SYSTEMD_DIR", str(systemd_dir))
    monkeypatch.setenv("SELFHOST_NAS_SMB_CONF", str(smb_conf))
    monkeypatch.setenv("SELFHOST_NAS_FSTAB", str(fstab_file))
    monkeypatch.setenv("SELFHOST_NAS_MNT_BASE", str(mnt_base))
    monkeypatch.setenv("SELFHOST_NAS_STACKS_DIR", str(tmp_path / "stacks"))
    monkeypatch.setenv("SELFHOST_NAS_NOTIF_FILE", str(tmp_path / "notifications.jsonl"))
    monkeypatch.setenv("SELFHOST_NAS_SKIP_BG_DEPLOY", "1")
    monkeypatch.setenv("SELFHOST_NAS_SECRET", "test-secret-key-for-unit-tests-only")
    from app.services.notification_center import reset_tracker_for_tests
    reset_tracker_for_tests()
    return cfg_file


@pytest.fixture()
def client(cfg_env: Path) -> TestClient:
    return TestClient(app)


@pytest.fixture()
def same_host_mount_namespace(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep simulated mount operations independent of access to the runner's PID 1."""
    original_readlink = os.readlink

    def readlink(path, **kwargs):
        if path in ("/proc/self/ns/mnt", "/proc/1/ns/mnt"):
            return "mnt:[test-host]"
        return original_readlink(path, **kwargs)

    monkeypatch.setattr(os, "readlink", readlink)


CSRF_HEADERS = {"X-Requested-With": "SelfHostNAS"}
