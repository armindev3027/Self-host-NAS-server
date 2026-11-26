#!/usr/bin/env python3
"""Portable credential proof using encrypted recovery and an isolated Samba.

Only owned VMs are eligible. Target identities are new locked test accounts;
the main target passdb/configuration and existing users are never replaced.
The isolated activation is test code, not a production recovery endpoint.
"""
import datetime
import hashlib
import json
from pathlib import Path
import shlex
import shutil
import uuid
import vm_lab as lab
from lab_concurrent_smb import target_controller,ssh_bytes

SOURCE=r'''
import hashlib,json,os,pathlib,secrets,subprocess,sys,tarfile,uuid
sys.path.insert(0,'/home/ubuntu/nas-source/scripts')
from lab_guest_checks import require_disposable_vm,Client,ROOT
require_disposable_vm()
sys.path.insert(0,'/home/ubuntu/nas-source/backend')
from app.config import load_config
from app.operations import Operation,_ACTIVE
from app.services import encrypted_backup as encrypted,samba_identity as identities
from app.services.atomic_file import replace_bytes
from app.services.samba_runtime import resume_samba
c=Client();c.authenticate();cfg=load_config()
before_cfg=pathlib.Path('/etc/selfhost-nas/config.yaml').read_bytes();before_smb=pathlib.Path('/etc/samba/smb.conf').read_bytes()
active=subprocess.run(['systemctl','is-active','--quiet','smbd.service']).returncode==0
owner=uuid.uuid4().hex;fixture=ROOT/('identity-source-'+owner);fixture.mkdir(mode=0o700)
accounts=[];files={};sample=pathlib.Path('/home/ubuntu/previous-personal-files/personal-photo.txt')
original=hashlib.sha256(sample.read_bytes()).hexdigest()
def command(argv,good=True):
 p=subprocess.run(argv,capture_output=True,text=True,timeout=60)
 if good and p.returncode:raise RuntimeError('Owned identity-source command failed: '+str(argv[:2]))
 return p
def operation(kind,function):
 op=Operation(kind);token=_ACTIVE.set(op)
 try:
  result=function();op.finish(result={'verified':bool(result.get('verified'))});return result
 except Exception as error:op.finish(error=str(error));raise
 finally:_ACTIVE.reset(token)
try:
 command(['systemctl','start','smbd.service'])
 for index in range(3):
  name='rec'+owner[:8]+str(index);password=secrets.token_urlsafe(28)
  assert command(['id','-u',name],False).returncode!=0
  accounts.append({'name':name,'password':password})
  c.request('POST','/api/shares/users',{'username':name,'password':password,'create_private_share':True,'share_names':[],'sync_filebrowser':False})
  auth=fixture/(name+'.auth');auth.write_text('username = '+name+'\npassword = '+password+'\n');auth.chmod(0o600)
  data=secrets.token_bytes(128*1024);payload=fixture/(name+'.bin');payload.write_bytes(data)
  command(['smbclient','//127.0.0.1/'+name,'-A',str(auth),'-c','put '+str(payload)+' document.bin'])
  files[name]=hashlib.sha256(data).hexdigest()
 c.request('POST','/api/services/unit/smbd.service/stop',{})
 cfg=load_config();parent='/mnt/nas-lab-backup';assert pathlib.Path(parent).is_mount()
 password=secrets.token_urlsafe(32)
 plan=encrypted.preview_encrypted(cfg,parent,'Identity-Backup-'+owner)
 assert plan['lan_accounts_included']==3
 exported=operation('external_backup',lambda:encrypted.create_encrypted(cfg,parent,'Identity-Backup-'+owner,plan['version'],password))
 bundle=pathlib.Path(exported['destination'])
 snapshot_hashes=[account['nt_hash'].encode() for account in plan['_samba_snapshot']['accounts']]
 for file in bundle.rglob('*'):
  if file.is_file():
   raw=file.read_bytes();assert all(secret not in raw for secret in snapshot_hashes)
 restore=encrypted.preview_encrypted_restore(cfg,str(bundle),parent,'Identity-Recovered-'+owner,password)
 recovered=operation('external_restore',lambda:encrypted.restore_encrypted(cfg,str(bundle),parent,'Identity-Recovered-'+owner,restore['version'],password))
 root=pathlib.Path(recovered['destination']);snapshot=identities.staged_snapshot(root)
 assert len(snapshot['accounts'])==3
 for account in accounts:
  share=snapshot['shares'][account['name']]
  file=root/'contents'/share['path'].lstrip('/')/'document.bin'
  assert hashlib.sha256(file.read_bytes()).hexdigest()==files[account['name']]
 archive=fixture/'verified-staging.tar.gz'
 assert sum(p.stat().st_size for p in root.rglob('*') if p.is_file())<128*1024**2
 with tarfile.open(archive,'x:gz') as output:
  for path in root.iterdir():output.add(path,arcname=path.name)
 archive.chmod(0o600)
 proof={'run_id':owner,'archive':str(archive),'archive_sha256':hashlib.sha256(archive.read_bytes()).hexdigest(),'archive_bytes':archive.stat().st_size,'accounts':accounts,'files':files,'source_uid':{a['name']:a['uid'] for a in snapshot['accounts']},'encrypted_snapshot_verified':True,'plaintext_nt_hashes_absent_from_repository':True,'original_sample_sha256':original}
 private=fixture/'private-proof.json';private.write_text(json.dumps(proof));private.chmod(0o600)
 print(json.dumps({'private_proof':str(private)}))
finally:
 command(['systemctl','stop','smbd.service'],False)
 replace_bytes(pathlib.Path('/etc/selfhost-nas/config.yaml'),before_cfg)
 replace_bytes(pathlib.Path('/etc/samba/smb.conf'),before_smb,0o644)
 for account in accounts:command(['smbpasswd','-x',account['name']],False)
 if active:resume_samba(cfg)
 assert pathlib.Path('/etc/selfhost-nas/config.yaml').read_bytes()==before_cfg
 assert hashlib.sha256(sample.read_bytes()).hexdigest()==original
'''

