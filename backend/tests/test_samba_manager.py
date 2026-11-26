"""Unit tests for Samba smb.conf INI parsing, ACL editing, and user CRUD."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.config import HubConfig, load_config, save_config
from app.services.runner import CmdResult
from app.services.samba_manager import (
    create_samba_user,
    delete_samba_share,
    parse_smb_conf,
    upsert_samba_share,
    _rebuild_share_extra,EMPTY_ACL_MARKER,
)

from .conftest import CSRF_HEADERS
import pytest


@pytest.fixture(autouse=True)
def isolate_samba_runtime():
    # These tests exercise share/account publication. Runtime start and its
    # storage/rate-limit checks have separate focused and real-host coverage.
    with patch('app.services.samba_manager.resume_samba'),patch('app.services.samba_manager._unix_ids',return_value=(1001,1001)):
        yield


def test_private_folder_missing_pool_never_creates_an_account(tmp_path):
    cfg=HubConfig();cfg.storage.live_path=str(tmp_path/'missing-disk')
    with patch('app.services.samba_manager.run_cmd') as command:
        ok,message=create_samba_user(cfg,'someone','a valid fixture passphrase',True,[])
    assert not ok and 'storage is unavailable' in message
    command.assert_not_called()
    assert not Path(cfg.storage.live_path).exists()


@pytest.mark.parametrize('uid',[0,999,61184])
def test_service_identity_is_not_enabled_as_a_lan_account(uid):
    with patch('app.services.samba_manager.run_cmd',return_value=CmdResult(0,str(uid),'')) as command:
        ok,message=create_samba_user(HubConfig(),'servicealias','a valid fixture passphrase',False,[])
    assert not ok and 'System/service identities' in message
    assert len(command.call_args_list)==1


def test_emptying_the_last_user_acl_closes_share_and_later_grant_reopens_it():
    closed=_rebuild_share_extra(['   force user = someone'],[])
    assert EMPTY_ACL_MARKER in closed and '   available = no' in closed
    reopened=_rebuild_share_extra(closed,['newowner'])
    assert EMPTY_ACL_MARKER not in reopened and '   available = no' not in reopened
    assert '   force user = newowner' in reopened


def test_explicit_guest_share_and_unrelated_manual_disable_are_preserved():
    assert '   available = no' not in _rebuild_share_extra([],[],guest_ok=True)
    assert '   available = no' in _rebuild_share_extra(['   available = no'],['someone'])
    closed=_rebuild_share_extra(['   available = no'],[])
    assert '   available = no' in _rebuild_share_extra(closed,['someone'])

INITIAL_SMB = """[global]
   workgroup = WORKGROUP
   security = user

[shared]
   comment = Family Shared
   path = /mnt/disk1/CloudData/shared
   browseable = yes
   read only = no
   guest ok = no
   valid users = alex, sara
