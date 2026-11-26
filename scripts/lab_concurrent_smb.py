#!/usr/bin/env python3
"""Concurrent real SMB clients, actual quiescence and cross-host file recovery.

Only explicitly owned VirtualBox guests and synthetic files are used. The
cross-host stage verifies file recovery; it does not activate a full NAS image.
"""
import datetime
import hashlib
import importlib.util
import json
from pathlib import Path
import shlex
import shutil
import subprocess
import uuid
import vm_lab as lab

PROGRAM=r'''
import concurrent.futures,contextlib,hashlib,json,os,pathlib,secrets,subprocess,sys,tarfile,threading,time,uuid,yaml
sys.path.insert(0,'/home/ubuntu/nas-source/scripts')
from lab_guest_checks import require_disposable_vm,Client,ROOT,REPORT,record
require_disposable_vm()
sys.path.insert(0,'/opt/selfhost-nas/backend')
from app.config import load_config
from app.services.atomic_file import replace_bytes
from app.services.protected_storage import filesystem_location
from app.services.samba_runtime import resume_samba
from app.services.mirror_status import verified_snapshot
from app.services.external_backup import has_immich_data
import backup_mirror as mirror
c=Client();c.authenticate();cfg=load_config()
assert not has_immich_data(cfg),'Use the dedicated synthetic non-photo fixture'
before_config=pathlib.Path('/etc/selfhost-nas/config.yaml').read_bytes()
before_smb=pathlib.Path('/etc/samba/smb.conf').read_bytes()
initial_active=subprocess.run(['systemctl','is-active','--quiet','smbd.service']).returncode==0
sample=pathlib.Path('/home/ubuntu/previous-personal-files/personal-photo.txt')
original=hashlib.sha256(sample.read_bytes()).hexdigest()
owner=uuid.uuid4().hex
fixture=ROOT/('concurrent-smb-'+owner);fixture.mkdir(mode=0o700)
cloud=pathlib.Path(cfg.storage.live_path)/'CloudData'
users=[];expected={};lock=threading.Lock()
prepared=threading.Barrier(4);paused=threading.Event();resumed=threading.Event()
finished_writes=threading.Barrier(3)
denied=[threading.Event() for _ in range(3)]
shared='LabShared'+owner[:10];cross='LabParent'+owner[:10]
def command(argv,good=True):
 p=subprocess.run(argv,capture_output=True,text=True,timeout=90)
 if good and p.returncode:raise RuntimeError('Owned SMB client command failed: '+str(argv[:2])+' '+p.stderr[-250:])
 return p
def smb(share,auth,operation,good=True):
 return command(['smbclient','//127.0.0.1/'+share,'-A',str(auth),'-c',operation],good)
def add_expected(relative,payload):
 with lock:expected[relative]=hashlib.sha256(payload).hexdigest()
def upload_and_check(share,auth,name,payload,local,relative):
 local.write_bytes(payload)
 smb(share,auth,'put '+str(local)+' '+name)
 downloaded=local.with_suffix('.download')
 smb(share,auth,'get '+name+' '+str(downloaded))
 assert downloaded.read_bytes()==payload,'Successful SMB upload/download changed content'
 add_expected(relative,payload)
def writer(index):
 user,auth=users[index]
 local=fixture/('payload-'+str(index)+'.bin')
 for cycle in range(8):
  payload=secrets.token_bytes(256*1024)
  name='file-'+str(index)+'-'+str(cycle)+'.bin'
  upload_and_check(user,auth,name,payload,local,user+'/'+name)
  upload_and_check(shared,auth,name,payload,local,shared+'/'+name)
  if cycle%2==0:
   renamed='renamed-'+str(index)+'-'+str(cycle)+'.bin'
   smb(shared,auth,'rename '+name+' '+renamed)
   with lock:expected[shared+'/'+renamed]=expected.pop(shared+'/'+name)
  else:
   smb(shared,auth,'del '+name)
   assert not (cloud/shared/name).exists()
   with lock:expected.pop(shared+'/'+name)
 finished_writes.wait(timeout=120)
 other=users[(index+1)%3][0]
 assert smb(other,auth,'ls',False).returncode!=0,'A private share leaked to another account'
 assert (cloud/other/('file-'+str((index+1)%3)+'-0.bin')).is_file()
 smb(cross,auth,'ls')
 own_alias=fixture/('own-alias-'+str(index))
 smb(cross,auth,'get '+user+'/file-'+str(index)+'-0.bin '+str(own_alias))
 assert hashlib.sha256(own_alias.read_bytes()).hexdigest()==expected[user+'/file-'+str(index)+'-0.bin']
 forbidden=fixture/('forbidden-'+str(index))
 assert smb(cross,auth,'get '+other+'/file-'+str((index+1)%3)+'-0.bin '+str(forbidden),False).returncode!=0
 assert not forbidden.exists(),'Private data leaked through a permitted parent alias'
 prepared.wait(timeout=120)
 assert paused.wait(60),'The real backup did not pause Samba'
 attempt=smb(user,auth,'put '+str(local)+' during-backup.bin',False)
 assert attempt.returncode!=0,'A writer was allowed while Samba was quiesced'
 denied[index].set()
 assert resumed.wait(120),'Samba was not restored after the actual mirror'
 payload=secrets.token_bytes(64*1024)
 upload_and_check(user,auth,'after-backup.bin',payload,local,user+'/after-backup.bin')
 return {'account':user,'pre_backup_upload_download_pairs':16,'shared_renames':4,'shared_deletes':4,'private_access_denied':True,'parent_alias_own_file_verified':True,'parent_alias_private_access_denied':True,'write_during_quiescence_refused':True,'post_resume_read_write':True}
try:
 assert command(['which','smbclient'],False).returncode==0,'Native SMB client is required'
 command(['systemctl','start','smbd.service'])
 for index in range(3):
  name='lab'+owner[:6]+str(index)
  assert command(['id','-u',name],False).returncode!=0
  password=secrets.token_urlsafe(28)
  auth=fixture/(name+'.auth');auth.write_text('username = '+name+'\npassword = '+password+'\n');auth.chmod(0o600)
  users.append((name,auth))
  c.request('POST','/api/shares/users',{'username':name,'password':password,'create_private_share':True,'share_names':[],'sync_filebrowser':False})
 names=[name for name,_ in users]
 c.request('POST','/api/shares/share',{'name':shared,'path':str(cloud/shared),'valid_users':names,'read_only':False,'create_dir':True})
 c.request('POST','/api/shares/share',{'name':cross,'path':str(cloud),'valid_users':names,'read_only':False,'create_dir':False})
 scheduled=load_config();scheduled.storage.backup_path='/mnt/nas-lab-backup'
 identity=filesystem_location(pathlib.Path(scheduled.storage.backup_path))
 scheduled.storage.backup_filesystem_uuid=identity['uuid'];scheduled.storage.backup_filesystem_path=identity['path']
 scheduled.storage.archive_path='';scheduled.modules.mirror_backup.enabled=True
 scheduled.modules.mirror_backup.include_pc_data=False
 scheduled.modules.mirror_backup.backup_root=str(pathlib.Path(scheduled.storage.backup_path)/('concurrent-fixture-'+owner))
 scheduled.modules.mirror_backup.log_file=str(fixture/'mirror.log')
 private=fixture/'scheduled.yaml';private.write_text(yaml.safe_dump(scheduled.model_dump(mode='json')));private.chmod(0o600)
 mirror.CONFIG_PATH=str(private)
 real_quiet=mirror.quiet_writers
 @contextlib.contextmanager
 def observed_quiet(*args):
  with real_quiet(*args):
   assert subprocess.run(['systemctl','is-active','--quiet','smbd.service']).returncode!=0
   paused.set()
   assert all(event.wait(30) for event in denied),'A client did not observe the write pause'
   yield
 mirror.quiet_writers=observed_quiet
 with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
  futures=[pool.submit(writer,index) for index in range(3)]
  try:
   prepared.wait(timeout=150)
   before_pause=dict(expected)
   assert mirror.main()==0
  finally:resumed.set()
  results=[future.result(timeout=120) for future in futures]
 root=pathlib.Path(scheduled.modules.mirror_backup.backup_root)
 assert verified_snapshot(root,False)
 copied=root/'CloudData_Mirror/CloudData'
 for relative,digest in before_pause.items():
  assert hashlib.sha256((copied/relative).read_bytes()).hexdigest()==digest
 for relative,digest in expected.items():
  assert hashlib.sha256((cloud/relative).read_bytes()).hexdigest()==digest
 assert hashlib.sha256(sample.read_bytes()).hexdigest()==original
 archive=fixture/'verified-workload.tar.gz'
 selected=[*names,shared]
 with tarfile.open(archive,'x:gz') as output:
  for name in selected:output.add(copied/name,arcname=name)
 archive.chmod(0o600)
 assert archive.stat().st_size<128*1024**2
 proof={'passed':True,'run_id':owner,'clients':results,'parallel_clients':3,'verified_before_pause_files':len(before_pause),'verified_final_files':len(expected),'source_sample_sha256_unchanged':original,'actual_samba_quiescence_and_resume':True,'verified_mirror_generation':True,'backup_file_sha256':before_pause,'archive':str(archive),'archive_sha256':hashlib.sha256(archive.read_bytes()).hexdigest(),'archive_bytes':archive.stat().st_size,'source_script_sha256':hashlib.sha256(pathlib.Path('/home/ubuntu/nas-source/scripts/backup_mirror.py').read_bytes()).hexdigest(),'limits':['Generated native SMB clients; no actual phone library','Clients use distinct filenames; simultaneous edits to the same file are not claimed atomic','Samba and FileBrowser accounts remain independent']}
 (fixture/'proof.json').write_text(json.dumps(proof,indent=2))
 report=json.loads(REPORT.read_text());record(report,'real_concurrent_smb_workload_and_backup',proof)
 print('PASS: three real concurrent SMB clients, private isolation, actual backup pause/resume and file hashes',flush=True)
finally:
 resumed.set();paused.set()
 command(['systemctl','stop','smbd.service'],False)
 replace_bytes(pathlib.Path('/etc/selfhost-nas/config.yaml'),before_config)
 replace_bytes(pathlib.Path('/etc/samba/smb.conf'),before_smb,0o644)
 for name,_ in users:command(['smbpasswd','-x',name],False)
 # Keep locked, nologin OS identities reserved while their generated files
 # remain, matching the product's non-destructive Samba account removal.
 if initial_active:resume_samba(cfg)
 assert pathlib.Path('/etc/selfhost-nas/config.yaml').read_bytes()==before_config
 assert hashlib.sha256(sample.read_bytes()).hexdigest()==original
'''


