"""Storage planning and protection are tested without touching real disks."""

import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.config import HubConfig, load_config, save_config
from app.services import protected_storage as protection, storage_planner as planner
from app.services.backup_service import restore_archive_entry
from app.services.runner import CmdResult
from app.services.stack_orchestrator import prepare_storage_skeleton
from app.services.storage_preflight import prepare_raw_disk_safely
from .conftest import CSRF_HEADERS


@pytest.fixture
def disks(tmp_path, monkeypatch):
    base = tmp_path / "mnt"
    first, second, third = (base / name for name in ("first", "second", "third"))
    for path in (first, second, third):
        path.mkdir(parents=True)
    monkeypatch.setenv("SELFHOST_NAS_MNT_BASE", str(base))

    def location(raw):
        path = Path(raw).resolve()
        for root in (first, second, third):
            if path.is_relative_to(root):
                return {"uuid": root.name, "path": "/" + path.relative_to(root).as_posix().removeprefix("."), "mount": str(root), "fstype": "ext4"}
        return {"uuid": "os", "path": path.as_posix(), "mount": str(Path(path.anchor)), "fstype": "ext4"}

    monkeypatch.setattr(protection, "filesystem_location", location)
    monkeypatch.setattr("app.routers.storage.filesystem_location", location)
    monkeypatch.setattr("app.routers.wizard.filesystem_location", location)
    monkeypatch.setattr(protection, "current_mount_aliases", lambda: [])
    monkeypatch.setattr(planner, "filesystem_location", location)
    monkeypatch.setattr(planner, "_shares_os_filesystem", lambda path: not any(Path(path).is_relative_to(root) for root in (first, second, third)))
    monkeypatch.setattr(planner.shutil, "disk_usage", lambda path: SimpleNamespace(free=100 * planner.GIB))
    monkeypatch.setattr(planner, "resolve_physical_disks", lambda path: {"sdb"} if Path(path).is_relative_to(third) else {"sda"})
    monkeypatch.setattr(planner, "list_candidate_mounts", lambda: [{"target": str(path)} for path in (first, second, third)])
    return SimpleNamespace(first=first, second=second, third=third, location=location)


def empty_config():
    cfg = HubConfig()
    cfg.storage.live_path = ""
    cfg.storage.backup_path = ""
    cfg.modules.mirror_backup.enabled = False
    return cfg


def enroll(cfg, path):
    path.mkdir(parents=True, exist_ok=True)
    entry = protection.protect_existing_path(cfg, "Previous personal files", str(path))
    cfg.storage.protected_paths.append(entry)
    return entry


def test_plan_does_not_change_files_or_recommend_same_disk_mirror(disks, monkeypatch):
    monkeypatch.setattr(planner, "list_candidate_mounts", lambda: [{"target": str(disks.first)}, {"target": str(disks.second)}])
    before = sorted(str(path) for path in disks.first.parent.rglob("*"))
    plan = planner.build_storage_plan(empty_config(), str(disks.first))
    assert plan["selected"]["eligible"]
    assert not plan["mirror_recommended"] and plan["recommended_backup_path"] == ""
    assert not plan["automatically_moves_data"] and not plan["automatically_formats_disks"]
    assert sorted(str(path) for path in disks.first.parent.rglob("*")) == before


def test_plan_prefers_independent_backup_and_keeps_current_live_pool(disks):
    cfg = empty_config()
    cfg.app.wizard_completed = True
    cfg.storage.live_path = str(disks.second)
    plan = planner.build_storage_plan(cfg)
    assert plan["recommended_live_path"] == str(disks.second)
    assert plan["recommended_backup_path"] == str(disks.third)


def test_existing_application_data_is_not_automatically_adopted(disks):
    folder = disks.first / "CloudData"
    folder.mkdir()
    (folder / "photo.jpg").write_bytes(b"original photo")
    option = planner.inspect_option(empty_config(), str(disks.first))
    assert not option["eligible"]
    assert "existing_application_folders_need_review" in option["reasons"]
    assert (folder / "photo.jpg").read_bytes() == b"original photo"


