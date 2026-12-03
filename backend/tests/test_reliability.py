"""Fault injection: unknown or failed operations must never look successful."""

import gzip
import importlib.util
import json
import subprocess
import shutil
import sys
import os
from pathlib import Path
from unittest.mock import patch

import pytest

from app.config import ConfigConflictError, HubConfig, load_config, save_config
from app.services import backup_service, docker_service
from app.services.database_snapshot import create_postgres_dump
from app.services.path_safety import require_disjoint_paths
from app.services.runner import CmdResult
from app.services.storage_preflight import migrate_live_pool_data
from app.services.health_monitor import collect_system_alerts


@pytest.mark.parametrize("status,state,expected", [
    ("Up 1 hour (healthy)", "running", True),
    ("Up 1 hour (unhealthy)", "running", False),
    ("Up 5 seconds (health: starting)", "running", False),
    ("Exited (0)", "exited", False),
])
def test_container_health_does_not_confuse_unhealthy(status, state, expected):
    row = json.dumps({"Names": "test", "State": state, "Status": status})
    with patch.object(docker_service, "run_cmd", side_effect=[CmdResult(0, row, ""), CmdResult(0, "", "")]):
        assert docker_service.list_containers(HubConfig())[0]["healthy"] is expected


def test_statistics_cannot_prove_missing_or_partial_backup():
    valid = {"exists": True, "files": 3, "bytes": 12}
    assert backup_service._stats_match(valid, valid)
    for invalid in (
        {**valid, "exists": False}, {**valid, "pending": True},
        {**valid, "scan_error": True}, {**valid, "bytes": 11},
        {**valid, "files": 4},
    ):
        assert not backup_service._stats_match(valid, invalid)


@pytest.mark.parametrize("rc", [1, 23, 24, 124, 127])
def test_verification_fails_closed_on_rsync_error(tmp_path, rc):
    cfg = HubConfig()
    cfg.modules.immich.enabled = False
    cfg.storage.live_path = str(tmp_path / "live")
    cfg.modules.mirror_backup.backup_root = str(tmp_path / "backup")
    (Path(cfg.storage.live_path) / "CloudData").mkdir(parents=True)
    (Path(cfg.modules.mirror_backup.backup_root) / "CloudData_Mirror" / "CloudData").mkdir(parents=True)
    backup_service._VERIFY_STATE.update(result={"status": "verified"}, error=None, running=True)
    with patch.object(backup_service, "run_cmd", return_value=CmdResult(rc, "", "injected failure")):
        backup_service._verify_worker(cfg, deep=True)
    assert backup_service._VERIFY_STATE["result"] is None
    assert "injected failure" in backup_service._VERIFY_STATE["error"]
    assert backup_service._VERIFY_STATE["running"] is False


def test_missing_source_does_not_verify_empty_backup(tmp_path):
    cfg = HubConfig()
    cfg.storage.live_path = str(tmp_path / "missing")
    with patch.object(backup_service, "run_cmd") as command:
        backup_service._verify_worker(cfg, deep=False)
    command.assert_not_called()
    assert backup_service._VERIFY_STATE["result"] is None
    assert "missing" in backup_service._VERIFY_STATE["error"]


def test_database_dump_publishes_atomically_and_preserves_previous_on_failure(tmp_path):
    target = tmp_path / "db.sql.gz"
    target.write_bytes(b"previous-good-backup")

    actual_popen = subprocess.Popen
    def failed(*args, **kwargs):
        return actual_popen([sys.executable, "-c", "import sys; sys.stdout.write('partial SQL'); sys.stderr.write('database unavailable'); sys.exit(1)"], **kwargs)

    with patch("app.services.database_snapshot.subprocess.Popen", side_effect=failed):
        with pytest.raises(RuntimeError, match="database unavailable"):
            create_postgres_dump("postgres", target)
    assert target.read_bytes() == b"previous-good-backup"

    def succeeded(*args, **kwargs):
        return actual_popen([sys.executable, "-c", "import sys; sys.stdout.write('CREATE DATABASE example;')"], **kwargs)

    with patch("app.services.database_snapshot.subprocess.Popen", side_effect=succeeded):
        create_postgres_dump("postgres", target)
    assert gzip.decompress(target.read_bytes()) == b"CREATE DATABASE example;"
    assert not list(tmp_path.glob("*.tmp"))


