#!/usr/bin/env python3
"""Container-only periodic real backup/recovery regression profile."""
import argparse
import datetime
import hashlib
import json
import math
import os
from pathlib import Path
import signal
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET


class ContinuityError(RuntimeError):
    """A paused virtual clock or wall-clock correction invalidates this run."""


def validate_elapsed(active_seconds, wall_seconds, tolerance=120):
    # WSL/VM monotonic time can stop during host sleep. Scheduler-delay checks
    # alone then miss a pause: compare the two clocks as well.
    if active_seconds<0 or wall_seconds<0 or abs(wall_seconds-active_seconds)>tolerance:
        raise ContinuityError('Wall-clock and active elapsed time diverged; host sleep, Docker suspension or a clock correction may have interrupted the profile')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--hours',type=float,default=48)
    parser.add_argument('--interval',type=int,default=900)
    args=parser.parse_args()
    if not Path('/.dockerenv').exists() or not 0<args.hours<=168 or not 180<=args.interval<=3600:
        parser.error('Requires the dedicated Docker fixture and bounded duration/cadence')
    root=Path('/workspace');output=Path('/artifacts/status.json')
    def fingerprints():
        files=sorted([*(root/'backend/app').rglob('*.py'),*(root/'backend/tests').rglob('*.py'),root/'backend/requirements.lock',root/'scripts/backup_mirror.py',root/'scripts/soak_runner.py'])
        return {str(path.relative_to(root)):hashlib.sha256(path.read_bytes()).hexdigest() for path in files}
    started=time.monotonic();started_wall=time.time();duration=args.hours*3600
    required=max(1,math.ceil(duration/args.interval));baseline=fingerprints()
    state={'state':'running','phase':'starting','started_at_utc':datetime.datetime.fromtimestamp(started_wall,datetime.timezone.utc).isoformat(),'requested_hours':args.hours,'interval_seconds':args.interval,'required_rounds':required,'completed_rounds':0,'passed_test_executions':0,'source_sha256':baseline,'recent_rounds':[],'production_data_used':False,'clock_drift_tolerance_seconds':120,'limits':['Periodic real Restic/rsync/tar tests on synthetic temporary files; physical mounts/systemd writer boundaries are stubbed','A completed profile is not a statistical 99 percent reliability claim','Wall/active-clock divergence beyond 120 seconds, delayed rounds, source changes or insufficient rounds invalidate completion']}
    def ensure_continuity():
        validate_elapsed(time.monotonic()-started,time.time()-started_wall)
    def save():
        state['updated_at_utc']=datetime.datetime.now(datetime.timezone.utc).isoformat()
        state['elapsed_seconds']=round(time.monotonic()-started,2)
        state['wall_elapsed_seconds']=round(time.time()-started_wall,2)
        state['clock_drift_seconds']=round(state['wall_elapsed_seconds']-state['elapsed_seconds'],2)
        temp=output.with_suffix('.tmp')
        with temp.open('w') as handle:
            json.dump(state,handle,indent=2);handle.flush();os.fsync(handle.fileno())
        os.replace(temp,output)
    def interrupted(*_):
        state.update(state='interrupted',phase='stopped',error='The test process was stopped before the profile completed');save()
        raise SystemExit(2)
    signal.signal(signal.SIGTERM,interrupted);signal.signal(signal.SIGINT,interrupted)
    next_start=started
    try:
        save()
        while time.monotonic()-started<duration:
            ensure_continuity()
            if fingerprints()!=baseline:raise RuntimeError('Source changed during the profile; results cannot be combined across revisions')
            now=time.monotonic()
            if now-next_start>180:raise RuntimeError('Scheduled test round was delayed; host or Docker may have been suspended')
            began=now;state['phase']='running_tests';save()
            with tempfile.TemporaryDirectory(prefix='nas-soak-',dir='/tmp') as folder:
                folder=Path(folder);xml=folder/'results.xml'
                command=['python','-m','pytest','-q','-p','no:cacheprovider','--basetemp='+str(folder/'tests'),'--junitxml='+str(xml),'tests/test_encrypted_backup.py','tests/test_mirror_status.py','tests/test_mirror_cycles.py','tests/test_operation_clock.py','tests/test_soak_continuity.py']
                result=subprocess.run(command,cwd=root/'backend',capture_output=True,text=True,timeout=600)
                if result.returncode:
                    state['last_failure_output']=(result.stdout+result.stderr)[-16000:]
                    raise RuntimeError('Backup/recovery regression round failed')
                suite=ET.parse(xml).getroot().find('testsuite')
                count=int(suite.attrib['tests'])
                if count<1 or any(int(suite.attrib[key]) for key in ('failures','errors','skipped')):
                    raise RuntimeError('A regression round failed, errored or skipped required cases')
            if fingerprints()!=baseline:raise RuntimeError('Source changed while tests were running')
            ensure_continuity()
            state['completed_rounds']+=1;state['passed_test_executions']+=count
            state['recent_rounds']=(state['recent_rounds']+[{'round':state['completed_rounds'],'tests':count,'duration_seconds':round(time.monotonic()-began,2)}])[-24:]
            state['phase']='waiting';save()
            print('PASS: soak round '+str(state['completed_rounds'])+' ('+str(count)+' tests)',flush=True)
            next_start=began+args.interval
            while time.monotonic()<min(next_start,started+duration):
                time.sleep(min(30,max(0,min(next_start,started+duration)-time.monotonic())))
                ensure_continuity();save()
        ensure_continuity()
        if state['completed_rounds']<required:raise RuntimeError('Too few scheduled rounds completed; elapsed wall time does not establish coverage')
        state.update(state='succeeded',phase='complete');save()
    except ContinuityError as error:
        state.update(state='interrupted',phase='stopped',error=str(error));save()
        raise SystemExit(2) from error
    except Exception as error:
        state.update(state='failed',phase='stopped',error=str(error));save();raise


if __name__=='__main__':main()
