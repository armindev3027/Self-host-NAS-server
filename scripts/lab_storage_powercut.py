#!/usr/bin/env python3
"""Hard-cut the owned Ubuntu VM between Samba and role-config publication."""
import concurrent.futures
import json
import shlex
import time
import uuid

import vm_lab as lab
from lab_guest_checks import Client


def guest(value, program):
    return lab.ssh(value, 'sudo /opt/selfhost-nas/.venv/bin/python -c ' + shlex.quote(program), timeout=120)


def main():
    value = lab.state()
    lab.mark_guest()
    lab.upload_source()
    account = json.loads(lab.ssh(value, 'sudo cat /var/lib/nas-lab-tests/test-account.json').stdout)
    client = Client('http://127.0.0.1:' + str(value['http_port']))
    client.request('POST', '/api/auth/login', account)
    if client.request('GET', '/api/operations')['needs_review']:
        raise RuntimeError('Review earlier lab operations before this fault drill')
    client.request('POST', '/api/services/unit/smbd.service/stop', {})
    suffix = uuid.uuid4().hex[:10]
    setup = r'''
import hashlib,json,os,pathlib,sys
sys.path.insert(0,'/home/ubuntu/nas-source/scripts')
from lab_guest_checks import require_disposable_vm
require_disposable_vm()
sys.path.insert(0,'/opt/selfhost-nas/backend')
from app.config import load_config,get_config_path
from app.services.samba_manager import get_smb_conf_path
from app.services.stack_generator import render_mount_guards
cfg=load_config(); old=pathlib.Path(cfg.storage.live_path)
assert str(old).startswith('/mnt/nas-lab-live/SelfHost-NAS-') and old.parent.is_mount()
target=old.parent/('SelfHost-NAS-crash-'+%r); target.mkdir(mode=0o700)
paths=[get_config_path(),get_smb_conf_path(),pathlib.Path('/etc/selfhost-nas/.env'),*render_mount_guards(cfg)]
files=[p for p in old.rglob('*') if p.is_file()]
assert sum(p.stat().st_size for p in files)<64*1024**2,'Use a small synthetic fixture only'
proof={'old':str(old),'target':str(target),'hashes':{str(p):hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None for p in paths},'source_hashes':{str(p.relative_to(old)):hashlib.sha256(p.read_bytes()).hexdigest() for p in files},'production_data_used':False}
module=pathlib.Path('/opt/selfhost-nas/backend/app/services/storage_transaction.py')
clean=pathlib.Path('/var/lib/nas-lab-tests/storage-transaction.clean.py')
clean.write_bytes(module.read_bytes()); clean.chmod(0o600)
checkpoint=pathlib.Path('/var/lib/nas-lab-tests/storage-cut-ready'); checkpoint.unlink(missing_ok=True)
text=module.read_text(); needle="            replace(path, _decoded(entry['after']), entry['mode'])"
assert text.count(needle)==1
injection="""
            if path == Path('/etc/samba/smb.conf'):
                import time
                Path('/var/lib/nas-lab-tests/storage-cut-ready').write_text(record['operation_id'])
                os.sync()
                time.sleep(300)
"""
module.write_text(text.replace(needle,needle+injection))
os.sync()
print(json.dumps(proof))
''' % suffix
    proof = json.loads(guest(value, setup).stdout)
    proof_path = lab.scoped(lab.LAB / 'storage-powercut-proof.json')
    proof_path.write_text(json.dumps(proof, indent=2))
    lab.ssh(value, 'sudo systemctl restart selfhost-nas-core.service selfhost-nas.service')
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        try:
            client.request('GET', '/api/health')
            break
        except Exception:
            time.sleep(1)
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
    request = pool.submit(client.request, 'POST', '/api/storage/assign-role',
                          {'role': 'live', 'mount_path': proof['target'], 'migrate_existing': True})
    try:
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            ready = lab.ssh(value, 'sudo test -f /var/lib/nas-lab-tests/storage-cut-ready', check=False)
            if ready.returncode == 0:
                break
            if request.done():
                raise RuntimeError('Migration ended before the cut checkpoint: ' + repr(request.result()))
            time.sleep(1)
        else:
            raise RuntimeError('No storage checkpoint reached; no VM power cut was performed')
        check = r'''
import hashlib,json,pathlib
expected=%r
record=json.loads(pathlib.Path('/var/lib/selfhost-nas/storage-transaction.json').read_text())['record']
assert record['phase']=='prepared'
for p,digest in expected['hashes'].items():
 actual=hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest() if pathlib.Path(p).is_file() else None
 if p=='/etc/samba/smb.conf': assert actual!=digest
 else: assert actual==digest,p
print(record['operation_id'])
''' % proof
        proof['operation_id'] = guest(value, check).stdout.strip()
        proof_path.write_text(json.dumps(proof, indent=2))
        lab.state()  # Recheck exact registered VM identity before power control.
        lab.command([lab.VBOX, 'controlvm', value['name'], 'pause'])
        lab.command([lab.VBOX, 'controlvm', value['name'], 'poweroff'], capture=False)
        print('Power cut after Samba changed while role settings and startup guards still held their old bytes', flush=True)
        try:
            request.result(timeout=20)
        except Exception:
            pass  # A disconnected interrupted request must not be reported successful.
        lab.start()
        lab.upload_source()
        verify = r'''
import hashlib,json,pathlib,subprocess,sys,time
sys.path.insert(0,'/home/ubuntu/nas-source/scripts')
from lab_guest_checks import Client,REPORT,record,require_disposable_vm
require_disposable_vm()
expected=%r
for p,digest in expected['hashes'].items():
 actual=hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest() if pathlib.Path(p).is_file() else None
 assert actual==digest,p
for relative,digest in expected['source_hashes'].items():
 for base in ('old','target'):
  assert hashlib.sha256((pathlib.Path(expected[base])/relative).read_bytes()).hexdigest()==digest,(base,relative)
transaction=json.loads(pathlib.Path('/var/lib/selfhost-nas/storage-transaction.json').read_text())['record']
assert transaction['phase']=='rolled_back' and transaction['operation_id']==expected['operation_id']
for unit in ('docker.service','smbd.service'):
 assert subprocess.run(['systemctl','is-active','--quiet',unit]).returncode!=0,unit
subprocess.run(['systemctl','is-active','--quiet','selfhost-nas-storage-recovery.service'],check=True)
# Only the disposable installed test module was patched; restore its clean bytes.
module=pathlib.Path('/opt/selfhost-nas/backend/app/services/storage_transaction.py')
module.write_bytes(pathlib.Path('/var/lib/nas-lab-tests/storage-transaction.clean.py').read_bytes())
subprocess.run(['systemctl','restart','selfhost-nas-core.service','selfhost-nas.service'],check=True)
c=Client()
deadline=time.monotonic()+60
while True:
 try:
  c.request('GET','/api/health'); break
 except Exception:
  if time.monotonic()>deadline: raise
  time.sleep(1)
c.authenticate()
operation=c.request('GET','/api/operations/'+expected['operation_id'])
assert operation['status']=='interrupted' and operation['needs_review']
blocked=c.request('POST','/api/services/unit/smbd.service/start',{},expected=409)
assert blocked['code']=='operation_review_required'
c.request('POST','/api/operations/'+expected['operation_id']+'/acknowledge',{'confirmed':True})
assert c.request('GET','/api/operations/'+expected['operation_id'])['status']=='interrupted'
report=json.loads(REPORT.read_text())
record(report,'real_power_cut_between_storage_config_files',{'operation_id':expected['operation_id'],'old_configuration_samba_guards_and_credentials_restored':True,'original_and_verified_candidate_hashes_match':True,'management_healthy':True,'data_stopped_pending_review':True,'operation_remains_interrupted':True,'source_files':len(expected['source_hashes'])})
'''
        guest(value, verify % proof)
        proof['verification_passed'] = True
        proof_path.write_text(json.dumps(proof, indent=2))
        print('PASS: durable storage configuration recovery after real VM power loss', flush=True)
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


if __name__ == '__main__':
    main()
