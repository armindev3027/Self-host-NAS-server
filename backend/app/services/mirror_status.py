"""Durable completeness record for the latest mutable mirror generation.

This detects interruption/corruption; it is not a signed or encrypted backup.
"""
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat

from .atomic_file import replace_bytes
from .verified_transfer import _hash_file

MARKER='NAS-MIRROR.json'


def begin(root):
    root=Path(root)
    root.mkdir(mode=0o700,parents=True,exist_ok=True)
    record={'format':2,'run_id':secrets.token_hex(16),'state':'in_progress'}
    replace_bytes(root/MARKER,json.dumps(record).encode())
    return record


def complete(root,record,photo_database_required,snapshots):
    """Bind explicitly returned artifacts to this run, never to wall-clock order."""
    root=Path(root)
    if record.get('format')!=2 or record.get('state')!='in_progress' or not re.fullmatch('[a-f0-9]{32}',record.get('run_id','')):
        raise RuntimeError('Invalid mirror generation')
    if json.loads((root/MARKER).read_bytes())!=record:
        raise RuntimeError('Mirror generation changed before completion')
    required={'System_Configs'}|({'Immich_DB'} if photo_database_required else set())
    if set(snapshots)!=required:
        raise RuntimeError('Required mirror snapshot is missing')
    artifacts={}
    for folder,path in snapshots.items():
        target=Path(path)
        prefix,suffix=('system-configs-','.tar.gz') if folder=='System_Configs' else ('immich-postgres-','.sql.gz')
        pattern=re.escape(prefix)+r'[A-Za-z0-9_.-]+-'+record['run_id']+re.escape(suffix)
        if target.parent!=root/folder or not re.fullmatch(pattern,target.name) or (root/folder).is_symlink() or target.is_symlink() or not target.is_file():
            raise RuntimeError('Required mirror snapshot is missing or redirected')
        fd=os.open(target,os.O_RDONLY|getattr(os,'O_NOFOLLOW',0)|getattr(os,'O_NONBLOCK',0))
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise RuntimeError('Required mirror snapshot is not a regular file')
            if os.name=='posix':os.fsync(fd)
        finally:
            os.close(fd)
        artifacts[str(target.relative_to(root))]=_hash_file(target)
        if os.name=='posix':
            directory=os.open(target.parent,os.O_RDONLY|os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
    record={**record,'state':'complete','completed_at_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),
            'photo_database_required':photo_database_required,'artifacts':artifacts}
    replace_bytes(root/MARKER,json.dumps(record,sort_keys=True).encode())


def verified_snapshot(root,photo_database_required):
    """Return the stable generation token and its exact snapshot paths."""
    root=Path(root)
    path=root/MARKER
    try:
        if path.is_symlink() or path.stat().st_size>65536: return None
        before=path.read_bytes()
        record=json.loads(before)
        if not isinstance(record,dict) or record.get('format') not in (1,2) or record.get('state')!='complete' or record.get('photo_database_required') is not photo_database_required:
            return None
        artifacts=record['artifacts']
        if not isinstance(artifacts,dict) or not 1<=len(artifacts)<=2:return None
        required={'System_Configs'}|({'Immich_DB'} if photo_database_required else set())
        if {str(Path(key).parent) for key in artifacts}!=required:return None
        snapshots={}
        if record['format']==2 and not re.fullmatch('[a-f0-9]{32}',record.get('run_id','')):return None
        for key,digest in artifacts.items():
            folder,_,name=key.partition('/')
            expected=r'system-configs-[A-Za-z0-9_.-]+\.tar\.gz' if folder=='System_Configs' else r'immich-postgres-[A-Za-z0-9_.-]+\.sql\.gz'
            if not re.fullmatch(expected,name) or not isinstance(digest,str) or not re.fullmatch('[a-f0-9]{64}',digest):return None
            if record['format']==2 and not name.endswith('-'+record['run_id']+('.tar.gz' if folder=='System_Configs' else '.sql.gz')):return None
            target=root/folder/name
            if (root/folder).is_symlink() or target.is_symlink() or _hash_file(target)!=digest:return None
            snapshots[folder]=target
        return (hashlib.sha256(before).hexdigest(),snapshots) if path.read_bytes()==before else None
    except (OSError,ValueError,KeyError,TypeError):
        return None


def verified_generation(root,photo_database_required):
    snapshot=verified_snapshot(root,photo_database_required)
    return snapshot[0] if snapshot else None