def test_overlapping_paths_rejected_before_migration_writes(tmp_path):
    old = tmp_path / "live"
    old.mkdir()
    child = old / "new"
    with pytest.raises(ValueError, match="overlap"):
        require_disjoint_paths(old, child)
    with patch("app.services.storage_preflight.run_cmd") as command:
        ok, message = migrate_live_pool_data(str(old), str(child))
    assert not ok
    command.assert_not_called()
    assert not child.exists()


def test_migration_refuses_running_database(tmp_path):
    old, new = tmp_path / "old", tmp_path / "new"
    old.mkdir()
    new.mkdir()

    def command(args, timeout=15):
        if args[:3] == ["docker", "ps", "-aq"]:
            return CmdResult(0, "db-id", "")
        if args[:2] == ["docker", "inspect"]:
            return CmdResult(0, json.dumps([{"Mounts": [{"Source": str(old / "immich" / "pgdata")}]}]), "")
        return CmdResult(0, "", "")

    with patch("app.services.storage_preflight.run_cmd", side_effect=command) as mocked:
        ok, message = migrate_live_pool_data(str(old), str(new))
    assert not ok and "containers reference" in message
    assert not any(call.args[0][0] == "rsync" for call in mocked.call_args_list)


def _mirror_module():
    spec = importlib.util.spec_from_file_location("mirror_under_test", Path(__file__).resolve().parents[2] / "scripts" / "backup_mirror.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_scheduled_mirror_rejects_missing_source_and_overlap(tmp_path):
    mirror = _mirror_module()
    with patch.object(mirror, "run_checked") as command:
        with pytest.raises(RuntimeError, match="missing"):
            mirror.rsync_mirror(str(tmp_path / "missing"), str(tmp_path / "dst"), str(tmp_path / "archive"), [], tmp_path / "log")
        source = tmp_path / "source"
        source.mkdir()
        with pytest.raises(ValueError, match="overlap"):
            mirror.rsync_mirror(str(source), str(source / "backup"), str(tmp_path / "archive"), [], tmp_path / "log")
    command.assert_not_called()


def test_stale_config_cannot_overwrite_newer_settings(cfg_env):
    first, stale = load_config(), load_config()
    first.app.name = "Newer settings"
    save_config(first)
    stale.app.name = "Stale settings"
    with pytest.raises(ConfigConflictError):
        save_config(stale)
    assert load_config().app.name == "Newer settings"
    assert not list(cfg_env.parent.glob(".config-*.tmp"))


def test_missing_expected_container_is_an_alert():
    with patch("app.services.health_monitor.run_cmd", return_value=CmdResult(0, "", "")):
        alerts = collect_system_alerts(HubConfig(), [], [], [])
    assert any(a["code"] == "container_down_immich-server" for a in alerts)


def test_database_timeout_preserves_previous_backup(tmp_path):
    target = tmp_path / "db.sql.gz"
    target.write_bytes(b"previous")
    actual_popen = subprocess.Popen
    def sleeping(*args, **kwargs):
        return actual_popen([sys.executable, "-c", "import time; time.sleep(60)"], **kwargs)
    with patch("app.services.database_snapshot.subprocess.Popen", side_effect=sleeping):
        with pytest.raises(subprocess.TimeoutExpired):
            create_postgres_dump("postgres", target, timeout=0.1)
    assert target.read_bytes() == b"previous"
    assert not list(tmp_path.glob("*.tmp"))


def test_failed_proxy_reload_retains_previous_config(cfg_env):
    from app.services import stack_generator
    caddyfile = stack_generator.get_caddyfile_path()
    caddyfile.write_text("previous proxy config", encoding="utf-8")
    with patch.object(stack_generator, "run_cmd", return_value=CmdResult(1, "", "invalid config")):
        ok, message = stack_generator.write_and_reload_caddy(HubConfig())
    assert not ok and "invalid config" in message
    assert caddyfile.read_text(encoding="utf-8") == "previous proxy config"


@pytest.mark.parametrize("deep,expected", [(False, "metadata_matched"), (True, "verified")])
@pytest.mark.parametrize('marked',[True,False])
def test_verification_includes_appdata_and_distinguishes_depth(tmp_path, deep, expected, marked):
    cfg = HubConfig()
    cfg.modules.immich.enabled = False
    cfg.storage.live_path = str(tmp_path / "live")
    cfg.modules.mirror_backup.backup_root = str(tmp_path / "backup")
    root = Path(cfg.modules.mirror_backup.backup_root)
    for name in ("CloudData", "appdata"):
        (Path(cfg.storage.live_path) / name).mkdir(parents=True)
        (root / "CloudData_Mirror" / name).mkdir(parents=True)
    (root / "System_Configs").mkdir()
    (root / "System_Configs" / "system-configs-test.tar.gz").write_bytes(b"mocked archive")
    if marked:
        from app.services import mirror_status
        generation=mirror_status.begin(root)
        snapshot=root/'System_Configs'/('system-configs-test-'+generation['run_id']+'.tar.gz')
        snapshot.write_bytes(b'mocked archive')
        mirror_status.complete(root,generation,False,{'System_Configs':snapshot})
    with patch.object(backup_service, "run_cmd", return_value=CmdResult(0, "", "")) as command:
        backup_service._verify_worker(cfg, deep)
    assert backup_service._VERIFY_STATE["error"] is None
    assert backup_service._VERIFY_STATE["result"]["status"] == (expected if marked else 'incomplete')
    assert backup_service._VERIFY_STATE["result"]["dataset_diff_counts"] == {"appdata": 0}
    assert any("appdata" in str(call.args[0]) for call in command.call_args_list)


def test_nonempty_mount_target_blocks_disk_formatting(tmp_path, monkeypatch):
    from app.services.storage_preflight import prepare_raw_disk_safely
    target = tmp_path / "backup"
    target.mkdir()
    (target / "precious.txt").write_text("keep")
    monkeypatch.setenv("SELFHOST_NAS_MNT_BASE", str(tmp_path))
    with patch("app.services.storage_preflight.run_cmd") as command:
        ok, message, _ = prepare_raw_disk_safely("/dev/sdb", "backup", "sdb", True)
    assert not ok and "not empty" in message
    command.assert_not_called()
    assert (target / "precious.txt").read_text() == "keep"


def test_disabled_file_modules_do_not_require_nonexistent_file_pools(tmp_path):
    cfg = HubConfig()
    cfg.storage.live_path = str(tmp_path / "live")
    cfg.modules.mirror_backup.backup_root = str(tmp_path / "backup")
    cfg.modules.immich.enabled = False
    cfg.modules.filebrowser.enabled = False
    cfg.modules.samba.enabled = False
    with patch.object(backup_service, "run_cmd") as command:
        backup_service._verify_worker(cfg, deep=True)
    command.assert_not_called()
    assert backup_service._VERIFY_STATE["error"] is None
    assert backup_service._VERIFY_STATE["result"]["status"] == "incomplete"


def test_scheduled_config_rejects_unsafe_retention(tmp_path):
    from pydantic import ValidationError
    mirror = _mirror_module()
    config = tmp_path / "config.yaml"
    config.write_text("modules:\n  mirror_backup:\n    retention_days: -1\n")
    with patch.object(mirror, "CONFIG_PATH", str(config)):
        with pytest.raises(ValidationError):
            mirror.load_config()


@pytest.mark.skipif(not shutil.which("rsync"), reason="Linux integration test requires rsync")
def test_real_mirror_keeps_same_day_versions_and_restores(tmp_path, cfg_env):
    save_config(HubConfig())
    mirror = _mirror_module()
    src, dst, archive = tmp_path / "source", tmp_path / "backup" / "CloudData_Mirror" / "CloudData", tmp_path / "backup" / "_Deleted_Archive" / "CloudData" / "2026-11-21"
    src.mkdir()
    document = src / "photo.jpg"
    document.write_bytes(b"first version")
    mirror.rsync_mirror(str(src), str(dst), str(archive / "run_010000_aaaaaaaa" / "CloudData"), [], tmp_path / "log")
    document.write_bytes(b"second version, different size")
    mirror.rsync_mirror(str(src), str(dst), str(archive / "run_020000_bbbbbbbb" / "CloudData"), [], tmp_path / "log")
    document.unlink()
    mirror.rsync_mirror(str(src), str(dst), str(archive / "run_030000_cccccccc" / "CloudData"), [], tmp_path / "log")
    assert (archive / "run_020000_bbbbbbbb" / "CloudData" / "photo.jpg").read_bytes() == b"first version"
    assert (archive / "run_030000_cccccccc" / "CloudData" / "photo.jpg").read_bytes() == b"second version, different size"
    cfg = HubConfig()
    cfg.storage.live_path = str(tmp_path / "restored")
    cfg.modules.mirror_backup.backup_root = str(tmp_path / "backup")
    ok, _, destination = backup_service.restore_archive_entry(cfg, "CloudData", "2026-11-21", "run_020000_bbbbbbbb/CloudData/photo.jpg", "original")
    assert ok and Path(destination).read_bytes() == b"first version"
    assert Path(destination) == Path(cfg.storage.live_path) / "CloudData" / "photo.jpg"


@pytest.mark.skipif(not shutil.which("rsync"), reason="Linux integration test requires rsync")
@pytest.mark.parametrize("corrupt", [False, True])
def test_real_live_migration_checks_content_and_retains_source(tmp_path, cfg_env, corrupt):
    import os
    from types import SimpleNamespace
    from app.services.runner import run_cmd as actual_command
    source, destination = tmp_path / "original", tmp_path / "new"
    (source / "CloudData").mkdir(parents=True)
    destination.mkdir()
    original = source / "CloudData" / "photo.bin"
    original.write_bytes(b"important personal file")
    cfg = HubConfig()
    cfg.storage.live_path = str(source)
    cfg.storage.backup_path = ""
    save_config(cfg)

    def command(argv, timeout=15):
        if argv[0] in ("mountpoint", "docker"):
            return CmdResult(0, "", "")
        if argv[0] == "systemctl":
            return CmdResult(3, "inactive", "")
        result = actual_command(argv, timeout=timeout)
        if corrupt and argv[0] == "rsync" and "--dry-run" not in argv:
            copied = destination / "CloudData" / "photo.bin"
            copied.write_bytes(b"X" * original.stat().st_size)
            os.utime(copied, ns=(original.stat().st_atime_ns, original.stat().st_mtime_ns))
        return result

    with patch("app.services.storage_preflight.run_cmd", side_effect=command), patch("app.services.storage_preflight.shutil.disk_usage", return_value=SimpleNamespace(free=100 * 1024**3)):
        ok, message = migrate_live_pool_data(str(source), str(destination))
    assert ok is not corrupt, message
    assert original.read_bytes() == b"important personal file"
    if corrupt:
        assert "verification failed" in message
    else:
        assert (destination / "CloudData" / "photo.bin").read_bytes() == original.read_bytes()


@pytest.mark.skipif(not os.environ.get("NAS_TEST_LIMITED_DIR"), reason="Requires a disposable size-limited tmpfs")
def test_real_enospc_does_not_replace_previous_database_dump(monkeypatch):
    target = Path(os.environ["NAS_TEST_LIMITED_DIR"]) / "database.sql.gz"
    target.write_bytes(b"previous-good-backup")
    actual_popen = subprocess.Popen
    def large_dump(*args, **kwargs):
        return actual_popen([sys.executable, "-c", "import os,sys; sys.stdout.buffer.write(os.urandom(32*1024*1024))"], **kwargs)
    monkeypatch.setattr("app.services.database_snapshot.subprocess.Popen", large_dump)
    try:
        with pytest.raises(OSError) as error:
            create_postgres_dump("synthetic", target)
        import errno
        assert error.value.errno == errno.ENOSPC
        assert target.read_bytes() == b"previous-good-backup"
        assert not list(target.parent.glob("*.tmp"))
    finally:
        target.unlink(missing_ok=True)


@pytest.mark.skipif(not os.environ.get("NAS_TEST_READONLY_DIR"), reason="Requires a disposable read-only mount")
def test_read_only_destination_refuses_dump_before_starting_database_process():
    target = Path(os.environ["NAS_TEST_READONLY_DIR"]) / ".nas-readonly-test.sql.gz"
    with patch("app.services.database_snapshot.subprocess.Popen") as child:
        with pytest.raises(OSError) as error:
            create_postgres_dump("synthetic", target)
        import errno
        assert error.value.errno == errno.EROFS
        child.assert_not_called()


def test_repeated_archive_restores_do_not_overwrite_current_or_previous_files(tmp_path):
    cfg = HubConfig()
    cfg.storage.live_path = str(tmp_path / "live")
    cfg.modules.mirror_backup.backup_root = str(tmp_path / "backup")
    source = Path(cfg.modules.mirror_backup.backup_root) / "_Deleted_Archive" / "CloudData" / "2026-11-21" / "CloudData" / "photo.jpg"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"archived photo")
    current = Path(cfg.storage.live_path) / "CloudData" / "photo.jpg"
    current.parent.mkdir(parents=True)
    current.write_bytes(b"current photo")
    destinations = []
    for _ in range(2):
        ok, message, destination = backup_service.restore_archive_entry(cfg, "CloudData", "2026-11-21", "CloudData/photo.jpg", "original")
        assert ok, message
        destinations.append(destination)
        assert Path(destination).read_bytes() == b"archived photo"
    assert destinations[0] != destinations[1]
    assert current.read_bytes() == b"current photo"


