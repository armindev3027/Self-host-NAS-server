#!/usr/bin/env python3
"""Export only nonsecret synthetic lab reports and public source fingerprints."""
import argparse
import datetime
import hashlib
import json
import re
import shlex
import subprocess
from pathlib import Path

import vm_lab as lab


def export(variant):
    if variant == "debian12":
        import debian_lab
        controller = debian_lab.lab
    else:
        controller = lab
    value = controller.state()
    result = json.loads(controller.ssh(value, "sudo cat /var/lib/nas-lab-tests/report.json").stdout)
    if result.get("failure"):
        raise RuntimeError("The latest lab phase failed; resolve it before exporting passing evidence")
    info = controller.command([controller.VBOX, "showvminfo", value["name"], "--machinereadable"]).stdout
    system = controller.ssh(value, "cat /etc/os-release; uname -r").stdout
    files = sorted({str(path.relative_to(controller.REPO)).replace('\\','/')
                    for base,patterns in (('backend/app',('*.py',)),('frontend/src',('*.ts','*.tsx','*.css')),('deploy/systemd',('*.service','*.timer')))
                    for pattern in patterns for path in (controller.REPO/base).rglob(pattern)}
                   | {'scripts/'+name for name in ('backup_mirror.py','build_frontend.sh','install.sh','install_ports.py','install_check.py','install_recovery.py','proxy_migration.py','storage_guard.py','storage_recovery.py','setup_pairing.py','samba_recovery.py','host_recovery.py','recovery_ownership.py','recovery_accounts.py','recovery_credentials.py','recovery_activation.py','samba_policy.py','restore_samba_policy.py')}
                   | {'backend/requirements.lock','frontend/package.json','frontend/package-lock.json','deploy/Caddyfile.template','deploy/docker-compose.yml','config.example.yaml'})
    program = "import hashlib,json,pathlib; root=pathlib.Path('/opt/selfhost-nas'); files=" + repr(files) + "; print(json.dumps({name:hashlib.sha256((root/name).read_bytes()).hexdigest() for name in files if (root/name).is_file()}))"
    installed = json.loads(controller.ssh(value, "python3 -c " + shlex.quote(program)).stdout)
    recovery = "import hashlib,json,pathlib,subprocess; p=pathlib.Path('/usr/local/lib/selfhost-nas/install_recovery.py'); print(json.dumps({'helper_sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'activation':json.loads(subprocess.check_output(['python3',str(p),'status'],text=True))} if p.is_file() else {'activation':{'phase':'not-installed'}}))"
    recovery = json.loads(controller.ssh(value, "sudo python3 -c " + shlex.quote(recovery)).stdout)
    storage_program = "import hashlib,json,pathlib,sys; sys.path.insert(0,'/usr/local/lib/selfhost-nas'); p=pathlib.Path('/usr/local/lib/selfhost-nas/storage_transaction.py'); " + "import storage_transaction as t; print(json.dumps({'helper_sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'status':t.public_status()}))"
    if controller.ssh(value, "sudo test -f /usr/local/lib/selfhost-nas/storage_transaction.py", check=False).returncode == 0:
        recovery['storage_configuration'] = json.loads(controller.ssh(value, "sudo python3 -c " + shlex.quote(storage_program)).stdout)
    git_commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=controller.REPO, text=True).strip()
    result.update(git_commit=git_commit,
                  recorded_at_utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),
                  environment={"os_release_and_kernel": system.strip(), "architecture": "x86_64", "virtualizer": "VirtualBox 7.0.18",
                               "memory_mib": int(re.search(r"^memory=(\d+)", info, re.M).group(1)), "vcpus": int(re.search(r"^cpus=(\d+)", info, re.M).group(1)),
                               "os_disk_gib": 48, "network": "NAT; host SSH/HTTP forwarding bound to loopback only", "production_nas_contacted": False,
                               "official_image_url": value.get("image_url", lab.IMAGE_URL + lab.IMAGE_NAME),
                               "official_image_checksum": value.get("image_sha512", value.get("image_sha256"))},
                  installed_source_sha256=installed,
                  independent_install_recovery=recovery,
                  workspace_source_sha256_at_export={name:hashlib.sha256((controller.REPO/name).read_bytes()).hexdigest() for name in files},
                  limits=["Synthetic data only; production NAS untouched", "Hard VM power cut does not reproduce all physical controller/cache failures",
                          "Ubuntu and Debian showed virtual SMP boot/timing anomalies in this VirtualBox/Hyper-V environment; final reboot checks used one vCPU",
                          "No ARM64 hardware validation", "Immich application recovery is recorded separately and does not test cross-version migrations",
                          "Browser smoke coverage is recorded separately and is not complete accessibility/mobile workflow testing"])
    result["all_selected_installed_files_match_workspace"] = installed == result["workspace_source_sha256_at_export"]
    path = controller.REPO / "docs/validation" / ("debian-vm.json" if variant == "debian12" else "ubuntu-vm.json")
    path.write_text(json.dumps(result, indent=2) + "\n")
    print(f"Exported {len(result['checks'])} recorded checks to {path.name}; no credentials exported")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("variant", choices=("ubuntu", "debian12"))
    export(parser.parse_args().variant)
