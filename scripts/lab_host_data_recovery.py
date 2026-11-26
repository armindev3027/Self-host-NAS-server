#!/usr/bin/env python3
"""Actual mapped recovery and abrupt-process-death checks in the owned Debian VM."""
import datetime
import argparse
import hashlib
import json
from pathlib import Path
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
from app.services import host_recovery as recovery
from app.services.samba_runtime import resume_samba
from app.operations import Operation,RecoveryRequired,operation_history
cfg=load_config();assert cfg.storage.single_disk_mode and cfg.storage.live_path=='/srv/selfhost-nas'
owner=uuid.uuid4().hex
fixture=pathlib.Path(cfg.storage.live_path)/('Recovery-Test-'+owner);fixture.mkdir(mode=0o700)
os.environ['SELFHOST_NAS_STATE_DIR']=str(fixture/'state')
originals=list(pathlib.Path('/var/lib/nas-lab-tests').glob('identity-target-*/Recovered'))
assert originals,'A previously verified encrypted cross-host staging fixture is required'
original=max(originals,key=lambda p:p.stat().st_mtime)
stage=fixture/'Input';shutil.copytree(original,stage)
config=pathlib.Path('/etc/selfhost-nas/config.yaml').read_bytes();smb=pathlib.Path('/etc/samba/smb.conf').read_bytes()
active=subprocess.run(['systemctl','is-active','--quiet','smbd.service']).returncode==0
cli=['/opt/selfhost-nas/.venv/bin/python','/home/ubuntu/nas-source/scripts/host_recovery.py']
def run_cli(root,targets,*extra):
 args=[*cli,str(root)]
 for key,value in targets.items():args+=['--target',key+'='+value]
 return subprocess.run([*args,*extra],capture_output=True,text=True,timeout=180)
try:
 subprocess.run(['systemctl','stop','smbd.service'],check=True)
 verified=recovery.verify_staging(str(stage))
 targets={key:str(fixture/('Data-'+key)) for key in verified['receipt']['sources']}
 proposal=run_cli(stage,targets);assert proposal.returncode==0
 plan=json.loads(proposal.stdout);assert plan['verified_staging'] and not plan['activation_performed']
 assert not any(pathlib.Path(p).exists() for p in targets.values())
 copied=run_cli(stage,targets,'--copy','--version',plan['version']);assert copied.returncode==0,'Actual mapped copy CLI failed'
 result=json.loads(copied.stdout);assert result['verified'] and not result['live_configuration_changed']
 assert run_cli(stage,targets,'--copy','--version',plan['version']).returncode==1
 assert recovery.verify_staging(str(stage))['receipt_sha256']==verified['receipt_sha256']
 journal=json.loads(pathlib.Path(result['journal_path']).read_text());assert journal['state']=='verified'
 assert 'nt_hash' not in proposal.stdout+copied.stdout

 # Corrupt a separate owned clone; neither original staged data nor source VM is changed.
 corrupt=fixture/'Corrupt';shutil.copytree(stage,corrupt)
 first=next(iter(verified['receipt']['files']))
 (corrupt/'contents'/first).write_bytes(b'owned-corruption-test')
 denied_targets={key:str(fixture/('Rejected-'+key)) for key in targets}
 denied=run_cli(corrupt,denied_targets);assert denied.returncode==1
 assert not any(pathlib.Path(p).exists() for p in denied_targets.values())

 # Exercise common-OS reserve once across three datasets, with real filesystem statistics.
 multi=fixture/'Multi';(multi/'contents').mkdir(parents=True,mode=0o700);multi.chmod(0o700)
 files={};sources={key:'/old/'+key for key in ('CloudData','AppData','Watched_1')}
 for key,raw in sources.items():
  directory=multi/'contents'/raw.lstrip('/');directory.mkdir(parents=True,mode=0o700)
  file=directory/'payload.bin';file.write_bytes(os.urandom(128*1024));file.chmod(0o600)
  files[file.relative_to(multi/'contents').as_posix()]=hashlib.sha256(file.read_bytes()).hexdigest()
 for p in multi.rglob('*'):p.chmod(0o700 if p.is_dir() else 0o600)
 receipt=multi/'NAS-RECOVERY.json';receipt.write_text(json.dumps({'format':1,'kind':'verified-encrypted-staging','files':files,'sources':sources,'samba_identity_file':None}));receipt.chmod(0o600)
 multi_targets={key:str(fixture/('Multi-'+key)) for key in sources}
 three=run_cli(multi,multi_targets);assert three.returncode==0
 three_plan=json.loads(three.stdout)
 three_copy=run_cli(multi,multi_targets,'--copy','--version',three_plan['version']);assert three_copy.returncode==0
 assert json.loads(three_copy.stdout)['verified']

 crash_state=fixture/'crash-state';crash_targets={key:str(fixture/('Interrupted-'+key)) for key in sources}
 child=r"""
import json,os,signal,sys
sys.path.insert(0,'/home/ubuntu/nas-source/backend')
from app.config import load_config
from app.services import host_recovery as h,verified_transfer as t
root,targets=sys.argv[1],json.loads(sys.argv[2]);cfg=load_config();plan=h.preview(cfg,root,targets)
real=t.execute_transfer
def killed(*args,**kwargs):
 result=real(*args,**kwargs)
 os.kill(os.getpid(),signal.SIGKILL)
t.execute_transfer=killed
h.copy_data(cfg,root,targets,plan['version'])
"""
 env={**os.environ,'SELFHOST_NAS_STATE_DIR':str(crash_state)}
 interrupted=subprocess.run([cli[0],'-c',child,str(multi),json.dumps(crash_targets)],env=env,capture_output=True,timeout=180)
 assert interrupted.returncode==-signal.SIGKILL,'Abrupt test child did not terminate at the intended point'
 assert pathlib.Path(crash_targets['AppData']).is_dir()
 assert not pathlib.Path(crash_targets['CloudData']).exists()
 partial=list((crash_state/'recoveries').glob('*.json'));assert len(partial)==1 and json.loads(partial[0].read_text())['state']=='copying'
 os.environ['SELFHOST_NAS_STATE_DIR']=str(crash_state)
 try:Operation('storage')
 except RecoveryRequired:pass
 else:raise AssertionError('Interrupted group did not block subsequent mutations')
 history=operation_history()
 assert any(row['status']=='interrupted' and row['needs_review'] for row in history['items'])
 assert recovery.verify_staging(str(multi))
 assert pathlib.Path('/etc/selfhost-nas/config.yaml').read_bytes()==config
 assert pathlib.Path('/etc/samba/smb.conf').read_bytes()==smb
 print(json.dumps({'passed':True,'prior_real_encrypted_stage_used':True,'real_staged_sources':len(targets),'real_staged_files_copied':plan['files'],
  'fresh_destination_cli_copy_verified':True,'repeat_existing_destination_refused':True,'staging_corruption_refused_before_destination_creation':True,
  'three_dataset_single_os_disk_copy_verified':True,'three_dataset_fixture_scope':'Synthetic receipt-shaped fixture; the separate positive case consumes the earlier actual encrypted cross-host restore',
  'hard_process_kill_after_first_copy':True,'partial_journal_not_marked_verified':True,'subsequent_mutations_blocked_pending_review':True,
  'source_staging_retained_and_reverified':True,'live_configuration_and_samba_settings_unchanged':True,'activation_performed':False,
  'limits':['Source-tree CLI exercised using installed Python runtime; not a newly installed native release','A killed process is not a VM power cut or a physical power-loss test','No live account, service, database or full host activation']}))
