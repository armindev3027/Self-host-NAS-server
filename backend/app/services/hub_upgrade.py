"""Verified Hub release preview and a detached, owner-confirmed installer."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import logging
import os
import re
import shutil
import stat
import subprocess
import tarfile
import tempfile
import time
import uuid
from contextlib import contextmanager
from pathlib import Path, PurePosixPath
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from ..control_protocol import unique_object
from ..operations import CoordinationUnavailable, operation_history, read_operation, state_dir
from .atomic_file import replace_bytes
from .runner import run_cmd

APP_DIR = Path("/opt/selfhost-nas")
TRUST_KEY = Path("/etc/selfhost-nas/update-signing.pem")
REPO = "armindev3027/Self-host-NAS-server"
RELEASE_API = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASE_LINK = f"https://github.com/{REPO}/releases/tag/"
UNIT = "selfhost-nas-hub-upgrade.service"
VERSION = r"(?:0|[1-9][0-9]{0,5})\.(?:0|[1-9][0-9]{0,5})\.(?:0|[1-9][0-9]{0,5})"
DIGEST = r"[a-f0-9]{64}"
MANIFEST = "nas-update.json"
SIGNATURE = "nas-update.json.sig"
BUNDLE = "nas-source.tar.gz"
MAX_BUNDLE = 32 * 1024**2
MAX_UNPACKED = 96 * 1024**2
STATUS_FILE = "hub-upgrade.json"
LOGGER = logging.getLogger(__name__)


class UpgradeError(RuntimeError):
    """Stable error code exposed to the owner."""


class ReleaseRedirect(HTTPRedirectHandler):
    max_redirections = 3

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urlsplit(newurl)
        if (urlsplit(req.full_url).hostname not in {"github.com", "release-assets.githubusercontent.com"}
                or target.scheme != "https" or target.netloc != "release-assets.githubusercontent.com"):
            raise UpgradeError("unsafe_download")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _write_bounded(source, target, limit, deadline=None, check_cancelled=None):
    written = 0
    while True:
        if check_cancelled:
            check_cancelled()
        if deadline is not None and time.monotonic() >= deadline:
            raise UpgradeError("release_unavailable")
        block = source.read1(min(128 * 1024, limit - written + 1))
        if not block:
            return
        written += len(block)
        if written > limit:
            raise UpgradeError("release_too_large")
        target.write(block)


def _download(url, target, limit, seconds, *, latest=False, check_cancelled=None):
    opener = build_opener(ProxyHandler({}), ReleaseRedirect())
    request = Request(url, headers={"User-Agent": "Self-Host-NAS-Updater", "Accept": "application/json" if latest else "*/*"})
    deadline = time.monotonic() + seconds
    try:
        with opener.open(request, timeout=8) as response, target.open("xb") as output:
            if response.status != 200:
                raise UpgradeError("release_unavailable")
            _write_bounded(response, output, limit, deadline, check_cancelled)
    except HTTPError as exc:
        raise UpgradeError("no_release" if latest and exc.code == 404 else "release_unavailable") from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise UpgradeError("release_unavailable") from exc


def _version(value):
    if not isinstance(value, str) or not re.fullmatch(VERSION, value):
        raise UpgradeError("invalid_version")
    return tuple(map(int, value.split(".")))


def installed_version():
    try:
        version = (APP_DIR / "VERSION").read_text(encoding="ascii").strip()
        _version(version)
        return version
    except (OSError, ValueError, UpgradeError):
        return None


def _trust_key():
    try:
        parent = TRUST_KEY.parent.lstat()
        if not stat.S_ISDIR(parent.st_mode) or parent.st_uid != 0 or parent.st_mode & 0o022:
            raise UpgradeError("trust_key_required")
        with os.fdopen(os.open(TRUST_KEY, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
                raise UpgradeError("trust_key_required")
            data = stream.read(8193)
            if not data.startswith(b"-----BEGIN PUBLIC KEY-----") or len(data) > 8192:
                raise UpgradeError("trust_key_required")
            return data
    except OSError as exc:
        raise UpgradeError("trust_key_required") from exc


def _asset_url(tag, name):
    return f"https://github.com/{REPO}/releases/download/{tag}/{name}"


def _release(tmp, trust_key, expected=None):
    if expected is None:
        info = tmp / "release.json"
        _download(RELEASE_API, info, 256 * 1024, 12, latest=True)
        metadata = json.loads(info.read_bytes(), object_pairs_hook=unique_object)
        tag = metadata["tag_name"]
        if not isinstance(tag, str) or not tag.startswith("v") or metadata["draft"] is not False or metadata["prerelease"] is not False:
            raise UpgradeError("invalid_release")
        _version(tag[1:])
        for name in (MANIFEST, SIGNATURE, BUNDLE):
            matches = [asset for asset in metadata["assets"] if asset.get("name") == name and asset.get("state") == "uploaded"]
            if len(matches) != 1:
                raise UpgradeError("unsigned_release")
    else:
        _version(expected)
        tag = f"v{expected}"
    manifest, signature, key = (tmp / name for name in (MANIFEST, SIGNATURE, "key.pem"))
    key.write_bytes(trust_key)
    _download(_asset_url(tag, MANIFEST), manifest, 8192, 10)
    _download(_asset_url(tag, SIGNATURE), signature, 8192, 10)
    result = run_cmd(["/usr/bin/openssl", "dgst", "-sha256", "-verify", str(key),
                      "-signature", str(signature), str(manifest)], timeout=5)
    if result.returncode == 127:
        raise UpgradeError("signature_tool_missing")
    if result.returncode != 0:
        raise UpgradeError("invalid_signature")
    raw = manifest.read_bytes()
    data = json.loads(raw, object_pairs_hook=unique_object)
    if (not isinstance(data, dict) or set(data) != {"schema", "version", "min_version", "sha256", "project"}
            or type(data["schema"]) is not int or data["schema"] != 1 or data["project"] != REPO
            or data["version"] != tag[1:] or not isinstance(data["sha256"], str) or not re.fullmatch(DIGEST, data["sha256"])
            or _version(data["min_version"]) >= _version(data["version"])):
        raise UpgradeError("invalid_release")
    return {**data, "manifest_sha256": hashlib.sha256(raw).hexdigest()}


def _unpack(bundle, tmp, version):
    tar_path = tmp / "source.tar"
    with gzip.open(bundle, "rb") as source, tar_path.open("xb") as target:
        _write_bounded(source, target, MAX_UNPACKED)
    root = tmp / "source"
    root.mkdir()
    with tarfile.open(tar_path, "r:") as archive:
        for index, member in enumerate(archive):
            relative = PurePosixPath(member.name)
            if (index >= 4096 or len(member.name) > 512 or not relative.parts or relative.is_absolute()
                    or ".." in relative.parts or any("\\" in part for part in relative.parts)
                    or not (member.isdir() or member.type in (tarfile.REGTYPE, tarfile.AREGTYPE))
                    or member.size < 0 or getattr(member, "sparse", None) is not None):
                raise UpgradeError("invalid_bundle")
            path = root.joinpath(*relative.parts)
            if member.isdir():
                path.mkdir(parents=True, exist_ok=True)
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            with archive.extractfile(member) as source, path.open("xb") as target:
                shutil.copyfileobj(source, target)
    if not (root / "scripts/install.sh").is_file() or (root / "VERSION").read_text(encoding="ascii").strip() != version:
        raise UpgradeError("invalid_bundle")
    return root


def _unit_state():
    result = run_cmd(["/usr/bin/systemctl", "show", "--property=ActiveState", "--value", UNIT], timeout=4)
    return result.stdout.strip()


@contextmanager
def _status_lock(path):
    # Lock only the status transition. Never hold this across a probe or download.
    import fcntl

    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with path.with_suffix(".lock").open("ab") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _read_job(path):
    try:
        return json.loads(path.read_bytes())
    except FileNotFoundError:
        return None


def cancel_upgrade(job):
    if not re.fullmatch(r"[a-f0-9]{32}", job):
        raise UpgradeError("no_matching_upgrade")
    path = state_dir() / STATUS_FILE
    try:
        with _status_lock(path):
            data = _read_job(path)
            if not data or data["id"] != job:
                raise UpgradeError("no_matching_upgrade")
            if data["status"] == "cancelled":
                return data
            if data["status"] != "running" or data["phase"] not in ("checking", "downloading"):
                raise UpgradeError("cancel_too_late")
            data["cancel_requested"] = True
            replace_bytes(path, json.dumps(data).encode())
        return data
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise UpgradeError("status_unavailable") from exc


def upgrade_status():
    try:
        path = state_dir() / STATUS_FILE
        if not path.is_file():
            return None
        data = json.loads(path.read_bytes())
        if data["status"] == "running" and _unit_state() in ("inactive", "failed"):
            if data.get("cancel_requested") and data["phase"] in ("checking", "downloading"):
                return {**data, "status": "cancelled", "phase": "done"}
            status, error = _installation_result(data)
            if status == "failed" and error == "install_failed":
                status, error = "interrupted", "interrupted"
            return {**data, "status": status, "phase": "done", "error": error}
        return data
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise UpgradeError("status_unavailable") from exc


def host_readiness():
    result = run_cmd(["/usr/bin/python3", "-B", str(APP_DIR / "scripts/install_check.py"), "--json"], timeout=60)
    try:
        report = json.loads(result.stdout)
        if result.returncode not in (0, 1) or not isinstance(report, dict) or report.get("read_only") is not True:
            raise ValueError()
    except (ValueError, TypeError) as exc:
        raise UpgradeError("readiness_unavailable") from exc
    return report


def _host_blocker():
    report = host_readiness()
    if any(check["code"] == "apt_sources" and not check["ok"] for check in report.get("checks", [])):
        return "package_sources_unavailable"
    if not report["upgrade_ready"]:
        return "host_not_ready"
    return None


def _local_blockers(current):
    if not current:
        return ["manual_install_required"]
    if os.environ.get("SELFHOST_NAS_CONFIG", "/etc/selfhost-nas/config.yaml") != "/etc/selfhost-nas/config.yaml":
        return ["custom_config"]
    history = operation_history(limit=1)
    if history["needs_review"]:
        return ["review_required"]
    if history["busy"]:
        return ["operation_busy"]
    state = _unit_state()
    if state in ("active", "activating", "reloading", "deactivating"):
        return ["upgrade_running"]
    if state not in ("inactive", "failed"):
        return ["status_unavailable"]
    return []


def _compatibility(current, release):
    if _version(release["version"]) <= _version(current):
        raise UpgradeError("up_to_date")
    if _version(current) < _version(release["min_version"]):
        raise UpgradeError("intermediate_required")


def upgrade_plan():
    current = installed_version()
    plan = {"installed_version": current, "candidate": None, "blockers": []}
    try:
        if not current:
            raise UpgradeError("manual_install_required")
        key = _trust_key()
        with tempfile.TemporaryDirectory(prefix="nas-update-plan.") as directory:
            release = _release(Path(directory), key)
        plan["candidate"] = {name: release[name] for name in ("version", "min_version", "manifest_sha256")}
        _compatibility(current, release)
        plan["blockers"] = _local_blockers(current)
        if not plan["blockers"]:
            blocker = _host_blocker()
            if blocker:
                plan["blockers"] = [blocker]
    except UpgradeError as exc:
        plan["blockers"] = [str(exc)]
    except (ValueError, KeyError, TypeError, AttributeError, OSError):
        plan["blockers"] = ["invalid_release"]
    return plan


def start_upgrade(version, fingerprint):
    if not re.fullmatch(VERSION, version) or not re.fullmatch(DIGEST, fingerprint):
        raise UpgradeError("invalid_release")
    current = installed_version()
    blockers = _local_blockers(current)
    if blockers:
        raise UpgradeError(blockers[0])
    if _version(version) <= _version(current):
        raise UpgradeError("up_to_date")
    _trust_key()
    job = uuid.uuid4().hex
    result = run_cmd([
        "/usr/bin/systemd-run", f"--unit={UNIT}", "--collect", "--service-type=exec",
        "--property=RuntimeMaxSec=45min", "--property=UMask=0077",
        f"--setenv=PYTHONPATH={APP_DIR / 'backend'}", f"--setenv=SELFHOST_NAS_STATE_DIR={state_dir()}",
        "/usr/bin/python3", "-B", "-m", "app.services.hub_upgrade", job, current, version, fingerprint,
    ], timeout=15)
    if result.returncode:
        if _unit_state() in ("active", "activating", "deactivating"):
            raise UpgradeError("upgrade_running")
        raise UpgradeError("launch_unconfirmed")
    return {"id": job, "installed_version": current, "target_version": version, "status": "running", "phase": "checking"}


def _installation_result(entry):
    record = read_operation(entry["id"])
    current = installed_version()
    if record and record["status"] == "succeeded" and current == entry["target_version"]:
        return "succeeded", None
    rollback = ((record or {}).get("result") or {}).get("rollback")
    if current == entry["installed_version"] and (not record or rollback in ("restored", "not_started")):
        return "failed", "rolled_back" if rollback == "restored" else "install_failed"
    return "interrupted", "recovery_unconfirmed"


def _execute(job, current, version, fingerprint):
    entry = {"id": job, "installed_version": current, "target_version": version}
    path = state_dir() / STATUS_FILE

    def cancellation_pending():
        data = _read_job(path)
        return data and data["id"] == job and data.get("cancel_requested")

    def check_cancelled():
        if cancellation_pending():
            raise UpgradeError("cancelled")

    def publish(status, phase, **details):
        with _status_lock(path):
            if cancellation_pending():
                if status == "running":
                    raise UpgradeError("cancelled")
                status, details = "cancelled", {}
            replace_bytes(path, json.dumps({**entry, "status": status, "phase": phase, **details}).encode())

    publish("running", "checking")
    installer_started = False
    try:
        if installed_version() != current:
            raise UpgradeError("version_changed")
        blocker = _host_blocker()
        if blocker:
            raise UpgradeError(blocker)
        check_cancelled()
        key = _trust_key()
        with tempfile.TemporaryDirectory(dir=APP_DIR.parent, prefix="selfhost-nas-update.") as directory:
            tmp = Path(directory)
            release = _release(tmp, key, expected=version)
            _compatibility(current, release)
            if release["manifest_sha256"] != fingerprint:
                raise UpgradeError("release_changed")
            publish("running", "downloading")
            bundle = tmp / BUNDLE
            _download(_asset_url(f"v{version}", BUNDLE), bundle, MAX_BUNDLE, 180, check_cancelled=check_cancelled)
            with bundle.open("rb") as source:
                if hashlib.file_digest(source, "sha256").hexdigest() != release["sha256"]:
                    raise UpgradeError("invalid_checksum")
            root = _unpack(bundle, tmp, version)
            publish("running", "installing")
            env = {**os.environ, "SELFHOST_NAS_UPGRADE_JOB": job, "SELFHOST_NAS_UPGRADE_FROM": current}
            env.pop("PYTHONPATH", None)
            installer_started = True
            subprocess.run(["/bin/bash", str(root / "scripts/install.sh")], env=env, cwd=root, check=False)
        status, error = _installation_result(entry)
        publish(status, "done", error=error)
        return 0 if status == "succeeded" else 1
    except UpgradeError as exc:
        if str(exc) == "cancelled":
            publish("cancelled", "done")
            return 0
        publish("failed", "done", error=str(exc))
    except (CoordinationUnavailable, OSError, ValueError, KeyError, AttributeError, TypeError, EOFError, tarfile.TarError):
        LOGGER.exception("Hub upgrade could not be completed")
        publish("interrupted" if installer_started else "failed", "done",
                error="recovery_unconfirmed" if installer_started else "invalid_bundle")
    return 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for argument in ("job", "current", "version", "fingerprint"):
        parser.add_argument(argument)
    args = parser.parse_args()
    if (os.geteuid() != 0 or not re.fullmatch(r"[a-f0-9]{32}", args.job)
            or not re.fullmatch(VERSION, args.current) or not re.fullmatch(VERSION, args.version)
            or not re.fullmatch(DIGEST, args.fingerprint)):
        parser.error("Invalid local upgrade request")
    raise SystemExit(_execute(args.job, args.current, args.version, args.fingerprint))
