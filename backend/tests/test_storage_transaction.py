import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import uuid
from pathlib import Path
from unittest.mock import patch

import pytest

from app.config import HubConfig, load_config, recover_storage_config, save_config
from app.operations import Operation, operation_history
from app.services import storage_transaction as transaction
from .conftest import CSRF_HEADERS


@pytest.mark.skipif(os.name != "posix", reason="Linux systemd recovery")
@pytest.mark.parametrize("boot,phase,allowed", [(True, "committed", True), (True, "prepared", False), (False, "committed", False)])
def test_storage_boot_check_releases_only_settled_contended_state(tmp_path, monkeypatch, boot, phase, allowed):
    import fcntl

    script = Path(__file__).resolve().parents[2] / "scripts/storage_recovery.py"
    monkeypatch.setitem(sys.modules, "storage_transaction", transaction)
    spec = importlib.util.spec_from_file_location("storage_recovery_check", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(transaction, "read", lambda: {"phase": phase})
    with (tmp_path / "operation.lock").open("a+b") as setup_lock, patch.object(transaction, "recover") as write:
        fcntl.flock(setup_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if allowed:
            module.recover_storage(tmp_path, boot=boot)
        else:
            with pytest.raises(SystemExit, match="storage recovery deferred"):
                module.recover_storage(tmp_path, boot=boot)
    write.assert_not_called()


def fixture_files(cfg_env):
    config = cfg_env
    samba = Path(os.environ['SELFHOST_NAS_SMB_CONF'])
    guard = Path(os.environ['SELFHOST_NAS_SYSTEMD_DIR']) / 'smbd.service.d/mounts.conf'
    save_config(HubConfig())
    samba.write_bytes(b'[global]\nworkgroup = BEFORE\n')
    return {samba: (samba.read_bytes(), b'[global]\nworkgroup = AFTER\n', 0o644),
            guard: (None, b'[Unit]\nRequiresMountsFor=/new\n', 0o644),
            config: (config.read_bytes(), config.read_bytes() + b'\n# candidate\n', 0o600)}


def crash_after(files, cut):
    if os.name != 'posix':
        pytest.skip('Abrupt Linux process termination')
    encoded = [(str(path), before.hex() if before is not None else None, after.hex(), mode)
               for path, (before, after, mode) in files.items()]
    program = '''
import os
from pathlib import Path
from app.operations import Operation
from app.services import storage_transaction as t
values=%r
files={Path(p):(bytes.fromhex(a) if a is not None else None,bytes.fromhex(b),m) for p,a,b,m in values}
original=t.replace
def interrupted(path,content,mode):
 original(path,content,mode)
 if str(path)==%r: os._exit(73)
t.replace=interrupted
operation=Operation('storage')
t.publish(files,operation.id)
''' % (encoded, str(cut))
    result = subprocess.run([sys.executable, '-c', program], timeout=20)
    assert result.returncode == 73


@pytest.mark.parametrize('boundary', ['journal', 'samba', 'guard', 'config'])
def test_real_process_loss_at_each_publication_boundary(cfg_env, boundary):
    files = fixture_files(cfg_env)
    cut = transaction.state_path() if boundary == 'journal' else list(files)[{'samba': 0, 'guard': 1, 'config': 2}[boundary]]
    crash_after(files, cut)
    assert transaction.read()['phase'] == 'prepared'
    with pytest.raises(transaction.StorageRecoveryError):
        save_config(load_config())
    with pytest.raises(transaction.StorageRecoveryError):
        Operation('storage')
    recover_storage_config()
    assert transaction.read()['phase'] == 'rolled_back'
    for path, (before, _, _) in files.items():
        assert (path.read_bytes() if path.exists() else None) == before
    interrupted = operation_history()['needs_review']
    assert len(interrupted) == 1 and interrupted[0]['status'] == 'interrupted'
    recover_storage_config()  # Repeat recovery must not change the result.


def test_independent_edit_is_refused_before_any_restore(cfg_env):
    files = fixture_files(cfg_env)
    samba, guard, config = files
    crash_after(files, config)
    guard.write_bytes(b'independent edit')
    with pytest.raises(transaction.StorageRecoveryError, match='outside'):
        recover_storage_config()
    assert samba.read_bytes() == files[samba][1]
    assert config.read_bytes() == files[config][1]
    assert guard.read_bytes() == b'independent edit'


def test_committed_bundle_is_not_downgraded(cfg_env):
    files = fixture_files(cfg_env)
    transaction.publish(files, uuid.uuid4().hex)
    assert transaction.read()['phase'] == 'committed'
    assert not transaction.recover()
    for path, (_, after, _) in files.items():
        assert path.read_bytes() == after


def test_damaged_journal_blocks_mutations_without_file_changes(cfg_env):
    files = fixture_files(cfg_env)
    transaction.publish(files, uuid.uuid4().hex)
    envelope = json.loads(transaction.state_path().read_text())
    envelope['record']['phase'] = 'prepared'
    transaction.state_path().write_text(json.dumps(envelope))
    with pytest.raises(transaction.StorageRecoveryError):
        transaction.recover()
    with pytest.raises(transaction.StorageRecoveryError):
        save_config(load_config())
    assert all(path.read_bytes() == after for path, (_, after, _) in files.items())


def test_unmanaged_and_symlink_destinations_refused(cfg_env, tmp_path):
    other = tmp_path / 'personal-photo.jpg'
    other.write_bytes(b'original')
    with pytest.raises(transaction.StorageRecoveryError):
        transaction.publish({other: (b'original', b'candidate', 0o600)}, uuid.uuid4().hex)
    config = cfg_env
    config.symlink_to(other)
    with pytest.raises(transaction.StorageRecoveryError):
        transaction.publish({config: (b'original', b'candidate', 0o600)}, uuid.uuid4().hex)
    assert other.read_bytes() == b'original'


def test_owner_can_login_but_not_mutate_during_pending_recovery(client, cfg_env):
    account = {'username': 'owner', 'password': 'storage recovery fixture password'}
    assert client.post('/api/auth/setup', headers=CSRF_HEADERS, json=account).status_code == 200
    path = cfg_env
    before = path.read_bytes()
    crash_after({path: (before, before + b'\n# candidate\n', 0o600)}, path)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    fresh = type(client)(client.app)
    assert fresh.post('/api/auth/login', headers=CSRF_HEADERS, json=account).status_code == 200
    assert hashlib.sha256(path.read_bytes()).hexdigest() == digest
    result = fresh.post('/api/storage/assign-role', headers=CSRF_HEADERS, json={'role': 'clear_pc'})
    assert result.status_code == 409 and result.json()['code'] == 'storage_recovery_required'
    assert fresh.get('/api/health').status_code == 200
    identifier = transaction.read()['operation_id']
    reviewed = fresh.post('/api/operations/' + identifier + '/acknowledge', headers=CSRF_HEADERS, json={'confirmed': True})
    assert reviewed.status_code == 409 and reviewed.json()['code'] == 'storage_recovery_required'


def test_io_failure_after_first_file_restores_previous_bundle(cfg_env):
    files = fixture_files(cfg_env)
    real = transaction.replace
    failed = False
    def fail_once(path, content, mode):
        nonlocal failed
        if path == list(files)[1] and not failed:
            failed = True
            raise OSError('injected full filesystem')
        return real(path, content, mode)
    with patch.object(transaction, 'replace', side_effect=fail_once):
        with pytest.raises(OSError, match='full filesystem'):
            transaction.publish(files, uuid.uuid4().hex)
    assert transaction.read()['phase'] == 'rolled_back'
    assert all((path.read_bytes() if path.exists() else None) == before for path, (before, _, _) in files.items())


def test_second_process_loss_during_rollback_is_recoverable(cfg_env):
    files = fixture_files(cfg_env)
    crash_after(files, cfg_env)
    program = '''
import os
from app.services import storage_transaction as t
original=t.replace
def interrupted(path,content,mode):
 original(path,content,mode)
 if path.name=='config.yaml': os._exit(74)
t.replace=interrupted
t.recover()
'''
    assert subprocess.run([sys.executable, '-c', program], timeout=20).returncode == 74
    assert transaction.read()['phase'] == 'prepared'
    recover_storage_config()
    assert all((path.read_bytes() if path.exists() else None) == before for path, (before, _, _) in files.items())


def test_recovery_does_not_compete_with_an_existing_operation_lock(cfg_env):
    from app.operations import _HostLock, OperationBusy
    files = fixture_files(cfg_env)
    crash_after(files, cfg_env)
    held = _HostLock()
    try:
        with pytest.raises(OperationBusy):
            recover_storage_config()
        assert transaction.read()['phase'] == 'prepared'
    finally:
        held.close()
    recover_storage_config()
