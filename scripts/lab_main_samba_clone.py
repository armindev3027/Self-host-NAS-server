#!/usr/bin/env python3
"""Clone the actual stopped main Samba context in an explicitly owned VM."""
import argparse
import datetime
import hashlib
import json
import shlex
import shutil

import vm_lab
from lab_concurrent_smb import target_controller

PROGRAM=r'''
import hashlib,json,os,pathlib,secrets,signal,subprocess,sys,uuid
sys.path.insert(0,'/home/ubuntu/nas-source/scripts')
from lab_guest_checks import require_disposable_vm
require_disposable_vm()
sys.path.insert(0,'/home/ubuntu/nas-source/backend')
from app.config import load_config
from app.operations import Operation,RecoveryRequired
from app.services import main_samba_clone as clone,samba_policy_restore as policy,storage_transaction as transaction
from app.services.samba_runtime import resume_samba
cfg=load_config();root=pathlib.Path('/var/lib/nas-lab-tests')/('main-clone-'+uuid.uuid4().hex);root.mkdir(mode=0o700)
state=root/'state';state.mkdir(mode=0o700);os.environ['SELFHOST_NAS_STATE_DIR']=str(state)
def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def command(argv):return subprocess.run(argv,capture_output=True,text=True,timeout=300)
active=command(['systemctl','is-active','--quiet','smbd.service']).returncode==0
protected=pathlib.Path('/home/ubuntu/previous-personal-files/personal-photo.txt');personal=digest(protected)
saved=[];seeded=0
try:
 if active:
  try:clone.preview(cfg,'refused-active')
  except ValueError:pass
  else:raise AssertionError('Active main Samba snapshot accepted')
 assert command(['systemctl','stop','smbd.service']).returncode==0
 initial=clone._source()
 for record in initial['files'].values():
  path=pathlib.Path(record['path']);info=path.stat();saved.append((path,path.read_bytes(),info.st_mode&0o777,(info.st_uid,info.st_gid)))
 # Seed only disposable, already-locked fixture identities; originals are restored in finally.
 targets=json.loads((pathlib.Path(sys.argv[1])/'credentials-ready.json').read_bytes())['targets']
 listing=command(['pdbedit','-s',initial['config']['path'],'-L']);assert listing.returncode==0
 existing={line.split(':',1)[0] for line in listing.stdout.splitlines() if line}
 for row in targets[:2]:
  if row['target'] in existing:continue
  password=secrets.token_hex(24)
  p=subprocess.run(['smbpasswd','-s','-a','-c',initial['config']['path'],row['target']],input=password+'\n'+password+'\n',capture_output=True,text=True,timeout=30)
  assert p.returncode==0,'Synthetic main-account setup failed';seeded+=1
 before=clone._source()
 p=clone.preview(cfg,'main-copy');result=clone.prepare(cfg,'main-copy',p['version'])
 verified=clone.verify(cfg,'main-copy');assert verified['main_clone_verified'] and verified['account_count']>0
 assert not verified['access_enabled'] and not verified['live_compatibility_verified']
 bundle=pathlib.Path(result['bundle']);snap=json.loads((bundle/clone.SNAPSHOT).read_bytes())
 assert len(snap['snapshot']['accounts'])==verified['account_count'] and len(snap['unix'])==verified['account_count']
 for role,record in before['files'].items():assert digest(bundle/role)==record['sha256']
 fd=os.open(bundle,os.O_RDONLY|os.O_DIRECTORY)
 try:
  try:policy.guard(bundle/'smb.conf',fd,netbios=before['netbios'],workgroup=before['workgroup'])
  except ValueError:pass
  else:raise AssertionError('Sealed main clone may be reopened by the native mutator')
 finally:os.close(fd)
 # An unchanged marker cannot mask changed clone data.
 database=bundle/'private/passdb.tdb';good=database.read_bytes();database.write_bytes(b'changed private clone')
 try:
  try:clone.verify(cfg,'main-copy')
  except ValueError:pass
  else:raise AssertionError('Changed clone bytes accepted')
 finally:clone.replace_bytes(database,good)
 assert clone.verify(cfg,'main-copy')['main_clone_verified']
 child=r"""
import os,signal,sys
sys.path.insert(0,'/home/ubuntu/nas-source/backend')
from app.config import load_config
from app.services import main_samba_clone as c
cfg=load_config();actual=c.replace_bytes
def cut(path,content,*args,**kw):
 actual(path,content,*args,**kw)
 if path.name=='passdb.tdb' and path.parent.parent.name=='interrupted':os.kill(os.getpid(),signal.SIGKILL)
c.replace_bytes=cut
p=c.preview(cfg,'interrupted');c.prepare(cfg,'interrupted',p['version'])
"""
 p=command(['/opt/selfhost-nas/.venv/bin/python','-c',child]);assert p.returncode==-signal.SIGKILL
 interrupted=bundle.parent/'interrupted';assert (interrupted/'private/passdb.tdb').exists() and not (interrupted/clone.READY).exists()
 try:Operation('storage')
 except RecoveryRequired:pass
 else:raise AssertionError('Interrupted clone did not require operation review')
 assert clone.verify(cfg,'main-copy')['main_clone_verified']
 assert clone._source()==before and digest(protected)==personal
 report={'passed':True,'source_tree_only':True,'actual_stopped_main_source_files_not_synthetic_passdb':True,'synthetic_main_accounts_seeded_for_preservation_test':seeded,'account_count':verified['account_count'],'database_secrets_and_policy_images_byte_identical':True,'two_separate_native_clone_captures_and_current_unix_bindings':True,'sealed_mutator_refusal':True,'changed_clone_bytes_refused':True,'actual_sigkill_after_private_database_copy':True,'partial_clone_unsealed_and_operation_review_required':True,'source_main_context_unchanged_during_clone_and_protected_data_unchanged':True,'completed_clone_stays_verified':True,'access_enabled':False,'live_compatibility_verified':False,'production_nas_contacted':False}
finally:
 if saved:
  assert command(['systemctl','stop','smbd.service']).returncode==0
  for path,raw,mode,owner in saved:transaction.replace(path,raw,mode,owner=owner)
  assert all(path.read_bytes()==raw for path,raw,mode,owner in saved)
 if active:resume_samba(cfg)
report['pre_fixture_main_images_restored']=True
print(json.dumps(report))
'''


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--variant',choices=('ubuntu','debian12'),default='debian12')
    args=p.parse_args();lab=vm_lab if args.variant=='ubuntu' else target_controller()
    if shutil.disk_usage(lab.REPO).free<6*1024**3:raise RuntimeError('Keep at least 6 GiB host headroom')
    lab.mark_guest();lab.upload_source()
    filename='recovery-credentials-ubuntu-native.json' if args.variant=='ubuntu' else 'recovery-credentials-native.json'
    source=json.loads((lab.REPO/'docs/validation'/filename).read_text())['private_bundle']
    result=json.loads(lab.ssh(lab.state(),'sudo /opt/selfhost-nas/.venv/bin/python -c '+shlex.quote(PROGRAM)+' '+shlex.quote(source),timeout=900).stdout)
    names=('backend/app/services/main_samba_clone.py','backend/app/services/main_samba_snapshot.py',
           'backend/app/services/samba_policy_restore.py','scripts/main_samba_clone_native.py','scripts/lab_main_samba_clone.py')
    result.update(variant=args.variant,recorded_at_utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),
                  source_sha256={n:hashlib.sha256((lab.REPO/n).read_bytes()).hexdigest() for n in names},
                  limits=['Stopped main context copied/verified privately only; no recovered-account merge, live share/service publication or compatibility certificate',
                          'Native SDK opens generated private clones; originals are read/hash/copied and compared before completion',
                          'Source-tree proof with installed runtime; no installed upgrade, actual reboot/physical power loss, new soak or reliability percentage'])
    (lab.REPO/'docs/validation'/('main-samba-clone-'+args.variant+'.json')).write_text(json.dumps(result,indent=2)+'\n')
    print('PASS: actual stopped main images and UNIX bindings cloned privately, verified twice, changed/partial clones refused')


if __name__=='__main__':main()