def test_failed_timer_activation_restores_previous_config_and_reports_failure(cfg_env):
    cfg = HubConfig()
    save_config(cfg)
    timer = Path(os.environ["SELFHOST_NAS_SYSTEMD_DIR"]) / cfg.modules.mirror_backup.timer_unit
    timer.write_text("previous timer")
    def command(argv, **kwargs):
        if "disable" in argv:
            return CmdResult(1, "", "injected timer failure")
        return CmdResult(0, "", "")
    with patch.object(backup_service, "run_cmd", side_effect=command):
        ok, message = backup_service.update_schedule(False, "1x", [], "04:00")
    assert not ok and "injected timer failure" in message
    assert timer.read_text() == "previous timer"
    assert load_config().modules.mirror_backup.enabled is True


def test_dashboard_container_health_ignores_retired_proxy_and_unrelated_services(monkeypatch):
    from app.config import HubConfig
    from app.routers import system

    monkeypatch.setattr(system, "uses_native_proxy", lambda: True)
    cfg = HubConfig()
    cfg.modules.immich.enabled = False
    cfg.modules.filebrowser.enabled = True
    listed = [
        {"name": "selfhost-nas-caddy", "state": "exited", "healthy": False},
        {"name": "other-app", "state": "exited", "healthy": False},
        {"name": cfg.modules.filebrowser.container, "state": "running", "healthy": True},
    ]
    assert system._container_summary(cfg, listed, []) == {
        "total": 1, "running": 1, "healthy": 1, "unavailable": 0, "paused": 0,
    }
    assert system._container_summary(cfg, [], [{"code": f"container_down_{cfg.modules.filebrowser.container}"}])["unavailable"] == 1
