"""Synthetic file transfers, content corruption and interrupted-copy safety."""
import json
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.config import HubConfig
from app.services import verified_transfer as transfer
from app.services.runner import CmdResult
from .conftest import CSRF_HEADERS


@pytest.fixture
def sample(tmp_path, monkeypatch):
    source = tmp_path / "data" / "Previous files"
    parent = tmp_path / "destination"
    source.mkdir(parents=True)
    parent.mkdir()
    (source / "عکس.txt").write_bytes(b"original content\x00" * 800)
    (source / "nested" / "empty").mkdir(parents=True)
    (source / "nested" / "video.bin").write_bytes(bytes(range(256)) * 100)

    def location(path):
        resolved = Path(path).resolve()
        root = parent if resolved.is_relative_to(parent) else source.parent
        return {"uuid": str(root), "path": "/" + resolved.relative_to(root).as_posix(), "mount": str(root), "fstype": "ext4"}

    monkeypatch.setattr(transfer, "data_roots", lambda: [source.parent, parent])
    monkeypatch.setattr(transfer, "filesystem_location", location)
    monkeypatch.setattr(transfer, "storage_pool_available", lambda *args, **kwargs: True)
    monkeypatch.setattr(transfer, "current_mount_aliases", lambda: [])
    monkeypatch.setattr(transfer.shutil, "disk_usage", lambda _: SimpleNamespace(free=100 * transfer.GIB))
    monkeypatch.setattr(transfer, "run_cmd", lambda argv, **kwargs: CmdResult(3, "inactive", "") if argv[0] == "systemctl" else CmdResult(0, "", ""))
    cfg = HubConfig()
    cfg.storage.live_path = ""
    cfg.storage.backup_path = ""
    return SimpleNamespace(source=source, parent=parent, cfg=cfg, location=location)


def plan_for(sample, source=None, name="Imported"):
    return transfer.build_transfer_plan(sample.cfg, str(source or sample.source), str(sample.parent), name)


def run_copy(sample, plan, source=None, name="Imported"):
    return transfer.execute_transfer(sample.cfg, str(source or sample.source), str(sample.parent), name, plan["version"])


def test_preview_is_read_only_and_success_retains_originals_with_durable_checksums(sample):
    before = {str(p): p.read_bytes() for p in sample.source.rglob("*") if p.is_file()}
    plan = plan_for(sample)
    assert plan["files"] == 2 and plan["folders"] == 3
    assert not (sample.parent / "Imported").exists()
    result = run_copy(sample, plan)
    assert result["verified"] and result["source_deleted"] is False
    assert (sample.parent / "Imported" / "nested" / "empty").is_dir()
    report = json.loads(Path(result["report_path"]).read_text())
    assert len(report["checksums"]) == 2
    for original, content in before.items():
        assert Path(original).read_bytes() == content
        assert (sample.parent / "Imported" / Path(original).relative_to(sample.source)).read_bytes() == content
    if os.name == "posix":
        assert Path(result["report_path"]).stat().st_mode & 0o077 == 0


def test_single_file_and_empty_folder_copies(sample):
    original = sample.source / "عکس.txt"
    result = run_copy(sample, plan_for(sample, original), original)
    assert result["files"] == 1
    assert (sample.parent / "Imported" / original.name).read_bytes() == original.read_bytes()
    empty = sample.source / "nested" / "empty"
    result = run_copy(sample, plan_for(sample, empty, "Empty"), empty, "Empty")
    assert result["files"] == 0 and Path(result["destination"]).is_dir()


def test_changed_preview_and_existing_destination_never_overwrite(sample):
    plan = plan_for(sample)
    (sample.source / "new.txt").write_text("changed")
    with pytest.raises(transfer.TransferError, match="changed"):
        run_copy(sample, plan)
    destination = sample.parent / "Imported"
    assert not destination.exists()
    destination.mkdir()
    (destination / "keep").write_bytes(b"keep")
    with pytest.raises(transfer.TransferError, match="already exists"):
        plan_for(sample)
    assert (destination / "keep").read_bytes() == b"keep"


def test_low_space_and_overlapping_paths_are_rejected_before_writes(sample, monkeypatch):
    monkeypatch.setattr(transfer.shutil, "disk_usage", lambda _: SimpleNamespace(free=1))
    with pytest.raises(transfer.TransferError, match="space"):
        plan_for(sample)
    assert not (sample.parent / "Imported").exists()
    with pytest.raises(ValueError, match="overlap"):
        transfer.build_transfer_plan(sample.cfg, str(sample.source), str(sample.source), "Inside")


def test_parent_scope_rejects_recovery_beside_an_active_mount_before_creating_output(sample, monkeypatch):
    protected = sample.parent / "active-app"
    protected.mkdir()
    container = {"Mounts": [{"Source": str(protected)}], "State": {"Running": True}}

    def commands(argv, **kwargs):
        if argv[0] == "systemctl":
            return CmdResult(3, "inactive", "")
        return CmdResult(0, json.dumps([container]) if argv[1] == "inspect" else "testcontainer", "")

    monkeypatch.setattr(transfer, "run_cmd", commands)
    assert plan_for(sample)["destination"] == str(sample.parent / "Imported")
    with pytest.raises(transfer.TransferError, match="existing container"):
        transfer.build_transfer_plan(sample.cfg, str(sample.source), str(sample.parent), "Recovered",
                                     allow_stopped_containers=True, guard_parent=True)
    assert not (sample.parent / "Recovered").exists()


