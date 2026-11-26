"""Reserve new locked Linux identities, never import credentials or activate access."""
from __future__ import annotations

import hashlib
import os
import stat
from pathlib import Path

from ..operations import serialized,state_dir,current_operation,progress
from . import host_recovery as recovery,samba_identity as identities,recovery_ownership as ownership
from .atomic_file import replace_bytes
from .capacity_guard import require_capacity
from .runner import run_cmd
from .samba_manager import RESERVED_USERS

TransferError=recovery.TransferError
LOW,HIGH=20000,60000


def _root():
    if os.name!='posix' or os.geteuid()!=0:raise TransferError('Account reservation requires local Linux root')


def _parse_policy(raw):
    rows={}
    for line in raw.decode().splitlines():
        line=line.split('#',1)[0]
        if ':' not in line:continue
        key,value=line.split(':',1);key=key.strip()
        if key=='subid' and value.split()!=['files']:
            raise TransferError('Subordinate identity providers require local files and explicit review')
        if key in ('passwd','group','shadow'):
            providers=value.split()
            if key in rows or 'files' not in providers or set(providers)-{'files','systemd'}:
                raise TransferError('Recovery account creation supports local files/systemd identities only')
            rows[key]=providers
    if set(rows)!={'passwd','group','shadow'}:raise TransferError('Local user/group/shadow providers could not be confirmed')
    return hashlib.sha256(raw).hexdigest()


def _policy():
    path=Path('/etc/nsswitch.conf');info=path.lstat()
    if not stat.S_ISREG(info.st_mode) or path.is_symlink() or info.st_uid!=0 or info.st_mode&0o022 or info.st_size>32768:raise TransferError('Review the local account-provider configuration')
    return _parse_policy(path.read_bytes())


def _samba(cfg):
    state=run_cmd(['systemctl','is-active','smbd.service'],timeout=5)
    if state.returncode not in (3,4) or state.stdout.strip() not in ('inactive','failed','unknown'):
        raise TransferError('Stop Samba before reserving recovery accounts')
    snapshot=identities.capture(cfg)
    if snapshot is None:
        raise TransferError('A reviewed native Samba configuration is required to rule out old credentials; no accounts were created')
    return snapshot


def _ledger():
    path=state_dir()/'recovery-accounts'/'reservations.json'
    if not path.exists() and not path.is_symlink():return path,[]
    document=identities._private_json(path,2*1024**2)
    if not isinstance(document,dict) or document.get('format')!=1 or document.get('kind')!='recovery-account-reservations':
        raise TransferError('Recovery account reservations require review; no IDs were reused')
    ids=document.get('ids')
    if not isinstance(ids,list) or len(ids)>HIGH-LOW or any(type(i) is not int or not LOW<=i<HIGH for i in ids) or len(set(ids))!=len(ids):
        raise TransferError('Invalid recovery account reservations; no IDs were reused')
    return path,ids


def _parse_subids(raw):
    rows=[]
    for line in raw.decode().splitlines():
        if not line.strip() or line.lstrip().startswith('#'):continue
        parts=line.split(':')
        if len(parts)!=3 or not parts[0] or any(c.isspace() for c in parts[0]) or not parts[1].isdigit() or not parts[2].isdigit():
            raise TransferError('Subordinate identity records require review')
        start,count=int(parts[1]),int(parts[2])
        if count<1 or start+count>2**32:raise TransferError('Subordinate identity ranges require review')
        rows.append((parts[0],start,count))
    return rows


def _subids():
    digest=hashlib.sha256();rows=[]
    for filename in ('/etc/subuid','/etc/subgid'):
        path=Path(filename);raw=b''
        if path.exists() or path.is_symlink():
            info=path.lstat()
            if not stat.S_ISREG(info.st_mode) or path.is_symlink() or info.st_uid!=0 or info.st_mode&0o022 or info.st_size>4*1024**2:
                raise TransferError('Local subordinate identity files require review')
            raw=path.read_bytes()
        digest.update(filename.encode()+b'\x00'+raw+b'\x00');rows.extend(_parse_subids(raw))
    return digest.hexdigest(),rows


def _absent(name,number=None):
    import pwd,grp
    lookups=[(pwd.getpwnam,name),(grp.getgrnam,name)]
    if number is not None:lookups.extend([(pwd.getpwuid,number),(grp.getgrgid,number)])
    for lookup,value in lookups:
        try:lookup(value)
        except KeyError:continue
        raise TransferError('A recovery account name or numeric ID is already in use; choose a fresh proposal')


