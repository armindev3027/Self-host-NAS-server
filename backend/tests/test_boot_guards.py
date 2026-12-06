import importlib.util
from pathlib import Path
from unittest.mock import patch

import pytest

from app.config import HubConfig
from app.services import disk_service, stack_generator, storage_preflight
from app.services.runner import CmdResult


def guard_module():
    spec = importlib.util.spec_from_file_location("startup_guard", Path(__file__).resolve().parents[2] / "scripts" / "storage_guard.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_boot_guard_rejects_unmounted_folder_and_changed_disk(tmp_path, monkeypatch):
    module = guard_module()
    cfg = HubConfig()
    cfg.app.wizard_completed = True
    cfg.storage.live_path = str(tmp_path)
    cfg.storage.live_filesystem_uuid = "original"
    cfg.storage.backup_path = ""
    monkeypatch.setattr(module, "storage_pool_available", lambda *a, **k: False)
    with pytest.raises(ValueError, match="unavailable"):
        module.check_storage(cfg, "live")
    monkeypatch.setattr(module, "storage_pool_available", lambda *a, **k: True)
    monkeypatch.setattr(module, "filesystem_location", lambda _: {"uuid": "different", "path": "/"})
    with pytest.raises(ValueError, match="identity changed"):
        module.check_storage(cfg, "live")
    monkeypatch.setattr(module, "filesystem_location", lambda _: {"uuid": "original", "path": "/"})
    module.check_storage(cfg, "live")


def test_interrupted_job_blocks_boot_writers_even_before_wizard(monkeypatch):
    module = guard_module()
    monkeypatch.setattr(module, "operation_history", lambda: {"needs_review": [{"id": "interrupted-setup"}]})
    with pytest.raises(ValueError, match="owner review"):
        module.check_storage(HubConfig(), "live")


def test_resetting_wizard_does_not_bypass_an_existing_pool_identity(monkeypatch,tmp_path):
    module=guard_module()
    cfg=HubConfig(); cfg.app.wizard_completed=False
    cfg.storage.live_path=str(tmp_path); cfg.storage.live_filesystem_uuid='original'
    cfg.storage.backup_path = ""
    monkeypatch.setattr(module,'storage_pool_available',lambda *a,**k:False)
    with pytest.raises(ValueError,match='unavailable'):
        module.check_storage(cfg,'live')


def test_legacy_filesystem_cannot_start_until_the_original_disk_is_confirmed(monkeypatch, tmp_path):
    module = guard_module()
    cfg = HubConfig()
    cfg.app.wizard_completed = True
    cfg.storage.live_path = str(tmp_path)
    cfg.storage.backup_path = ""
    monkeypatch.setattr(module, "storage_pool_available", lambda *a, **k: True)
    monkeypatch.setattr(module, "filesystem_location", lambda _: {"uuid": "replacement", "path": "/"})
    with pytest.raises(ValueError, match="Confirm the original disks"):
        module.check_storage(cfg, "live")


def test_legacy_confirmation_requires_a_fresh_identity_review(client, monkeypatch, tmp_path):
    from app.config import load_config, save_config
    from app.routers import storage
    from app.services import protected_storage
    from .conftest import CSRF_HEADERS

    client.post("/api/auth/setup", headers=CSRF_HEADERS, json={"username": "owner", "password": "long test passphrase"})
    cfg = load_config()
    cfg.app.wizard_completed = True
    cfg.storage.live_path = str(tmp_path)
    cfg.storage.backup_path = ""
    save_config(cfg)
    identity = {"uuid": "original", "path": "/", "mount": str(tmp_path), "fstype": "ext4"}
    monkeypatch.setattr(storage, "storage_pool_available", lambda *a, **k: True)
    monkeypatch.setattr(storage, "filesystem_location", lambda _: identity.copy())
    monkeypatch.setattr(protected_storage, "filesystem_location", lambda _: identity.copy())
    version = storage._identity_review(load_config())["version"]
    identity["uuid"] = "replacement"
    response = client.post("/api/storage/confirm-identities", headers=CSRF_HEADERS, json={"version": version})
    assert response.status_code == 409
    assert not load_config().storage.live_filesystem_uuid
    identity["uuid"] = "original"
    assert client.post("/api/storage/confirm-identities", headers=CSRF_HEADERS, json={"version": version}).status_code == 200
    assert load_config().storage.live_filesystem_uuid == "original"


@pytest.mark.parametrize('unit', ['docker.service', 'selfhost-nas-core.service', 'selfhost-nas-install-recovery.service', 'selfhost-nas-storage-recovery.service'])
def test_mirror_cannot_overwrite_docker_or_management_guards(cfg_env, unit):
    cfg = HubConfig()
    cfg.modules.mirror_backup.service_unit = unit
    with pytest.raises(ValueError, match="must not replace"):
        stack_generator.ensure_mount_guards(cfg)
    assert not list(stack_generator.get_systemd_dir().iterdir())


def test_startup_dropins_quote_paths_and_clear_old_dependencies(cfg_env):
    cfg = HubConfig()
    cfg.storage.live_path = '/mnt/My Disk/100%/live'
    with patch.object(stack_generator, "run_cmd", return_value=CmdResult(0, "", "")):
        stack_generator.ensure_mount_guards(cfg)
        path = stack_generator.get_systemd_dir() / "docker.service.d" / "mounts.conf"
        text = path.read_text()
        assert 'RequiresMountsFor="/mnt/My Disk/100%%/live"' in text
        assert "ExecStartPre=" in text and "--role live" in text
        cfg.storage.live_path = ""
        stack_generator.ensure_mount_guards(cfg)
        assert path.read_text() == "[Unit]\nRequiresMountsFor=\n"


def test_data_writers_require_registered_secondary_mounts(cfg_env):
    cfg = HubConfig()
    cfg.storage.pc_data_path = "/mnt/pc"
    cfg.storage.pc_data_filesystem_uuid = "pc"
    cfg.storage.backup_filesystem_uuid = "backup"
    files = stack_generator.render_mount_guards(cfg)
    for service in ("docker.service", "smbd.service", "nas-mirror.service"):
        guard = files[stack_generator.get_systemd_dir() / f"{service}.d" / "mounts.conf"]
        assert b'RequiresMountsFor="/mnt/disk1" "/mnt/pc" "/mnt/storage2"' in guard

    cfg.modules.mirror_backup.enabled = False
    files = stack_generator.render_mount_guards(cfg)
    docker = stack_generator.get_systemd_dir() / "docker.service.d" / "mounts.conf"
    assert b'"/mnt/storage2"' in files[docker]  # The registered disk can still hold shared data.
    cfg.storage.backup_filesystem_uuid = ""
    assert b'"/mnt/storage2"' not in stack_generator.render_mount_guards(cfg)[docker]


@pytest.mark.parametrize("role", ["live", "samba"])
def test_startup_rejects_missing_or_replaced_registered_backup(role, monkeypatch):
    module = guard_module()
    cfg = HubConfig()
    cfg.app.wizard_completed = True
    cfg.storage.live_filesystem_uuid = "live-original"
    cfg.storage.backup_filesystem_uuid = "backup-original"
    monkeypatch.setattr(module, "require_capacity", lambda *_: None)
    monkeypatch.setattr(module, "storage_pool_available", lambda raw, **_: raw == cfg.storage.live_path)
    monkeypatch.setattr(module, "filesystem_location", lambda raw: {"uuid": "live-original" if raw == cfg.storage.live_path else "other", "path": "/"})
    with pytest.raises(ValueError, match="unavailable at startup: backup"):
        module.check_storage(cfg, role)
    monkeypatch.setattr(module, "storage_pool_available", lambda *_, **__: True)
    with pytest.raises(ValueError, match="identity changed at startup: backup"):
        module.check_storage(cfg, role)
    monkeypatch.setattr(module, "filesystem_location", lambda raw: {"uuid": "live-original" if raw == cfg.storage.live_path else "backup-original", "path": "/"})
    module.check_storage(cfg, role)


def test_active_live_child_cannot_be_unmounted_through_parent(tmp_path):
    cfg = HubConfig()
    cfg.storage.live_path = "/mnt/test-active-pool/SelfHost-NAS"
    with patch.object(storage_preflight, "run_cmd") as command:
        ok, message = storage_preflight.unmount_partition_safely(cfg, "/mnt/test-active-pool")
    assert not ok and "Cannot eject" in message
    command.assert_not_called()


def test_multidevice_btrfs_includes_every_physical_member(tmp_path):
    def command(argv, **kwargs):
        if argv[0] == "findmnt":
            return CmdResult(0, "btrfs", "")
        if argv[0] == "btrfs":
            return CmdResult(0, "Total devices 2 FS bytes used 1\n devid 1 size 1000 used 20 path /dev/sda1\n devid 2 size 1000 used 20 path /dev/sdb1\n", "")
        return CmdResult(0, "part " + ("sda" if argv[-1] == "/dev/sda1" else "sdb"), "")
    with patch.object(disk_service, "run_cmd", side_effect=command):
        assert disk_service.resolve_physical_disks(str(tmp_path)) == {"sda", "sdb"}
    with patch.object(disk_service, "run_cmd", side_effect=lambda argv, **kw: CmdResult(0, "btrfs", "") if argv[0] == "findmnt" else CmdResult(127, "", "unavailable")):
        assert disk_service.resolve_physical_disks(str(tmp_path)) == set()
