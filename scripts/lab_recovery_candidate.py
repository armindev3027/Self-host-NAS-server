#!/usr/bin/env python3
"""Compose real staged/account/ownership/policy preparations into a private union."""
import argparse
import datetime
import hashlib
import json
import shlex
import shutil

import vm_lab
import lab_policy_restore
from lab_concurrent_smb import target_controller

PREFIX=lab_policy_restore.PROGRAM.split(" targets={a['name']:")[0]
PROGRAM=PREFIX+r'''
 from app.services import recovery_candidate as candidate,samba_policy_restore as policy_gate
 contexts={};original_inputs={}
 for role,letter in (('baseline','b'),('incoming','i')):
  targets={a['name']:'join'+owner[:7]+letter+str(i) for i,a in enumerate(document['accounts'])}
  p=accounts.preview(cfg,str(stage),targets);created=accounts.create(cfg,str(stage),targets,p['version'])
  p=ownership.preview(cfg,str(stage),str(fixture),'Owned-'+role,targets);owned=ownership.prepare(cfg,str(stage),str(fixture),'Owned-'+role,targets,p['version'])
  p=credentials.preview(cfg,str(stage),created['journal_path'],role+'-credentials')
  result=credentials.prepare(cfg,str(stage),created['journal_path'],role+'-credentials',p['version'])
  assert result['account_policies_restored']
  contexts[role]={'staged_directory':str(stage),'account_journal':created['journal_path'],'ownership_journal':owned['journal_path'],'bundle_name':role+'-credentials'}
  for file in pathlib.Path(result['bundle']).rglob('*'):
   if file.is_file():original_inputs[str(file)]=digest(file)
 p=candidate.preview(cfg,contexts['baseline'],contexts['incoming'],'joined')
 result=candidate.prepare(cfg,contexts['baseline'],contexts['incoming'],'joined',p['version'])
 checked=candidate.verify(cfg,contexts['baseline'],contexts['incoming'],'joined')
 assert checked['candidate_verified'] and checked['account_count']==6 and not checked['access_enabled'] and not checked['destination_is_main']
 bundle=pathlib.Path(result['bundle']);ready=bundle/candidate.READY;ready_original=ready.read_bytes()
 # The native mutator guard must reject the sealed candidate.
 fd=os.open(bundle,os.O_RDONLY|os.O_DIRECTORY)
 try:
  try:policy_gate.guard(bundle/'smb.conf',fd)
  except ValueError:pass
  else:raise AssertionError('Sealed candidate can still be mutated')
 finally:os.close(fd)
 # Losing only the operation success must invalidate an otherwise intact marker.
 actual=candidate.read_operation;candidate.read_operation=lambda op:{'kind':'storage','status':'failed','needs_review':False}
 try:
  try:candidate.verify(cfg,contexts['baseline'],contexts['incoming'],'joined')
  except ValueError:pass
  else:raise AssertionError('Failed candidate operation accepted')
 finally:candidate.read_operation=actual
 # Actual process loss after writing the marker but before finishing its job.
 child=r"""
import json,os,signal,sys
sys.path.insert(0,'/home/ubuntu/nas-source/backend')
from app.config import load_config
from app.services import recovery_candidate as c
contexts=json.loads(sys.argv[1]);cfg=load_config();actual=c.replace_bytes
def killed(path,raw,*args,**kw):
 actual(path,raw,*args,**kw)
 if path.name==c.READY:os.kill(os.getpid(),signal.SIGKILL)
c.replace_bytes=killed
p=c.preview(cfg,contexts['baseline'],contexts['incoming'],'interrupted')
c.prepare(cfg,contexts['baseline'],contexts['incoming'],'interrupted',p['version'])
"""
 killed=command(['/opt/selfhost-nas/.venv/bin/python','-c',child,json.dumps(contexts)])
 assert killed.returncode==-signal.SIGKILL
 interrupted=bundle.parent/'interrupted';assert (interrupted/candidate.READY).exists()
 try:candidate.verify(cfg,contexts['baseline'],contexts['incoming'],'interrupted')
 except ValueError:pass
 else:raise AssertionError('Interrupted candidate passed verification')
 try:Operation('storage')
 except RecoveryRequired:pass
 else:raise AssertionError('Process-loss operation review gate missing')
 assert candidate.verify(cfg,contexts['baseline'],contexts['incoming'],'joined')['candidate_verified']
 assert ready.read_bytes()==ready_original
 assert all(digest(pathlib.Path(p))==value for p,value in original_inputs.items())
 assert main_digest()==main and digest(personal)==personal_before
 assert pathlib.Path('/etc/selfhost-nas/config.yaml').read_bytes()==config and pathlib.Path('/etc/samba/smb.conf').read_bytes()==smb
 print(json.dumps({'passed':True,'source_tree_only':True,'controlled_format2_staging_extends_earlier_encrypted_staging':True,'fresh_locked_linux_accounts':6,'actual_verified_account_ownership_and_policy_inputs':True,'candidate_accounts':6,'native_source_capture_merge_and_fresh_independent_readback':True,'sealed_marker_and_proof_bound_to_inputs_and_successful_operation':True,'failed_operation_refused_with_intact_marker':True,'sigkill_after_marker_before_job_commit_refused':True,'process_loss_requires_operation_review':True,'original_completed_candidate_and_both_source_bundles_unchanged':True,'main_credentials_config_and_protected_file_unchanged':True,'destination_is_main':False,'access_enabled':False,'activation_authorized':False}))
finally:
 os.environ.pop('SELFHOST_NAS_SMB_CONF',None)
 if active:resume_samba(cfg)
'''


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--variant',choices=('ubuntu','debian12'),default='debian12')
    args=p.parse_args();lab=vm_lab if args.variant=='ubuntu' else target_controller()
    if shutil.disk_usage(lab.REPO).free<6*1024**3:raise RuntimeError('Keep at least 6 GiB host headroom')
    lab.mark_guest();lab.upload_source()
    name='recovery-credentials-ubuntu-native.json' if args.variant=='ubuntu' else 'recovery-credentials-native.json'
    old=json.loads((lab.REPO/'docs/validation'/name).read_text())
    payload={k:old[k] for k in ('staging_directory','private_bundle')}
    result=json.loads(lab.ssh(lab.state(),'sudo /opt/selfhost-nas/.venv/bin/python -c '+shlex.quote(PROGRAM)+' '+shlex.quote(json.dumps(payload)),timeout=900).stdout)
    names=('backend/app/services/recovery_candidate.py','backend/app/services/samba_local_identity.py',
           'backend/app/services/samba_candidate_merge.py','backend/app/services/samba_sid_mapping.py',
           'backend/app/services/samba_policy_restore.py','scripts/recovery_candidate_native.py',
           'scripts/lab_recovery_candidate.py','scripts/lab_policy_restore.py')
    result.update(variant=args.variant,recorded_at_utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),
                  source_sha256={n:hashlib.sha256((lab.REPO/n).read_bytes()).hexdigest() for n in names},
                  limits=['Private union of two recovered preparations; baseline is not a verified main-SAM clone and no live publication is enabled',
                          'Controlled format-2 receipt built using prior encrypted staging and actual native policy capture; not a new encrypted-source roundtrip',
                          'Source-tree helpers with installed runtimes; no application/helper release upgrade',
                          'SIGKILL is process loss, not VM/physical power loss or reboot; no new soak or reliability percentage'])
    (lab.REPO/'docs/validation'/('recovery-candidate-'+args.variant+'.json')).write_text(json.dumps(result,indent=2)+'\n')
    print('PASS: private candidate from two verified preparations, fresh native proof, bound completion and interrupted-marker refusal')


if __name__=='__main__':main()
