#!/usr/bin/env python3
"""Exercise opaque SAM/config rollback and isolated stdlib recovery in owned VMs."""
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
from app.operations import Operation,RecoveryRequired
from app.services import storage_transaction as t
source=pathlib.Path(sys.argv[1]);fixture=pathlib.Path('/var/lib/nas-lab-tests')/('credential-txn-'+uuid.uuid4().hex);fixture.mkdir(mode=0o700)
images=fixture/'images';images.mkdir(mode=0o700);before=images/'before.tdb';after=images/'after.tdb'
shutil.copy2(source,before);shutil.copy2(source,after)
def command(argv,**kw):return subprocess.run(argv,capture_output=True,text=True,timeout=90,**kw)
def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()
builder=r"""
import os,sys,tdb
db=tdb.open(sys.argv[1],flags=os.O_RDONLY);old={k:db[k] for k in db.keys()};db.close()
db=tdb.open(sys.argv[2]);db[b'NAS-LAB/opaque-publication-test']=b'candidate metadata marker';db.close()
db=tdb.open(sys.argv[2],flags=os.O_RDONLY);assert all(db[k]==value for k,value in old.items());db.close()
"""
assert command(['/usr/bin/python3','-c',builder,str(before),str(after)]).returncode==0
assert digest(before)!=digest(after)
vault=fixture/'vault';vault.mkdir(mode=0o700);database=vault/'passdb.tdb'
config_dir=fixture/'etc';config_dir.mkdir(mode=0o700);samba=config_dir/'smb.conf';hub=config_dir/'config.yaml'
old_smb=b'[global]\nworkgroup = WORKGROUP\n';new_smb=old_smb+b'# candidate metadata only\n'
old_hub=b'# synthetic desired state before\n';new_hub=b'# synthetic desired state after\n'
actual_env=pathlib.Path('/etc/selfhost-nas/.env');actual_smb=pathlib.Path('/etc/samba/smb.conf');personal=pathlib.Path('/home/ubuntu/previous-personal-files/personal-photo.txt')
active=command(['systemctl','is-active','--quiet','smbd.service']).returncode==0
checkpoints={str(p):digest(p) for p in (actual_env,actual_smb,personal,source)}
namespace_root=os.readlink('/proc/self/ns/mnt')
def setup(label):
 state=fixture/('state-'+label);state.mkdir(mode=0o700)
 for path,data in ((database,before.read_bytes()),(samba,old_smb),(hub,old_hub)):
  path.write_bytes(data);path.chmod(0o600)
 os.environ.update(SELFHOST_NAS_STATE_DIR=str(state),SELFHOST_NAS_SAM_DB=str(database),SELFHOST_NAS_SMB_CONF=str(samba),SELFHOST_NAS_CONFIG=str(hub))
 return state
def publish():t.publish_credentials(before.read_bytes(),after.read_bytes(),old_smb,new_smb,uuid.uuid4().hex,config=(old_hub,new_hub))
namespace=r"""
import importlib.util,os,pathlib,subprocess,sys
envfile,helper,services,cut,parent_ns=sys.argv[1:]
assert os.readlink('/proc/self/ns/mnt')!=parent_ns
subprocess.run(['mount','--bind',envfile,'/etc/selfhost-nas/.env'],check=True)
if cut:
 sys.path.insert(0,services)
 import storage_transaction as t
 original=t.replace
 def interrupted(path,data,mode,**kw):
  original(path,data,mode,**kw)
  if str(path)==cut:os._exit(74)
 t.replace=interrupted
 spec=importlib.util.spec_from_file_location('isolated_recovery',helper);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);m.main(boot=True)
else:
 os.execv('/usr/bin/python3',['/usr/bin/python3','-I','-S',helper,'--boot'])
"""
def recover_cli(state,cut=''):
 env=state/'fixture.env'
 values={k:os.environ[k] for k in ('SELFHOST_NAS_STATE_DIR','SELFHOST_NAS_SAM_DB','SELFHOST_NAS_SMB_CONF','SELFHOST_NAS_CONFIG')}
 env.write_text(''.join(k+'='+v+'\n' for k,v in values.items()));env.chmod(0o600)
 return command(['unshare','--mount','--propagation','private','--fork','/usr/bin/python3','-I','-S','-c',namespace,str(env),'/home/ubuntu/nas-source/scripts/storage_recovery.py','/home/ubuntu/nas-source/backend/app/services',cut,namespace_root])