def test_corrupted_destination_fails_and_retains_both_copies(sample, monkeypatch):
    plan = plan_for(sample)
    original_hash = transfer._hash_file
    corrupted = False

    def corrupt(path, expected=None):
        nonlocal corrupted
        if Path(path).is_relative_to(sample.parent) and not corrupted:
            Path(path).write_bytes(b"CORRUPTION")
            corrupted = True
        return original_hash(path, expected)

    monkeypatch.setattr(transfer, "_hash_file", corrupt)
    with pytest.raises(transfer.TransferError, match="changed|verification failed"):
        run_copy(sample, plan)
    assert (sample.source / "nested" / "video.bin").read_bytes() == bytes(range(256)) * 100
    assert (sample.parent / "Imported").exists()


def test_source_change_during_copy_is_not_reported_as_success(sample, monkeypatch):
    plan = plan_for(sample)
    original_hash = transfer._hash_file

    def change(path, expected=None):
        if Path(path).is_relative_to(sample.source):
            Path(path).write_bytes(b"changed during copy")
        return original_hash(path, expected)

    monkeypatch.setattr(transfer, "_hash_file", change)
    with pytest.raises(transfer.TransferError, match="source file changed"):
        run_copy(sample, plan)
    assert (sample.parent / "Imported").exists()


def test_report_write_failure_does_not_report_success_or_delete_originals(sample, monkeypatch):
    plan = plan_for(sample)
    monkeypatch.setattr(transfer, "state_dir", lambda: sample.source / "عکس.txt")
    with pytest.raises(transfer.TransferError, match="Copy not confirmed"):
        run_copy(sample, plan)
    assert (sample.source / "عکس.txt").read_bytes().startswith(b"original content")
    assert (sample.parent / "Imported" / "عکس.txt").exists()


def test_active_samba_and_container_mounts_are_blocked(sample, monkeypatch):
    monkeypatch.setattr(transfer, "run_cmd", lambda argv, **_: CmdResult(0, "active" if argv[0] == "systemctl" else "", ""))
    with pytest.raises(transfer.TransferError, match="Stop Samba"):
        plan_for(sample)

    def command(argv, **kwargs):
        if argv[0:2] == ["docker", "ps"]:
            return CmdResult(0, "container-id", "")
        return CmdResult(0, json.dumps([{"Mounts": [{"Source": str(sample.source)}]}]), "")

    monkeypatch.setattr(transfer, "run_cmd", command)
    with pytest.raises(transfer.TransferError, match="container references"):
        plan_for(sample)


@pytest.mark.parametrize(("state_overrides", "variant", "expected_error"), [
    ({}, "external", None),
    ({"ExitCode": 0}, "external", None),
    ({"Running": True, "Status": "running"}, "external", "backup_immich_running"),
    ({"ExitCode": 137}, "external", "backup_immich_stop_unconfirmed"),
    ({"OOMKilled": True}, "external", "backup_immich_stop_unconfirmed"),
    ({"Error": "daemon error"}, "external", "backup_immich_stop_unconfirmed"),
    ({"Restarting": True}, "external", "backup_immich_stop_unconfirmed"),
    ({}, "unknown_owner", "transfer_application_active"),
    ({}, "unknown_image", "transfer_application_active"),
    ({}, "non_backup", "transfer_application_active"),
    ({}, "destination", "transfer_application_active"),
])
def test_external_backup_only_accepts_a_verified_immich_sigterm_stop(
    sample, monkeypatch, state_overrides, variant, expected_error,
):
    stacks = sample.parent / "stacks"
    monkeypatch.setattr("app.services.stack_orchestrator.get_stacks_dir", lambda: stacks)
    sample.cfg.storage.live_path = str(sample.source.parent)
    sample.cfg.modules.immich.upload_subpath = sample.source.name
    app_folder = stacks / "immich"
    labels = {
        "com.docker.compose.project": "unrelated" if variant == "unknown_owner" else "immich",
        "com.docker.compose.project.working_dir": str(app_folder),
        "com.docker.compose.project.config_files": str(app_folder / "docker-compose.yml"),
    }
    container = {
        "Name": "/immich-server",
        "Config": {"Image": "other:latest" if variant == "unknown_image" else transfer.SERVER_IMAGE, "Labels": labels},
        "Mounts": [{"Source": str(sample.source), "Type": "bind", "Destination": "/data"}],
        "State": {"Running": False, "Status": "exited", "ExitCode": 143,
                  "OOMKilled": False, "Error": "", **state_overrides},
    }

    def command(argv, **kwargs):
        if argv[0] == "systemctl":
            return CmdResult(3, "inactive", "")
        return CmdResult(0, json.dumps([container]) if argv[1] == "inspect" else "container-id", "")

    monkeypatch.setattr(transfer, "run_cmd", command)
    source, destination = sample.source, sample.parent
    if variant == "destination":
        source, destination = destination, source
    kwargs = {"allow_stopped_containers": True, "external_backup_config": None if variant == "non_backup" else sample.cfg}
    if expected_error is None:
        transfer._idle(source, destination, **kwargs)
    else:
        with pytest.raises(transfer.TransferError) as err:
            transfer._idle(source, destination, **kwargs)
        assert err.value.code == expected_error


