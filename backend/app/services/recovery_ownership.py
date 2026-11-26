"""Prepare owner-only copies of supported private homes behind a root-only gate.

This normalizes a narrowly supported private-home policy. It does not recreate
arbitrary original ACLs, modify accounts, publish shares or enable access.
"""
from __future__ import annotations

import hashlib
import os
import json
import re
from pathlib import Path, PurePosixPath
import stat
import uuid

from ..operations import serialized,state_dir,current_operation,read_operation
from . import host_recovery as recovery,samba_identity as identities,verified_transfer as transfer
from .atomic_file import replace_bytes
from .capacity_guard import require_capacity
from .runner import run_cmd
from .samba_manager import RESERVED_USERS

TransferError=transfer.TransferError


def _target(name):
    import pwd,grp
    if not isinstance(name,str) or not identities.NAME.fullmatch(name) or name in RESERVED_USERS:
        raise TransferError('Choose a distinct non-system target account')
    try:
        account=pwd.getpwnam(name);primary=grp.getgrgid(account.pw_gid)
        groups=sorted({grp.getgrgid(g).gr_name for g in os.getgrouplist(name,account.pw_gid)})
    except KeyError as error:raise TransferError('A mapped target Linux account or group is unavailable') from error
    if not 1000<account.pw_uid<60000 or not 1000<=account.pw_gid<60000 or primary.gr_name!=name:
        raise TransferError('System, primary administrator or shared-primary-group identities require manual review')
    if account.pw_shell not in ('/usr/sbin/nologin','/sbin/nologin') or set(groups)-{name,'sambashare'}:
        raise TransferError('Target accounts must have a disabled login shell and no privileged supplementary groups')
    shadow=run_cmd(['getent','shadow',name],timeout=5)
    rows=shadow.stdout.splitlines()
    if shadow.returncode or len(rows)!=1:
        raise TransferError('Target Unix password lock cannot be confirmed')
    fields=rows[0].split(':')
    if len(fields)!=9 or fields[0]!=name or not fields[1].startswith(('!','*')):
        raise TransferError('Target Unix password must be locked before preparing private ownership')
    return {'name':name,'uid':account.pw_uid,'gid':account.pw_gid,'shell':account.pw_shell,'groups':groups,'unix_password_locked':True}


def _homes(document,source):
    homes={};shares=document['shares']
    for account in document['accounts']:
        name=account['name'];share=shares.get(name)
        if not isinstance(share,dict) or share.get('name')!=name or share.get('path')!=str(PurePosixPath(source)/name):
            raise TransferError('Each source account needs its own direct private home under CloudData')
        if share.get('guest_ok') is not False or share.get('read_only') is not False or share.get('valid_users')!=[name]:
            raise TransferError('Only explicit writable owner-only private shares are supported')
        extras=share.get('extra_lines')
        if not isinstance(extras,list):raise TransferError('Invalid private-share directives')
        known={'create mask':{'0775','0600'},'directory mask':{'0775','0700'},'force user':{name}}
        seen=set()
        for line in extras:
            if not isinstance(line,str):raise TransferError('Invalid private-share directive')
            if not line.strip() or line.lstrip().startswith(('#',';')):continue
            key,separator,value=line.partition('=');key=key.strip().lower();value=value.strip()
            if not separator or key in seen or key not in known or value not in known[key]:
                raise TransferError('Custom private-share directives need manual permission review')
            seen.add(key)
        homes[name]=name
    if not homes:raise TransferError('No supported private home accounts are available')
    return homes


