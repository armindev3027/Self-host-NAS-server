#!/usr/bin/env python3
"""Exercise the installed recovery/identity/encryption tests in owned native VMs."""
import argparse
import shlex

import vm_lab
from lab_concurrent_smb import target_controller

PROGRAM=r'''
import hashlib,json,pathlib,subprocess,sys,xml.etree.ElementTree as ET
sys.path.insert(0,'/home/ubuntu/nas-source/scripts')
from lab_guest_checks import require_disposable_vm,ROOT,REPORT,record
require_disposable_vm()
log=ROOT/'installed-recovery-tests.log';xml=ROOT/'installed-recovery-tests.xml'
files=['tests/test_host_recovery.py','tests/test_samba_identity.py','tests/test_samba_policy.py','tests/test_samba_policy_restore.py','tests/test_policy_credentials.py','tests/test_encrypted_backup.py','tests/test_recovery_ownership.py','tests/test_recovery_accounts.py','tests/test_recovery_credentials.py','tests/test_recovery_activation.py']
with log.open('w') as output:
 result=subprocess.run(['/opt/selfhost-nas/.venv/bin/python','-m','pytest','-q','-p','no:cacheprovider',*files,'--junitxml='+str(xml)],cwd='/opt/selfhost-nas/backend',stdout=output,stderr=subprocess.STDOUT,timeout=600)
suite=ET.parse(xml).getroot().find('testsuite')
report=json.loads(REPORT.read_text())
if result.returncode:report['failure']='Installed recovery regression failed'
elif report.get('failure')=='Installed recovery regression failed':
 report.setdefault('earlier_observations',[]).append({'message':report.pop('failure'),'followed_by_successful_phase':'installed_recovery_regression'})
record(report,'installed_recovery_regression',{'passed':result.returncode==0,'tests':int(suite.attrib['tests']),'failures':int(suite.attrib['failures']),'errors':int(suite.attrib['errors']),'skipped':int(suite.attrib['skipped']),
 'restic_version':subprocess.check_output(['restic','version'],text=True).strip(),
 'installed_sha256':{name:hashlib.sha256((pathlib.Path('/opt/selfhost-nas')/name).read_bytes()).hexdigest() for name in ('backend/app/services/host_recovery.py','backend/app/services/samba_identity.py','backend/app/services/samba_policy.py','backend/app/services/samba_policy_restore.py','scripts/samba_policy.py','scripts/restore_samba_policy.py','backend/app/services/encrypted_backup.py','scripts/host_recovery.py','backend/app/services/recovery_ownership.py','scripts/recovery_ownership.py','backend/app/services/recovery_accounts.py','scripts/recovery_accounts.py','backend/app/services/recovery_credentials.py','scripts/recovery_credentials.py','backend/app/services/recovery_activation.py','scripts/recovery_activation.py')},
 'scope':'Actual installed test files, backend and Python runtime; synthetic private temporary data; does not activate recovered services'})
if result.returncode:
 print(log.read_text()[-5000:]);raise RuntimeError('Installed recovery regression failed')
'''


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--variant',choices=('ubuntu','debian12'),default='debian12')
    args=parser.parse_args()
    lab=vm_lab if args.variant=='ubuntu' else target_controller()
    lab.mark_guest();lab.upload_source()
    lab.ssh(lab.state(),'sudo python3 -c '+shlex.quote(PROGRAM),timeout=900,capture=False)


if __name__=='__main__':main()