TARGET=r'''
import fcntl,hashlib,io,json,os,pathlib,pwd,shutil,socket,subprocess,sys,tarfile,time
sys.path.insert(0,'/home/ubuntu/nas-source/scripts')
from lab_guest_checks import require_disposable_vm
require_disposable_vm()
sys.path.insert(0,'/home/ubuntu/nas-source/backend')
from app.services import samba_identity as identities
input_data=json.loads(sys.stdin.buffer.read())
owner=input_data['run_id'];assert len(owner)==32 and all(c in '0123456789abcdef' for c in owner)
import base64
raw=base64.b64decode(input_data['archive'],validate=True)
assert len(raw)<=128*1024**2 and hashlib.sha256(raw).hexdigest()==input_data['archive_sha256']
root=pathlib.Path('/var/lib/nas-lab-tests')/('identity-target-'+owner);root.mkdir(mode=0o700)
stage=root/'Recovered';stage.mkdir(mode=0o700)
with tarfile.open(fileobj=io.BytesIO(raw),mode='r:gz') as archive:
 members=archive.getmembers();assert sum(m.size for m in members)<128*1024**2
 for member in members:
  relative=pathlib.PurePosixPath(member.name)
  assert relative.parts and not relative.is_absolute() and '..' not in relative.parts
  assert member.isdir() or member.isreg()
  file=stage.joinpath(*relative.parts)
  if member.isdir():file.mkdir(parents=True,mode=0o700,exist_ok=True);continue
  file.parent.mkdir(parents=True,mode=0o700,exist_ok=True)
  with archive.extractfile(member) as source,file.open('xb') as out:
   shutil.copyfileobj(source,out);out.flush();os.fsync(out.fileno())
  file.chmod(0o600)
snapshot=identities.staged_snapshot(stage)
plan=identities.preview(snapshot);assert plan['eligible'] and not plan['activation_performed']
assert not identities.preview(snapshot,{snapshot['accounts'][0]['name']:'ubuntu'})['eligible']
def command(argv,good=True):
 p=subprocess.run(argv,capture_output=True,text=True,timeout=60)
 if good and p.returncode:raise RuntimeError('Owned target command failed: '+str(argv[:2]))
 return p
assert shutil.which('smbclient'),'Install the test SMB client before this fixture'
gate=open('/var/lib/selfhost-nas/operation.lock','a');fcntl.flock(gate.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
config_before=pathlib.Path('/etc/samba/smb.conf').read_bytes()
passdb_before=hashlib.sha256(command(['pdbedit','-L','-w']).stdout.encode()).hexdigest()
admin_before=pwd.getpwnam('ubuntu')
with socket.socket() as probe:probe.bind(('127.0.0.1',1445))
live=pathlib.Path('/srv')/('nas-lab-identity-'+owner);live.mkdir(mode=0o711)
data=live/'data';data.mkdir(mode=0o755)
private=live/'private';private.mkdir(mode=0o700)
for directory in ('lock','state','cache','pid','rpc'):(private/directory).mkdir(mode=0o700)
created=[];daemon=None;log=None
try:
 for account in snapshot['accounts']:
  name=account['name']
  command(['useradd','-M','-U','-s','/usr/sbin/nologin',name]);created.append(name)
  command(['passwd','-l',name])
  current=pwd.getpwnam(name)
  assert current.pw_uid>=1000 and current.pw_shell=='/usr/sbin/nologin'
  assert set(os.getgrouplist(name,current.pw_gid))=={current.pw_gid},'Source privileged groups were unexpectedly granted'
  target=data/name;target.mkdir(mode=0o700);os.chown(target,current.pw_uid,current.pw_gid)
  source=stage/'contents'/snapshot['shares'][name]['path'].lstrip('/')/'document.bin'
  assert hashlib.sha256(source.read_bytes()).hexdigest()==input_data['files'][name]
  shutil.copyfile(source,target/'document.bin');os.chmod(target/'document.bin',0o600);os.chown(target/'document.bin',current.pw_uid,current.pw_gid)
 config=private/'smb.conf'
 lines=['[global]','security = user','server role = standalone server','workgroup = WORKGROUP','netbios name = R'+owner[:10],
  'server min protocol = SMB2','interfaces = 127.0.0.1','bind interfaces only = yes','smb ports = 1445','disable netbios = yes','map to guest = Never','load printers = no',
  'passdb backend = tdbsam:'+str(private/'passdb.tdb'),'private dir = '+str(private),'lock directory = '+str(private/'lock'),'state directory = '+str(private/'state'),
  'cache directory = '+str(private/'cache'),'pid directory = '+str(private/'pid'),'ncalrpc dir = '+str(private/'rpc'),'log file = '+str(private/'server.log')]
 for name in created:lines.extend(['['+name+']','path = '+str(data/name),'valid users = '+name,'read only = no','guest ok = no'])
 lines.extend(['[PrivateParent]','path = '+str(data),'valid users = '+','.join(created),'read only = no','guest ok = no'])
 config.write_text('\n'.join(lines)+'\n');config.chmod(0o600)
 command(['testparm','-s',str(config)])
 portable=private/'import.smbpasswd'
 portable.write_text('\n'.join(':'.join([a['name'],str(pwd.getpwnam(a['name']).pw_uid),'X'*32,a['nt_hash'],a['flags'],a['last_change'],'']) for a in snapshot['accounts'])+'\n');portable.chmod(0o600)
 command(['pdbedit','-s',str(config),'-i','smbpasswd:'+str(portable)]);portable.unlink()
 log=(private/'process.log').open('wb')
 daemon=subprocess.Popen(['smbd','--foreground','--no-process-group','--debug-stdout','--configfile='+str(config)],stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
 deadline=time.monotonic()+30
 while True:
  try:
   with socket.create_connection(('127.0.0.1',1445),timeout=.5):break
  except OSError:
   if daemon.poll() is not None or time.monotonic()>deadline:raise RuntimeError('Isolated recovered Samba failed to listen')
   time.sleep(.2)
 for index,account in enumerate(input_data['accounts']):
  name=account['name'];auth=private/(name+'.auth')
  auth.write_text('username = '+name+'\npassword = '+account['password']+'\n');auth.chmod(0o600)
  result=private/(name+'.download')
  command(['smbclient','//127.0.0.1/'+name,'-p','1445','-A',str(auth),'-c','get document.bin '+str(result)])
  assert hashlib.sha256(result.read_bytes()).hexdigest()==input_data['files'][name]
  parent_copy=private/(name+'.parent-download')
  command(['smbclient','//127.0.0.1/PrivateParent','-p','1445','-A',str(auth),'-c','get '+name+'/document.bin '+str(parent_copy)])
  assert hashlib.sha256(parent_copy.read_bytes()).hexdigest()==input_data['files'][name]
  other=input_data['accounts'][(index+1)%3]['name']
  forbidden=private/(name+'.forbidden')
  assert command(['smbclient','//127.0.0.1/PrivateParent','-p','1445','-A',str(auth),'-c','get '+other+'/document.bin '+str(forbidden)],False).returncode!=0
  assert not forbidden.exists()
 assert not identities.preview(snapshot)['eligible'],'Duplicate target identities were not refused'
 assert pwd.getpwnam('ubuntu')==admin_before
 assert pathlib.Path('/etc/samba/smb.conf').read_bytes()==config_before
 assert hashlib.sha256(command(['pdbedit','-L','-w']).stdout.encode()).hexdigest()==passdb_before
 print(json.dumps({'passed':True,'recovered_password_accounts':len(created),'same_password_login_and_content_verified':True,'parent_alias_own_read_and_other_private_denial':True,'existing_name_conflict_refused':True,'repeat_recovery_conflict_refused':True,'new_uid_mapping':{name:{'source':input_data['source_uid'][name],'target':pwd.getpwnam(name).pw_uid} for name in created},'source_sudo_docker_groups_not_granted':True,'unix_console_accounts_locked_nologin':True,'main_smb_configuration_and_passdb_unchanged':True,'isolated_loopback_port':1445,'limits':['Isolated test activation, not a production automatic host-recovery workflow','Three password-protected standalone Samba accounts; domain and guest accounts are not covered']}))
finally:
 if daemon is not None and daemon.poll() is None:
  daemon.terminate()
  try:daemon.wait(timeout=15)
  except subprocess.TimeoutExpired:daemon.kill();daemon.wait(timeout=10)
 if log is not None:log.close()
 gate.close()
'''


