import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.services import recovery_credentials as credentials,recovery_accounts as accounts
from app.services.runner import CmdResult
from app.services.verified_transfer import TransferError
from .test_recovery_accounts import reservation,staged,sample

pytestmark=pytest.mark.skipif(os.name!='posix',reason='Linux private Samba preparation')


@pytest.fixture
def credential_job(reservation,monkeypatch):
    return make_credential_job(reservation,monkeypatch)


def make_credential_job(r,monkeypatch):
    monkeypatch.setattr(accounts,'_samba',lambda cfg:{'accounts':[]})
    proposal=accounts.preview(r.cfg,str(r.root),r.mapping)
    created=accounts.create(r.cfg,str(r.root),r.mapping,proposal['version'])
    exports=[];calls=[]
    def tool(argv,check,*,extra_fds=(),export=False):
        import fcntl
        check();calls.append(argv)
        config=Path(argv[argv.index('-s')+1]);bundle=config.parent
        assert '[global]' in config.read_text() and 'passdb backend = tdbsam:'+str(bundle/'private/passdb.tdb') in config.read_text()
        if '-i' in argv:
            fd=int(argv[-1].rsplit('/',1)[-1]);assert fd in extra_fds
            assert fcntl.fcntl(fd,fcntl.F_GET_SEALS)&fcntl.F_SEAL_WRITE
            with pytest.raises(OSError):os.write(fd,b'must not change sealed import')
            assert 'A'*32 not in repr(argv)
            exports[:]=os.pread(fd,2*1024**2,0).decode().splitlines()
            (bundle/'private/passdb.tdb').write_bytes(b'synthetic binary TDB placeholder')
        return CmdResult(0,'\n'.join(exports)+'\n' if export else '','')
    monkeypatch.setattr(credentials,'_run',tool)
    return SimpleNamespace(**vars(r),account_journal=created['journal_path'],bundle_name='prepared-credentials',exports=exports,tool_calls=calls)


def propose(r):return credentials.preview(r.cfg,str(r.root),r.account_journal,r.bundle_name)
def prepare(r,plan=None):return credentials.prepare(r.cfg,str(r.root),r.account_journal,r.bundle_name,(plan or propose(r))['version'])
def verify(r):return credentials.verify(r.cfg,str(r.root),r.account_journal,r.bundle_name)


def test_private_database_uses_sealed_import_and_never_publishes_credentials(credential_job):
    r=credential_job;plan=propose(r)
    assert not r.tool_calls and not Path(plan['bundle']).exists()
    result=prepare(r,plan);bundle=Path(result['bundle'])
    assert result['credentials_prepared'] and not result['access_enabled'] and not result['server_started'] and not result['main_passdb_modified']
    assert verify(r)['credentials_verified'] and not verify(r)['activation_authorized']
    assert 'nt_hash' not in json.dumps(result) and 'A'*32 not in json.dumps(result)
    for path in [bundle,*bundle.rglob('*')]:assert path.stat().st_mode&0o777==(0o700 if path.is_dir() else 0o600)
    assert not list(bundle.rglob('*.smbpasswd'))
    assert all('A'*32 not in p.read_text(errors='replace') for p in bundle.rglob('*') if p.is_file())
    with pytest.raises(TransferError,match='already exists'):propose(r)


@pytest.mark.parametrize('attack',['wrong_backup','partial_job','wrong_operation','failed_operation','missing_confirmation','changed_uid'])
def test_unconfirmed_or_mismatched_account_jobs_cannot_prepare_credentials(credential_job,monkeypatch,attack):
    r=credential_job;path=Path(r.account_journal);job=json.loads(path.read_text())
    if attack=='wrong_backup':job['source_receipt_sha256']='b'*64
    elif attack=='partial_job':job['state']='creating'
    elif attack=='wrong_operation':job['operation_id']='b'*32
    elif attack=='failed_operation':monkeypatch.setattr(credentials,'read_operation',lambda _:dict(kind='storage',status='failed',needs_review=False))
    elif attack=='missing_confirmation':job['confirmed']=[]
    else:job['confirmed'][0]['uid']+=1
    path.write_text(json.dumps(job))
    with pytest.raises(TransferError):propose(r)
    assert not r.tool_calls


