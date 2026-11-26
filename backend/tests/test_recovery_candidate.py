import copy
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.services import recovery_candidate as candidate,samba_candidate_merge as merge
from app.config import HubConfig
from .test_samba_candidate_merge import Database,user,SID


@pytest.fixture
def prepared_inputs(tmp_path,monkeypatch):
    state=candidate.state_dir();state.mkdir(mode=0o700,exist_ok=True)
    parent=state/'recovery-credentials';parent.mkdir(mode=0o700,exist_ok=True)
    contexts={};values={};snapshots={};calls=[]
    for role,name,number in (('baseline','existing',20001),('incoming','recovered',20002)):
        bundle=parent/role;bundle.mkdir(mode=0o700);(bundle/'private').mkdir(mode=0o700)
        for path,raw in ((bundle/'private/passdb.tdb',b'opaque private fixture'),(bundle/'smb.conf',candidate.policy_restore.private_config(bundle)),(bundle/'credentials-ready.json',b'{}')):
            path.write_bytes(raw);path.chmod(0o600)
        u=user(name,1001)
        if role=='incoming':u.user_sid='S-1-5-21-44-55-66-1001';u.group_sid='S-1-5-21-44-55-66-513'
        snapshot=merge.capture(Database(u),u.user_sid.rsplit('-',1)[0],lambda:None);snapshots[role]=snapshot
        selection={k:role for k in candidate.CONTEXT_KEYS};contexts[role]=selection
        rows=[{'source':'fixtureuser','target':name,'uid':number,'gid':number}]
        document={'format':2,'accounts':[{'name':'fixtureuser','nt_hash':snapshot['accounts'][name]['nt_passwd'].upper(),'last_change':'LCT-12345678'}],
                  'account_policies':copy.deepcopy(snapshot['policies'])}
        document['account_policies']['accounts']={'fixtureuser':document['account_policies']['accounts'].pop(name)}
        values[role]={'state':{'credentials':{'bundle':str(bundle),'account_policies_restored':True},'receipt':role},'document':document,'rows':rows,'job_hash':role,'selection':selection}
    monkeypatch.setattr(candidate.accounts,'_root',lambda:None)
    monkeypatch.setattr(candidate.accounts,'_policy',lambda:'files')
    monkeypatch.setattr(candidate.accounts,'_confirm',lambda row:None)
    monkeypatch.setattr(candidate,'_inputs',lambda cfg,selection:copy.deepcopy(values[selection['bundle_name']]))
    monkeypatch.setattr(candidate.policy_restore,'guard',lambda config,fd,**names:candidate.credentials._gate(config.parent,fd))
    proof={'format':1,'private_merge_verified':True,'sid_mapping_verified':True,'existing_accounts':1,'added_accounts':1,
           'candidate_fingerprint':'a'*64,'access_enabled':False,'activation_authorized':False}
    def sdk(config,mode,check,payload=None,**names):
        check();calls.append(mode)
        if mode=='capture':return copy.deepcopy(snapshots['incoming' if config.parent.name.endswith('-input') else 'baseline'])
        if mode=='merge':return copy.deepcopy(proof)
        return {'format':1,'native_readback_verified':True,'candidate_fingerprint':proof['candidate_fingerprint']}
    monkeypatch.setattr(candidate,'_sdk',sdk)
    return SimpleNamespace(cfg=HubConfig(),baseline=contexts['baseline'],incoming=contexts['incoming'],values=values,calls=calls,proof=proof)


def prepare(r,name='joined'):
    p=candidate.preview(r.cfg,r.baseline,r.incoming,name)
    return candidate.prepare(r.cfg,r.baseline,r.incoming,name,p['version'])


def verify(r,name='joined'):return candidate.verify(r.cfg,r.baseline,r.incoming,name)


def test_private_completion_requires_bound_successful_operation_and_fresh_readback(prepared_inputs):
    r=prepared_inputs;result=prepare(r)
    assert r.calls==['capture','capture','merge','verify']
    assert result['candidate_prepared'] and not result['destination_is_main'] and not result['access_enabled']
    assert verify(r)['candidate_verified'] and verify(r)['account_count']==2
    assert 'A'*32 not in json.dumps(result) and 'nt_passwd' not in json.dumps(result)
    assert not (Path(result['bundle'])/'credentials-ready.json').exists()
    with pytest.raises(ValueError,match='reuse'):prepare(r)


