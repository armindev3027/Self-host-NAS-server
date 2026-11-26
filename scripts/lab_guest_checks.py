#!/usr/bin/env python3
"""Real host integration checks, strictly restricted to a marked disposable VM."""
from __future__ import annotations

import argparse
import hashlib
import http.cookiejar
import json
import os
import secrets
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path("/var/lib/nas-lab-tests")
REPORT = ROOT / "report.json"


def require_disposable_vm():
    if os.geteuid() != 0:
        raise RuntimeError("Run with sudo inside the disposable VM")
    marker = json.loads(Path("/etc/nas-disposable-lab").read_text())
    identifier = Path("/sys/class/dmi/id/product_uuid").read_text().strip().lower()
    if identifier != marker["vm_uuid"].lower() or len(marker["run_id"]) != 32:
        raise RuntimeError("VM ownership marker does not match its DMI identity")
    kind = subprocess.check_output(["systemd-detect-virt", "--vm"], text=True).strip()
    if kind != "oracle":
        raise RuntimeError("These checks require the dedicated VirtualBox lab")
    ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    return marker


class Client:
    def __init__(self, base_url="http://127.0.0.1"):
        self.base_url = base_url
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def request(self, method, path, body=None, expected=200):
        encoded = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(self.base_url + path, data=encoded, method=method,
                                        headers={"Content-Type": "application/json", "X-Requested-With": "SelfHostNAS"})
        try:
            with self.opener.open(request, timeout=180) as response:
                status, content = response.status, response.read()
        except urllib.error.HTTPError as error:
            status, content = error.code, error.read()
        if status != expected:
            raise RuntimeError(f"{method} {path}: expected {expected}, got {status}: {content.decode(errors='replace')[:800]}")
        return json.loads(content)

    def authenticate(self):
        credentials = ROOT / "test-account.json"
        state = self.request("GET", "/api/auth/state")
        if not state["initialized"]:
            account = {"username": "labowner", "password": secrets.token_urlsafe(24)}
            credentials.write_text(json.dumps(account))
            credentials.chmod(0o600)
            pairing={"setup_token":Path('/etc/selfhost-nas/setup-token').read_text().strip()} if state.get('setup_token_required') else {}
            self.request("POST", "/api/auth/setup", {**account,**pairing})
        else:
            if not credentials.is_file():
                raise RuntimeError("Existing account is not owned by this test run; refusing to reset it")
            self.request("POST", "/api/auth/login", json.loads(credentials.read_text()))
        return self.request("GET", "/api/auth/state")

    def wait(self, identifier):
        deadline = time.monotonic() + 600
        while time.monotonic() < deadline:
            result = self.request("GET", f"/api/operations/{identifier}")
            if result["status"] != "running":
                if result["status"] != "succeeded":
                    raise RuntimeError(f"Operation {identifier} failed: {result['error']}")
                return result
            time.sleep(0.5)
        raise RuntimeError("Background operation timed out")


def record(report, name, result):
    report["checks"][name] = result
    temporary = REPORT.with_suffix(".tmp")
    with temporary.open("w") as stream:
        json.dump(report, stream, indent=2, ensure_ascii=True)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, REPORT)
    print(f"PASS: {name}", flush=True)


