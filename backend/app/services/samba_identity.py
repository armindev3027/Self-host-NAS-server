"""Private portable Samba credentials; recovery planning never changes users.

NT hashes are authentication secrets. Only the encrypted-backup path calls
capture; public previews expose counts/fingerprints, never account documents.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import stat

from .runner import run_cmd
from .verified_transfer import TransferError, _hash_file, _read_file, _signature
from . import samba_policy

SNAPSHOT='samba-identities.json'
RECEIPT='NAS-RECOVERY.json'
MAX_BYTES=2*1024**2
MAX_ACCOUNTS=1024
NAME=re.compile(r'^[a-z][a-z0-9_-]{1,24}$')
HASH=re.compile(r'^[A-Fa-f0-9]{32}$')
RESERVED={'root','daemon','bin','sys','sync','nobody','admin','nas-web','selfhost-nas-proxy','postgres','filebrowser','immich'}


def encode(document):
    return json.dumps(document,sort_keys=True,separators=(',',':'),ensure_ascii=True).encode()


def fingerprint(document):
    return hashlib.sha256(encode(document)).hexdigest()


def validate(document):
    if not isinstance(document,dict) or type(document.get('format')) is not int or document['format'] not in (1,2) or document.get('kind')!='samba-standalone-identities':
        raise TransferError('Unsupported LAN account snapshot')
    accounts=document.get('accounts');shares=document.get('shares')
    if not isinstance(accounts,list) or len(accounts)>MAX_ACCOUNTS or not isinstance(shares,dict) or len(shares)>1024:
        raise TransferError('Invalid LAN account snapshot size')
    seen=set();uids=set()
    for account in accounts:
        if not isinstance(account,dict):raise TransferError('Invalid LAN account entry')
        name=account.get('name')
        if not isinstance(name,str) or not NAME.fullmatch(name) or name in RESERVED or name in seen:
            raise TransferError('LAN account names need review')
        seen.add(name)
        if type(account.get('uid')) is not int or not 1000<=account['uid']<60000 or type(account.get('gid')) is not int or account['gid']<1:
            raise TransferError('System identities cannot be automatically recovered as LAN accounts')
        if account['uid'] in uids:raise TransferError('LAN accounts reuse a Linux user ID; review their identity mapping')
        uids.add(account['uid'])
        if not isinstance(account.get('nt_hash'),str) or not HASH.fullmatch(account['nt_hash']):
            raise TransferError('LAN account credential state needs review')
        flags=account.get('flags')
        if not isinstance(flags,str) or not re.fullmatch(r'\[[A-Z ]{1,16}\]',flags) or 'U' not in flags or any(flag in flags for flag in 'NWSI'):
            raise TransferError('Only password-protected standalone user accounts are supported')
        if not isinstance(account.get('last_change'),str) or not re.fullmatch(r'LCT-[A-Fa-f0-9]{8}',account['last_change']):
            raise TransferError('Invalid LAN account credential metadata')
        groups=account.get('groups')
        if not isinstance(groups,list) or len(groups)>256 or any(not isinstance(g,str) or len(g)>128 or any(c in g for c in '\n\r\x00') for g in groups):
            raise TransferError('Invalid LAN group metadata')
    if document['format']==2:
        try:samba_policy.validate(document.get('account_policies'),seen)
        except ValueError as error:raise TransferError('LAN account policy capture is incomplete or unsupported') from error
        if any(document['account_policies']['accounts'][a['name']]['pass_last_set_time']!=int(a['last_change'][4:],16) for a in accounts):
            raise TransferError('LAN account policies and portable credentials have different password metadata')
    if len(encode(document))>MAX_BYTES:raise TransferError('LAN account snapshot exceeds the supported size')
    return document


def _checked(argv):
    result=run_cmd(argv,timeout=15)
    if result.returncode:raise TransferError('LAN account state could not be read safely; no credential snapshot was confirmed')
    return result.stdout


def _capture_policy(path,accounts):
    helper=Path(__file__).resolve().parents[3]/'scripts/samba_policy.py'
    result=run_cmd(['/usr/bin/python3','-I',str(helper),'--config',str(path)],timeout=30,input_text=encode(accounts).decode())
    if result.returncode or len(result.stdout.encode())>MAX_BYTES:
        raise TransferError('Native Samba policy capture failed; install/review python3-samba before backing up identities')
    try:return samba_policy.validate(json.loads(result.stdout),[a['name'] for a in accounts])
    except (ValueError,TypeError) as error:raise TransferError('Native Samba policy capture was not confirmed') from error


def capture(cfg):
    from .samba_manager import get_smb_conf_path,parse_smb_conf
    path=get_smb_conf_path()
    if not cfg.modules.samba.enabled and not path.exists():return None
    if os.name!='posix' or not path.is_file() or path.is_symlink():
        raise TransferError('Configure and review native Samba before backing up LAN identities')
    activity=run_cmd(['systemctl','is-active','smbd.service'],timeout=5)
    if activity.returncode not in (3,4):raise TransferError('Stop Samba before taking a LAN credential snapshot')
    role=_checked(['testparm','-s','--parameter-name=server role',str(path)]).strip().lower()
    backend=_checked(['testparm','-s','--parameter-name=passdb backend',str(path)]).strip().lower()
    if role not in ('standalone server','role_standalone') or backend!='tdbsam':
        raise TransferError('LAN identity backup currently supports the standalone local tdbsam profile only')
    before=_hash_file(path)
    raw=_checked(['pdbedit','-s',str(path),'-L','-w'])
    if len(raw.encode())>MAX_BYTES:raise TransferError('LAN identity export exceeds the supported size')
    import pwd,grp
    accounts=[]
    for line in raw.splitlines():
        if not line.strip():continue
        parts=line.split(':')
        if len(parts)!=7 or parts[-1]!='' or not parts[1].isdigit():
            raise TransferError('Unrecognized LAN credential export; manual review is required')
        name,uid,_,nt_hash,flags,last_change,_=parts
        try:
            unix=pwd.getpwnam(name)
            groups=sorted({g.gr_name for g in grp.getgrall() if name in g.gr_mem or g.gr_gid==unix.pw_gid})
        except KeyError as error:raise TransferError('A LAN account has no matching Linux identity') from error
        if unix.pw_uid!=int(uid):raise TransferError('LAN/Linux user IDs do not match; no portable snapshot was confirmed')
        accounts.append({'name':name,'uid':unix.pw_uid,'gid':unix.pw_gid,'groups':groups,'nt_hash':nt_hash.upper(),'flags':flags,'last_change':last_change})
    policies=_capture_policy(path,accounts)
    if _checked(['pdbedit','-s',str(path),'-L','-w'])!=raw:raise TransferError('LAN credentials changed during policy capture')
    _,shares=parse_smb_conf()
    if _hash_file(path)!=before:raise TransferError('LAN configuration changed during identity backup')
    document={'format':2,'kind':'samba-standalone-identities','accounts':sorted(accounts,key=lambda row:row['name']),'account_policies':policies,'shares':shares,'source_smb_conf_sha256':before,'unix_passwords_included':False,'supplementary_groups_auto_granted':False}
    return validate(document)


def _private_bytes(path,limit):
    path=Path(path);info=path.lstat()
    if path.is_symlink() or not stat.S_ISREG(info.st_mode) or info.st_size>limit or info.st_uid!=os.geteuid() or info.st_mode&0o077:
        raise TransferError('Use the original private recovery files owned by the recovery operator')
    with _read_file(path,_signature(info)) as source:
        raw=source.read(limit+1)
        if len(raw)>limit or _signature(os.fstat(source.fileno()))!=_signature(info) or _signature(path.lstat())!=_signature(info):
            raise TransferError('Private recovery metadata changed while reading')
        return raw


def _private_json(path,limit):
    return json.loads(_private_bytes(path,limit))


def staged_snapshot(root):
    root=Path(root)
    info=root.lstat()
    if root.is_symlink() or root.resolve()!=root.absolute() or not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.geteuid() or info.st_mode&0o077:
        raise TransferError('Select the private verified recovery directory')
    receipt=_private_json(root/RECEIPT,32*1024**2)
    if not isinstance(receipt,dict) or receipt.get('format')!=1 or receipt.get('kind')!='verified-encrypted-staging':
        raise TransferError('A verified encrypted recovery record is required')
    relative=receipt.get('samba_identity_file')
    if not isinstance(relative,str) or not relative or any(c in relative for c in '\\\x00:') or Path(relative).is_absolute() or '..' in Path(relative).parts:
        raise TransferError('This recovery has no supported LAN account snapshot')
    path=root/'contents'/relative
    if path.resolve()!=path.absolute():raise TransferError('Redirected recovery metadata requires review')
    files=receipt.get('files')
    if not isinstance(files,dict):raise TransferError('Invalid verified recovery file record')
    digest=files.get(relative)
    raw=_private_bytes(path,MAX_BYTES)
    if not isinstance(digest,str) or not re.fullmatch('[a-f0-9]{64}',digest) or hashlib.sha256(raw).hexdigest()!=digest:
        raise TransferError('Recovered LAN account metadata changed after verification')
    if (root.lstat().st_dev,root.lstat().st_ino)!=(info.st_dev,info.st_ino):
        raise TransferError('The selected recovery directory changed')
    return validate(json.loads(raw))


def preview(document,name_map=None):
    """Plan fresh identities only; do not reuse UIDs or grant source groups."""
    import pwd,grp
    document=validate(document);mapping=name_map or {}
    if not isinstance(mapping,dict) or set(mapping)-{a['name'] for a in document['accounts']}:
        raise TransferError('Invalid LAN account name mapping')
    rows=[];targets=set()
    for account in document['accounts']:
        name=mapping.get(account['name'],account['name'])
        if not isinstance(name,str) or not NAME.fullmatch(name) or name in RESERVED or name in targets:
            raise TransferError('Recovery names must be distinct non-system account names')
        targets.add(name);conflicts=[]
        try:pwd.getpwnam(name);conflicts.append('existing_linux_user')
        except KeyError:pass
        try:grp.getgrnam(name);conflicts.append('existing_linux_group')
        except KeyError:pass
        rows.append({'source_name':account['name'],'target_name':name,'source_uid':account['uid'],'source_gid':account['gid'],'target_uid':'allocate_fresh','conflicts':conflicts})
    return {'eligible':not any(row['conflicts'] for row in rows),'accounts':rows,'snapshot_fingerprint':fingerprint(document),'existing_accounts_modified':False,'original_numeric_ids_reused':False,'privileged_groups_auto_granted':False,'password_hashes_exposed':False,'activation_performed':False}
