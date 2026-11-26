import json
import os
import pytest
from app.services import mirror_status as mirror


def snapshots(root,generation=None):
    suffix='-'+generation['run_id'] if generation else ''
    artifacts={}
    for folder,name in (('System_Configs','system-configs-2026-11-22'+suffix+'.tar.gz'),('Immich_DB','immich-postgres-2026-11-22'+suffix+'.sql.gz')):
        target=root/folder/name
        target.parent.mkdir(parents=True,exist_ok=True)
        target.write_bytes(b'synthetic snapshot')
        artifacts[folder]=target
    return artifacts


def test_legacy_and_interrupted_generation_are_not_verified(tmp_path):
    snapshots(tmp_path)
    assert mirror.verified_generation(tmp_path,True) is None
    generation=mirror.begin(tmp_path)
    assert mirror.verified_generation(tmp_path,True) is None
    mirror.complete(tmp_path,generation,True,snapshots(tmp_path,generation))
    assert mirror.verified_generation(tmp_path,True)
    mirror.begin(tmp_path)
    assert mirror.verified_generation(tmp_path,True) is None


@pytest.mark.parametrize('change',['database','config','missing','requirement'])
def test_artifact_change_invalidates_completion(tmp_path,change):
    generation=mirror.begin(tmp_path)
    artifacts=snapshots(tmp_path,generation)
    mirror.complete(tmp_path,generation,True,artifacts)
    if change=='database':next((tmp_path/'Immich_DB').iterdir()).write_bytes(b'different')
    elif change=='config':next((tmp_path/'System_Configs').iterdir()).write_bytes(b'different')
    elif change=='missing':next((tmp_path/'Immich_DB').iterdir()).unlink()
    assert mirror.verified_generation(tmp_path,change!='requirement') is None


def test_missing_required_snapshot_never_publishes_complete_marker(tmp_path):
    generation=mirror.begin(tmp_path)
    with pytest.raises(RuntimeError,match='missing'):
        mirror.complete(tmp_path,generation,False,{})
    assert mirror.verified_generation(tmp_path,False) is None


def test_backwards_clock_binds_this_runs_artifacts_instead_of_future_dated_history(tmp_path):
    previous=snapshots(tmp_path)
    for path in previous.values():os.utime(path,(2_100_000_000,2_100_000_000))
    generation=mirror.begin(tmp_path)
    current=snapshots(tmp_path,generation)
    for path in current.values():
        path.write_bytes(b'current-run snapshot')
        os.utime(path,(1000,1000))
    mirror.complete(tmp_path,generation,True,current)
    token,selected=mirror.verified_snapshot(tmp_path,True)
    assert token and selected==current
    for path in previous.values():path.write_bytes(b'old unrelated artifact damaged')
    assert mirror.verified_generation(tmp_path,True)==token


def test_snapshot_from_another_run_cannot_complete_current_generation(tmp_path):
    old=mirror.begin(tmp_path)
    previous=snapshots(tmp_path,old)
    current=mirror.begin(tmp_path)
    with pytest.raises(RuntimeError,match='missing or redirected'):
        mirror.complete(tmp_path,current,True,previous)
    assert mirror.verified_generation(tmp_path,True) is None


def test_stale_worker_cannot_publish_over_another_generation(tmp_path):
    old=mirror.begin(tmp_path)
    artifacts=snapshots(tmp_path,old)
    current=mirror.begin(tmp_path)
    with pytest.raises(RuntimeError,match='generation changed'):
        mirror.complete(tmp_path,old,True,artifacts)
    assert json.loads((tmp_path/mirror.MARKER).read_bytes())==current


def test_old_format_one_record_remains_readable(tmp_path):
    import hashlib
    paths=snapshots(tmp_path)
    record={'format':1,'state':'complete','photo_database_required':True,
            'artifacts':{str(path.relative_to(tmp_path)):hashlib.sha256(path.read_bytes()).hexdigest() for path in paths.values()}}
    (tmp_path/mirror.MARKER).write_text(json.dumps(record))
    assert mirror.verified_snapshot(tmp_path,True)[1]==paths


@pytest.mark.skipif(os.name!='posix',reason='Linux durability failure injection')
def test_snapshot_sync_failure_never_marks_generation_complete(tmp_path,monkeypatch):
    generation=mirror.begin(tmp_path)
    paths=snapshots(tmp_path,generation)
    def failed(_):raise OSError('injected storage sync failure')
    monkeypatch.setattr(mirror.os,'fsync',failed)
    with pytest.raises(OSError,match='storage sync failure'):
        mirror.complete(tmp_path,generation,True,paths)
    assert json.loads((tmp_path/mirror.MARKER).read_bytes())==generation
    assert mirror.verified_generation(tmp_path,True) is None