def test_proposals_use_new_namespaces_and_keep_previous_files(disks):
    for root, name in ((disks.first, "SelfHost-NAS"), (disks.third, "SelfHost-NAS-Backups")):
        folder = root / name
        folder.mkdir()
        (folder / "photo.jpg").write_bytes(b"previous data")
    cfg = empty_config()
    plan = planner.build_storage_plan(cfg, str(disks.first / "SelfHost-NAS-2"))
    assert plan["selected"]["eligible"]
    assert plan["recommended_backup_root"] == str(disks.third / "SelfHost-NAS-Backups-2")
    assert not Path(plan["recommended_backup_root"]).exists()
    assert (disks.first / "SelfHost-NAS" / "photo.jpg").read_bytes() == b"previous data"
    with pytest.raises(ValueError, match="already contains"):
        planner.validate_backup_folder(cfg, str(disks.third), str(disks.third / "SelfHost-NAS-Backups"))


def test_new_live_namespace_is_created_only_when_parent_filesystem_is_ready(disks):
    cfg = empty_config()
    cfg.storage.live_path = str(disks.first / "SelfHost-NAS")
    with patch("app.services.stack_orchestrator.storage_pool_available", return_value=False):
        with pytest.raises(ValueError, match="not available"):
            prepare_storage_skeleton(cfg)
    assert not Path(cfg.storage.live_path).exists()
    def commands(args,**kwargs):
        return CmdResult(0 if args[0] in ('chown','chmod') else 1,'','')
    with patch("app.services.stack_orchestrator.storage_pool_available", return_value=True), patch("app.services.stack_orchestrator.run_cmd", side_effect=commands):
        prepare_storage_skeleton(cfg)
    assert (Path(cfg.storage.live_path) / "CloudData").is_dir()
    assert (Path(cfg.storage.live_path) / ".nas_pool_ready").is_file()
    import os
    if os.name=='posix':
        assert Path(cfg.storage.live_path).stat().st_mode&0o777==0o711


def test_stale_proposal_is_rejected_before_any_storage_writes(client, disks):
    client.post("/api/auth/setup", headers=CSRF_HEADERS, json={"username": "owner", "password": "long test passphrase"})
    with patch("app.routers.wizard.prepare_storage_skeleton") as create:
        response = client.post("/api/wizard/apply", headers=CSRF_HEADERS, json={"live_path": str(disks.first), "plan_version": "outdated"})
    assert response.status_code == 409
    create.assert_not_called()
    assert not load_config().app.wizard_completed


def test_protection_blocks_ancestors_children_and_filesystem_alias(disks, monkeypatch):
    cfg = empty_config()
    legacy = disks.first / "Legacy"
    entry = enroll(cfg, legacy)
    for target in (legacy, legacy / "new-file", disks.first):
        with pytest.raises(protection.ProtectedDataError):
            protection.assert_writable(cfg, target)
    protection.assert_writable(cfg, disks.first / "CloudData")
    alias = disks.second / "alias"
    original = disks.location
    monkeypatch.setattr(protection, "filesystem_location", lambda path: {"uuid": entry.filesystem_uuid, "path": "/Legacy/file", "mount": str(alias), "fstype": "ext4"} if Path(path).is_relative_to(alias) else original(path))
    with pytest.raises(protection.ProtectedDataError):
        protection.assert_writable(cfg, alias / "file")


def test_renamed_or_disconnected_protection_blocks_new_writes(disks):
    cfg = empty_config()
    legacy = disks.first / "Legacy"
    enroll(cfg, legacy)
    legacy.rename(disks.first / "Renamed")
    with pytest.raises(protection.ProtectedDataError, match="missing, renamed"):
        protection.assert_writable(cfg, disks.second / "new-data")


def test_scope_guard_runs_before_skeleton_or_restore_writes(disks):
    cfg = empty_config()
    protected = disks.first / "CloudData"
    enroll(cfg, protected)
    cfg.storage.live_path = str(disks.first)
    with pytest.raises(protection.ProtectedDataError):
        prepare_storage_skeleton(cfg)
    assert not (disks.first / "appdata").exists()
    assert not (disks.first / ".nas_pool_ready").exists()


def test_restore_does_not_overwrite_protected_personal_files(disks):
    cfg = empty_config()
    legacy = disks.first / "Legacy"
    enroll(cfg, legacy)
    (legacy / "photo.jpg").write_bytes(b"keep")
    cfg.storage.live_path = str(disks.first)
    cfg.modules.mirror_backup.backup_root = str(disks.third / "backups")
    archive = Path(cfg.modules.mirror_backup.backup_root) / "_Deleted_Archive" / "CloudData" / "2026-11-21" / "Legacy"
    archive.mkdir(parents=True)
    (archive / "photo.jpg").write_bytes(b"old version")
    with pytest.raises(protection.ProtectedDataError):
        restore_archive_entry(cfg, "CloudData", "2026-11-21", "Legacy/photo.jpg", "original")
    assert (legacy / "photo.jpg").read_bytes() == b"keep"


