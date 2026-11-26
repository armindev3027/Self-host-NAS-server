#!/usr/bin/env python3
"""Capture actual restrictive Samba policies on a private disposable DB clone."""
import argparse
import datetime
import hashlib
import json
import shlex
import shutil

import vm_lab
from lab_concurrent_smb import target_controller

PROGRAM=r'''
import hashlib,json,os,pathlib,shutil,subprocess,sys,uuid,xml.etree.ElementTree as ET
sys.path.insert(0,'/home/ubuntu/nas-source/scripts')
from lab_guest_checks import require_disposable_vm
require_disposable_vm()
sys.path.insert(0,'/home/ubuntu/nas-source/backend')
from app.config import load_config
from app.services import samba_identity as identities
from app.services.samba_runtime import resume_samba
cfg=load_config();original=pathlib.Path(sys.argv[1]);fixture=pathlib.Path('/var/lib/nas-lab-tests')/('policy-capture-'+uuid.uuid4().hex)
shutil.copytree(original,fixture)
conf=fixture/'smb.conf';text=conf.read_text().replace(str(original),str(fixture))
text=text.replace('passdb backend = tdbsam:'+str(fixture/'private/passdb.tdb'),'passdb backend = tdbsam')
conf.write_text(text);conf.chmod(0o600)
ready=json.loads((fixture/'credentials-ready.json').read_text());names=[r['target'] for r in ready['targets']];assert len(names)==3
def command(argv,**kw):return subprocess.run(argv,capture_output=True,text=True,timeout=300,**kw)
def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def main_digest():
 p=command(['pdbedit','-L','-w']);assert p.returncode==0
 return hashlib.sha256(p.stdout.encode()).hexdigest()
main=main_digest();config=pathlib.Path('/etc/selfhost-nas/config.yaml').read_bytes();smb=pathlib.Path('/etc/samba/smb.conf').read_bytes()
personal=pathlib.Path('/home/ubuntu/previous-personal-files/personal-photo.txt');personal_hash=digest(personal)
active=command(['systemctl','is-active','--quiet','smbd.service']).returncode==0
try:
 subprocess.run(['systemctl','stop','smbd.service'],check=True,timeout=30)
 # Modify only the clone. Original prepared credentials and source data remain sealed.
 for key,value in [('min password length','12'),('bad lockout attempt','3'),('maximum password age','86400')]:
  p=command(['pdbedit','-s',str(conf),'-P',key,'-C',value])
  assert p.returncode==0,'Private global policy fixture setup failed'
 mutation=r"""
import sys,time
from samba.samba3 import passdb
passdb.set_smb_config(sys.argv[1]);db=passdb.PDB('tdbsam')
user=db.getsampwnam(sys.argv[2]);user.workstations='ONLY-LAB-PC';user.hours=[0]+[-1]*20;user.kickoff_time=int(time.time())+86400;user.bad_password_count=2;user.bad_password_time=int(time.time())
db.update_sam_account(user)
"""
 p=command(['/usr/bin/python3','-c',mutation,str(conf),names[0]])
 assert p.returncode==0,'Private policy fixture setup failed'
 clone_before=digest(fixture/'private/passdb.tdb')
 os.environ['SELFHOST_NAS_SMB_CONF']=str(conf)
 captured=identities.capture(cfg);again=identities.capture(cfg)
 assert captured==again and captured['format']==2
 policies=captured['account_policies'];assert policies['global']['min password length']==12 and policies['global']['bad lockout attempt']==3 and policies['global']['maximum password age']==86400
 restricted=policies['accounts'][names[0]]
 assert restricted['workstations']=='ONLY-LAB-PC' and restricted['hours']=='00'+'ff'*20 and restricted['bad_password_count']==2 and restricted['kickoff_time']>0
 assert digest(fixture/'private/passdb.tdb')==clone_before
 # Distribution Restic exercises the actual format-2 encrypted roundtrip case;
 # its file/mount fixtures are simulated and distinct from the actual SDK probe.
 os.environ.pop('SELFHOST_NAS_SMB_CONF')
 xml=fixture/'policy-tests.xml';log=fixture/'policy-tests.log'
 with log.open('w') as output:
  tests=subprocess.run(['/opt/selfhost-nas/.venv/bin/python','-m','pytest','-q','-p','no:cacheprovider','tests/test_samba_policy.py','tests/test_encrypted_backup.py::test_format_two_native_policy_metadata_survives_real_encrypted_roundtrip','--junitxml='+str(xml)],cwd='/home/ubuntu/nas-source/backend',stdout=output,stderr=subprocess.STDOUT,timeout=600)
 suite=ET.parse(xml).getroot().find('testsuite')
 assert tests.returncode==0 and all(int(suite.attrib[k])==0 for k in ('failures','errors','skipped')),'Native policy/encrypted format-2 tests failed; inspect private log'
 assert main_digest()==main and digest(personal)==personal_hash
 assert pathlib.Path('/etc/selfhost-nas/config.yaml').read_bytes()==config and pathlib.Path('/etc/samba/smb.conf').read_bytes()==smb
 print(json.dumps({'passed':True,'source_tree_only':True,'actual_native_samba_policy_capture':True,'account_count':len(names),'restricted_workstation_hours_kickoff_and_bad_password_count_preserved':True,'global_password_age_length_and_lockout_preserved':True,'repeated_capture_stable':True,'clone_passdb_bytes_unchanged_by_capture':True,'main_credentials_configuration_and_original_file_unchanged':True,'native_selected_tests':int(suite.attrib['tests']),'failures':0,'errors':0,'skipped':0,'distribution_restic_version':subprocess.check_output(['restic','version'],text=True).strip(),'capture_format':2,'access_enabled':False,'account_policies_restored':False}))
finally:
 os.environ.pop('SELFHOST_NAS_SMB_CONF',None)
 if active:resume_samba(cfg)
'''


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--variant',choices=('ubuntu','debian12'),default='debian12')
    args=parser.parse_args();lab=vm_lab if args.variant=='ubuntu' else target_controller()
    if shutil.disk_usage(lab.REPO).free<6*1024**3:raise RuntimeError('Keep at least 6 GiB host headroom for this bounded proof')
    lab.mark_guest();lab.upload_source()
    filename='recovery-credentials-ubuntu-native.json' if args.variant=='ubuntu' else 'recovery-credentials-native.json'
    original=json.loads((lab.REPO/'docs/validation'/filename).read_text())['private_bundle']
    result=json.loads(lab.ssh(lab.state(),'sudo /opt/selfhost-nas/.venv/bin/python -c '+shlex.quote(PROGRAM)+' '+shlex.quote(original),timeout=900).stdout)
    names=('backend/app/services/samba_policy.py','backend/app/services/samba_identity.py','backend/app/services/recovery_activation.py','backend/app/services/recovery_credentials.py','scripts/samba_policy.py','scripts/install.sh','backend/tests/test_samba_policy.py','backend/tests/test_samba_identity.py','backend/tests/test_encrypted_backup.py','backend/tests/test_recovery_activation.py','scripts/lab_samba_policy.py')
    result.update(recorded_at_utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),variant=args.variant,production_nas_contacted=False,
                  source_sha256={n:hashlib.sha256((lab.REPO/n).read_bytes()).hexdigest() for n in names},
                  limits=['Actual native capture uses a private disposable passdb clone; main configuration/passdb and prepared original are not modified','Selected pytest encrypted roundtrip uses actual distribution Restic with synthetic mount/service fixtures','Policy capture is not restoration or activation; old format-1 backups remain policy-incomplete','No installed application upgrade, full SAM/SID/session/ACL restoration, new long-duration profile or reliability percentage is claimed'])
    (lab.REPO/'docs/validation'/('samba-policy-'+args.variant+'.json')).write_text(json.dumps(result,indent=2)+'\n')
    print('PASS: actual restricted policy capture, stable credential binding and native encrypted format-2 roundtrip; no access enabled')


if __name__=='__main__':main()
