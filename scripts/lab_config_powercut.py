#!/usr/bin/env python3
"""Cut the owned VM between proxy and Hub publication through the settings API."""
import concurrent.futures
import json
import shlex
import time

import vm_lab as lab
from lab_guest_checks import Client


def guest(value,program):
    return lab.ssh(value,'sudo /opt/selfhost-nas/.venv/bin/python -c '+shlex.quote(program),timeout=120)


def main():
    value=lab.state(); lab.mark_guest(); lab.upload_source()
    account=json.loads(lab.ssh(value,'sudo cat /var/lib/nas-lab-tests/test-account.json').stdout)
    client=Client('http://127.0.0.1:'+str(value['http_port']))
    client.request('POST','/api/auth/login',account)
    if client.request('GET','/api/operations')['needs_review']:
        raise RuntimeError('Earlier operations require review; no fault injection was started')
    client.request('POST','/api/services/unit/smbd.service/stop',{})
    cfg=client.request('GET','/api/settings/config'); modules=cfg['modules']
    body={'app_name':cfg['app']['name'],'language':cfg['app']['language'],'theme':cfg['app']['theme'],'accent':cfg['app']['accent'],
          'immich_enabled':modules['immich']['enabled'],'immich_port':modules['immich']['port'],
          'immich_ml_enabled':modules['immich']['ml_enabled'],'immich_memory_limit_mb':modules['immich']['memory_limit_mb'],
          'filebrowser_enabled':not modules['filebrowser']['enabled'],'filebrowser_base_path':modules['filebrowser']['base_path'],
          'filebrowser_port':modules['filebrowser']['backend_port'],'samba_enabled':modules['samba']['enabled'],
          'samba_shares':modules['samba']['shares'],'mirror_enabled':modules['mirror_backup']['enabled'],
          'mirror_include_pc_data':modules['mirror_backup']['include_pc_data'],'caddy_https':modules['caddy_https'],
          'custom_watch_dirs':cfg['storage']['custom_watch_dirs'],'custom_apps':cfg['custom_apps'],'reconcile_stacks':False}
    setup=r'''
import hashlib,json,os,pathlib,sys
sys.path.insert(0,'/home/ubuntu/nas-source/scripts')
from lab_guest_checks import require_disposable_vm
require_disposable_vm()
sys.path.insert(0,'/opt/selfhost-nas/backend')
from app.config import load_config
from app.services.stack_generator import render_mount_guards
paths=[pathlib.Path('/etc/selfhost-nas/config.yaml'),pathlib.Path('/etc/selfhost-nas/.env'),pathlib.Path('/etc/selfhost-nas/Caddyfile'),pathlib.Path('/etc/samba/smb.conf'),pathlib.Path('/home/ubuntu/previous-personal-files/personal-photo.txt'),*render_mount_guards(load_config())]
proof={'hashes':{str(p):hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None for p in paths},'production_data_used':False}
module=pathlib.Path('/opt/selfhost-nas/backend/app/services/storage_transaction.py')
clean=pathlib.Path('/var/lib/nas-lab-tests/config-transaction.clean.py'); clean.write_bytes(module.read_bytes()); clean.chmod(0o600)
pathlib.Path('/var/lib/nas-lab-tests/config-cut-ready').unlink(missing_ok=True)
needle="            replace(path, _decoded(entry['after']), entry['mode'])"
text=module.read_text(); assert text.count(needle)==1
injection="""
            if path == Path('/etc/selfhost-nas/Caddyfile'):
                import time
                Path('/var/lib/nas-lab-tests/config-cut-ready').write_text(record['operation_id'])
                os.sync()
                time.sleep(300)
"""
module.write_text(text.replace(needle,needle+injection)); os.sync()
print(json.dumps(proof))
'''
    proof=json.loads(guest(value,setup).stdout)
    proof_path=lab.scoped(lab.LAB/'config-powercut-proof.json'); proof_path.write_text(json.dumps(proof,indent=2))
    lab.ssh(value,'sudo systemctl restart selfhost-nas-core.service selfhost-nas.service')
    deadline=time.monotonic()+60
    while time.monotonic()<deadline:
        try: client.request('GET','/api/health'); break
        except Exception: time.sleep(1)
    pool=concurrent.futures.ThreadPoolExecutor(max_workers=1)
    request=pool.submit(client.request,'PUT','/api/settings/config',body)
    try:
        deadline=time.monotonic()+120
        while time.monotonic()<deadline:
            if lab.ssh(value,'sudo test -f /var/lib/nas-lab-tests/config-cut-ready',check=False).returncode==0: break
            if request.done(): raise RuntimeError('Settings ended before the intended checkpoint: '+repr(request.result()))
            time.sleep(1)
        else: raise RuntimeError('Settings checkpoint not reached; VM power was not cut')
        check=r'''
import hashlib,json,pathlib
expected=%r
for p,digest in expected['hashes'].items():
 actual=hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest() if pathlib.Path(p).is_file() else None
 if p=='/etc/selfhost-nas/Caddyfile': assert actual!=digest
 else: assert actual==digest,p
record=json.loads(pathlib.Path('/var/lib/selfhost-nas/storage-transaction.json').read_bytes())['record']
assert record['phase']=='prepared'
print(record['operation_id'])
'''
        proof['operation_id']=guest(value,check%proof).stdout.strip(); proof_path.write_text(json.dumps(proof,indent=2))
        lab.state(); lab.command([lab.VBOX,'controlvm',value['name'],'pause'])
        lab.command([lab.VBOX,'controlvm',value['name'],'poweroff'],capture=False)
        print('Power cut while proxy file changed and Hub settings/guards retained their old bytes',flush=True)
        try: request.result(timeout=20)
        except Exception: pass
        lab.start(); lab.upload_source()
        verify=r'''
import hashlib,json,pathlib,subprocess,sys,time
sys.path.insert(0,'/home/ubuntu/nas-source/scripts')
from lab_guest_checks import Client,REPORT,record,require_disposable_vm
require_disposable_vm()
expected=%r
for p,digest in expected['hashes'].items():
 actual=hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest() if pathlib.Path(p).is_file() else None
 assert actual==digest,p
transaction=json.loads(pathlib.Path('/var/lib/selfhost-nas/storage-transaction.json').read_bytes())['record']
assert transaction['phase']=='rolled_back' and transaction['operation_id']==expected['operation_id']
for unit in ('docker.service','smbd.service'):
 assert subprocess.run(['systemctl','is-active','--quiet',unit]).returncode!=0,unit
module=pathlib.Path('/opt/selfhost-nas/backend/app/services/storage_transaction.py')
module.write_bytes(pathlib.Path('/var/lib/nas-lab-tests/config-transaction.clean.py').read_bytes())
subprocess.run(['systemctl','restart','selfhost-nas-core.service','selfhost-nas.service'],check=True)
c=Client(); deadline=time.monotonic()+60
while True:
 try: c.request('GET','/api/health'); break
 except Exception:
  if time.monotonic()>deadline: raise
  time.sleep(1)
c.authenticate(); operation=c.request('GET','/api/operations/'+expected['operation_id'])
assert operation['status']=='interrupted' and operation['needs_review']
assert c.request('POST','/api/services/unit/smbd.service/start',{},expected=409)['code']=='operation_review_required'
c.request('POST','/api/operations/'+expected['operation_id']+'/acknowledge',{'confirmed':True})
assert c.request('GET','/api/operations/'+expected['operation_id'])['status']=='interrupted'
report=json.loads(REPORT.read_text())
record(report,'real_settings_configuration_power_cut',{'operation_id':expected['operation_id'],'old_hub_proxy_samba_and_guard_hashes_restored':True,'credentials_and_original_unchanged':True,'management_healthy':True,'data_stopped_pending_review':True,'interrupted_outcome_preserved':True})
'''
        guest(value,verify%proof)
        proof['verification_passed']=True; proof_path.write_text(json.dumps(proof,indent=2))
        print('PASS: settings API configuration recovery after real VM power loss',flush=True)
    finally:
        pool.shutdown(wait=False,cancel_futures=True)


if __name__=='__main__': main()