child=r"""
import os,pathlib,signal,sys
sys.path.insert(0,'/home/ubuntu/nas-source/backend')
from app.operations import Operation
from app.services import storage_transaction as t
before,after,cut=sys.argv[1:]
op=Operation('storage');original=t.replace
def interrupted(path,data,mode,**kw):
 original(path,data,mode,**kw)
 if str(path)==cut:os.kill(os.getpid(),signal.SIGKILL)
t.replace=interrupted
sam=pathlib.Path(os.environ['SELFHOST_NAS_SMB_CONF']);hub=pathlib.Path(os.environ['SELFHOST_NAS_CONFIG'])
t.publish_credentials(pathlib.Path(before).read_bytes(),pathlib.Path(after).read_bytes(),sam.read_bytes(),sam.read_bytes()+b'# candidate metadata only\n',op.id,config=(hub.read_bytes(),b'# synthetic desired state after\n'))
op.finish()
"""
try:
 setup('active-refusal')
 assert active,'This owned fixture expects its original Samba service active'
 try:publish()
 except t.StorageRecoveryError:pass
 else:raise AssertionError('Active Samba must refuse binary publication')
 assert database.read_bytes()==before.read_bytes() and samba.read_bytes()==old_smb
 assert command(['systemctl','stop','smbd.service']).returncode==0
 # Successful file commit remains stopped and is never auto-downgraded.
 setup('commit');op=Operation('storage')
 try:publish();op.finish()
 except Exception:op.finish(error='Native credential transaction failed');raise
 assert t.read()['phase']=='committed' and not t.recover()
 assert database.read_bytes()==after.read_bytes() and samba.read_bytes()==new_smb and hub.read_bytes()==new_hub
 assert database.stat().st_mode&0o777==samba.stat().st_mode&0o777==0o600
 rounds=[]
 for boundary in ('journal','database','samba','hub'):
  state=setup(boundary);cut={'journal':t.state_path(),'database':database,'samba':samba,'hub':hub}[boundary]
  p=command(['/opt/selfhost-nas/.venv/bin/python','-c',child,str(before),str(after),str(cut)]);assert p.returncode==-signal.SIGKILL
  assert t.read()['version']==2 and t.read()['phase']=='prepared'
  if boundary=='hub':
   p=recover_cli(state,str(samba));assert p.returncode==74 and t.read()['phase']=='prepared'
  p=recover_cli(state);assert p.returncode==0,'Isolated stdlib recovery failed'
  assert t.read()['phase']=='rolled_back'
  assert database.read_bytes()==before.read_bytes() and samba.read_bytes()==old_smb and hub.read_bytes()==old_hub
  assert database.stat().st_mode&0o777==samba.stat().st_mode&0o777==0o600
  try:Operation('storage')
  except RecoveryRequired:pass
  else:raise AssertionError('Interrupted operation review must survive file rollback')
  rounds.append(boundary)
 # Foreign configuration edits are retained; no first partial rollback is made.
 state=setup('foreign-edit')
 p=command(['/opt/selfhost-nas/.venv/bin/python','-c',child,str(before),str(after),str(hub)]);assert p.returncode==-signal.SIGKILL
 samba.write_bytes(b'independent configuration edit\n')
 p=recover_cli(state);assert p.returncode!=0 and database.read_bytes()==after.read_bytes() and samba.read_bytes()==b'independent configuration edit\n'
 assert t.read()['phase']=='prepared'
 assert command(['systemctl','is-active','--quiet','smbd.service']).returncode!=0
 assert all(digest(pathlib.Path(path))==value for path,value in checkpoints.items())
 print(json.dumps({'passed':True,'source_tree_only':True,'valid_disposable_TDB_images_with_old_record_values_preserved':True,'candidate_is_synthetic_metadata_change_not_a_merged_user_candidate':True,'active_samba_publication_refused':True,'binary_samba_hub_pair_commit_without_service_start':True,'actual_sigkill_boundaries':rounds,'second_process_loss_during_rollback_recovered':True,'isolated_mount_namespace_env_overlay_actual_host_env_unchanged':True,'stdlib_boot_style_CLI_without_site_packages_recovers_pair':True,'original_modes_preserved':True,'operation_review_still_required_after_rollback':True,'foreign_edit_refused_before_any_restore':True,'main_configuration_original_bundle_and_protected_file_unchanged':True,'services_started_by_publication_or_recovery':False,'recovered_access_enabled':False}))
finally:
 if active:subprocess.run(['systemctl','start','smbd.service'],check=True,timeout=60)
'''


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--variant',choices=('ubuntu','debian12'),default='debian12')
    args=parser.parse_args();lab=vm_lab if args.variant=='ubuntu' else target_controller()
    if shutil.disk_usage(lab.REPO).free<6*1024**3:raise RuntimeError('Keep at least 6 GiB host headroom for this bounded proof')
    lab.mark_guest();lab.upload_source()
    filename='recovery-credentials-ubuntu-native.json' if args.variant=='ubuntu' else 'recovery-credentials-native.json'
    old=json.loads((lab.REPO/'docs/validation'/filename).read_text());source=old['private_bundle']+'/private/passdb.tdb'
    result=json.loads(lab.ssh(lab.state(),'sudo /opt/selfhost-nas/.venv/bin/python -c '+shlex.quote(PROGRAM)+' '+shlex.quote(source),timeout=900).stdout)
    names=('backend/app/services/storage_transaction.py','backend/app/services/recovery_activation.py','scripts/storage_recovery.py','scripts/lab_credential_transaction.py')
    result.update(recorded_at_utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),variant=args.variant,production_nas_contacted=False,
                  source_sha256={n:hashlib.sha256((lab.REPO/n).read_bytes()).hexdigest() for n in names},
                  limits=['Opaque file publication/recovery only; no semantic SAM-user merge, share/data-path activation or live recovery controller integration','A private valid SAM clone receives only a synthetic metadata key; actual main passdb/configuration are not replaced','Mount namespace overlays only the test process view of the env file; no installed helper or application upgrade','SIGKILL is process loss, not physical/VM power loss or an actual reboot; no reliability percentage or new soak'])
    (lab.REPO/'docs/validation'/('credential-transaction-'+args.variant+'.json')).write_text(json.dumps(result,indent=2)+'\n')
    print('PASS: private binary/config commit, four SIGKILL boundaries, repeated stdlib rollback and foreign-edit refusal; no access activation')


if __name__=='__main__':main()
