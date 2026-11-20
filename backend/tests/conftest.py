"""Shared pytest fixtures for Self-Host NAS backend tests."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app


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


CSRF_HEADERS = {"X-Requested-With": "SelfHostNAS"}
