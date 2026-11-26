#!/usr/bin/env python3
"""Exercise the host-Node installer branch only in an owned disposable VM."""
import argparse
import shlex

import vm_lab as lab


PROGRAM = r'''
import hashlib,json,os,pathlib,subprocess,sys,uuid,urllib.request
sys.path.insert(0,'/home/ubuntu/nas-source/scripts')
from lab_guest_checks import require_disposable_vm,REPORT,record
require_disposable_vm()
root=pathlib.Path('/var/lib/nas-lab-tests/native-node')
root.mkdir(mode=0o700,exist_ok=True)
for name in ('bin','lib/node_modules'):
 (root/name).mkdir(parents=True,exist_ok=True)
label='nas-lab.native-node='+uuid.uuid4().hex
image='node:22-bookworm-slim'
if subprocess.run(['docker','image','inspect',image],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode:
 subprocess.run(['docker','pull',image],check=True,timeout=900)
container=subprocess.check_output(['docker','create','--network','none','--label',label,image],text=True).strip()
try:
 subprocess.run(['docker','cp',container+':/usr/local/bin/node',str(root/'bin/node')],check=True)
 subprocess.run(['docker','cp',container+':/usr/local/lib/node_modules/npm',str(root/'lib/node_modules')],check=True)
finally:
 owned=json.loads(subprocess.check_output(['docker','inspect',container],text=True))[0]['Config']['Labels']
 key,value=label.split('=',1)
 if owned.get(key)!=value: raise RuntimeError('Container ownership mismatch')
 subprocess.run(['docker','rm',container],check=True)
os.chmod(root/'bin/node',0o755)
for name,script in (('npm','npm-cli.js'),('npx','npx-cli.js')):
 p=root/'bin'/name
 if p.is_symlink(): p.unlink()
 p.symlink_to('../lib/node_modules/npm/bin/'+script)
env=dict(os.environ,PATH=str(root/'bin')+':/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin')
version=subprocess.check_output(['node','--version'],env=env,text=True).strip()
subprocess.run(['npm','--version'],env=env,check=True)
source=pathlib.Path('/home/ubuntu/previous-personal-files/personal-photo.txt')
before=hashlib.sha256(source.read_bytes()).hexdigest()
log=root/'install.log'
with log.open('w') as output:
 result=subprocess.run(['bash','/home/ubuntu/nas-source/scripts/install.sh'],env=env,stdout=output,stderr=subprocess.STDOUT,timeout=900)
if result.returncode:
 print('\n'.join(log.read_text().splitlines()[-35:]))
 raise RuntimeError('Native Node installation failed; inspect private lab log')
assert 'Compatible Node.js not found on host' not in log.read_text()
assert hashlib.sha256(source.read_bytes()).hexdigest()==before
tests=subprocess.run(['npm','test'],cwd='/opt/selfhost-nas/frontend',env=env,capture_output=True,text=True,timeout=90)
if tests.returncode:
 print(tests.stdout[-2000:]);print(tests.stderr[-1000:]);raise RuntimeError('Native frontend request-safety tests failed')
record_tests={'passed':True,'node_version':version,'scope':'Actual request-safety test file via npm test in the installed release; fetch faults are simulated'}
dist=pathlib.Path('/opt/selfhost-nas/frontend/dist')
for p in [dist,*dist.rglob('*')]:
 mode=p.stat().st_mode
 assert mode & 0o004,p
 if p.is_dir(): assert mode & 0o001,p
paths=['/',*['/'+str(p.relative_to(dist)) for p in (dist/'assets').iterdir() if p.is_file()]]
for path in paths:
 with urllib.request.urlopen('http://127.0.0.1'+path,timeout=20) as response:
  assert response.status==200 and response.read(),path
report=json.loads(REPORT.read_text())
record(report,'native_frontend_request_safety_tests',record_tests)
record(report,'native_node_installation',{'node_version':version,'node_image_id':subprocess.check_output(['docker','image','inspect',image,'--format','{{.Id}}'],text=True).strip(),'host_npm_branch':True,'alternate_network_retry_used':'Retrying once with alternate Node network selection' in log.read_text(),'public_assets_readable':True,'http_paths_checked':paths,'original_sha256':before,'installer_sha256':hashlib.sha256(pathlib.Path('/home/ubuntu/nas-source/scripts/install.sh').read_bytes()).hexdigest()})
print('PASS: host Node installation and public asset HTTP checks')
'''


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--variant', choices=('ubuntu','debian12'), default='ubuntu')
    args = parser.parse_args()
    if args.variant == 'debian12':
        import debian_lab
        lab = debian_lab.lab
    value = lab.state()
    lab.mark_guest()
    lab.upload_source()
    lab.ssh(value,'sudo python3 -c '+shlex.quote(PROGRAM),timeout=1800,capture=False)
