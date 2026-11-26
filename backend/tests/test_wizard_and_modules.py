"""Setup wizard, modular stack toggling, Caddyfile generation, and schedule tests."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.config import HubConfig
from app.services.runner import CmdResult
from app.services.stack_generator import render_caddyfile

from .conftest import CSRF_HEADERS
import pytest
from fastapi import HTTPException


@pytest.mark.parametrize('changed',[{'path':'/other/personal-data'},{'guest_ok':True},{'read_only':True},{'extra_lines':['   force user = root']}])
def test_first_setup_preserves_conflicting_existing_samba_shares(changed):
    from app.routers.wizard import _initial_samba_defaults,_validate_initial_samba_shares
    cfg=HubConfig();cfg.storage.live_path='/new-library';cfg.storage.pc_data_path=cfg.storage.archive_path=''
    existing={'CloudData':{'path':'/new-library/CloudData','guest_ok':False,'read_only':False,**changed}}
    import copy
    before=copy.deepcopy(existing)
    with pytest.raises(HTTPException) as error:
        _validate_initial_samba_shares(_initial_samba_defaults(cfg),existing)
    assert error.value.status_code==409 and existing==before


def test_reset_wizard_cannot_bypass_migration_for_known_library(client):
    from app.config import load_config,save_config
    client.post('/api/auth/setup',headers=CSRF_HEADERS,json={'username':'owner','password':'a valid fixture passphrase'})
    cfg=load_config();cfg.app.wizard_completed=False;cfg.storage.live_filesystem_uuid='known-library-uuid';save_config(cfg)
    with patch('app.routers.wizard.check_existing_pool_data',return_value={'has_data':True}),patch('app.routers.wizard.prepare_storage_skeleton') as prepare:
        response=client.post('/api/wizard/apply',headers=CSRF_HEADERS,json={'live_path':'/different-library'})
    assert response.status_code==409 and 'migration' in response.json()['detail']
    prepare.assert_not_called()
    assert load_config().storage.live_filesystem_uuid=='known-library-uuid'


def test_caddyfile_omits_files_when_filebrowser_disabled() -> None:
    cfg = HubConfig()
    cfg.modules.filebrowser.enabled = False
    rendered = render_caddyfile(cfg)
    assert "header_up Host {hostport}" in rendered
    assert "header_up Host {host}" not in rendered
    assert "handle /api/*" in rendered
    assert "handle /files*" not in rendered

    cfg.modules.filebrowser.enabled = True
    rendered_with_fb = render_caddyfile(cfg)
    assert "handle /files*" in rendered_with_fb
    assert "127.0.0.1:8082" in rendered_with_fb


def test_wizard_immich_only_mode_and_settings(client: TestClient, cfg_env: Path, tmp_path: Path) -> None:
    client.post("/api/auth/setup", json={"username": "admin", "password": "secret123456789"}, headers=CSRF_HEADERS)
    live_dir = tmp_path / "live"
    live_dir.mkdir()

    with (
        patch("app.services.stack_generator.run_cmd", return_value=CmdResult(0, "", "")),
        patch("app.services.storage_preflight.run_cmd", return_value=CmdResult(0, "", "")),
    ):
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
