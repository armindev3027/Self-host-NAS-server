#!/usr/bin/env python3
"""Snapshot-isolated first application installation on an already packaged VM.

The exact original VM is restored in finally, including all synthetic data and
credentials. This complements, and does not claim to repeat, fresh OS packaging.
"""
import hashlib
import json
from pathlib import Path
import re
import shlex
import time
import uuid
import vm_lab as lab


def main():
    value=lab.state();lab.mark_guest()
    owner=uuid.uuid4().hex
    snapshot='nas-lab-fresh-bootstrap-'+owner
    original=json.loads(lab.ssh(value,'sudo cat /var/lib/nas-lab-tests/report.json').stdout)
    before=lab.ssh(value,'sudo sha256sum /etc/selfhost-nas/config.yaml /etc/selfhost-nas/.env /home/ubuntu/previous-personal-files/personal-photo.txt').stdout
    activity={name:lab.ssh(value,'systemctl is-active '+name,check=False).stdout.strip() for name in ('smbd.service','nmbd.service','nas-mirror.timer')}
    lab.shutdown()
    lab.command([lab.VBOX,'snapshot',value['name'],'take',snapshot,'--description','Owned NAS application bootstrap fixture '+owner],capture=False)
    proof=None
    try:
        lab.start();lab.upload_source()
        program=r'''
import os,pathlib,subprocess,sys
sys.path.insert(0,'/home/ubuntu/nas-source/scripts')
from lab_guest_checks import require_disposable_vm,ROOT
require_disposable_vm()
for p in ('/opt/selfhost-nas','/etc/selfhost-nas','/var/lib/selfhost-nas'):
 assert pathlib.Path(p).is_dir() and not pathlib.Path(p).is_symlink(),p
for unit in ('selfhost-nas-proxy.service','selfhost-nas.service','selfhost-nas-core.service','smbd.service','nmbd.service','nas-mirror.timer'):
 subprocess.run(['systemctl','stop',unit],check=True)
preserved=ROOT/'fresh-bootstrap-preserved';preserved.mkdir(mode=0o700)
for source,name in (('/opt/selfhost-nas','application'),('/etc/selfhost-nas','configuration'),('/var/lib/selfhost-nas','state')):
 os.rename(source,preserved/name)
old_pool=pathlib.Path('/srv/selfhost-nas')
if old_pool.exists():os.rename(old_pool,preserved/'earlier-single-disk-fixture')
# A fresh OS has no pre-existing NAS shares. The original configuration is in
# the VM snapshot; unknown real-host Samba installations are never reset here.
pathlib.Path('/etc/samba/smb.conf').write_text('[global]\n   security = user\n   server min protocol = SMB2\n   map to guest = Never\n')
'''
        lab.ssh(value,'sudo python3 -c '+shlex.quote(program))
        # Same real installer/native build path, with no old application/config.
        import lab_native_node
        lab.ssh(value,'sudo python3 -c '+shlex.quote(lab_native_node.PROGRAM),timeout=1800,capture=False)
        checks=r'''
import hashlib,json,pathlib,subprocess,sys
sys.path.insert(0,'/home/ubuntu/nas-source/scripts')
from lab_guest_checks import require_disposable_vm,Client,baseline,REPORT,record
from lab_guest_checks import ROOT
require_disposable_vm();client=Client()
state=client.request('GET','/api/auth/state')
assert not state['initialized'] and state['setup_token_required']
client.request('POST','/api/auth/setup',{'username':'uninvited','password':'uninvited fixture passphrase'},expected=403)
report=json.loads(REPORT.read_text())
client.authenticate()
account=json.loads((ROOT/'test-account.json').read_text())
flags={'enable_immich':False,'enable_filebrowser':False,'enable_samba':True}
plan=client.request('POST','/api/storage/plan',{'selected_path':'/srv/selfhost-nas',**flags})
assert plan['selected']['eligible']
try:
 client.request('POST','/api/wizard/apply',{'plan_version':plan['version'],'live_path':'/srv/selfhost-nas','pc_data_path':'','backup_path':'','single_disk_mode':True,**flags,'enable_mirror_backup':False,'deploy_stacks':False,'sync_admin_to_lan':True,'admin_lan_password':account['password']})
except Exception:
 for target in ('/srv','/srv/selfhost-nas','/srv/selfhost-nas/CloudData'):
  p=pathlib.Path(target);print('Synthetic path permissions:',target,oct(p.stat().st_mode&0o777),p.stat().st_uid,p.stat().st_gid)
 print(subprocess.check_output(['id',account['username']],text=True).strip())
 for mode in ('-x','-r','-w'):
  result=subprocess.run(['runuser','-u',account['username'],'--','test',mode,'/srv/selfhost-nas/CloudData'],capture_output=True,text=True)
  print('Synthetic access probe:',mode,result.returncode,result.stderr.strip())
 raise
assert subprocess.run(['systemctl','is-active','--quiet','smbd.service']).returncode==0,'First setup did not activate its explicitly selected Samba module'
auth=ROOT/'fresh-smb.auth';auth.write_text('username = '+account['username']+'\npassword = '+account['password']+'\n');auth.chmod(0o600)
lan=subprocess.run(['smbclient','//127.0.0.1/'+account['username'],'-A',str(auth),'-c','ls'],capture_output=True)
if lan.returncode:
 (ROOT/'fresh-smb-result.log').write_bytes(lan.stdout+b'\n'+lan.stderr)
 for target in (pathlib.Path('/srv/selfhost-nas'),pathlib.Path('/srv/selfhost-nas/CloudData'),pathlib.Path('/srv/selfhost-nas/CloudData')/account['username']):
  print('Synthetic path permissions:',str(target),oct(target.stat().st_mode&0o777),target.stat().st_uid)
 raise RuntimeError('First setup did not create usable LAN credentials')
baseline(client,report)
cfg=client.request('GET','/api/settings/config')
assert cfg['app']['wizard_completed'] and not cfg['modules']['mirror_backup']['enabled']
client.request('POST','/api/services/unit/smbd.service/start',{})
assert subprocess.run(['systemctl','is-active','--quiet','nas-mirror.timer']).returncode!=0,'A one-disk setup activated an invalid mirror'
assert not pathlib.Path('/etc/selfhost-nas/setup-token').exists()
record(report,'real_fresh_application_bootstrap',{'passed':True,'fresh_application_and_private_state':True,'existing_os_packages':True,'uninvited_first_owner_refused':True,'native_pairing_required_and_consumed':True,'one_disk_wizard_and_verified_import':True,'selected_samba_started_after_commit':True,'initial_lan_credentials_worked':True,'single_disk_mirror_inactive':True,'source_original_sha256':hashlib.sha256(pathlib.Path('/home/ubuntu/previous-personal-files/personal-photo.txt').read_bytes()).hexdigest(),'limits':['Application bootstrap on an already packaged owned Ubuntu VM; earlier fresh-OS installation is separate evidence','VM snapshot restored after this fixture']})
'''
        lab.ssh(value,'sudo /opt/selfhost-nas/.venv/bin/python -c '+shlex.quote(checks),timeout=900,capture=False)
        proof=json.loads(lab.ssh(value,'sudo cat /var/lib/nas-lab-tests/report.json').stdout)['checks']['real_fresh_application_bootstrap']
    finally:
        # Keep any private installer output private; never print setup codes.
        result=lab.ssh(value,'sudo cat /var/lib/nas-lab-tests/native-node/install.log',check=False)
        if result.returncode==0:
            lab.scoped(Path(value['directory'])/('fresh-bootstrap-'+owner+'.log')).write_text(result.stdout,encoding='utf-8')
        result=lab.ssh(value,'sudo cat /var/lib/nas-lab-tests/fresh-smb-result.log',check=False)
        if result.returncode==0:
            lab.scoped(Path(value['directory'])/('fresh-bootstrap-smb-'+owner+'.log')).write_text(result.stdout,encoding='utf-8')
        lab.shutdown()
        lab.state()  # Revalidate VM UUID and explicit ownership before restore.
        lab.command([lab.VBOX,'snapshot',value['name'],'restore',snapshot],capture=False)
        # Snapshot restore can briefly hold the VirtualBox session lock.
        deadline=time.monotonic()+30
        while lab.command([lab.VBOX,'showvminfo',value['name'],'--machinereadable'],check=False).returncode:
            if time.monotonic()>deadline:raise RuntimeError('Restored VM session did not become available')
            time.sleep(1)
        lab.start()
        after=lab.ssh(value,'sudo sha256sum /etc/selfhost-nas/config.yaml /etc/selfhost-nas/.env /home/ubuntu/previous-personal-files/personal-photo.txt').stdout
        assert after==before,'Original VM state was not restored exactly'
        for name,state in activity.items():
            if state!='active':lab.ssh(value,'sudo systemctl stop '+name)
        info=lab.command([lab.VBOX,'showvminfo',value['name'],'--machinereadable']).stdout
        for key,port in (('root_disk',0),('data_disk_0',1),('data_disk_1',3)):
            found=re.search(r'^"NAS Lab SATA-'+str(port)+r'-0"="([^"]+\.vdi)"',info,re.M)
            if found:value[key]=str(lab.scoped(Path(found.group(1))))
        lab.save_state(value)
        if proof:
            proof['original_vm_state_hashes_restored']=True
            original['checks']['real_fresh_application_bootstrap']=proof
            payload=json.dumps(original)
            save='import json,pathlib; p=pathlib.Path("/var/lib/nas-lab-tests/report.json"); p.write_text('+repr(payload)+'); p.chmod(0o600)'
            lab.ssh(value,'sudo python3 -c '+shlex.quote(save))
    print('PASS: fresh application pairing, one-disk setup and writer activation; original VM restored')


if __name__=='__main__':main()
