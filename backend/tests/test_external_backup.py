import json
from pathlib import Path

import pytest

from app.services import external_backup as external
from app.services import verified_transfer as transfer
from .test_verified_transfer import sample  # Shared synthetic disks, no real mounts.
from .conftest import CSRF_HEADERS


@pytest.fixture
def backup(sample, monkeypatch):
    sample.cfg.modules.immich.enabled = False
    monkeypatch.setattr(external, "selected_sources", lambda _: {"CloudData": sample.source})
    monkeypatch.setattr(external, "_control_files", lambda: {})
    monkeypatch.setattr(external, "data_roots", lambda: [sample.source.parent, sample.parent])
    monkeypatch.setattr(external, "filesystem_location", sample.location)
    monkeypatch.setattr(external, "resolve_physical_disks", lambda path: {"usb"} if Path(path).is_relative_to(sample.parent) else {"system"})
    return sample


def create(backup):
    plan = external.preview_external(backup.cfg, str(backup.parent), "NAS-Backup")
    return external.create_external(backup.cfg, str(backup.parent), "NAS-Backup", plan["version"])


def test_external_backup_roundtrip_and_originals_retained(backup):
    plan = external.preview_external(backup.cfg, str(backup.parent), "NAS-Backup")
    assert plan["independent_disk"] and not plan["encrypted"]
    assert not (backup.parent / "NAS-Backup").exists()
    result = create(backup)
    bundle = Path(result["destination"])
    assert external.verify_external(bundle)["verified"]
    assert (bundle / "data" / "CloudData" / "عکس.txt").read_bytes() == (backup.source / "عکس.txt").read_bytes()
    restored_plan = transfer.build_transfer_plan(backup.cfg, str(bundle), str(backup.source.parent), "Recovered", allow_stopped_containers=True)
    restored = external.restore_external(backup.cfg, str(bundle), str(backup.source.parent), "Recovered", restored_plan["version"])
    assert restored["staged_only"] and not restored["live_configuration_changed"]
    assert external.verify_external(Path(restored["destination"]))["verified"]


def test_same_physical_disk_is_refused_even_on_another_partition(backup, monkeypatch):
    monkeypatch.setattr(external, "resolve_physical_disks", lambda _: {"same-disk"})
    with pytest.raises(transfer.TransferError, match="physically separate"):
        external.preview_external(backup.cfg, str(backup.parent), "NAS-Backup")
    assert not (backup.parent / "NAS-Backup").exists()


@pytest.mark.parametrize("change", ["corrupt", "missing", "extra", "incomplete"])
def test_external_verification_refuses_changed_or_incomplete_bundles(backup, change):
    bundle = Path(create(backup)["destination"])
    file = bundle / "data" / "CloudData" / "عکس.txt"
    if change == "corrupt":
        file.write_bytes(b"bad content")
    elif change == "missing":
        file.unlink()
    elif change == "extra":
        (bundle / "unexpected.txt").write_text("extra")
    else:
        (bundle / external.MANIFEST).unlink()
    with pytest.raises((ValueError, OSError)):
        external.verify_external(bundle)
    assert (backup.source / "عکس.txt").read_bytes().startswith(b"original")


def test_failed_database_dump_never_publishes_complete_manifest(backup, monkeypatch):
    plan = external.preview_external(backup.cfg, str(backup.parent), "NAS-Backup")
    def with_db(*args, **kwargs):
        import copy
        value = copy.deepcopy(plan)
        value["_database"] = {"container": "test-db"}
        return value

    monkeypatch.setattr(external, "preview_external", with_db)
    monkeypatch.setattr(external, "_database_identity", lambda _: {"container": "test-db"})
    def fail_dump(*args):
        raise RuntimeError("injected database failure")
    monkeypatch.setattr(external, "create_postgres_dump", fail_dump)
    with pytest.raises(transfer.TransferError, match="database failure"):
        external.create_external(backup.cfg, str(backup.parent), "NAS-Backup", plan["version"])
    assert not (backup.parent / "NAS-Backup" / external.MANIFEST).exists()