@pytest.mark.parametrize('attack',['false_readback','numeric_readback','helper_failure','input_changed'])
def test_native_or_provenance_failure_cannot_seal_a_candidate(prepared_inputs,monkeypatch,attack):
    r=prepared_inputs;actual=candidate._sdk
    def changed(config,mode,check,payload=None):
        value=actual(config,mode,check,payload)
        if mode=='verify':
            if attack=='helper_failure':raise ValueError('injected native failure')
            if attack=='false_readback':value['native_readback_verified']=False
            if attack=='numeric_readback':value['native_readback_verified']=1
            if attack=='input_changed':r.values['incoming']['job_hash']='changed'
        return value
    monkeypatch.setattr(candidate,'_sdk',changed)
    with pytest.raises(ValueError):prepare(r)
    assert not (candidate.state_dir()/'recovery-credentials/joined'/candidate.READY).exists()
    jobs=list((candidate.state_dir()/'candidate-jobs').glob('*.json'))
    assert jobs and json.loads(jobs[0].read_bytes())['state']=='unconfirmed'


@pytest.mark.parametrize('attack',['bytes','permissions','extra_file','failed_operation','job','job_format','proof','new_inputs'])
def test_readonly_completion_verifier_refuses_changed_or_unbound_work(prepared_inputs,monkeypatch,attack):
    r=prepared_inputs;result=prepare(r);bundle=Path(result['bundle'])
    if attack=='bytes':(bundle/'private/passdb.tdb').write_bytes(b'changed')
    elif attack=='permissions':(bundle/'private/passdb.tdb').chmod(0o644)
    elif attack=='extra_file':(bundle/'unexpected').write_text('extra')
    elif attack=='failed_operation':monkeypatch.setattr(candidate,'read_operation',lambda op:{'kind':'storage','status':'failed','needs_review':False})
    elif attack in ('job','job_format'):
        path=Path(result['journal_path']);doc=json.loads(path.read_text());doc['state' if attack=='job' else 'format']='building' if attack=='job' else True;path.write_text(json.dumps(doc))
    elif attack=='proof':(bundle/candidate.PROOF).write_text('{}')
    else:r.values['incoming']['job_hash']='new journal'
    with pytest.raises(ValueError):verify(r)


def test_failure_after_ready_write_is_not_a_successful_candidate(prepared_inputs,monkeypatch):
    r=prepared_inputs;actual=candidate.replace_bytes
    def failed(path,raw,*args,**kwargs):
        if path.parent.name=='candidate-jobs' and json.loads(raw)['state']=='prepared_private':raise OSError('injected journal full')
        actual(path,raw,*args,**kwargs)
    monkeypatch.setattr(candidate,'replace_bytes',failed)
    with pytest.raises(ValueError):prepare(r)
    assert (candidate.state_dir()/'recovery-credentials/joined'/candidate.READY).exists()
    with pytest.raises(ValueError):verify(r)


def test_stale_preview_starts_no_clone_or_native_helper(prepared_inputs):
    r=prepared_inputs
    with pytest.raises(ValueError):candidate.prepare(r.cfg,r.baseline,r.incoming,'joined','stale')
    assert not r.calls and not (candidate.state_dir()/'recovery-credentials/joined').exists()


def test_sealed_payload_does_not_put_private_native_data_in_argv(prepared_inputs,monkeypatch):
    r=prepared_inputs
    def command(argv,check,**kwargs):
        import fcntl
        check();fd=int(argv[argv.index('--payload-fd')+1])
        assert fd in kwargs['extra_fds'] and fcntl.fcntl(fd,fcntl.F_GET_SEALS)&fcntl.F_SEAL_WRITE
        assert b'private NT material' in os.pread(fd,1024,0)
        assert 'private NT material' not in repr(argv)
        kwargs['stdout_consumer'](b'{"ok":true}')
        return SimpleNamespace(returncode=0)
    monkeypatch.setattr(candidate,'run_monitored',command)
    assert REAL_SDK(Path('/private/smb.conf'),'merge',lambda:None,{'secret':'private NT material'})=={'ok':True}


REAL_SDK=candidate._sdk


def test_overlapping_preparations_refuse_before_clone_or_helper(prepared_inputs):
    r=prepared_inputs;r.values['incoming']['rows'][0]['uid']=20001
    with pytest.raises(ValueError):candidate.preview(r.cfg,r.baseline,r.incoming,'joined')
    assert not r.calls
