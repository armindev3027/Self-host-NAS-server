#!/usr/bin/env python3
"""Assess real matching/mismatched preparations in an owned native VM only."""
import argparse
import datetime
import hashlib
import json
import shlex
import shutil

import vm_lab
from lab_concurrent_smb import target_controller

PROGRAM=r'''
import hashlib,json,os,pathlib,subprocess,sys,uuid
sys.path.insert(0,'/home/ubuntu/nas-source/scripts')
from lab_guest_checks import require_disposable_vm
require_disposable_vm()
sys.path.insert(0,'/home/ubuntu/nas-source/backend')
from app.config import load_config
from app.operations import Operation
from app.services import recovery_accounts as accounts,recovery_ownership as ownership,recovery_credentials as credentials,samba_identity as identities
from app.services.samba_runtime import resume_samba
source=json.loads(sys.argv[1]);stage=source['staging_directory'];cfg=load_config()
owner=uuid.uuid4().hex;base=pathlib.Path(cfg.storage.live_path);base_before=base.stat()
fixture=base/('Activation-Assessment-'+owner);fixture.mkdir(mode=0o700)
os.environ['SELFHOST_NAS_STATE_DIR']=str(fixture/'state')
snapshot=identities.staged_snapshot(stage);assert len(snapshot['accounts'])==3
def command(argv):return subprocess.run(argv,capture_output=True,text=True,timeout=180)
def passdb_digest():
 result=command(['pdbedit','-L','-w']);assert result.returncode==0
 return hashlib.sha256(result.stdout.encode()).hexdigest()
config=pathlib.Path('/etc/selfhost-nas/config.yaml').read_bytes();smb=pathlib.Path('/etc/samba/smb.conf').read_bytes();main=passdb_digest()
active=command(['systemctl','is-active','--quiet','smbd.service']).returncode==0
def prepare(prefix,name):
 mapping={a['name']:prefix+owner[:8]+str(i) for i,a in enumerate(snapshot['accounts'])}
 p=accounts.preview(cfg,stage,mapping);account=accounts.create(cfg,stage,mapping,p['version'])
 p=ownership.preview(cfg,stage,str(fixture),name,mapping)
 data=ownership.prepare(cfg,stage,str(fixture),name,mapping,p['version'])
 return account,data
python='/opt/selfhost-nas/.venv/bin/python';cli='/home/ubuntu/nas-source/scripts/recovery_activation.py'
def inspect(account,data):return command([python,cli,stage,account['journal_path'],data['journal_path'],'credentials'])
def private_files(data,bundle):
 paths=[pathlib.Path(data['workspace']),pathlib.Path(bundle),pathlib.Path(data['journal_path'])]
 paths.extend(list(paths[0].rglob('*'))+list(paths[1].rglob('*')))
 return {str(p):(ownership.transfer._signature(p.stat()),p.stat().st_uid,p.stat().st_gid,hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None) for p in paths}
try:
 subprocess.run(['systemctl','stop','smbd.service'],check=True,timeout=30)
 account,data=prepare('act','Matching')
 p=credentials.preview(cfg,stage,account['journal_path'],'credentials')
 secret=credentials.prepare(cfg,stage,account['journal_path'],'credentials',p['version'])
 before=private_files(data,secret['bundle'])
 result=inspect(account,data);assert result.returncode==2,'Matching input inspection must report blockers'
 report=json.loads(result.stdout)
 assert report['assessment_completed'] and report['verified_inputs_match'] and report['account_count']==3
 codes={b['code'] for b in report['blockers']}
 assert {'source_account_policies_not_captured','ancestor_access_not_prepared','publication_transaction_not_implemented'}<=codes
 assert not report['activation_eligible'] and not report['activation_authorized'] and not report['access_enabled']
 assert 'nt_hash' not in result.stdout
 other_account,other_data=prepare('alt','Other-Mapping')
 assert ownership.verify(stage,other_data['journal_path'])['ownership_verified']
 assert inspect(account,other_data).returncode==1,'Individually valid different owners must not match existing credentials'
 operation=Operation('storage')
 try:assert inspect(account,data).returncode==1,'An active operation must block inspection'
 finally:operation.finish()
 assert inspect(account,data).returncode==2
 assert private_files(data,secret['bundle'])==before
 assert passdb_digest()==main
 assert pathlib.Path('/etc/selfhost-nas/config.yaml').read_bytes()==config and pathlib.Path('/etc/samba/smb.conf').read_bytes()==smb
 after=base.stat();assert (after.st_uid,after.st_gid,after.st_mode)==(base_before.st_uid,base_before.st_gid,base_before.st_mode)
 print(json.dumps({'passed':True,'source_tree_only':True,'actual_encrypted_staging':True,'matching_accounts':3,'fresh_locked_accounts_created_for_both_mappings':6,'matching_inputs_report_blockers_exit_2':True,'independently_valid_other_mapping_refused_exit_1':True,'active_operation_refused_exit_1':True,'private_data_credentials_and_journal_unchanged':True,'main_samba_configuration_credentials_and_live_root_unchanged':True,'blocker_codes':sorted(codes),'access_enabled':False,'activation_authorized':False,'staging_directory':stage,'account_journal':account['journal_path'],'ownership_journal':data['journal_path'],'credential_bundle':'credentials'}))
finally:
 if active:resume_samba(cfg)
'''


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--variant',choices=('ubuntu','debian12'),default='debian12')
    args=parser.parse_args();lab=vm_lab if args.variant=='ubuntu' else target_controller()
    if shutil.disk_usage(lab.REPO).free<6*1024**3:raise RuntimeError('Keep at least 6 GiB host headroom for this bounded test')
    lab.mark_guest();lab.upload_source()
    filename='recovery-credentials-ubuntu-native.json' if args.variant=='ubuntu' else 'recovery-credentials-native.json'
    old=json.loads((lab.REPO/'docs/validation'/filename).read_text())
    result=json.loads(lab.ssh(lab.state(),'sudo /opt/selfhost-nas/.venv/bin/python -c '+shlex.quote(PROGRAM)+' '+shlex.quote(json.dumps({'staging_directory':old['staging_directory']})),timeout=600).stdout)
    names=('backend/app/services/recovery_activation.py','scripts/recovery_activation.py','backend/tests/test_recovery_activation.py','scripts/lab_activation_assessment.py')
    result.update(recorded_at_utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),variant=args.variant,production_nas_contacted=False,
                  source_sha256={n:hashlib.sha256((lab.REPO/n).read_bytes()).hexdigest() for n in names},
                  limits=['Source-tree assessment and preparation using installed Python runtime; no installed-release upgrade','Missing account-policy capture deliberately blocks activation; live publication is not implemented','No network account access is enabled and no new 48-hour/physical-power-loss proof is claimed'])
    (lab.REPO/'docs/validation'/('activation-assessment-'+args.variant+'.json')).write_text(json.dumps(result,indent=2)+'\n')
    print('PASS: real matching chain reports blockers, different verified owners and active work are refused; no access enabled')


if __name__=='__main__':main()
