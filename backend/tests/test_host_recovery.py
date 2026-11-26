import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.services import host_recovery as recovery, verified_transfer as transfer
from app.services import samba_identity
from app.services.verified_transfer import TransferError
from .test_verified_transfer import sample

pytestmark=pytest.mark.skipif(os.name!='posix',reason='Private native Linux recovery files')


@pytest.fixture
def staged(sample,monkeypatch):
    root=sample.source.parent/'Recovered';root.mkdir(mode=0o700)
    contents=root/'contents';contents.mkdir(mode=0o700)
    files={};sources={'CloudData':'/old/live/CloudData','AppData':'/old/live/appdata'}
    for key,source in sources.items():
        directory=contents/source.lstrip('/');directory.mkdir(parents=True)
        (directory/'empty').mkdir()
        file=directory/'document.bin';file.write_bytes((key+' data').encode()*1000)
        files[file.relative_to(contents).as_posix()]=hashlib.sha256(file.read_bytes()).hexdigest()
    secret=contents/'old/metadata/control.env';secret.parent.mkdir(parents=True);secret.write_text('private-control-not-copied')
    files[secret.relative_to(contents).as_posix()]=hashlib.sha256(secret.read_bytes()).hexdigest()
    for path in contents.rglob('*'):path.chmod(0o700 if path.is_dir() else 0o600)
    receipt=root/samba_identity.RECEIPT
    receipt.write_text(json.dumps({'format':1,'kind':'verified-encrypted-staging','files':files,'sources':sources,'samba_identity_file':None}));receipt.chmod(0o600)
    targets={key:str(sample.parent/key) for key in sources}
    return SimpleNamespace(**vars(sample),root=root,receipt=receipt,files=files,sources=sources,targets=targets)


def propose(staged):return recovery.preview(staged.cfg,str(staged.root),staged.targets)


def copy(staged,plan=None):
    return recovery.copy_data(staged.cfg,str(staged.root),staged.targets,(plan or propose(staged))['version'])


def test_preview_and_real_two_source_copy_keep_staging_and_live_settings(staged):
    before={name:(staged.root/'contents'/name).read_bytes() for name in staged.files}
    plan=propose(staged)
    assert plan['files']==2 and plan['verified_staging']
    assert not any(Path(path).exists() for path in staged.targets.values())
    result=copy(staged,plan)
    assert result['verified'] and not result['activation_performed'] and not result['users_modified']
    journal=json.loads(Path(result['journal_path']).read_text())
    assert journal['state']=='verified' and len(journal['copies'])==2
    for key,raw in staged.sources.items():
        target=Path(staged.targets[key]);assert (target/'empty').is_dir()
        assert (target/'document.bin').read_bytes()==before[raw.lstrip('/')+'/document.bin']
        assert target.stat().st_mode&0o077==0
    assert all((staged.root/'contents'/name).read_bytes()==data for name,data in before.items())
    assert not list(staged.parent.rglob('control.env'))
    with pytest.raises(TransferError,match='already exists'):propose(staged)


@pytest.mark.parametrize('attack',['corrupt','missing','extra','symlink','hardlink','public_file','public_directory','extra_root','receipt_redirect'])
def test_changed_or_untrusted_staging_refused_before_copy(staged,attack):
    file=staged.root/'contents'/next(iter(staged.files))
    if attack=='corrupt':file.write_bytes(b'corrupt')
    elif attack=='missing':file.unlink()
    elif attack=='extra':(file.parent/'unlisted').write_text('extra')
    elif attack=='symlink':file.unlink();file.symlink_to('/etc/passwd')
    elif attack=='hardlink':os.link(file,staged.source.parent/'linked-outside')
    elif attack=='public_file':file.chmod(0o644)
    elif attack=='public_directory':file.parent.chmod(0o755)
    elif attack=='extra_root':(staged.root/'unexpected').write_text('extra')
    else:
        retained=staged.receipt.with_suffix('.retained');staged.receipt.rename(retained);staged.receipt.symlink_to(retained)
    with pytest.raises((TransferError,OSError)):propose(staged)
    assert not any(Path(path).exists() for path in staged.targets.values())


@pytest.mark.parametrize('attack',['file_escape','noncanonical_source','overlapping_sources','missing_mapping','extra_mapping','overlapping_targets','redirected_target'])
def test_invalid_paths_sources_and_destination_maps_are_refused(staged,attack):
    doc=json.loads(staged.receipt.read_text())
    if attack=='file_escape':doc['files']['../escape']='a'*64
    elif attack=='noncanonical_source':doc['sources']['CloudData']='/old/live/../CloudData'
    elif attack=='overlapping_sources':doc['sources']['AppData']='/old/live/CloudData/child'
    elif attack=='missing_mapping':staged.targets.pop('AppData')
    elif attack=='extra_mapping':staged.targets['unknown']=str(staged.parent/'unknown')
    elif attack=='overlapping_targets':staged.targets['AppData']=staged.targets['CloudData']
    else:
        alias=staged.parent/'alias';alias.symlink_to(staged.parent,target_is_directory=True)
        staged.targets['AppData']=str(alias/'Fresh')
    staged.receipt.write_text(json.dumps(doc))
    with pytest.raises((TransferError,ValueError,OSError)):propose(staged)


def test_shared_filesystem_capacity_is_checked_for_all_sources(staged,monkeypatch):
    reserve=staged.cfg.storage.system_reserve_gb*transfer.GIB if staged.parent.stat().st_dev==Path(staged.parent.anchor).stat().st_dev else 0
    free=reserve+100*1024**2
    monkeypatch.setattr(transfer.shutil,'disk_usage',lambda _:SimpleNamespace(free=free))
    with pytest.raises(TransferError,match='all recovery sources'):propose(staged)
    assert not any(Path(path).exists() for path in staged.targets.values())


