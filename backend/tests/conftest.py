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
    systemd_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("SELFHOST_NAS_CONFIG", str(cfg_file))
    monkeypatch.setenv("SELFHOST_NAS_CADDYFILE", str(caddy_file))
    monkeypatch.setenv("SELFHOST_NAS_SYSTEMD_DIR", str(systemd_dir))
    monkeypatch.setenv("SELFHOST_NAS_SECRET", "test-secret-key-for-unit-tests-only")
    return cfg_file


@pytest.fixture()
def client(cfg_env: Path) -> TestClient:
    return TestClient(app)


CSRF_HEADERS = {"X-Requested-With": "SelfHostNAS"}