def test_external_start_requires_plaintext_acknowledgement(client, backup, monkeypatch):
    client.post("/api/auth/setup", headers=CSRF_HEADERS, json={"username": "owner", "password": "long test passphrase"})
    response = client.post("/api/backups/external/start", headers=CSRF_HEADERS, json={"parent": str(backup.parent), "name": "NAS-Backup", "version": "test", "confirmed": True})
    assert response.status_code == 400
    assert not (backup.parent / "NAS-Backup").exists()
    def unavailable(*args, **kwargs):
        raise transfer.TransferError("Disk cannot be confirmed", "external_independent_disk_required")
    monkeypatch.setattr("app.routers.backups.preview_external", unavailable)
    preview = client.post("/api/backups/external/preview", headers=CSRF_HEADERS, json={"parent": str(backup.parent)})
    assert preview.status_code == 400 and preview.json()["code"] == "external_independent_disk_required"


@pytest.mark.parametrize("invalid_root", [True, False])
def test_untrusted_manifest_types_produce_a_controlled_error(backup, invalid_root):
    bundle = Path(create(backup)["destination"])
    manifest = bundle / external.MANIFEST
    value = [] if invalid_root else {"format": 1, "complete": True, "files": {}, "directories": [{}]}
    manifest.write_text(json.dumps(value))
    with pytest.raises(transfer.TransferError):
        external.verify_external(bundle)


def test_disabled_modules_do_not_silently_omit_existing_user_data(tmp_path):
    from app.config import HubConfig
    cfg=HubConfig()
    cfg.storage.live_path=str(tmp_path)
    cfg.storage.pc_data_path=''
    for key in ('immich','samba','filebrowser'):
        getattr(cfg.modules,key).enabled=False
    for folder in ('CloudData','appdata','immich/upload'):
        target=tmp_path/folder
        target.mkdir(parents=True)
        (target/'retained-data.txt').write_text('must be backed up')
    assert set(external.selected_sources(cfg))=={'CloudData','AppData','Immich'}


def test_photo_database_mount_must_match_the_selected_library(tmp_path,monkeypatch):
    from app.config import HubConfig
    from app.services.runner import CmdResult
    cfg=HubConfig()
    cfg.storage.live_path=str(tmp_path)
    row={'Image':'fixture-image','State':{'Running':True},'Mounts':[{'Type':'bind','Source':'/different-library/pgdata','Destination':'/var/lib/postgresql/data'}]}
    monkeypatch.setattr(external,'run_cmd',lambda *a,**kw: CmdResult(0,json.dumps([row]),''))
    with pytest.raises(transfer.TransferError,match='storage mount'):
        external._database_identity(cfg)


def test_retained_immich_library_requires_an_explicit_files_only_choice(backup, monkeypatch):
    cfg = backup.cfg
    cfg.storage.live_path = str(backup.source.parent)
    upload = backup.source.parent / cfg.modules.immich.upload_subpath
    upload.mkdir(parents=True)
    (upload / "photo.bin").write_bytes(b"synthetic photo")
    from app.services.runner import CmdResult
    monkeypatch.setattr(external, "selected_sources", lambda _: {"Immich": upload})
    monkeypatch.setattr(external, "run_cmd", lambda *args, **kwargs: CmdResult(1, "", "missing database"))
    with pytest.raises(transfer.TransferError, match="files-only"):
        external.preview_external(cfg, str(backup.parent), "NAS-Backup")
    partial = external.preview_external(cfg, str(backup.parent), "NAS-Backup", files_only=True)
    assert partial["backup_coverage"] == "immich_files_only"
    outcome = external.create_external(cfg, str(backup.parent), "NAS-Backup", partial["version"], files_only=True)
    assert outcome["verified"] and outcome["backup_coverage"] == "immich_files_only"
    assert not outcome["database_included"]