def test_unknown_protected_filesystem_blocks_raw_disk_preparation(disks, cfg_env):
    cfg = empty_config()
    enroll(cfg, disks.first / "Legacy")
    save_config(cfg)
    topology = {"drives": [{"dev_path": "/dev/sdb", "hosts_os": False, "is_raw": True, "volumes": []}], "volumes": []}
    with patch("app.services.storage_preflight.inspect_disk_topology", return_value=topology), patch("app.services.storage_preflight.run_cmd") as command:
        with pytest.raises(protection.ProtectedDataError):
            prepare_raw_disk_safely("/dev/sdb", "data", "sdb", True)
    command.assert_not_called()


def test_pool_replacement_is_detected_even_without_protected_folders(disks):
    cfg = empty_config()
    cfg.storage.live_path = str(disks.first)
    cfg.storage.live_filesystem_uuid = "original-disk"
    with pytest.raises(protection.StorageIdentityError):
        protection.validate_managed_scopes(cfg)


def test_nested_mount_cannot_expose_protected_data_to_a_writer(disks, monkeypatch):
    cfg = empty_config()
    enroll(cfg, disks.first / "Legacy")
    cloud = disks.second / "CloudData"
    monkeypatch.setattr(protection, "current_mount_aliases", lambda: [{"target": str(cloud / "alias"), "source": "/dev/sda1[/Legacy]", "uuid": "first"}])
    with pytest.raises(protection.ProtectedDataError, match="nested mount"):
        protection.assert_writable(cfg, cloud)


def test_real_identity_parser_handles_bind_mount_prefix(tmp_path):
    import json
    # Bypass the metadata fixture: exercise the actual findmnt response parser.
    path = tmp_path / "alias"
    path.mkdir()
    output = {"filesystems": [{"target": str(path), "source": "/dev/sda1[/Legacy]", "uuid": "disk-uuid", "fstype": "ext4"}]}
    with patch.object(protection, "run_cmd", return_value=CmdResult(0, json.dumps(output), "")):
        location = protection.filesystem_location(path / "photo.jpg")
    assert location["uuid"] == "disk-uuid"
    assert location["path"] == "/Legacy/photo.jpg"


@pytest.mark.skipif(os.name != "posix", reason="Linux single-disk path convention")
def test_single_disk_proposal_reserves_os_headroom(disks, monkeypatch):
    monkeypatch.setattr(planner.shutil, "disk_usage", lambda path: SimpleNamespace(free=18 * planner.GIB))
    option = planner.inspect_option(empty_config(), "/srv/selfhost-nas", single_disk=True)
    assert not option["eligible"]
    assert option["usable_bytes"] == 3 * planner.GIB
    assert "insufficient_free_space" in option["reasons"]


def test_owner_enrollment_and_confirmed_removal_preserve_files(client, disks):
    client.post("/api/auth/setup", headers=CSRF_HEADERS, json={"username": "owner", "password": "long test passphrase"})
    legacy = disks.first / "Legacy"
    legacy.mkdir()
    photo = legacy / "photo.jpg"
    photo.write_bytes(b"personal photo")
    response = client.post("/api/storage/protected", headers=CSRF_HEADERS, json={"label": "Old files", "path": str(legacy)})
    assert response.status_code == 200, response.text
    entry = response.json()["item"]
    assert client.get("/api/storage/protected").json()["items"][0]["identity_confirmed"]
    denied = client.request("DELETE", f"/api/storage/protected/{entry['id']}", headers=CSRF_HEADERS, json={"confirmed": False, "path": str(legacy)})
    assert denied.status_code == 400
    removed = client.request("DELETE", f"/api/storage/protected/{entry['id']}", headers=CSRF_HEADERS, json={"confirmed": True, "path": str(legacy)})
    assert removed.status_code == 200 and removed.json()["files_deleted"] is False
    assert photo.read_bytes() == b"personal photo"


def test_folder_browser_rejects_escape_from_data_roots(client, disks):
    client.post("/api/auth/setup", headers=CSRF_HEADERS, json={"username": "owner", "password": "long test passphrase"})
    with patch("app.routers.storage.list_candidate_mounts", return_value=[{"target": str(disks.first)}]):
        assert client.get("/api/storage/folders", params={"path": str(disks.first.parent)}).status_code == 400
        assert client.get("/api/storage/folders", params={"path": str(disks.first)}).status_code == 200
