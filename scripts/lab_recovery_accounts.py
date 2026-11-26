#!/usr/bin/env python3
"""Owned native account reservation, composition and process-death proof."""
import argparse
import datetime
import hashlib
import json
import shlex
import shutil
from lab_concurrent_smb import target_controller

PROGRAM=r'''
import hashlib,json,os,pathlib,pwd,shutil,signal,subprocess,sys,uuid
sys.path.insert(0,'/home/ubuntu/nas-source/scripts')
from lab_guest_checks import require_disposable_vm
require_disposable_vm()
sys.path.insert(0,'/home/ubuntu/nas-source/backend')
from app.config import load_config
from app.services import recovery_accounts as accounts,recovery_ownership as ownership,samba_identity as identities,host_recovery as recovery
from app.services.samba_runtime import resume_samba
from app.operations import Operation,RecoveryRequired,operation_history
cfg=load_config();assert cfg.storage.single_disk_mode and cfg.storage.live_path=='/srv/selfhost-nas'
owner=uuid.uuid4().hex;base=pathlib.Path(cfg.storage.live_path)
fixture=base/('Accounts-Test-'+owner);fixture.mkdir(mode=0o700)
original=max(pathlib.Path('/var/lib/nas-lab-tests').glob('identity-target-*/Recovered'),key=lambda p:p.stat().st_mtime)
stage=fixture/'Recovered';shutil.copytree(original,stage);doc=identities.staged_snapshot(stage)
mapping={a['name']:'recover'+owner[:8]+str(i) for i,a in enumerate(doc['accounts'])};assert len(mapping)==3
before_admin=pwd.getpwnam('ubuntu');config=pathlib.Path('/etc/selfhost-nas/config.yaml').read_bytes();smb=pathlib.Path('/etc/samba/smb.conf').read_bytes()
def command(args,**kw):return subprocess.run(args,capture_output=True,text=True,timeout=90,**kw)
passdb=hashlib.sha256(command(['pdbedit','-L','-w']).stdout.encode()).hexdigest()
active=command(['systemctl','is-active','--quiet','smbd.service']).returncode==0
os.environ['SELFHOST_NAS_STATE_DIR']=str(fixture/'state')
cli=['/opt/selfhost-nas/.venv/bin/python','/home/ubuntu/nas-source/scripts/recovery_accounts.py']
def run_cli(bindings,*extra,env=None):
 args=[*cli,str(stage)]
 for old,new in bindings.items():args+=['--account',old+'='+new]
 return command([*args,*extra],env=env)
try:
 subprocess.run(['systemctl','stop','smbd.service'],check=True)
 plan_result=run_cli(mapping);assert plan_result.returncode==0,'Native account preview failed'
 plan=json.loads(plan_result.stdout);assert not any(command(['getent','passwd',n]).returncode==0 for n in mapping.values())
 created=run_cli(mapping,'--create','--version',plan['version']);assert created.returncode==0,'Native account creation failed'
 result=json.loads(created.stdout);assert result['creation_confirmed'] and not result['access_enabled'] and not result['credentials_imported']
 assert run_cli(mapping).returncode!=0
 source_ids={a['uid'] for a in doc['accounts']}|{a['gid'] for a in doc['accounts']}
 for row in result['accounts']:
  state=accounts._confirm(row);assert state['uid'] not in source_ids and state['groups']==[row['target']]
  assert pwd.getpwnam(row['target']).pw_dir=='/nonexistent'
 assert hashlib.sha256(command(['pdbedit','-L','-w']).stdout.encode()).hexdigest()==passdb
 assert 'nt_hash' not in plan_result.stdout+created.stdout
 proposal=ownership.preview(cfg,str(stage),str(fixture),'Prepared',mapping)
 prepared=ownership.prepare(cfg,str(stage),str(fixture),'Prepared',mapping,proposal['version'])
 assert prepared['ownership_prepared'] and not prepared['access_enabled']
 for source,name in mapping.items():
  home=pathlib.Path(prepared['private_homes'][source]['path'])
  for path in [home,*home.rglob('*')]:assert path.stat().st_uid==pwd.getpwnam(name).pw_uid
 assert pathlib.Path(prepared['workspace']).stat().st_mode&0o777==0o700
 # Kill immediately after an actual useradd has created the first locked identity.
 crash_mapping={a['name']:'partial'+owner[:8]+str(i) for i,a in enumerate(doc['accounts'])}
 crash_state=fixture/'crash-state'
 child=r"""
import json,os,signal,sys
sys.path.insert(0,'/home/ubuntu/nas-source/backend')
from app.config import load_config
from app.services import recovery_accounts as h
cfg=load_config();root=sys.argv[1];mapping=json.loads(sys.argv[2]);plan=h.preview(cfg,root,mapping)
real=h._command
def killed(argv):
 assert {row['uid'] for row in plan['accounts']}.issubset(set(h._ledger()[1]))
 real(argv)
 if argv[0].endswith('/useradd'):os.kill(os.getpid(),signal.SIGKILL)
h._command=killed
h.create(cfg,root,mapping,plan['version'])
"""
 killed=subprocess.run([cli[0],'-c',child,str(stage),json.dumps(crash_mapping)],env={**os.environ,'SELFHOST_NAS_STATE_DIR':str(crash_state)},capture_output=True,timeout=180)
 assert killed.returncode==-signal.SIGKILL
 jobs=[p for p in (crash_state/'recovery-accounts').glob('*.json') if p.name!='reservations.json'];assert len(jobs)==1
 partial=json.loads(jobs[0].read_text());assert partial['state']=='creating'
 reserved=json.loads((crash_state/'recovery-accounts/reservations.json').read_text())['ids'];assert len(reserved)==3
 first=partial['proposal']['accounts'][0];accounts._confirm(first)
 assert not any(command(['getent','passwd',r['target']]).returncode==0 for r in partial['proposal']['accounts'][1:])
 os.environ['SELFHOST_NAS_STATE_DIR']=str(crash_state)
 try:Operation('storage')
 except RecoveryRequired:pass
 else:raise AssertionError('Interrupted account creation did not require review')
 assert any(row['status']=='interrupted' and row['needs_review'] for row in operation_history()['items'])
 assert recovery.verify_staging(str(stage)) and pwd.getpwnam('ubuntu')==before_admin
 assert pathlib.Path('/etc/selfhost-nas/config.yaml').read_bytes()==config and pathlib.Path('/etc/samba/smb.conf').read_bytes()==smb
 assert hashlib.sha256(command(['pdbedit','-L','-w']).stdout.encode()).hexdigest()==passdb
 print(json.dumps({'passed':True,'source_actual_encrypted_staging':True,'fresh_locked_accounts':len(mapping),'explicit_uid_gid_mapping':result['accounts'],'prepared_workspace':prepared['workspace'],'account_journal':result['journal_path'],
  'nologin_password_locked_no_home_no_subid_delegation':True,'repeat_existing_user_and_group_names_refused':True,'credentials_not_imported_or_enabled':True,
  'created_accounts_compose_with_private_ownership_preparation':True,'prepared_workspace_gate_closed':True,
  'sigkill_after_first_actual_useradd':True,'all_planned_ids_reserved_before_os_changes':True,'partial_account_stays_locked_and_nologin':True,'subsequent_mutations_require_review':True,
  'admin_source_staging_main_settings_and_passdb_unchanged':True,'access_enabled':False,
  'limits':['No login, credential, share or application activation','Reserved free Unix IDs are not a whole-filesystem historical ownership audit','SIGKILL is not a VM or physical power-loss test; partial identities are retained, never automatically deleted']}))
finally:
 if active:resume_samba(cfg)
 assert pathlib.Path('/etc/selfhost-nas/config.yaml').read_bytes()==config and pathlib.Path('/etc/samba/smb.conf').read_bytes()==smb
'''


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--installed',action='store_true');args=parser.parse_args()
    lab=target_controller()
    if shutil.disk_usage(lab.REPO).free<6*1024**3:raise RuntimeError('Keep at least 6 GiB host headroom for this bounded test')
    lab.mark_guest();lab.upload_source();program=PROGRAM
    if args.installed:program=program.replace('/home/ubuntu/nas-source/backend','/opt/selfhost-nas/backend').replace('/home/ubuntu/nas-source/scripts/recovery_accounts.py','/opt/selfhost-nas/scripts/recovery_accounts.py')
    result=json.loads(lab.ssh(lab.state(),'sudo /opt/selfhost-nas/.venv/bin/python -c '+shlex.quote(program),timeout=600).stdout)
    names=['backend/app/services/recovery_accounts.py','scripts/recovery_accounts.py']
    result.update(recorded_at_utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),production_nas_contacted=False,installed_release=args.installed,
                  source_sha256={n:hashlib.sha256((lab.REPO/n).read_bytes()).hexdigest() for n in [*names,'scripts/lab_recovery_accounts.py']})
    if args.installed:
        check="import hashlib,json,pathlib;print(json.dumps({n:hashlib.sha256((pathlib.Path('/opt/selfhost-nas')/n).read_bytes()).hexdigest() for n in "+repr(names)+"}))"
        installed=json.loads(lab.ssh(lab.state(),'python3 -c '+shlex.quote(check)).stdout)
        assert all(result['source_sha256'][n]==d for n,d in installed.items());result['installed_source_sha256']=installed
    (lab.REPO/'docs/validation/recovery-accounts-native.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print('PASS: fresh locked accounts, private ownership composition, durable reservations and interrupted useradd recovery')


if __name__=='__main__':main()
