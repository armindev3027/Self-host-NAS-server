"""Prepare a private standalone Samba passdb; never publish or run a server."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import stat

from ..operations import serialized,state_dir,current_operation,read_operation,progress
from . import recovery_accounts as accounts,samba_identity as identities,host_recovery as recovery,verified_transfer as transfer
from .atomic_file import replace_bytes
from .capacity_guard import require_capacity
from .monitored_command import run_monitored
from .runner import CmdResult
from . import samba_policy as policies, samba_policy_restore as policy_restore

TransferError=transfer.TransferError
READY='credentials-ready.json'
POLICY_PROOF='policy-restored.json'


def _job(path,receipt):
    path=Path(path);parent=state_dir()/'recovery-accounts'
    if path.parent!=parent or path.resolve()!=path.absolute() or not re.fullmatch('[a-f0-9]{32}\\.json',path.name):
        raise TransferError('Select the original account journal in this NAS state directory')
    raw=identities._private_bytes(path,2*1024**2);doc=json.loads(raw)
    operation_id=path.stem
    if not isinstance(doc,dict) or doc.get('format')!=1 or doc.get('kind')!='locked-recovery-accounts' or doc.get('operation_id')!=operation_id or doc.get('state')!='locked_accounts_verified' or doc.get('source_receipt_sha256')!=receipt:
        raise TransferError('Account creation and this staged backup are not a verified matching pair')
    operation=read_operation(operation_id)
    if not operation or operation['kind']!='storage' or operation['status']!='succeeded' or operation['needs_review']:
        raise TransferError('The source account operation must have completed successfully')
    rows=doc.get('confirmed');proposal=doc.get('proposal')
    if not isinstance(rows,list) or not rows or not isinstance(proposal,dict) or rows!=proposal.get('accounts'):
        raise TransferError('Account journal does not confirm every planned identity')
    for row in rows:
        if not isinstance(row,dict):raise TransferError('Invalid confirmed account entry')
        accounts._confirm(row)
    return doc,hashlib.sha256(raw).hexdigest()


def _preview(cfg,staged_directory,account_journal,name):
    accounts._root();accounts._policy()
    recovery._private_directory(state_dir())
    if not isinstance(name,str) or not re.fullmatch('[a-z][a-z0-9_-]{1,48}',name):raise TransferError('Choose a simple fresh credential bundle name')
    root=state_dir()/'recovery-credentials'
    if root.resolve()!=root.absolute() or any(c in str(root) for c in '\\\r\n\x00:;%#[]\"\'='):
        raise TransferError('Use a canonical NAS state path without Samba substitutions or delimiters')
    if root.exists():recovery._private_directory(root)
    bundle=root/name
    if os.path.lexists(bundle):raise TransferError('Credential bundle already exists; never reuse partial or existing bundles')
    verified=recovery.verify_staging(staged_directory);document=identities.staged_snapshot(verified['root'])
    job,job_hash=_job(account_journal,verified['receipt_sha256']);rows=job['confirmed']
    if {r['source'] for r in rows}!={a['name'] for a in document['accounts']} or len(rows)!=len(document['accounts']) or len({r['target'] for r in rows})!=len(rows) or len({r['uid'] for r in rows})!=len(rows):
        raise TransferError('Every saved account needs one distinct confirmed target identity')
    main=accounts._samba(cfg)
    if {r['target'] for r in rows}.intersection(a['name'] for a in main['accounts']):raise TransferError('A target already has main Samba credentials; review rather than replacing them')
    fingerprint={'receipt':verified['receipt_sha256'],'job':job_hash,'accounts':rows,'bundle':str(bundle),'snapshot':identities.fingerprint(document),'main':identities.fingerprint(main),'config':cfg.model_dump(mode='json')}
    public={'version':identities.fingerprint(fingerprint),'bundle':str(bundle),'account_count':len(rows),'targets':[{k:r[k] for k in ('source','target','uid','gid')} for r in rows],
            'access_enabled':False,'server_started':False,'main_passdb_modified':False,'accounts_modified':False,'source_deleted':False,
            'account_policies_captured':document['format']==2,'account_policies_restored':False}
    return public,verified,document,job_hash,main


def preview(cfg,staged_directory,account_journal,name):return _preview(cfg,staged_directory,account_journal,name)[0]


def _run(argv,check,*,extra_fds=(),export=False):
    captured=bytearray()
    def consume(block):
        captured.extend(block)
        if len(captured)>identities.MAX_BYTES:raise TransferError('Private credential export exceeded its bound')
    result=run_monitored(argv,check,timeout=30,extra_fds=extra_fds,env={'PATH':'/usr/sbin:/usr/bin:/sbin:/bin','HOME':'/nonexistent','LC_ALL':'C'},stdout_consumer=consume if export else None)
    if result.returncode:raise TransferError('Private credential command failed; no completion was confirmed')
    return CmdResult(0,captured.decode() if export else result.stdout,'')


def _config(bundle):
    return policy_restore.private_config(bundle)


def _mapped_policy(document,rows):
    if document['format']!=2:raise TransferError('Native account policies are unavailable in this backup')
    targets={r['source']:r['target'] for r in rows}
    saved=document['account_policies']
    mapped={'format':1,'kind':'samba-native-account-policies','global':dict(saved['global']),
            'accounts':{targets[name]:dict(value) for name,value in saved['accounts'].items()}}
    policies.validate(mapped,targets.values())
    return mapped


def _restore_policy(config,document,rows,check):
    import fcntl
    mapped=_mapped_policy(document,rows);targets={r['source']:r['target'] for r in rows}
    expected=[{'name':targets[a['name']],'nt_hash':a['nt_hash'],'last_change':a['last_change']} for a in document['accounts']]
    raw=identities.encode({'accounts':expected,'policies':mapped})
    if len(raw)>policies.MAX_BYTES:raise TransferError('Private policy payload exceeds the supported bound')
    root_fd=os.open(config.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW);fd=None
    try:
        def guarded():
            check();policy_restore.guard(config,root_fd)
        guarded()
        fd=os.memfd_create('nas-private-policy-restore',os.MFD_CLOEXEC|os.MFD_ALLOW_SEALING)
        with os.fdopen(os.dup(fd),'wb') as output:output.write(raw);output.flush()
        fcntl.fcntl(fd,fcntl.F_ADD_SEALS,fcntl.F_SEAL_WRITE|fcntl.F_SEAL_GROW|fcntl.F_SEAL_SHRINK|fcntl.F_SEAL_SEAL)
        for key,value in sorted(mapped['global'].items()):
            _run(['pdbedit','-s',str(config),'-P',key,'-C',str(value & 0xffffffff)],guarded)
        helper=Path(__file__).resolve().parents[3]/'scripts/restore_samba_policy.py'
        proof={'format':1,'policies_verified':True,'policy_fingerprint':identities.fingerprint(mapped)}
        command=['/usr/bin/python3','-I',str(helper),'--config',str(config),'--payload-fd',str(fd)]
        for options in ([],['--verify-only']):
            result=_run([*command,*options],guarded,extra_fds=(fd,))
            if identities.encode(json.loads(result.stdout))!=identities.encode(proof):raise TransferError('Private policy restoration did not confirm the exact expected values')
        return proof
    finally:
        if fd is not None:os.close(fd)
        os.close(root_fd)


def _import_records(config,document,rows,check):
    import fcntl
    targets={r['source']:r for r in rows}
    raw=('\n'.join(':'.join([targets[a['name']]['target'],str(targets[a['name']]['uid']),'X'*32,a['nt_hash'],a['flags'],a['last_change'],'']) for a in document['accounts'])+'\n').encode()
    fd=os.memfd_create('nas-private-credential-import',os.MFD_CLOEXEC|os.MFD_ALLOW_SEALING)
    try:
        with os.fdopen(os.dup(fd),'wb') as output:output.write(raw);output.flush()
        os.lseek(fd,0,os.SEEK_SET)
        fcntl.fcntl(fd,fcntl.F_ADD_SEALS,fcntl.F_SEAL_WRITE|fcntl.F_SEAL_GROW|fcntl.F_SEAL_SHRINK|fcntl.F_SEAL_SEAL)
        _run(['pdbedit','-s',str(config),'-i','smbpasswd:/proc/self/fd/'+str(fd)],check,extra_fds=(fd,))
    finally:os.close(fd)


def _verify_export(raw,document,rows):
    source={a['name']:a for a in document['accounts']};expected={r['target']:r for r in rows};seen=set()
    for line in raw.splitlines():
        fields=line.split(':')
        if len(fields)!=7 or fields[-1]!='' or fields[0] not in expected or fields[0] in seen:
            raise TransferError('Private credential inventory differs from the approved identities')
        name,uid,lm,nt,flags,lct,_=fields;row=expected[name];saved=source[row['source']]
        if uid!=str(row['uid']) or lm!='X'*32 or nt.upper()!=saved['nt_hash'].upper() or set(flags.replace(' ','').strip('[]'))!=set(saved['flags'].replace(' ','').strip('[]')) or lct.upper()!=saved['last_change'].upper():
            raise TransferError('Private credential values or disabled-account policy were not preserved')
        seen.add(name)
    if seen!=set(expected):raise TransferError('Private credential export is incomplete')


def _gate(bundle,fd):
    first=os.fstat(fd);current=bundle.lstat()
    if bundle.resolve()!=bundle.absolute() or (first.st_dev,first.st_ino)!=(current.st_dev,current.st_ino) or first.st_uid!=os.geteuid() or stat.S_IMODE(first.st_mode)!=0o700 or os.listxattr(fd):
        raise TransferError('Private credential bundle identity or permissions changed')


def _harden(bundle):
    for entry in transfer.inventory(bundle):
        path=bundle/entry['path'];info=path.lstat()
        if info.st_uid!=os.geteuid() or not entry['directory'] and info.st_nlink!=1:raise TransferError('Private credential ownership or links need review')
        for attribute in os.listxattr(path):os.removexattr(path,attribute)
        os.chmod(path,0o700 if entry['directory'] else 0o600)
        fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|(os.O_DIRECTORY if entry['directory'] else 0))
        try:os.fsync(fd)
        finally:os.close(fd)


@serialized('storage')
def prepare(cfg,staged_directory,account_journal,name,version):
    public,verified,document,job_hash,main=_preview(cfg,staged_directory,account_journal,name)
    if public['version']!=version:raise TransferError('Credential conditions changed; review a fresh proposal')
    require_capacity(cfg,state_dir(),64*1024**2)
    operation_id=current_operation().id;job_path=state_dir()/'credential-jobs'/(operation_id+'.json');bundle=Path(public['bundle']);fd=None
    job={'format':1,'kind':'private-samba-credentials','operation_id':operation_id,'state':'preparing','proposal':public,'source_receipt_sha256':verified['receipt_sha256'],'account_journal_sha256':job_hash}
    replace_bytes(job_path,identities.encode(job))
    try:
        bundle.parent.mkdir(mode=0o700,parents=True,exist_ok=True);bundle.mkdir(mode=0o700)
        for attribute in os.listxattr(bundle):os.removexattr(bundle,attribute)
        os.chmod(bundle,0o700);fd=os.open(bundle,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        check=lambda:_gate(bundle,fd)
        check()
        for child in ('private','state','lock','cache','pid','rpc'):(bundle/child).mkdir(mode=0o700)
        config=bundle/'smb.conf';replace_bytes(config,_config(bundle))
        _run(['testparm','-s',str(config)],check)
        progress('preparing_private_samba_credentials')
        _import_records(config,document,public['targets'],check)
        exported=_run(['pdbedit','-s',str(config),'-L','-w'],check,export=True)
        _verify_export(exported.stdout,document,public['targets']);_harden(bundle);check()
        policy_proof=None
        if document['format']==2:
            policy_proof=_restore_policy(config,document,public['targets'],check)
            replace_bytes(bundle/POLICY_PROOF,identities.encode(policy_proof))
            exported=_run(['pdbedit','-s',str(config),'-L','-w'],check,export=True)
            _verify_export(exported.stdout,document,public['targets']);_harden(bundle);check()
        current=recovery.verify_staging(staged_directory)
        _,current_job_hash=_job(account_journal,verified['receipt_sha256'])
        if current['receipt_sha256']!=verified['receipt_sha256'] or current['entries']!=verified['entries'] or current_job_hash!=job_hash or identities.fingerprint(accounts._samba(cfg))!=identities.fingerprint(main):
            raise TransferError('Staging, accounts or main Samba state changed during private preparation')
        entries=transfer.inventory(bundle)
        files={e['path']:transfer._hash_file(bundle/e['path'],e['signature']) for e in entries if not e['directory']}
        if transfer.inventory(bundle)!=entries:raise TransferError('Private credentials changed during final verification')
        ready={'format':2 if policy_proof else 1,'kind':'private-samba-credentials','operation_id':operation_id,'source_receipt_sha256':verified['receipt_sha256'],'account_journal_sha256':job_hash,'targets':public['targets'],'files':files,'directories':[e['path'] for e in entries if e['directory']],'access_enabled':False}
        if policy_proof:job['policy_verification']=policy_proof
        replace_bytes(bundle/READY,identities.encode(ready));os.fsync(fd);check()
        job['state']='prepared_private';replace_bytes(job_path,identities.encode(job))
        return {**public,'credentials_prepared':True,'journal_path':str(job_path),'account_policies_restored':policy_proof is not None}
    except Exception as error:
        job['state']='unconfirmed'
        try:replace_bytes(job_path,identities.encode(job))
        except OSError:pass
        raise TransferError('Private credentials were not confirmed. Originals and the private partial bundle were retained; review '+str(job_path)) from error
    finally:
        if fd is not None:os.close(fd)


def verify(cfg,staged_directory,account_journal,name):
    """Read-only integrity/provenance check, never an activation authorization."""
    accounts._root();accounts._policy()
    recovery._private_directory(state_dir());recovery._private_directory(state_dir()/'recovery-credentials')
    if not isinstance(name,str) or not re.fullmatch('[a-z][a-z0-9_-]{1,48}',name):raise TransferError('Select the original private credential bundle name')
    bundle=state_dir()/'recovery-credentials'/name
    if bundle.resolve()!=bundle.absolute():raise TransferError('Redirected private credential bundle')
    fd=os.open(bundle,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        _gate(bundle,fd);staging=recovery.verify_staging(staged_directory)
        source_job,job_hash=_job(account_journal,staging['receipt_sha256'])
        ready_bytes=identities._private_bytes(bundle/READY,4*1024**2);ready=json.loads(ready_bytes)
        if not isinstance(ready,dict) or type(ready.get('format')) is not int or ready['format'] not in (1,2) or ready.get('kind')!='private-samba-credentials' or ready.get('access_enabled') is not False or ready.get('source_receipt_sha256')!=staging['receipt_sha256'] or ready.get('account_journal_sha256')!=job_hash or ready.get('targets')!=source_job['confirmed']:
            raise TransferError('Private credential provenance or target mapping changed')
        op_id=ready.get('operation_id')
        if not isinstance(op_id,str) or not re.fullmatch('[a-f0-9]{32}',op_id):raise TransferError('Invalid private credential operation record')
        job=identities._private_json(state_dir()/'credential-jobs'/(op_id+'.json'),4*1024**2)
        operation=read_operation(op_id)
        if not isinstance(job,dict) or job.get('kind')!='private-samba-credentials' or job.get('operation_id')!=op_id or job.get('state')!='prepared_private' or job.get('source_receipt_sha256')!=staging['receipt_sha256'] or job.get('account_journal_sha256')!=job_hash or not isinstance(job.get('proposal'),dict) or job['proposal'].get('bundle')!=str(bundle) or job['proposal'].get('targets')!=ready['targets'] or job['proposal'].get('access_enabled') is not False or not operation or operation['status']!='succeeded' or operation['kind']!='storage' or operation['needs_review']:
            raise TransferError('Private credential preparation did not complete successfully')
        files=ready.get('files');directories=ready.get('directories')
        if not isinstance(files,dict) or not isinstance(directories,list):raise TransferError('Invalid private credential manifest')
        entries=transfer.inventory(bundle)
        if {e['path'] for e in entries if not e['directory']}!={*files,READY} or [e['path'] for e in entries if e['directory']]!=directories:
            raise TransferError('Private credential inventory changed')
        for entry in entries:
            path=bundle/entry['path'];info=path.lstat()
            if info.st_uid!=os.geteuid() or stat.S_IMODE(info.st_mode)!=(0o700 if entry['directory'] else 0o600) or os.listxattr(path) or not entry['directory'] and info.st_nlink!=1:
                raise TransferError('Private credential permissions or attributes changed')
            if not entry['directory'] and entry['path']!=READY and transfer._hash_file(path,entry['signature'])!=files[entry['path']]:raise TransferError('Private credential bytes changed')
        if identities._private_bytes(bundle/'smb.conf',65536)!=_config(bundle) or identities._private_bytes(bundle/READY,4*1024**2)!=ready_bytes or transfer.inventory(bundle)!=entries:raise TransferError('Private credential configuration or inventory changed')
        restored=False
        if ready['format']==2:
            document=identities.staged_snapshot(staging['root'])
            expected={'format':1,'policies_verified':True,'policy_fingerprint':identities.fingerprint(_mapped_policy(document,ready['targets']))}
            if POLICY_PROOF not in files or identities.encode(identities._private_json(bundle/POLICY_PROOF,4096))!=identities.encode(expected) or identities.encode(job.get('policy_verification'))!=identities.encode(expected):
                raise TransferError('Native policy verification is not bound to the successful private preparation')
            restored=True
        _gate(bundle,fd)
        return {'credentials_verified':True,'bundle':str(bundle),'account_count':len(ready['targets']),'access_enabled':False,'activation_authorized':False,'account_policies_restored':restored}
    finally:os.close(fd)
