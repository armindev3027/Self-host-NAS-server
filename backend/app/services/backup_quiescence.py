"""Temporarily stop only verified Hub-owned writers for a scheduled backup.

PostgreSQL stays online for a logical dump. Unknown writers are a refusal, never
an invitation to stop somebody else's application. Caller holds the NAS lock.
"""
from contextlib import contextmanager
import json
from pathlib import Path

from ..operations import CoordinationUnavailable, current_operation
from .runner import run_cmd
from .protected_storage import validate_managed_scopes, verify_pool_identities


def _command(args, timeout=15):
    result = run_cmd(args, timeout=timeout)
    if result.returncode:
        raise RuntimeError('Could not confirm scheduled-backup writer state: '+args[1])
    return result.stdout


def _containers():
    ids = _command(['docker', 'ps', '-aq']).split()
    if not ids:
        return []
    rows = json.loads(_command(['docker', 'inspect', *ids]))
    if not isinstance(rows, list) or len(rows) != len(ids):
        raise RuntimeError('Incomplete container inventory; backup refused')
    return rows


def _identity(row):
    return (row['Id'], row['Image'], row.get('Config', {}).get('Labels'), row['Mounts'])


def _overlaps(left, right):
    a, b = Path(left).resolve(), Path(right).resolve()
    return a.is_relative_to(b) or b.is_relative_to(a)


def clean_writer_stop(row):
    state = row['State']
    return (
        state.get('Running') is False
        and state.get('ExitCode') in (0, 143)
        and state.get('OOMKilled') is False
        and not state.get('Error')
    )


def owns_compose_writer(row, project, folder):
    labels = row.get('Config', {}).get('Labels') or {}
    return (
        labels.get('com.docker.compose.project') == project
        and labels.get('com.docker.compose.project.working_dir') == str(folder)
        and labels.get('com.docker.compose.project.config_files') == str(folder / 'docker-compose.yml')
    )


@contextmanager
def quiet_writers(cfg, sources, destination):
    from .stack_orchestrator import get_stacks_dir
    validate_managed_scopes(cfg)
    verify_pool_identities(cfg)
    areas = [*map(Path, sources), Path(destination)]
    writers = []
    expected = {cfg.modules.immich.server_container: 'immich',
                cfg.modules.filebrowser.container: 'filebrowser'}
    # Inventory every container before stopping any service.
    for row in _containers():
        relevant = any(m.get('Source') and m.get('RW', True) and
                       any(_overlaps(m['Source'], area) for area in areas)
                       for m in row['Mounts'])
        if not relevant:
            continue
        name = row.get('Name', '').removeprefix('/')
        key = expected.get(name)
        if not key or not owns_compose_writer(row, key, get_stacks_dir() / key):
            raise RuntimeError('An unverified container can write backup data; stop and review it separately')
        if row['State'].get('Running') is not True and not clean_writer_stop(row):
            raise RuntimeError('An application did not stop cleanly; its database requires review before backup')
        writers.append(row)
    samba = run_cmd(['systemctl', 'is-active', 'smbd.service'], timeout=10)
    samba_running = samba.returncode == 0 and samba.stdout.strip() == 'active'
    if not samba_running and not (samba.returncode in (3, 4) and samba.stdout.strip() in ('inactive', 'failed', 'unknown')):
        raise RuntimeError('Cannot establish Samba state; backup refused')
    paused = []
    samba_paused = False
    operation = current_operation()
    try:
        if samba_running:
            samba_paused = True
            _command(['systemctl', 'stop', 'smbd.service'], timeout=60)
            state = run_cmd(['systemctl', 'is-active', 'smbd.service'], timeout=10)
            if state.returncode not in (3, 4) or state.stdout.strip() not in ('inactive', 'failed', 'unknown'):
                raise RuntimeError('Samba did not stop; backup refused')
        for row in writers:
            if row['State']['Running']:
                # Include uncertain stops in cleanup, including timeout/error.
                paused.append(row)
                _command(['docker', 'stop', '--time', '30', row['Id']], timeout=45)
                current = json.loads(_command(['docker', 'inspect', row['Id']]))[0]
                if _identity(current) != _identity(row) or not clean_writer_stop(current):
                    raise RuntimeError('A writer did not stop cleanly; backup refused')
        if paused and operation:
            operation.record_paused_writers({row["Name"].removeprefix("/"): row["Id"] for row in paused})
        yield
        known = {row['Id']: _identity(row) for row in writers}
        for row in _containers():
            if any(m.get('Source') and m.get('RW', True) and any(_overlaps(m['Source'], area) for area in areas) for m in row['Mounts']):
                if known.get(row['Id']) != _identity(row) or not clean_writer_stop(row):
                    raise RuntimeError('Application access changed during backup; completion cannot be confirmed')
        state = run_cmd(['systemctl', 'is-active', 'smbd.service'], timeout=10)
        if state.returncode not in (3, 4) or state.stdout.strip() not in ('inactive', 'failed', 'unknown'):
            raise RuntimeError('Samba access changed during backup; completion cannot be confirmed')
    finally:
        errors = []
        if paused and operation:
            # An unavailable journal must not prevent recovery of healthy writers.
            try:
                operation.record_paused_writers({})
            except CoordinationUnavailable:
                errors.append("Backup writer status could not be cleared; review the operation journal")
        # Missing/replaced storage must never be activated as an OS-directory
        # fallback. A failed resume prevents a successful backup announcement.
        validate_managed_scopes(cfg)
        verify_pool_identities(cfg)
        for row in reversed(paused):
            try:
                current = json.loads(_command(['docker', 'inspect', row['Id']]))[0]
                if _identity(current) != _identity(row):
                    raise RuntimeError('Container identity changed; manual review required')
                if current['State'].get('Running') is True:
                    continue
                if not clean_writer_stop(current):
                    raise RuntimeError('Unclean application stop requires manual review; it was left offline')
                _command(['docker', 'start', row['Id']], timeout=60)
                if json.loads(_command(['docker', 'inspect', row['Id']]))[0]['State']['Running'] is not True:
                    raise RuntimeError('Container resume was not confirmed')
            except Exception as exc:
                errors.append(str(exc))
        if samba_paused:
            try:
                from .samba_runtime import resume_samba
                resume_samba(cfg)
            except Exception as exc:
                errors.append(str(exc))
        if errors:
            raise RuntimeError('Backup finished with application recovery requiring review: '+'; '.join(errors))
