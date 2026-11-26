#!/usr/bin/env python3
"""Real SMB clients and scheduled mirror, only inside the owned Ubuntu lab."""
import shlex
import vm_lab as lab

PROGRAM = r'''
import gzip,hashlib,json,os,pathlib,secrets,shutil,subprocess,sys,time,uuid,yaml
sys.path.insert(0,'/home/ubuntu/nas-source/scripts')
from lab_guest_checks import require_disposable_vm,Client,REPORT,ROOT,record
require_disposable_vm()
sys.path.insert(0,'/home/ubuntu/nas-source/backend')
from app.config import load_config,HubConfig
from app.services.atomic_file import replace_bytes
from app.services.protected_storage import filesystem_location
from app.services.samba_runtime import resume_samba
import backup_mirror as mirror
client=Client();client.authenticate()
cfg=load_config()
before_config=pathlib.Path('/etc/selfhost-nas/config.yaml').read_bytes()
before_smb=pathlib.Path('/etc/samba/smb.conf').read_bytes()
initial_active=subprocess.run(['systemctl','is-active','--quiet','smbd.service']).returncode==0
sample=pathlib.Path('/home/ubuntu/previous-personal-files/personal-photo.txt')
sample_hash=hashlib.sha256(sample.read_bytes()).hexdigest()
fixture=ROOT/('samba-'+uuid.uuid4().hex[:10]);fixture.mkdir(mode=0o700)
report=json.loads(REPORT.read_text())
users=[]
session=None
def command(args,good=True):
 p=subprocess.run(args,capture_output=True,text=True,timeout=90)
 if good and p.returncode:raise RuntimeError('SMB lab command failed: '+str(args[:2])+' '+p.stderr[-350:])
 return p
def account(name):
 password=secrets.token_urlsafe(24)
 assert command(['id','-u',name],False).returncode!=0,'Disposable account name unexpectedly exists'
 users.append(name)
 client.request('POST','/api/shares/users',{'username':name,'password':password,'create_private_share':True,'share_names':[],'sync_filebrowser':False})
 auth=fixture/(name+'.auth');auth.write_text('username = '+name+'\npassword = '+password+'\n');auth.chmod(0o600)
 return auth
def smb(name,auth,operation,good=True):
 return command(['smbclient','//127.0.0.1/'+name,'-A',str(auth),'-c',operation],good)
try:
 if not shutil.which('smbclient'):
  command(['apt-get','-o','DPkg::Lock::Timeout=60','install','-y','smbclient'])
 command(['systemctl','start','smbd.service'])
 a='lab'+uuid.uuid4().hex[:9];b='lab'+uuid.uuid4().hex[:9]
 first,second=account(a),account(b)
 content=fixture/'payload.txt';content.write_text('generated SMB integrity fixture')
 smb(a,first,'put '+str(content)+' uploaded.txt')
 copied=fixture/'downloaded.txt';smb(a,first,'get uploaded.txt '+str(copied))
 assert copied.read_bytes()==content.read_bytes()
 assert smb(a,second,'ls',False).returncode!=0
 parent_alias='LabParent'+uuid.uuid4().hex[:8]
 client.request('POST','/api/shares/share',{'name':parent_alias,'path':str(pathlib.Path(cfg.storage.live_path)/'CloudData'),'valid_users':[a,b],'read_only':False,'create_dir':False})
 smb(parent_alias,second,'ls')
 attempted=fixture/'forbidden-private-download.txt'
 assert smb(parent_alias,second,'get '+a+'/uploaded.txt '+str(attempted),False).returncode!=0
 assert not attempted.exists()
 client.request('PUT','/api/shares/users/'+b+'/access',{'share_names':[a,b,parent_alias]},expected=400)
 readonly='LabRO'+uuid.uuid4().hex[:8]
 client.request('POST','/api/shares/share',{'name':readonly,'path':str(pathlib.Path(cfg.storage.live_path)/'CloudData'/a),'valid_users':[a],'read_only':True,'create_dir':False})
 assert smb(readonly,first,'put '+str(content)+' forbidden.txt',False).returncode!=0
 assert not (pathlib.Path(cfg.storage.live_path)/'CloudData'/a/'forbidden.txt').exists()
 # Use a readable shared fixture: denial must come from Samba's ACL, rather
 # than being accidentally supplied by a private directory's POSIX mode.
 closed_share='LabACL'+uuid.uuid4().hex[:8]
 shared_path=pathlib.Path(cfg.storage.live_path)/'CloudData'/closed_share
 client.request('POST','/api/shares/share',{'name':closed_share,'path':str(shared_path),'valid_users':[a],'read_only':True,'create_dir':True})
 shared_path.chmod(0o755)
 shared_payload=shared_path/'retained.txt';shared_payload.write_bytes(content.read_bytes());shared_payload.chmod(0o644)
 smb(closed_share,first,'ls')
 assert smb(closed_share,second,'ls',False).returncode!=0
 selected=[a,parent_alias,readonly]
 client.request('PUT','/api/shares/users/'+a+'/access',{'share_names':selected})
 from app.services.samba_manager import parse_smb_conf,share_available
 assert not share_available(parse_smb_conf()[1][closed_share]['extra_lines'])
 assert smb(closed_share,first,'ls',False).returncode!=0
 assert smb(closed_share,second,'ls',False).returncode!=0
 assert shared_payload.read_bytes()==content.read_bytes()
 client.request('PUT','/api/shares/users/'+a+'/access',{'share_names':selected+[closed_share]})
 assert share_available(parse_smb_conf()[1][closed_share]['extra_lines'])
 smb(closed_share,first,'ls')
 assert smb(closed_share,second,'ls',False).returncode!=0
 record(report,'real_smb_last_allowed_account',{'last_account_acl_closes_direct_share':True,'both_accounts_denied_when_closed':True,'explicit_regrant_reopens_only_for_selected_account':True,'files_retained':True,'other_explicit_parent_alias_access_not_revoked_by_this_share_edit':True})
 record(report,'real_smb_access_and_integrity',{'owner_read_write':True,'other_account_denied':True,'private_file_denied_through_accessible_parent_alias':True,'unusable_private_folder_grant_refused':True,'read_only_upload_denied':True,'payload_sha256':hashlib.sha256(content.read_bytes()).hexdigest()})
 # Independent scheduled mirror configuration; do not change the real lab's
 # application roles or claim another partition of the same disk is a backup.
 scheduled=load_config()
 scheduled.storage.backup_path='/mnt/nas-lab-backup'
 scheduled.storage.backup_filesystem_uuid=filesystem_location(pathlib.Path('/mnt/nas-lab-backup'))['uuid']
 scheduled.storage.backup_filesystem_path='/'
 scheduled.storage.archive_path=''
 scheduled.modules.mirror_backup.enabled=True
 scheduled.modules.mirror_backup.backup_root=str(pathlib.Path('/mnt/nas-lab-backup')/('scheduled-fixture-'+uuid.uuid4().hex[:12]))
 scheduled.modules.mirror_backup.log_file=str(fixture/'scheduled.log')
 scheduled.modules.mirror_backup.sys_configs_keep=1
 # Model an earlier backup created before the system clock was corrected.
 # This synthetic future-dated file must never displace this run's archive.
 snapshot_dir=pathlib.Path(scheduled.modules.mirror_backup.backup_root)/'System_Configs'
 snapshot_dir.mkdir(mode=0o700,parents=True)
 future=snapshot_dir/'system-configs-synthetic-future.tar.gz'
 future.write_bytes(gzip.compress(b'synthetic earlier configuration'))
 os.utime(future,(2_100_000_000,2_100_000_000))
 private_config=fixture/'scheduled.yaml'
 private_config.write_text(yaml.safe_dump(scheduled.model_dump(mode='json')));private_config.chmod(0o600)
 mirror.CONFIG_PATH=str(private_config)
 assert mirror.main()==0
 from app.services.mirror_status import verified_snapshot
 generation,snapshots=verified_snapshot(pathlib.Path(scheduled.modules.mirror_backup.backup_root),False)
 manifest=json.loads((pathlib.Path(scheduled.modules.mirror_backup.backup_root)/'NAS-MIRROR.json').read_bytes())
 assert manifest['format']==2 and manifest['run_id'] in snapshots['System_Configs'].name
 assert snapshots['System_Configs'].exists() and not future.exists()
 target=pathlib.Path(scheduled.modules.mirror_backup.backup_root)/'CloudData_Mirror/CloudData'/a/'uploaded.txt'
 assert target.read_bytes()==content.read_bytes()
 assert subprocess.run(['systemctl','is-active','--quiet','smbd.service']).returncode==0
 assert hashlib.sha256(sample.read_bytes()).hexdigest()==sample_hash
 record(report,'real_scheduled_mirror_with_smb_pause',{'completed':True,'checksum_verified':True,'independent_virtual_disks':True,'samba_resumed':True,'current_run_artifact_bound':True,'future_dated_history_cannot_evict_current_at_keep_one':True,'generation_token':generation,'original_sha256':sample_hash,'backup_root':scheduled.modules.mirror_backup.backup_root,'source_script_sha256':hashlib.sha256(pathlib.Path('/home/ubuntu/nas-source/scripts/backup_mirror.py').read_bytes()).hexdigest()})
 session_log=(fixture/'session.log').open('wb')
 session=subprocess.Popen(['smbclient','//127.0.0.1/'+a,'-A',str(first)],stdin=subprocess.PIPE,stdout=session_log,stderr=subprocess.STDOUT,text=True)
 established=fixture/'existing-session.txt'
 session.stdin.write('get uploaded.txt '+str(established)+'\n');session.stdin.flush()
 deadline=time.monotonic()+20
 while not established.exists() and time.monotonic()<deadline and session.poll() is None:time.sleep(.1)
 assert established.exists() and established.read_bytes()==content.read_bytes() and session.poll() is None,'Persistent SMB session was not established'
 client.request('DELETE','/api/shares/users/'+a+'?remove_filebrowser=false')
 revoked=fixture/'after-revocation.txt'
 try:
  session.stdin.write('get uploaded.txt '+str(revoked)+'\nquit\n');session.stdin.flush()
 except BrokenPipeError:pass
 session.wait(timeout=20);session_log.close()
 assert not revoked.exists(),'Previously authenticated session retained file access'
 assert smb(a,first,'ls',False).returncode!=0
 record(report,'real_smb_account_revocation',{'new_session_rejected':True,'previously_authenticated_session_loses_file_access':True,'private_files_retained':(pathlib.Path(cfg.storage.live_path)/'CloudData'/a/'uploaded.txt').exists(),'independent_web_revocation_not_claimed':True})
finally:
 if session is not None and session.poll() is None:
  session.kill();session.wait(timeout=10)
 # Exact fixture cleanup, never recursive deletion of a NAS pool or user data.
 command(['systemctl','stop','smbd.service'],False)
 replace_bytes(pathlib.Path('/etc/selfhost-nas/config.yaml'),before_config)
 replace_bytes(pathlib.Path('/etc/samba/smb.conf'),before_smb,0o644)
 for name in users:
  command(['smbpasswd','-x',name],False)
  uid=command(['id','-u',name],False)
  if uid.returncode==0 and int(uid.stdout)>=1000 and name.startswith('lab'):
   command(['userdel',name],False)
 if initial_active:resume_samba(cfg)
 assert hashlib.sha256(sample.read_bytes()).hexdigest()==sample_hash
'''

if __name__=='__main__':
    lab.mark_guest()
    lab.upload_source()
    lab.ssh(lab.state(),'sudo /opt/selfhost-nas/.venv/bin/python -c '+shlex.quote(PROGRAM),timeout=1800,capture=False)
