#!/usr/bin/env python3
"""Private recovered-account union based on the VM's actual main SAM clone."""
import argparse
import datetime
import hashlib
import json
import shlex
import shutil

import vm_lab
import lab_recovery_candidate
from lab_concurrent_smb import target_controller

PREFIX=lab_recovery_candidate.PROGRAM.split(' p=candidate.preview')[0]
PROGRAM=PREFIX+r'''
 from app.services import main_samba_clone as main_clone,storage_transaction as transaction
 import secrets
 initial=main_clone._source();saved=[]
 for record in initial['files'].values():
  path=pathlib.Path(record['path']);info=path.stat();saved.append((path,path.read_bytes(),info.st_mode&0o777,(info.st_uid,info.st_gid)))
 try:
  # Fixture setup only: populate the owned VM main SAM, then restore its images.
  old_rows=json.loads(pathlib.Path(contexts['baseline']['account_journal']).read_bytes())['confirmed']
  for row in old_rows[:2]:
   password=secrets.token_hex(24)
   p=subprocess.run(['smbpasswd','-s','-a','-c',initial['config']['path'],row['target']],input=password+'\n'+password+'\n',capture_output=True,text=True,timeout=30)
   assert p.returncode==0,'Owned main-SAM fixture setup failed'
  for key,value in document['account_policies']['global'].items():
   assert command(['pdbedit','-s',initial['config']['path'],'-P',key,'-C',str(value&0xffffffff)]).returncode==0
  before=main_clone._source()
  p=main_clone.preview(cfg,'main-baseline');main_result=main_clone.prepare(cfg,'main-baseline',p['version'])
  baseline={'main_clone':'main-baseline'};incoming=contexts['incoming']
  p=candidate.preview(cfg,baseline,incoming,'main-union')
  result=candidate.prepare(cfg,baseline,incoming,'main-union',p['version'])
  checked=candidate.verify(cfg,baseline,incoming,'main-union')
  assert checked['baseline_is_main_clone'] and checked['candidate_verified'] and checked['account_count']==main_result['account_count']+3
  assert not checked['access_enabled'] and not checked['destination_is_main'] and not checked['activation_authorized']
  assert main_clone._source()==before
  # Loss after the completed marker must not confer success on the new candidate.
  child=r"""
import json,os,signal,sys
sys.path.insert(0,'/home/ubuntu/nas-source/backend')
from app.config import load_config
from app.services import recovery_candidate as c
cfg=load_config();incoming=json.loads(sys.argv[1]);baseline={'main_clone':'main-baseline'};actual=c.replace_bytes
def killed(path,raw,*args,**kw):
 actual(path,raw,*args,**kw)
 if path.name==c.READY:os.kill(os.getpid(),signal.SIGKILL)
c.replace_bytes=killed
p=c.preview(cfg,baseline,incoming,'interrupted-main');c.prepare(cfg,baseline,incoming,'interrupted-main',p['version'])
"""
  p=command(['/opt/selfhost-nas/.venv/bin/python','-c',child,json.dumps(incoming)]);assert p.returncode==-signal.SIGKILL
  try:candidate.verify(cfg,baseline,incoming,'interrupted-main')
  except ValueError:pass
  else:raise AssertionError('Interrupted main-based candidate accepted')
  try:Operation('storage')
  except RecoveryRequired:pass
  else:raise AssertionError('Interrupted operation review missing')
  assert candidate.verify(cfg,baseline,incoming,'main-union')['candidate_verified']
  assert main_clone._source()==before
  assert all(digest(pathlib.Path(p))==value for p,value in original_inputs.items())
  report={'passed':True,'source_tree_only':True,'baseline_is_verified_actual_main_clone':True,'main_accounts':main_result['account_count'],'added_recovered_accounts':3,'candidate_accounts':checked['account_count'],'fresh_native_readback_preserves_full_old_account_and_policy_union':True,'native_destination_netbios_and_sid_context_retained':True,'original_main_fixture_unchanged_during_candidate_preparation':True,'sigkill_after_candidate_marker_refused_and_requires_review':True,'completed_candidate_and_original_recovery_inputs_stay_verified':True,'destination_is_main':False,'access_enabled':False,'activation_authorized':False,'production_nas_contacted':False}
 finally:
  assert command(['systemctl','stop','smbd.service']).returncode==0
  for path,raw,mode,owner in saved:transaction.replace(path,raw,mode,owner=owner)
  assert all(path.read_bytes()==raw for path,raw,mode,owner in saved)
 report['pre_fixture_main_images_restored']=True
 assert main_digest()==main and digest(personal)==personal_before
 assert pathlib.Path('/etc/selfhost-nas/config.yaml').read_bytes()==config and pathlib.Path('/etc/samba/smb.conf').read_bytes()==smb
 print(json.dumps(report))
finally:
 os.environ.pop('SELFHOST_NAS_SMB_CONF',None)
 if active:resume_samba(cfg)
'''


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--variant',choices=('ubuntu','debian12'),default='debian12')
    args=p.parse_args();lab=vm_lab if args.variant=='ubuntu' else target_controller()
    if shutil.disk_usage(lab.REPO).free<6*1024**3:raise RuntimeError('Keep at least 6 GiB host headroom')
    lab.mark_guest();lab.upload_source()
    name='recovery-credentials-ubuntu-native.json' if args.variant=='ubuntu' else 'recovery-credentials-native.json'
    old=json.loads((lab.REPO/'docs/validation'/name).read_text());payload={k:old[k] for k in ('staging_directory','private_bundle')}
    result=json.loads(lab.ssh(lab.state(),'sudo /opt/selfhost-nas/.venv/bin/python -c '+shlex.quote(PROGRAM)+' '+shlex.quote(json.dumps(payload)),timeout=1200).stdout)
    names=('backend/app/services/main_samba_clone.py','backend/app/services/main_samba_snapshot.py',
           'backend/app/services/recovery_candidate.py','backend/app/services/samba_policy_restore.py',
           'scripts/main_samba_clone_native.py','scripts/recovery_candidate_native.py','scripts/lab_main_recovery_candidate.py',
           'scripts/lab_recovery_candidate.py','scripts/lab_policy_restore.py')
    result.update(variant=args.variant,recorded_at_utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),
                  source_sha256={n:hashlib.sha256((lab.REPO/n).read_bytes()).hexdigest() for n in names},
                  limits=['Private candidate based on actual stopped main clone; no main-file replacement, live share/service activation or compatibility certificate',
                          'Owned VM fixture temporarily seeds main SAM/policies and restores original managed images; product pipeline only reads/copies source files',
                          'Controlled format-2 preparation from earlier encrypted staging, not a fresh encrypted-source full-host roundtrip',
                          'Source-tree proof only; no installed upgrade, reboot/physical power loss, new soak or reliability percentage'])
    (lab.REPO/'docs/validation'/('main-recovery-candidate-'+args.variant+'.json')).write_text(json.dumps(result,indent=2)+'\n')
    print('PASS: recovered accounts merged privately with verified actual-main baseline, fresh native readback and interrupted-marker refusal')


if __name__=='__main__':main()
