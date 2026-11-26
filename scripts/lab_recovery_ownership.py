#!/usr/bin/env python3
"""Real Linux ownership/access and process-death proof in the owned Debian VM."""
import argparse
import datetime
import hashlib
import json
import shlex
import shutil

from lab_concurrent_smb import target_controller

PROGRAM=r'''
import hashlib,json,os,pathlib,shutil,signal,subprocess,sys,uuid
sys.path.insert(0,'/home/ubuntu/nas-source/scripts')
from lab_guest_checks import require_disposable_vm
require_disposable_vm()
sys.path.insert(0,'/home/ubuntu/nas-source/backend')
from app.config import load_config
from app.services import recovery_ownership as ownership,host_recovery as recovery,samba_identity as identities
from app.services.samba_runtime import resume_samba
from app.operations import Operation,RecoveryRequired,operation_history
cfg=load_config();assert cfg.storage.single_disk_mode and cfg.storage.live_path=='/srv/selfhost-nas'
owner=uuid.uuid4().hex;base=pathlib.Path(cfg.storage.live_path)
base_info=base.stat();base_identity=(base_info.st_uid,base_info.st_gid,base_info.st_mode)
fixture=base/('Ownership-Input-'+owner);fixture.mkdir(mode=0o700)
parent=base/('Ownership-Parent-'+owner);parent.mkdir(mode=0o755)
original=max(pathlib.Path('/var/lib/nas-lab-tests').glob('identity-target-*/Recovered'),key=lambda p:p.stat().st_mtime)
stage=fixture/'Recovered';shutil.copytree(original,stage)
doc=identities.staged_snapshot(stage);bindings={a['name']:a['name'] for a in doc['accounts']};assert len(bindings)==3
targets={key:ownership._target(value) for key,value in bindings.items()}
config=pathlib.Path('/etc/selfhost-nas/config.yaml').read_bytes();smb=pathlib.Path('/etc/samba/smb.conf').read_bytes()
def command(args,**kwargs):return subprocess.run(args,capture_output=True,text=True,timeout=60,**kwargs)
passdb_before=hashlib.sha256(command(['pdbedit','-L','-w']).stdout.encode()).hexdigest()
active=command(['systemctl','is-active','--quiet','smbd.service']).returncode==0
os.environ['SELFHOST_NAS_STATE_DIR']=str(fixture/'state')
cli=['/opt/selfhost-nas/.venv/bin/python','/home/ubuntu/nas-source/scripts/recovery_ownership.py']
def run_cli(name,*extra):
 args=[*cli,str(stage),str(parent),name]
 for old,new in bindings.items():args+=['--account',old+'='+new]
 return command([*args,*extra])
def as_user(account,code,*args):
 return command(['setpriv','--reuid',str(account['uid']),'--regid',str(account['gid']),'--clear-groups','--no-new-privs','--',cli[0],'-c',code,*map(str,args)])
workspace=None;acl_installed=False;probe=None;probe_mounted=False
try:
 subprocess.run(['systemctl','stop','smbd.service'],check=True)
 assert shutil.which('setfacl'),'Install the owned test-only ACL utility first'
 # Only the new preparation parent receives this default ACL; no live parent is changed.
 first=next(iter(targets.values()))
 subprocess.run(['setfacl','-m','d:u:'+str(first['uid'])+':rwx,d:g::---,d:o::---',str(parent)],check=True);acl_installed=True
 assert os.listxattr(parent),'Expected a real inherited default ACL fixture'
 name='Prepared-'+owner
 preview=run_cli(name);assert preview.returncode==0,'Ownership preview failed'
 plan=json.loads(preview.stdout);assert not plan['access_enabled'] and not pathlib.Path(plan['workspace']).exists()
 prepared=run_cli(name,'--prepare','--version',plan['version']);assert prepared.returncode==0,'Ownership preparation failed'
 result=json.loads(prepared.stdout);workspace=pathlib.Path(result['workspace'])
 assert result['ownership_prepared'] and not result['access_enabled']
 assert workspace.stat().st_uid==0 and workspace.stat().st_mode&0o777==0o700 and not os.listxattr(workspace)
 assert 'nt_hash' not in preview.stdout+prepared.stdout
 for source,target in targets.items():
  home=workspace/'data'/source
  for path in [home,*home.rglob('*')]:
   info=path.stat();assert (info.st_uid,info.st_gid)==(target['uid'],target['gid'])
   assert info.st_mode&0o777==(0o700 if path.is_dir() else 0o600) and not os.listxattr(path)
  assert as_user(target,'import pathlib,sys;pathlib.Path(sys.argv[1]).read_bytes()',home/'document.bin').returncode!=0
 # The real single-disk data root is intentionally 0700. Do not weaken it.
 # Expose only this owned fixture through a temporary test-only bind alias.
 probe=pathlib.Path('/srv')/('nas-ownership-probe-'+owner);probe.mkdir(mode=0o711)
 subprocess.run(['mount','--bind',str(workspace),str(probe)],check=True);probe_mounted=True
 # Test-only traversal grant: production preparation intentionally keeps these closed.
 workspace.chmod(0o711);(workspace/'data').chmod(0o711)
 try:
  names=list(targets)
  for index,source in enumerate(names):
   target=targets[source];home=probe/'data'/source;other=probe/'data'/names[(index+1)%len(names)]
   expected=hashlib.sha256((stage/'contents'/doc['shares'][source]['path'].lstrip('/')/'document.bin').read_bytes()).hexdigest()
   read=as_user(target,'import hashlib,pathlib,sys;print(hashlib.sha256(pathlib.Path(sys.argv[1]).read_bytes()).hexdigest())',home/'document.bin')
   assert read.returncode==0 and read.stdout.strip()==expected
   write=as_user(target,'import pathlib,sys;p=pathlib.Path(sys.argv[1]);p.write_bytes(b"owned test write");p.unlink()',home/'owner-write.tmp')
   assert write.returncode==0
   assert as_user(target,'import pathlib,sys;pathlib.Path(sys.argv[1]).read_bytes()',other/'document.bin').returncode!=0
   assert as_user(target,'import pathlib,sys;pathlib.Path(sys.argv[1]).write_bytes(b"forbidden")',other/'forbidden.tmp').returncode!=0
   assert not (other/'forbidden.tmp').exists()
 finally:
  (workspace/'data').chmod(0o700);workspace.chmod(0o700)
  subprocess.run(['umount',str(probe)],check=True);probe_mounted=False
 assert run_cli(name,'--prepare','--version',plan['version']).returncode!=0
 crash_state=fixture/'crash-state';crash_name='Interrupted-'+owner
 child=r"""
import json,os,signal,sys
sys.path.insert(0,'/home/ubuntu/nas-source/backend')
from app.config import load_config
from app.services import recovery_ownership as h
cfg=load_config();stage,parent,name=sys.argv[1:4];bindings=json.loads(sys.argv[4]);plan=h.preview(cfg,stage,parent,name,bindings)
real=h._set_owner
def killed(fd,uid,gid,directory):
 real(fd,uid,gid,directory)
 if uid!=0:os.kill(os.getpid(),signal.SIGKILL)
h._set_owner=killed
h.prepare(cfg,stage,parent,name,bindings,plan['version'])
"""
 killed=subprocess.run([cli[0],'-c',child,str(stage),str(parent),crash_name,json.dumps(bindings)],env={**os.environ,'SELFHOST_NAS_STATE_DIR':str(crash_state)},capture_output=True,timeout=180)
 assert killed.returncode==-signal.SIGKILL
 interrupted=parent/crash_name
 assert interrupted.stat().st_uid==0 and interrupted.stat().st_mode&0o777==0o700
 for source,target in targets.items():
  assert as_user(target,'import pathlib,sys;pathlib.Path(sys.argv[1]).read_bytes()',interrupted/'data'/source/'document.bin').returncode!=0
 os.environ['SELFHOST_NAS_STATE_DIR']=str(crash_state)
 try:Operation('storage')
 except RecoveryRequired:pass
 else:raise AssertionError('Interrupted ownership did not require review')
 assert any(row['status']=='interrupted' and row['needs_review'] for row in operation_history()['items'])
 journal=json.loads(next((crash_state/'recoveries').glob('*.ownership.json')).read_text());assert journal['state']=='preparing'
 assert recovery.verify_staging(str(stage))
 assert all(ownership._target(name)==target for name,target in targets.items())
 assert pathlib.Path('/etc/selfhost-nas/config.yaml').read_bytes()==config
 assert pathlib.Path('/etc/samba/smb.conf').read_bytes()==smb
 assert hashlib.sha256(command(['pdbedit','-L','-w']).stdout.encode()).hexdigest()==passdb_before
 current_base=base.stat();assert (current_base.st_uid,current_base.st_gid,current_base.st_mode)==base_identity
 print(json.dumps({'passed':True,'source_actual_encrypted_staging':True,'private_homes':len(targets),'source_to_target_uid':{a['name']:{'source':a['uid'],'target':targets[a['name']]['uid']} for a in doc['accounts']},
  'root_private_gate_denied_owner_access_before_activation':True,'real_default_acl_inheritance_stripped':True,'fresh_copy_owners_modes_and_content_verified':True,
  'owner_read_write_and_cross_user_read_write_denial':True,'temporary_test_gate_grants_reclosed':True,'test_only_bind_alias_removed':True,'private_live_root_not_relaxed':True,'repeat_workspace_refused':True,
  'sigkill_after_first_nonroot_chown':True,'interrupted_workspace_inaccessible_and_unverified':True,'subsequent_mutations_require_review':True,
  'original_staging_and_target_accounts_unchanged':True,'main_settings_and_passdb_unchanged':True,'production_access_enabled':False,
  'limits':['Only normalized owner-only private homes; arbitrary original ACLs and shared policies are not recreated','Permission probes used a temporary bind alias and test-only traversal grants, both removed/reclosed; the actual single-disk root remained private','SIGKILL is not a physical/VM power cut; no full host or Samba activation']}))
finally:
 if workspace is not None:
  (workspace/'data').chmod(0o700);workspace.chmod(0o700)
 if probe_mounted:subprocess.run(['umount',str(probe)],check=True)
 if active:resume_samba(cfg)
 assert pathlib.Path('/etc/selfhost-nas/config.yaml').read_bytes()==config
 assert pathlib.Path('/etc/samba/smb.conf').read_bytes()==smb
 current_base=base.stat();assert (current_base.st_uid,current_base.st_gid,current_base.st_mode)==base_identity
'''


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--installed',action='store_true');args=parser.parse_args()
    lab=target_controller()
    if shutil.disk_usage(lab.REPO).free<6*1024**3:raise RuntimeError('Keep at least 6 GiB host headroom for this test')
    lab.mark_guest();lab.upload_source()
    program=PROGRAM
    if args.installed:program=program.replace('/home/ubuntu/nas-source/backend','/opt/selfhost-nas/backend').replace('/home/ubuntu/nas-source/scripts/recovery_ownership.py','/opt/selfhost-nas/scripts/recovery_ownership.py')
    result=json.loads(lab.ssh(lab.state(),'sudo /opt/selfhost-nas/.venv/bin/python -c '+shlex.quote(program),timeout=600).stdout)
    names=['backend/app/services/recovery_ownership.py','scripts/recovery_ownership.py']
    result.update(recorded_at_utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),production_nas_contacted=False,installed_release=args.installed,
                  source_sha256={n:hashlib.sha256((lab.REPO/n).read_bytes()).hexdigest() for n in [*names,'scripts/lab_recovery_ownership.py']})
    if args.installed:
        program="import hashlib,json,pathlib;print(json.dumps({n:hashlib.sha256((pathlib.Path('/opt/selfhost-nas')/n).read_bytes()).hexdigest() for n in "+repr(names)+"}))"
        installed=json.loads(lab.ssh(lab.state(),'python3 -c '+shlex.quote(program)).stdout)
        assert all(result['source_sha256'][n]==v for n,v in installed.items());result['installed_source_sha256']=installed
    (lab.REPO/'docs/validation/recovery-ownership-native.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print('PASS: real private ownership, ACL removal, owner/cross-user permissions and guarded SIGKILL recovery')


if __name__=='__main__':main()
