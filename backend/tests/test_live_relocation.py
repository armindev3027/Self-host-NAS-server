from pathlib import Path
from unittest.mock import patch

import pytest

from app.config import ConfigConflictError, CustomWatchDir, HubConfig, SambaShareDef, load_config, save_config
from app.services import live_relocation as relocation, storage_preflight
from app.services.runner import CmdResult
from .conftest import CSRF_HEADERS


def configured(tmp_path):
    old, new = tmp_path / "old", tmp_path / "new"
    (old / "CloudData").mkdir(parents=True)
    new.mkdir()
    cfg = HubConfig()
    cfg.storage.live_path = str(old)
    cfg.storage.backup_path = ""
    cfg.modules.samba.shares = [SambaShareDef(name="CloudData", path=str(old / "CloudData"))]
    cfg.storage.custom_watch_dirs = [CustomWatchDir(name="Work", path=str(old / "CloudData" / "Work"))]
    path = relocation.get_smb_conf_path()
    path.write_text(f"[global]\n  workgroup = TEST\n[CloudData]\n  path = {old / 'CloudData'}\n  valid users = alice\n  read only = yes\n  veto files = /private/\n")
    return cfg, old, new, path


def test_relocation_is_planned_read_only_then_preserves_access_rules(tmp_path, cfg_env):
    cfg, old, new, path = configured(tmp_path)
    original = path.read_bytes()
    plan = relocation.plan_relocation(cfg, str(old), str(new))
    assert path.read_bytes() == original and cfg.modules.samba.shares[0].path == str(old / "CloudData")
    with patch.object(relocation, "run_cmd", return_value=CmdResult(0, "", "")) as command:
        relocation.apply_relocation(cfg, plan)
    assert cfg.modules.samba.shares[0].path == str(new / "CloudData")
    assert cfg.storage.custom_watch_dirs[0].path == str(new / "CloudData" / "Work")
    assert "valid users = alice" in path.read_text() and "read only = yes" in path.read_text() and "veto files = /private/" in path.read_text()
    assert all(call.args[0][0] == "testparm" for call in command.call_args_list)
    relocation.rollback_relocation(plan)
    assert path.read_bytes() == original


def test_invalid_relocated_samba_file_does_not_publish_or_modify_config(tmp_path, cfg_env):
    cfg, old, new, path = configured(tmp_path)
    original = path.read_bytes()
    plan = relocation.plan_relocation(cfg, str(old), str(new))
    with patch.object(relocation, "run_cmd", return_value=CmdResult(1, "", "injected invalid configuration")):
        with pytest.raises(ValueError):
            relocation.apply_relocation(cfg, plan)
    assert path.read_bytes() == original and cfg.modules.samba.shares[0].path == str(old / "CloudData")


def test_custom_share_outside_copy_scope_is_not_silently_retargeted(tmp_path, cfg_env):
    cfg, old, new, path = configured(tmp_path)
    cfg.modules.samba.shares.append(SambaShareDef(name="Other", path=str(old / "Unmanaged")))
    with pytest.raises(ValueError, match="outside the managed copy scope"):
        relocation.plan_relocation(cfg, str(old), str(new))


def test_external_samba_edit_during_copy_blocks_commit(tmp_path, cfg_env):
    cfg, old, new, path = configured(tmp_path)
    plan = relocation.plan_relocation(cfg, str(old), str(new))
    path.write_text("changed by another process")
    with pytest.raises(ValueError, match="changed during the copy"):
        relocation.apply_relocation(cfg, plan)
    assert path.read_text() == "changed by another process"


def test_failed_hub_save_rolls_back_samba_path_changes(client, tmp_path):
    client.post("/api/auth/setup", headers=CSRF_HEADERS, json={"username": "owner", "password": "long test passphrase"})
    prepared, old, new, path = configured(tmp_path)
    cfg = load_config()
    cfg.storage = prepared.storage
    cfg.modules.samba.shares = prepared.modules.samba.shares
    save_config(cfg)
    original = path.read_bytes()
    with patch("app.routers.storage.validate_storage_selection"), patch("app.routers.storage.migrate_live_pool_data", return_value=(True, "verified")), patch("app.routers.storage.filesystem_location", return_value=None), patch("app.routers.storage.prepare_storage_skeleton"), patch("app.routers.storage.save_storage_config", side_effect=ConfigConflictError("injected config conflict")), patch.object(relocation, "run_cmd", return_value=CmdResult(0, "", "")):
        result = client.post("/api/storage/assign-role", headers=CSRF_HEADERS, json={"role": "live", "mount_path": str(new), "migrate_existing": True})
    assert result.status_code == 409, result.text
    assert path.read_bytes() == original and load_config().storage.live_path == str(old)


def test_appdata_is_not_mistaken_for_an_empty_pool(tmp_path):
    (tmp_path / "appdata").mkdir()
    (tmp_path / "appdata" / "accounts.db").write_bytes(b"synthetic account database")
    assert storage_preflight.check_existing_pool_data(str(tmp_path))["has_data"]


def test_unreadable_tree_and_dangling_link_are_not_empty(tmp_path):
    with patch.object(Path, "iterdir", side_effect=PermissionError("denied")):
        assert storage_preflight._dir_has_entries(tmp_path)
    (tmp_path / "dangling").symlink_to(tmp_path / "missing")
    assert storage_preflight._dir_has_entries(tmp_path)


def test_unmanaged_data_blocks_copy_before_any_command(tmp_path):
    old, new = tmp_path / "old", tmp_path / "new"
    old.mkdir()
    new.mkdir()
    (old / "personal-video.mp4").write_bytes(b"synthetic video data")
    with patch.object(storage_preflight, "run_cmd") as command:
        ok, reason = storage_preflight.migrate_live_pool_data(str(old), str(new))
    assert not ok and "Unmanaged data" in reason
    command.assert_not_called()
