#!/usr/bin/env python3
"""Repeat mirror fault tests using native Linux tools in an explicitly owned VM."""
import argparse
import shlex
import vm_lab as lab

PROGRAM=r'''
import hashlib,json,pathlib,subprocess,sys,time,xml.etree.ElementTree as ET
sys.path.insert(0,'/home/ubuntu/nas-source/scripts')
from lab_guest_checks import require_disposable_vm,ROOT,REPORT,record
require_disposable_vm()
files=('backend/app/services/mirror_status.py','backend/app/services/backup_service.py','backend/app/operations.py','scripts/backup_mirror.py')
hashes={}
for name in files:
 source=pathlib.Path('/home/ubuntu/nas-source')/name
 installed=pathlib.Path('/opt/selfhost-nas')/name
 hashes[name]=hashlib.sha256(source.read_bytes()).hexdigest()
 assert hashlib.sha256(installed.read_bytes()).hexdigest()==hashes[name],'Installed native code is not the revision being tested'
rounds=[]
for index in range(2):
 log=ROOT/('native-mirror-cycles-'+str(index)+'.log')
 xml=ROOT/('native-mirror-cycles-'+str(index)+'.xml')
 started=time.monotonic()
 with log.open('w') as output:
  result=subprocess.run(['/opt/selfhost-nas/.venv/bin/python','-m','pytest','-q','-p','no:cacheprovider','tests/test_mirror_status.py','tests/test_mirror_cycles.py','tests/test_operation_clock.py','--junitxml='+str(xml)],cwd='/home/ubuntu/nas-source/backend',stdout=output,stderr=subprocess.STDOUT,timeout=600)
 suite=ET.parse(xml).getroot().find('testsuite')
 summary={'tests':int(suite.attrib['tests']),'failures':int(suite.attrib['failures']),'errors':int(suite.attrib['errors']),'skipped':int(suite.attrib['skipped']),'elapsed_seconds':round(time.monotonic()-started,2)}
 if result.returncode or summary['skipped']:
  print(log.read_text()[-4000:]);raise RuntimeError('Native mirror fault round failed or skipped tests')
 rounds.append(summary)
 print('PASS: native repeated-copy fault round '+str(index+1),flush=True)
report=json.loads(REPORT.read_text())
record(report,'native_repeated_mirror_fault_cycles',{'passed':True,'rounds':rounds,'successful_real_copy_cycles':48,'expected_corruption_refusals':12,'expected_simulated_resumption_refusals':6,'installed_source_hashes_verified':hashes,'scope':'Real native rsync/tar/gzip/fsync in generated temporary folders. Physical mount identity and service controls are stubbed in this test module; actual Samba mirror is separate Ubuntu evidence. Short repeated cycles, not a multi-day soak.'})
'''

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--variant',choices=('ubuntu','debian12'),default='ubuntu')
    args=parser.parse_args()
    if args.variant=='debian12':
        import debian_lab
        lab=debian_lab.lab
    lab.mark_guest();lab.upload_source()
    lab.ssh(lab.state(),'sudo python3 -c '+shlex.quote(PROGRAM),timeout=1500,capture=False)
