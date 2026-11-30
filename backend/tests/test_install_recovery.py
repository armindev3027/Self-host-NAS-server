import base64
import importlib.util
import os
from pathlib import Path
from unittest.mock import patch

import pytest

pytestmark = pytest.mark.skipif(os.name != "posix", reason="Linux systemd activation durability")


@pytest.fixture
def activation(tmp_path):
    script = Path(__file__).resolve().parents[2] / "scripts/install_recovery.py"
    spec = importlib.util.spec_from_file_location("install_recovery", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    opt, units, state = tmp_path / "opt", tmp_path / "units", tmp_path / "state"
    for path in (opt, units, state):
        path.mkdir()
    app = opt / "selfhost-nas"
    app.mkdir()
    (app / "old.py").write_bytes(b"original working application")
    stage = opt / "selfhost-nas-stage.fixture"
    stage.mkdir()
    (stage / "new.py").write_bytes(b"candidate application")
    previous = opt / "selfhost-nas.previous.fixture"
    new_units, old_units = tmp_path / "new-units", tmp_path / "old-units"
    new_units.mkdir()
    old_units.mkdir()
    name = "selfhost-nas.service"
    (units / name).write_bytes(b"previous unit")
    (old_units / name).write_bytes(b"previous unit")
    (new_units / name).write_bytes(b"candidate unit")
    proxy_config = tmp_path / "Caddyfile"
    proxy_config.write_bytes(b"original proxy configuration")
    proxy_state = tmp_path / "proxy.json"
    import json
    proxy_state.write_text(json.dumps({"legacy": None, "native_preexisting": True, "handoff_started": False,
                           "caddyfile_before": base64.b64encode(proxy_config.read_bytes()).decode(),
                           "caddyfile_after": base64.b64encode(b"candidate proxy configuration").decode(), "caddyfile_mode": 0o600}))
    helper = script.with_name("proxy_migration.py")
    manager = module.Recovery(state, app, units, proxy_config)
    manager.prepare(stage, previous, new_units, old_units, proxy_state, "b" * 32, helper)
    return module, manager, app, stage, previous, units


@pytest.mark.parametrize("cut", ["prepared", "old_rename", "old_moved", "new_rename", "new_placed", "units_published"])
def test_each_interrupted_activation_restores_exact_original_without_deleting_candidate(activation, cut):
    module, manager, app, stage, previous, units = activation
    record = manager.read()
    if cut != "prepared":
        manager._move(app, previous)
    if cut not in ("prepared", "old_rename"):
        manager._phase(record, "old_moved")
    if cut in ("new_rename", "new_placed", "units_published"):
        manager._move(stage, app)
    if cut in ("new_placed", "units_published"):
        manager._phase(record, "new_placed")
    if cut == "units_published":
        manager.publish_units()
    with patch.object(module.subprocess, "run"):
        assert manager.recover(stop_services=False)
        assert not manager.recover(stop_services=False)
    assert (app / "old.py").read_bytes() == b"original working application"
    assert (stage / "new.py").read_bytes() == b"candidate application"
    assert not previous.exists()
    assert (units / "selfhost-nas.service").read_bytes() == b"previous unit"
    assert manager.read()["phase"] == "rolled_back"


def test_power_cut_halfway_through_rollback_is_repeatable(activation):
    _, manager, app, stage, previous, units = activation
    manager.activate()
    manager.publish_units()
    manager._move(app, stage)  # Power cut before moving the old app back.
    manager.restore_files()
    manager.restore_files()
    assert (app / "old.py").is_file() and (stage / "new.py").is_file()


def test_unknown_directory_identity_blocks_before_touching_services(activation):
    module, manager, app, stage, previous, units = activation
    manager.activate()
    (app / module.MARKER).write_text("c" * 32)
    with patch.object(module.subprocess, "run") as command:
        with pytest.raises(ValueError, match="Unexpected release identity"):
            manager.recover()
        command.assert_not_called()
    assert (app / "new.py").is_file() and (previous / "old.py").is_file()


def test_external_unit_edit_is_never_overwritten(activation):
    _, manager, app, stage, previous, units = activation
    manager.activate()
    (units / "selfhost-nas.service").write_bytes(b"independent admin edit")
    with pytest.raises(ValueError, match="outside the installer"):
        manager.restore_files()
    assert (units / "selfhost-nas.service").read_bytes() == b"independent admin edit"
    assert (app / "new.py").is_file() and (previous / "old.py").is_file()


def test_release_mountpoint_is_not_moved_or_stopped(activation):
    module, manager, app, stage, previous, units = activation
    with patch.object(module.os.path, "ismount", side_effect=lambda path: Path(path) == app), patch.object(module.subprocess, "run") as command:
        with pytest.raises(ValueError, match="mountpoint"):
            manager.recover()
        command.assert_not_called()
    assert (app / "old.py").is_file() and (stage / "new.py").is_file()


def test_committed_release_is_not_rolled_back_after_reboot(activation):
    module, manager, app, stage, previous, units = activation
    with pytest.raises(ValueError, match="Incomplete activation"):
        manager.commit()
    manager.activate()
    manager.publish_units()
    manager.commit()
    with patch.object(module.subprocess, "run") as command:
        assert not manager.recover(stop_services=False)
        command.assert_not_called()
    assert (app / "new.py").is_file() and (previous / "old.py").is_file()


@pytest.mark.parametrize("settled", [True, False])
def test_systemd_boot_probe_only_needs_operation_lock_for_pending_activation(activation, monkeypatch, settled):
    module, manager, *_ = activation
    monkeypatch.setattr(module, "INSTALL_LOCK", manager.state / "install.lock")
    if settled:
        manager.activate()
        manager.publish_units()
        manager.commit()
    with (manager.state / "operation.lock").open("a+b") as setup_lock:
        module.fcntl.flock(setup_lock, module.fcntl.LOCK_EX | module.fcntl.LOCK_NB)
        if settled:
            with module.locks(manager.state, operation_required=manager.activation_pending):
                assert not manager.recover(stop_services=False)
        else:
            with pytest.raises(BlockingIOError), module.locks(manager.state, operation_required=manager.activation_pending):
                pytest.fail("A pending activation must keep the operation lock requirement")


def test_proxy_edit_or_damaged_recovery_helper_blocks_before_services(activation):
    module, manager, app, stage, previous, units = activation
    manager.activate()
    manager.proxy_config.write_bytes(b"independent proxy edit")
    with patch.object(module.subprocess, "run") as command:
        with pytest.raises(ValueError, match="Proxy configuration changed"):
            manager.recover(stop_services=False)
        command.assert_not_called()
    assert (app / "new.py").is_file() and (previous / "old.py").is_file()


def test_corrupt_activation_record_is_rejected_before_any_recovery(activation):
    module, manager, app, stage, previous, units = activation
    manager.activate()
    text = manager.record.read_text()
    manager.record.write_text(text.replace('"new_placed"', '"prepared"'))
    with patch.object(module.subprocess, "run") as command:
        with pytest.raises(ValueError, match="checksum failed"):
            manager.recover()
        command.assert_not_called()
    assert (app / "new.py").is_file() and (previous / "old.py").is_file()


def test_special_file_cannot_hang_stage_synchronization(activation):
    module, manager, app, stage, previous, units = activation
    os.mkfifo(stage / "unexpected-pipe")
    with pytest.raises(ValueError, match="Special files"):
        module.synchronize_tree(stage)
    assert (app / "old.py").is_file() and not previous.exists()


def test_first_install_cut_retains_candidate_without_inventing_a_previous_release(activation):
    module, manager, app, stage, previous, units = activation
    with patch.object(module.subprocess, "run"):
        manager.recover(stop_services=False)
    preserved = app.with_name("unrelated-preserved-fixture")
    app.rename(preserved)
    (units / "selfhost-nas.service").unlink()
    old_units = manager.state.parent / "old-units"
    (old_units / "selfhost-nas.service").unlink()
    new_units = manager.state.parent / "new-units"
    proxy = manager.state.parent / "proxy.json"
    manager.prepare(stage, previous, new_units, old_units, proxy, "d" * 32, Path(module.__file__).with_name("proxy_migration.py"))
    manager.activate()
    manager.publish_units()
    with patch.object(module.subprocess, "run"):
        manager.recover(stop_services=False)
    assert not app.exists() and (stage / "new.py").is_file()
    assert (preserved / "old.py").is_file()
    assert not (units / "selfhost-nas.service").exists()


def test_root_review_does_not_acknowledge_copy_jobs_or_resume_data(activation):
    import io
    import sqlite3
    module, manager, app, stage, previous, units = activation
    with sqlite3.connect(manager.state / "operations.sqlite3") as db:
        db.execute("CREATE TABLE operations(id TEXT,kind TEXT,status TEXT,needs_review INTEGER,phase TEXT,acknowledged_by TEXT,acknowledged_at REAL,finished_at REAL)")
        # A later installer can be interrupted before it prepares a new
        # activation; the existing ledger then belongs to an older rollback.
        db.execute("INSERT INTO operations(id,kind,status,needs_review) VALUES (?,'upgrade','running',0)", ("e" * 32,))
        db.execute("INSERT INTO operations(id,kind,status,needs_review) VALUES ('copy','storage','interrupted',1)")
    assert manager.pending_installer_review()
    with patch.object(module.subprocess, "run") as command, patch.object(module.urllib.request, "urlopen", return_value=io.BytesIO(b'{"status":"ok"}')):
        manager.review()
    with sqlite3.connect(manager.state / "operations.sqlite3") as db:
        assert db.execute("SELECT status,needs_review,acknowledged_by FROM operations WHERE kind='upgrade'").fetchone() == ("interrupted", 0, "root:installer-recovery")
        assert db.execute("SELECT needs_review FROM operations WHERE id='copy'").fetchone() == (1,)
    assert not manager.pending_installer_review()
    assert not any(call.args[0][:3] in (["systemctl", "start", "docker.service"], ["systemctl", "start", "smbd.service"]) for call in command.call_args_list)
