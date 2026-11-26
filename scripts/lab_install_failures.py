#!/usr/bin/env python3
"""Package/build failure preservation and foreign-listener checks in the owned VM."""
import shlex
import vm_lab as lab

PROGRAM = r'''
import hashlib,json,os,pathlib,socket,subprocess,sys,time,urllib.request,uuid
sys.path.insert(0,'/home/ubuntu/nas-source/scripts')
from lab_guest_checks import require_disposable_vm,ROOT,REPORT,record
require_disposable_vm()
root=ROOT/('install-failures-'+uuid.uuid4().hex[:10]);root.mkdir(mode=0o700)
def snapshot():
 paths=['/etc/selfhost-nas/config.yaml','/etc/selfhost-nas/.env','/etc/selfhost-nas/Caddyfile','/etc/samba/smb.conf','/opt/selfhost-nas/.nas-release-id','/opt/selfhost-nas/backend/app/gateway.py','/home/ubuntu/previous-personal-files/personal-photo.txt']
 return {name:hashlib.sha256(pathlib.Path(name).read_bytes()).hexdigest() for name in paths}
def healthy():
 with urllib.request.urlopen('http://127.0.0.1/api/health',timeout=10) as r:assert r.status==200
healthy();before=snapshot();report=json.loads(REPORT.read_text())
node='/var/lib/nas-lab-tests/native-node/bin'
for name,code in [('apt-get',79),('npm',78)]:
 shim=root/name;shim.mkdir()
 executable=shim/name
 executable.write_text('#!/bin/sh\necho "Intentional disposable-lab failure" >&2\nexit '+str(code)+'\n');executable.chmod(0o700)
 env={**os.environ,'PATH':str(shim)+':'+node+':/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin'}
 with (root/(name+'.log')).open('w') as log:
  result=subprocess.run(['bash','/home/ubuntu/nas-source/scripts/install.sh'],env=env,stdout=log,stderr=subprocess.STDOUT,timeout=900)
 assert result.returncode==code,(name,result.returncode)
 assert snapshot()==before,name
 healthy()
 record(report,'real_installer_'+('package_failure' if name=='apt-get' else 'frontend_build_failure'),{'injected_exit':code,'previous_release_and_private_files_unchanged':True,'management_available':True,'original_sha256':before['/home/ubuntu/previous-personal-files/personal-photo.txt']})
# An application reusing the stopped NAS port must not be killed or accepted
# merely because /opt/selfhost-nas exists.
subprocess.run(['systemctl','stop','selfhost-nas.service'],check=True)
listener=None
try:
 listener=subprocess.Popen([sys.executable,'-m','http.server','8090','--bind','127.0.0.1'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
 for _ in range(30):
  try:
   with socket.create_connection(('127.0.0.1',8090),timeout=1):break
  except OSError:time.sleep(.1)
 with (root/'foreign-port.log').open('w') as log:
  result=subprocess.run(['bash','/home/ubuntu/nas-source/scripts/install.sh'],stdout=log,stderr=subprocess.STDOUT,timeout=30)
 assert result.returncode!=0 and listener.poll() is None
 assert snapshot()==before
 record(report,'real_unowned_control_listener_refused',{'foreign_listener_left_running':True,'no_release_or_configuration_change':True})
finally:
 if listener is not None:
  listener.terminate();listener.wait(timeout=10)
 subprocess.run(['systemctl','reset-failed','selfhost-nas.service'],check=True)
 subprocess.run(['systemctl','start','selfhost-nas.service'],check=True)
 for _ in range(40):
  try:healthy();break
  except OSError:time.sleep(.25)
 healthy()
assert snapshot()==before
print('PASS: package/build failures and unrelated control listener preservation')
'''

if __name__=='__main__':
    lab.mark_guest();lab.upload_source()
    lab.ssh(lab.state(),'sudo python3 -c '+shlex.quote(PROGRAM),timeout=2400,capture=False)
