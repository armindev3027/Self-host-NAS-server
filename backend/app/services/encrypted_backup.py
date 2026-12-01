"""Fresh local restic repositories and verified recovery into new private folders.

No passwords in command arguments, journals or repository-side plaintext files.
No overwrite, prune, unlock, source deletion or automatic live activation.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
import time
import uuid
from pathlib import Path, PurePosixPath

from ..config import HubConfig
from ..operations import progress, state_dir
from . import external_backup as plain
from .capacity_guard import require_capacity
from .monitored_command import run_monitored
from .path_safety import require_disjoint_paths
from .protected_storage import assert_writable, filesystem_location
from .runner import run_cmd
from .verified_transfer import MAX_ENTRIES, TransferError, _hash_file, _idle, build_transfer_plan, data_roots, inventory
from . import samba_identity

LOCATOR = 'NAS-ENCRYPTED.json'
METADATA = 'NAS-METADATA.json'
HEX = re.compile(r'^[a-f0-9]{64}$')
MAX_METADATA = 32 * 1024**2


def tool():
    executable = shutil.which('restic')
    if executable is None:
        raise TransferError('Install the supported restic package before creating or recovering encrypted backups', 'encrypted_backup_tool_missing')
    result = run_cmd([executable, 'version'])
    match = re.search(r'restic (\d+)\.(\d+)\.(\d+)', result.stdout)
    if result.returncode or not match or tuple(map(int, match.groups())) < (0, 14, 0):
        raise TransferError('Restic 0.14 or newer is required')
    return executable, match.group(0)


def password_value(password):
    if not isinstance(password, str) or not 12 <= len(password) <= 512 or any(c in password for c in '\x00\r\n'):
        raise TransferError('Use a backup passphrase of 12–512 characters without line breaks')
    return password


def _snapshot_id(repository, password, reported, check, *, tag=None):
    # Older distribution Restic releases report a short ID in backup JSON.
    # Resolve it through authenticated repository metadata; locators continue
    # to require the full ID, and ambiguous/mismatched prefixes are refused.
    if not isinstance(reported,str) or not re.fullmatch('[a-f0-9]{8,64}',reported):
        raise TransferError('Restic did not confirm a complete snapshot')
    try:
        rows=json.loads(_restic(repository,password,['snapshots','--json',reported],check))
        if not isinstance(rows,list) or len(rows)!=1 or not isinstance(rows[0],dict):
            raise ValueError()
        identifier=rows[0].get('id')
        if not isinstance(identifier,str) or not HEX.fullmatch(identifier) or not identifier.startswith(reported):
            raise ValueError()
        if tag is not None and tag not in (rows[0].get('tags') or []):
            raise ValueError()
        return identifier
    except (ValueError,TypeError,KeyError) as error:
        raise TransferError('Restic snapshot identity could not be uniquely confirmed') from error


def _restic(repository, password, args, check, *, consume=None, extra_fds=()):
    executable, _ = tool()
    # Do not inherit password commands, remote repositories, cached credentials
    # or other RESTIC_* switches from the service environment.
    environment = {'PATH': '/usr/sbin:/usr/bin:/sbin:/bin', 'HOME': '/nonexistent',
                   'RESTIC_PASSWORD': password_value(password)}
    if args[0]=='init':
        repository.mkdir(mode=0o700)
    fd=os.open(repository,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        result = run_monitored([executable, '--no-cache', '--repo', f'/proc/self/fd/{fd}', *args], check,
                               timeout=3600, env=environment, stdout_consumer=consume, extra_fds=(*extra_fds,fd))
    finally:
        os.close(fd)
    if result.returncode:
        raise TransferError('Encrypted backup command did not complete. Check the passphrase, disk and free space; no completion was confirmed', 'encrypted_backup_not_confirmed')
    return result.stdout


def preview_encrypted(cfg: HubConfig, parent: str, name: str, *, files_only: bool = False):
    _, version = tool()
    plan = plain.preview_external(cfg, parent, name, files_only=files_only)
    require_disjoint_paths(*plain.selected_sources(cfg).values(), state_dir())
    snapshot=samba_identity.capture(cfg)
    identity_version=samba_identity.fingerprint(snapshot) if snapshot is not None else 'none'
    plan['version'] = hashlib.sha256(('encrypted-v2:' + plan['version'] + version + identity_version).encode()).hexdigest()
    plan['_samba_snapshot']=snapshot
    plan['lan_accounts_included']=len(snapshot['accounts']) if snapshot is not None else 0
    plan.update(encrypted=True, encryption_backend=version, password_is_not_stored=True)
    return plan


def _watch(cfg, parent, identity, sources=(), *, writing=True, external_backup=False):
    last = 0.0
    def check():
        nonlocal last
        if time.monotonic()-last < 1:
            return
        last = time.monotonic()
        if filesystem_location(parent) != identity:
            raise TransferError('The backup/recovery disk disconnected or changed')
        if writing:
            require_capacity(cfg, parent, 1024**2)
        for source in sources:
            _idle(source, parent, allow_stopped_containers=True, external_backup_config=cfg if external_backup else None)
    return check


def _absolute(raw):
    if not isinstance(raw, str) or not raw.startswith('/') or len(raw) > 4096 or any(c in raw for c in '\x00\r\n\\') or '..' in PurePosixPath(raw).parts or raw == '/':
        raise TransferError('Invalid encrypted snapshot path')
    return str(PurePosixPath(raw))


def _new_folder(parent, name, identity):
    before=parent.stat()
    fd=os.open(parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        actual=os.fstat(fd)
        if (before.st_dev,before.st_ino)!=(actual.st_dev,actual.st_ino) or filesystem_location(parent)!=identity:
            raise TransferError('Destination filesystem changed before folder creation')
        os.mkdir(name,mode=0o700,dir_fd=fd)
        return os.open(name,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd)
    finally:
        os.close(fd)


def create_encrypted(cfg: HubConfig, parent: str, name: str, version: str, password: str, *, files_only: bool = False):
    password_value(password)
    plan = preview_encrypted(cfg, parent, name, files_only=files_only)
    if version != plan['version']:
        raise TransferError('Backup conditions changed; inspect the proposal again')
    bundle = Path(plan['destination'])
    parent_path, sources = Path(parent).resolve(), plain.selected_sources(cfg)
    if any(source.resolve(strict=True)!=source or _absolute(str(source))!=str(source) for source in sources.values()):
        raise TransferError('Use canonical source folders without redirects')
    require_capacity(cfg, state_dir(), plan.get('_staging_bytes', 64 * 1024**2))
    identity = filesystem_location(parent_path)
    check = _watch(cfg, parent_path, identity, sources.values(), external_backup=True)
    staging_root = state_dir()/'encrypted-backup-staging'
    staging_root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if staging_root.is_symlink() or staging_root.resolve() != staging_root.absolute():
        raise TransferError('Private metadata staging redirects outside the state directory')
    stage = Path(tempfile.mkdtemp(prefix='metadata-', dir=staging_root))
    bundle_id = uuid.uuid4().hex
    bundle_fd=_new_folder(parent_path,name,identity)
    pinned=Path(f'/proc/self/fd/{bundle_fd}')
    repository = pinned/'repository'
    completed = False
    try:
        progress('hashing_encrypted_backup_sources')
        files, directories = {}, set()
        for key, source in sources.items():
            entries = plan['_plans'][key]['entries']
            if inventory(source) != entries:
                raise TransferError('Source changed before backup')
            for entry in entries:
                path = source if entry['path']=='.' else source/entry['path']
                _absolute(str(path))
                if entry['directory']:
                    directories.add(str(path))
                else:
                    if path.stat().st_nlink != 1:
                        raise TransferError('Hard-linked source files need manual review before encrypted backup')
                    files[str(path)] = {'sha256': _hash_file(path, entry['signature']), 'size': entry['signature'][3]}
                if len(files)+len(directories) > MAX_ENTRIES:
                    raise TransferError('Select fewer files for a single backup')
        progress('preparing_encrypted_metadata')
        controls = plain._control_files()
        if controls.keys() != plan['_control_hashes'].keys():
            raise TransferError('Configuration file set changed')
        for key, source in controls.items():
            content = source.read_bytes()
            if hashlib.sha256(content).hexdigest() != plan['_control_hashes'][key]:
                raise TransferError('Configuration changed before backup')
            require_capacity(cfg,stage,len(content))
            plain._write_private(stage/'control'/key, content)
        plain._write_private(stage/'hub-config.json', json.dumps(cfg.model_dump(mode='json')).encode())
        identity_file=None
        if plan['_samba_snapshot'] is not None:
            identity_file=stage/samba_identity.SNAPSHOT
            content=samba_identity.encode(plan['_samba_snapshot'])
            require_capacity(cfg,stage,len(content))
            plain._write_private(identity_file,content)
        if plan['_database']:
            if plain._database_identity(cfg) != plan['_database']:
                raise TransferError('Database identity changed')
            plain.create_postgres_dump(cfg.modules.immich.postgres_container, stage/'postgres.sql.gz')
        for entry in inventory(stage):
            path = stage if entry['path']=='.' else stage/entry['path']
            if entry['directory']:
                directories.add(str(path))
            else:
                files[str(path)] = {'sha256': _hash_file(path, entry['signature']), 'size': entry['signature'][3]}
        metadata = {'format': 1, 'bundle_id': bundle_id, 'files': files, 'directories': sorted(directories),
                    'sources': {key: str(path) for key,path in sources.items()}, 'database': plan['_database']}
        if identity_file is not None:metadata['samba']={'file':str(identity_file),'accounts':plan['lan_accounts_included']}
        content = json.dumps(metadata, separators=(',', ':')).encode()
        if len(content) > MAX_METADATA:
            raise TransferError('Backup metadata exceeds the supported size')
        plain._write_private(stage/METADATA, content)
        progress('encrypting_external_backup')
        _restic(repository, password, ['init','--repository-version','2'], check)
        summary = {}
        pending_lines = bytearray()
        def consume_backup_json(block):
            pending_lines.extend(block)
            while b'\n' in pending_lines:
                line, _, remainder = pending_lines.partition(b'\n')
                pending_lines[:] = remainder
                text = line.decode('utf-8', errors='replace').strip()
                if text.startswith('{'):
                    row = json.loads(text)
                    if row.get('message_type') == 'summary':
                        summary.clear()
                        summary.update(row)
        _restic(repository, password, ['backup','--json','--tag','selfhost-nas-'+bundle_id, '--', *map(str,sources.values()),str(stage)], check, consume=consume_backup_json)
        if pending_lines.strip():
            text = pending_lines.decode('utf-8', errors='replace').strip()
            if text.startswith('{'):
                row = json.loads(text)
                if row.get('message_type') == 'summary':
                    summary = row
        snapshot = _snapshot_id(repository,password,summary.get('snapshot_id',''),check,tag='selfhost-nas-'+bundle_id)
        for key, source in sources.items():
            if inventory(source) != plan['_plans'][key]['entries']:
                raise TransferError('A source changed during backup')
        for key, source in controls.items():
            if _hash_file(source) != plan['_control_hashes'][key]:
                raise TransferError('Configuration changed during backup')
        current_identity=samba_identity.capture(cfg)
        if samba_identity.fingerprint(current_identity)!=samba_identity.fingerprint(plan['_samba_snapshot']):
            raise TransferError('LAN accounts or credentials changed during backup')
        progress('checking_encrypted_repository')
        _restic(repository, password, ['check','--read-data'], check)
        locator = {'format':1,'encrypted':True,'complete':True,'bundle_id':bundle_id,
                   'snapshot':snapshot,'metadata_path':str(stage/METADATA)}
        _inspect_snapshot(cfg,bundle,locator,password,deep=False)
        plain._write_private(pinned/LOCATOR, json.dumps(locator).encode())
        from .storage_transaction import sync_directory
        os.fsync(bundle_fd); sync_directory(bundle.parent)
        completed = True
        return {'verified':True,'encrypted':True,'destination':str(bundle),'snapshot':snapshot,
                'files':len(files),'source_deleted':False,'password_stored':False,
                'backup_coverage':plan['backup_coverage']}
    except Exception as error:
        # Never put a supplied passphrase or subprocess environment in the
        # public operation journal; the repository/candidate is retained.
        raise TransferError('Encrypted backup was not confirmed; originals and the incomplete destination were retained.') from error
    finally:
        os.close(bundle_fd)
        # Always purge root-private plaintext staging (.env, config.yaml, Samba hashes, DB dump)
        # regardless of whether the backup succeeded or failed.
        shutil.rmtree(stage, ignore_errors=True)


def _open_bundle(raw):
    path = Path(raw)
    if not path.is_absolute() or path.is_symlink():
        raise TransferError('Choose the original encrypted backup folder')
    bundle = path.resolve(strict=True)
    if not any(bundle.is_relative_to(root) for root in data_roots()):
        raise TransferError('Choose a backup on an available data disk')
    inventory(bundle)  # Reject links, special files and nested mounts first.
    marker = bundle/LOCATOR
    if marker.stat().st_size > 16384:
        raise TransferError('Invalid encrypted backup locator')
    value = json.loads(marker.read_bytes())
    if not isinstance(value,dict) or value.get('format')!=1 or value.get('encrypted') is not True or value.get('complete') is not True or not isinstance(value.get('snapshot'),str) or not HEX.fullmatch(value['snapshot']) or not isinstance(value.get('bundle_id'),str) or not re.fullmatch('[a-f0-9]{32}',value['bundle_id']):
        raise TransferError('Not a completed supported encrypted backup')
    _absolute(value.get('metadata_path'))
    return bundle, value


def inspect_encrypted(cfg, source, password, *, deep=True):
    bundle, locator = _open_bundle(source)
    return _inspect_snapshot(cfg,bundle,locator,password,deep=deep)


def _inspect_snapshot(cfg,bundle,locator,password,*,deep):
    identity = filesystem_location(bundle)
    if not identity:
        raise TransferError('Backup filesystem cannot be identified')
    check = _watch(cfg,bundle,identity,writing=False)
    metadata_bytes = bytearray()
    def collect(block):
        metadata_bytes.extend(block)
        if len(metadata_bytes)>MAX_METADATA:
            raise TransferError('Encrypted metadata exceeds the supported size')
    _restic(bundle/'repository', password, ['dump',locator['snapshot'],locator['metadata_path']],check,consume=collect)
    metadata = json.loads(metadata_bytes)
    if not isinstance(metadata,dict) or metadata.get('format')!=1 or metadata.get('bundle_id')!=locator['bundle_id'] or not isinstance(metadata.get('files'),dict) or not isinstance(metadata.get('directories'),list):
        raise TransferError('Authenticated backup metadata does not match the selected bundle')
    expected = dict(metadata['files'])
    database_included = bool(metadata.get('database'))
    if database_included and str(PurePosixPath(locator['metadata_path']).parent/'postgres.sql.gz') not in expected:
        raise TransferError('The backup is missing its declared database dump')
    samba=metadata.get('samba')
    if samba is not None:
        if not isinstance(samba,dict) or not isinstance(samba.get('file'),str) or samba['file'] not in expected or type(samba.get('accounts')) is not int or not 0<=samba['accounts']<=samba_identity.MAX_ACCOUNTS:
            raise TransferError('Invalid authenticated LAN identity metadata')
        if PurePosixPath(samba['file'])!=PurePosixPath(locator['metadata_path']).parent/samba_identity.SNAPSHOT:
            raise TransferError('Unexpected LAN identity snapshot location')
    expected[locator['metadata_path']] = {'sha256':hashlib.sha256(metadata_bytes).hexdigest(),'size':len(metadata_bytes)}
    if len(expected)+len(metadata['directories'])>MAX_ENTRIES:
        raise TransferError('Encrypted snapshot has too many entries')
    allowed_dirs = {_absolute(raw) for raw in metadata['directories']}
    for raw, item in expected.items():
        _absolute(raw)
        if not isinstance(item,dict) or not isinstance(item.get('sha256'),str) or not HEX.fullmatch(item['sha256']) or type(item.get('size')) is not int or item['size']<0:
            raise TransferError('Invalid authenticated file description')
        allowed_dirs.update(str(p) for p in PurePosixPath(raw).parents if str(p)!='/')
    for raw in list(allowed_dirs):
        allowed_dirs.update(str(p) for p in PurePosixPath(raw).parents if str(p)!='/')
    seen, pending = set(), bytearray()
    def nodes(block):
        pending.extend(block)
        while b'\n' in pending:
            line, _, remainder = pending.partition(b'\n'); pending[:]=remainder
            if not line: continue
            node=json.loads(line)
            if node.get('struct_type')=='snapshot' or node.get('message_type')=='snapshot': continue
            raw=_absolute(node.get('path'))
            if raw in seen or len(seen)>MAX_ENTRIES*2 or node.get('type') not in ('dir','file'):
                raise TransferError('Unsafe or duplicate snapshot entry')
            seen.add(raw)
            if node['type']=='dir':
                if raw not in allowed_dirs: raise TransferError('Unexpected snapshot directory')
            elif raw not in expected or node.get('size',0)!=expected[raw]['size'] or node.get('links',1)>1:
                raise TransferError('Snapshot files differ from the authenticated manifest')
        if len(pending)>65536:
            raise TransferError('Snapshot entry exceeds the supported size')
    _restic(bundle/'repository',password,['ls','--json',locator['snapshot']],check,consume=nodes)
    if pending.strip() or not set(expected).issubset(seen):
        raise TransferError('Encrypted snapshot inventory is incomplete')
    if deep:
        _restic(bundle/'repository',password,['check','--read-data'],check)
    return {'bundle':bundle,'locator':locator,'metadata':metadata,'files':expected,'identity':identity,
            'backup_coverage':plain.backup_coverage(metadata.get('sources'), database_included),
            'bytes':sum(item['size'] for item in expected.values())}


def preview_encrypted_restore(cfg, source, parent, name, password):
    inspected=inspect_encrypted(cfg,source,password,deep=False)
    # Encrypted recovery watches the whole chosen parent while Restic writes.
    # Report active mounts under that parent in the preview before any writes.
    plan=build_transfer_plan(cfg,source,parent,name,allow_stopped_containers=True,guard_parent=True)
    require_capacity(cfg,parent,inspected['bytes']+64*1024**2)
    fingerprint={'locator':inspected['locator'],'destination':plan['destination'],'source_fs':inspected['identity'],
                 'target_fs':plan['_target_fs'],'config':cfg.model_dump(mode='json')}
    plan['version']=hashlib.sha256(json.dumps(fingerprint,sort_keys=True).encode()).hexdigest()
    plan.update(encrypted=True,staged_only=True,bytes=inspected['bytes'],required_bytes=inspected['bytes']+64*1024**2,
                files=len(inspected['files']),backup_coverage=inspected['backup_coverage'],_inspected=inspected)
    return plan


def restore_encrypted(cfg,source,parent,name,version,password):
    plan=preview_encrypted_restore(cfg,source,parent,name,password)
    if plan['version']!=version:
        raise TransferError('Recovery conditions changed; inspect the proposal again')
    inspected=plan['_inspected']; destination=Path(plan['destination'])
    _restic(inspected['bundle']/'repository',password,['check','--read-data'],_watch(cfg,inspected['bundle'],inspected['identity'],writing=False))
    fd=_new_folder(Path(parent),name,plan['_target_fs'])
    pinned=Path(f'/proc/self/fd/{fd}')/'contents'
    try:
        # Pin writes to the opened directory/mount even if its public mount is
        # detached. Pass the descriptor to restic; never resolve it back to the
        # now possibly empty mount path.
        watch=_watch(cfg,Path(parent),plan['_target_fs'],[inspected['bundle']])
        def check():
            watch()
            actual,current=os.fstat(fd),destination.lstat()
            if (actual.st_dev,actual.st_ino)!=(current.st_dev,current.st_ino) or destination.is_symlink():
                raise TransferError('The recovery destination was moved or replaced; completion cannot be confirmed')
        _restic(inspected['bundle']/'repository',password,
                ['restore',inspected['locator']['snapshot'],'--target',str(pinned),'--verify'],check,extra_fds=(fd,))
        progress('verifying_decrypted_recovery')
        for raw,item in inspected['files'].items():
            check()
            target=pinned/raw.lstrip('/')
            if _hash_file(target)!=item['sha256']:
                raise TransferError('Decrypted file differs from its authenticated manifest')
        entries=inventory(pinned)
        if {entry['path'] for entry in entries if not entry['directory']} != {raw.lstrip('/') for raw in inspected['files']}:
            raise TransferError('Recovery contains unexpected files')
        for entry in entries:
            check()
            target=pinned if entry['path']=='.' else pinned/entry['path']
            os.chown(target,os.geteuid(),os.getegid())
            os.chmod(target,0o700 if entry['directory'] else 0o600)
            if hasattr(os,'listxattr'):
                for attribute in os.listxattr(target):
                    os.removexattr(target,attribute)
        check()
        if filesystem_location(Path(parent))!=plan['_target_fs']:
            raise TransferError('The recovery filesystem changed before completion')
        identity=inspected['metadata'].get('samba')
        receipt={'format':1,'kind':'verified-encrypted-staging','snapshot':inspected['locator']['snapshot'],
                 'samba_identity_file':identity['file'].lstrip('/') if identity else None,
                 'files':{raw.lstrip('/'):item['sha256'] for raw,item in inspected['files'].items()},
                 'sources':inspected['metadata']['sources']}
        plain._write_private(Path(f'/proc/self/fd/{fd}')/samba_identity.RECEIPT,json.dumps(receipt,sort_keys=True).encode())
        os.fsync(fd);check()
        return {'verified':True,'encrypted':True,'staged_only':True,'live_configuration_changed':False,
                'destination':str(destination),'source_deleted':False,'backup_coverage':inspected['backup_coverage']}
    finally:
        os.close(fd)
