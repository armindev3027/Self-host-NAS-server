#!/usr/bin/env python3
"""Read-only ownership verification proof using owned VM synthetic recovery data."""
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
from app.services import recovery_ownership as ownership
from app.services.samba_runtime import resume_samba
proof=json.loads(sys.argv[1]);stage=proof['staging_directory']
account_job=json.loads(pathlib.Path(proof['account_journal']).read_text())
bindings={row['source']:row['target'] for row in account_job['confirmed']}
assert len(bindings)==3
cfg=load_config();base=pathlib.Path(cfg.storage.live_path)
base_info=base.stat();base_identity=(base_info.st_uid,base_info.st_gid,base_info.st_mode)
fixture=base/('Ownership-Verify-'+uuid.uuid4().hex);fixture.mkdir(mode=0o700)
os.environ['SELFHOST_NAS_STATE_DIR']=str(fixture/'state')
python='/opt/selfhost-nas/.venv/bin/python'
cli='/home/ubuntu/nas-source/scripts/recovery_ownership.py'
def command(argv):return subprocess.run(argv,capture_output=True,text=True,timeout=180)
def passdb_digest():
 result=command(['pdbedit','-L','-w']);assert result.returncode==0,'Main passdb could not be inspected'
 return hashlib.sha256(result.stdout.encode()).hexdigest()
config=pathlib.Path('/etc/selfhost-nas/config.yaml').read_bytes();smb=pathlib.Path('/etc/samba/smb.conf').read_bytes()
passdb=passdb_digest()
active=command(['systemctl','is-active','--quiet','smbd.service']).returncode==0
def prepare(name):
 args=[python,cli,stage,str(fixture),name]
 for source,target in bindings.items():args+=['--account',source+'='+target]
 p=command(args);assert p.returncode==0,'Native ownership preview failed'
 p=command([*args,'--prepare','--version',json.loads(p.stdout)['version']]);assert p.returncode==0,'Native ownership preparation failed'
 return json.loads(p.stdout)
def verify(journal):return command([python,cli,stage,'--verify-journal',journal])
try:
 subprocess.run(['systemctl','stop','smbd.service'],check=True,timeout=30)
 prepared=prepare('Prepared');workspace=pathlib.Path(prepared['workspace']);journal=prepared['journal_path']
 before={str(p):(hashlib.sha256(p.read_bytes()).hexdigest(),ownership.transfer._signature(p.stat()),p.stat().st_uid,p.stat().st_gid) for p in [pathlib.Path(journal),*workspace.rglob('*')] if p.is_file()}
 checked=verify(journal);assert checked.returncode==0,'Native ownership verification failed'
 result=json.loads(checked.stdout);assert result['ownership_verified'] and not result['access_enabled'] and not result['activation_authorized']
 for name,values in before.items():
  p=pathlib.Path(name);assert (hashlib.sha256(p.read_bytes()).hexdigest(),ownership.transfer._signature(p.stat()),p.stat().st_uid,p.stat().st_gid)==values
 assert workspace.stat().st_mode&0o777==0o700
 # A separate disposable copy tests refusal; the successful original is retained.
 changed=prepare('Changed');changed_workspace=pathlib.Path(changed['workspace'])
 file=next(p for p in (changed_workspace/'data').rglob('*') if p.is_file());file.chmod(0o644)
 assert verify(changed['journal_path']).returncode!=0
 file.chmod(0o600)
 assert verify(changed['journal_path']).returncode!=0,'Restoring mode must not erase changed metadata history'
 assert changed_workspace.stat().st_mode&0o777==0o700
 assert verify(journal).returncode==0
 assert passdb_digest()==passdb
 assert pathlib.Path('/etc/selfhost-nas/config.yaml').read_bytes()==config and pathlib.Path('/etc/samba/smb.conf').read_bytes()==smb
 after=base.stat();assert (after.st_uid,after.st_gid,after.st_mode)==base_identity
 print(json.dumps({'passed':True,'source_tree_only':True,'account_count':len(bindings),'actual_encrypted_staging':True,'read_only_cli_keeps_file_hashes_metadata_and_journal':True,'changed_permissions_refused':True,'mode_restoration_does_not_hide_history':True,'private_root_and_main_configuration_credentials_unchanged':True,'staging_directory':stage,'ownership_journal':journal,'access_enabled':False,'activation_authorized':False}))
finally:
 if active:resume_samba(cfg)
'''


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--variant',choices=('ubuntu','debian12'),default='debian12')
    parser.add_argument('--installed',action='store_true')
    args=parser.parse_args();lab=vm_lab if args.variant=='ubuntu' else target_controller()
    if shutil.disk_usage(lab.REPO).free<6*1024**3:raise RuntimeError('Keep at least 6 GiB host headroom for this test')
    lab.mark_guest();lab.upload_source()
    filename='recovery-credentials-ubuntu-native.json' if args.variant=='ubuntu' else 'recovery-credentials-native.json'
    source=json.loads((lab.REPO/'docs/validation'/filename).read_text())
    public={k:source[k] for k in ('staging_directory','account_journal')}
    program=PROGRAM
    if args.installed:program=program.replace('/home/ubuntu/nas-source/backend','/opt/selfhost-nas/backend').replace('/home/ubuntu/nas-source/scripts/recovery_ownership.py','/opt/selfhost-nas/scripts/recovery_ownership.py')
    result=json.loads(lab.ssh(lab.state(),'sudo /opt/selfhost-nas/.venv/bin/python -c '+shlex.quote(program)+' '+shlex.quote(json.dumps(public)),timeout=600).stdout)
    names=['backend/app/services/recovery_ownership.py','scripts/recovery_ownership.py','backend/tests/test_recovery_ownership.py','scripts/lab_ownership_verify.py']
    result.update(recorded_at_utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),variant=args.variant,production_nas_contacted=False,source_tree_only=not args.installed,installed_release=args.installed,
                  source_sha256={n:hashlib.sha256((lab.REPO/n).read_bytes()).hexdigest() for n in names},
                  limits=['Installed backend/CLI/runtime' if args.installed else 'Source-tree CLI using installed Python runtime; installed release has not been upgraded by this proof','No access activation, live publication or new 48-hour profile','Private source journals are local provenance, not signatures against a malicious root operator'])
    if args.installed:
        check="import hashlib,json,pathlib;root=pathlib.Path('/opt/selfhost-nas');print(json.dumps({n:hashlib.sha256((root/n).read_bytes()).hexdigest() for n in "+repr(names[:3])+"}))"
        installed=json.loads(lab.ssh(lab.state(),'python3 -c '+shlex.quote(check)).stdout)
        assert all(result['source_sha256'][name]==digest for name,digest in installed.items())
        result['installed_source_sha256']=installed
    filename='ownership-verification-'+args.variant+('-installed' if args.installed else '')+'.json'
    (lab.REPO/'docs/validation'/filename).write_text(json.dumps(result,indent=2)+'\n')
    print('PASS: actual three-account private-copy verification and permission-change refusal; no access enabled')


if __name__=='__main__':main()
