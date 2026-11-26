#!/usr/bin/env python3
"""Power-cut only the owned lab VM during an API copy of synthetic sparse data."""
import json
import shlex
import sys
import time
import uuid

import vm_lab as lab
from lab_guest_checks import Client


def main():
    value = lab.state()
    lab.mark_guest()
    fixture_id = uuid.uuid4().hex
    source = "/home/ubuntu/powercut-source-" + fixture_id
    size = 8 * 1024**3
    setup = """import os, pathlib, sys
sys.path.insert(0, '/home/ubuntu/nas-source/scripts')
from lab_guest_checks import require_disposable_vm
require_disposable_vm()
p=pathlib.Path(%r); p.mkdir(mode=0o700)
with (p/'synthetic-zero-file.bin').open('xb') as f:
 f.truncate(%d); f.flush(); os.fsync(f.fileno())
fd=os.open(p, os.O_DIRECTORY); os.fsync(fd); os.close(fd)
fd=os.open(p.parent, os.O_DIRECTORY); os.fsync(fd); os.close(fd)
""" % (source, size)
    lab.ssh(value, "sudo python3 -c " + shlex.quote(setup))
    lab.ssh(value, "sudo sync")
    account = json.loads(lab.ssh(value, "sudo cat /var/lib/nas-lab-tests/test-account.json").stdout)
    client = Client(f'http://127.0.0.1:{value["http_port"]}')
    client.request("POST", "/api/auth/login", account)
    cfg = client.request("GET", "/api/settings/config")
    live = cfg["storage"]["live_path"]
    if not live.startswith("/mnt/nas-lab-live/SelfHost-NAS-"):
        raise RuntimeError("Live storage does not match the synthetic lab fixture")
    client.request("POST", "/api/services/unit/smbd.service/stop", {})
    payload = {"source": source, "destination_parent": live + "/CloudData", "folder_name": "Interrupted-" + fixture_id}
    plan = client.request("POST", "/api/storage/transfer/preview", payload)
    started = client.request("POST", "/api/storage/transfer/start", {**payload, "version": plan["version"], "confirmed": True})
    identifier = started["operation_id"]
    proof = {"operation_id": identifier, "source": source, "size": size, "destination": plan["destination"], "production_data_used": False}
    proof_path = lab.scoped(lab.LAB / "powercut-proof.json")
    proof_path.write_text(json.dumps(proof, indent=2))
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        status = client.request("GET", f"/api/operations/{identifier}")
        if status["status"] != "running":
            raise RuntimeError("Copy ended before fault injection; this is not a power-cut test")
        if status["phase"] == "copying_files":
            lab.state()  # Recheck VBox UUID and ownership immediately before power control.
            lab.command([lab.VBOX, "controlvm", value["name"], "pause"])
            lab.command([lab.VBOX, "controlvm", value["name"], "poweroff"], capture=False)
            proof["cut_observed_phase"] = status["phase"]
            proof_path.write_text(json.dumps(proof, indent=2))
            print("Owned VM powered off during copying_files", flush=True)
            break
        time.sleep(0.05)
    else:
        raise RuntimeError("Copying phase not observed; no power control was performed")
    lab.start()
    # Test tooling itself may have been in the guest page cache when power was
    # cut. Re-upload it before verifying; never rewrite application data.
    lab.upload_source()
    verify(value, proof)


def verify(value, proof):
    identifier, source, size = proof["operation_id"], proof["source"], proof["size"]
    check = """import hashlib,json,pathlib,sys,time
sys.path.insert(0, '/home/ubuntu/nas-source/scripts')
from lab_guest_checks import Client,REPORT,record,require_disposable_vm
require_disposable_vm()
c=Client(); c.authenticate()
identifier=%r
state=c.request('GET','/api/operations/'+identifier)
assert state['status']=='interrupted' and state['needs_review'],state
import subprocess
for unit in ('docker.service','smbd.service'):
 assert subprocess.run(['systemctl','is-active','--quiet',unit]).returncode!=0,unit+' resumed before owner review'
blocked=c.request('POST','/api/services/unit/smbd.service/start',{},expected=409)
assert blocked.get('code')=='operation_review_required',blocked
p=pathlib.Path(%r)/'synthetic-zero-file.bin'
assert p.stat().st_size==%d
with p.open('rb') as f: actual=hashlib.file_digest(f,'sha256').hexdigest()
h=hashlib.sha256(); block=bytes(1024**2)
for _ in range(%d): h.update(block)
assert actual==h.hexdigest(), 'Original changed after power cut'
destination=pathlib.Path(%r)
assert state.get('result') is None,'Interrupted copy published a successful result'
c.request('POST','/api/operations/'+identifier+'/acknowledge',{'confirmed':True})
reviewed=c.request('GET','/api/operations/'+identifier)
assert reviewed['status']=='interrupted' and not reviewed['needs_review']
subprocess.run(['systemctl','reset-failed','docker.service','smbd.service'],check=True)
subprocess.run(['systemctl','start','docker.service'],check=True)
report=json.loads(REPORT.read_text())
record(report,'real_vm_power_cut_during_copy',{'operation_id':identifier,'status':reviewed['status'],'source_sha256':actual,'source_bytes':p.stat().st_size,'review_block_observed':True,'boot_writers_blocked_until_review':True,'management_available_during_review':True,'owner_review_does_not_mark_success':True})
""" % (identifier, source, size, size // 1024**2, proof["destination"])
    lab.ssh(value, "sudo python3 -c " + shlex.quote(check), timeout=600, capture=False)
    proof["verification_passed"] = True
    lab.scoped(lab.LAB / "powercut-proof.json").write_text(json.dumps(proof, indent=2))


if __name__ == "__main__":
    if sys.argv[1:] == ["--verify-only"]:
        lab.upload_source()
        verify(lab.state(), json.loads(lab.scoped(lab.LAB / "powercut-proof.json").read_text()))
    elif sys.argv[1:]:
        raise SystemExit("Usage: lab_powercut.py [--verify-only]")
    else:
        main()