def baseline(client, report):
    identity = client.authenticate()
    record(report, "real_owner_authentication", {"role": identity["role"]})
    cfg = client.request("GET", "/api/settings/config")
    if not cfg["app"]["wizard_completed"]:
        flags = {"enable_immich": False, "enable_filebrowser": False, "enable_samba": True}
        plan = client.request("POST", "/api/storage/plan", {"selected_path": "/srv/selfhost-nas", **flags})
        if not plan["selected"]["eligible"]:
            raise RuntimeError(f"Single-disk storage was rejected: {plan['selected']['reasons']}")
        result = client.request("POST", "/api/wizard/apply", {"plan_version": plan["version"], "live_path": "/srv/selfhost-nas", "pc_data_path": "", "backup_path": "",
                    "single_disk_mode": True, **flags, "enable_mirror_backup": False, "deploy_stacks": False})
        if not result.get("caddy_applied"):
            raise RuntimeError("Wizard did not apply its proxy configuration")
    cfg = client.request("GET", "/api/settings/config")
    if cfg["storage"]["live_path"] != "/srv/selfhost-nas" or not cfg["storage"]["live_filesystem_uuid"]:
        raise RuntimeError("Single-disk role/UUID was not persisted correctly")
    record(report, "one_disk_wizard_and_proxy_reload", {"live_path": cfg["storage"]["live_path"], "uuid_recorded": True})
    source = Path("/home/ubuntu/previous-personal-files")
    source.mkdir(exist_ok=True)
    sample = source / "personal-photo.txt"
    sample.write_bytes(b"synthetic personal file - not real phone data\n" * 4096)
    digest = hashlib.sha256(sample.read_bytes()).hexdigest()
    entries = client.request("GET", "/api/storage/protected")["items"]
    if not any(entry["path"] == str(source) for entry in entries):
        client.request("POST", "/api/storage/protected", {"label": "Synthetic previous files", "path": str(source)})
    confirmation = client.request("GET", "/api/storage/protected")["items"]
    if not all(entry["identity_confirmed"] for entry in confirmation):
        raise RuntimeError("Protected filesystem identity could not be confirmed")
    denied = client.request("POST", "/api/shares/share", {"name": "UnsafeLegacy", "path": str(source), "comment": "must be blocked"}, expected=409)
    if denied.get("code") != "protected_data":
        raise RuntimeError("Sharing was not blocked by the protected-data policy")
    record(report, "real_protected_filesystem_enrollment", {"original_sha256": digest})
    client.request("POST", "/api/services/unit/smbd.service/stop", {})
    destination = Path(cfg["storage"]["live_path"]) / "CloudData"
    name = "Imported-" + secrets.token_hex(4)
    payload = {"source": str(source), "destination_parent": str(destination), "folder_name": name}
    proposal = client.request("POST", "/api/storage/transfer/preview", payload)
    started = client.request("POST", "/api/storage/transfer/start", {**payload, "version": proposal["version"], "confirmed": True})
    outcome = client.wait(started["operation_id"])
    target = Path(outcome["result"]["destination"]) / sample.name
    if hashlib.sha256(target.read_bytes()).hexdigest() != digest or hashlib.sha256(sample.read_bytes()).hexdigest() != digest:
        raise RuntimeError("Personal-file copy differs or changed the original")
    record(report, "real_verified_copy_with_original_retained", {"operation_id": started["operation_id"], "original_sha256": digest, "copy_sha256": hashlib.sha256(target.read_bytes()).hexdigest()})
    status = subprocess.run(["testparm", "-s"], capture_output=True)
    if status.returncode:
        raise RuntimeError("Actual Samba configuration failed testparm")
    record(report, "real_samba_configuration_validation", {"testparm_exit": status.returncode})


def after_reboot(client, report):
    client.authenticate()
    expected = report["checks"]["real_protected_filesystem_enrollment"]["original_sha256"]
    original = Path("/home/ubuntu/previous-personal-files/personal-photo.txt")
    if hashlib.sha256(original.read_bytes()).hexdigest() != expected:
        raise RuntimeError("Original personal files changed across reboot")
    for unit in ("docker.service", "selfhost-nas.service", "smbd.service"):
        status = subprocess.run(["systemctl", "is-active", "--quiet", unit])
        if status.returncode:
            raise RuntimeError(f"Service did not recover after reboot: {unit}")
    protected = client.request("GET", "/api/storage/protected")["items"]
    if not all(item["identity_confirmed"] for item in protected):
        raise RuntimeError("Protected identity did not survive reboot")
    record(report, "one_disk_real_reboot", {"boot_id": Path("/proc/sys/kernel/random/boot_id").read_text().strip(), "original_sha256": expected, "api_proxy_and_storage_guards_ready": True})