def main():
    if shutil.disk_usage(lab.REPO).free<6*1024**3:raise RuntimeError('Keep at least 6 GiB host headroom for this bounded test')
    source=lab.state();target=target_controller();destination=target.state()
    lab.mark_guest();lab.upload_source();target.mark_guest();target.upload_source()
    assert source['uuid']!=destination['uuid']
    result=json.loads(lab.ssh(source,'sudo /opt/selfhost-nas/.venv/bin/python -c '+shlex.quote(SOURCE),timeout=900).stdout)
    proof=json.loads(lab.ssh(source,'sudo cat '+shlex.quote(result['private_proof'])).stdout)
    raw=ssh_bytes(lab,source,'sudo cat '+shlex.quote(proof['archive']))
    assert hashlib.sha256(raw).hexdigest()==proof['archive_sha256']
    import base64
    payload={**proof,'archive':base64.b64encode(raw).decode()}
    recovered=json.loads(ssh_bytes(target,destination,'sudo /opt/selfhost-nas/.venv/bin/python -c '+shlex.quote(TARGET),json.dumps(payload).encode()))
    public={'passed':True,'recorded_at_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'production_nas_contacted':False,'source_and_target_different_vms':True,'accounts':len(proof['accounts']),'encrypted_snapshot_verified':True,'plaintext_nt_hashes_absent_from_repository':True,'verified_staging_and_read_only_recovery_plan':True,'target':recovered,'source_sha256':{name:hashlib.sha256((lab.REPO/name).read_bytes()).hexdigest() for name in ('backend/app/services/samba_identity.py','backend/app/services/encrypted_backup.py','scripts/samba_recovery.py')},'limits':['The CLI currently previews only; activation here is tightly owned test code','Complete host activation, broader share policies and arbitrary Unix identity migration remain separate gates']}
    (lab.REPO/'docs/validation/samba-identity-recovery.json').write_text(json.dumps(public,indent=2)+'\n',encoding='utf-8')
    print('PASS: encrypted LAN credentials recovered on second VM; same passwords, fresh UID mapping and private access verified')


if __name__=='__main__':main()