finally:
 if active:resume_samba(cfg)
 assert pathlib.Path('/etc/selfhost-nas/config.yaml').read_bytes()==config
 assert pathlib.Path('/etc/samba/smb.conf').read_bytes()==smb
'''


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--installed',action='store_true',help='Exercise the actual installed backend and CLI')
    args=parser.parse_args()
    lab=target_controller()
    if shutil.disk_usage(lab.REPO).free<6*1024**3:raise RuntimeError('Keep at least 6 GiB host headroom for this bounded test')
    lab.mark_guest();lab.upload_source()
    program=PROGRAM
    if args.installed:
        program=program.replace('/home/ubuntu/nas-source/backend','/opt/selfhost-nas/backend').replace('/home/ubuntu/nas-source/scripts/host_recovery.py','/opt/selfhost-nas/scripts/host_recovery.py')
        program=program.replace('Source-tree CLI exercised using installed Python runtime; not a newly installed native release','Actual installed backend and CLI exercised on the owned Debian release')
    result=json.loads(lab.ssh(lab.state(),'sudo /opt/selfhost-nas/.venv/bin/python -c '+shlex.quote(program),timeout=900).stdout)
    result.update(recorded_at_utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),production_nas_contacted=False,
                  source_sha256={name:hashlib.sha256((lab.REPO/name).read_bytes()).hexdigest() for name in ('backend/app/services/host_recovery.py','scripts/host_recovery.py','scripts/lab_host_data_recovery.py')})
    if args.installed:
        files=['backend/app/services/host_recovery.py','scripts/host_recovery.py']
        check="import hashlib,json,pathlib;root=pathlib.Path('/opt/selfhost-nas'); print(json.dumps({n:hashlib.sha256((root/n).read_bytes()).hexdigest() for n in "+repr(files)+"}))"
        installed=json.loads(lab.ssh(lab.state(),'python3 -c '+shlex.quote(check)).stdout)
        assert all(result['source_sha256'][name]==digest for name,digest in installed.items())
        result.update(installed_release=True,installed_source_sha256=installed)
    name='host-data-recovery-installed.json' if args.installed else 'host-data-recovery.json'
    (lab.REPO/'docs/validation'/name).write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print('PASS: mapped data recovery, corruption refusal, three-source copy and abrupt-process interruption in owned Debian VM')


if __name__=='__main__':main()