def _preview(cfg,staged_directory,mapping):
    import pwd,grp
    _root();policy=_policy();verified=recovery.verify_staging(staged_directory)
    doc=identities.staged_snapshot(verified['root']);accounts=doc['accounts']
    if not accounts or not isinstance(mapping,dict) or set(mapping)!={a['name'] for a in accounts}:
        raise TransferError('Explicitly map every saved account to a new local account name')
    main=_samba(cfg);main_names={a['name'] for a in main['accounts']} if main else set()
    path,reserved=_ledger();used=set(reserved);subid_version,delegations=_subids()
    for owner,start,count in delegations:
        if owner.isdigit():used.add(int(owner))
        used.update(range(max(LOW,start),min(HIGH,start+count)))
    current_users=pwd.getpwall()
    used.update(p.pw_uid for p in current_users);used.update(p.pw_gid for p in current_users)
    used.update(g.gr_gid for g in grp.getgrall())
    used.update(a['uid'] for a in accounts);used.update(a['gid'] for a in accounts)
    rows=[];names=set();candidate=LOW
    for source in sorted(mapping):
        name=mapping[source]
        if not isinstance(name,str) or not identities.NAME.fullmatch(name) or name in RESERVED_USERS or name in names or name in main_names or any(owner==name for owner,_,_ in delegations):
            raise TransferError('Choose distinct fresh non-system account names without existing Samba credentials')
        names.add(name);_absent(name)
        while candidate<HIGH:
            if candidate not in used:
                try:_absent(name,candidate)
                except TransferError:used.add(candidate)
                else:break
            candidate+=1
        if candidate>=HIGH:raise TransferError('The supported recovery ID range is exhausted; review reservations')
        rows.append({'source':source,'target':name,'uid':candidate,'gid':candidate});used.add(candidate);candidate+=1
    fingerprint={'receipt':verified['receipt_sha256'],'entries':verified['entries'],'snapshot':identities.fingerprint(doc),
                 'main_samba':identities.fingerprint(main),'policy':policy,'subids':subid_version,'reserved':reserved,'accounts':rows,'config':cfg.model_dump(mode='json')}
    public={'version':hashlib.sha256(identities.encode(fingerprint)).hexdigest(),'accounts':rows,'existing_accounts_modified':False,
            'original_numeric_ids_applied':False,'credentials_imported':False,'access_enabled':False,'home_directories_created':False}
    return public,verified,path,reserved,policy,main,subid_version


def preview(cfg,staged_directory,mapping):return _preview(cfg,staged_directory,mapping)[0]


def _command(argv):
    result=run_cmd(argv,timeout=30)
    if result.returncode:raise TransferError('A local account command was not confirmed; partial locked identities require review')


def _confirm(row):
    import pwd
    target=ownership._target(row['target']);account=pwd.getpwnam(row['target'])
    if target['uid']!=row['uid'] or target['gid']!=row['gid'] or target['groups']!=[row['target']] or account.pw_dir!='/nonexistent':
        raise TransferError('New account attributes differ from the reserved identity')
    if any(owner==row['target'] or owner.isdigit() and int(owner)==row['uid'] for owner,_,_ in _subids()[1]):
        raise TransferError('Unexpected subordinate ID delegation requires review')
    return target


@serialized('storage')
def create(cfg,staged_directory,mapping,version):
    public,verified,ledger_path,reserved,policy,main,subid_version=_preview(cfg,staged_directory,mapping)
    if public['version']!=version:raise TransferError('Account conditions changed; review a fresh proposal')
    require_capacity(cfg,state_dir(),64*1024**2)
    job_path=state_dir()/'recovery-accounts'/(current_operation().id+'.json')
    job={'format':1,'kind':'locked-recovery-accounts','operation_id':current_operation().id,'state':'reserving','source_receipt_sha256':verified['receipt_sha256'],'proposal':public,'confirmed':[]}
    replace_bytes(job_path,identities.encode(job))
    try:
        # Durable reservation precedes every OS change. Never recycle on error.
        replace_bytes(ledger_path,identities.encode({'format':1,'kind':'recovery-account-reservations','ids':sorted([*reserved,*[r['uid'] for r in public['accounts']]])}))
        job['state']='creating';replace_bytes(job_path,identities.encode(job))
        for row in public['accounts']:
            progress('creating_locked_recovery_accounts')
            if _policy()!=policy or _subids()[0]!=subid_version or identities.fingerprint(_samba(cfg))!=identities.fingerprint(main):raise TransferError('Account providers, delegations or Samba state changed')
            _absent(row['target'],row['uid'])
            job['attempting']={**row,'step':'groupadd'};replace_bytes(job_path,identities.encode(job))
            _command(['/usr/sbin/groupadd','--gid',str(row['gid']),row['target']])
            import grp
            group=grp.getgrnam(row['target'])
            if group.gr_gid!=row['gid'] or group.gr_mem:raise TransferError('The new primary group could not be confirmed')
            job['attempting']={**row,'step':'useradd'};replace_bytes(job_path,identities.encode(job))
            _command(['/usr/sbin/useradd','--no-create-home','--no-user-group','--uid',str(row['uid']),'--gid',str(row['gid']),
                      '--home-dir','/nonexistent','--shell','/usr/sbin/nologin','--password','!','--no-log-init',
                      '-K','SUB_UID_COUNT=0','-K','SUB_GID_COUNT=0',row['target']])
            _confirm(row);job['confirmed'].append(row);replace_bytes(job_path,identities.encode(job))
        for row in public['accounts']:_confirm(row)
        current=recovery.verify_staging(staged_directory)
        if current['receipt_sha256']!=verified['receipt_sha256'] or current['entries']!=verified['entries'] or _policy()!=policy or _subids()[0]!=subid_version or identities.fingerprint(_samba(cfg))!=identities.fingerprint(main):
            raise TransferError('Recovery inputs, account providers or Samba state changed')
        job.pop('attempting',None);job['state']='locked_accounts_verified';replace_bytes(job_path,identities.encode(job))
        return {**public,'creation_confirmed':True,'journal_path':str(job_path)}
    except Exception as error:
        job['state']='unconfirmed'
        try:replace_bytes(job_path,identities.encode(job))
        except OSError:pass
        raise TransferError('Recovery account creation was not confirmed. Reserved IDs and any partial locked accounts were retained; review '+str(job_path)) from error
