#!/usr/bin/env python3
"""Real private policy restoration and interrupted preparation in owned VMs."""
import argparse
import datetime
import hashlib
import json
import shlex
import shutil

import vm_lab
from lab_concurrent_smb import target_controller

PROGRAM=r'''
import hashlib,json,os,pathlib,shutil,signal,subprocess,sys,uuid
sys.path.insert(0,'/home/ubuntu/nas-source/scripts')
from lab_guest_checks import require_disposable_vm
require_disposable_vm()
sys.path.insert(0,'/home/ubuntu/nas-source/backend')
from app.config import load_config
from app.operations import Operation,RecoveryRequired,operation_history
from app.services import recovery_accounts as accounts,recovery_ownership as ownership,recovery_credentials as credentials,recovery_activation as activation,samba_identity as identities
from app.services.samba_runtime import resume_samba
old=json.loads(sys.argv[1]);cfg=load_config();owner=uuid.uuid4().hex
base=pathlib.Path(cfg.storage.live_path);base_before=base.stat()
fixture=base/('Policy-Restore-'+owner);fixture.mkdir(mode=0o700)
stage=fixture/'Recovered';shutil.copytree(old['staging_directory'],stage)
source=fixture/'Source-DB';shutil.copytree(old['private_bundle'],source)
source_config=source/'smb.conf';text=source_config.read_text().replace(old['private_bundle'],str(source));text=text.replace('passdb backend = tdbsam:'+str(source/'private/passdb.tdb'),'passdb backend = tdbsam')
source_config.write_text(text);source_config.chmod(0o600)
original_targets=json.loads((source/credentials.READY).read_text())['targets']
def command(argv,**kwargs):return subprocess.run(argv,capture_output=True,text=True,timeout=300,**kwargs)
def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def main_digest():
 p=command(['pdbedit','-L','-w']);assert p.returncode==0
 return hashlib.sha256(p.stdout.encode()).hexdigest()
main=main_digest();config=pathlib.Path('/etc/selfhost-nas/config.yaml').read_bytes();smb=pathlib.Path('/etc/samba/smb.conf').read_bytes()
personal=pathlib.Path('/home/ubuntu/previous-personal-files/personal-photo.txt');personal_before=digest(personal)
active=command(['systemctl','is-active','--quiet','smbd.service']).returncode==0
os.environ['SELFHOST_NAS_STATE_DIR']=str(fixture/'state')
try:
 subprocess.run(['systemctl','stop','smbd.service'],check=True,timeout=30)
 for key,value in [('min password length','12'),('bad lockout attempt','3'),('maximum password age','86400')]:
  assert command(['pdbedit','-s',str(source_config),'-P',key,'-C',value]).returncode==0
 mutation=r"""
import sys,time
from samba.samba3 import passdb
from samba.dcerpc import samr
passdb.set_smb_config(sys.argv[1]);db=passdb.PDB('tdbsam')
u=db.getsampwnam(sys.argv[2]);u.workstations='ONLY-LAB-PC';u.hours=[0]+[-1]*20;u.kickoff_time=int(time.time())+86400;u.bad_password_count=2;u.bad_password_time=int(time.time());u.pw_history=bytes(range(32));db.update_sam_account(u)
u=db.getsampwnam(sys.argv[3]);u.acct_ctrl|=samr.ACB_DISABLED;db.update_sam_account(u)
"""
 assert command(['/usr/bin/python3','-c',mutation,str(source_config),original_targets[0]['target'],original_targets[1]['target']]).returncode==0
 os.environ['SELFHOST_NAS_SMB_CONF']=str(source_config);captured=identities.capture(cfg);os.environ.pop('SELFHOST_NAS_SMB_CONF')
 assert any('D' in a['flags'] for a in captured['accounts'])
 # This controlled format-2 staging fixture extends prior real encrypted staging
 # with actual native capture; it is not claimed as a new encrypted-source backup.
 document=identities.staged_snapshot(stage);by_target={a['name']:a for a in captured['accounts']};mapping={r['source']:r['target'] for r in original_targets}
 document['format']=2;document['account_policies']={'format':1,'kind':'samba-native-account-policies','global':captured['account_policies']['global'],'accounts':{name:captured['account_policies']['accounts'][target] for name,target in mapping.items()}}
 for row in document['accounts']:
  for key in ('nt_hash','flags','last_change'):row[key]=by_target[mapping[row['name']]][key]
 identities.validate(document)
 receipt_path=stage/identities.RECEIPT;receipt=json.loads(receipt_path.read_text());metadata=stage/'contents'/receipt['samba_identity_file']
 metadata.write_bytes(identities.encode(document));metadata.chmod(0o600);receipt['files'][receipt['samba_identity_file']]=digest(metadata);receipt_path.write_bytes(identities.encode(receipt))
 targets={a['name']:'rest'+owner[:8]+str(i) for i,a in enumerate(document['accounts'])}
 p=accounts.preview(cfg,str(stage),targets);created=accounts.create(cfg,str(stage),targets,p['version']);account_job=created['journal_path']
 p=ownership.preview(cfg,str(stage),str(fixture),'Prepared',targets);owned=ownership.prepare(cfg,str(stage),str(fixture),'Prepared',targets,p['version'])
 p=credentials.preview(cfg,str(stage),account_job,'credentials');result=credentials.prepare(cfg,str(stage),account_job,'credentials',p['version'])
 assert result['account_policies_restored'] and not result['access_enabled']
 assert credentials.verify(cfg,str(stage),account_job,'credentials')['account_policies_restored']
 assessed=activation.assess(cfg,str(stage),account_job,owned['journal_path'],'credentials')
 codes={b['code'] for b in assessed['blockers']}
 assert assessed['account_policies_restored'] and not assessed['activation_authorized']
 assert not {'source_account_policies_not_captured','private_credential_policies_not_restored'}.intersection(codes)
 bundle=pathlib.Path(result['bundle']);sealed_hashes={str(p):digest(p) for p in bundle.rglob('*') if p.is_file()}
 clone=fixture/'Readback-Clone';shutil.copytree(bundle,clone);clone_config=clone/'smb.conf';clone_config.write_bytes(credentials._config(clone))
 rows=p['targets'];renamed={r['source']:r['target'] for r in rows}
 expected=[{'name':renamed[a['name']],'nt_hash':a['nt_hash'],'last_change':a['last_change']} for a in document['accounts']]
 assert identities._capture_policy(clone_config,expected)==credentials._mapped_policy(document,rows)
 # Kill the parent only after one real private global policy write has completed.
 child=r"""
import os,signal,sys
sys.path.insert(0,'/home/ubuntu/nas-source/backend')
from app.config import load_config
from app.services import recovery_credentials as c
cfg=load_config();stage,job=sys.argv[1:3];p=c.preview(cfg,stage,job,'interrupted');actual=c._run
def killed(argv,check,**kw):
 result=actual(argv,check,**kw)
 if '-P' in argv:os.kill(os.getpid(),signal.SIGKILL)
 return result
c._run=killed
c.prepare(cfg,stage,job,'interrupted',p['version'])
"""
 killed=command(['/opt/selfhost-nas/.venv/bin/python','-c',child,str(stage),account_job]);assert killed.returncode==-signal.SIGKILL
 partial=credentials.state_dir()/'recovery-credentials/interrupted';assert partial.stat().st_mode&0o777==0o700 and not (partial/credentials.READY).exists()
 try:Operation('storage')
 except RecoveryRequired:pass
 else:raise AssertionError('Interrupted private policy preparation must require review')
 assert credentials.verify(cfg,str(stage),account_job,'credentials')['account_policies_restored']
 assert all(digest(pathlib.Path(p))==value for p,value in sealed_hashes.items())
 assert main_digest()==main and digest(personal)==personal_before
 assert pathlib.Path('/etc/selfhost-nas/config.yaml').read_bytes()==config and pathlib.Path('/etc/samba/smb.conf').read_bytes()==smb
 after=base.stat();assert (after.st_uid,after.st_gid,after.st_mode)==(base_before.st_uid,base_before.st_gid,base_before.st_mode)
 print(json.dumps({'passed':True,'source_tree_only':True,'synthetic_format2_receipt_from_prior_encrypted_staging_and_native_capture':True,'fresh_accounts':3,'native_global_and_user_policies_restored_with_renamed_accounts_and_new_UIDs':True,'workstation_hours_kickoff_counters_history_and_disabled_account_preserved':True,'fresh_process_readback_verified':True,'independent_SDK_readback_clone_matches':True,'successful_policy_blocker_removed_but_activation_closed':True,'sigkill_after_actual_private_global_policy_write':True,'interrupted_bundle_private_without_ready':True,'subsequent_mutations_require_review':True,'original_good_bundle_remains_verified_and_unchanged':True,'main_configuration_credentials_and_protected_original_unchanged':True,'access_enabled':False,'activation_authorized':False,'remaining_blocker_codes':sorted(codes)}))
finally:
 os.environ.pop('SELFHOST_NAS_SMB_CONF',None)
 if active:resume_samba(cfg)
'''


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--variant',choices=('ubuntu','debian12'),default='debian12')
    args=parser.parse_args();lab=vm_lab if args.variant=='ubuntu' else target_controller()
    if shutil.disk_usage(lab.REPO).free<6*1024**3:raise RuntimeError('Keep at least 6 GiB host headroom for this bounded proof')
    lab.mark_guest();lab.upload_source()
    filename='recovery-credentials-ubuntu-native.json' if args.variant=='ubuntu' else 'recovery-credentials-native.json'
    old=json.loads((lab.REPO/'docs/validation'/filename).read_text())
    payload={k:old[k] for k in ('staging_directory','private_bundle')}
    result=json.loads(lab.ssh(lab.state(),'sudo /opt/selfhost-nas/.venv/bin/python -c '+shlex.quote(PROGRAM)+' '+shlex.quote(json.dumps(payload)),timeout=900).stdout)
    names=('backend/app/services/samba_policy_restore.py','backend/app/services/recovery_credentials.py','backend/app/services/recovery_activation.py','scripts/restore_samba_policy.py','scripts/lab_policy_restore.py')
    result.update(recorded_at_utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),variant=args.variant,production_nas_contacted=False,
                  source_sha256={n:hashlib.sha256((lab.REPO/n).read_bytes()).hexdigest() for n in names},
                  limits=['Synthetic format-2 receipt built from earlier encrypted staging and actual native policy capture; not a new end-to-end encrypted-source backup','Source-tree preparation using installed Python runtime; no installed application upgrade','No main passdb/share/config publication, server activation or full SAM/SID/session/ACL migration','SIGKILL is not physical/VM power loss; no new long-duration profile or statistical reliability percentage'])
    (lab.REPO/'docs/validation'/('policy-restore-'+args.variant+'.json')).write_text(json.dumps(result,indent=2)+'\n')
    print('PASS: real private policy restore, exact fresh/independent readback and interrupted global-write refusal; activation stays closed')


if __name__=='__main__':main()
