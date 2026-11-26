import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.services import recovery_ownership as ownership,samba_identity as identity,verified_transfer as transfer
from app.services.runner import CmdResult
from app.services.verified_transfer import TransferError
from .test_host_recovery import staged
from .test_samba_identity import snapshot
from .test_verified_transfer import sample

pytestmark=pytest.mark.skipif(os.name!='posix',reason='Native private ownership support')
root_only=pytest.mark.skipif(os.name!='posix' or os.geteuid()!=0,reason='Actual chown requires Linux root; native root runs cover it')


@pytest.fixture
def owned(staged,monkeypatch):
    contents=staged.root/'contents';cloud=contents/staged.sources['CloudData'].lstrip('/')
    home=cloud/'fixtureuser';home.mkdir(mode=0o700)
    (home/'nested').mkdir(mode=0o700)
    (home/'nested/photo.bin').write_bytes(b'private original'*500);(home/'nested/photo.bin').chmod(0o600)
    doc=snapshot();doc['shares']={'fixtureuser':{'name':'fixtureuser','path':staged.sources['CloudData']+'/fixtureuser','valid_users':['fixtureuser'],'guest_ok':False,'read_only':False,'extra_lines':['# managed private home']},'LegacyShared':{'name':'LegacyShared'}}
    credential=contents/'old/metadata'/identity.SNAPSHOT;credential.write_bytes(identity.encode(doc));credential.chmod(0o600)
    receipt=json.loads(staged.receipt.read_text());receipt['samba_identity_file']=credential.relative_to(contents).as_posix()
    receipt['files']={p.relative_to(contents).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in contents.rglob('*') if p.is_file()}
    staged.receipt.write_text(json.dumps(receipt))
    target={'name':'recovereduser','uid':1501,'gid':1501,'shell':'/usr/sbin/nologin','groups':['recovereduser'],'unix_password_locked':True}
    monkeypatch.setattr(ownership,'_target',lambda name:dict(target))
    return SimpleNamespace(**vars(staged),doc=doc,credential=credential,target=target,bindings={'fixtureuser':'recovereduser'},name='Prepared')


def update_snapshot(owned):
    owned.credential.write_bytes(identity.encode(owned.doc))
    receipt=json.loads(owned.receipt.read_text());receipt['files'][owned.credential.relative_to(owned.root/'contents').as_posix()]=hashlib.sha256(owned.credential.read_bytes()).hexdigest()
    owned.receipt.write_text(json.dumps(receipt))


def propose(owned):return ownership.preview(owned.cfg,str(owned.root),str(owned.parent),owned.name,owned.bindings)


def prepare(owned,plan=None):return ownership.prepare(owned.cfg,str(owned.root),str(owned.parent),owned.name,owned.bindings,(plan or propose(owned))['version'])


def test_private_policy_preview_is_explicit_and_never_exposes_credentials(owned):
    plan=propose(owned)
    assert plan['private_homes']['fixtureuser']['uid']==1501
    assert plan['unhandled_shares']==['LegacyShared']
    assert plan['normalized_private_policy'] and not plan['original_arbitrary_acls_restored']
    assert not plan['access_enabled'] and not plan['accounts_modified']
    assert 'nt_hash' not in json.dumps(plan) and 'A'*32 not in json.dumps(plan)
    assert not (owned.parent/owned.name).exists()


def test_managed_samba_private_directives_are_normalized_not_replayed(owned):
    owned.doc['shares']['fixtureuser']['extra_lines']=['create mask = 0775','directory mask = 0775','force user = fixtureuser']
    update_snapshot(owned)
    plan=propose(owned)
    assert plan['normalized_private_policy'] and not plan['access_enabled']
    assert plan['private_homes']['fixtureuser']['target']=='recovereduser'