def external_roundtrip(client, report):
    client.authenticate()
    devices = json.loads(subprocess.check_output(["lsblk", "-J", "-b", "-d", "-o", "PATH,TYPE,SIZE,SERIAL"], text=True))["blockdevices"]
    controlled = {row.get("serial"): row for row in devices if str(row.get("serial", "")).startswith("NASLABDATA")}
    expected = {f"NASLABDATA{number:010d}" for number in (1, 2)}
    if set(controlled) != expected or any(row["type"] != "disk" or int(row["size"]) != 12 * 1024**3 for row in controlled.values()):
        raise RuntimeError("Expected two explicitly identified 12 GiB lab disks; refusing any disk preparation")
    targets = {}
    for number, mount in ((1, "nas-lab-backup"), (2, "nas-lab-live")):
        row = controlled[f"NASLABDATA{number:010d}"]
        path = Path("/mnt") / mount
        if not path.is_mount():
            # The DMI marker + exact synthetic serial + exact capacity checks
            # above must pass before this deliberately destructive lab action.
            topology = json.loads(subprocess.check_output(["lsblk", "-J", "-o", "NAME,PATH,TYPE,FSTYPE,LABEL", row["path"]], text=True))["blockdevices"][0]
            children = topology.get("children", [])
            if children:
                if len(children) != 1 or children[0].get("fstype") != "ext4" or children[0].get("label") != f"NASLAB{number}":
                    raise RuntimeError("Existing disk contents do not match the disposable fixture; refusing to reformat")
                result = client.request("POST", "/api/storage/mount-partition", {"dev_path": children[0]["path"], "mount_name": mount, "add_fstab": True})
            else:
                result = client.request("POST", "/api/storage/prepare-raw-disk", {"dev_path": row["path"], "mount_name": mount,
                            "label": f"NASLAB{number}", "confirm_device_short": Path(row["path"]).name, "confirm_wipe": True})
            if not result.get("ok"):
                raise RuntimeError("Virtual-disk preparation failed")
        if not path.is_mount():
            raise RuntimeError("Prepared lab disk is not actually mounted")
        targets[mount] = str(path)
    record(report, "real_virtual_disk_preparation", {"serials": sorted(expected), "mounts": targets})
    client.request("POST", "/api/services/unit/smbd.service/stop", {})
    folder = "NAS-Lab-Backup-" + secrets.token_hex(4)
    proposal = client.request("POST", "/api/backups/external/preview", {"parent": targets["nas-lab-backup"], "name": folder})
    if not proposal["independent_disk"] or proposal["required_bytes"] > proposal["free_bytes"]:
        raise RuntimeError("External backup proposed an unsafe disk or space budget")
    started = client.request("POST", "/api/backups/external/start", {"parent": targets["nas-lab-backup"], "name": folder, "version": proposal["version"], "confirmed": True, "confirmed_plaintext": True})
    result = client.wait(started["operation_id"])["result"]
    bundle = result["destination"]
    verified = client.request("POST", "/api/backups/external/verify", {"source": bundle})
    if not verified["verified"]:
        raise RuntimeError("External bundle was not verified")
    record(report, "real_external_backup_on_separate_disk", {"destination": bundle, "operation_id": started["operation_id"], "files": verified["files"]})
    restored_name = "Recovered-Lab-" + secrets.token_hex(4)
    payload = {"source": bundle, "parent": "/srv/selfhost-nas/CloudData", "name": restored_name}
    recovery = client.request("POST", "/api/backups/external/preview", payload)
    started = client.request("POST", "/api/backups/external/start", {**payload, "version": recovery["version"], "confirmed": True})
    recovered = client.wait(started["operation_id"])["result"]
    if not recovered["staged_only"] or recovered["live_configuration_changed"]:
        raise RuntimeError("Staged recovery unexpectedly changed live configuration")
    client.request("POST", "/api/backups/external/verify", {"source": recovered["destination"]})
    original = Path("/home/ubuntu/previous-personal-files/personal-photo.txt")
    expected_hash = report["checks"]["real_protected_filesystem_enrollment"]["original_sha256"]
    if hashlib.sha256(original.read_bytes()).hexdigest() != expected_hash:
        raise RuntimeError("External backup/recovery changed the original")
    record(report, "real_external_recovery_roundtrip", {"destination": recovered["destination"], "live_configuration_changed": False, "original_sha256": expected_hash})
    seen = subprocess.run(["docker", "run", "--rm", "--network", "none", "--read-only", "--mount", f"type=bind,source={targets['nas-lab-backup']},target=/probe,readonly", "node:22-alpine", "sh", "-c", f"test -f /probe/{folder}/NAS-BACKUP.json"])
    if seen.returncode:
        raise RuntimeError("Docker did not see the same host-mounted backup filesystem")
    record(report, "docker_and_host_share_mount_visibility", {"verified": True})


