import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import uuid

import pytest

from app.services import storage_transaction as transaction

REAL_STOP_CHECK=transaction._samba_stopped
pytestmark=pytest.mark.skipif(os.name!='posix',reason='Native stopped-service credential file transactions')


@pytest.fixture
def pair(cfg_env,tmp_path,monkeypatch):
    vault=tmp_path/'private-samba';vault.mkdir(mode=0o700)
    database=vault/'passdb.tdb';database.write_bytes(b'TDB\x00old-synthetic-authenticator');database.chmod(0o600)
    samba=Path(os.environ['SELFHOST_NAS_SMB_CONF']);samba.write_bytes(b'[global]\n# before\n')
    monkeypatch.setenv('SELFHOST_NAS_SAM_DB',str(database))
    monkeypatch.setattr(transaction,'_samba_stopped',lambda:None)
    return SimpleNamespace(database=database,samba=samba,before=database.read_bytes(),after=b'TDB\x00new-synthetic-authenticator',
                           smb_before=samba.read_bytes(),smb_after=b'[global]\n# after\n',config=cfg_env)


def publish(p,**kwargs):
    return transaction.publish_credentials(p.before,p.after,p.smb_before,p.smb_after,uuid.uuid4().hex,**kwargs)


def crash(p,boundary):
    cut=transaction.state_path() if boundary=='journal' else getattr(p,boundary)
    # Synthetic unit bytes only. Native tests read real images from private files.
    program='''
import os
from pathlib import Path
from app.services import storage_transaction as t
t._samba_stopped=lambda:None
actual=t.replace
def cut(path,data,mode,**kwargs):
 actual(path,data,mode,**kwargs)
 if str(path)==%r:os._exit(73)
t.replace=cut
t.publish_credentials(%r,%r,%r,%r,%r)
''' % (str(cut),p.before,p.after,p.smb_before,p.smb_after,uuid.uuid4().hex)
    assert subprocess.run([sys.executable,'-c',program],timeout=20).returncode==73


def test_explicit_binary_pair_commits_with_private_undo_and_public_status_only(pair):
    publish(pair)
    record=transaction.read()
    assert record['version']==2 and record['phase']=='committed'
    assert pair.database.read_bytes()==pair.after and pair.samba.read_bytes()==pair.smb_after
    assert transaction.state_path().stat().st_mode&0o777==0o600
    assert transaction.state_path().parent.stat().st_mode&0o777==0o700
    public=json.dumps(transaction.public_status())
    assert 'authenticator' not in public and 'before' not in public and not transaction.recover()


@pytest.mark.parametrize('boundary',['journal','database','samba'])
def test_real_process_loss_restores_the_whole_credential_configuration_pair(pair,boundary):
    crash(pair,boundary)
    assert transaction.read()['phase']=='prepared'
    assert transaction.recover() and transaction.read()['phase']=='rolled_back'
    assert pair.database.read_bytes()==pair.before and pair.samba.read_bytes()==pair.smb_before
    assert not transaction.recover()


def test_foreign_configuration_edit_is_not_overwritten_and_blocks_every_restore(pair):
    crash(pair,'samba');pair.samba.write_bytes(b'foreign edit')
    with pytest.raises(transaction.StorageRecoveryError,match='outside'):transaction.recover()
    assert pair.database.read_bytes()==pair.after and pair.samba.read_bytes()==b'foreign edit'


def test_foreign_database_edit_during_rollback_is_not_overwritten(pair,monkeypatch):
    crash(pair,'samba');actual=transaction.replace
    def changed(path,content,mode,**kwargs):
        actual(path,content,mode,**kwargs)
        if path==pair.samba:pair.database.write_bytes(b'foreign authenticator')
    monkeypatch.setattr(transaction,'replace',changed)
    with pytest.raises(transaction.StorageRecoveryError,match='during rollback'):transaction.recover()
    assert pair.database.read_bytes()==b'foreign authenticator' and transaction.read()['phase']=='prepared'


def test_write_failure_after_binary_replacement_restores_both_files(pair,monkeypatch):
    actual=transaction.replace;failed=False
    def fail_once(path,data,mode,**kwargs):
        nonlocal failed
        if path==pair.samba and not failed:failed=True;raise OSError('injected full disk')
        return actual(path,data,mode,**kwargs)
    monkeypatch.setattr(transaction,'replace',fail_once)
    with pytest.raises(OSError):publish(pair)
    assert transaction.read()['phase']=='rolled_back'
    assert pair.database.read_bytes()==pair.before and pair.samba.read_bytes()==pair.smb_before


