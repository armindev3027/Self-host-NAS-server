import copy
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.config import HubConfig
from app.services import main_samba_clone as clone,samba_candidate_merge as merge
from .test_samba_candidate_merge import Database,user,SID
from .test_recovery_candidate import prepared_inputs

pytestmark=pytest.mark.skipif(os.name!='posix' or os.geteuid()!=0,reason='Actual root-owned main Samba source/clone metadata')


@pytest.fixture
def main_source(tmp_path,monkeypatch):
    root=tmp_path/'main';root.mkdir(mode=0o700)
    private=root/'private';private.mkdir(mode=0o700)
    state=root/'state';state.mkdir(mode=0o755)
    config=root/'smb.conf';config.write_text('[global]\n');config.chmod(0o644)
    for path in (private/'passdb.tdb',private/'secrets.tdb',state/'account_policy.tdb'):
        path.write_bytes(b'private synthetic database');path.chmod(0o600)
    clone.state_dir().mkdir(mode=0o700,exist_ok=True)
    monkeypatch.setenv('SELFHOST_NAS_SMB_CONF',str(config));monkeypatch.setenv('SELFHOST_NAS_SAM_DB',str(private/'passdb.tdb'))
    monkeypatch.setattr(clone.accounts,'_policy',lambda:'local-files')
    monkeypatch.setattr(clone.transaction,'_samba_stopped',lambda:None)
    parameters={'server role':'standalone server','passdb backend':'tdbsam','netbios name':'TESTNAS','workgroup':'WORKGROUP','private dir':str(private),'state directory':str(state),**{k:'' for k in clone.PROFILE}}
    monkeypatch.setattr(clone,'_parameter',lambda cfg,key:parameters[key])
    unix={'existing':{'uid':1001,'gid':1001,'home':'/home/existing','shell':'/bin/bash','groups':[['existing',1001]]}}
    monkeypatch.setattr(clone,'unix_bindings',lambda names:copy.deepcopy(unix))
    snapshot=merge.capture(Database(user('existing',1001)),SID,lambda:None)
    calls=[]
    def capture(bundle,source,check):check();calls.append(bundle);return {'snapshot':copy.deepcopy(snapshot),'unix':copy.deepcopy(unix)}
    monkeypatch.setattr(clone,'_capture',capture)
    return SimpleNamespace(cfg=HubConfig(),config=config,private=private,state=state,calls=calls,unix=unix,capture=capture)


def prepare(r,name='main-copy'):
    p=clone.preview(r.cfg,name);return clone.prepare(r.cfg,name,p['version'])


def test_main_clone_preserves_source_images_and_requires_successful_completion(main_source):
    r=main_source;before=(r.private/'passdb.tdb').read_bytes();result=prepare(r)
    assert result['main_clone_prepared'] and result['account_count']==1
    assert not result['access_enabled'] and not result['live_compatibility_verified']
    assert len(r.calls)==2 and clone.verify(r.cfg,'main-copy')['main_clone_verified']
    assert (r.private/'passdb.tdb').read_bytes()==before
    with pytest.raises(ValueError,match='reuse'):prepare(r)


@pytest.mark.parametrize('attack',['active','include','backend','mode','hardlink','redirect'])
def test_unsafe_main_sources_refuse_before_any_clone(main_source,monkeypatch,attack):
    r=main_source;path=r.private/'passdb.tdb'
    if attack=='active':
        def stopped():raise ValueError('active')
        monkeypatch.setattr(clone.transaction,'_samba_stopped',stopped)
    elif attack=='include':r.config.write_text('[global]\ninclude = /other/config\n')
    elif attack=='backend':monkeypatch.setattr(clone,'_parameter',lambda cfg,key:'ldapsam')
    elif attack=='mode':path.chmod(0o644)
    elif attack=='hardlink':os.link(path,r.private/'alias')
    else:path.rename(r.private/'original');path.symlink_to(r.private/'original')
    with pytest.raises(ValueError):clone.preview(r.cfg,'main-copy')
    assert not r.calls and not (clone.state_dir()/'recovery-credentials/main-copy').exists()


@pytest.mark.parametrize('attack',['capture_disagrees','clone_write','source_write','identity','failed_operation','job','bytes'])
def test_changed_or_unfinished_main_clones_cannot_verify(main_source,monkeypatch,attack):
    r=main_source
    if attack in ('capture_disagrees','clone_write','source_write'):
        calls=0
        def bad(bundle,source,check):
            nonlocal calls
            calls+=1;value=r.capture(bundle,source,check)
            if attack=='capture_disagrees' and calls==2:value['unix']['existing']['uid']=9999
            if attack=='clone_write':(bundle/'private/passdb.tdb').write_bytes(b'changed clone')
            if attack=='source_write':(r.private/'passdb.tdb').write_bytes(b'independent source change')
            return value
        monkeypatch.setattr(clone,'_capture',bad)
        with pytest.raises(ValueError):prepare(r)
        assert not (clone.state_dir()/'recovery-credentials/main-copy'/clone.READY).exists()
    else:
        result=prepare(r)
        if attack=='identity':r.unix['existing']['uid']=9999
        elif attack=='failed_operation':monkeypatch.setattr(clone,'read_operation',lambda op:{'kind':'storage','status':'failed','needs_review':False})
        elif attack=='job':
            p=Path(result['journal_path']);doc=json.loads(p.read_text());doc['state']='copying';p.write_text(json.dumps(doc))
        else:(Path(result['bundle'])/'private/passdb.tdb').write_bytes(b'changed')
        with pytest.raises(ValueError):clone.verify(r.cfg,'main-copy')


def test_recovery_candidate_can_bind_verified_main_baseline_without_enabling_access(prepared_inputs,main_source,monkeypatch):
    from app.services import recovery_candidate as candidate
    r=main_source;prepare(r)
    monkeypatch.setattr(candidate,'unix_bindings',clone.unix_bindings)
    baseline={'main_clone':'main-copy'};incoming=prepared_inputs.incoming
    p=candidate.preview(r.cfg,baseline,incoming,'main-union')
    result=candidate.prepare(r.cfg,baseline,incoming,'main-union',p['version'])
    assert result['baseline_is_main_clone'] and not result['destination_is_main']
    assert candidate.verify(r.cfg,baseline,incoming,'main-union')['candidate_verified']


def test_substitution_in_state_path_is_refused_before_clone(main_source,monkeypatch,tmp_path):
    state=tmp_path/'unsafe%U';state.mkdir(mode=0o700);monkeypatch.setenv('SELFHOST_NAS_STATE_DIR',str(state))
    with pytest.raises(ValueError):clone.preview(main_source.cfg,'main-copy')
    assert not main_source.calls