def migration(client, report):
    client.authenticate()
    client.request("POST", "/api/services/unit/smbd.service/stop", {})
    cfg = client.request("GET", "/api/settings/config")
    old = cfg["storage"]["live_path"]
    target = Path("/mnt/nas-lab-live") / ("SelfHost-NAS-" + secrets.token_hex(4))
    if not target.parent.is_mount():
        raise RuntimeError("The dedicated lab live disk is not mounted")
    target.mkdir()
    before = {str(path.relative_to(Path(old) / "CloudData")): hashlib.sha256(path.read_bytes()).hexdigest()
              for path in (Path(old) / "CloudData").rglob("*") if path.is_file()}
    result = client.request("POST", "/api/storage/assign-role", {"mount_path": str(target), "role": "live", "migrate_existing": True})
    cfg = client.request("GET", "/api/settings/config")
    if cfg["storage"]["live_path"] != str(target):
        raise RuntimeError("Live role was not switched after migration")
    for relative, digest in before.items():
        if hashlib.sha256((target / "CloudData" / relative).read_bytes()).hexdigest() != digest or hashlib.sha256((Path(old) / "CloudData" / relative).read_bytes()).hexdigest() != digest:
            raise RuntimeError("Migration changed the source or copied different bytes")
    record(report, "real_live_pool_copy_preserved_original", {"old": old, "new": str(target), "files": len(before)})
    cloud = next(share for share in cfg["modules"]["samba"]["shares"] if share["name"] == "CloudData")
    if cloud["path"] != str(target / "CloudData"):
        raise RuntimeError(f"Migration left the configured Samba share on the old pool: {cloud['path']}")
    actual = subprocess.check_output(["testparm", "-s", "--section-name=CloudData", "--parameter-name=path"], stderr=subprocess.DEVNULL, text=True).strip()
    if actual != cloud["path"]:
        raise RuntimeError("Runtime Samba configuration and live role differ")
    record(report, "samba_share_retargeted_after_live_migration", {"path": actual})
    transaction = Path('/var/lib/selfhost-nas/storage-transaction.json')
    if transaction.is_file():
        import base64
        value = json.loads(transaction.read_text())['record']
        if value['phase'] != 'committed':
            raise RuntimeError('The live-role configuration transaction did not commit')
        for entry in value['files']:
            if Path(entry['path']).read_bytes() != base64.b64decode(entry['after']):
                raise RuntimeError('Committed storage configuration differs from the published bundle')
        record(report, 'cross_file_storage_transaction_committed', {'transaction_id': value['id'], 'operation_id': value['operation_id'], 'file_count': len(value['files']), 'all_published_bytes_match': True})


def capacity(client, report):
    client.authenticate()
    cfg = client.request("GET", "/api/settings/config")
    live = Path(cfg["storage"]["live_path"])
    mount = Path("/mnt/nas-lab-live")
    if not live.is_relative_to(mount) or not mount.is_mount():
        raise RuntimeError("Capacity fault injection requires the separate synthetic live disk")
    source = subprocess.check_output(["findmnt", "-n", "-o", "SOURCE", "--target", str(live)], text=True).strip()
    serial = subprocess.check_output(["lsblk", "-n", "-d", "-o", "SERIAL", str(Path(source).with_name(Path(source).name.rstrip('0123456789')))], text=True).strip()
    if serial != "NASLABDATA0000000002":
        raise RuntimeError("Refusing to fill anything except the expected disposable data disk")
    fixture = mount / ("capacity-fixture-" + secrets.token_hex(8))
    original = Path("/home/ubuntu/previous-personal-files/personal-photo.txt")
    expected = hashlib.sha256(original.read_bytes()).hexdigest()
    client.request("POST", "/api/services/unit/smbd.service/start", {})
    allocated = 0
    try:
        space = os.statvfs(live)
        reserve = int(cfg["storage"]["minimum_free_gb"] * 1024**3)
        allocated = space.f_bavail * space.f_frsize - reserve // 2
        if allocated <= 0 or allocated > 12 * 1024**3:
            raise RuntimeError("Unexpected free-space budget")
        # Unwritten extents consume guest free space without writing gigabytes
        # to the host. Never fill the root/OS or a production filesystem.
        subprocess.run(["fallocate", "-l", str(allocated), str(fixture)], check=True)
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            if subprocess.run(["systemctl", "is-active", "--quiet", "smbd.service"]).returncode:
                break
            time.sleep(2)
        else:
            raise RuntimeError("The capacity watchdog failed to stop Samba")
        blocked = client.request("POST", "/api/services/unit/smbd.service/start", {}, expected=409)
        if blocked.get("code") != "insufficient_headroom":
            raise RuntimeError("Starting a writer was not blocked by the capacity policy")
        if hashlib.sha256(original.read_bytes()).hexdigest() != expected:
            raise RuntimeError("The original changed during capacity pressure")
        record(report, "real_low_space_stops_and_blocks_writers", {"allocated_unwritten_bytes": allocated, "original_sha256": expected})
    finally:
        fixture.unlink(missing_ok=True)
        os.sync()
    time.sleep(25)
    if subprocess.run(["systemctl", "is-active", "--quiet", "smbd.service"]).returncode == 0:
        raise RuntimeError("Samba automatically resumed after space returned")
    client.request("POST", "/api/services/unit/smbd.service/start", {})
    record(report, "real_space_recovery_requires_manual_resume", {"manual_start_succeeded": True})
    client.request("POST", "/api/services/unit/smbd.service/stop", {})