def _preview(cfg,staged_directory,parent,name,bindings):
    verified=recovery.verify_staging(staged_directory);root=verified['root'];receipt=verified['receipt']
    source=receipt['sources'].get('CloudData')
    if not source:raise TransferError('This recovery has no CloudData dataset')
    document=identities.staged_snapshot(root);homes=_homes(document,source)
    if not isinstance(bindings,dict) or set(bindings)!=set(homes):
        raise TransferError('Explicitly map every source private home to one target account')
    targets={key:_target(bindings[key]) for key in sorted(bindings)}
    if len({t['uid'] for t in targets.values()})!=len(targets):raise TransferError('Private homes must map to distinct target user IDs')
    parent_path=Path(parent)
    if not parent_path.is_absolute() or parent_path.resolve()!=parent_path.absolute():raise TransferError('Choose an existing canonical preparation parent')
    parent_info=parent_path.lstat()
    if not stat.S_ISDIR(parent_info.st_mode) or parent_info.st_uid!=os.geteuid() or parent_info.st_mode&0o022:
        raise TransferError('The preparation parent must be operator-owned and not writable by other accounts')
    cloud=root/'contents'/source.lstrip('/')
    for key in homes:
        path=cloud/key
        if not path.is_dir() or path.is_symlink():raise TransferError('A private home directory is missing')
    plan=transfer.build_transfer_plan(cfg,str(cloud),str(parent_path),name,allow_stopped_containers=True)
    workspace=Path(plan['destination'])
    # Protect the whole verified staging area, not just its CloudData subtree.
    recovery.require_disjoint_paths(root,workspace)
    location=transfer.filesystem_location(root)
    proposed={**plan['_target_fs'],'path':str(PurePosixPath(plan['_target_fs']['path'])/name)}
    if not location or location['uuid']==proposed['uuid'] and recovery._overlap(PurePosixPath(location['path']),PurePosixPath(proposed['path'])):
        raise TransferError('Preparation overlaps staging through a filesystem alias')
    fingerprint={'receipt':verified['receipt_sha256'],'entries':verified['entries'],'copy_version':plan['version'],
                 'identities':targets,'snapshot':identities.fingerprint(document),'config':cfg.model_dump(mode='json')}
    public={'version':hashlib.sha256(identities.encode(fingerprint)).hexdigest(),'workspace':str(workspace),
            'private_homes':{key:{'target':target['name'],'uid':target['uid'],'gid':target['gid'],'path':str(workspace/'data'/key)} for key,target in targets.items()},
            'files':plan['files'],'bytes':plan['bytes'],'unhandled_shares':sorted(set(document['shares'])-set(homes)),
            'normalized_private_policy':True,'original_arbitrary_acls_restored':False,'accounts_modified':False,
            'access_enabled':False,'live_configuration_changed':False,'source_deleted':False}
    return public,verified,targets,plan


def preview(cfg,staged_directory,parent,name,bindings):
    return _preview(cfg,staged_directory,parent,name,bindings)[0]


def _gate(workspace,fd):
    actual=os.fstat(fd);public=workspace.lstat()
    if workspace.is_symlink() or (actual.st_dev,actual.st_ino)!=(public.st_dev,public.st_ino) or actual.st_uid!=0 or stat.S_IMODE(actual.st_mode)!=0o700 or os.listxattr(fd):
        raise TransferError('The private preparation gate changed; no access may be enabled')


def _open_entry(root_fd,relative,directory):
    parts=PurePosixPath(relative).parts
    parent=os.dup(root_fd)
    try:
        for part in parts[:-1]:
            child=os.open(part,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=parent)
            os.close(parent);parent=child
        flags=os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|(os.O_DIRECTORY if directory else 0)
        return os.open(parts[-1],flags,dir_fd=parent)
    finally:os.close(parent)


def _set_owner(fd,uid,gid,directory):
    # Only fresh copied entries are touched. Strip inherited ACLs/capabilities.
    for attribute in os.listxattr(fd):os.removexattr(fd,attribute)
    os.fchown(fd,uid,gid);os.fchmod(fd,0o700 if directory else 0o600);os.fsync(fd)


