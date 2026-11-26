#!/usr/bin/env python3
"""A second owned VirtualBox lab: official Debian 12, 2 vCPUs and 2 GiB RAM."""
import argparse
import hashlib
import json
import re
import shutil
import tarfile
import urllib.request
import uuid
from pathlib import Path

import vm_lab as lab

BASE = "https://cloud.debian.org/images/cloud/bookworm/latest/"
# The genericcloud kernel omits drivers needed by VirtualBox SATA/Intel NICs.
IMAGE = "debian-12-generic-amd64.tar.xz"
# Keep a distinct ownership registry and cache; the Ubuntu VM is unaffected.
lab.LAB = lab.scoped(lab.LAB / "debian12")


def prepare():
    lab.LAB.mkdir(parents=True, exist_ok=True)
    if (lab.LAB / "state.json").exists():
        lab.state()
        return
    if shutil.disk_usage(lab.LAB).free < 25 * 1024**3:
        raise RuntimeError("Keep at least 25 GiB free on the host")
    cache = lab.scoped(lab.LAB / "cache")
    cache.mkdir(exist_ok=True)
    sums = urllib.request.urlopen(BASE + "SHA512SUMS", timeout=30).read().decode()
    matched = re.search(r"^([a-f0-9]{128})\s+\*?" + re.escape(IMAGE) + "$", sums, re.M)
    if not matched:
        raise RuntimeError("Official Debian image checksum not found")
    expected = matched.group(1)
    image = cache / IMAGE
    def digest():
        with image.open("rb") as stream:
            return hashlib.file_digest(stream, "sha512").hexdigest()
    if not image.is_file() or digest() != expected:
        print("Downloading official Debian 12 cloud image", flush=True)
        temporary = cache / (IMAGE + ".part")
        with urllib.request.urlopen(BASE + IMAGE, timeout=60) as source, temporary.open("wb") as target:
            done = 0
            while block := source.read(1024**2):
                target.write(block)
                done += len(block)
                if done % (32 * 1024**2) == 0:
                    print(f"Downloaded {done // 1024**2} MiB", flush=True)
        temporary.replace(image)
        if digest() != expected:
            raise RuntimeError("Debian image checksum mismatch; nothing was imported")
    raw = cache / "debian-disk.raw"
    with tarfile.open(image, "r:xz") as archive:
        members = [member for member in archive if member.isfile() and member.name.endswith(".raw")]
        if len(members) != 1 or members[0].size > 8 * 1024**3:
            raise RuntimeError("Unexpected Debian image archive layout")
        print("Extracting only the verified raw disk into the lab cache", flush=True)
        with archive.extractfile(members[0]) as source, raw.open("wb") as target:
            shutil.copyfileobj(source, target, 4 * 1024**2)
    owner = uuid.uuid4().hex
    name = "nas-lab-debian12-" + owner[:10]
    directory = lab.scoped(lab.LAB / name)
    directory.mkdir()
    disk = directory / "os.vdi"
    lab.command([lab.VBOX, "convertfromraw", raw, disk, "--format", "VDI"], capture=False)
    lab.command([lab.VBOX, "modifymedium", "disk", disk, "--resize", "49152"], capture=False)
    lab.command([lab.VBOX, "createvm", "--name", name, "--ostype", "Debian_64", "--basefolder", directory, "--register"], capture=False)
    lab.command([lab.VBOX, "setextradata", name, "nas.lab.owner", owner])
    info = lab.command([lab.VBOX, "showvminfo", name, "--machinereadable"]).stdout
    identifier = re.search(r'^UUID="([^"]+)"', info, re.M).group(1)
    key = directory / "ssh-key"
    lab.command(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", key, "-C", "disposable-debian-lab"])
    seed = directory / "seed"
    seed.mkdir()
    cloud = {"hostname": "nas-debian-lab", "ssh_pwauth": False, "disable_root": True,
             "users": [{"name": "ubuntu", "shell": "/bin/bash", "sudo": "ALL=(ALL) NOPASSWD:ALL", "lock_passwd": True,
                        "ssh_authorized_keys": [key.with_suffix(".pub").read_text().strip()]}],
             "runcmd": [["systemctl", "enable", "--now", "ssh"]]}
    (seed / "user-data").write_text("#cloud-config\n" + json.dumps(cloud), encoding="utf-8", newline="\n")
    (seed / "meta-data").write_text(json.dumps({"instance-id": owner, "local-hostname": "nas-debian-lab"}))
    lab.command(["docker", "run", "--rm", "--mount", f"type=bind,source={seed},target=/seed", "-w", "/seed", "alpine", "sh", "-c",
                 "apk add --no-cache xorriso >/dev/null && xorriso -as mkisofs -quiet -volid cidata -joliet -rock -o seed.iso user-data meta-data"], capture=False)
    ssh, http = lab.free_port(), lab.free_port()
    while ssh == http:
        http = lab.free_port()
    lab.command([lab.VBOX, "modifyvm", name, "--memory", "2048", "--cpus", "2", "--ioapic", "on", "--nic1", "nat",
                 "--natpf1", f"lab-ssh,tcp,127.0.0.1,{ssh},,22", "--natpf1", f"lab-http,tcp,127.0.0.1,{http},,80",
                 "--clipboard", "disabled", "--draganddrop", "disabled", "--uart1", "0x3f8", "4", "--uartmode1", "file", directory / "serial.log"])
    lab.command([lab.VBOX, "storagectl", name, "--name", "NAS Lab SATA", "--add", "sata", "--controller", "IntelAhci", "--portcount", "4", "--bootable", "on"])
    for port, kind, medium in ((0, "hdd", disk), (2, "dvddrive", seed / "seed.iso")):
        lab.command([lab.VBOX, "storageattach", name, "--storagectl", "NAS Lab SATA", "--port", str(port), "--device", "0", "--type", kind, "--medium", medium])
    lab.save_state({"name": name, "uuid": identifier, "run_id": owner, "directory": str(directory), "key": str(key), "root_disk": str(disk),
                    "image_sha512": expected, "image_url": BASE + IMAGE, "ssh_port": ssh, "http_port": http, "memory_mib": 2048, "vcpus": 2})
    print("Owned Debian lab created", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "start", "upload", "ssh", "reboot", "shutdown", "add-disks"))
    parser.add_argument("remote", nargs="?", default="uname -a")
    args = parser.parse_args()
    if args.action == "prepare":
        prepare()
    elif args.action == "ssh":
        lab.ssh(lab.state(), args.remote, timeout=3600, capture=False)
    else:
        {"start": lab.start, "upload": lab.upload_source, "reboot": lab.reboot, "shutdown": lab.shutdown, "add-disks": lab.add_disks}[args.action]()