def target_controller():
    spec=importlib.util.spec_from_file_location('nas_cross_host_target',Path(__file__).with_name('vm_lab.py'))
    value=importlib.util.module_from_spec(spec);spec.loader.exec_module(value)
    value.LAB=value.scoped(value.LAB/'debian12')
    return value


def ssh_bytes(controller,value,remote,data=None):
    argv=['ssh','-i',str(controller.scoped(Path(value['key']))),'-p',str(value['ssh_port']),'-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(controller.scoped(Path(value['directory'])/'known-hosts')),'ubuntu@127.0.0.1',remote]
    result=subprocess.run(argv,input=data,capture_output=True,timeout=180)
    if result.returncode:raise RuntimeError('Owned cross-host transfer failed: '+result.stderr.decode(errors='replace')[-300:])
    return result.stdout


def main():
    if shutil.disk_usage(lab.REPO).free<6*1024**3:raise RuntimeError('Keep at least 6 GiB host headroom for this bounded fixture')
    value=lab.state();lab.mark_guest();lab.upload_source()
    lab.ssh(value,'sudo /opt/selfhost-nas/.venv/bin/python -c '+shlex.quote(PROGRAM),timeout=1200,capture=False)
    report=json.loads(lab.ssh(value,'sudo cat /var/lib/nas-lab-tests/report.json').stdout)
    proof=report['checks']['real_concurrent_smb_workload_and_backup']
    raw=ssh_bytes(lab,value,'sudo cat '+shlex.quote(proof['archive']))
    assert len(raw)==proof['archive_bytes'] and hashlib.sha256(raw).hexdigest()==proof['archive_sha256']
    target=target_controller();destination=target.state();target.mark_guest()
    assert destination['uuid']!=value['uuid']
    restore=r'''
import hashlib,io,json,os,pathlib,sys,tarfile
sys.path.insert(0,'/home/ubuntu/nas-source/scripts')
from lab_guest_checks import require_disposable_vm
require_disposable_vm()
expected=EXPECTED
root=pathlib.Path('/var/lib/nas-lab-tests')/('cross-host-files-'+OWNER)
root.mkdir(mode=0o700)
raw=sys.stdin.buffer.read(128*1024**2+1)
assert len(raw)<=128*1024**2
with tarfile.open(fileobj=io.BytesIO(raw),mode='r:gz') as archive:
 members=archive.getmembers()
 assert sum(m.size for m in members)<128*1024**2
 for member in members:
  path=pathlib.PurePosixPath(member.name)
  assert not path.is_absolute() and '..' not in path.parts and path.parts
  assert member.isdir() or member.isreg(),'Links and special files cannot be automatically restored'
  target=root.joinpath(*path.parts)
  if member.isdir():target.mkdir(mode=0o700,parents=True,exist_ok=True);continue
  assert member.name in expected,'Unexpected recovery file'
  target.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
  source=archive.extractfile(member)
  with target.open('xb') as output:
   while block:=source.read(1024**2):output.write(block)
   output.flush();os.fsync(output.fileno())
  target.chmod(0o600)
actual={str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob('*') if p.is_file()}
assert actual==expected,'Fresh-host recovered contents differ from the verified backup'
print(json.dumps({'passed':True,'files':len(actual),'fresh_private_directory':str(root),'all_recovered_sha256_match':True,'same_application_configuration_not_activated':True,'limits':['Cross-host file recovery into a fresh root-private directory','Does not restore Samba passdb/Linux identities or activate Hub/app services']}))
'''.replace('EXPECTED',repr(proof['backup_file_sha256'])).replace('OWNER',repr(proof['run_id']))
    recovered=json.loads(ssh_bytes(target,destination,'sudo /opt/selfhost-nas/.venv/bin/python -c '+shlex.quote(restore),raw))
    public={**proof,'cross_host_file_recovery':recovered,'source_and_target_vm_different':True,'recorded_at_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'production_nas_contacted':False,'main_source_config_restored':True}
    public.pop('archive',None)
    (lab.REPO/'docs/validation/concurrent-smb-cross-host.json').write_text(json.dumps(public,indent=2)+'\n',encoding='utf-8')
    print('PASS: verified synthetic backup files recovered on the second owned VM; no host configuration activated')


if __name__=='__main__':main()