@serialized('storage')
def prepare(cfg,staged_directory,parent,name,bindings,version):
    if os.name!='posix' or os.geteuid()!=0:raise TransferError('Private ownership preparation requires local Linux root')
    public,verified,targets,plan=_preview(cfg,staged_directory,parent,name,bindings)
    if public['version']!=version:raise TransferError('Ownership conditions changed; review a fresh proposal')
    require_capacity(cfg,state_dir(),64*1024**2)
    recovery._private_directory(state_dir())
    journal_parent=state_dir()/'recoveries';journal_parent.mkdir(mode=0o700,exist_ok=True)
    _journal_parent(journal_parent)
    journal_path=journal_parent/(uuid.uuid4().hex+'.ownership.json')
    journal={'format':1,'kind':'private-ownership-preparation','state':'preparing','operation_id':current_operation().id,'proposal':public,
             'source_receipt_sha256':verified['receipt_sha256'],'targets':targets,'parent_filesystem':plan['_target_fs']}
    replace_bytes(journal_path,identities.encode(journal))
    workspace=Path(public['workspace']);fd=None
    try:
        workspace.mkdir(mode=0o700)
        fd=os.open(workspace,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        _set_owner(fd,0,os.getegid(),True);_gate(workspace,fd)
        live_plan=transfer.build_transfer_plan(cfg,plan['source'],str(workspace),'data',allow_stopped_containers=True)
        if live_plan['entries']!=plan['entries']:raise TransferError('Private data changed before copying')
        transfer.execute_transfer(cfg,plan['source'],str(workspace),'data',live_plan['version'],allow_stopped_containers=True)
        # Compare copied data with the verified staged receipt before chown.
        recovery._verify_copies(verified,{'CloudData':{**live_plan,'entries':plan['entries']}})
        data=workspace/'data';entries=transfer.inventory(data);expected={}
        for account in targets.values():
            if _target(account['name'])!=account:raise TransferError('A target identity changed')
        for entry in entries:
            relative=entry['path'];parts=PurePosixPath(relative).parts
            account=targets.get(parts[0]) if parts else None
            uid,gid=(account['uid'],account['gid']) if account else (0,os.getegid())
            _gate(workspace,fd)
            relative='data' if relative=='.' else 'data/'+relative
            child=_open_entry(fd,relative,entry['directory'])
            try:
                info=os.fstat(child)
                if transfer._signature(info)!=entry['signature'] or (not entry['directory'] and (not stat.S_ISREG(info.st_mode) or info.st_nlink!=1)):
                    raise TransferError('A copied entry changed before ownership preparation')
                _set_owner(child,uid,gid,entry['directory'])
                updated=os.fstat(child)
                if updated.st_uid!=uid or updated.st_gid!=gid or stat.S_IMODE(updated.st_mode)!=(0o700 if entry['directory'] else 0o600) or os.listxattr(child):
                    raise TransferError('Private ownership or permissions were not confirmed')
                expected[entry['path']]=transfer._signature(updated)
            finally:os.close(child)
        for key,account in targets.items():
            if _target(account['name'])!=account:raise TransferError('A target identity changed during preparation')
        final=transfer.inventory(data)
        if {e['path']:e['signature'] for e in final}!=expected:raise TransferError('Prepared data changed during final verification')
        prefix=verified['receipt']['sources']['CloudData'].lstrip('/')+'/'
        for entry in final:
            if not entry['directory'] and transfer._hash_file(data/entry['path'],entry['signature'])!=verified['receipt']['files'][prefix+entry['path']]:
                raise TransferError('Prepared data content differs from the verified receipt')
        if transfer.inventory(data)!=final:raise TransferError('Prepared data changed during hashing')
        current=recovery.verify_staging(staged_directory)
        if current['receipt_sha256']!=verified['receipt_sha256'] or current['entries']!=verified['entries']:raise TransferError('Staging changed during ownership preparation')
        _gate(workspace,fd)
        if transfer.filesystem_location(workspace.parent)!=plan['_target_fs']:raise TransferError('Preparation filesystem changed')
        transfer._idle(Path(plan['source']),workspace,allow_stopped_containers=True)
        os.fsync(fd)
        journal.update(state='verified_private',entries=final,workspace_identity=[os.fstat(fd).st_dev,os.fstat(fd).st_ino])
        encoded=identities.encode(journal)
        if len(encoded)>32*1024**2:raise TransferError('Ownership journal exceeds the supported verification bound')
        replace_bytes(journal_path,encoded)
        return {**public,'ownership_prepared':True,'journal_path':str(journal_path)}
    except Exception as error:
        journal['state']='unconfirmed'
        try:replace_bytes(journal_path,identities.encode(journal))
        except OSError:pass
        raise TransferError('Ownership preparation was not confirmed. Original data and the private partial workspace were retained; review '+str(journal_path)) from error
    finally:
        if fd is not None:os.close(fd)


def _journal_parent(path):
    info=path.lstat()
    # Earlier versions used 0755 here inside the private state root. Keep those
    # parent directories usable without rewriting them or accepting writers.
    if path.resolve()!=path.absolute() or not stat.S_ISDIR(info.st_mode) or info.st_uid!=0 or info.st_mode&0o022:
        raise TransferError('The ownership journal directory is redirected or writable by another account')


def verify(staged_directory,journal_path):
    """Recheck a closed private copy; never authorize or enable live access."""
    if os.name!='posix' or os.geteuid()!=0:raise TransferError('Private ownership verification requires local Linux root')
    recovery._private_directory(state_dir());_journal_parent(state_dir()/'recoveries')
    journal_path=Path(journal_path)
    if journal_path.parent!=state_dir()/'recoveries' or journal_path.resolve()!=journal_path.absolute() or not re.fullmatch('[a-f0-9]{32}\\.ownership\\.json',journal_path.name):
        raise TransferError('Select the original private ownership journal in this NAS state directory')
    raw=identities._private_bytes(journal_path,32*1024**2);journal=json.loads(raw)
    if journal_path.stat().st_nlink!=1 or not isinstance(journal,dict) or journal.get('format')!=1 or journal.get('kind')!='private-ownership-preparation' or journal.get('state')!='verified_private':
        raise TransferError('Ownership preparation did not complete with a supported private journal')
    operation_id=journal.get('operation_id')
    if not isinstance(operation_id,str) or not re.fullmatch('[a-f0-9]{32}',operation_id):raise TransferError('Invalid ownership operation identity')
    def completed():
        operation=read_operation(operation_id)
        if not operation or operation['kind']!='storage' or operation['status']!='succeeded' or operation['needs_review']:
            raise TransferError('The ownership operation must have completed successfully')
    completed()
    verified=recovery.verify_staging(staged_directory)
    if journal.get('source_receipt_sha256')!=verified['receipt_sha256']:raise TransferError('Ownership journal is not bound to this exact staged backup')
    document=identities.staged_snapshot(verified['root']);source=verified['receipt']['sources'].get('CloudData')
    if not source:raise TransferError('The staged CloudData source is missing')
    homes=_homes(document,source);targets=journal.get('targets');proposal=journal.get('proposal')
    if not isinstance(targets,dict) or set(targets)!=set(homes) or not isinstance(proposal,dict) or proposal.get('access_enabled') is not False or proposal.get('normalized_private_policy') is not True:
        raise TransferError('The private ownership mapping or policy is incomplete')
    for target in targets.values():
        if not isinstance(target,dict) or _target(target.get('name'))!=target:raise TransferError('A prepared target identity changed')
    if len({t['uid'] for t in targets.values()})!=len(targets):raise TransferError('Prepared private owners are ambiguous')
    workspace=Path(proposal.get('workspace',''))
    if not workspace.is_absolute() or workspace.resolve()!=workspace.absolute():raise TransferError('The private workspace was redirected')
    recovery.require_disjoint_paths(verified['root'],workspace)
    parent=workspace.parent.lstat()
    if not stat.S_ISDIR(parent.st_mode) or parent.st_uid!=0 or parent.st_mode&0o022:raise TransferError('The private workspace parent changed')
    location=transfer.filesystem_location(workspace.parent)
    if not isinstance(journal.get('parent_filesystem'),dict) or not location or location!=journal['parent_filesystem']:
        raise TransferError('The preparation filesystem identity changed')
    expected_homes={key:{'target':t['name'],'uid':t['uid'],'gid':t['gid'],'path':str(workspace/'data'/key)} for key,t in targets.items()}
    if proposal.get('private_homes')!=expected_homes:raise TransferError('Private home paths or mappings changed')
    fd=os.open(workspace,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        _gate(workspace,fd)
        if journal.get('workspace_identity')!=[os.fstat(fd).st_dev,os.fstat(fd).st_ino] or {p.name for p in workspace.iterdir()}!={'data'}:
            raise TransferError('The original private workspace or its inventory changed')
        data=workspace/'data';entries=transfer.inventory(data)
        if entries!=journal.get('entries'):raise TransferError('Prepared data metadata or inventory changed')
        cloud=verified['root']/'contents'/source.lstrip('/');source_entries=transfer.inventory(cloud)
        if [(e['path'],e['directory']) for e in entries]!=[(e['path'],e['directory']) for e in source_entries]:
            raise TransferError('Prepared data no longer matches the staged CloudData inventory')
        prefix=source.lstrip('/')+'/'
        for entry in entries:
            parts=PurePosixPath(entry['path']).parts;target=targets.get(parts[0]) if parts else None
            uid,gid=(target['uid'],target['gid']) if target else (0,os.fstat(fd).st_gid)
            relative='data' if entry['path']=='.' else 'data/'+entry['path']
            child=_open_entry(fd,relative,entry['directory'])
            try:
                info=os.fstat(child)
                if transfer._signature(info)!=entry['signature'] or info.st_uid!=uid or info.st_gid!=gid or stat.S_IMODE(info.st_mode)!=(0o700 if entry['directory'] else 0o600) or os.listxattr(child) or not entry['directory'] and info.st_nlink!=1:
                    raise TransferError('Prepared data ownership, permissions, attributes or links changed')
            finally:os.close(child)
            if not entry['directory'] and transfer._hash_file(data/entry['path'],entry['signature'])!=verified['receipt']['files'].get(prefix+entry['path']):
                raise TransferError('Prepared data content no longer matches the staged backup')
        if transfer.inventory(data)!=entries:raise TransferError('Prepared data changed during verification')
        for target in targets.values():
            if _target(target['name'])!=target:raise TransferError('A prepared identity changed during verification')
        current=recovery.verify_staging(staged_directory)
        if current['receipt_sha256']!=verified['receipt_sha256'] or current['entries']!=verified['entries']:
            raise TransferError('Staging changed during ownership verification')
        if transfer.filesystem_location(workspace.parent)!=location or identities._private_bytes(journal_path,32*1024**2)!=raw:
            raise TransferError('Ownership provenance or filesystem changed during verification')
        if transfer.inventory(data)!=entries or {p.name for p in workspace.iterdir()}!={'data'}:
            raise TransferError('Prepared data changed during final provenance checks')
        completed();_gate(workspace,fd)
        return {'ownership_verified':True,'workspace':str(workspace),'private_homes':expected_homes,'access_enabled':False,'activation_authorized':False}
    finally:os.close(fd)
