#!/usr/bin/env python3
"""Run real distribution-Restic compatibility tests in the owned Debian VM."""
import shlex
import debian_lab

lab=debian_lab.lab
PROGRAM=r'''
import json,pathlib,subprocess,sys,xml.etree.ElementTree as ET
sys.path.insert(0,'/home/ubuntu/nas-source/scripts')
from lab_guest_checks import require_disposable_vm,ROOT,REPORT,record
require_disposable_vm()
log=ROOT/'encrypted-compatibility.log';xml=ROOT/'encrypted-compatibility.xml'
with log.open('w') as output:
 result=subprocess.run(['/opt/selfhost-nas/.venv/bin/python','-m','pytest','-q','-p','no:cacheprovider','tests/test_encrypted_backup.py','--junitxml='+str(xml)],cwd='/home/ubuntu/nas-source/backend',stdout=output,stderr=subprocess.STDOUT,timeout=600)
suite=ET.parse(xml).getroot().find('testsuite')
report=json.loads(REPORT.read_text())
if result.returncode:report['failure']='Debian encrypted compatibility failed'
elif report.get('failure')=='Debian encrypted compatibility failed':
 report.setdefault('earlier_observations',[]).append({'message':report.pop('failure'),'followed_by_successful_phase':'real_debian_restic_compatibility'})
record(report,'real_debian_restic_compatibility',{'passed':result.returncode==0,'restic_version':subprocess.check_output(['restic','version'],text=True).strip(),'tests':int(suite.attrib['tests']),'failures':int(suite.attrib['failures']),'errors':int(suite.attrib['errors']),'skipped':int(suite.attrib['skipped']),'source_sha256':__import__('hashlib').sha256(pathlib.Path('/home/ubuntu/nas-source/backend/app/services/encrypted_backup.py').read_bytes()).hexdigest(),'scope':'Actual encryption/verification/restoration tests in synthetic temporary folders; independent-disk API/browser roundtrip is separate Ubuntu evidence'})
if result.returncode:
 print(log.read_text()[-4000:]);raise RuntimeError('Debian encrypted compatibility failed')
'''

if __name__=='__main__':
    lab.mark_guest();lab.upload_source()
    lab.ssh(lab.state(),'sudo python3 -c '+shlex.quote(PROGRAM),timeout=900,capture=False)
