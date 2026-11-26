#!/usr/bin/env python3
"""Owned native credential preparation and isolated same-password SMB proof."""
import argparse
import datetime
import hashlib
import json
import shlex
import shutil
import vm_lab
from lab_concurrent_smb import target_controller

PROGRAM=r'''
import hashlib,json,os,pathlib,pwd,shutil,signal,socket,subprocess,sys,time,uuid
sys.path.insert(0,'/home/ubuntu/nas-source/scripts')
from lab_guest_checks import require_disposable_vm
require_disposable_vm()
sys.path.insert(0,'/home/ubuntu/nas-source/backend')
from app.config import load_config
from app.services import recovery_accounts as accounts,recovery_ownership as ownership,recovery_credentials as credentials,samba_identity as identities
from app.services.samba_runtime import resume_samba
from app.operations import Operation,RecoveryRequired,operation_history
cfg=load_config();assert pathlib.Path(cfg.storage.live_path).is_dir()
owner=uuid.uuid4().hex;fixture=pathlib.Path(cfg.storage.live_path)/('Credentials-Test-'+owner);fixture.mkdir(mode=0o700)
original_candidates=list(pathlib.Path('/var/lib/nas-lab-tests').glob('identity-target-*/Recovered'))
if not original_candidates:original_candidates=list(pathlib.Path('/mnt/nas-lab-backup').glob('Identity-Recovered-*'))
original=max(original_candidates,key=lambda p:p.stat().st_mtime)
stage=fixture/'Recovered';shutil.copytree(original,stage);doc=identities.staged_snapshot(stage)
mapping={a['name']:'cred'+owner[:8]+str(i) for i,a in enumerate(doc['accounts'])};assert len(mapping)==3
os.environ['SELFHOST_NAS_STATE_DIR']=str(fixture/'state')
def command(argv,good=True):
 p=subprocess.run(argv,capture_output=True,text=True,timeout=90)
 if good and p.returncode:raise RuntimeError('Owned credential proof command failed: '+str(argv[:2]))
 return p
config=pathlib.Path('/etc/selfhost-nas/config.yaml').read_bytes();smb=pathlib.Path('/etc/samba/smb.conf').read_bytes();admin=pwd.getpwnam('ubuntu')
passdb=hashlib.sha256(command(['pdbedit','-L','-w']).stdout.encode()).hexdigest()
active=command(['systemctl','is-active','--quiet','smbd.service'],False).returncode==0
daemon=None;log=None;probe=None;mounted=False;workspace=None
try:
 command(['systemctl','stop','smbd.service'])
 account_plan=accounts.preview(cfg,str(stage),mapping)
 created=accounts.create(cfg,str(stage),mapping,account_plan['version'])
 account_job=created['journal_path']
 data_plan=ownership.preview(cfg,str(stage),str(fixture),'Prepared',mapping)
 prepared=ownership.prepare(cfg,str(stage),str(fixture),'Prepared',mapping,data_plan['version']);workspace=pathlib.Path(prepared['workspace'])
 cli=['/opt/selfhost-nas/.venv/bin/python','/home/ubuntu/nas-source/scripts/recovery_credentials.py',str(stage),account_job,'credentials']
 preview=command(cli);plan=json.loads(preview.stdout);assert not pathlib.Path(plan['bundle']).exists()
 result=json.loads(command([*cli,'--prepare','--version',plan['version']]).stdout)
 assert result['credentials_prepared'] and not result['access_enabled'] and not result['main_passdb_modified']
 assert json.loads(command([*cli,'--verify']).stdout)['credentials_verified']
 assert command([*cli,'--prepare','--version',plan['version']],False).returncode!=0
 bundle=pathlib.Path(result['bundle']);assert not list(bundle.rglob('*.smbpasswd'))
 # Authenticate only against a disposable clone; logon/password-failure counters
 # must never alter the sealed original bundle's manifest.
 clone=fixture/'Server-Clone';shutil.copytree(bundle,clone)
 test_config=clone/'smb.conf'
 text=test_config.read_text().replace(str(bundle),str(clone))
 # AF_UNIX socket paths are short even when the data fixture lives on a deep
 # mount path. These are test-server runtime dirs, not a product config switch.
 runtime=pathlib.Path('/run')/('nas-cred-'+owner[:12]);runtime.mkdir(mode=0o700)
 for key,child in [('lock directory','lock'),('pid directory','pid'),('ncalrpc dir','rpc')]:
  directory=runtime/child;directory.mkdir(mode=0o700)
  text=text.replace(key+' = '+str(clone/child),key+' = '+str(directory))
 probe=pathlib.Path('/srv')/('nas-credential-probe-'+owner);probe.mkdir(mode=0o711)
 command(['mount','--bind',str(workspace),str(probe)]);mounted=True
 workspace.chmod(0o711);(workspace/'data').chmod(0o711)
 for source,target in mapping.items():
  text+='\n['+target+']\npath = '+str(probe/'data'/source)+'\nvalid users = '+target+'\nread only = no\nguest ok = no\n'
 text+='\n[ParentProbe]\npath = '+str(probe/'data')+'\nvalid users = '+','.join(mapping.values())+'\nread only = no\nguest ok = no\n'
 test_config.write_text(text);test_config.chmod(0o600);command(['testparm','-s',str(test_config)])
 with socket.socket() as sock:sock.bind(('127.0.0.1',1445))
 log=(fixture/'smbd-test.log').open('wb')
 daemon=subprocess.Popen(['smbd','--foreground','--no-process-group','--debug-stdout','--configfile='+str(test_config)],stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
 deadline=time.monotonic()+30
 while True:
  try:
   with socket.create_connection(('127.0.0.1',1445),timeout=.5):break
  except OSError:
   if daemon.poll() is not None or time.monotonic()>deadline:raise RuntimeError('Isolated credential clone did not listen')
   time.sleep(.2)
 target_stage=original.parent.name.startswith('identity-target-')
 old_run=original.parent.name.removeprefix('identity-target-') if target_stage else original.name.removeprefix('Identity-Recovered-')
 sources=list(mapping)
 for index,source in enumerate(sources):
  target=mapping[source]
  old_auth=(pathlib.Path('/srv')/('nas-lab-identity-'+old_run)/'private'/(source+'.auth')) if target_stage else (pathlib.Path('/var/lib/nas-lab-tests')/('identity-source-'+old_run)/(source+'.auth'))
  values=dict(line.split('=',1) for line in identities._private_bytes(old_auth,4096).decode().splitlines() if '=' in line)
  password=next(value.strip() for key,value in values.items() if key.strip()=='password')
  auth=fixture/(target+'.auth');auth.write_text('username = '+target+'\npassword = '+password+'\n');auth.chmod(0o600)
  output=fixture/(target+'.download')
  command(['smbclient','//127.0.0.1/'+target,'-p','1445','-A',str(auth),'-c','get document.bin '+str(output)])
  expected=hashlib.sha256((stage/'contents'/doc['shares'][source]['path'].lstrip('/')/'document.bin').read_bytes()).hexdigest()
  assert hashlib.sha256(output.read_bytes()).hexdigest()==expected
  other=sources[(index+1)%len(sources)];forbidden=fixture/(target+'.forbidden')
  denied=command(['smbclient','//127.0.0.1/ParentProbe','-p','1445','-A',str(auth),'-c','get '+other+'/document.bin '+str(forbidden)],False)
  assert denied.returncode!=0 and not forbidden.exists()
  own=fixture/(target+'.own-parent')
  command(['smbclient','//127.0.0.1/ParentProbe','-p','1445','-A',str(auth),'-c','get '+source+'/document.bin '+str(own)])
  assert hashlib.sha256(own.read_bytes()).hexdigest()==expected
 bad_auth=fixture/'wrong-password.auth'
 bad_auth.write_text('username = '+next(iter(mapping.values()))+'\npassword = Definitely-Wrong-Synthetic-Passphrase\n');bad_auth.chmod(0o600)
 assert command(['smbclient','//127.0.0.1/'+next(iter(mapping.values())),'-p','1445','-A',str(bad_auth),'-c','ls'],False).returncode!=0
 daemon.terminate();daemon.wait(timeout=15);daemon=None;log.close();log=None
 (workspace/'data').chmod(0o700);workspace.chmod(0o700);command(['umount',str(probe)]);mounted=False
 assert credentials.verify(cfg,str(stage),account_job,'credentials')['credentials_verified']
 child=r"""
import os,signal,sys
sys.path.insert(0,'/home/ubuntu/nas-source/backend')
from app.config import load_config
from app.services import recovery_credentials as h
cfg=load_config();root,job=sys.argv[1:3];plan=h.preview(cfg,root,job,'interrupted')
real=h._import_records
def killed(*args,**kwargs):
 real(*args,**kwargs)
 os.kill(os.getpid(),signal.SIGKILL)
h._import_records=killed
h.prepare(cfg,root,job,'interrupted',plan['version'])
"""
 killed=subprocess.run([cli[0],'-c',child,str(stage),account_job],capture_output=True,timeout=180)
 assert killed.returncode==-signal.SIGKILL
 interrupted=credentials.state_dir()/'recovery-credentials/interrupted'
 assert interrupted.stat().st_mode&0o777==0o700 and not (interrupted/credentials.READY).exists()
 try:Operation('storage')
 except RecoveryRequired:pass
 else:raise AssertionError('Interrupted credential work did not require review')
 assert any(row['status']=='interrupted' and row['needs_review'] for row in operation_history()['items'])
 assert credentials.verify(cfg,str(stage),account_job,'credentials')['credentials_verified']
 assert hashlib.sha256(command(['pdbedit','-L','-w']).stdout.encode()).hexdigest()==passdb
 assert pwd.getpwnam('ubuntu')==admin
 assert pathlib.Path('/etc/selfhost-nas/config.yaml').read_bytes()==config and pathlib.Path('/etc/samba/smb.conf').read_bytes()==smb
 print(json.dumps({'passed':True,'actual_encrypted_staging':True,'new_locked_accounts':len(mapping),'source_account_job_provenance_verified':True,
  'sealed_memfd_import_no_portable_disk_file':True,'same_password_authentication_on_disposable_clone':True,'wrong_password_rejected_on_clone':True,'own_file_hashes_and_parent_alias_isolation':True,
  'original_bundle_stays_verified_after_clone_logons':True,'existing_bundle_refused':True,'sigkill_after_private_passdb_import':True,
  'partial_bundle_private_without_ready_marker':True,'subsequent_mutations_require_review':True,'main_configuration_credentials_and_admin_unchanged':True,
  'private_bundle':str(bundle),'account_journal':account_job,'staging_directory':str(stage),'access_enabled':False,
  'test_runtime_socket_paths_kept_short':True,
  'limits':['Network authentication was test-only on loopback 1445 using a clone and short runtime paths; production code starts no daemon','No main passdb/share/config publication or application activation','SIGKILL is not a physical or VM power cut; OS disk/swap are not encrypted by this feature']}))
finally:
 if daemon is not None and daemon.poll() is None:
  daemon.terminate()
  try:daemon.wait(timeout=15)
  except subprocess.TimeoutExpired:daemon.kill();daemon.wait(timeout=10)
 if log is not None:log.close()
 if workspace is not None:(workspace/'data').chmod(0o700);workspace.chmod(0o700)
 if mounted:command(['umount',str(probe)])
 if active:resume_samba(cfg)
 assert pathlib.Path('/etc/selfhost-nas/config.yaml').read_bytes()==config and pathlib.Path('/etc/samba/smb.conf').read_bytes()==smb
'''


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--installed',action='store_true');parser.add_argument('--variant',choices=('ubuntu','debian12'),default='debian12');args=parser.parse_args()
    lab=vm_lab if args.variant=='ubuntu' else target_controller()
    if shutil.disk_usage(lab.REPO).free<6*1024**3:raise RuntimeError('Keep at least 6 GiB host headroom for this test')
    lab.mark_guest();lab.upload_source();program=PROGRAM
    if args.installed:program=program.replace('/home/ubuntu/nas-source/backend','/opt/selfhost-nas/backend').replace('/home/ubuntu/nas-source/scripts/recovery_credentials.py','/opt/selfhost-nas/scripts/recovery_credentials.py')
    result=json.loads(lab.ssh(lab.state(),'sudo /opt/selfhost-nas/.venv/bin/python -c '+shlex.quote(program),timeout=600).stdout)
    names=['backend/app/services/recovery_credentials.py','backend/app/services/recovery_accounts.py','scripts/recovery_credentials.py']
    result.update(recorded_at_utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),production_nas_contacted=False,installed_release=args.installed,variant=args.variant,
                  source_sha256={n:hashlib.sha256((lab.REPO/n).read_bytes()).hexdigest() for n in [*names,'scripts/lab_recovery_credentials.py']})
    if args.installed:
        check="import hashlib,json,pathlib;print(json.dumps({n:hashlib.sha256((pathlib.Path('/opt/selfhost-nas')/n).read_bytes()).hexdigest() for n in "+repr(names)+"}))"
        installed=json.loads(lab.ssh(lab.state(),'python3 -c '+shlex.quote(check)).stdout)
        assert all(result['source_sha256'][n]==d for n,d in installed.items());result['installed_source_sha256']=installed
    filename='recovery-credentials-ubuntu-native.json' if args.variant=='ubuntu' else 'recovery-credentials-native.json'
    (lab.REPO/'docs/validation'/filename).write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print('PASS: private credential preparation, same-password isolated SMB, immutable original bundle and interrupted import')


if __name__=='__main__':main()
