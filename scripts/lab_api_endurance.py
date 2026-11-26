#!/usr/bin/env python3
"""Bounded authenticated read workload in an owned VM, not a multi-day soak."""
import argparse
import shlex
import vm_lab as lab

PROGRAM=r'''
import hashlib,json,pathlib,statistics,subprocess,sys,time
sys.path.insert(0,'/home/ubuntu/nas-source/scripts')
from lab_guest_checks import require_disposable_vm,Client,REPORT,record
require_disposable_vm()
duration=DURATION
original=pathlib.Path('/home/ubuntu/previous-personal-files/personal-photo.txt')
before=hashlib.sha256(original.read_bytes()).hexdigest()
client=Client();client.authenticate()
endpoints=('/api/auth/state','/api/system/overview','/api/storage/overview','/api/services/list','/api/backups/summary','/api/storage/protected','/api/shares/overview','/api/operations')
def processes():
 result={}
 for unit in ('selfhost-nas.service','selfhost-nas-core.service'):
  pid=int(subprocess.check_output(['systemctl','show','--property=MainPID','--value',unit],text=True))
  assert pid>0,'A management service is not running'
  rows=pathlib.Path('/proc/'+str(pid)+'/status').read_text().splitlines()
  rss=int(next(line.split()[1] for line in rows if line.startswith('VmRSS:')))
  result[unit]={'pid':pid,'rss_kib':rss}
 return result
start=processes();peak={name:row['rss_kib'] for name,row in start.items()}
counts={path:0 for path in endpoints};latencies=[];began=time.monotonic();next_progress=began+30
try:
 while time.monotonic()-began<duration:
  path=endpoints[len(latencies)%len(endpoints)]
  at=time.monotonic();result=client.request('GET',path)
  assert isinstance(result,(dict,list)),'Malformed API response'
  if path=='/api/auth/state':assert result['authenticated'] and result['role']=='owner'
  latencies.append(time.monotonic()-at);counts[path]+=1
  if len(latencies)%len(endpoints)==0:
   current=processes()
   assert all(current[name]['pid']==row['pid'] for name,row in start.items()),'Management process restarted during the read workload'
   for name,row in current.items():peak[name]=max(peak[name],row['rss_kib'])
  if time.monotonic()>=next_progress:
   print('Management read workload: '+str(len(latencies))+' successful requests',flush=True);next_progress=time.monotonic()+30
  time.sleep(.2)
 assert all(counts.values()) and hashlib.sha256(original.read_bytes()).hexdigest()==before
 final=processes()
 assert all(final[name]['pid']==row['pid'] for name,row in start.items()),'Management process changed at the end of the workload'
 for name,row in final.items():peak[name]=max(peak[name],row['rss_kib'])
 report=json.loads(REPORT.read_text())
 record(report,'extended_authenticated_management_workload' if duration>=600 else 'bounded_authenticated_management_workload',{'passed':True,'duration_seconds':round(time.monotonic()-began,2),'requests':len(latencies),'failures':0,'endpoint_counts':counts,'latency_seconds':{'median':round(statistics.median(latencies),3),'p95':round(sorted(latencies)[int((len(latencies)-1)*.95)],3),'max':round(max(latencies),3)},'processes_before':start,'processes_after':final,'peak_sampled_rss_kib':peak,'management_pids_unchanged':True,'original_sha256_unchanged':before,'scope':'Bounded repeated authenticated reads with process and file-hash checks. No retry hides failures. This is not a multi-day soak, large-library workload or hardware test.'})
except Exception as error:
 report=json.loads(REPORT.read_text());report['failure']='Bounded management workload failed: '+str(error)
 REPORT.write_text(json.dumps(report,indent=2));raise
'''

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--variant',choices=('ubuntu','debian12'),default='ubuntu')
    parser.add_argument('--seconds',type=int,default=180)
    args=parser.parse_args()
    if not 60<=args.seconds<=1800:parser.error('Duration must be 60–1800 seconds')
    if args.variant=='debian12':
        import debian_lab
        lab=debian_lab.lab
    lab.mark_guest();lab.upload_source()
    lab.ssh(lab.state(),'sudo python3 -c '+shlex.quote(PROGRAM.replace('duration=DURATION','duration='+str(args.seconds))),timeout=args.seconds+300,capture=False)
