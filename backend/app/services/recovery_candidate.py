"""Build/seal a private union of a verified baseline and recovered accounts.

Baseline may be a recovered bundle or an independently verified main-SAM clone.
Completion is scoped to this private candidate and never authorizes live access.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import stat

from ..operations import serialized,state_dir,current_operation,read_operation
from . import recovery_activation as activation,recovery_credentials as credentials,recovery_accounts as accounts
from . import samba_identity as identities,samba_candidate_merge as merge,samba_policy_restore as policy_restore
from . import verified_transfer as transfer,host_recovery as recovery
from .main_samba_snapshot import unix_bindings
from .atomic_file import replace_bytes
from .capacity_guard import require_capacity
from .monitored_command import run_monitored

TransferError=transfer.TransferError
READY='candidate-ready.json'
PROOF='candidate-proof.json'
CONTEXT_KEYS={'staged_directory','account_journal','ownership_journal','bundle_name'}


def _inputs(cfg,selection):
    if not isinstance(selection,dict) or set(selection)!=CONTEXT_KEYS or any(not isinstance(v,str) or not v for v in selection.values()):raise TransferError('Select every original recovery preparation')
    state,document=activation._inputs(cfg,**selection)
    if document['format']!=2 or state['credentials'].get('account_policies_restored') is not True:raise TransferError('Both private preparations need verified native policy restoration')
    job,job_hash=credentials._job(selection['account_journal'],state['receipt'])
    return {'state':state,'document':document,'rows':job['confirmed'],'job_hash':job_hash,'selection':dict(selection)}


def _conditions(cfg,baseline,incoming):
    accounts._root();accounts._policy();recovery._private_directory(state_dir())
    values=[_baseline(cfg,baseline),_inputs(cfg,incoming)]
    if values[0]['document']['account_policies']['global']!=values[1]['document']['account_policies']['global']:raise TransferError('Baseline and incoming global policies differ')
    names=[{r['target'] for r in v['rows']} for v in values]
    ids=[{r['uid'] for r in v['rows']} for v in values]
    if names[0]&names[1] or ids[0]&ids[1] or sum(map(len,names))>1024:raise TransferError('Use distinct confirmed destination accounts and IDs')
    return values,identities.fingerprint(values)


def _baseline(cfg,selection):
    if not isinstance(selection,dict) or set(selection)!={'main_clone'}:return _inputs(cfg,selection)
    from . import main_samba_clone
    verified=main_samba_clone.verify(cfg,selection['main_clone']);bundle=Path(verified['bundle'])
    native=identities._private_json(bundle/main_samba_clone.SNAPSHOT,merge.MAX_BYTES)
    rows=[{'source':name,'target':name,'uid':native['unix'][name]['uid'],'gid':native['unix'][name]['gid']} for name in sorted(native['snapshot']['accounts'])]
    source=main_samba_clone._source()
    return {'state':{'credentials':verified},'document':{'format':2,'account_policies':native['snapshot']['policies']},
            'rows':rows,'selection':selection,'is_main_clone':True,'clone_snapshot':native['snapshot'],'clone_unix':native['unix'],
            'ready_sha256':identities.fingerprint(identities._private_json(bundle/main_samba_clone.READY,4*1024**2)),
            'source':source}


def _names(value):
    return {'netbios':value['source']['netbios'],'workgroup':value['source']['workgroup']} if value.get('is_main_clone') else {}


def _location(name):
    if not isinstance(name,str) or not re.fullmatch('[a-z][a-z0-9_-]{1,36}',name):raise TransferError('Choose a fresh simple private candidate name')
    root=state_dir()/'recovery-credentials'
    recovery._private_directory(root)
    if root.resolve()!=root.absolute():raise TransferError('Private candidate parent is redirected')
    return root/name,root/(name+'-input')


def preview(cfg,baseline,incoming,name):
    values,version=_conditions(cfg,baseline,incoming);bundle,inspection=_location(name)
    if any(os.path.lexists(p) for p in (bundle,inspection)):raise TransferError('Never reuse an existing or interrupted candidate')
    return {'version':identities.fingerprint({'inputs':version,'bundle':str(bundle)}),'bundle':str(bundle),
            'existing_accounts':len(values[0]['rows']),'added_accounts':len(values[1]['rows']),
            'access_enabled':False,'activation_authorized':False,'destination_is_main':False,
            'baseline_is_main_clone':bool(values[0].get('is_main_clone'))}


def _clone(original,destination,**names):
    entries=transfer.inventory(original)
    if sum(e['signature'][3] for e in entries if not e['directory'])>64*1024**2:raise TransferError('Private baseline exceeds the supported clone bound')
    destination.mkdir(mode=0o700)
    for entry in entries:
        rel=entry['path']
        if rel=='.' or rel in (credentials.READY,credentials.POLICY_PROOF,'main-clone-ready.json','main-native.json'):continue
        path=destination/rel
        if entry['directory']:path.mkdir(mode=0o700)
        else:replace_bytes(path,identities._private_bytes(original/rel,16*1024**2))
    replace_bytes(destination/'smb.conf',policy_restore.private_config(destination,**names))
    credentials._harden(destination)
    if transfer.inventory(original)!=entries:raise TransferError('Private source changed while cloning')


def _sdk(config,mode,check,payload=None,*,netbios='NASRECOVERY',workgroup='WORKGROUP'):
    import fcntl
    descriptor=None;captured=bytearray()
    def consume(block):
        captured.extend(block)
        if len(captured)>merge.MAX_BYTES:raise TransferError('Private native output exceeded its bound')
    helper=Path(__file__).resolve().parents[3]/'scripts/recovery_candidate_native.py'
    argv=['/usr/bin/python3','-I',str(helper),'--config',str(config),'--mode',mode,'--netbios',netbios,'--workgroup',workgroup]
    try:
        if payload is not None:
            raw=identities.encode(payload)
            if len(raw)>2*merge.MAX_BYTES:raise TransferError('Private native input exceeded its bound')
            descriptor=os.memfd_create('nas-private-candidate',os.MFD_CLOEXEC|os.MFD_ALLOW_SEALING)
            with os.fdopen(os.dup(descriptor),'wb') as out:out.write(raw);out.flush()
            fcntl.fcntl(descriptor,fcntl.F_ADD_SEALS,fcntl.F_SEAL_WRITE|fcntl.F_SEAL_GROW|fcntl.F_SEAL_SHRINK|fcntl.F_SEAL_SEAL)
            argv+=['--payload-fd',str(descriptor)]
        result=run_monitored(argv,check,timeout=120,extra_fds=() if descriptor is None else (descriptor,),stdout_consumer=consume,
                             env={'PATH':'/usr/sbin:/usr/bin:/sbin:/bin','HOME':'/nonexistent','LC_ALL':'C'})
        if result.returncode:raise TransferError('Private candidate native processing was not confirmed')
        return json.loads(captured)
    finally:
        if descriptor is not None:os.close(descriptor)


def _bind(snapshot,value):
    if value.get('is_main_clone'):
        snapshot=merge.validate_snapshot(snapshot)
        if identities.encode(snapshot)!=identities.encode(value['clone_snapshot']):raise TransferError('Native main baseline differs from its verified clone')
        return snapshot
    snapshot=merge.validate_snapshot(snapshot);rows=value['rows'];document=value['document']
    if set(snapshot['accounts'])!={r['target'] for r in rows} or identities.encode(snapshot['policies'])!=identities.encode(credentials._mapped_policy(document,rows)):raise TransferError('Native clone differs from its verified preparation')
    by_source={a['name']:a for a in document['accounts']}
    for row in rows:
        actual=snapshot['accounts'][row['target']];saved=by_source[row['source']]
        if actual['nt_passwd']!=saved['nt_hash'].lower() or actual['pass_last_set_time']!=int(saved['last_change'][4:],16):raise TransferError('Private clone credentials differ from the staged backup')
    return snapshot


def _manifest(bundle):
    entries=transfer.inventory(bundle);files={e['path']:transfer._hash_file(bundle/e['path'],e['signature']) for e in entries if not e['directory']}
    if transfer.inventory(bundle)!=entries:raise TransferError('Candidate changed during final hashing')
    return files,[e['path'] for e in entries if e['directory']]


@serialized('storage')
def prepare(cfg,baseline,incoming,name,version):
    proposal=preview(cfg,baseline,incoming,name)
    if proposal['version']!=version:raise TransferError('Candidate conditions changed; review a fresh proposal')
    values,input_hash=_conditions(cfg,baseline,incoming);bundle,inspection=_location(name)
    require_capacity(cfg,state_dir(),160*1024**2)
    operation_id=current_operation().id;job_path=state_dir()/'candidate-jobs'/(operation_id+'.json')
    job={'format':1,'kind':'private-recovery-candidate','operation_id':operation_id,'state':'building','proposal':proposal,
         'inputs_sha256':input_hash,'baseline':baseline,'incoming':incoming}
    replace_bytes(job_path,identities.encode(job));fds=[]
    try:
        for value,path in zip(values,(bundle,inspection)):_clone(Path(value['state']['credentials']['bundle']),path,**_names(value))
        for p in (bundle,inspection):fds.append(os.open(p,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW))
        def check():
            for p,fd,value in zip((bundle,inspection),fds,values):policy_restore.guard(p/'smb.conf',fd,**_names(value))
            for value in values:
                if value.get('is_main_clone'):
                    if identities.encode(unix_bindings(value['clone_snapshot']['accounts']))!=identities.encode(value['clone_unix']):raise TransferError('Existing main UNIX bindings changed')
                else:
                    for row in value['rows']:accounts._confirm(row)
            accounts._policy()
        names=_names(values[0])
        before=_bind(_sdk(bundle/'smb.conf','capture',check,**names),values[0])
        source=_bind(_sdk(inspection/'smb.conf','capture',check),values[1])
        payload={'before':before,'source':source,'rows':values[1]['rows']}
        proof=_sdk(bundle/'smb.conf','merge',check,payload,**names)
        if not isinstance(proof,dict):raise TransferError('Invalid native merge confirmation')
        confirmation=_sdk(bundle/'smb.conf','verify',check,{**payload,'proof':proof},**names)
        expected={'format':1,'native_readback_verified':True,'candidate_fingerprint':proof.get('candidate_fingerprint')}
        if not isinstance(proof,dict) or not isinstance(expected['candidate_fingerprint'],str) or not re.fullmatch('[a-f0-9]{64}',expected['candidate_fingerprint']) or identities.encode(confirmation)!=identities.encode(expected):raise TransferError('Fresh native verification was not exact')
        if _conditions(cfg,baseline,incoming)[1]!=input_hash:raise TransferError('Verified recovery inputs changed during candidate preparation')
        replace_bytes(bundle/PROOF,identities.encode({'format':1,'inputs_sha256':input_hash,'native':proof,'readback':confirmation}))
        credentials._harden(bundle);check();files,directories=_manifest(bundle)
        ready={'format':1,'kind':'private-recovery-candidate','operation_id':operation_id,'inputs_sha256':input_hash,
               'files':files,'directories':directories,'access_enabled':False,'activation_authorized':False,'destination_is_main':False}
        job['native_confirmation']=confirmation
        replace_bytes(bundle/READY,identities.encode(ready))
        credentials._gate(bundle,fds[0])
        job['state']='prepared_private';replace_bytes(job_path,identities.encode(job))
        return {**proposal,'candidate_prepared':True,'journal_path':str(job_path)}
    except Exception as error:
        job['state']='unconfirmed'
        try:replace_bytes(job_path,identities.encode(job))
        except OSError:pass
        raise TransferError('Private candidate was not confirmed; originals and partial work were retained for review: '+str(job_path)) from error
    finally:
        for fd in fds:os.close(fd)


def verify(cfg,baseline,incoming,name):
    values,input_hash=_conditions(cfg,baseline,incoming);bundle,_=_location(name)
    fd=os.open(bundle,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        credentials._gate(bundle,fd)
        raw=identities._private_bytes(bundle/READY,4*1024**2);ready=json.loads(raw)
        if not isinstance(ready,dict) or type(ready.get('format')) is not int or ready['format']!=1 or ready.get('kind')!='private-recovery-candidate' or ready.get('inputs_sha256')!=input_hash or any(ready.get(k) is not False for k in ('access_enabled','activation_authorized','destination_is_main')):raise TransferError('Candidate completion is not bound to these private inputs')
        op=ready.get('operation_id')
        if not isinstance(op,str) or not re.fullmatch('[a-f0-9]{32}',op):raise TransferError('Invalid candidate operation')
        job=identities._private_json(state_dir()/'candidate-jobs'/(op+'.json'),4*1024**2);operation=read_operation(op)
        if not isinstance(job,dict) or type(job.get('format')) is not int or job['format']!=1 or job.get('kind')!='private-recovery-candidate' or job.get('operation_id')!=op or job.get('state')!='prepared_private' or job.get('inputs_sha256')!=input_hash or job.get('baseline')!=baseline or job.get('incoming')!=incoming or not isinstance(job.get('proposal'),dict) or job['proposal'].get('bundle')!=str(bundle) or not operation or operation['kind']!='storage' or operation['status']!='succeeded' or operation['needs_review']:raise TransferError('Candidate operation did not complete successfully')
        entries=transfer.inventory(bundle)
        files=ready.get('files');directories=ready.get('directories')
        if not isinstance(files,dict) or not isinstance(directories,list) or {e['path'] for e in entries if not e['directory']}!={*files,READY} or [e['path'] for e in entries if e['directory']]!=directories or PROOF not in files:raise TransferError('Candidate inventory changed')
        for entry in entries:
            path=bundle/entry['path'];info=path.lstat()
            if info.st_uid!=os.geteuid() or stat.S_IMODE(info.st_mode)!=(0o700 if entry['directory'] else 0o600) or os.listxattr(path) or not entry['directory'] and info.st_nlink!=1:raise TransferError('Candidate private metadata changed')
            if not entry['directory'] and entry['path']!=READY and transfer._hash_file(path,entry['signature'])!=files[entry['path']]:raise TransferError('Candidate bytes changed')
        proof=identities._private_json(bundle/PROOF,2*1024**2)
        confirmation=proof.get('readback');native=proof.get('native')
        if proof.get('inputs_sha256')!=input_hash or not isinstance(native,dict) or not isinstance(confirmation,dict) or identities.encode(confirmation)!=identities.encode(job.get('native_confirmation')) or confirmation.get('native_readback_verified') is not True or confirmation.get('candidate_fingerprint')!=native.get('candidate_fingerprint') or native.get('sid_mapping_verified') is not True or native.get('private_merge_verified') is not True or any(native.get(k) is not False for k in ('access_enabled','activation_authorized')) or type(native.get('existing_accounts')) is not int or native['existing_accounts']!=len(values[0]['rows']) or type(native.get('added_accounts')) is not int or native['added_accounts']!=len(values[1]['rows']):raise TransferError('Candidate native verification proof is incomplete')
        if identities._private_bytes(bundle/'smb.conf',65536)!=policy_restore.private_config(bundle,**_names(values[0])) or identities._private_bytes(bundle/READY,4*1024**2)!=raw or transfer.inventory(bundle)!=entries or _conditions(cfg,baseline,incoming)[1]!=input_hash:raise TransferError('Candidate or recovery inputs changed during verification')
        credentials._gate(bundle,fd)
        return {'candidate_verified':True,'bundle':str(bundle),'account_count':sum(len(v['rows']) for v in values),'access_enabled':False,'activation_authorized':False,'destination_is_main':False,'baseline_is_main_clone':bool(values[0].get('is_main_clone'))}
    finally:os.close(fd)
