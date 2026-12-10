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


@pytest.mark.parametrize("completed,expected", [(True, "already saved"), (False, "Docker Compose did not respond")])
def test_first_run_cannot_replay_setup_or_start_with_missing_compose(client, completed, expected):
    from app.config import load_config, save_config

    assert client.post("/api/auth/setup", headers=CSRF_HEADERS,
                       json={"username": "owner", "password": "a valid fixture passphrase"}).status_code == 200
    cfg = load_config()
    cfg.app.wizard_completed = completed
    save_config(cfg)
    with patch("app.routers.wizard.docker_deployment_ready", return_value=False), \
            patch("app.routers.wizard.prepare_storage_skeleton") as prepare:
        response = client.post("/api/wizard/apply", headers=CSRF_HEADERS, json={
            "live_path": "/srv/selfhost-nas", "first_run_only": True, "enable_immich": True,
        })
    assert response.status_code == 409
    assert expected in response.json()["detail"]
    prepare.assert_not_called()
    assert load_config().app.wizard_completed is completed


@pytest.mark.parametrize(
    ("immich", "filebrowser", "ownership", "expected_status"),
    [
        (True, False, {}, 409),
        (False, True, {}, 409),
        (True, True, {"immich": "adopted_external"}, 409),
        (True, False, {"immich": "adopted_external"}, 200),
    ],
)
def test_settings_checks_compose_before_enabling_apps(client, immich, filebrowser, ownership, expected_status):
    from app.config import load_config, save_config

    url = "/api/settings/docker-app-availability"
    assert client.get(url).status_code in (401, 403)
    assert client.post("/api/auth/setup", headers=CSRF_HEADERS,
                       json={"username": "owner", "password": "a valid fixture passphrase"}).status_code == 200
    cfg = load_config()
    cfg.modules.immich.enabled = False
    cfg.modules.filebrowser.enabled = False
    save_config(cfg)

    request = {
        "app_name": "Photo NAS", "language": "en", "theme": "dark",
        "immich_enabled": immich, "immich_port": 2283,
        "filebrowser_enabled": filebrowser, "filebrowser_port": 8082,
        "samba_enabled": False, "mirror_enabled": False,
    }
    with (
        patch("app.routers.settings.docker_deployment_ready", return_value=False) as ready,
        patch("app.routers.settings.inspect_stack_ownership", return_value=ownership),
        patch("app.services.stack_generator.run_cmd", return_value=CmdResult(0, "", "")),
    ):
        assert client.get(url).json() == {
            "immich": ownership.get("immich") == "adopted_external",
            "filebrowser": ownership.get("filebrowser") == "adopted_external",
        }
        response = client.put("/api/settings/config", headers=CSRF_HEADERS, json=request)
        assert response.status_code == expected_status, response.text
        if expected_status == 409:
            assert "Compose v2" in response.json()["detail"]
            unchanged = load_config()
            assert not unchanged.modules.immich.enabled
            assert not unchanged.modules.filebrowser.enabled
            assert unchanged.app.name == cfg.app.name
            ready.return_value = True
            assert client.get(url).json() == {"immich": True, "filebrowser": True}
            response = client.put("/api/settings/config", headers=CSRF_HEADERS, json=request)
            assert response.status_code == 200, response.text
        updated = load_config()
        assert updated.modules.immich.enabled is immich
        assert updated.modules.filebrowser.enabled is filebrowser

        # A change made while Docker is unavailable can still turn an app off.
        ready.reset_mock(return_value=True)
        ready.return_value = False
        request.update(immich_enabled=False, filebrowser_enabled=False)
        assert client.put("/api/settings/config", headers=CSRF_HEADERS, json=request).status_code == 200
        ready.assert_not_called()
        disabled = load_config()
        assert not disabled.modules.immich.enabled and not disabled.modules.filebrowser.enabled


@pytest.mark.parametrize("independent", [True, False])
def test_mirror_checks_the_confirmed_parent_disk_for_a_new_live_folder(tmp_path, monkeypatch, independent):
    from app.services import storage_preflight

    live_pool = tmp_path / "live"
    live_pool.mkdir()
    live = live_pool / "new-folder"
    backup = tmp_path / "backup"
    backup.mkdir()
    monkeypatch.setattr(storage_preflight, "storage_pool_available", lambda *a, **kw: True)
    monkeypatch.setattr(storage_preflight, "filesystem_location", lambda path: {"mount": str(live_pool)})
    monkeypatch.setattr(storage_preflight, "run_cmd", lambda *a, **kw: CmdResult(1, "", ""))

    def isolation(source, target):
        assert (source, target) == (str(live_pool), str(backup))
        return {"isolated": independent}

    monkeypatch.setattr(storage_preflight, "check_backup_isolation", isolation)
    if independent:
        storage_preflight.validate_storage_selection(str(live), backup=str(backup), mirror=True)
    else:
        with pytest.raises(ValueError, match="separate physical disk"):
            storage_preflight.validate_storage_selection(str(live), backup=str(backup), mirror=True)
    assert not live.exists()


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


def test_caddy_https_uses_named_certificate_and_checks_source_before_routing(monkeypatch):
    monkeypatch.setattr("app.services.stack_generator.socket.gethostname", lambda: "nas-test")
    cfg = HubConfig(app={"trusted_networks": ["192.168.15.0/24"]})
    cfg.modules.caddy_https = True
    rendered = render_caddyfile(cfg)
    assert "https://nas-test.local, https://localhost {" in rendered
    assert rendered.index("tls internal") < rendered.index("route {")
    assert "@outside not remote_ip 127.0.0.0/8 ::1 192.168.15.0/24" in rendered
    assert rendered.index("respond @outside") < rendered.index("handle /api/*")
    assert "redir https://nas-test.local{uri} 308" in rendered


def test_wizard_immich_only_mode_and_settings(client: TestClient, cfg_env: Path, tmp_path: Path) -> None:
    client.post("/api/auth/setup", json={"username": "admin", "password": "secret123456789"}, headers=CSRF_HEADERS)
    live_dir = tmp_path / "live"
    live_dir.mkdir()
    identity = {"uuid": "fixture-live", "path": "/", "mount": str(live_dir), "fstype": "ext4"}

    with (
        patch("app.services.stack_generator.run_cmd", return_value=CmdResult(0, "", "")),
        patch("app.services.storage_preflight.run_cmd", return_value=CmdResult(0, "", "")),
        patch("app.routers.wizard.filesystem_location", return_value=identity),
        patch("app.services.protected_storage.filesystem_location", return_value=identity),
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
