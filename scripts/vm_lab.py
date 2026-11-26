#!/usr/bin/env python3
"""Create an isolated Ubuntu VirtualBox lab, never reuse an existing user VM.

Images/keys stay in the ignored .nas-lab directory. No host disk passthrough,
shared directories, bridged adapters or production NAS credentials are used.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import tarfile
import time
import urllib.request
import uuid
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
LAB = (REPO / ".nas-lab").resolve()
VBOX = Path(os.environ.get("VBOX_MANAGE", r"C:\Program Files\Oracle\VirtualBox\VBoxManage.exe"))
IMAGE_URL = "https://cloud-images.ubuntu.com/releases/noble/release/"
IMAGE_NAME = "ubuntu-24.04-server-cloudimg-amd64.ova"


def command(argv, *, timeout=600, capture=True, check=True):
    result = subprocess.run([str(item) for item in argv], capture_output=capture, text=True, timeout=timeout)
    if check and result.returncode:
        raise RuntimeError(f"Command failed ({result.returncode}): {argv[0:3]}\n{result.stderr or ''}")
    return result


def scoped(path: Path) -> Path:
    resolved = path.resolve()
    if not resolved.is_relative_to(LAB) or resolved == LAB:
        raise ValueError("Laboratory path escaped its dedicated root")
    return resolved


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def save_state(state):
    path = scoped(LAB / "state.json")
    path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")


def state():
    value = json.loads(scoped(LAB / "state.json").read_text())
    if not value["name"].startswith("nas-lab-") or value["directory"] != str(scoped(Path(value["directory"]))):
        raise ValueError("Invalid laboratory ownership marker")
    info = command([VBOX, "showvminfo", value["name"], "--machinereadable"]).stdout
    if f'UUID="{value["uuid"]}"' not in info:
        raise ValueError("VM identity no longer matches the lab registry")
    marker = command([VBOX, "getextradata", value["name"], "nas.lab.owner"]).stdout.strip()
    if marker != f'Value: {value["run_id"]}':
        raise ValueError("Refusing to operate on a VM without the matching lab marker")
    return value


def download_image():
    cache = scoped(LAB / "cache")
    cache.mkdir(parents=True, exist_ok=True)
    request = urllib.request.Request(IMAGE_URL + "SHA256SUMS", headers={"User-Agent": "SelfHostNAS-DisposableLab/1"})
    with urllib.request.urlopen(request, timeout=30) as response:
        sums = response.read().decode()
    match = re.search(rf"^([a-f0-9]{{64}})\s+\*?{re.escape(IMAGE_NAME)}$", sums, re.M)
    if not match:
        raise RuntimeError("Official image checksum was not found")
    expected = match.group(1)
    image = scoped(cache / IMAGE_NAME)
    def digest(path):
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()
    if image.is_file() and digest(image) == expected:
        return image, expected
    temporary = scoped(cache / (IMAGE_NAME + ".part"))
    print("Downloading official Ubuntu 24.04 OVA", flush=True)
    request = urllib.request.Request(IMAGE_URL + IMAGE_NAME, headers={"User-Agent": "SelfHostNAS-DisposableLab/1"})
    with urllib.request.urlopen(request, timeout=60) as response, temporary.open("wb") as output:
        done, reported = 0, 0
        while block := response.read(1024**2):
            output.write(block)
            done += len(block)
            if done - reported >= 32 * 1024**2:
                reported = done
                print(f"Downloaded {done // 1024**2} MiB", flush=True)
    if digest(temporary) != expected:
        raise RuntimeError("Image checksum mismatch; the image was not imported")
    os.replace(temporary, image)
    (cache / "image-proof.json").write_text(json.dumps({"url": IMAGE_URL + IMAGE_NAME, "sha256": expected}, indent=2))
    return image, expected


def prepare():
    LAB.mkdir(parents=True, exist_ok=True)
    if (LAB / "state.json").exists():
        print(json.dumps(state(), indent=2))
        return
    if shutil.disk_usage(LAB).free < 25 * 1024**3:
        raise RuntimeError("Keep at least 25 GiB free on the host before creating the lab")
    image, checksum = download_image()
    run_id = uuid.uuid4().hex
    name = "nas-lab-ubuntu-" + run_id[:10]
    directory = scoped(LAB / name)
    directory.mkdir()
    print("Importing a new VM; existing user VMs are not modified", flush=True)
    command([VBOX, "import", image, "--options", "importtovdi", "--vsys", "0", "--vmname", name,
             "--basefolder", directory, "--memory", "6144", "--cpus", "4"], capture=False)
    command([VBOX, "setextradata", name, "nas.lab.owner", run_id])
    info = command([VBOX, "showvminfo", name, "--machinereadable"]).stdout
    identifier = re.search(r'^UUID="([^"]+)"', info, re.M).group(1)
    ssh_port, http_port = free_port(), free_port()
    while ssh_port == http_port:
        http_port = free_port()
    value = {"name": name, "uuid": identifier, "run_id": run_id, "directory": str(directory),
             "image_sha256": checksum, "ssh_port": ssh_port, "http_port": http_port}
    save_state(value)
    disk_match = re.search(r'^"[^"\n]+-\d+-\d+"="([^"]+\.vdi)"', info, re.M)
    if not disk_match:
        raise RuntimeError("Imported root disk could not be identified; no disk was resized")
    root_disk = scoped(Path(disk_match.group(1)))
    command([VBOX, "modifymedium", "disk", root_disk, "--resize", "49152"], capture=False)
    key = scoped(directory / "ssh-key")
    command(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", key, "-C", "disposable-nas-lab"])
    seed = scoped(directory / "seed")
    seed.mkdir()
    public = key.with_suffix(".pub").read_text().strip()
    (seed / "user-data").write_text("#cloud-config\nhostname: nas-disposable-lab\nssh_pwauth: false\ndisable_root: true\nssh_authorized_keys:\n  - " + public + "\nruncmd:\n  - [systemctl, enable, --now, ssh]\nfinal_message: NAS_LAB_CLOUD_INIT_FINISHED\n", encoding="utf-8", newline="\n")
    (seed / "meta-data").write_text(f"instance-id: {run_id}\nlocal-hostname: nas-disposable-lab\n", encoding="utf-8", newline="\n")
    command(["docker", "run", "--rm", "--mount", f"type=bind,source={seed},target=/seed", "-w", "/seed", "alpine", "sh", "-c",
             "apk add --no-cache xorriso >/dev/null && xorriso -as mkisofs -quiet -volid cidata -joliet -rock -o seed.iso user-data meta-data"], capture=False)
    command([VBOX, "modifyvm", name, "--nic1", "nat", "--nic2", "none", "--natpf1", f"lab-ssh,tcp,127.0.0.1,{ssh_port},,22",
             "--natpf1", f"lab-http,tcp,127.0.0.1,{http_port},,80", "--clipboard", "disabled", "--draganddrop", "disabled",
             "--uart1", "0x3f8", "4", "--uartmode1", "file", directory / "serial.log"])
    command([VBOX, "storagectl", name, "--name", "NAS Lab SATA", "--add", "sata", "--controller", "IntelAhci", "--portcount", "4", "--bootable", "off"])
    command([VBOX, "storageattach", name, "--storagectl", "NAS Lab SATA", "--port", "2", "--device", "0", "--type", "dvddrive", "--medium", seed / "seed.iso"])
    value["root_disk"] = str(root_disk)
    value["key"] = str(key)
    save_state(value)
    print(json.dumps(value, indent=2), flush=True)


def ssh(value, remote, *, timeout=600, capture=True, check=True):
    return command(["ssh", "-i", scoped(Path(value["key"])), "-p", str(value["ssh_port"]), "-o", "BatchMode=yes", "-o", "ConnectTimeout=5",
                    "-o", "StrictHostKeyChecking=accept-new", "-o", f'UserKnownHostsFile={scoped(Path(value["directory"]) / "known-hosts")}',
                    "ubuntu@127.0.0.1", remote], timeout=timeout, capture=capture, check=check)


def start():
    value = state()
    info = command([VBOX, "showvminfo", value["name"], "--machinereadable"]).stdout
    if 'VMState="running"' not in info:
        command([VBOX, "startvm", value["name"], "--type", "headless"], capture=False)
    deadline = time.monotonic() + 600
    last_report = 0
    while time.monotonic() < deadline:
        try:
            result = ssh(value, "echo NAS_LAB_SSH_READY", timeout=10, check=False)
        except subprocess.TimeoutExpired:
            result = subprocess.CompletedProcess([], 255, "", "SSH not ready")
        if result.returncode == 0:
            print(result.stdout, flush=True)
            ssh(value, "cloud-init status --wait --long; uname -a; cat /etc/os-release; df -h /", capture=False)
            mark_guest()
            return
        if time.monotonic() - last_report >= 20:
            print("Waiting for the new guest to finish booting...", flush=True)
            last_report = time.monotonic()
        time.sleep(3)
    raise RuntimeError("Guest SSH did not become ready; inspect the laboratory serial/VBox logs")


def mark_guest():
    value = state()
    guest_id = ssh(value, "sudo cat /sys/class/dmi/id/product_uuid").stdout.strip().lower()
    host_id = uuid.UUID(value["uuid"])
    # Older VirtualBox/SMBIOS versions expose the first UUID fields in little
    # endian order. Accept only the two representations of this owned VM.
    expected = {str(host_id), str(uuid.UUID(bytes_le=host_id.bytes))}
    if guest_id not in expected or ssh(value, "systemd-detect-virt --vm").stdout.strip() != "oracle":
        raise RuntimeError("Refusing to authorize an unexpected guest")
    marker = json.dumps({"run_id": value["run_id"], "vm_uuid": guest_id, "vbox_uuid": value["uuid"]})
    ssh(value, "printf '%s' '" + marker + "' | sudo tee /etc/nas-disposable-lab >/dev/null && sudo chmod 600 /etc/nas-disposable-lab")
    print("Disposable guest DMI identity verified", flush=True)


def reboot():
    value = state()
    previous = ssh(value, "cat /proc/sys/kernel/random/boot_id").stdout.strip()
    result = ssh(value, "sudo systemctl reboot", check=False)
    if result.returncode not in (0, 255):
        raise RuntimeError("Guest reboot request failed")
    deadline = time.monotonic() + 300
    reported = 0
    while time.monotonic() < deadline:
        try:
            result = ssh(value, "cat /proc/sys/kernel/random/boot_id", timeout=10, check=False)
        except subprocess.TimeoutExpired:
            result = subprocess.CompletedProcess([], 255, "", "SSH not ready")
        if result.returncode == 0 and result.stdout.strip() != previous:
            print("A different kernel boot ID was observed", flush=True)
            start()
            return
        if time.monotonic() - reported >= 20:
            print("Waiting for the test guest to reboot...", flush=True)
            reported = time.monotonic()
        time.sleep(2)
    raise RuntimeError("A new guest boot was not observed")


def shutdown():
    value = state()
    info = command([VBOX, "showvminfo", value["name"], "--machinereadable"]).stdout
    if 'VMState="poweroff"' in info or 'VMState="aborted"' in info:
        return
    result = ssh(value, "sudo systemctl poweroff", check=False)
    if result.returncode not in (0, 255):
        raise RuntimeError("Clean lab shutdown was rejected")
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        info = command([VBOX, "showvminfo", value["name"], "--machinereadable"]).stdout
        if 'VMState="poweroff"' in info:
            return
        time.sleep(1)
    raise RuntimeError("Guest did not shut down cleanly")


def add_disks():
    value = state()
    shutdown()
    if "baseline_snapshot" not in value:
        snapshot = "nas-lab-installed-" + value["run_id"][:8]
        command([VBOX, "snapshot", value["name"], "take", snapshot, "--description", "Synthetic single-disk install and reboot passed"], capture=False)
        value["baseline_snapshot"] = snapshot
        save_state(value)
    info = command([VBOX, "showvminfo", value["name"], "--machinereadable"]).stdout
    scsi = re.search(r'^"SCSI-0-0"="([^"]+\.vdi)"', info, re.M)
    if scsi:
        root = scoped(Path(scsi.group(1)))
        # A new AHCI controller can take BIOS disk priority over the imported
        # SCSI controller. Keep the OS explicitly on AHCI port 0 before adding
        # nonbootable lab disks, rather than depending on BIOS fallback order.
        existing = re.search(r'^"NAS Lab SATA-0-0"="([^"]+\.vdi)"', info, re.M)
        if existing:
            raise RuntimeError("Unexpected disk occupies the reserved OS port")
        command([VBOX, "storageattach", value["name"], "--storagectl", "SCSI", "--port", "0", "--device", "0", "--type", "hdd", "--medium", "none"])
        command([VBOX, "storageattach", value["name"], "--storagectl", "NAS Lab SATA", "--port", "0", "--device", "0", "--type", "hdd", "--medium", root])
        command([VBOX, "setextradata", value["name"], "VBoxInternal/Devices/ahci/0/Config/Port0/SerialNumber"])
        value["root_disk"] = str(root)
    command([VBOX, "storagectl", value["name"], "--name", "NAS Lab SATA", "--bootable", "on"])
    for index, port in ((0, 1), (1, 3)):
        disk = scoped(Path(value["directory"]) / f"data-{index}.vdi")
        serial = f"NASLABDATA{index + 1:010d}"
        if not disk.exists():
            command([VBOX, "createmedium", "disk", "--filename", disk, "--size", "12288", "--format", "VDI"], capture=False)
        command([VBOX, "storageattach", value["name"], "--storagectl", "NAS Lab SATA", "--port", str(port), "--device", "0", "--type", "hdd", "--medium", disk])
        command([VBOX, "setextradata", value["name"], f"VBoxInternal/Devices/ahci/0/Config/Port{port}/SerialNumber", serial])
        value[f"data_disk_{index}"] = str(disk)
        value[f"data_serial_{index}"] = serial
        value[f"data_port_{index}"] = port
        save_state(value)
    start()


def restore_baseline():
    value = state()
    snapshot = value.get("baseline_snapshot", "")
    if snapshot != "nas-lab-installed-" + value["run_id"][:8]:
        raise RuntimeError("The owned baseline snapshot is not recorded")
    # Export only the synthetic, nonsecret report before reverting the OS disk.
    report = ssh(value, "sudo cat /var/lib/nas-lab-tests/report.json").stdout
    scoped(Path(value["directory"]) / "before-baseline-restore.json").write_text(report)
    shutdown()
    command([VBOX, "snapshot", value["name"], "restore", snapshot], capture=False)
    # VBox can briefly return E_ACCESSDENIED after finishing the restore while
    # it releases the session. Do not mistake that for a boot or image fault.
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        result = command([VBOX, "showvminfo", value["name"], "--machinereadable"], check=False)
        if result.returncode == 0:
            break
        time.sleep(1)
    state()
    add_disks()


def upload_source():
    value = state()
    target = scoped(Path(value["directory"]) / "source.tar.gz")
    allowed = ["backend", "frontend/src", "frontend/public", "frontend/tests", "scripts", "deploy", ".github",
               "frontend/package.json", "frontend/package-lock.json", "frontend/tsconfig.json", "frontend/vite.config.ts", "frontend/index.html",
               "README.md", "config.example.yaml", ".env.example", ".gitattributes"]
    excluded = {".git", ".venv", "node_modules", "__pycache__", ".pytest_cache", ".nas-lab", "data", "logs"}
    with tarfile.open(target, "w:gz") as archive:
        for raw in allowed:
            path = REPO / raw
            if not path.exists():
                continue
            def files():
                if path.is_file():
                    yield path
                    return
                for parent, directories, names in os.walk(path, followlinks=False):
                    directories[:] = [name for name in directories if name not in excluded and not (Path(parent) / name).is_symlink()]
                    for name in names:
                        yield Path(parent) / name
            for child in files():
                relative = child.relative_to(REPO)
                if child.is_symlink() or not child.is_file() or any(part in excluded for part in relative.parts):
                    continue
                if child.name.startswith(".env") and child.name != ".env.example" or child.name == "config.yaml" or child.name.endswith((".local.yaml", ".pyc")):
                    continue
                archive.add(child, arcname=relative.as_posix(), recursive=False)
    command(["scp", "-i", scoped(Path(value["key"])), "-P", str(value["ssh_port"]), "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
             "-o", f'UserKnownHostsFile={scoped(Path(value["directory"]) / "known-hosts")}', target, "ubuntu@127.0.0.1:source.tar.gz"], capture=False)
    ssh(value, "mkdir -p /home/ubuntu/nas-source && tar -xzf /home/ubuntu/source.tar.gz -C /home/ubuntu/nas-source && echo SOURCE_READY", capture=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "start", "reboot", "shutdown", "add-disks", "restore-baseline", "mark", "upload", "ssh"))
    parser.add_argument("remote", nargs="?", default="uname -a")
    args = parser.parse_args()
    if args.action == "prepare":
        prepare()
    elif args.action == "start":
        start()
    elif args.action == "mark":
        mark_guest()
    elif args.action == "reboot":
        reboot()
    elif args.action == "shutdown":
        shutdown()
    elif args.action == "add-disks":
        add_disks()
    elif args.action == "restore-baseline":
        restore_baseline()
    elif args.action == "upload":
        upload_source()
    else:
        ssh(state(), args.remote, timeout=3600, capture=False)
