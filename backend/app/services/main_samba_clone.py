"""Read/copy a stopped main SAM context into a sealed private clone only.

This does not merge recovered accounts, publish main files or authorize access.
Live configuration/group/session compatibility remains explicitly unverified.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import stat

from ..operations import serialized,state_dir,current_operation,read_operation
from . import recovery_accounts as accounts,recovery_credentials as credentials,host_recovery as recovery
from . import samba_identity as identities,samba_policy_restore as policy,samba_candidate_merge as merge
from . import storage_transaction as transaction,verified_transfer as transfer,recovery_candidate as candidate
from .main_samba_snapshot import unix_bindings
from .atomic_file import replace_bytes
from .capacity_guard import require_capacity
from .monitored_command import run_monitored

TransferError=transfer.TransferError
READY='main-clone-ready.json';SNAPSHOT='main-native.json'
PROFILE=('logon home','logon path','logon drive','logon script')


def _parameter(config,name):
    return identities._checked(['testparm','-s','--parameter-name='+name,str(config)]).strip()


def _source_file(path,*,private=True):
    path=Path(path);info=path.lstat()
    if any(c in str(path) for c in '\\\r\n\x00:;%#[]\"\'=') or not path.is_absolute() or path.resolve()!=path.absolute() or not stat.S_ISREG(info.st_mode) or info.st_uid!=0 or info.st_nlink!=1 or info.st_size>16*1024**2 or (stat.S_IMODE(info.st_mode)!=0o600 if private else info.st_mode&0o022) or os.listxattr(path):raise TransferError('Main Samba source metadata requires review')
    return {'path':str(path),'signature':transfer._signature(info),'sha256':transfer._hash_file(path,transfer._signature(info))}


def _source_inventory():
    accounts._root();transaction._samba_stopped();nss=accounts._policy()
    config=Path(os.environ.get('SELFHOST_NAS_SMB_CONF','/etc/samba/smb.conf'))
    conf=_source_file(config,private=False)
    raw=config.read_text()
    if any(' '.join(line.split('=',1)[0].lower().split()) in ('include','config backend','registry shares') for line in raw.splitlines() if '=' in line):raise TransferError('Included/registry Samba configuration needs separate review')
    if _parameter(config,'server role').lower() not in ('standalone server','role_standalone') or _parameter(config,'passdb backend').lower()!='tdbsam':raise TransferError('Only standalone native tdbsam can be cloned')
    names={key:_parameter(config,key).upper() for key in ('netbios name','workgroup')}
    policy.private_config(Path('/private/validation'),netbios=names['netbios name'],workgroup=names['workgroup'])
    private=Path(_parameter(config,'private dir'));state=Path(_parameter(config,'state directory'))
    database=transaction.samba_database_path()
    if private/'passdb.tdb'!=database:raise TransferError('Main SAM path differs from the resolved native configuration')
    directories={}
    for directory in (private,state,config.parent):
        info=directory.lstat()
        if not directory.is_absolute() or directory.resolve()!=directory.absolute() or not stat.S_ISDIR(info.st_mode) or info.st_uid!=0 or info.st_mode&0o022:raise TransferError('Main Samba source directory requires review')
        directories[str(directory)]=[info.st_uid,info.st_gid,stat.S_IMODE(info.st_mode)]
    files={role:_source_file(path) for role,path in (('private/passdb.tdb',database),('private/secrets.tdb',private/'secrets.tdb'),('state/account_policy.tdb',state/'account_policy.tdb'))}
    profile={key:_parameter(config,key) for key in PROFILE}
    transaction._samba_stopped()
    if _source_file(config,private=False)!=conf:raise TransferError('Main Samba configuration changed during inventory')
    return {'format':1,'config':conf,'files':files,'directories':directories,'netbios':names['netbios name'],'workgroup':names['workgroup'],'profile':profile,'nss':nss}


def _source():
    try:return _source_inventory()
    except (OSError,transaction.StorageRecoveryError) as error:
        raise TransferError('Stopped main-Samba source files or metadata could not be confirmed') from error


def _location(name):
    if not isinstance(name,str) or not re.fullmatch('[a-z][a-z0-9_-]{1,36}',name):raise TransferError('Choose a fresh private main-clone name')
    root=state_dir()/'recovery-credentials'
    if root.exists():recovery._private_directory(root)
    if root.resolve()!=root.absolute() or any(c in str(root) for c in '\\\r\n\x00:;%#[]\"\'='):raise TransferError('Private clone parent is redirected or contains Samba substitutions/delimiters')
    return root/name


def preview(cfg,name):
    recovery._private_directory(state_dir());source=_source();bundle=_location(name)
    if os.path.lexists(bundle):raise TransferError('Never reuse an existing or interrupted main clone')
    return {'version':identities.fingerprint({'source':source,'bundle':str(bundle)}),'bundle':str(bundle),'access_enabled':False,'live_compatibility_verified':False}


def _capture(bundle,source,check):
    captured=bytearray()
    def consume(block):
        captured.extend(block)
        if len(captured)>merge.MAX_BYTES:raise TransferError('Private main snapshot exceeds its bound')
    helper=Path(__file__).resolve().parents[3]/'scripts/main_samba_clone_native.py'
    result=run_monitored(['/usr/bin/python3','-I',str(helper),'--config',str(bundle/'smb.conf'),'--netbios',source['netbios'],'--workgroup',source['workgroup']],check,timeout=120,stdout_consumer=consume,
                         env={'PATH':'/usr/sbin:/usr/bin:/sbin:/bin','HOME':'/nonexistent','LC_ALL':'C'})
    if result.returncode:raise TransferError('Private main snapshot native capture failed')
    value=json.loads(captured)
    if not isinstance(value,dict) or set(value)!={'snapshot','unix'}:raise TransferError('Unexpected main snapshot result')
    value['snapshot']=merge.validate_snapshot(value['snapshot'])
    if identities.encode(value['unix'])!=identities.encode(unix_bindings(value['snapshot']['accounts'])):raise TransferError('Main account bindings changed')
    return value


@serialized('storage')
def prepare(cfg,name,version):
    proposed=preview(cfg,name)
    if proposed['version']!=version:raise TransferError('Main clone conditions changed; refresh the preview')
    source=_source();bundle=_location(name);require_capacity(cfg,state_dir(),96*1024**2)
    op=current_operation().id;job_path=state_dir()/'main-clone-jobs'/(op+'.json')
    job={'format':1,'kind':'private-main-samba-clone','operation_id':op,'state':'copying','source':source,'proposal':proposed}
    replace_bytes(job_path,identities.encode(job));fd=None
    try:
        bundle.parent.mkdir(mode=0o700,exist_ok=True);bundle.mkdir(mode=0o700)
        for name in ('private','state','lock','cache','pid','rpc'):(bundle/name).mkdir(mode=0o700)
        for role,record in source['files'].items():replace_bytes(bundle/role,identities._private_bytes(Path(record['path']),16*1024**2))
        replace_bytes(bundle/'main-smb.conf',Path(source['config']['path']).read_bytes())
        replace_bytes(bundle/'smb.conf',policy.private_config(bundle,netbios=source['netbios'],workgroup=source['workgroup']))
        if any(_parameter(bundle/'smb.conf',key)!=value for key,value in source['profile'].items()):raise TransferError('Custom main logon/profile defaults need separate review')
        fd=os.open(bundle,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        def check():
            transaction._samba_stopped();policy.guard(bundle/'smb.conf',fd,netbios=source['netbios'],workgroup=source['workgroup'])
            if accounts._policy()!=source['nss']:raise TransferError('Local identity providers changed')
        # Only private clones enter native Samba; originals are read/hash/copy only.
        first=_capture(bundle,source,check);second=_capture(bundle,source,check)
        if identities.encode(first)!=identities.encode(second):raise TransferError('Independent native main-clone reads disagree')
        for role,record in source['files'].items():
            if transfer._hash_file(bundle/role)!=record['sha256']:raise TransferError('Native capture changed the cloned source image')
        if _source()!=source:raise TransferError('Original main context changed while preparing its clone')
        replace_bytes(bundle/SNAPSHOT,identities.encode(first));credentials._harden(bundle);check()
        files,directories=candidate._manifest(bundle)
        ready={'format':1,'kind':'private-main-samba-clone','operation_id':op,'source_sha256':identities.fingerprint(source),'files':files,'directories':directories,'access_enabled':False,'live_compatibility_verified':False}
        replace_bytes(bundle/READY,identities.encode(ready));credentials._gate(bundle,fd)
        job['state']='prepared_private';replace_bytes(job_path,identities.encode(job))
        return {**proposed,'main_clone_prepared':True,'account_count':len(first['snapshot']['accounts']),'journal_path':str(job_path)}
    except Exception as error:
        job['state']='unconfirmed'
        try:replace_bytes(job_path,identities.encode(job))
        except OSError:pass
        raise TransferError('Private main clone was not confirmed; originals and partial work retained: '+str(job_path)) from error
    finally:
        if fd is not None:os.close(fd)


def verify(cfg,name):
    accounts._root();recovery._private_directory(state_dir());source=_source();bundle=_location(name)
    fd=os.open(bundle,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        credentials._gate(bundle,fd);raw=identities._private_bytes(bundle/READY,4*1024**2);ready=json.loads(raw)
        if not isinstance(ready,dict) or type(ready.get('format')) is not int or ready['format']!=1 or ready.get('kind')!='private-main-samba-clone' or ready.get('source_sha256')!=identities.fingerprint(source) or ready.get('access_enabled') is not False or ready.get('live_compatibility_verified') is not False:raise TransferError('Main clone is not bound to the current stopped source')
        op=ready.get('operation_id')
        if not isinstance(op,str) or not re.fullmatch('[a-f0-9]{32}',op):raise TransferError('Invalid main-clone operation')
        job=identities._private_json(state_dir()/'main-clone-jobs'/(op+'.json'),4*1024**2);operation=read_operation(op)
        if not isinstance(job,dict) or job.get('kind')!='private-main-samba-clone' or job.get('operation_id')!=op or job.get('state')!='prepared_private' or job.get('source')!=source or not isinstance(job.get('proposal'),dict) or job['proposal'].get('bundle')!=str(bundle) or not operation or operation['kind']!='storage' or operation['status']!='succeeded' or operation['needs_review']:raise TransferError('Main-clone operation did not complete successfully')
        files=ready.get('files');entries=transfer.inventory(bundle)
        if not isinstance(files,dict) or {e['path'] for e in entries if not e['directory']}!={*files,READY} or [e['path'] for e in entries if e['directory']]!=ready.get('directories') or SNAPSHOT not in files:raise TransferError('Main clone inventory changed')
        for entry in entries:
            path=bundle/entry['path'];info=path.lstat()
            if info.st_uid!=0 or stat.S_IMODE(info.st_mode)!=(0o700 if entry['directory'] else 0o600) or os.listxattr(path) or not entry['directory'] and info.st_nlink!=1:raise TransferError('Private main-clone metadata changed')
            if not entry['directory'] and entry['path']!=READY and transfer._hash_file(path,entry['signature'])!=files[entry['path']]:raise TransferError('Private main-clone bytes changed')
        snapshot=identities._private_json(bundle/SNAPSHOT,merge.MAX_BYTES)
        snapshot['snapshot']=merge.validate_snapshot(snapshot['snapshot'])
        if identities.encode(snapshot['unix'])!=identities.encode(unix_bindings(snapshot['snapshot']['accounts'])) or _source()!=source or identities._private_bytes(bundle/READY,4*1024**2)!=raw or transfer.inventory(bundle)!=entries or identities._private_bytes(bundle/'smb.conf',65536)!=policy.private_config(bundle,netbios=source['netbios'],workgroup=source['workgroup']):raise TransferError('Main source, identity bindings or clone configuration changed')
        credentials._gate(bundle,fd)
        return {'main_clone_verified':True,'bundle':str(bundle),'account_count':len(snapshot['snapshot']['accounts']),'access_enabled':False,'live_compatibility_verified':False}
    finally:os.close(fd)
