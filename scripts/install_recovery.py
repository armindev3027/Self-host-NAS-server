#!/usr/bin/env python3
"""Durable application activation, independent of the directory being replaced.

NAS data, config.yaml and .env are never restored or deleted here. Release IDs
identify the two exact directories; recovery never guesses from timestamps.
"""
from __future__ import annotations

import argparse
import base64
import contextlib
import fcntl
import hashlib
import json
import os
import re
import sqlite3
import stat
import subprocess
import tempfile
import time
import uuid
import urllib.request
from pathlib import Path

MARKER = ".nas-release-id"
INSTALL_LOCK = Path("/run/selfhost-nas-install.lock")
UNIT_NAME = re.compile(r"^[A-Za-z0-9_@.-]+\.(?:service|timer)(?:\.d/mounts\.conf)?$")


class ActiveInstaller(RuntimeError):
    pass


def durable(path: Path, data: bytes, mode=0o600):
    missing = []
    parent = path.parent
    while not parent.exists():
        missing.append(parent)
        parent = parent.parent
    path.parent.mkdir(parents=True, exist_ok=True)
    # Persist newly created directory entries too: syncing only a file's
    # immediate parent can lose a nested rollback bundle after a power cut.
    for directory in reversed(missing):
        sync_directory(directory.parent)
    fd, name = tempfile.mkstemp(prefix=".activation-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            os.fchmod(stream.fileno(), mode)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
        sync_directory(path.parent)
    finally:
        Path(name).unlink(missing_ok=True)


def sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def synchronize_tree(root):
    for parent, directories, names in os.walk(root, followlinks=False):
        for name in names:
            path = Path(parent) / name
            if path.is_symlink():
                continue
            if not stat.S_ISREG(path.lstat().st_mode):
                raise ValueError("Special files are not allowed in an application stage")
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        sync_directory(Path(parent))


def digest(data):
    return hashlib.sha256(data).hexdigest() if data is not None else None


class Recovery:
    def __init__(self, state, app=Path("/opt/selfhost-nas"), units=Path("/etc/systemd/system"), proxy_config=Path("/etc/selfhost-nas/Caddyfile")):
        self.state, self.app, self.units, self.proxy_config = map(Path, (state, app, units, proxy_config))
        self.record = self.state / "install-activation.json"

    def _directory(self, raw, prefix):
        path = Path(raw)
        if path.parent != self.app.parent or not path.name.startswith(prefix) or path.is_symlink() or path.resolve() != path.absolute():
            raise ValueError("Activation directory escaped its dedicated application location")
        return path

    def _save(self, record):
        encoded = json.dumps(record, sort_keys=True, separators=(",", ":")).encode()
        durable(self.record, json.dumps({"record": record, "sha256": digest(encoded)}, indent=2).encode())

    def read(self):
        if self.record.is_symlink():
            raise ValueError("Activation journal must not be a symbolic link")
        if not self.record.is_file():
            return None
        envelope = json.loads(self.record.read_text())
        record = envelope["record"]
        if digest(json.dumps(record, sort_keys=True, separators=(",", ":")).encode()) != envelope.get("sha256"):
            raise ValueError("Activation journal checksum failed; no automatic changes were made")
        if record.get("version") != 1 or not re.fullmatch(r"[a-f0-9]{32}", record.get("id", "")):
            raise ValueError("Unrecognized activation journal; no automatic changes were made")
        for name, prefix in (("staging", "selfhost-nas-stage."), ("previous", "selfhost-nas.previous.")):
            self._directory(record[name], prefix)
        if not re.fullmatch(r"[a-f0-9]{32}", record.get("operation_id", "")):
            raise ValueError("Invalid installer operation identity")
        for name in record["units"]:
            if not UNIT_NAME.fullmatch(name) or ".." in Path(name).parts or name.startswith("selfhost-nas-install-recovery."):
                raise ValueError("Invalid service snapshot path")
        return record

    def _unit_path(self, name):
        path = self.units / name
        if path.parent.resolve() != path.parent.absolute() or path.is_symlink():
            raise ValueError("Service configuration redirects outside its normal directory")
        return path

    def _identity(self, path):
        if not path.exists():
            return None
        if path.is_symlink() or not path.is_dir() or (path / MARKER).is_symlink():
            raise ValueError("Release directory identity cannot be trusted")
        marker = (path / MARKER).read_text().strip() if (path / MARKER).is_file() else ""
        if not re.fullmatch(r"[a-f0-9]{32}", marker):
            raise ValueError("Release marker is missing; no directory was replaced")
        return marker

    def prepare(self, staging, previous, new_units, old_units, proxy_state, operation_id, proxy_helper):
        prior = self.read()
        if prior and prior["phase"] not in ("committed", "rolled_back"):
            raise ValueError("An earlier activation needs recovery before another upgrade")
        staging = self._directory(staging, "selfhost-nas-stage.")
        previous = self._directory(previous, "selfhost-nas.previous.")
        if not staging.is_dir() or previous.exists() or previous.is_symlink() or self.app.is_symlink():
            raise ValueError("Activation needs an existing stage and a fresh previous-release path")
        if self.app.exists() and os.path.ismount(self.app):
            raise ValueError("The application directory is a mountpoint; directory-swap activation is unsupported. Keep application code in a regular OS directory")
        if not re.fullmatch(r"[a-f0-9]{32}", operation_id):
            raise ValueError("Invalid installer operation identity")
        old_id = None
        if self.app.exists():
            if not (self.app / MARKER).exists():
                durable(self.app / MARKER, uuid.uuid4().hex.encode())
            old_id = self._identity(self.app)
        new_id, transaction = uuid.uuid4().hex, uuid.uuid4().hex
        durable(staging / MARKER, new_id.encode())
        snapshots = {}
        for path in Path(new_units).rglob("*"):
            if path.is_dir():
                continue
            name = path.relative_to(new_units).as_posix()
            if path.is_symlink() or not UNIT_NAME.fullmatch(name) or name.startswith("selfhost-nas-install-recovery."):
                raise ValueError("Unexpected candidate systemd file")
            old = Path(old_units) / name
            before = old.read_bytes() if old.is_file() else None
            actual = self._unit_path(name)
            if (actual.read_bytes() if actual.is_file() else None) != before or actual.is_symlink():
                raise ValueError("A systemd file changed during staging")
            snapshots[name] = {"old": base64.b64encode(before).decode() if before is not None else None,
                               "new": base64.b64encode(path.read_bytes()).decode(),
                               "mode": actual.stat().st_mode & 0o777 if actual.is_file() else 0o644}
        if not snapshots:
            raise ValueError("The candidate has no systemd service snapshot")
        helper = Path(proxy_helper).read_bytes()
        bundle = self.state / "install-recovery" / transaction
        durable(bundle / "proxy_migration.py", helper)
        proxy_plan = json.loads(Path(proxy_state).read_text())
        # The immutable recovery plan assumes handoff may have started. Each
        # rollback step is idempotent if power was lost before that step ran.
        legacy = proxy_plan.get("legacy")
        proxy_plan["handoff_started"] = True
        proxy_plan["legacy_mutated"] = bool(legacy and (not proxy_plan["native_preexisting"] or legacy["running"] or legacy["policy"]["Name"] != "no"))
        durable(bundle / "proxy-state.json", json.dumps(proxy_plan).encode())
        synchronize_tree(staging)
        record = {"version": 1, "id": transaction, "operation_id": operation_id, "phase": "prepared", "old_id": old_id, "new_id": new_id,
                  "staging": str(staging), "previous": str(previous), "units": snapshots,
                  "proxy_helper_sha256": digest(helper), "proxy_state_sha256": digest((bundle / "proxy-state.json").read_bytes())}
        if prior:
            durable(self.state / "install-activation-history" / (prior["id"] + ".json"), json.dumps(prior, indent=2).encode())
        self._save(record)

    def _phase(self, record, phase):
        record["phase"] = phase
        self._save(record)

    def _move(self, source, target):
        if target.exists() or target.is_symlink():
            raise ValueError("Recovery refuses to overwrite an existing release directory")
        os.rename(source, target)
        sync_directory(source.parent)
        if target.parent != source.parent:
            sync_directory(target.parent)

    def activate(self):
        record = self.read()
        if not record or record["phase"] != "prepared":
            raise ValueError("No prepared application activation")
        staging, previous = Path(record["staging"]), Path(record["previous"])
        if self._identity(staging) != record["new_id"] or self._identity(self.app) != record["old_id"]:
            raise ValueError("Prepared release identities changed")
        if record["old_id"]:
            self._move(self.app, previous)
        self._phase(record, "old_moved")
        self._move(staging, self.app)
        self._phase(record, "new_placed")

    def publish_units(self):
        record = self.read()
        if not record or record["phase"] != "new_placed" or self._identity(self.app) != record["new_id"]:
            raise ValueError("New application files were not placed")
        for name, entry in record["units"].items():
            path = self._unit_path(name)
            before = base64.b64decode(entry["old"]) if entry["old"] is not None else None
            if path.is_symlink() or (path.read_bytes() if path.is_file() else None) != before:
                raise ValueError("A service changed before activation; automatic publication was stopped")
        for name, entry in record["units"].items():
            durable(self._unit_path(name), base64.b64decode(entry["new"]), 0o644)
        self._phase(record, "units_published")

    def commit(self):
        record = self.read()
        if not record or record["phase"] != "units_published" or self._identity(self.app) != record["new_id"]:
            raise ValueError("Incomplete activation cannot be committed")
        self._phase(record, "committed")

    def restore_files(self, validate_only=False):
        record = self.read()
        if not record or record["phase"] in ("committed", "rolled_back"):
            return record
        staging, previous = Path(record["staging"]), Path(record["previous"])
        if any(path.exists() and os.path.ismount(path) for path in (self.app, staging, previous)):
            raise ValueError("A release directory is a mountpoint; recovery will not move mounted filesystems")
        app_id, stage_id, previous_id = map(self._identity, (self.app, staging, previous))
        if app_id not in (None, record["old_id"], record["new_id"]) or stage_id not in (None, record["new_id"]) or previous_id not in (None, record["old_id"]):
            raise ValueError("Unexpected release identity; automatic recovery made no changes")
        if record["old_id"] and [app_id, previous_id].count(record["old_id"]) != 1:
            raise ValueError("The original release is missing or ambiguous; no timestamp-based fallback is allowed")
        if [app_id, stage_id].count(record["new_id"]) != 1:
            raise ValueError("The candidate release is missing or ambiguous")
        for name, entry in record["units"].items():
            path = self._unit_path(name)
            current = path.read_bytes() if path.is_file() else None
            allowed = [base64.b64decode(entry["new"]), base64.b64decode(entry["old"]) if entry["old"] is not None else None]
            if path.is_symlink() or current not in allowed:
                raise ValueError("A service file changed outside the installer; review it before recovery")
        if validate_only:
            return record
        if app_id == record["new_id"]:
            self._move(self.app, staging)
        if previous_id == record["old_id"] and record["old_id"]:
            self._move(previous, self.app)
        for name, entry in record["units"].items():
            path = self._unit_path(name)
            if entry["old"] is None:
                if path.exists():
                    path.unlink()
                    sync_directory(path.parent)
            else:
                durable(path, base64.b64decode(entry["old"]), entry["mode"])
        # Keep a durable pending phase until dependent proxy state is restored.
        self._phase(record, "files_restored")
        return record

    def activation_pending(self):
        record = self.read()
        return bool(record and record["phase"] not in ("committed", "rolled_back"))

    def recover(self, stop_services=True):
        record = self.read()
        if not record or record["phase"] in ("committed", "rolled_back"):
            return False
        # Native-to-native upgrades can recover without starting Docker. A
        # legacy-only installation needs an explicit, separate proxy recovery.
        bundle = self.state / "install-recovery" / record["id"]
        helper, proxy = bundle / "proxy_migration.py", bundle / "proxy-state.json"
        if helper.is_symlink() or proxy.is_symlink() or digest(helper.read_bytes()) != record["proxy_helper_sha256"] or digest(proxy.read_bytes()) != record["proxy_state_sha256"]:
            raise ValueError("Independent proxy recovery snapshot could not be verified")
        proxy_record = json.loads(proxy.read_text())
        if proxy_record.get("caddyfile_before") is not None:
            before, after = [base64.b64decode(proxy_record[key]) for key in ("caddyfile_before", "caddyfile_after")]
            if self.proxy_config.is_symlink() or self.proxy_config.read_bytes() not in (before, after):
                raise ValueError("Proxy configuration changed outside the installer; recovery will not overwrite it")
        self.restore_files(validate_only=True)
        if stop_services:
            subprocess.run(["systemctl", "stop", "selfhost-nas-proxy.service", "selfhost-nas.service", "selfhost-nas-core.service"], check=False, timeout=60)
        record = self.restore_files()
        if proxy_record.get("caddyfile_before") is not None:
            durable(self.proxy_config, base64.b64decode(proxy_record["caddyfile_before"]), proxy_record["caddyfile_mode"])
        record["needs_legacy_proxy_review"] = bool(proxy_record.get("legacy_mutated"))
        subprocess.run(["systemctl", "daemon-reload"], check=True, timeout=30)
        self._phase(record, "rolled_back")
        if stop_services and record["old_id"]:
            if (self.units / 'selfhost-nas-core.service').is_file():
                subprocess.run(['systemctl', 'start', 'selfhost-nas-core.service'], check=True, timeout=30)
            subprocess.run(["systemctl", "start", "selfhost-nas.service"], check=True, timeout=30)
            if (self.units / "selfhost-nas-proxy.service").is_file():
                subprocess.run(["systemctl", "start", "selfhost-nas-proxy.service"], check=True, timeout=30)
        print("Application activation reverted; candidate retained. No NAS data was removed.")
        return True

    def review(self, *, acknowledge_legacy_proxy: bool = False):
        """Explicit OS-root recovery review; never mark an interrupted job successful."""
        self.recover()
        record = self.read()
        if record and record.get("needs_legacy_proxy_review"):
            if not acknowledge_legacy_proxy:
                raise ValueError(
                    "Application files restored. Legacy Docker proxy policy needs manual review before acknowledging this upgrade. "
                    "Run 'sudo ./scripts/install.sh --recover --acknowledge-legacy-proxy' after reviewing the legacy proxy."
                )
            record["needs_legacy_proxy_review"] = False
            self._save(record)
        if record:
            expected = record["new_id"] if record["phase"] == "committed" else record["old_id"]
            if self._identity(self.app) != expected:
                raise ValueError("Recovered application identity changed; review was not acknowledged")
        if self.app.exists():
            deadline = time.monotonic() + 15
            while True:
                try:
                    with urllib.request.urlopen("http://127.0.0.1:8090/api/health", timeout=2) as response:
                        if json.load(response).get("status") == "ok":
                            break
                except (OSError, ValueError):
                    pass
                if time.monotonic() >= deadline:
                    raise ValueError("Management health is not confirmed; installer review was not acknowledged")
                time.sleep(1)
        database = self.state / "operations.sqlite3"
        if not database.is_file():
            return
        with sqlite3.connect(database) as db:
            db.execute("PRAGMA synchronous=FULL")
            if record and record["phase"] not in ("committed", "rolled_back"):
                raise ValueError("Installer recovery has not completed")
            # Only interrupted installer work is reviewed. Copy/deployment jobs
            # remain subject to their separate owner review in the application.
            ids = [row[0] for row in db.execute("SELECT id FROM operations WHERE kind='upgrade' AND (needs_review=1 OR status='running')")]
            for identifier in ids:
                db.execute("UPDATE operations SET status='interrupted',phase='interrupted',needs_review=0,acknowledged_by='root:installer-recovery',acknowledged_at=?,finished_at=COALESCE(finished_at,?) WHERE id=? AND kind='upgrade' AND status IN ('running','interrupted')", (time.time(), time.time(), identifier))
        print("Interrupted installer work reviewed by OS root; data services were not automatically resumed. Rerun the installer when ready.")

    def pending_installer_review(self):
        database = self.state / "operations.sqlite3"
        if not database.is_file():
            return False
        with sqlite3.connect(database.absolute().as_uri() + "?mode=ro", uri=True) as db:
            return db.execute("SELECT 1 FROM operations WHERE kind='upgrade' AND (status='running' OR needs_review=1) LIMIT 1").fetchone() is not None


def state_directory():
    raw = os.environ.get("SELFHOST_NAS_STATE_DIR")
    env = Path("/etc/selfhost-nas/.env")
    if not raw and env.is_file():
        for line in env.read_text().splitlines():
            match = re.fullmatch(r"\s*SELFHOST_NAS_STATE_DIR\s*=\s*(.*?)\s*", line)
            if match:
                raw = match.group(1).strip("\"'")
    path = Path(raw or "/var/lib/selfhost-nas")
    if not path.is_absolute() or path.resolve() != path.absolute() or str(path) in ("/", "/etc", "/usr", "/var", "/var/lib", "/opt", "/home", "/root"):
        raise ValueError("Installer state must use a dedicated absolute directory")
    return path


@contextlib.contextmanager
def locks(state, install_fd=None, operation_fd=None, *, operation_required=None):
    opened = []
    try:
        for index, (path, inherited) in enumerate(((INSTALL_LOCK, install_fd), (state / "operation.lock", operation_fd))):
            # With activation excluded by the first lock, a settled boot
            # check is read-only. A service start may belong to a setup that
            # already holds the operation lock while it waits on systemd.
            if index == 1 and operation_required is not None and not operation_required():
                break
            if inherited is None:
                stream = path.open("a+b")
            else:
                expected, actual = path.stat(), os.fstat(inherited)
                if (expected.st_dev, expected.st_ino) != (actual.st_dev, actual.st_ino):
                    raise ValueError("Inherited installer lock does not match")
                stream = os.fdopen(os.dup(inherited), "a+b")
            opened.append(stream)
            try:
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                if index == 0:
                    raise ActiveInstaller("An installer currently holds the activation lock") from None
                raise
        yield
    finally:
        for stream in reversed(opened):
            stream.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("bootstrap", "prepare", "activate", "publish-units", "commit", "recover", "review", "status"))
    parser.add_argument("--staging")
    parser.add_argument("--previous")
    parser.add_argument("--new-units")
    parser.add_argument("--old-units")
    parser.add_argument("--proxy-state")
    parser.add_argument("--operation-id")
    parser.add_argument("--proxy-helper")
    parser.add_argument("--install-fd", type=int)
    parser.add_argument("--operation-fd", type=int)
    parser.add_argument("--boot", action="store_true")
    parser.add_argument("--acknowledge-legacy-proxy", action="store_true")
    args = parser.parse_args()
    if os.geteuid() != 0:
        raise SystemExit("Installer recovery requires root")
    state = state_directory()
    manager = Recovery(state)
    if args.action == "status":
        record = manager.read()
        print(json.dumps({key: record[key] for key in ("id", "operation_id", "phase")} if record else {"phase": "none"}))
        raise SystemExit(0)
    state.mkdir(parents=True, exist_ok=True, mode=0o700)
    def execute():
        if args.action == "bootstrap":
            source = Path(__file__).resolve()
            unit = source.parents[1] / "deploy/systemd/selfhost-nas-install-recovery.service"
            helper_bytes, unit_bytes = source.read_bytes(), unit.read_bytes()
            durable(Path("/usr/local/lib/selfhost-nas/install_recovery.py"), helper_bytes, 0o755)
            durable(Path("/etc/systemd/system/selfhost-nas-install-recovery.service"), unit_bytes, 0o644)
            root = source.parents[1]
            durable(Path('/usr/local/lib/selfhost-nas/storage_transaction.py'), (root / 'backend/app/services/storage_transaction.py').read_bytes(), 0o644)
            durable(Path('/usr/local/lib/selfhost-nas/storage_recovery.py'), (root / 'scripts/storage_recovery.py').read_bytes(), 0o755)
            durable(Path('/etc/systemd/system/selfhost-nas-storage-recovery.service'), (root / 'deploy/systemd/selfhost-nas-storage-recovery.service').read_bytes(), 0o644)
            for service in ("docker.service", "smbd.service", "nas-mirror.service"):
                durable(Path("/etc/systemd/system") / (service + ".d") / "activation-recovery.conf",
                        b"[Unit]\nRequires=selfhost-nas-install-recovery.service\nAfter=selfhost-nas-install-recovery.service\n", 0o644)
                durable(Path('/etc/systemd/system') / (service + '.d') / 'storage-recovery.conf',
                        b'[Unit]\nRequires=selfhost-nas-storage-recovery.service\nAfter=selfhost-nas-storage-recovery.service\n', 0o644)
        elif args.action == "prepare":
            manager.prepare(args.staging, args.previous, args.new_units, args.old_units, args.proxy_state, args.operation_id, args.proxy_helper)
        elif args.action == "recover":
            manager.recover(stop_services=not args.boot)
            if args.boot and manager.pending_installer_review():
                raise SystemExit("Application recovery finished; data services remain blocked until the interrupted installer operation is reviewed")
        elif args.action == "review":
            manager.review(acknowledge_legacy_proxy=args.acknowledge_legacy_proxy)
        else:
            getattr(manager, args.action.replace("-", "_"))()
    boot_probe = manager.activation_pending if args.boot and args.action == "recover" else None
    try:
        with locks(state, args.install_fd, args.operation_fd, operation_required=boot_probe):
            execute()
    except ActiveInstaller:
        if not args.boot:
            raise
        print("An active installer owns recovery; no parallel recovery was performed.")
