#!/usr/bin/env python3
"""Detach only the owned synthetic data disk, verify safe boot, then reattach it."""
import shlex
from pathlib import Path

import vm_lab as lab


def verify_reconnected_data(value):
    check = """import hashlib,json,pathlib,sys
sys.path.insert(0,'/home/ubuntu/nas-source/scripts')
from lab_guest_checks import require_disposable_vm,REPORT,record
require_disposable_vm()
report=json.loads(REPORT.read_text())
expected=report['checks']['real_protected_filesystem_enrollment']['original_sha256']
live=pathlib.Path(report['checks']['real_live_pool_copy_preserved_original']['new'])
assert pathlib.Path('/mnt/nas-lab-live').is_mount()
copies=list((live/'CloudData').rglob('personal-photo.txt'))
assert copies,'Reconnected disk has no imported sample files'
for path in copies: assert hashlib.sha256(path.read_bytes()).hexdigest()==expected,str(path)
record(report,'reconnected_live_data_verified',{'sample_copies':len(copies),'sha256':expected})
"""
    lab.ssh(value, "sudo python3 -c " + shlex.quote(check), capture=False)


def main(before_reattach=None):
    value = lab.state()
    lab.mark_guest()
    disk = lab.scoped(Path(value["data_disk_1"]))
    port = value["data_port_1"]
    serial = value["data_serial_1"]
    if port != 3 or serial != "NASLABDATA0000000002" or disk.name != "data-1.vdi":
        raise RuntimeError("The disposable data disk registry does not match")
    actual = lab.command([lab.VBOX, "getextradata", value["name"], f"VBoxInternal/Devices/ahci/0/Config/Port{port}/SerialNumber"]).stdout.strip()
    if actual != "Value: " + serial:
        raise RuntimeError("The attached synthetic disk serial no longer matches")
    lab.shutdown()
    try:
        lab.command([lab.VBOX, "storageattach", value["name"], "--storagectl", "NAS Lab SATA", "--port", str(port), "--device", "0", "--type", "hdd", "--medium", "none"])
        lab.start()
        check = """import json,pathlib,subprocess,sys,time,urllib.request
sys.path.insert(0,'/home/ubuntu/nas-source/scripts')
from lab_guest_checks import require_disposable_vm,REPORT,record
require_disposable_vm()
deadline=time.monotonic()+90
while True:
 try:
  with urllib.request.urlopen('http://127.0.0.1:8090/api/health',timeout=5) as response: assert response.status==200
  break
 except Exception:
  if time.monotonic()>deadline: raise
  time.sleep(2)
for unit in ('docker.service','smbd.service'):
 assert subprocess.run(['systemctl','is-active','--quiet',unit]).returncode!=0,unit+' started without live disk'
subprocess.run(['systemctl','is-active','--quiet','selfhost-nas-proxy.service'],check=True)
subprocess.run(['systemctl','reload','selfhost-nas-proxy.service'],check=True)
with urllib.request.urlopen('http://127.0.0.1/api/health',timeout=10) as response: assert json.load(response)['status']=='ok'
with urllib.request.urlopen('http://127.0.0.1/',timeout=10) as response: assert b'<html' in response.read().lower()
pid=subprocess.check_output(['systemctl','show','-p','MainPID','--value','selfhost-nas-proxy.service'],text=True).strip()
assert int(subprocess.check_output(['ps','-o','uid=','-p',pid],text=True).strip())!=0,'Proxy is running as root'
guard=subprocess.run(['/opt/selfhost-nas/.venv/bin/python','/opt/selfhost-nas/scripts/storage_guard.py','--role','live'],capture_output=True)
assert guard.returncode!=0,'Guard accepted a missing disk'
assert not list(pathlib.Path('/mnt/nas-lab-live').glob('SelfHost-NAS-*/CloudData/*')),'Files appeared on fallback root'
report=json.loads(REPORT.read_text())
record(report,'real_missing_live_disk_with_management_available',{'api_backend_healthy':True,'docker_and_samba_blocked':True,'no_fallback_root_writes':True,'dashboard_proxy_available':True,'proxy_reload_without_docker':True,'proxy_runs_as_root':False})
"""
        lab.ssh(value, "sudo python3 -c " + shlex.quote(check), timeout=240, capture=False)
        if before_reattach is not None:
            before_reattach()
    finally:
        lab.shutdown()
        lab.state()
        lab.command([lab.VBOX, "storageattach", value["name"], "--storagectl", "NAS Lab SATA", "--port", str(port), "--device", "0", "--type", "hdd", "--medium", disk])
        lab.start()
    lab.ssh(value, "curl -fsS http://127.0.0.1/api/health && sudo sha256sum /home/ubuntu/previous-personal-files/personal-photo.txt", capture=False)
    verify_reconnected_data(value)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", action="store_true")
    args = parser.parse_args()
    main((lambda: lab.command(["node", lab.REPO / "scripts/lab_browser_check.cjs", "missing-disk"], capture=False, timeout=180)) if args.browser else None)