@pytest.mark.parametrize('attack',['guest','multiple_users','readonly','force_user','redirect_path','missing_home','missing_account_map','duplicate_uid','writable_parent'])
def test_unsupported_policy_and_ambiguous_ownership_refused_before_writes(owned,attack):
    share=owned.doc['shares']['fixtureuser']
    if attack=='guest':share['guest_ok']=True
    elif attack=='multiple_users':share['valid_users']=['fixtureuser','another']
    elif attack=='readonly':share['read_only']=True
    elif attack=='force_user':share['extra_lines']=['force user = root']
    elif attack=='redirect_path':share['path']='/other/private'
    elif attack=='missing_home':share['path']=owned.sources['CloudData']+'/missing'
    elif attack=='missing_account_map':owned.bindings.clear()
    elif attack=='writable_parent':owned.parent.chmod(0o777)
    else:
        second={**owned.doc['accounts'][0],'name':'anotheruser','uid':1600};owned.doc['accounts'].append(second)
        owned.doc['shares']['anotheruser']={**share,'name':'anotheruser','path':owned.sources['CloudData']+'/anotheruser','valid_users':['anotheruser']}
        owned.bindings['anotheruser']='otheruser'
    update_snapshot(owned)
    with pytest.raises((TransferError,OSError)):propose(owned)
    assert not (owned.parent/owned.name).exists()


@pytest.fixture
def linux_identity(monkeypatch):
    import pwd,grp
    account=SimpleNamespace(pw_uid=1501,pw_gid=1501,pw_shell='/usr/sbin/nologin')
    primary=SimpleNamespace(gr_name='recovereduser')
    monkeypatch.setattr(pwd,'getpwnam',lambda _:account);monkeypatch.setattr(grp,'getgrgid',lambda _:primary)
    monkeypatch.setattr(os,'getgrouplist',lambda *a:[1501])
    monkeypatch.setattr(ownership,'run_cmd',lambda *a,**k:CmdResult(0,'recovereduser:!:1:0:99999:7:::\n',''))
    return account,primary


def test_locked_unprivileged_linux_target_is_bound_by_current_numeric_ids(linux_identity):
    assert ownership._target('recovereduser')['uid']==1501


@pytest.mark.parametrize('attack',['primary_admin','service_uid','shared_primary','shell','supplementary_group','unlocked_password','unreadable_shadow'])
def test_unsafe_target_accounts_are_refused_without_password_output(linux_identity,monkeypatch,attack):
    account,primary=linux_identity
    if attack=='primary_admin':account.pw_uid=1000
    elif attack=='service_uid':account.pw_uid=999
    elif attack=='shared_primary':primary.gr_name='docker'
    elif attack=='shell':account.pw_shell='/bin/bash'
    elif attack=='supplementary_group':
        import grp
        monkeypatch.setattr(os,'getgrouplist',lambda *a:[1501,999])
        monkeypatch.setattr(grp,'getgrgid',lambda gid:SimpleNamespace(gr_name='recovereduser' if gid==1501 else 'sudo'))
    else:monkeypatch.setattr(ownership,'run_cmd',lambda *a,**k:CmdResult(0 if attack=='unlocked_password' else 2,'recovereduser:$secret-hash:1:0:99999:7:::\n','sensitive'))
    with pytest.raises(TransferError) as error:ownership._target('recovereduser')
    assert '$secret-hash' not in str(error.value) and 'sensitive' not in str(error.value)


@root_only
def test_real_chown_prepares_only_fresh_private_copies_behind_root_gate(owned):
    original={p:p.read_bytes() for p in (owned.root/'contents').rglob('*') if p.is_file()}
    result=prepare(owned);workspace=Path(result['workspace'])
    assert result['ownership_prepared'] and not result['access_enabled']
    assert workspace.stat().st_uid==0 and workspace.stat().st_mode&0o777==0o700
    private=workspace/'data/fixtureuser'
    for p in [private,*private.rglob('*')]:
        assert p.stat().st_uid==1501 and p.stat().st_gid==1501
        assert p.stat().st_mode&0o777==(0o700 if p.is_dir() else 0o600)
    assert (workspace/'data/document.bin').stat().st_uid==0
    assert all(p.read_bytes()==data for p,data in original.items())
    journal=json.loads(Path(result['journal_path']).read_text())
    assert journal['state']=='verified_private' and journal['operation_id']
    with pytest.raises(TransferError,match='already exists'):propose(owned)