def test_combined_capacity_passes_when_all_sources_fit(staged,monkeypatch):
    reserve=staged.cfg.storage.system_reserve_gb*transfer.GIB if staged.parent.stat().st_dev==Path(staged.parent.anchor).stat().st_dev else 0
    free=reserve+200*1024**2
    monkeypatch.setattr(transfer.shutil,'disk_usage',lambda _:SimpleNamespace(free=free))
    assert propose(staged)['verified_staging']


def test_bind_alias_destinations_are_not_treated_as_independent(staged,monkeypatch):
    # Different parent spellings resolve to the same filesystem location.
    second=staged.parent/'Second';second.mkdir()
    staged.targets['AppData']=str(second/'CloudData')
    def location(path):
        if Path(path) in (staged.parent,second):return {**staged.location(staged.parent),'path':'/same'}
        return staged.location(path)
    monkeypatch.setattr(transfer,'filesystem_location',location)
    with pytest.raises(TransferError,match='filesystem alias'):propose(staged)


def test_stale_version_refuses_before_creating_destinations(staged):
    with pytest.raises(TransferError,match='conditions changed'):
        recovery.copy_data(staged.cfg,str(staged.root),staged.targets,'stale-version')
    assert not any(Path(path).exists() for path in staged.targets.values())


def test_partial_second_copy_failure_retains_first_copy_and_unconfirmed_journal(staged,monkeypatch):
    actual=transfer.execute_transfer;calls=0
    def interrupted(*args,**kwargs):
        nonlocal calls
        calls+=1
        if calls==2:raise OSError('injected write failure')
        return actual(*args,**kwargs)
    monkeypatch.setattr(transfer,'execute_transfer',interrupted)
    with pytest.raises(TransferError,match='not confirmed'):copy(staged)
    journals=list((recovery.state_dir()/'recoveries').glob('*.json'))
    journal=json.loads(journals[0].read_text())
    assert journal['state']=='unconfirmed' and len(journal['copies'])==1
    assert Path(staged.targets['AppData']).is_dir() and not Path(staged.targets['CloudData']).exists()
    assert recovery.verify_staging(str(staged.root))


def test_final_check_catches_earlier_copy_tampering(staged,monkeypatch):
    actual=transfer.execute_transfer;calls=0
    def tamper(*args,**kwargs):
        nonlocal calls
        result=actual(*args,**kwargs);calls+=1
        if calls==2:(Path(staged.targets['AppData'])/'document.bin').write_bytes(b'tampered')
        return result
    monkeypatch.setattr(transfer,'execute_transfer',tamper)
    with pytest.raises(TransferError,match='not confirmed'):copy(staged)
    assert json.loads(next((recovery.state_dir()/'recoveries').glob('*.json')).read_text())['state']=='unconfirmed'


def test_stopped_writer_guard_is_not_bypassed(staged,monkeypatch):
    from app.services.runner import CmdResult
    monkeypatch.setattr(transfer,'run_cmd',lambda argv,**kw:CmdResult(0,'active' if argv[0]=='systemctl' else '',''))
    with pytest.raises(TransferError,match='Stop Samba'):propose(staged)


def test_changed_target_filesystem_invalidates_reviewed_version(staged,monkeypatch):
    plan=propose(staged)
    def swapped(path):
        result=staged.location(path)
        if Path(path).is_relative_to(staged.parent):result={**result,'uuid':'different-disk'}
        return result
    monkeypatch.setattr(transfer,'filesystem_location',swapped)
    with pytest.raises(TransferError,match='conditions changed'):copy(staged,plan)
    assert not any(Path(path).exists() for path in staged.targets.values())


def test_control_metadata_change_during_copy_prevents_group_completion(staged,monkeypatch):
    actual=transfer.execute_transfer
    def changed(*args,**kwargs):
        result=actual(*args,**kwargs)
        (staged.root/'contents/old/metadata/control.env').write_text('changed control')
        return result
    monkeypatch.setattr(transfer,'execute_transfer',changed)
    with pytest.raises(TransferError,match='not confirmed'):copy(staged)
    assert json.loads(next((recovery.state_dir()/'recoveries').glob('*.json')).read_text())['state']=='unconfirmed'


def test_protected_data_guard_is_not_bypassed(staged,monkeypatch):
    from app.services.protected_storage import ProtectedDataError
    def protected(*a,**kw):raise ProtectedDataError('Protected data overlaps the target')
    monkeypatch.setattr(transfer,'assert_writable',protected)
    with pytest.raises(ProtectedDataError,match='Protected data'):propose(staged)
    assert not any(Path(path).exists() for path in staged.targets.values())


def test_late_change_to_first_dataset_during_final_dataset_verification_is_refused(staged,monkeypatch):
    actual=recovery._verify_copies;hash_file=transfer._hash_file
    def verify(*args):
        def changed(path,*hash_args):
            digest=hash_file(path,*hash_args)
            if Path(path)==Path(staged.targets['CloudData'])/'document.bin':
                (Path(staged.targets['AppData'])/'document.bin').write_bytes(b'late change')
            return digest
        monkeypatch.setattr(transfer,'_hash_file',changed)
        return actual(*args)
    monkeypatch.setattr(recovery,'_verify_copies',verify)
    with pytest.raises(TransferError,match='not confirmed'):copy(staged)
    assert json.loads(next((recovery.state_dir()/'recoveries').glob('*.json')).read_text())['state']=='unconfirmed'