def upgrade_failure(client, report):
    client.authenticate()
    watched = [Path("/etc/selfhost-nas/config.yaml"), Path("/etc/selfhost-nas/.env"), Path("/etc/selfhost-nas/Caddyfile"), Path("/home/ubuntu/previous-personal-files/personal-photo.txt")]
    before = {str(path): hashlib.sha256(path.read_bytes()).hexdigest() for path in watched}
    source = Path("/home/ubuntu/nas-source")
    main = source / "backend/app/main.py"
    original = main.read_bytes()
    replacement = original.replace(b'return {"status": "ok"}', b'raise HTTPException(status_code=503, detail="synthetic activation failure")')
    if replacement == original:
        raise RuntimeError("Activation fault injection point was not found")
    try:
        main.write_bytes(replacement)
        with (ROOT / "activation-failure.log").open("wb") as log:
            result = subprocess.run(["bash", str(source / "scripts/install.sh")], stdout=log, stderr=subprocess.STDOUT, timeout=600)
    finally:
        main.write_bytes(original)
    if result.returncode == 0:
        raise RuntimeError("Installer accepted the synthetic failing health check")
    log = (ROOT / "activation-failure.log").read_text(errors="replace")
    if "[7/7]" not in log or "503" not in log.rsplit("[7/7]", 1)[-1] or "backend and proxy health verified" not in log:
        raise RuntimeError("The install failed before the intended activation/verified-rollback check; this is not a passing activation drill")
    if Client().request("GET", "/api/health").get("status") != "ok":
        raise RuntimeError("Previous app health was not restored")
    after = {str(path): hashlib.sha256(path.read_bytes()).hexdigest() for path in watched}
    if after != before:
        raise RuntimeError("Activation rollback changed configuration, credentials or original files")
    record(report, "real_failed_activation_restores_previous_release", {"installer_exit": result.returncode, "activation_health_failure_observed": True, "old_health_restored": True, "config_credentials_and_original_unchanged": True, "proxy_configuration_unchanged": True})


