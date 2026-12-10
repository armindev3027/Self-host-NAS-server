import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from app.config import HubConfig
from app.services import capacity_guard as capacity, database_snapshot, docker_service
from app.services.runner import CmdResult


def test_reserve_blocks_large_write_before_exhaustion(tmp_path, monkeypatch):
    cfg = HubConfig()
    cfg.storage.minimum_free_gb = 15
    monkeypatch.setattr(capacity, "available_bytes", lambda _: 16 * capacity.GIB)
    capacity.require_capacity(cfg, tmp_path, capacity.GIB // 2)
    with pytest.raises(capacity.CapacityError):
        capacity.require_capacity(cfg, tmp_path, 2 * capacity.GIB)


def test_emergency_stops_managed_writers_and_never_restarts(tmp_path, monkeypatch):
    cfg = HubConfig()
    cfg.modules.immich.managed_by_hub = True
    cfg.modules.filebrowser.managed_by_hub = False
    monkeypatch.setattr(capacity, "configured_capacity", lambda *_: [{"path": str(tmp_path), "critical": True}])
    commands = []
    def command(argv, **kwargs):
        commands.append(argv)
        if argv[:2] == ["systemctl", "is-active"]:
            return CmdResult(0, "active", "")
        if argv[:2] == ["docker", "inspect"]:
            return CmdResult(0, "true", "")
        return CmdResult(0, "", "")
    monkeypatch.setattr(capacity, "run_cmd", command)
    result = capacity.enforce_capacity_guard(cfg)
    assert not result["automatic_resume"]
    assert cfg.modules.immich.server_container in result["actions"]
    assert cfg.modules.filebrowser.container not in result["actions"]
    assert not any("start" in argv or "restart" in argv for argv in commands)


def test_low_space_blocks_start_but_allows_stop(monkeypatch):
    monkeypatch.setattr(capacity, "available_bytes", lambda _: 0)
    with patch.object(docker_service, "run_cmd", return_value=CmdResult(0, "", "")) as commands:
        with pytest.raises(capacity.CapacityError):
            docker_service.control_container("immich-server", "start")
        commands.assert_not_called()
        assert docker_service.control_container("immich-server", "stop")[0]


def test_streaming_dump_stops_on_lost_headroom_and_retains_previous(tmp_path, monkeypatch):
    target = tmp_path / "database.sql.gz"
    target.write_bytes(b"previous-good")
    actual_popen = subprocess.Popen
    def dump(*args, **kwargs):
        return actual_popen([sys.executable, "-c", "import sys; sys.stdout.buffer.write(b'x' * 1048576)"], **kwargs)
    calls = 0
    def check(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls > 2:
            raise capacity.CapacityError("injected loss of headroom")
    monkeypatch.setattr(database_snapshot.subprocess, "Popen", dump)
    monkeypatch.setattr(database_snapshot, "require_capacity", check)
    with pytest.raises(capacity.CapacityError):
        database_snapshot.create_postgres_dump("synthetic", target)
    assert target.read_bytes() == b"previous-good"
    assert not list(tmp_path.glob("*.tmp"))


def test_failure_to_stop_writers_is_visible(monkeypatch):
    cfg = HubConfig()
    monkeypatch.setattr(capacity, "configured_capacity", lambda *_: [{"critical": True}])
    def command(argv, **kwargs):
        return CmdResult(0, "active", "") if "is-active" in argv else CmdResult(1, "", "denied")
    monkeypatch.setattr(capacity, "run_cmd", command)
    with pytest.raises(capacity.CapacityError, match="could not stop"):
        capacity.enforce_capacity_guard(cfg)


def test_missing_storage_stops_writers_even_when_space_guard_is_disabled(monkeypatch):
    cfg = HubConfig()
    cfg.storage.capacity_guard_enabled = False
    monkeypatch.setattr(capacity, "verify_pool_identities", lambda *_: (_ for _ in ()).throw(capacity.StorageIdentityError("disk missing")))
    monkeypatch.setattr(capacity, "configured_capacity", lambda *_: [{"critical": False}])
    commands = []
    def command(argv, **kwargs):
        commands.append(argv)
        if argv[:2] == ["systemctl", "is-active"]:
            return CmdResult(0, "active", "")
        return CmdResult(0, "false", "")
    monkeypatch.setattr(capacity, "run_cmd", command)
    result = capacity.enforce_capacity_guard(cfg)
    assert "smbd.service" in result["actions"] and not result["automatic_resume"]
    assert ["systemctl", "stop", "smbd.service"] in commands


def test_watchdog_keeps_checking_when_wall_clock_moves_backwards(monkeypatch):
    from app.services import telegram_bot as bot
    cfg = HubConfig()
    cfg.app.wizard_completed = True
    loop = iter([False, False, True])
    class Event:
        def is_set(self):
            return next(loop)
        def wait(self, seconds):
            pass
    monkeypatch.setattr(bot, "_STOP_EVENT", Event())
    monkeypatch.setattr(bot, "load_config", lambda: cfg)
    monotonic = iter([100, 121])
    wall = iter([1000, -10000])
    monkeypatch.setattr(bot.time, "monotonic", lambda: next(monotonic))
    monkeypatch.setattr(bot.time, "time", lambda: next(wall))
    monkeypatch.setattr(bot, "_collect_mounts", lambda _: (_ for _ in ()).throw(ValueError("skip health inventory")))
    with patch.object(capacity, "enforce_capacity_guard") as check:
        bot._guardian_loop()
    assert check.call_count == 2


def test_changed_disk_blocks_direct_container_and_service_start_but_not_stop(monkeypatch):
    def missing(*_):
        raise capacity.StorageIdentityError("wrong disk")
    monkeypatch.setattr(docker_service, "verify_pool_identities", missing)
    with patch.object(docker_service, "run_cmd", return_value=CmdResult(0, "", "")) as command:
        with pytest.raises(capacity.StorageIdentityError):
            docker_service.control_container("immich-server", "restart")
        with pytest.raises(capacity.StorageIdentityError):
            docker_service.control_systemd_unit("smbd.service", "start", ["smbd.service"])
        command.assert_not_called()
        assert docker_service.control_container("immich-server", "stop")[0]
        command.assert_called_once_with(["docker", "stop", "--time", "30", "immich-server"], timeout=45)
        assert docker_service.control_systemd_unit("smbd.service", "stop", ["smbd.service"])[0]


def test_missing_backup_disk_keeps_containers_running(monkeypatch):
    from app.config import SambaShareDef
    from app.services import protected_storage

    cfg = HubConfig()
    cfg.app.wizard_completed = True
    cfg.storage.live_filesystem_uuid = "live"
    cfg.storage.backup_filesystem_uuid = "backup"
    cfg.modules.immich.managed_by_hub = True
    monkeypatch.setattr(protected_storage, "filesystem_location",
                        lambda raw: {"uuid": "live", "path": "/"} if raw == cfg.storage.live_path else None)
    monkeypatch.setattr(capacity, "configured_capacity", lambda *_: [{"critical": False}])
    assert capacity._writers_at_risk(cfg) == set()

    # Only Samba depends on the backup disk, and only through a share stored there.
    cfg.modules.samba.shares = [SambaShareDef(name="Archive", path="/mnt/storage2/Archive_Old")]
    assert capacity._writers_at_risk(cfg) == {"samba"}
    commands = []
    def command(argv, **kwargs):
        commands.append(argv)
        if argv[:2] == ["systemctl", "is-active"]:
            return CmdResult(0, "active", "")
        if argv[:2] == ["docker", "inspect"]:
            return CmdResult(0, "true", "")
        return CmdResult(0, "", "")
    monkeypatch.setattr(capacity, "run_cmd", command)
    result = capacity.enforce_capacity_guard(cfg)
    assert result["actions"] == ["smbd.service"]
    assert not any(argv[:2] == ["docker", "stop"] for argv in commands)
