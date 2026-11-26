import copy
import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace
import pytest

from app.config import HubConfig
from app.services import samba_identity as identity
from app.services.runner import CmdResult
from app.services.verified_transfer import TransferError

pytestmark=pytest.mark.skipif(os.name!='posix',reason='Native Linux identity support')


def snapshot():
    return {'format':1,'kind':'samba-standalone-identities','accounts':[{'name':'fixtureuser','uid':1500,'gid':1500,'groups':['sudo','docker','fixtureuser'],'nt_hash':'A'*32,'flags':'[U          ]','last_change':'LCT-12345678'}],'shares':{}}


@pytest.mark.parametrize('field,value',[('name','root'),('name','bad\nname'),('uid',0),('uid',True),('gid',0),('nt_hash','missing'),('flags','[UN         ]'),('last_change','bad')])
def test_unsupported_identity_state_is_refused(field,value):
    doc=snapshot();doc['accounts'][0][field]=value
    with pytest.raises(TransferError):identity.validate(doc)


def test_duplicate_linux_uids_are_not_ambiguously_recovered():
    doc=snapshot();second=copy.deepcopy(doc['accounts'][0]);second['name']='anotheruser';doc['accounts'].append(second)
    with pytest.raises(TransferError,match='reuse'):identity.validate(doc)


def test_preview_refuses_existing_identity_and_does_not_reveal_credentials(monkeypatch):
    import pwd,grp
    def existing(_):return SimpleNamespace(pw_uid=1000)
    monkeypatch.setattr(pwd,'getpwnam',existing)
    monkeypatch.setattr(grp,'getgrnam',lambda _:SimpleNamespace(gr_gid=1000))
    result=identity.preview(snapshot())
    assert not result['eligible'] and result['accounts'][0]['conflicts']==['existing_linux_user','existing_linux_group']
    assert 'A'*32 not in json.dumps(result) and 'nt_hash' not in json.dumps(result)
    assert not result['activation_performed'] and not result['privileged_groups_auto_granted']


def test_explicit_name_mapping_can_plan_fresh_account_without_reusing_numeric_ids(monkeypatch):
    import pwd,grp
    def lookup(name):
        if name=='fixtureuser':return SimpleNamespace()
        raise KeyError(name)
    monkeypatch.setattr(pwd,'getpwnam',lookup);monkeypatch.setattr(grp,'getgrnam',lookup)
    result=identity.preview(snapshot(),{'fixtureuser':'recovereduser'})
    assert result['eligible'] and result['accounts'][0]['target_name']=='recovereduser'
    assert result['accounts'][0]['target_uid']=='allocate_fresh'
    assert not result['original_numeric_ids_reused'] and not result['existing_accounts_modified']


def private_stage(tmp_path):
    root=tmp_path/'Recovered';root.mkdir(mode=0o700)
    relative='private/samba-identities.json';file=root/'contents'/relative;file.parent.mkdir(parents=True,mode=0o700)
    file.write_bytes(identity.encode(snapshot()));file.chmod(0o600)
    receipt={'format':1,'kind':'verified-encrypted-staging','samba_identity_file':relative,'files':{relative:hashlib.sha256(file.read_bytes()).hexdigest()}}
    marker=root/identity.RECEIPT;marker.write_text(json.dumps(receipt));marker.chmod(0o600)
    return root,file


def test_staged_snapshot_requires_verified_private_unchanged_metadata(tmp_path):
    root,file=private_stage(tmp_path)
    assert identity.staged_snapshot(root)==snapshot()
    file.write_bytes(identity.encode({**snapshot(),'extra':'changed'}))
    with pytest.raises(TransferError,match='changed after verification'):identity.staged_snapshot(root)


@pytest.mark.parametrize('attack',['symlink','public_file','path_escape','wrong_owner_receipt_kind'])
def test_untrusted_staging_metadata_is_not_used(tmp_path,attack):
    root,file=private_stage(tmp_path)
    marker=root/identity.RECEIPT
    if attack=='symlink':
        retained=file.with_suffix('.retained');file.rename(retained);file.symlink_to(retained)
    elif attack=='public_file':file.chmod(0o644)
    else:
        value=json.loads(marker.read_text())
        if attack=='path_escape':value['samba_identity_file']='../../etc/shadow'
        else:value['kind']='arbitrary-json'
        marker.write_text(json.dumps(value))
    with pytest.raises((TransferError,OSError)):identity.staged_snapshot(root)


def test_capture_uses_standard_export_and_matches_linux_identity(tmp_path,monkeypatch):
    import pwd,grp
    from app.services import samba_manager
    path=tmp_path/'smb.conf';path.write_text('[global]\nsecurity = user\n')
    monkeypatch.setattr(samba_manager,'get_smb_conf_path',lambda:path)
    monkeypatch.setattr(samba_manager,'parse_smb_conf',lambda:([],{}))
    monkeypatch.setattr(pwd,'getpwnam',lambda _:SimpleNamespace(pw_uid=1500,pw_gid=1500))
    monkeypatch.setattr(grp,'getgrall',lambda:[])
    from .test_samba_policy import sample_policy
    monkeypatch.setattr(identity,'_capture_policy',lambda *a:sample_policy())
    calls=[]
    def command(argv,**kwargs):
        calls.append(argv)
        if argv[0]=='systemctl':return CmdResult(3,'inactive','')
        if argv[0]=='pdbedit':return CmdResult(0,'fixtureuser:1500:'+'X'*32+':'+'A'*32+':[U          ]:LCT-12345678:\n','')
        return CmdResult(0,'standalone server' if 'server role' in argv[2] else 'tdbsam','')
    monkeypatch.setattr(identity,'run_cmd',command)
    result=identity.capture(HubConfig())
    assert result['accounts'][0]['nt_hash']=='A'*32
    assert ['pdbedit','-s',str(path),'-L','-w'] in calls
    assert not result['unix_passwords_included']
    assert result['format']==2 and result['account_policies']==sample_policy()


def test_native_policy_helper_gets_private_input_over_stdin_and_errors_are_sanitized(monkeypatch):
    from .test_samba_policy import sample_policy
    def command(argv,**kwargs):
        assert argv[0:2]==['/usr/bin/python3','-I']
        assert 'A'*32 not in repr(argv)
        assert json.loads(kwargs['input_text'])[0]['nt_hash']=='A'*32
        return CmdResult(0,json.dumps(sample_policy()),'ignored diagnostics')
    monkeypatch.setattr(identity,'run_cmd',command)
    assert identity._capture_policy(Path('/reviewed/smb.conf'),snapshot()['accounts'])==sample_policy()
    monkeypatch.setattr(identity,'run_cmd',lambda *a,**k:CmdResult(1,'A'*32,'private native failure'))
    with pytest.raises(TransferError) as error:identity._capture_policy(Path('/reviewed/smb.conf'),snapshot()['accounts'])
    assert 'A'*32 not in str(error.value) and 'private native failure' not in str(error.value)


def test_enabled_samba_does_not_silently_omit_unreadable_credentials(tmp_path,monkeypatch):
    from app.services import samba_manager
    path=tmp_path/'smb.conf';path.write_text('[global]')
    monkeypatch.setattr(samba_manager,'get_smb_conf_path',lambda:path)
    monkeypatch.setattr(identity,'run_cmd',lambda *a,**k:CmdResult(1,'','sensitive failure text'))
    with pytest.raises(TransferError) as error:identity.capture(HubConfig())
    assert 'sensitive failure text' not in str(error.value)