def lost_disk(client, report):
    client.authenticate()
    cfg = client.request("GET", "/api/settings/config")
    mount = Path("/mnt/nas-lab-live")
    if not cfg["storage"]["live_path"].startswith(str(mount) + "/SelfHost-NAS-") or not mount.is_mount():
        raise RuntimeError("Missing-disk injection requires the mounted synthetic live pool")
    identifier = cfg["storage"]["live_filesystem_uuid"]
    device = subprocess.check_output(["findmnt", "-n", "-o", "SOURCE", "--target", str(mount)], text=True).strip()
    serial = subprocess.check_output(["lsblk", "-n", "-d", "-o", "SERIAL", str(Path(device).with_name(Path(device).name.rstrip('0123456789')))], text=True).strip()
    actual = subprocess.check_output(["blkid", "-s", "UUID", "-o", "value", device], text=True).strip()
    if serial != "NASLABDATA0000000002" or identifier != actual:
        raise RuntimeError("Live disk UUID or synthetic serial changed; no unmount was attempted")
    client.request("POST", "/api/services/unit/smbd.service/start", {})
    try:
        subprocess.run(["umount", str(mount)], check=True)
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            if subprocess.run(["systemctl", "is-active", "--quiet", "smbd.service"]).returncode:
                break
            time.sleep(2)
        else:
            raise RuntimeError("Runtime disappearance of the live disk did not stop Samba")
        deadline = time.monotonic() + 10
        while client.request("GET", "/api/operations")["busy"]:
            if time.monotonic() > deadline:
                raise RuntimeError("Storage guardian did not release its operation lock")
            time.sleep(0.2)
        denied = client.request("POST", "/api/services/unit/smbd.service/start", {}, expected=409)
        if denied.get("code") != "storage_identity_changed":
            raise RuntimeError("Missing live disk was not rejected by filesystem identity")
        if list(mount.glob("SelfHost-NAS-*/CloudData/*")):
            raise RuntimeError("Fallback OS directory received data")
        record(report, "real_runtime_missing_disk_stops_writers", {"samba_stopped": True, "restart_blocked_by_uuid": True, "management_available": True, "no_fallback_root_writes": True})
    finally:
        if not mount.is_mount():
            subprocess.run(["mount", "-U", identifier, str(mount)], check=True)
    time.sleep(25)
    if subprocess.run(["systemctl", "is-active", "--quiet", "smbd.service"]).returncode == 0:
        raise RuntimeError("Writer resumed automatically after reconnection")
    client.request("POST", "/api/services/unit/smbd.service/start", {})
    client.request("POST", "/api/services/unit/smbd.service/stop", {})
    record(report, "runtime_disk_reconnection_requires_manual_resume", {"manual_resume": True})


def encrypted_roundtrip(client,report):
    client.authenticate()
    client.request('POST','/api/services/unit/smbd.service/stop',{})
    cfg=client.request('GET','/api/settings/config')
    live=Path(cfg['storage']['live_path'])
    parent=Path('/mnt/nas-lab-backup')
    if not parent.is_mount() or not str(live).startswith('/mnt/nas-lab-live/SelfHost-NAS-'):
        raise RuntimeError('Encrypted lab recovery requires the identified synthetic disks')
    password=secrets.token_urlsafe(32)
    before={str(p.relative_to(live/'CloudData')):hashlib.sha256(p.read_bytes()).hexdigest() for p in (live/'CloudData').rglob('*') if p.is_file()}
    payload={'parent':str(parent),'name':'Encrypted-Lab-'+secrets.token_hex(4),'encrypted':True}
    plan=client.request('POST','/api/backups/external/preview',payload)
    if not plan['encrypted'] or not plan['independent_disk']:
        raise RuntimeError('Encrypted proposal did not confirm independent storage')
    started=client.request('POST','/api/backups/external/start',{**payload,'version':plan['version'],'confirmed':True,
                           'password':password,'password_confirm':password,'confirmed_key_saved':True})
    result=client.wait(started['operation_id'])['result']; bundle=Path(result['destination'])
    if not result['verified'] or not result['encrypted'] or result['password_stored']:
        raise RuntimeError('Encrypted backup did not finish safely')
    verified=client.request('POST','/api/backups/external/verify',{'source':str(bundle),'encrypted':True,'password':password})
    if not verified['verified']: raise RuntimeError('Encrypted repository verification failed')
    rejected=client.request('POST','/api/backups/external/verify',{'source':str(bundle),'encrypted':True,'password':'wrong synthetic backup passphrase'},expected=400)
    if rejected.get('detail') is None: raise RuntimeError('Wrong passphrase was not rejected')
    recovery_payload={'source':str(bundle),'parent':str(parent),'name':'Decrypted-Lab-'+secrets.token_hex(4),'encrypted':True,'password':password}
    recovery=client.request('POST','/api/backups/external/preview',recovery_payload)
    restoring=client.request('POST','/api/backups/external/start',{**recovery_payload,'version':recovery['version'],'confirmed':True})
    restored=client.wait(restoring['operation_id'])['result']
    if not restored['verified'] or not restored['staged_only'] or restored['live_configuration_changed']:
        raise RuntimeError('Encrypted recovery changed the live system')
    root=Path(restored['destination'])/'contents'/str(live/'CloudData').lstrip('/')
    for relative,digest in before.items():
        if hashlib.sha256((root/relative).read_bytes()).hexdigest()!=digest or hashlib.sha256((live/'CloudData'/relative).read_bytes()).hexdigest()!=digest:
            raise RuntimeError('Recovered/original file contents differ')
    for raw in ('/etc/selfhost-nas/config.yaml','/etc/selfhost-nas/.env','/var/lib/selfhost-nas/operations.sqlite3'):
        if password.encode() in Path(raw).read_bytes():
            raise RuntimeError('A backup passphrase was persisted in application state')
    for path in bundle.rglob('*'):
        if path.is_file() and password.encode() in path.read_bytes():
            raise RuntimeError('A backup passphrase was stored beside the encrypted data')
    record(report,'real_encrypted_external_backup_and_recovery',{'backup_operation_id':started['operation_id'],'restore_operation_id':restoring['operation_id'],
           'encrypted':True,'wrong_password_rejected':True,'source_and_recovered_hashes_match':True,'files':len(before),
           'plaintext_password_not_in_config_journal_or_repository':True,'staged_only':True,
           'restic_version':subprocess.check_output(['restic','version'],text=True).strip()})