@root_only
def test_ownership_failure_keeps_partial_workspace_inaccessible(owned,monkeypatch):
    actual=ownership._set_owner;calls=0
    def interrupted(*a):
        nonlocal calls
        calls+=1
        if calls==3:raise OSError('injected chown failure')
        actual(*a)
    monkeypatch.setattr(ownership,'_set_owner',interrupted)
    with pytest.raises(TransferError,match='not confirmed'):prepare(owned)
    workspace=owned.parent/owned.name
    assert workspace.stat().st_uid==0 and workspace.stat().st_mode&0o777==0o700
    assert json.loads(next((ownership.state_dir()/'recoveries').glob('*.ownership.json')).read_text())['state']=='unconfirmed'


@root_only
def test_target_uid_change_invalidates_preview_without_creating_workspace(owned,monkeypatch):
    plan=propose(owned)
    monkeypatch.setattr(ownership,'_target',lambda _:dict(owned.target,uid=1700))
    with pytest.raises(TransferError,match='conditions changed'):prepare(owned,plan)
    assert not (owned.parent/owned.name).exists()


@root_only
def test_inherited_extended_attributes_are_removed_from_new_copies(owned,monkeypatch):
    actual=transfer.execute_transfer
    def inherited(*a,**kw):
        result=actual(*a,**kw)
        os.setxattr(Path(result['destination'])/'fixtureuser/nested/photo.bin','user.ownership-test',b'untrusted')
        return result
    monkeypatch.setattr(transfer,'execute_transfer',inherited)
    result=prepare(owned)
    assert not os.listxattr(Path(result['workspace'])/'data/fixtureuser/nested/photo.bin')


@root_only
def test_symlink_swap_cannot_chown_a_file_outside_the_prepared_copy(owned,monkeypatch):
    sentinel=owned.source.parent/'outside-sentinel';sentinel.write_bytes(b'must remain unchanged');sentinel.chmod(0o600)
    before=sentinel.stat();actual=ownership._open_entry
    def redirected(fd,relative,directory):
        if relative.endswith('photo.bin'):
            path=owned.parent/owned.name/relative;path.unlink();path.symlink_to(sentinel)
        return actual(fd,relative,directory)
    monkeypatch.setattr(ownership,'_open_entry',redirected)
    with pytest.raises(TransferError,match='not confirmed'):prepare(owned)
    after=sentinel.stat()
    assert (after.st_uid,after.st_gid,after.st_mode)==(before.st_uid,before.st_gid,before.st_mode)
    assert sentinel.read_bytes()==b'must remain unchanged'
    assert (owned.parent/owned.name).stat().st_mode&0o777==0o700


@root_only
def test_private_copy_verification_is_readonly_and_not_activation(owned):
    result=prepare(owned);journal=Path(result['journal_path']);workspace=Path(result['workspace'])
    before={p:(p.read_bytes(),p.stat().st_mode,p.stat().st_uid,p.stat().st_gid) for p in [journal,*workspace.rglob('*')] if p.is_file()}
    checked=ownership.verify(str(owned.root),str(journal))
    assert checked['ownership_verified'] and not checked['access_enabled'] and not checked['activation_authorized']
    assert checked['private_homes']==result['private_homes']
    assert all((p.read_bytes(),p.stat().st_mode,p.stat().st_uid,p.stat().st_gid)==value for p,value in before.items())
    assert workspace.stat().st_mode&0o777==0o700