"""


def test_parse_and_upsert_preserves_global(cfg_env: Path, tmp_path: Path) -> None:
    smb_path = tmp_path / "smb.conf"
    smb_path.write_text(INITIAL_SMB, encoding="utf-8")
    live = tmp_path / "live"
    live.mkdir()
    cfg = HubConfig()
    cfg.storage.live_path = str(live)

    g_lines, shares = parse_smb_conf()
    assert any("workgroup = WORKGROUP" in ln for ln in g_lines)
    assert shares["shared"]["valid_users"] == ["alex", "sara"]

    with patch("app.services.samba_manager.run_cmd", return_value=CmdResult(0, "", "")):
        ok, _ = upsert_samba_share(
            cfg=cfg,
            name="MediaRO",
            path_str=str(live / "media"),
            comment="Media archive",
            valid_users=["alex"],
            read_only=True,
            guest_ok=False,
            create_dir=True,
        )
        assert ok is True
        written = smb_path.read_text(encoding="utf-8")
        assert "workgroup = WORKGROUP" in written
        assert "[MediaRO]" in written
        assert "read only = yes" in written
        assert "valid users = alex" in written

        ok_del, _ = delete_samba_share(cfg, "MediaRO")
        assert ok_del is True
        assert "[MediaRO]" not in smb_path.read_text(encoding="utf-8")


def test_create_samba_user_validation_and_api(client: TestClient, cfg_env: Path, tmp_path: Path) -> None:
    smb_path = tmp_path / "smb.conf"
    shared=tmp_path/'live/shared';shared.mkdir(parents=True)
    smb_path.write_text(INITIAL_SMB.replace('/mnt/disk1/CloudData/shared',str(shared)), encoding="utf-8")
    client.post("/api/auth/setup", json={"username": "nasadmin", "password": "secret123456789"}, headers=CSRF_HEADERS)

    cfg = load_config()
    cfg.storage.live_path=str(tmp_path/'live')
    Path(cfg.storage.live_path).mkdir(exist_ok=True)
    save_config(cfg)
    ok_bad, _ = create_samba_user(cfg, "root", "pass1234", False, [])
    assert ok_bad is False

    def fake_run(args: list[str], timeout: int = 15, input_text: str | None = None) -> CmdResult:
        if args[0] == "id":
            return CmdResult(1, "", "no such user")
        return CmdResult(0, "", "")

    with patch("app.services.samba_manager.run_cmd", side_effect=fake_run) as commands, patch('app.services.samba_manager.storage_pool_available',return_value=True):
        r = client.post(
            "/api/shares/users",
            json={"username": "reza", "password": "strongpass12", "create_private_share": True, "share_names": ["shared"], "sync_filebrowser": False},
            headers=CSRF_HEADERS,
        )
    assert r.status_code == 200
    assert any(call.args[0][:2]==['chmod','0700'] for call in commands.call_args_list)
    txt = smb_path.read_text(encoding="utf-8")
    assert "[reza]" in txt
    assert "valid users = alex, sara, reza" in txt

    with patch("app.services.samba_manager.run_cmd", return_value=CmdResult(0, "", "")):
        r_acc = client.put(
            "/api/shares/users/reza/access",
            json={"share_names": ["reza"]},
            headers=CSRF_HEADERS,
        )
    assert r_acc.status_code == 200
    _, updated_shares = parse_smb_conf()
    assert "reza" not in updated_shares["shared"]["valid_users"]
    assert updated_shares["reza"]["valid_users"] == ["reza"]

    with patch("app.services.samba_manager.run_cmd", return_value=CmdResult(0, "", "")):
        ok_prot_rw, _ = upsert_samba_share(
            cfg=cfg,
            name="BadImmichRW",
            path_str=f"{cfg.storage.live_path}/immich/upload",
            comment="",
            valid_users=["alex"],
            read_only=False,
            guest_ok=False,
            create_dir=False,
        )
        assert ok_prot_rw is False
        ok_trav_rw, _ = upsert_samba_share(
            cfg=cfg,
            name="TravImmichRW",
            path_str=f"{cfg.storage.live_path}/CloudData/../immich/upload",
            comment="",
            valid_users=["alex"],
            read_only=False,
            guest_ok=False,
            create_dir=False,
        )
        assert ok_trav_rw is False
        cfg = load_config()
        ok_prot_ro, _ = upsert_samba_share(
            cfg=cfg,
            name="PhotosRO",
            path_str=f"{cfg.storage.backup_path}/Server_Backups/Immich_Mirror_Backup/library",
            comment="Read only photos",
            valid_users=["alex"],
            read_only=True,
            guest_ok=False,
            create_dir=False,
        )
        assert ok_prot_ro is True

    with patch("app.services.samba_service.run_cmd", return_value=CmdResult(0, "", "")), \
         patch("app.services.samba_service.list_immich_users", return_value=[]):
        ov = client.get("/api/shares/overview")
    assert ov.status_code == 200
    body = ov.json()
    assert body["share_locations"][0]["key"] == "cloud"
    assert body["share_locations"][0]["recommended"] is True
    assert body["share_locations"][0]["web_visible"] is True
