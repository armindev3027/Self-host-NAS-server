#!/usr/bin/env python3
"""Reboot an owned lab and verify installed recovery code against old/new copies."""
import argparse
import datetime
import hashlib
import json
import shlex

import vm_lab
from lab_concurrent_smb import target_controller

PROGRAM=r'''
import hashlib,json,os,pathlib,subprocess,sys
sys.path.insert(0,'/home/ubuntu/nas-source/scripts')
from lab_guest_checks import require_disposable_vm
require_disposable_vm()
sys.path.insert(0,'/opt/selfhost-nas/backend')
from app.config import load_config
from app.services import recovery_ownership as ownership,recovery_credentials as credentials
items=json.loads(sys.argv[1]);fingerprints=items['installed_sha256']
for name,expected in fingerprints.items():assert hashlib.sha256((pathlib.Path('/opt/selfhost-nas')/name).read_bytes()).hexdigest()==expected
for proof in items['ownership']:
 journal=proof['ownership_journal'];os.environ['SELFHOST_NAS_STATE_DIR']=str(pathlib.Path(journal).parent.parent)
 result=ownership.verify(proof['staging_directory'],journal)
 assert result['ownership_verified'] and not result['activation_authorized'] and not result['access_enabled']
proof=items['credentials'];job=proof['account_journal']
os.environ['SELFHOST_NAS_STATE_DIR']=str(pathlib.Path(job).parent.parent)
result=credentials.verify(load_config(),proof['staging_directory'],job,pathlib.Path(proof['private_bundle']).name)
assert result['credentials_verified'] and not result['activation_authorized']
account_job=json.loads(pathlib.Path(job).read_text())
main=subprocess.run(['pdbedit','-L'],capture_output=True,text=True,timeout=30);assert main.returncode==0
assert not {row['target'] for row in account_job['confirmed']}.intersection(line.split(':',1)[0] for line in main.stdout.splitlines())
print(json.dumps({'installed_ownership_before_and_after_upgrade_verified':True,'earlier_private_credentials_verified':True,'no_new_main_samba_credentials':True,'access_enabled':False,'activation_authorized':False}))
'''


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--variant',choices=('ubuntu','debian12'),default='debian12')
    args=parser.parse_args();lab=vm_lab if args.variant=='ubuntu' else target_controller()
    directory=lab.REPO/'docs/validation'
    path=directory/('ownership-verification-'+args.variant+'-installed.json')
    installed=json.loads(path.read_text());assert installed['passed'] and installed['installed_release']
    old=json.loads((directory/('ownership-verification-'+args.variant+'.json')).read_text())
    credential_file='recovery-credentials-ubuntu-native.json' if args.variant=='ubuntu' else 'recovery-credentials-native.json'
    credentials=json.loads((directory/credential_file).read_text())
    for name,expected in installed['installed_source_sha256'].items():assert hashlib.sha256((lab.REPO/name).read_bytes()).hexdigest()==expected
    payload={'ownership':[{k:d[k] for k in ('ownership_journal','staging_directory')} for d in (old,installed)],
             'credentials':{k:credentials[k] for k in ('account_journal','staging_directory','private_bundle')},
             'installed_sha256':installed['installed_source_sha256']}
    lab.mark_guest();lab.reboot()
    lab.ssh(lab.state(),'sudo /opt/selfhost-nas/.venv/bin/python /home/ubuntu/nas-source/scripts/lab_guest_checks.py after-reboot',timeout=600,capture=False)
    result=json.loads(lab.ssh(lab.state(),'sudo /opt/selfhost-nas/.venv/bin/python -c '+shlex.quote(PROGRAM)+' '+shlex.quote(json.dumps(payload)),timeout=600).stdout)
    installed.update(post_reboot_verification=result,post_reboot_at_utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),
                     postboot_harness_sha256=hashlib.sha256((lab.REPO/'scripts/lab_ownership_postboot.py').read_bytes()).hexdigest())
    path.write_text(json.dumps(installed,indent=2)+'\n')
    print('PASS: real reboot, installed old/new ownership copies, earlier private credentials and main-passdb isolation')


if __name__=='__main__':main()