def test_nested_mount_and_unavailable_destination_are_blocked(sample, monkeypatch):
    monkeypatch.setattr(transfer, "current_mount_aliases", lambda: [{"target": str(sample.source / "nested")}])
    with pytest.raises(transfer.TransferError, match="nested mounted"):
        plan_for(sample)
    monkeypatch.setattr(transfer, "storage_pool_available", lambda *a, **k: False)
    with pytest.raises(transfer.TransferError, match="unavailable"):
        plan_for(sample)


@pytest.mark.skipif(os.name != "posix", reason="Linux links and special files")
def test_symlinks_and_fifos_are_rejected_without_following_or_blocking(sample):
    (sample.source / "link").symlink_to(sample.source / "عکس.txt")
    with pytest.raises(transfer.TransferError, match="Links"):
        plan_for(sample)
    (sample.source / "link").unlink()
    os.mkfifo(sample.source / "pipe")
    with pytest.raises(transfer.TransferError, match="Links"):
        plan_for(sample)


def test_owner_api_preview_confirmation_and_background_result(client, sample):
    client.post("/api/auth/setup", headers=CSRF_HEADERS, json={"username": "owner", "password": "long test passphrase"})
    body = {"source": str(sample.source), "destination_parent": str(sample.parent), "folder_name": "Imported"}
    preview = client.post("/api/storage/transfer/preview", headers=CSRF_HEADERS, json=body)
    assert preview.status_code == 200, preview.text
    assert "entries" not in preview.json() and "_source_fs" not in preview.json()
    body["version"] = preview.json()["version"]
    assert client.post("/api/storage/transfer/start", headers=CSRF_HEADERS, json=body).status_code == 400
    body["confirmed"] = True
    response = client.post("/api/storage/transfer/start", headers=CSRF_HEADERS, json=body)
    assert response.status_code == 200, response.text
    import time
    for _ in range(100):
        status = client.get(f"/api/operations/{response.json()['operation_id']}").json()
        if status["status"] != "running":
            break
        time.sleep(0.02)
    assert status["status"] == "succeeded", status
    assert status["result"]["verified"] and not status["result"]["source_deleted"]
    report = client.get(f"/api/storage/transfer/report/{response.json()['operation_id']}")
    assert report.status_code == 200
    assert len(report.json()["checksums"]) == 2
    assert report.headers["cache-control"] == "no-store"
    assert client.get("/api/operations/missing").status_code == 404
    assert client.get("/api/storage/transfer/report/missing").status_code == 404


def test_non_owner_cannot_preview_start_or_download_copy_reports(client, sample):
    client.post("/api/auth/setup", headers=CSRF_HEADERS, json={"username": "owner", "password": "long test passphrase"})
    added = client.post("/api/auth/admins", headers=CSRF_HEADERS, json={"username": "helper", "password": "another long password"})
    assert added.status_code == 200
    client.post("/api/auth/login", headers=CSRF_HEADERS, json={"username": "helper", "password": "another long password"})
    body = {"source": str(sample.source), "destination_parent": str(sample.parent), "folder_name": "Imported", "version": "test", "confirmed": True}
    for path in ("preview", "start"):
        assert client.post(f"/api/storage/transfer/{path}", headers=CSRF_HEADERS, json=body).status_code == 403
    assert client.get("/api/storage/transfer/report/missing").status_code == 403
    assert not (sample.parent / "Imported").exists()


def test_disk_identity_change_during_copy_is_not_reported_as_success(sample, monkeypatch):
    plan = plan_for(sample)
    original_location = sample.location

    def replaced_disk(path):
        location = original_location(path)
        if (sample.parent / "Imported").exists() and Path(path).is_relative_to(sample.parent):
            return {**location, "uuid": "different-disk"}
        return location

    monkeypatch.setattr(transfer, "filesystem_location", replaced_disk)
    with pytest.raises(transfer.TransferError, match="filesystem changed"):
        run_copy(sample, plan)
    assert (sample.source / "nested" / "video.bin").exists()


def test_filesystem_alias_cannot_copy_a_source_back_inside_itself(sample, monkeypatch):
    def aliased(path):
        location = sample.location(path)
        return {**location, "uuid": "one-filesystem", "path": "/Previous files"}

    monkeypatch.setattr(transfer, "filesystem_location", aliased)
    with pytest.raises(transfer.TransferError, match="filesystem alias"):
        plan_for(sample)
    assert not (sample.parent / "Imported").exists()
