#!/usr/bin/env python3
"""Cut power in the owned VM after the old app moves, before the new app exists."""
import json
import shlex
import time
import uuid

import vm_lab as lab
from lab_guest_checks import Client


def main():
    value = lab.state()
    lab.mark_guest()
    lab.upload_source()
    unit = "nas-lab-install-cut-" + uuid.uuid4().hex[:10]
    account = json.loads(lab.ssh(value, "sudo cat /var/lib/nas-lab-tests/test-account.json").stdout)
    client = Client(f'http://127.0.0.1:{value["http_port"]}')
    client.request("POST", "/api/auth/login", account)
    if client.request("GET", "/api/operations")["needs_review"]:
        raise RuntimeError("Another operation needs review; refusing to start this fault injection")
    before_program = """import hashlib,json,pathlib
paths=['/etc/selfhost-nas/config.yaml','/etc/selfhost-nas/.env','/home/ubuntu/previous-personal-files/personal-photo.txt']
print(json.dumps({'hashes':{p:hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest() for p in paths},'old_release_id':pathlib.Path('/opt/selfhost-nas/.nas-release-id').read_text().strip()}))
"""
    proof = json.loads(lab.ssh(value, "sudo python3 -c " + shlex.quote(before_program)).stdout)
    proof.update(production_data_used=False, scenario="old directory moved; candidate not yet placed")
    path = lab.scoped(lab.LAB / "install-powercut-proof.json")
    path.write_text(json.dumps(proof, indent=2))
    patch = """import pathlib,sys
sys.path.insert(0,'/home/ubuntu/nas-source/scripts')
from lab_guest_checks import require_disposable_vm
require_disposable_vm()
checkpoint=pathlib.Path('/var/lib/nas-lab-tests/install-cut-ready');checkpoint.unlink(missing_ok=True)
p=pathlib.Path('/home/ubuntu/nas-source/scripts/install_recovery.py')
text=p.read_text();needle='        self._phase(record, "old_moved")'
assert text.count(needle)==1
injection='''
        # Disposable-VM-only checkpoint, injected by the host test harness.
        import sys
        sys.path.insert(0, '/home/ubuntu/nas-source/scripts')
        from lab_guest_checks import require_disposable_vm
        require_disposable_vm()
        Path('/var/lib/nas-lab-tests/install-cut-ready').write_text('old_moved')
        os.sync()
        time.sleep(300)
'''
p.write_text(text.replace(needle,needle+injection))
"""
    lab.ssh(value, "sudo python3 -c " + shlex.quote(patch))
    try:
        lab.ssh(value, "sudo systemd-run --collect --unit=" + unit + " /bin/bash /home/ubuntu/nas-source/scripts/install.sh", capture=False)
        deadline = time.monotonic() + 600
        while time.monotonic() < deadline:
            ready = lab.ssh(value, "sudo test -f /var/lib/nas-lab-tests/install-cut-ready", timeout=15, check=False)
            if ready.returncode == 0:
                status = json.loads(lab.ssh(value, "sudo python3 /usr/local/lib/selfhost-nas/install_recovery.py status").stdout)
                if status["phase"] != "old_moved" or lab.ssh(value, "test ! -e /opt/selfhost-nas", check=False).returncode:
                    raise RuntimeError("The intended missing-application-directory checkpoint was not reached")
                proof.update(operation_id=status["operation_id"], activation_id=status["id"])
                path.write_text(json.dumps(proof, indent=2))
                lab.state()
                lab.command([lab.VBOX, "controlvm", value["name"], "pause"])
                lab.command([lab.VBOX, "controlvm", value["name"], "poweroff"], capture=False)
                print("Power cut with /opt/selfhost-nas absent and the original retained in its recorded previous directory", flush=True)
                break
            time.sleep(2)
        else:
            raise RuntimeError("Installer did not reach the checkpoint; no power cut was performed")
        lab.start()
        lab.upload_source()  # Restore clean test/source files, never application data.
        verify(value, proof)
        # Bootstrap copied the injected activate checkpoint into the independent
        # helper. Replace it with clean source after verification as well.
        lab.ssh(value, "sudo python3 /home/ubuntu/nas-source/scripts/install_recovery.py bootstrap && sudo systemctl daemon-reload")
        proof["verification_passed"] = True
        path.write_text(json.dumps(proof, indent=2))
    finally:
        # If SSH is available, restore the injected source even after a failed
        # assertion. The retained candidate/permanent helper stay for diagnosis.
        try:
            lab.upload_source()
        except Exception:
            pass


def verify(value, proof):
    check = """import hashlib,json,pathlib,subprocess,sys,time
sys.path.insert(0,'/home/ubuntu/nas-source/scripts')
from lab_guest_checks import Client,REPORT,record,require_disposable_vm
require_disposable_vm()
expected=%r
for raw,digest in expected['hashes'].items(): assert hashlib.sha256(pathlib.Path(raw).read_bytes()).hexdigest()==digest,raw
assert pathlib.Path('/opt/selfhost-nas/.nas-release-id').read_text().strip()==expected['old_release_id']
status=json.loads(subprocess.check_output(['python3','/usr/local/lib/selfhost-nas/install_recovery.py','status'],text=True))
assert status['id']==expected['activation_id'] and status['phase']=='rolled_back',status
c=Client()
deadline=time.monotonic()+90
while True:
 try:
  assert c.request('GET','/api/health')['status']=='ok'
  break
 except Exception:
  if time.monotonic()>deadline: raise
  time.sleep(2)
c.authenticate()
operation=c.request('GET','/api/operations/'+expected['operation_id'])
assert operation['status']=='interrupted' and operation['needs_review'],operation
for unit in ('docker.service','smbd.service'):
 assert subprocess.run(['systemctl','is-active','--quiet',unit]).returncode!=0,unit+' resumed automatically'
blocked=c.request('POST','/api/services/unit/smbd.service/start',{},expected=409)
assert blocked.get('code')=='operation_review_required',blocked
c.request('POST','/api/operations/'+expected['operation_id']+'/acknowledge',{'confirmed':True})
reviewed=c.request('GET','/api/operations/'+expected['operation_id'])
assert reviewed['status']=='interrupted' and not reviewed['needs_review']
subprocess.run(['systemctl','reset-failed','selfhost-nas-install-recovery.service','docker.service','smbd.service'],check=True)
subprocess.run(['systemctl','start','docker.service'],check=True)
report=json.loads(REPORT.read_text())
record(report,'real_power_cut_between_release_renames',{'activation_id':expected['activation_id'],'operation_id':expected['operation_id'],'old_release_restored':True,'private_config_credentials_and_original_unchanged':True,'management_healthy_after_boot':True,'data_stopped_until_owner_review':True,'operation_remains_interrupted':True})
""" % proof
    lab.ssh(value, "sudo python3 -c " + shlex.quote(check), timeout=300, capture=False)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify-only", action="store_true")
    parser.add_argument("--variant", choices=("ubuntu", "debian12"), default="ubuntu")
    args = parser.parse_args()
    if args.variant == "debian12":
        import debian_lab
        lab = debian_lab.lab
    if args.verify_only:
        lab.upload_source()
        verify(lab.state(), json.loads(lab.scoped(lab.LAB / "install-powercut-proof.json").read_text()))
    else:
        main()