@root_only
@pytest.mark.parametrize('attack',['content','extra_file','missing_directory','public_file','wrong_owner','hardlink','symlink','attribute','open_gate','extra_workspace_file','changed_uid','wrong_filesystem','failed_operation','missing_receipt_binding','wrong_receipt','partial_journal','mapping','workspace_identity','journal_hardlink'])
def test_private_copy_verifier_refuses_changed_content_access_or_provenance(owned,monkeypatch,attack):
    result=prepare(owned);journal=Path(result['journal_path']);workspace=Path(result['workspace']);photo=workspace/'data/fixtureuser/nested/photo.bin'
    if attack=='content':photo.write_bytes(b'corrupt')
    elif attack=='extra_file':(photo.parent/'unlisted').write_bytes(b'extra')
    elif attack=='missing_directory':(workspace/'data/empty').rmdir()
    elif attack=='public_file':photo.chmod(0o644)
    elif attack=='wrong_owner':os.chown(photo,1700,1700)
    elif attack=='hardlink':os.link(photo,owned.parent/'linked-outside')
    elif attack=='symlink':photo.unlink();photo.symlink_to('/etc/passwd')
    elif attack=='attribute':os.setxattr(photo,'user.invalid',b'untrusted')
    elif attack=='open_gate':workspace.chmod(0o711)
    elif attack=='extra_workspace_file':(workspace/'unexpected').write_bytes(b'extra')
    elif attack=='changed_uid':monkeypatch.setattr(ownership,'_target',lambda _:dict(owned.target,uid=1700))
    elif attack=='wrong_filesystem':monkeypatch.setattr(transfer,'filesystem_location',lambda _:{'uuid':'replacement'})
    elif attack=='failed_operation':monkeypatch.setattr(ownership,'read_operation',lambda _:{'kind':'storage','status':'failed','needs_review':True})
    elif attack=='journal_hardlink':os.link(journal,owned.parent/'journal-alias')
    else:
        doc=json.loads(journal.read_text())
        if attack=='missing_receipt_binding':doc.pop('source_receipt_sha256')
        elif attack=='wrong_receipt':doc['source_receipt_sha256']='0'*64
        elif attack=='partial_journal':doc['state']='preparing'
        elif attack=='mapping':doc['proposal']['private_homes']['fixtureuser']['target']='root'
        else:doc['workspace_identity']=[0,0]
        journal.write_bytes(identity.encode(doc))
    with pytest.raises((TransferError,OSError)):ownership.verify(str(owned.root),str(journal))
    assert owned.root.exists() and workspace.exists()


@root_only
def test_private_verifier_rehashes_even_when_recorded_metadata_appears_current(owned):
    result=prepare(owned);journal=Path(result['journal_path']);workspace=Path(result['workspace'])
    (workspace/'data/fixtureuser/nested/photo.bin').write_bytes(b'corrupt')
    doc=json.loads(journal.read_text());doc['entries']=transfer.inventory(workspace/'data');journal.write_bytes(identity.encode(doc))
    with pytest.raises(TransferError,match='content'):ownership.verify(str(owned.root),str(journal))


@root_only
@pytest.mark.parametrize('attack',['early_file','staging','journal','operation','extra_workspace'])
def test_private_verifier_refuses_changes_during_final_checks(owned,monkeypatch,attack):
    result=prepare(owned);journal=Path(result['journal_path']);workspace=Path(result['workspace'])
    actual=ownership._target;calls=0
    def changed(name):
        nonlocal calls
        value=actual(name);calls+=1
        if calls==2:
            if attack=='early_file':(workspace/'data/document.bin').write_bytes(b'late modification')
            elif attack=='staging':(owned.root/'contents'/owned.sources['AppData'].lstrip('/')/'document.bin').write_bytes(b'changed source')
            elif attack=='journal':journal.write_bytes(journal.read_bytes()+b' ')
            elif attack=='extra_workspace':(workspace/'late').write_bytes(b'extra')
            else:monkeypatch.setattr(ownership,'read_operation',lambda _:{'kind':'storage','status':'failed','needs_review':True})
        return value
    monkeypatch.setattr(ownership,'_target',changed)
    with pytest.raises((TransferError,OSError)):ownership.verify(str(owned.root),str(journal))
