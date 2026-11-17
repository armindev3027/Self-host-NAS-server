"""Setup wizard, modular stack toggling, Caddyfile generation, and schedule tests."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.config import HubConfig
from app.services.runner import CmdResult
from app.services.stack_generator import render_caddyfile

from .conftest import CSRF_HEADERS


def test_caddyfile_omits_files_when_filebrowser_disabled() -> None:
    cfg = HubConfig()
    cfg.modules.filebrowser.enabled = False
    rendered = render_caddyfile(cfg)
    assert "handle /api/*" in rendered
    assert "handle /files*" not in rendered

    cfg.modules.filebrowser.enabled = True
    rendered_with_fb = render_caddyfile(cfg)
    assert "handle /files*" in rendered_with_fb
    assert "127.0.0.1:8082" in rendered_with_fb


def test_wizard_immich_only_mode_and_settings(client: TestClient, cfg_env: Path, tmp_path: Path) -> None:
    client.post("/api/auth/setup", json={"username": "admin", "password": "secret123"}, headers=CSRF_HEADERS)
    live_dir = tmp_path / "live"
    live_dir.mkdir()

    with patch("app.services.stack_generator.run_cmd", return_value=CmdResult(0, "", "")):
        res = client.post(
            "/api/wizard/apply",
            json={
                "app_name": "My Photo Box",
                "language": "en",
                "theme": "light",
                "live_path": str(live_dir),
                "pc_data_path": "",
                "backup_path": "",
                "enable_immich": True,
                "immich_port": 2283,
                "enable_filebrowser": False,
                "enable_samba": False,
                "enable_mirror_backup": False,
            },
            headers=CSRF_HEADERS,
        )
    assert res.status_code == 200

    st = client.get("/api/auth/state").json()
    assert st["wizard_completed"] is True
    assert st["app_name"] == "My Photo Box"

    bk = client.get("/api/backups/summary").json()
    assert bk["enabled"] is False

    bad_sched = client.post(
        "/api/backups/schedule",
        json={"enabled": True, "mode": "5x", "times": ["invalid"], "single_time": "02:00"},
        headers=CSRF_HEADERS,
    )
    assert bad_sched.status_code == 400