def test_stale_proposal_starts_no_credential_commands(credential_job):
    r=credential_job
    with pytest.raises(TransferError,match='conditions changed'):
        credentials.prepare(r.cfg,str(r.root),r.account_journal,r.bundle_name,'stale')
    assert not r.tool_calls


@pytest.mark.parametrize('attack',['wrong_hash','wrong_uid','missing_account','unexpected_account','wrong_last_change','passwordless_flag'])
def test_import_roundtrip_mismatch_never_publishes_ready_marker(credential_job,monkeypatch,attack):
    r=credential_job;actual=credentials._run
    def changed(argv,check,**kwargs):
        result=actual(argv,check,**kwargs)
        if kwargs.get('export'):
            parts=result.stdout.strip().split(':')
            if attack=='wrong_hash':parts[3]='B'*32
            elif attack=='wrong_uid':parts[1]='12345'
            elif attack=='unexpected_account':parts[0]='unexpected'
            elif attack=='wrong_last_change':parts[5]='LCT-00000000'
            elif attack=='passwordless_flag':parts[4]='[UN         ]'
            result.stdout='' if attack=='missing_account' else ':'.join(parts)+'\n'
        return result
    monkeypatch.setattr(credentials,'_run',changed)
    with pytest.raises(TransferError,match='not confirmed'):prepare(r)
    bundle=credentials.state_dir()/'recovery-credentials'/r.bundle_name
    assert bundle.stat().st_mode&0o777==0o700 and not (bundle/credentials.READY).exists()


@pytest.mark.parametrize('attack',['bytes','public_permissions','extra_file','extra_directory','redirected_file','failed_preparation_operation','inconsistent_preparation_journal'])
def test_read_only_verifier_refuses_changed_private_bundles(credential_job,monkeypatch,attack):
    r=credential_job;result=prepare(r);bundle=Path(result['bundle']);file=bundle/'private/passdb.tdb'
    if attack=='bytes':file.write_bytes(b'changed')
    elif attack=='public_permissions':file.chmod(0o644)
    elif attack=='extra_file':(bundle/'unlisted').write_text('extra')
    elif attack=='extra_directory':(bundle/'unlisted-dir').mkdir()
    elif attack=='redirected_file':file.unlink();file.symlink_to('/etc/passwd')
    elif attack=='inconsistent_preparation_journal':
        job=Path(result['journal_path']);doc=json.loads(job.read_text());doc['source_receipt_sha256']='a'*64;job.write_text(json.dumps(doc))
    else:
        original=credentials.read_operation;operation_id=Path(result['journal_path']).stem
        monkeypatch.setattr(credentials,'read_operation',lambda op:dict(kind='storage',status='interrupted',needs_review=True) if op==operation_id else original(op))
    with pytest.raises((TransferError,OSError)):verify(r)


def test_source_disabled_flag_is_preserved_in_private_import(credential_job):
    # Validate the strict comparison independently of source-account creation.
    r=credential_job;doc=json.loads(json.dumps(r.doc));doc['accounts'][0]['flags']='[DU         ]'
    row={'source':'fixtureuser','target':'freshuser','uid':20000,'gid':20000}
    raw='freshuser:20000:'+'X'*32+':'+'A'*32+':[UD         ]:LCT-12345678:\n'
    credentials._verify_export(raw,doc,[row])
    with pytest.raises(TransferError):credentials._verify_export(raw.replace('[UD         ]','[U          ]'),doc,[row])


def test_public_state_root_is_not_used_for_authentication_secrets(credential_job):
    r=credential_job;credentials.state_dir().chmod(0o755)
    with pytest.raises(TransferError):propose(r)
    assert not r.tool_calls
