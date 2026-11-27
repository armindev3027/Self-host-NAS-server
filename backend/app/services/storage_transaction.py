"""Stdlib-only, durable rollback of explicitly managed storage configuration.

This module is also installed outside the release directory for boot recovery.
It never copies, removes or restores user data.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import stat
import subprocess
import tempfile
import uuid
from pathlib import Path


class StorageRecoveryError(RuntimeError):
    pass


MAX_CREDENTIAL_BYTES = 16 * 1024**2
MAX_CREDENTIAL_JOURNAL = 64 * 1024**2


def _database_setting():
    return Path(os.environ.get('SELFHOST_NAS_SAM_DB', '/var/lib/samba/private/passdb.tdb'))


def samba_database_path():
    path = _database_setting()
    other = [Path(os.environ.get(key, default)) for key, default in (
        ('SELFHOST_NAS_CONFIG','/etc/selfhost-nas/config.yaml'), ('SELFHOST_NAS_SMB_CONF','/etc/samba/smb.conf'),
        ('SELFHOST_NAS_CADDYFILE','/etc/selfhost-nas/Caddyfile'))]
    if not path.is_absolute() or path.resolve() != path.absolute() or path.name != 'passdb.tdb' or path in other:
        raise StorageRecoveryError('The managed Samba database requires its own canonical passdb.tdb path')
    return path


def _credential_record(record):
    return any(Path(entry['path']) == _database_setting() for entry in record['files'])


def _samba_stopped():
    try:
        result = subprocess.run(['systemctl', 'is-active', 'smbd.service'], capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise StorageRecoveryError('Cannot confirm stopped Samba before credential publication/recovery') from error
    if result.returncode != 3 or result.stdout.strip() not in ('inactive', 'failed'):
        raise StorageRecoveryError('Stop Samba before credential publication/recovery; no credential overwrite is safe while it is active')


def _private_directory(path):
    info = path.lstat()
    if path.resolve() != path.absolute() or not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700 or os.listxattr(path):
        raise StorageRecoveryError('Use the original operator-owned private credential directory')


def _credential_file(path):
    _private_directory(path.parent)
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1 or info.st_size > MAX_CREDENTIAL_BYTES or os.listxattr(path):
        raise StorageRecoveryError('The existing Samba database must be a bounded private regular file without extra links')


def _credential_guard(record):
    _samba_stopped()
    _credential_file(samba_database_path())
    _private_directory(state_path().parent)
    for entry in record['files']:
        path = Path(entry['path'])
        if not path.exists() and entry['before'] is None:
            continue
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid != entry['uid'] or info.st_gid != entry['gid'] or stat.S_IMODE(info.st_mode) != entry['mode'] or info.st_nlink != 1 or os.listxattr(path) or 'system.posix_acl_default' in os.listxattr(path.parent):
            raise StorageRecoveryError('Credential/configuration file metadata changed or needs explicit review')


def state_path():
    root = Path(os.environ.get('SELFHOST_NAS_STATE_DIR', '/var/lib/selfhost-nas'))
    if not root.is_absolute():
        raise StorageRecoveryError('Storage recovery state requires an absolute path')
    return root / 'storage-transaction.json'


def sync_directory(path):
    if os.name != 'posix':
        return
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def replace(path, content, mode, *, owner=None):
    missing, parent = [], path.parent
    while not parent.exists():
        missing.append(parent)
        parent = parent.parent
    path.parent.mkdir(parents=True, exist_ok=True)
    for directory in reversed(missing):
        sync_directory(directory.parent)
    fd, name = tempfile.mkstemp(prefix='.storage-transaction-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            if os.name == 'posix':
                if owner is not None:
                    os.fchown(stream.fileno(), *owner)
                os.fchmod(stream.fileno(), mode)
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
        sync_directory(path.parent)
    finally:
        Path(name).unlink(missing_ok=True)


def _bytes(path):
    if path.is_symlink() or path.parent.resolve() != path.parent.absolute():
        raise StorageRecoveryError('Managed configuration redirects through a symbolic link')
    if not path.exists():
        return None
    if not path.is_file():
        raise StorageRecoveryError('Managed configuration is not a regular file')
    return path.read_bytes()


def _encoded(data):
    return base64.b64encode(data).decode() if data is not None else None


def _decoded(data):
    return base64.b64decode(data, validate=True) if data is not None else None


def _canonical(record):
    return json.dumps(record, sort_keys=True, separators=(',', ':')).encode()


def _save(record):
    content = json.dumps({'record': record, 'sha256': hashlib.sha256(_canonical(record)).hexdigest()}).encode()
    if _credential_record(record):
        state_path().parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        _private_directory(state_path().parent)
        if len(content) > MAX_CREDENTIAL_JOURNAL:
            raise StorageRecoveryError('Credential publication journal exceeds the supported bound')
    replace(state_path(), content, 0o600)


def _allowed(path):
    exact = [Path(os.environ.get('SELFHOST_NAS_CONFIG', '/etc/selfhost-nas/config.yaml')),
             Path(os.environ.get('SELFHOST_NAS_SMB_CONF', '/etc/samba/smb.conf')),
             Path(os.environ.get('SELFHOST_NAS_CADDYFILE', '/etc/selfhost-nas/Caddyfile'))]
    units = Path(os.environ.get('SELFHOST_NAS_SYSTEMD_DIR', '/etc/systemd/system'))
    return path.is_absolute() and (path in exact or path==_database_setting() or path==units/'nas-mirror.timer' or path.name == 'mounts.conf' and path.parent.parent == units
                                  and re.fullmatch(r'[A-Za-z0-9_@.-]+\.service\.d', path.parent.name))


def read():
    try:
        if state_path().exists() and state_path().stat().st_size > MAX_CREDENTIAL_JOURNAL:
            raise ValueError('journal size')
        data = _bytes(state_path())
        if data is None:
            return None
        envelope = json.loads(data)
        record = envelope['record']
        if hashlib.sha256(_canonical(record)).hexdigest() != envelope['sha256']:
            raise ValueError('checksum')
        if type(record['version']) is not int or record['version'] not in (1, 2) or record['phase'] not in ('prepared', 'committed', 'rolled_back'):
            raise ValueError('schema')
        if not all(re.fullmatch(r'[a-f0-9]{32}', record[key]) for key in ('id', 'operation_id')):
            raise ValueError('identity')
        entries = record['files']
        if not entries or len({entry['path'] for entry in entries}) != len(entries):
            raise ValueError('files')
        for entry in entries:
            if not _allowed(Path(entry['path'])) or not isinstance(entry['mode'], int) or entry['mode'] & ~0o777:
                raise ValueError('path or mode')
            _decoded(entry['before'])
            if _decoded(entry['after']) is None:
                raise ValueError('candidate')
        if _credential_record(record):
            samba_database_path()
            samba = Path(os.environ.get('SELFHOST_NAS_SMB_CONF', '/etc/samba/smb.conf'))
            if record['version'] != 2 or str(samba) not in {entry['path'] for entry in entries}:
                raise ValueError('credential/configuration pair')
            journal = state_path().lstat()
            _private_directory(state_path().parent)
            if journal.st_uid != os.geteuid() or stat.S_IMODE(journal.st_mode) != 0o600 or journal.st_nlink != 1 or journal.st_size > MAX_CREDENTIAL_JOURNAL:
                raise ValueError('private credential journal')
            for entry in entries:
                if type(entry.get('uid')) is not int or entry['uid'] != os.geteuid() or type(entry.get('gid')) is not int or not 0 <= entry['gid'] < 2**32 or type(entry['mode']) is not int or entry['mode'] & 0o022:
                    raise ValueError('credential owner or permission metadata')
                if Path(entry['path']) == samba_database_path() and (type(entry['mode']) is not int or entry['mode'] != 0o600 or any(not isinstance(_decoded(entry[k]), bytes) or len(_decoded(entry[k])) > MAX_CREDENTIAL_BYTES for k in ('before', 'after'))):
                    raise ValueError('credential images')
        elif record['version'] != 1:
            raise ValueError('unknown version-2 role')
        return record
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise StorageRecoveryError('Storage configuration recovery needs OS-owner review; no automatic overwrite is safe') from error


def require_settled():
    record = read()
    if record and record['phase'] == 'prepared':
        raise StorageRecoveryError('An interrupted storage configuration change needs recovery before more changes or data services can start')


def public_status():
    try:
        record = read()
        return ({'id': record['id'], 'operation_id': record['operation_id'],
                 'phase': record['phase'], 'needs_recovery': record['phase'] == 'prepared'}
                if record else {'phase': 'none', 'needs_recovery': False})
    except StorageRecoveryError as error:
        return {'phase': 'blocked', 'needs_recovery': True, 'detail': str(error)}


def publish(files, operation_id, *, apply=None, rollback=None, _credentials=False):
    """Caller holds the NAS operation lock and the in-process config lock.

    files maps explicit paths to (expected bytes or None, candidate bytes, mode).
    """
    require_settled()
    contains_credentials = any(Path(path) == _database_setting() for path in files)
    if contains_credentials and (not _credentials or apply is not None or rollback is not None):
        raise StorageRecoveryError('Use the explicit stopped-service credential/configuration publication path without runtime callbacks')
    if contains_credentials:
        _samba_stopped()
        _credential_file(samba_database_path())
    if not re.fullmatch(r'[a-f0-9]{32}', operation_id):
        raise StorageRecoveryError('A journaled NAS operation is required')
    entries = []
    for path, (before, after, mode) in files.items():
        path = Path(path)
        if not _allowed(path) or _bytes(path) != before:
            raise StorageRecoveryError('Managed configuration changed before publication; refresh and retry')
        entry = {'path': str(path), 'before': _encoded(before), 'after': _encoded(after), 'mode': mode}
        if contains_credentials:
            info = path.lstat() if path.exists() else None
            if type(mode) is not int or mode & ~0o777 or mode & 0o022 or info and (info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != mode):
                raise StorageRecoveryError('Credential publication preserves existing operator ownership and permissions')
            entry.update(uid=info.st_uid if info else os.geteuid(), gid=info.st_gid if info else os.getegid())
        entries.append(entry)
    record = {'version': 2 if contains_credentials else 1, 'id': uuid.uuid4().hex, 'operation_id': operation_id,
              'phase': 'prepared', 'files': entries}
    if contains_credentials:
        if str(Path(os.environ.get('SELFHOST_NAS_SMB_CONF', '/etc/samba/smb.conf'))) not in {entry['path'] for entry in entries}:
            raise StorageRecoveryError('Credential publication requires its matching Samba configuration')
        for entry in entries:
            if Path(entry['path']) == samba_database_path() and (entry['mode'] != 0o600 or any(not isinstance(_decoded(entry[k]), bytes) or len(_decoded(entry[k])) > MAX_CREDENTIAL_BYTES for k in ('before', 'after'))):
                raise StorageRecoveryError('Credential images are missing or exceed their supported bound')
        state_path().parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        _credential_guard(record)
    _save(record)  # All undo bytes must be durable before the first replacement.
    try:
        for entry in entries:
            if contains_credentials:
                _credential_guard(record)
            path = Path(entry['path'])
            if _bytes(path) != _decoded(entry['before']):
                raise StorageRecoveryError('Managed configuration changed during publication')
            if contains_credentials:
                replace(path, _decoded(entry['after']), entry['mode'], owner=(entry['uid'], entry['gid']))
            else:
                replace(path, _decoded(entry['after']), entry['mode'])
        if apply is not None:
            apply()
        if contains_credentials:
            _credential_guard(record)
        record['phase'] = 'committed'
        _save(record)
    except Exception:
        recover(reconcile=rollback)
        raise


def publish_credentials(database_before, database_after, samba_before, samba_after, operation_id, *, config=None):
    """File transaction only: caller must validate a merged SAM candidate first.

    This does not merge users, authorize access, mount data or resume services.
    Caller holds the NAS operation/config locks. Existing undo bytes remain private.
    """
    samba = Path(os.environ.get('SELFHOST_NAS_SMB_CONF', '/etc/samba/smb.conf'))
    files = {samba_database_path(): (database_before, database_after, 0o600),
             samba: (samba_before, samba_after, stat.S_IMODE(samba.lstat().st_mode))}
    if config is not None:
        before, after = config
        config_path = Path(os.environ.get('SELFHOST_NAS_CONFIG', '/etc/selfhost-nas/config.yaml'))
        if config_path in files:
            raise StorageRecoveryError('Credential, Samba and Hub configuration paths must be distinct')
        files[config_path] = (before, after, 0o600)
    publish(files, operation_id, _credentials=True)


def recover(*, reconcile=None):
    """Caller must hold the NAS operation lock; no service is resumed here."""
    record = read()
    if not record or record['phase'] != 'prepared':
        return False
    credentials = _credential_record(record)
    if credentials:
        if reconcile is not None and reconcile is not reconcile_runtime:
            raise StorageRecoveryError('Credential recovery accepts only fixed service reconciliation')
        _credential_guard(record)
    # Preflight every file before restoring any. An independent edit is never
    # overwritten, even if that leaves the transaction waiting for root review.
    for entry in record['files']:
        if _bytes(Path(entry['path'])) not in (_decoded(entry['before']), _decoded(entry['after'])):
            raise StorageRecoveryError('A managed file changed outside the interrupted operation; recovery refused to guess')
    for entry in reversed(record['files']):
        if credentials:
            _credential_guard(record)
        path, before = Path(entry['path']), _decoded(entry['before'])
        if credentials and _bytes(path) not in (before, _decoded(entry['after'])):
            raise StorageRecoveryError('A credential/configuration file changed during rollback; recovery refused to guess')
        if credentials and _bytes(path) == before:
            continue
        if before is None:
            path.unlink(missing_ok=True)
            if path.parent.exists():
                sync_directory(path.parent)
        else:
            if credentials:
                replace(path, before, entry['mode'], owner=(entry['uid'], entry['gid']))
            else:
                replace(path, before, entry['mode'])
    if reconcile is not None:
        reconcile(record)
    record['phase'] = 'rolled_back'
    _save(record)
    return True


def _proxy_reload_command():
    import subprocess
    native = Path('/opt/selfhost-nas/bin/caddy')
    unit = Path(os.environ.get('SELFHOST_NAS_SYSTEMD_DIR', '/etc/systemd/system')) / 'selfhost-nas-proxy.service'
    native_confirmed_stopped = False
    if not native.is_file() and not unit.is_file():
        native_confirmed_stopped = True
    else:
        try:
            active = subprocess.run(['systemctl', 'is-active', 'selfhost-nas-proxy.service'], capture_output=True, text=True, timeout=5, check=False)
            state = active.stdout.strip()
            if active.returncode == 0 and state == 'active':
                return [str(native), 'reload', '--address', 'unix//run/selfhost-nas-proxy/admin.sock', '--config', '-', '--adapter', 'caddyfile']
            if active.returncode in (3, 4) and state in ('inactive', 'failed', 'unknown'):
                native_confirmed_stopped = True
        except (OSError, subprocess.SubprocessError):
            native_confirmed_stopped = False

    legacy_confirmed_stopped = False
    try:
        legacy = subprocess.run(['docker', 'inspect', '-f', '{{.State.Running}}', 'selfhost-nas-caddy'], capture_output=True, text=True, timeout=5, check=False)
        state = legacy.stdout.strip().lower()
        err = (legacy.stderr or '').lower()
        if legacy.returncode == 0 and state == 'true':
            return ['docker', 'exec', '-i', 'selfhost-nas-caddy', 'caddy', 'reload', '--address', 'unix//run/selfhost-nas-proxy/admin.sock', '--config', '-', '--adapter', 'caddyfile']
        if (legacy.returncode == 0 and state == 'false') or (legacy.returncode != 0 and ('no such object' in err or 'no such container' in err)):
            legacy_confirmed_stopped = True
    except (OSError, subprocess.SubprocessError):
        legacy_confirmed_stopped = False

    if native_confirmed_stopped and legacy_confirmed_stopped:
        return None
    raise StorageRecoveryError('Previous configuration files were restored, but proxy runtime state could not be confirmed; review and reload proxy manually')


def reconcile_runtime(record):
    """Fixed recovery actions only; used after application-process failure.

    Boot recovery runs before these services, so it does not call this helper.
    No data service is ever resumed here.
    """
    import subprocess
    samba=Path(os.environ.get('SELFHOST_NAS_SMB_CONF','/etc/samba/smb.conf'))
    proxy=Path(os.environ.get('SELFHOST_NAS_CADDYFILE','/etc/selfhost-nas/Caddyfile'))
    units=Path(os.environ.get('SELFHOST_NAS_SYSTEMD_DIR','/etc/systemd/system'))
    def command(args, content=None):
        result=subprocess.run(args,input=content,capture_output=True,timeout=20,check=False)
        if result.returncode:
            raise StorageRecoveryError('Previous configuration files were restored, but service reconciliation still needs OS-owner review')
    for entry in record['files']:
        path=Path(entry['path'])
        if entry['before']==entry['after']:
            continue
        if path==samba:
            command(['systemctl','stop','smbd.service'])
        if path==proxy and entry['before'] is not None:
            reload_cmd = _proxy_reload_command()
            if reload_cmd is not None:
                command(reload_cmd, _decoded(entry['before']))
    if any(Path(entry['path']).is_relative_to(units) for entry in record['files']):
        command(['systemctl','daemon-reload'])
