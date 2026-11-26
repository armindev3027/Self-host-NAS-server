#!/usr/bin/env python3
"""Start/inspect an owned, isolated multi-day Docker backup regression job."""
import argparse
import datetime
import json
from pathlib import Path
import uuid
import vm_lab as lab

ROOT=lab.LAB/'reliability-soak'
REGISTRY=ROOT/'active.json'


def inspect(value):
    row=json.loads(lab.command(['docker','inspect',value['container_id']]).stdout)[0]
    labels=row['Config']['Labels'] or {}
    if labels.get('nas-lab.soak')!=value['run_id']:
        raise RuntimeError('Container ownership mismatch')
    return row


def status():
    value=json.loads(REGISTRY.read_text(encoding='utf-8'));row=inspect(value)
    path=lab.scoped(Path(value['directory']))/'status.json'
    report=json.loads(path.read_text(encoding='utf-8')) if path.exists() else {'state':'starting'}
    report['container_running']=row['State']['Running'];report['container_exit_code']=row['State']['ExitCode']
    if 'started_at_utc' in report and 'updated_at_utc' in report:
        wall=(datetime.datetime.fromisoformat(report['updated_at_utc'])-datetime.datetime.fromisoformat(report['started_at_utc'])).total_seconds()
        drift=wall-report.get('elapsed_seconds',0)
        report['observed_clock_drift_seconds']=round(drift,2)
        report['checkpoint_age_seconds']=round((datetime.datetime.now(datetime.timezone.utc)-datetime.datetime.fromisoformat(report['updated_at_utc'])).total_seconds(),2)
        if report['state']=='running' and abs(drift)>report.get('clock_drift_tolerance_seconds',120):
            report.update(state='continuity_unconfirmed',error='Wall-clock and active elapsed time differ; this is not a confirmed continuous profile')
    if not row['State']['Running'] and report['state'] in ('starting','running'):
        report.update(state='interrupted',error='Container stopped without recording completion')
    if report['state']=='succeeded' and (row['State']['Running'] or row['State']['ExitCode']!=0):
        report.update(state='finalizing' if row['State']['Running'] else 'failed')
    print(json.dumps({key:val for key,val in report.items() if key not in ('source_sha256','last_failure_output')},indent=2))
    return report


def start(hours,interval):
    if REGISTRY.exists():
        previous=json.loads(REGISTRY.read_text(encoding='utf-8'))
        if inspect(previous)['State']['Running']:raise RuntimeError('An owned soak is already running; inspect it instead of starting a duplicate')
    owner=uuid.uuid4().hex;directory=lab.scoped(ROOT/owner);directory.mkdir(parents=True)
    image=json.loads(lab.command(['docker','image','inspect','selfhost-nas-reliability:20261122']).stdout)[0]['Id']
    argv=['docker','run','-d','--name','nas-lab-soak-'+owner[:12],'--label','nas-lab.soak='+owner,'--network','none','--read-only','--memory','2g','--cpus','1','--pids-limit','256','--mount','type=bind,source='+str(lab.REPO)+',target=/workspace,readonly','--mount','type=bind,source='+str(directory)+',target=/artifacts','--tmpfs','/tmp:size=512m','--tmpfs','/limited:size=8m','-e','NAS_TEST_LIMITED_DIR=/limited','-e','NAS_TEST_READONLY_DIR=/workspace',image,'python','/workspace/scripts/soak_runner.py','--hours',str(hours),'--interval',str(interval)]
    identifier=lab.command(argv).stdout.strip()
    value={'run_id':owner,'container_id':identifier,'directory':str(directory),'image_id':image}
    REGISTRY.write_text(json.dumps(value,indent=2)+'\n',encoding='utf-8')
    print('Started owned '+str(hours)+'-hour regression profile; status: python scripts/lab_soak.py status')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=('start','status'))
    parser.add_argument('--hours',type=float,default=48)
    parser.add_argument('--interval',type=int,default=900)
    args=parser.parse_args()
    if not 0<args.hours<=168 or not 180<=args.interval<=3600:parser.error('Invalid bounded duration/cadence')
    if args.action=='start':start(args.hours,args.interval)
    else:status()
