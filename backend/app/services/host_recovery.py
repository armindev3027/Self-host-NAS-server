"""Verified logical data recovery into fresh folders, without live activation.

The private staging receipt is trusted local output of encrypted recovery, not
a signature for arbitrary imported JSON. Every staged file is checked again.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import uuid

from ..config import HubConfig
from ..operations import serialized, state_dir, progress
from . import samba_identity as identities, verified_transfer as transfer
from .atomic_file import replace_bytes
from .capacity_guard import require_capacity
from .path_safety import require_disjoint_paths

TransferError = transfer.TransferError


def _relative(raw):
    if not isinstance(raw,str) or not raw or len(raw)>4096 or any(c in raw for c in '\\\r\n\x00:'):
        raise TransferError('Invalid recovery file path')
    path=PurePosixPath(raw)
    if path.is_absolute() or '..' in path.parts or path.as_posix()!=raw or raw=='.':
        raise TransferError('Invalid recovery file path')
    return path


def _private_directory(path):
    info=path.lstat()
    if path.resolve()!=path.absolute() or not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.geteuid() or info.st_mode&0o077:
        raise TransferError('Use the original private recovery directory')
    return info


def verify_staging(raw):
    root=Path(raw)
    if not root.is_absolute():raise TransferError('Select an absolute recovery directory')
    before=_private_directory(root)
    if {p.name for p in root.iterdir()}!={'contents',identities.RECEIPT}:
        raise TransferError('Unexpected files in the private recovery directory')
    receipt_bytes=identities._private_bytes(root/identities.RECEIPT,32*1024**2)
    receipt=json.loads(receipt_bytes)
    if not isinstance(receipt,dict) or receipt.get('format')!=1 or receipt.get('kind')!='verified-encrypted-staging':
        raise TransferError('A verified encrypted recovery receipt is required')
    files=receipt.get('files');sources=receipt.get('sources')
    if not isinstance(files,dict) or len(files)>transfer.MAX_ENTRIES or not isinstance(sources,dict) or not 1<=len(sources)<=128:
        raise TransferError('Invalid recovery inventory')
    for name,digest in files.items():
        _relative(name)
        if not isinstance(digest,str) or not re.fullmatch('[a-f0-9]{64}',digest):raise TransferError('Invalid recovery checksum')
    original=[]
    for key,raw_source in sources.items():
        if not isinstance(key,str) or not re.fullmatch('[A-Za-z][A-Za-z0-9_]{0,63}',key) or not isinstance(raw_source,str) or not raw_source.startswith('/'):
            raise TransferError('Invalid logical recovery source')
        source=PurePosixPath('/')/_relative(raw_source[1:])
        for previous in original:
            if source.is_relative_to(previous) or previous.is_relative_to(source):raise TransferError('Recovery sources overlap')
        original.append(source)
    contents=root/'contents';_private_directory(contents)
    entries=transfer.inventory(contents)
    if {e['path'] for e in entries if not e['directory']}!=set(files):
        raise TransferError('Recovery files are missing or unexpected')
    for entry in entries:
        path=contents/entry['path'];info=path.lstat()
        if info.st_uid!=os.geteuid() or info.st_mode&0o077 or (not entry['directory'] and info.st_nlink!=1):
            raise TransferError('Recovery ownership, permissions or hard links need review')
        if not entry['directory'] and transfer._hash_file(path,entry['signature'])!=files[entry['path']]:
            raise TransferError('A recovered file changed after verification')
    for source in original:
        path=contents/str(source).lstrip('/')
        if not path.exists() or not path.is_dir():raise TransferError('A logical recovery source is unavailable')
    if transfer.inventory(contents)!=entries or identities._private_bytes(root/identities.RECEIPT,32*1024**2)!=receipt_bytes:
        raise TransferError('Recovery contents changed during inspection')
    after=_private_directory(root)
    if (before.st_dev,before.st_ino)!=(after.st_dev,after.st_ino):raise TransferError('The recovery directory changed')
    return {'root':root,'receipt':receipt,'entries':entries,'receipt_sha256':hashlib.sha256(receipt_bytes).hexdigest()}


def _overlap(first,second):
    return first.is_relative_to(second) or second.is_relative_to(first)


def _preview(cfg,staged_directory,targets):
    verified=verify_staging(staged_directory);root=verified['root'];receipt=verified['receipt']
    if not isinstance(targets,dict) or set(targets)!=set(receipt['sources']):
        raise TransferError('Select exactly one fresh destination for every recovery source')
    stage_location=transfer.filesystem_location(root)
    if not stage_location:raise TransferError('The recovery filesystem identity cannot be confirmed')
    plans={};locations=[];paths=[root];capacity={}
    for key in sorted(targets):
        raw=targets[key]
        if not isinstance(raw,str) or not raw.startswith('/') or any(c in raw for c in '\\\r\n\x00'):
            raise TransferError('Choose canonical absolute recovery destinations')
        destination=Path(raw)
        if destination.resolve()!=destination.absolute() or str(destination)!=raw or '..' in destination.parts:
            raise TransferError('Choose canonical recovery destinations without redirects')
        paths.append(destination)
        source=root/'contents'/receipt['sources'][key].lstrip('/')
        plan=transfer.build_transfer_plan(cfg,str(source),str(destination.parent),destination.name,allow_stopped_containers=True)
        location={**plan['_target_fs'],'path':str(PurePosixPath(plan['_target_fs']['path'])/destination.name)}
        for previous in [stage_location,*locations]:
            if previous['uuid']==location['uuid'] and _overlap(PurePosixPath(previous['path']),PurePosixPath(location['path'])):
                raise TransferError('Recovery destinations overlap through a filesystem alias')
        locations.append(location);plans[key]=plan
        os_reserve=cfg.storage.system_reserve_gb*transfer.GIB if destination.parent.stat().st_dev==Path(destination.anchor).stat().st_dev else 0
        group=capacity.setdefault(location['uuid'],{'bytes':0,'allowance':0,'os_reserve':0,'free':plan['free_bytes']})
        group['bytes']+=plan['bytes'];group['allowance']+=plan['required_bytes']-plan['bytes']-os_reserve
        group['os_reserve']=max(group['os_reserve'],os_reserve);group['free']=min(group['free'],plan['free_bytes'])
    require_disjoint_paths(*paths)
    for group in capacity.values():
        if group['free']<group['bytes']+group['allowance']+group['os_reserve']:raise TransferError('Not enough space for all recovery sources on the destination filesystem')
    fingerprint={'receipt':verified['receipt_sha256'],'entries':verified['entries'],'stage_filesystem':stage_location,
                 'plans':{key:plan['version'] for key,plan in plans.items()},'config':cfg.model_dump(mode='json')}
    public={'version':hashlib.sha256(identities.encode(fingerprint)).hexdigest(),'verified_staging':True,
            'sources':{key:{field:plan[field] for field in ('source','destination','bytes','files','folders')} for key,plan in plans.items()},
            'destination_filesystems':locations,'files':sum(p['files'] for p in plans.values()),'bytes':sum(p['bytes'] for p in plans.values()),
            'source_deleted':False,'live_configuration_changed':False,'users_modified':False,'activation_performed':False,
            'limits':['Fresh private file copies only; credentials, ownership policies, live databases and services are not activated']}
    return public,verified,plans


def preview(cfg:HubConfig,staged_directory,targets):
    return _preview(cfg,staged_directory,targets)[0]


def _verify_copies(verified,plans):
    receipt=verified['receipt'];final_inventories={}
    for key,plan in plans.items():
        prefix=receipt['sources'][key].lstrip('/')
        expected={name[len(prefix)+1:]:digest for name,digest in receipt['files'].items() if name.startswith(prefix+'/')}
        destination=Path(plan['destination']);_private_directory(destination)
        entries=transfer.inventory(destination)
        if {e['path'] for e in entries if not e['directory']}!=set(expected):raise TransferError('Recovered destination inventory changed')
        if {e['path'] for e in entries if e['directory']}!={e['path'] for e in plan['entries'] if e['directory']}:
            raise TransferError('Recovered destination directory inventory changed')
        for entry in entries:
            path=destination/entry['path'];info=path.lstat()
            if info.st_uid!=os.geteuid() or info.st_mode&0o077 or (not entry['directory'] and info.st_nlink!=1):
                raise TransferError('Recovered destination permissions changed')
            if not entry['directory'] and transfer._hash_file(path,entry['signature'])!=expected[entry['path']]:
                raise TransferError('Recovered destination content changed')
        if transfer.inventory(destination)!=entries:raise TransferError('Recovered destination changed during inspection')
        if transfer.filesystem_location(destination.parent)!=plan['_target_fs']:raise TransferError('Recovery destination filesystem changed')
        transfer._idle(Path(plan['source']),destination,allow_stopped_containers=True)
        final_inventories[key]=entries
    # Hashing a later dataset can take a long time. Recheck the earlier ones
    # after *all* hashes, so their earlier success is not a group completion.
    for key,plan in plans.items():
        destination=Path(plan['destination'])
        if transfer.inventory(destination)!=final_inventories[key]:raise TransferError('A recovered dataset changed during final group verification')
        if transfer.filesystem_location(destination.parent)!=plan['_target_fs']:raise TransferError('Recovery destination filesystem changed')


@serialized('storage')
def copy_data(cfg:HubConfig,staged_directory,targets,version):
    proposal,verified,plans=_preview(cfg,staged_directory,targets)
    if version!=proposal['version']:raise TransferError('Recovery conditions changed; inspect the proposal again')
    require_capacity(cfg,state_dir(),64*1024**2)
    directory=state_dir()/'recoveries';directory.mkdir(mode=0o700,parents=True,exist_ok=True)
    path=directory/(uuid.uuid4().hex+'.json')
    journal={'format':1,'kind':'logical-data-recovery','state':'copying','proposal':proposal,'copies':{}}
    replace_bytes(path,identities.encode(journal))
    try:
        for key,plan in plans.items():
            progress('recovering_'+key)
            result=transfer.execute_transfer(cfg,plan['source'],str(Path(plan['destination']).parent),Path(plan['destination']).name,plan['version'],allow_stopped_containers=True)
            journal['copies'][key]={'destination':result['destination'],'report_path':result['report_path']}
            replace_bytes(path,identities.encode(journal))
        current=verify_staging(staged_directory)
        if current['receipt_sha256']!=verified['receipt_sha256'] or current['entries']!=verified['entries']:
            raise TransferError('Recovery staging changed during copying')
        _verify_copies(verified,plans)
        journal['state']='verified';replace_bytes(path,identities.encode(journal))
        return {**proposal,'verified':True,'journal_path':str(path)}
    except Exception as error:
        journal['state']='unconfirmed'
        try:replace_bytes(path,identities.encode(journal))
        except OSError:pass
        raise TransferError('Recovery was not confirmed. Originals and partial destinations were retained; review the recovery journal: '+str(path)) from error
