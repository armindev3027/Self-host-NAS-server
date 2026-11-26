#!/usr/bin/env python3
"""Hard-cut only the owned VM while Restic writes generated encrypted data."""
import json
import secrets
import shlex
import time
import uuid
import vm_lab as lab
from lab_guest_checks import Client


def guest(value,program,timeout=300):
    return lab.ssh(value,'sudo /opt/selfhost-nas/.venv/bin/python -c '+shlex.quote(program),timeout=timeout)


def main():
    value=lab.state();lab.mark_guest();lab.upload_source()
    owner=uuid.uuid4().hex
    setup=r'''
import hashlib,json,os,pathlib,sys
sys.path.insert(0,'/home/ubuntu/nas-source/scripts')
from lab_guest_checks import require_disposable_vm
require_disposable_vm()
sys.path.insert(0,'/opt/selfhost-nas/backend')
from app.config import load_config
cfg=load_config();live=pathlib.Path(cfg.storage.live_path)
assert str(live).startswith('/mnt/nas-lab-live/SelfHost-NAS-') and live.parent.is_mount()
assert pathlib.Path('/mnt/nas-lab-backup').is_mount()
cloud=live/'CloudData'
assert sum(p.stat().st_size for p in cloud.rglob('*') if p.is_file())<128*1024**2,'Earlier synthetic fixtures exceed the bounded test size'
root=cloud/('Lab-ResticCut-'+OWNER);root.mkdir(mode=0o700)
target=root/'generated-random.bin';digest=hashlib.sha256()
with target.open('xb') as output:
 for _ in range(64):
  block=os.urandom(4*1024**2);output.write(block);digest.update(block)
 output.flush();os.fsync(output.fileno())
target.chmod(0o600)
for path in (root,cloud):
 fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY);os.fsync(fd);os.close(fd)
print(json.dumps({'path':str(target),'sha256':digest.hexdigest(),'bytes':target.stat().st_size}))
'''.replace('OWNER',repr(owner))
    proof=json.loads(guest(value,setup).stdout)
    lab.ssh(value,'sudo sync')
    account=json.loads(lab.ssh(value,'sudo cat /var/lib/nas-lab-tests/test-account.json').stdout)
    client=Client('http://127.0.0.1:'+str(value['http_port']))
    client.request('POST','/api/auth/login',account)
    if client.request('GET','/api/operations')['needs_review']:
        raise RuntimeError('An earlier operation needs review; no fault was injected')
    client.request('POST','/api/services/unit/smbd.service/stop',{})
    payload={'parent':'/mnt/nas-lab-backup','name':'Interrupted-Encrypted-'+owner,'encrypted':True}
    password=secrets.token_urlsafe(32)
    plan=client.request('POST','/api/backups/external/preview',payload)
    started=client.request('POST','/api/backups/external/start',{**payload,'version':plan['version'],'confirmed':True,'password':password,'password_confirm':password,'confirmed_key_saved':True})
    identifier=started['operation_id'];proof.update(operation_id=identifier,destination=plan['destination'],production_data_used=False)
    saved=lab.scoped(lab.LAB/('encrypted-powercut-'+owner+'.json'))
    saved.write_text(json.dumps(proof,indent=2),encoding='utf-8')
    probe=r'''
import json,pathlib
bundle=pathlib.Path(DESTINATION)
active=False
for p in pathlib.Path('/proc').glob('[0-9]*/cmdline'):
 try:
  argv=p.read_bytes().split(b'\0')
  active=active or bool(argv and argv[0].endswith(b'/restic') and b'backup' in argv)
 except (OSError,PermissionError):pass
packs=sum(p.stat().st_size for p in (bundle/'repository/data').rglob('*') if p.is_file())
print(json.dumps({'active_restic_backup':active,'encrypted_pack_bytes':packs}))
'''.replace('DESTINATION',repr(plan['destination']))
    deadline=time.monotonic()+120
    while time.monotonic()<deadline:
        status=client.request('GET','/api/operations/'+identifier)
        if status['status']!='running':raise RuntimeError('Backup ended before a write-phase cut; no power loss claimed')
        if status['phase']=='encrypting_external_backup':
            observed=json.loads(guest(value,probe).stdout)
            if observed['active_restic_backup'] and observed['encrypted_pack_bytes']>0:
                lab.state()
                lab.command([lab.VBOX,'controlvm',value['name'],'pause'])
                lab.command([lab.VBOX,'controlvm',value['name'],'poweroff'],capture=False)
                proof.update(cut_phase=status['phase'],observed=observed)
                saved.write_text(json.dumps(proof,indent=2),encoding='utf-8')
                print('Owned VM powered off while Restic backup had written encrypted packs',flush=True)
                break
        time.sleep(.05)
    else:raise RuntimeError('Active encrypted-pack writing was not observed; no power cut performed')
    lab.start();lab.upload_source()
    verify=r'''
import hashlib,json,pathlib,sys
sys.path.insert(0,'/home/ubuntu/nas-source/scripts')
from lab_guest_checks import Client,REPORT,record,require_disposable_vm,encrypted_roundtrip
require_disposable_vm()
proof=PROOF
target=pathlib.Path(proof['path'])
with target.open('rb') as source:actual=hashlib.file_digest(source,'sha256').hexdigest()
assert actual==proof['sha256'] and target.stat().st_size==proof['bytes'],'Generated original changed after power cut'
c=Client();c.authenticate()
state=c.request('GET','/api/operations/'+proof['operation_id'])
assert state['status']=='interrupted' and state.get('result') is None,state
assert not (pathlib.Path(proof['destination'])/'NAS-ENCRYPTED.json').exists(),'Partial repository published a complete locator'
if state['needs_review']:
 c.request('POST','/api/operations/'+proof['operation_id']+'/acknowledge',{'confirmed':True})
assert c.request('GET','/api/operations/'+proof['operation_id'])['status']=='interrupted'
refused=c.request('POST','/api/backups/external/verify',{'source':proof['destination'],'encrypted':True,'password':'synthetic missing locator passphrase'},expected=400)
assert 'NAS-ENCRYPTED.json' in refused.get('detail',''),'Partial backup refusal was not caused by its missing completion locator'
c.request('POST','/api/backups/external/preview',{'parent':'/mnt/nas-lab-backup','name':pathlib.Path(proof['destination']).name,'encrypted':True},expected=400)
encrypted_roundtrip(c,json.loads(REPORT.read_text()))
with target.open('rb') as source:assert hashlib.file_digest(source,'sha256').hexdigest()==actual
report=json.loads(REPORT.read_text())
record(report,'real_vm_power_cut_during_encrypted_backup',{'passed':True,'operation_id':proof['operation_id'],'cut_phase':proof['cut_phase'],'active_restic_backup_and_pack_bytes_observed':proof['observed'],'source_bytes':proof['bytes'],'source_sha256_unchanged':actual,'journal_status':'interrupted','no_success_result':True,'partial_repository_verification_refused':True,'partial_destination_reuse_refused':True,'fresh_backup_and_staged_recovery_after_restart_passed':True,'limits':['Hard VM cut, not physical controller/cache power loss','Generated 256 MiB file plus earlier synthetic data; no real phone library']})
# Remove only this generated source fixture after its hash and fresh recovery
# have been verified. Partial and recovered destinations remain for review.
assert target.name=='generated-random.bin' and target.parent.name.startswith('Lab-ResticCut-')
target.unlink();target.parent.rmdir()
'''.replace('PROOF',repr(proof))
    lab.ssh(value,'sudo /opt/selfhost-nas/.venv/bin/python -c '+shlex.quote(verify),timeout=1200,capture=False)
    proof['verification_passed']=True;saved.write_text(json.dumps(proof,indent=2),encoding='utf-8')
    print('PASS: encrypted write power cut, partial-repository refusal and fresh backup/recovery',flush=True)


if __name__=='__main__':main()
