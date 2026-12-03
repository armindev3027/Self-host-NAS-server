"""Cross-process, crash, background handoff, and API guard integration tests."""

import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from unittest.mock import patch

import pytest

from app.operations import (
    Operation, OperationBusy, RecoveryRequired, acknowledge_interruption,
    operation_history, serialized, start_background,
)
from .conftest import CSRF_HEADERS


def wait_until(predicate, timeout=5):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.02)
    raise AssertionError("Timed out waiting for test worker")


def test_guard_is_exclusive_and_does_not_expire_based_on_age():
    operation = Operation("backup")
    try:
        with pytest.raises(OperationBusy):
            Operation("storage")
        assert operation_history()["current"]["id"] == operation.id
        assert operation_history()["current"]["status"] == "running"
    finally:
        operation.finish()
    assert operation_history()["items"][0]["status"] == "succeeded"


def test_separate_process_crash_is_detected_and_requires_review(tmp_path):
    marker = tmp_path / "worker-ready"
    code = """import sys,time
from pathlib import Path
from app.operations import Operation
operation = Operation('storage')
Path(sys.argv[1]).write_text(operation.id)
time.sleep(120)
"""
    process = subprocess.Popen([sys.executable, "-c", code, str(marker)], cwd=Path(__file__).resolve().parents[1], env=os.environ.copy(), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        wait_until(lambda: marker.exists() or process.poll() is not None)
        assert marker.exists(), process.communicate(timeout=3)
        with pytest.raises(OperationBusy):
            Operation("backup")
        assert operation_history()["current"]["id"] == marker.read_text()
    finally:
        process.kill()
        process.communicate(timeout=5)
    state = operation_history()
    assert state["items"][0]["status"] == "interrupted"
    assert state["needs_review"][0]["id"] == marker.read_text()
    with pytest.raises(RecoveryRequired):
        Operation("backup")
    acknowledge_interruption(marker.read_text(), "owner")
    operation = Operation("backup")
    operation.finish()
    reviewed = next(item for item in operation_history()["items"] if item["id"] == marker.read_text())
    assert reviewed["acknowledged_by"] == "owner" and not reviewed["needs_review"]


def test_background_handoff_keeps_lock_after_request_returns():
    release = threading.Event()

    @serialized("settings")
    def request():
        return start_background("deployment", lambda: release.wait(5))

    ok, operation_id = request()
    try:
        assert ok
        with pytest.raises(OperationBusy):
            Operation("storage")
        assert operation_history()["current"]["id"] == operation_id
    finally:
        release.set()
    wait_until(lambda: not operation_history()["busy"])
    assert operation_history()["items"][0]["status"] == "succeeded"


def test_failed_background_outcome_is_persisted():
    ok, _ = start_background("verification", lambda: None, outcome=lambda: {"error": "injected checksum error"})
    assert ok
    wait_until(lambda: not operation_history()["busy"])
    assert operation_history()["items"][0]["status"] == "failed"
    assert operation_history()["items"][0]["error"] == "injected checksum error"


def test_failed_exit_code_is_not_recorded_as_success():
    @serialized("backup")
    def failed():
        return 1
    assert failed() == 1
    assert operation_history()["items"][0]["status"] == "failed"


def test_exception_releases_lock_and_records_failure():
    @serialized("storage")
    def failed():
        raise RuntimeError("injected failure")
    with pytest.raises(RuntimeError):
        failed()
    assert operation_history()["items"][0]["error"] == "injected failure"
    operation = Operation("verification")
    operation.finish()


def test_unauthorized_history_and_busy_mutations(client):
    assert client.get("/api/operations").status_code == 401
    assert client.post("/api/auth/setup", headers=CSRF_HEADERS, json={"username": "owner", "password": "long test passphrase"}).status_code == 200
    operation = Operation("backup")
    try:
        with patch("app.routers.storage.prepare_raw_disk_safely") as format_disk:
            response = client.post("/api/storage/prepare-raw-disk", headers=CSRF_HEADERS, json={"dev_path": "/dev/sdb", "mount_name": "test", "confirm_device_short": "sdb", "confirm_wipe": True})
        assert response.status_code == 409
        assert response.json()["code"] == "operation_busy"
        format_disk.assert_not_called()
        for path in ("/api/backups/verify", "/api/services/reconcile", "/api/services/update-stacks"):
            blocked = client.post(path, headers=CSRF_HEADERS, json={})
            assert blocked.status_code == 409
            assert blocked.json()["code"] == "operation_busy"
        assert client.get("/api/operations").json()["current"]["id"] == operation.id
    finally:
        operation.finish()


def test_background_start_failure_releases_owned_lock():
    with patch("app.operations.threading.Thread.start", side_effect=RuntimeError("cannot start thread")):
        with pytest.raises(RuntimeError):
            start_background("verification", lambda: None)
    assert not operation_history()["busy"]
    assert operation_history()["items"][0]["status"] == "failed"


@pytest.mark.skipif(os.name != "posix", reason="Production Linux descriptor inheritance")
def test_command_retains_lock_after_parent_is_killed(tmp_path):
    marker = tmp_path / "descendant-ready"
    code = """import os,sys,subprocess
from app.operations import serialized,subprocess_lock_options
@serialized('storage')
def work():
    child = "import sys,time; from pathlib import Path; Path(sys.argv[1]).write_text('ready'); time.sleep(1.5)"
    subprocess.Popen([sys.executable,'-c',child,sys.argv[1]], **subprocess_lock_options())
    os._exit(0)
work()
"""
    process = subprocess.Popen([sys.executable, "-c", code, str(marker)], cwd=Path(__file__).resolve().parents[1], env=os.environ.copy(), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        wait_until(lambda: marker.exists())
        process.wait(timeout=3)
        with pytest.raises(OperationBusy):
            Operation("backup")
        wait_until(lambda: not operation_history()["busy"])
        assert operation_history()["needs_review"]
    finally:
        if process.poll() is None:
            process.kill()
        process.communicate(timeout=5)


@pytest.mark.skipif(os.name != "posix", reason="Production Linux installer handoff")
def test_installer_journal_shares_parent_lock():
    from app.operations import _HostLock
    held = _HostLock()
    try:
        options = {"cwd": Path(__file__).resolve().parents[1], "env": os.environ.copy(), "pass_fds": (held.file.fileno(),), "capture_output": True, "text": True, "timeout": 10, "check": True}
        started = subprocess.run([sys.executable, "-m", "app.operations", "external-start", "--kind", "upgrade", "--fd", str(held.file.fileno())], **options)
        operation_id = started.stdout.strip()
        with pytest.raises(OperationBusy):
            Operation("backup")
        assert operation_history()["current"]["id"] == operation_id
        subprocess.run([sys.executable, "-m", "app.operations", "external-finish", "--id", operation_id, "--fd", str(held.file.fileno())], **options)
        assert operation_history()["items"][0]["status"] == "succeeded"
        with pytest.raises(OperationBusy):
            Operation("backup")
    finally:
        held.close()
    assert not operation_history()["busy"]


def test_review_requires_explicit_owner_confirmation(client):
    client.post("/api/auth/setup", headers=CSRF_HEADERS, json={"username": "owner", "password": "long test passphrase"})
    client.post("/api/auth/admins", headers=CSRF_HEADERS, json={"username": "helper", "password": "another long passphrase"})
    operation = Operation("storage")
    operation.lock.close()  # Simulate a dead worker; its success was never recorded.
    assert client.get("/api/operations").json()["needs_review"][0]["id"] == operation.id
    rejected = client.post(f"/api/operations/{operation.id}/acknowledge", headers=CSRF_HEADERS, json={"confirmed": False})
    assert rejected.status_code == 400
    client.post("/api/auth/login", headers=CSRF_HEADERS, json={"username": "helper", "password": "another long passphrase"})
    rejected = client.post(f"/api/operations/{operation.id}/acknowledge", headers=CSRF_HEADERS, json={"confirmed": True})
    assert rejected.status_code == 403
    client.post("/api/auth/login", headers=CSRF_HEADERS, json={"username": "owner", "password": "long test passphrase"})
    accepted = client.post(f"/api/operations/{operation.id}/acknowledge", headers=CSRF_HEADERS, json={"confirmed": True})
    assert accepted.status_code == 200
    row = client.get("/api/operations").json()["items"][0]
    assert row["status"] == "interrupted" and row["acknowledged_by"] == "owner"
    assert not row["needs_review"]


def test_latest_backup_failure_survives_many_other_operations():
    from app.operations import latest_operation
    successful_backup = Operation("backup")
    successful_backup.finish()
    backup = Operation("backup")
    backup.finish(error="injected backup failure")
    for _ in range(30):
        other = Operation("settings")
        other.finish()
    assert all(item["kind"] == "settings" for item in operation_history()["items"])
    assert latest_operation("backup")["error"] == "injected backup failure"
    assert latest_operation("backup", status="succeeded")["id"] == successful_backup.id


def test_damaged_journal_blocks_mutation_with_clear_error(client):
    from app.operations import state_dir
    client.post("/api/auth/setup", headers=CSRF_HEADERS, json={"username": "owner", "password": "long test passphrase"})
    state_dir().mkdir(parents=True)
    (state_dir() / "operations.sqlite3").write_bytes(b"invalid journal contents")
    with patch("app.routers.storage.prepare_raw_disk_safely") as format_disk:
        response = client.post("/api/storage/prepare-raw-disk", headers=CSRF_HEADERS, json={"dev_path": "/dev/sdb", "mount_name": "test", "confirm_device_short": "sdb", "confirm_wipe": True})
    assert response.status_code == 503
    assert response.json()["code"] == "operation_coordination_unavailable"
    format_disk.assert_not_called()


def test_status_apis_restore_results_from_journal_after_memory_reset():
    from app.config import HubConfig
    from app.services import backup_service, stack_orchestrator
    verification = Operation("verification")
    verification.finish(result={"status": "verified", "immich_diff_count": 0, "cloud_diff_count": 0})
    deployment = Operation("deployment")
    deployment.finish(result={"immich": "deployed"})
    with patch.object(backup_service, "get_timer_status", return_value={}):
        summary = backup_service.get_backup_summary(HubConfig(), include_dir_walk=False)
    assert summary["verify"]["result"]["status"] == "verified"
    status = stack_orchestrator.get_deploy_status()
    assert status["results"] == {"immich": "deployed"}
    assert not status["running"] and status["error"] is None


def test_partial_request_failure_survives_successful_background_work():
    from app.operations import note_failure
    @serialized("settings")
    def request():
        note_failure("proxy changes were not applied")
        return start_background("deployment", lambda: None)
    assert request()[0]
    wait_until(lambda: not operation_history()["busy"])
    row = operation_history()["items"][0]
    assert row["status"] == "failed"
    assert row["error"] == "proxy changes were not applied"