def privilege_boundary(client, report):
    import pwd
    import socket
    import struct
    client.authenticate()
    uid = pwd.getpwnam('nas-web').pw_uid
    gateway = int(subprocess.check_output(['systemctl','show','selfhost-nas.service','--property=MainPID','--value'],text=True))
    core = int(subprocess.check_output(['systemctl','show','selfhost-nas-core.service','--property=MainPID','--value'],text=True))
    def effective_uid(pid):
        line = next(line for line in Path(f'/proc/{pid}/status').read_text().splitlines() if line.startswith('Uid:'))
        return int(line.split()[2])
    if uid <= 0 or effective_uid(gateway) != uid or effective_uid(core) != 0:
        raise RuntimeError('Network/administrative identities are not separated')
    def capabilities(pid):
        return int(next(line for line in Path(f'/proc/{pid}/status').read_text().splitlines() if line.startswith('CapEff:')).split()[1],16)
    required=(1<<7)|(1<<6)|(1<<4)  # SETUID, SETGID, FSETID for checked identity helpers.
    if capabilities(gateway)!=0 or capabilities(core)&required!=required:
        raise RuntimeError('Gateway capabilities or administrative identity-helper capabilities are incorrect')
    listeners = subprocess.check_output(['ss','-lntp'],text=True)
    if f'pid={core},' in listeners or f'pid={gateway},' not in listeners:
        raise RuntimeError('The administrative worker unexpectedly owns a TCP listener')
    probe = '''import os,socket
for path,flags in [('/etc/selfhost-nas/.env',os.O_RDONLY),('/etc/selfhost-nas/config.yaml',os.O_RDONLY),('/opt/selfhost-nas/backend/app/gateway.py',os.O_WRONLY),('/dev/sda',os.O_RDONLY)]:
 try:
  fd=os.open(path,flags)
 except OSError:
  pass
 else:
  os.close(fd); raise RuntimeError('Gateway sandbox allowed private/device/code access: '+path)
try:
 s=socket.socket(socket.AF_UNIX); s.connect('/run/docker.sock')
except OSError:
 pass
else:
 raise RuntimeError('Gateway can access Docker')
try:
 s=socket.socket(socket.AF_UNIX); s.connect('/run/selfhost-nas-proxy/admin.sock')
except OSError:
 pass
else:
 raise RuntimeError('Gateway can control the proxy administrator')
'''
    subprocess.run(['nsenter',f'--mount=/proc/{gateway}/ns/mnt','--','runuser','-u','nas-web','--','python3','-c',probe],check=True)
    if ':2019 ' in listeners or ':2019\t' in listeners:
        raise RuntimeError('A TCP proxy administration listener remains exposed')
    with socket.socket(socket.AF_UNIX) as connection:
        connection.settimeout(5)
        connection.connect('/run/selfhost-nas-control/control.sock')
        request = {'v':1,'method':'GET','path':'/api/health','query':'','headers':[['host','localhost']],'body':'','client':'127.0.0.1'}
        data=json.dumps(request).encode()
        try:
            connection.sendall(struct.pack('!I',len(data))+data)
            prefix=connection.recv(4)
            if prefix:
                if len(prefix)!=4:
                    raise RuntimeError('Unexpected partial denial frame')
                size=struct.unpack('!I',prefix)[0]
                if json.loads(connection.recv(size))['status'] != 400:
                    raise RuntimeError('Control socket accepted the wrong kernel peer UID')
        except (BrokenPipeError,ConnectionResetError):
            # Peer-credential rejection can close before the client writes.
            # This is the same fail-closed case as an explicit 400 frame.
            pass
    record(report,'real_unprivileged_network_boundary',{'network_uid_nonroot':True,'gateway_effective_capabilities_zero':True,'administrative_identity_capabilities_verified':True,'administrative_worker_has_no_tcp_listener':True,'private_config_and_session_secret_inaccessible':True,'application_code_readonly':True,'raw_os_device_and_docker_socket_inaccessible':True,'proxy_administration_is_private_unix_socket':True,'wrong_peer_uid_rejected':True,'owner_authentication_works':True})


