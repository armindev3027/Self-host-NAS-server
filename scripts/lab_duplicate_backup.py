#!/usr/bin/env python3
"""Real concurrent backup submissions and late retry in the owned Ubuntu VM."""
import shlex
import vm_lab as lab

PROGRAM=r'''
import concurrent.futures,hashlib,json,pathlib,secrets,sys,threading,time,urllib.error,urllib.request
sys.path.insert(0,'/home/ubuntu/nas-source/scripts')
from lab_guest_checks import require_disposable_vm,Client,ROOT,REPORT,record
require_disposable_vm()
c=Client();c.authenticate()
c.request('POST','/api/services/unit/smbd.service/stop',{})
sample=pathlib.Path('/home/ubuntu/previous-personal-files/personal-photo.txt')
original=hashlib.sha256(sample.read_bytes()).hexdigest()
parent=pathlib.Path('/mnt/nas-lab-backup');assert parent.is_mount()
name='Concurrent-Encrypted-'+secrets.token_hex(8)
password=secrets.token_urlsafe(32)
base={'parent':str(parent),'name':name,'encrypted':True}
plan=c.request('POST','/api/backups/external/preview',base)
payload={**base,'version':plan['version'],'confirmed':True,'password':password,'password_confirm':password,'confirmed_key_saved':True}
jar=next(handler.cookiejar for handler in c.opener.handlers if hasattr(handler,'cookiejar'))
cookie='; '.join(item.name+'='+item.value for item in jar)
gate=threading.Barrier(2)
def submit():
 request=urllib.request.Request('http://127.0.0.1/api/backups/external/start',data=json.dumps(payload).encode(),method='POST',headers={'Content-Type':'application/json','X-Requested-With':'SelfHostNAS','Cookie':cookie})
 gate.wait(timeout=10)
 try:
  with urllib.request.urlopen(request,timeout=180) as response:return response.status,json.loads(response.read())
 except urllib.error.HTTPError as error:return error.code,json.loads(error.read())
with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
 responses=list(pool.map(lambda _:submit(),range(2)))
assert sorted(status for status,_ in responses)==[200,409],[(status,body.get('code')) for status,body in responses]
assert next(body for status,body in responses if status==409)['code']=='operation_busy'
identifier=next(body for status,body in responses if status==200)['operation_id']
completed=c.wait(identifier)
assert completed['status']=='succeeded' and completed['result']['verified'] and completed['result']['encrypted']
bundle=pathlib.Path(plan['destination']);locator=bundle/'NAS-ENCRYPTED.json'
before=locator.read_bytes()
# A delayed replay is a newly accepted asynchronous request, but must end as
# failed rather than overwrite or reuse the already completed destination.
replay=c.request('POST','/api/backups/external/start',payload)
deadline=time.monotonic()+60
while True:
 failed=c.request('GET','/api/operations/'+replay['operation_id'])
 if failed['status']!='running':break
 if time.monotonic()>deadline:raise RuntimeError('Late replay did not reach a terminal status')
 time.sleep(.1)
assert failed['status']=='failed' and failed.get('result') is None,failed
assert locator.read_bytes()==before
verified=c.request('POST','/api/backups/external/verify',{'source':str(bundle),'encrypted':True,'password':password})
assert verified['verified']
assert hashlib.sha256(sample.read_bytes()).hexdigest()==original
report=json.loads(REPORT.read_text())
record(report,'real_concurrent_external_backup_submissions',{'passed':True,'simultaneous_requests':2,'one_accepted_and_one_busy_refused':True,'accepted_operation_verified':True,'late_replay_status':'failed','completed_locator_unchanged':True,'original_repository_still_verifies':True,'original_sample_sha256_unchanged':original,'limits':['Real local HTTP/worker/Restic on synthetic VM data','This proves exclusion and overwrite refusal, not a general idempotency-key protocol']})
'''

if __name__=='__main__':
    lab.mark_guest();lab.upload_source()
    lab.ssh(lab.state(),'sudo /opt/selfhost-nas/.venv/bin/python -c '+shlex.quote(PROGRAM),timeout=900,capture=False)