@pytest.mark.parametrize('action',['publish','recover'])
def test_active_samba_refuses_credential_overwrite(pair,monkeypatch,action):
    if action=='recover':crash(pair,'database')
    before=pair.database.read_bytes();config_before=pair.samba.read_bytes()
    monkeypatch.setattr(transaction,'_samba_stopped',REAL_STOP_CHECK)
    monkeypatch.setattr(transaction.subprocess,'run',lambda *a,**k:SimpleNamespace(returncode=0,stdout='active\n'))
    with pytest.raises(transaction.StorageRecoveryError,match='Stop Samba'):
        publish(pair) if action=='publish' else transaction.recover()
    assert pair.database.read_bytes()==before and pair.samba.read_bytes()==config_before


@pytest.mark.parametrize('attack',['unpaired','generic','callback','public_journal','hardlink','wrong_mode','oversized'])
def test_unsafe_credential_publication_or_recovery_is_refused(pair,monkeypatch,attack):
    if attack=='unpaired':
        with pytest.raises(transaction.StorageRecoveryError):transaction.publish({pair.database:(pair.before,pair.after,0o600)},uuid.uuid4().hex,_credentials=True)
    elif attack=='generic':
        with pytest.raises(transaction.StorageRecoveryError):transaction.publish({pair.database:(pair.before,pair.after,0o600)},uuid.uuid4().hex)
    elif attack=='callback':
        with pytest.raises(transaction.StorageRecoveryError):transaction.publish({pair.database:(pair.before,pair.after,0o600)},uuid.uuid4().hex,apply=lambda:pytest.fail('must not execute'),_credentials=True)
    elif attack=='public_journal':
        crash(pair,'journal');transaction.state_path().chmod(0o644)
        with pytest.raises(transaction.StorageRecoveryError):transaction.read()
    elif attack=='hardlink':
        os.link(pair.database,pair.database.parent/'extra-link')
        with pytest.raises(transaction.StorageRecoveryError):publish(pair)
    elif attack=='wrong_mode':
        pair.database.chmod(0o644)
        with pytest.raises(transaction.StorageRecoveryError):publish(pair)
    else:
        monkeypatch.setattr(transaction,'MAX_CREDENTIAL_BYTES',4)
        with pytest.raises(transaction.StorageRecoveryError):publish(pair)
    assert pair.database.read_bytes()==pair.before


def test_hub_config_can_be_committed_in_the_same_private_pair(pair):
    pair.config.write_bytes(b'old desired config');pair.config.chmod(0o600)
    publish(pair,config=(b'old desired config',b'new desired config'))
    assert pair.config.read_bytes()==b'new desired config' and len(transaction.read()['files'])==3


def test_private_configuration_permissions_are_preserved_on_commit_and_rollback(pair):
    pair.samba.chmod(0o600)
    crash(pair,'samba')
    assert pair.samba.stat().st_mode&0o777==0o600
    assert transaction.recover() and pair.samba.stat().st_mode&0o777==0o600
    publish(pair)
    assert pair.samba.stat().st_mode&0o777==0o600


def test_unrelated_configuration_transaction_does_not_require_a_supported_sam_path(pair,monkeypatch):
    monkeypatch.setenv('SELFHOST_NAS_SAM_DB','unsupported-relative-path')
    pair.config.write_bytes(b'old config')
    transaction.publish({pair.config:(b'old config',b'new config',0o600)},uuid.uuid4().hex)
    assert transaction.read()['version']==1 and pair.config.read_bytes()==b'new config'
    with pytest.raises(transaction.StorageRecoveryError):publish(pair)


def test_unknown_service_is_not_treated_as_confirmed_stopped_samba(pair,monkeypatch):
    monkeypatch.setattr(transaction,'_samba_stopped',REAL_STOP_CHECK)
    monkeypatch.setattr(transaction.subprocess,'run',lambda *a,**k:SimpleNamespace(returncode=4,stdout='unknown\n'))
    with pytest.raises(transaction.StorageRecoveryError):publish(pair)
    assert pair.database.read_bytes()==pair.before and pair.samba.read_bytes()==pair.smb_before
