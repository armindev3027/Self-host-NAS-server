import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.services import recovery_credentials as credentials, samba_identity as identities
from app.services.runner import CmdResult
from .test_recovery_accounts import reservation,staged,sample
from .test_recovery_credentials import make_credential_job
from .test_samba_policy import sample_policy

pytestmark=pytest.mark.skipif(os.name!='posix' or os.geteuid()!=0,reason='Actual root-owned policy preparation guard')


@pytest.fixture
def prepared_source(reservation,monkeypatch):
    r=reservation;receipt=json.loads(r.receipt.read_text());path=r.root/'contents'/receipt['samba_identity_file']
    document=json.loads(path.read_text());document.update(format=2,account_policies=sample_policy())
    path.write_bytes(identities.encode(document));receipt['files'][receipt['samba_identity_file']]=hashlib.sha256(path.read_bytes()).hexdigest()
    r.receipt.write_bytes(identities.encode(receipt))
    value=make_credential_job(r,monkeypatch);base=credentials._run;payloads=[];modes=[]
    def tool(argv,check,*,extra_fds=(),export=False):
        if argv[0]!='/usr/bin/python3':return base(argv,check,extra_fds=extra_fds,export=export)
        import fcntl
        check();fd=int(argv[argv.index('--payload-fd')+1]);assert fd in extra_fds
        assert fcntl.fcntl(fd,fcntl.F_GET_SEALS)&fcntl.F_SEAL_WRITE
        assert 'A'*32 not in repr(argv)
        data=json.loads(os.pread(fd,2*1024**2,0));payloads.append(data);modes.append('--verify-only' in argv)
        return CmdResult(0,json.dumps({'format':1,'policies_verified':True,'policy_fingerprint':identities.fingerprint(data['policies'])}),'')
    monkeypatch.setattr(credentials,'_run',tool)
    return SimpleNamespace(**vars(value),payloads=payloads,modes=modes)


def prepare(r):
    plan=credentials.preview(r.cfg,str(r.root),r.account_journal,r.bundle_name)
    return credentials.prepare(r.cfg,str(r.root),r.account_journal,r.bundle_name,plan['version'])


def test_policy_preparation_requires_fresh_process_readback_and_bound_proof(prepared_source):
    r=prepared_source;result=prepare(r)
    assert result['account_policies_restored'] and r.modes==[False,True]
    assert set(r.payloads[0]['policies']['accounts'])=={'freshuser'}
    verified=credentials.verify(r.cfg,str(r.root),r.account_journal,r.bundle_name)
    assert verified['account_policies_restored'] and not verified['activation_authorized'] and not verified['access_enabled']
    bundle=Path(result['bundle']);ready=json.loads((bundle/credentials.READY).read_text())
    assert ready['format']==2 and credentials.POLICY_PROOF in ready['files']
    assert 'A'*32 not in json.dumps(result) and 'A'*32 not in (bundle/credentials.POLICY_PROOF).read_text()


def test_nonprivate_configuration_is_refused_before_any_global_policy_command(prepared_source):
    r=prepared_source;outside=r.parent/'main-samba';outside.mkdir(mode=0o700)
    config=outside/'smb.conf';config.write_bytes(b'[global]\n');before=list(r.tool_calls)
    document=identities.staged_snapshot(r.root)
    rows=json.loads(Path(r.account_journal).read_text())['confirmed']
    with pytest.raises(ValueError):credentials._restore_policy(config,document,rows,lambda:None)
    assert r.tool_calls==before and config.read_bytes()==b'[global]\n'


@pytest.mark.parametrize('attack',['helper_failure','false_confirmation','numeric_confirmation','fresh_readback_failure'])
def test_failed_policy_application_never_seals_or_exposes_the_partial_bundle(prepared_source,monkeypatch,attack):
    r=prepared_source;actual=credentials._run
    def failed(argv,check,**kw):
        if argv[0]=='/usr/bin/python3':
            if attack=='false_confirmation':return CmdResult(0,'{"policies_verified":true}','')
            if attack=='numeric_confirmation':
                value=json.loads(actual(argv,check,**kw).stdout);value['policies_verified']=1
                return CmdResult(0,json.dumps(value),'')
            if attack=='helper_failure' or '--verify-only' in argv:raise ValueError('injected private SDK failure')
        return actual(argv,check,**kw)
    monkeypatch.setattr(credentials,'_run',failed)
    with pytest.raises(ValueError,match='not confirmed'):prepare(r)
    bundle=credentials.state_dir()/'recovery-credentials'/r.bundle_name
    assert bundle.stat().st_mode&0o777==0o700 and not (bundle/credentials.READY).exists()


@pytest.mark.parametrize('attack',['proof','job','marker_only'])
def test_policy_completion_cannot_be_forged_with_an_unbound_flag(prepared_source,attack):
    r=prepared_source;result=prepare(r);bundle=Path(result['bundle'])
    if attack=='proof':(bundle/credentials.POLICY_PROOF).write_text('{}')
    elif attack=='job':
        path=Path(result['journal_path']);job=json.loads(path.read_text());job.pop('policy_verification');path.write_bytes(identities.encode(job))
    else:
        (bundle/credentials.POLICY_PROOF).unlink()
        path=bundle/credentials.READY;ready=json.loads(path.read_text());ready['files'].pop(credentials.POLICY_PROOF);ready['account_policies_restored']=True;path.write_bytes(identities.encode(ready))
    with pytest.raises(ValueError):credentials.verify(r.cfg,str(r.root),r.account_journal,r.bundle_name)