def bootstrap_review(client, report):
    client.authenticate()
    client.request("POST", "/api/services/unit/smbd.service/stop", {})
    source = Path("/home/ubuntu/previous-personal-files/personal-photo.txt")
    before = hashlib.sha256(source.read_bytes()).hexdigest()
    # Simulate only installer process loss before activation. No package or
    # release-directory change is performed by this fixture.
    command = ["bash", "-c", "exec 9>/run/selfhost-nas-install.lock; flock -n 9 || exit 10; exec 8>/var/lib/selfhost-nas/operation.lock; flock -n 8 || exit 11; SELFHOST_NAS_STATE_DIR=/var/lib/selfhost-nas PYTHONPATH=/opt/selfhost-nas/backend python3 -m app.operations external-start --kind upgrade --fd 8"]
    identifier = subprocess.check_output(command, text=True).strip()
    if len(identifier) != 32 or not all(ch in "0123456789abcdef" for ch in identifier):
        raise RuntimeError("The bootstrap fixture returned an invalid operation ID")
    interrupted = client.request("GET", "/api/operations/" + identifier)
    if interrupted["status"] != "interrupted" or not interrupted["needs_review"]:
        raise RuntimeError("Installer process loss was not detected")
    subprocess.run(["bash", "/home/ubuntu/nas-source/scripts/install.sh", "--recover"], check=True)
    reviewed = client.request("GET", "/api/operations/" + identifier)
    if reviewed["status"] != "interrupted" or reviewed["needs_review"] or reviewed["acknowledged_by"] != "root:installer-recovery":
        raise RuntimeError("Explicit OS-root installer recovery did not preserve the interrupted outcome")
    if subprocess.run(["systemctl", "is-active", "--quiet", "smbd.service"]).returncode == 0 or hashlib.sha256(source.read_bytes()).hexdigest() != before:
        raise RuntimeError("Installer review resumed a writer or changed original data")
    record(report, "explicit_root_review_of_interrupted_bootstrap", {"operation_id": identifier, "metadata_only_process_loss_fixture": True, "status_remains_interrupted": True, "samba_not_resumed": True, "original_sha256": before})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("baseline", "after-reboot", "external", "migration", "capacity", "upgrade-failure", "lost-disk", "bootstrap-review", "privilege-boundary", "encrypted"))
    args = parser.parse_args()
    marker = require_disposable_vm()
    report = json.loads(REPORT.read_text()) if REPORT.is_file() else {"run_id": marker["run_id"], "vm_uuid": marker["vm_uuid"], "checks": {}, "production_data_used": False}
    try:
        if args.phase == "baseline":
            baseline(Client(), report)
        elif args.phase == "after-reboot":
            after_reboot(Client(), report)
        elif args.phase == "external":
            external_roundtrip(Client(), report)
        elif args.phase == "migration":
            migration(Client(), report)
        elif args.phase == "capacity":
            capacity(Client(), report)
        elif args.phase == "upgrade-failure":
            upgrade_failure(Client(), report)
        elif args.phase == "lost-disk":
            lost_disk(Client(), report)
        elif args.phase == 'privilege-boundary':
            privilege_boundary(Client(), report)
        elif args.phase == 'encrypted':
            encrypted_roundtrip(Client(), report)
        else:
            bootstrap_review(Client(), report)
        if "failure" in report:
            report.setdefault("earlier_observations", []).append({"message": report.pop("failure"), "followed_by_successful_phase": args.phase})
        record(report, args.phase + "_completed", {"passed": True})
    except Exception as exc:
        report["failure"] = str(exc)
        REPORT.write_text(json.dumps(report, indent=2))
        raise
