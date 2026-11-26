#!/usr/bin/env python3
"""Actual Hub FileBrowser deployment/account/quiescence in the owned Ubuntu VM."""
import shlex
import vm_lab as lab

PROGRAM=r'''
import hashlib,json,os,pathlib,secrets,socket,sqlite3,subprocess,sys,time,urllib.request,urllib.parse,uuid,fcntl
from contextlib import contextmanager
sys.path.insert(0,'/home/ubuntu/nas-source/scripts')
from lab_guest_checks import require_disposable_vm,ROOT,REPORT,record
require_disposable_vm()
sys.path.insert(0,'/home/ubuntu/nas-source/backend')
from app.config import load_config,save_config,HubConfig
from app.operations import Operation,_ACTIVE
from app.services import stack_orchestrator as stacks
from app.services.protected_storage import filesystem_location
from app.services.filebrowser_sync import sync_filebrowser_user
from app.services.filebrowser_profile import FILEBROWSER_IMAGE,data_directory
from app.services.backup_quiescence import quiet_writers
global_gate=open('/var/lib/selfhost-nas/operation.lock','a')
fcntl.flock(global_gate.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
original_config=pathlib.Path('/etc/selfhost-nas/config.yaml').read_bytes()
original_hash=hashlib.sha256(pathlib.Path('/home/ubuntu/previous-personal-files/personal-photo.txt').read_bytes()).hexdigest()
cfg=load_config();owner=uuid.uuid4().hex
root=ROOT/('filebrowser-'+owner[:10]);root.mkdir(mode=0o700)
live=pathlib.Path(cfg.storage.live_path).parent/('FileBrowser-Drill-'+owner[:10]);live.mkdir(mode=0o700)
identity=filesystem_location(live)
cfg.storage.live_path=str(live);cfg.storage.live_filesystem_uuid=identity['uuid'];cfg.storage.live_filesystem_path=identity['path']
cfg.storage.pc_data_path=cfg.storage.pc_data_filesystem_uuid=cfg.storage.pc_data_filesystem_path=''
cfg.storage.backup_path=cfg.storage.backup_filesystem_uuid=cfg.storage.backup_filesystem_path=cfg.storage.archive_path=''
cfg.storage.custom_watch_dirs=[]
cfg.modules.immich.enabled=cfg.modules.samba.enabled=cfg.modules.mirror_backup.enabled=False
cfg.modules.filebrowser.enabled=True;cfg.modules.filebrowser.container='nas-lab-filebrowser-'+owner[:10]
cfg.modules.filebrowser.managed_by_hub=False
with socket.socket() as sock:sock.bind(('127.0.0.1',0));cfg.modules.filebrowser.backend_port=sock.getsockname()[1]
os.environ['SELFHOST_NAS_CONFIG']=str(root/'config.yaml');os.environ['SELFHOST_NAS_STACKS_DIR']=str(root/'stacks')
os.environ['SELFHOST_NAS_STATE_DIR']=str(root/'state')
cfg=HubConfig.model_validate(cfg.model_dump(mode='json'));save_config(cfg)
container=None;foreign=None
@contextmanager
def operation(kind):
 op=Operation(kind);token=_ACTIVE.set(op)
 try:
  yield
 except Exception as error:
  op.finish(error=str(error));raise
 else:op.finish()
 finally:_ACTIVE.reset(token)
def docker(*args,good=True):
 p=subprocess.run(['docker',*args],capture_output=True,text=True,timeout=120)
 if good and p.returncode:raise RuntimeError('Owned FileBrowser command failed: '+str(args[:2]))
 return p
def running(name):return json.loads(docker('inspect',name).stdout)[0]['State']['Running']
def api(path,method='GET',headers=None):
 request=urllib.request.Request('http://127.0.0.1:'+str(cfg.modules.filebrowser.backend_port)+'/files'+path,method=method,headers=headers or {})
 with urllib.request.urlopen(request,timeout=15) as response:return response.read()
def ready():
 for _ in range(60):
  try:api('/health');return
  except OSError:time.sleep(.5)
 raise RuntimeError('Owned FileBrowser health did not become available')
try:
 with operation('deployment'):
  stacks._reconcile_worker(cfg,False)
  assert not stacks.get_deploy_status()['error'],stacks.get_deploy_status()['error']
  container=json.loads(docker('inspect',cfg.modules.filebrowser.container).stdout)[0]['Id']
 ready()
 password=secrets.token_urlsafe(28)
 username=next(user.username for user in cfg.auth.admins if user.role=='owner')
 with operation('shares'):
  ok,message=sync_filebrowser_user(cfg,username,password,confirmed_reset_2fa=True)
  assert ok,message
 ready()
 token=api('/api/auth/login?username='+urllib.parse.quote(username),method='POST',headers={'X-Password':urllib.parse.quote(password,safe='')}).decode().strip().strip('"')
 assert len(token)>40
 docker('exec','--user','1000:1000',container,'sh','-c','printf "synthetic application write" > /srv/runtime-written.txt')
 assert b'runtime-written.txt' in api('/api/resources?source=CloudData&path=/',headers={'Authorization':'Bearer '+token})
 with operation('backup'):
  with quiet_writers(cfg,[live/'CloudData',data_directory(cfg)],root/'snapshot'):
   assert not running(container)
   with sqlite3.connect('file:'+str(data_directory(cfg)/'database.sqlite')+'?mode=ro',uri=True) as db:
    assert db.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
 assert running(container);ready()
 # An unmanaged writer sharing the same source must be refused before the
 # managed application (or that foreign writer) is stopped.
 foreign='nas-lab-foreign-'+owner[:10]
 docker('run','-d','--name',foreign,'--label','selfhost-nas.lab='+owner,'--network','none','--mount','type=bind,source='+str(live/'CloudData')+',target=/probe','node:22-bookworm-slim','node','-e','setInterval(()=>{},1000)')
 try:
  with operation('backup'):
   with quiet_writers(cfg,[live/'CloudData'],root/'snapshot'):
    raise AssertionError('An unmanaged writer was accepted')
 except RuntimeError as error:
  assert 'unverified' in str(error),str(error)
 assert running(container) and running(foreign)
 report=json.loads(REPORT.read_text())
 record(report,'real_hub_filebrowser_runtime_and_backup_boundary',{'image':FILEBROWSER_IMAGE,'fresh_namespace':str(live),'hub_deployment':True,'offline_owner_recovery_with_explicit_2fa_reset':True,'owner_login':True,'uid_1000_can_write_fresh_shared_folder':True,'api_lists_runtime_file':True,'clean_stop_sqlite_integrity':True,'writer_resumed':True,'foreign_writer_refused_without_stopping_it':True,'main_configuration_unchanged':pathlib.Path('/etc/selfhost-nas/config.yaml').read_bytes()==original_config,'original_sha256':original_hash})
finally:
 if foreign is not None:
  result=docker('inspect',foreign,good=False)
  if result.returncode==0:
   row=json.loads(result.stdout)[0];assert row['Config']['Labels'].get('selfhost-nas.lab')==owner
   docker('rm','-f',row['Id'])
 if container is None:
  result=docker('inspect',cfg.modules.filebrowser.container,good=False)
  if result.returncode==0:container=json.loads(result.stdout)[0]['Id']
 if container is not None:
  row=json.loads(docker('inspect',container).stdout)[0]
  assert row['Config']['Image']==FILEBROWSER_IMAGE and row['Config']['Labels']['com.docker.compose.project.working_dir']==str(root/'stacks/filebrowser')
  docker('rm','-f',container)
 assert pathlib.Path('/etc/selfhost-nas/config.yaml').read_bytes()==original_config
 assert hashlib.sha256(pathlib.Path('/home/ubuntu/previous-personal-files/personal-photo.txt').read_bytes()).hexdigest()==original_hash
 global_gate.close()
'''

if __name__=='__main__':
    lab.mark_guest();lab.upload_source()
    lab.ssh(lab.state(),'sudo /opt/selfhost-nas/.venv/bin/python -c '+shlex.quote(PROGRAM),timeout=1800,capture=False)
