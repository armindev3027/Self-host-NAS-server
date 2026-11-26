#!/usr/bin/env python3
"""Read-only install diagnostics; no packages, disks or services are changed."""
import argparse
import json
import os
import platform
import shutil
import socket
import subprocess
import sys
from pathlib import Path


def _command(argv):
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _os_release():
    try:
        return platform.freedesktop_os_release()
    except OSError:
        return {}


def _port_free(port):
    try:
        with socket.socket() as connection:
            connection.bind(("0.0.0.0", port))
        return True
    except OSError:
        return False


def collect_checks():
    checks = []
    def check(code, ok, detail, severity="error"):
        checks.append({"code": code, "ok": bool(ok), "severity": severity, "detail": detail})
    release = _os_release()
    try:
        version = tuple(int(piece) for piece in release.get("VERSION_ID", "0").split("."))
    except ValueError:
        version = (0,)
    supported = release.get("ID") == "ubuntu" and version >= (24, 4) or release.get("ID") == "debian" and version >= (12,)
    check("platform", platform.system() == "Linux" and supported, "Requires Ubuntu 24.04+ or Debian 12+; platform detection does not replace release testing")
    check("architecture", platform.machine() in ("x86_64", "aarch64"), "Requires 64-bit x86 or ARM")
    check("systemd", Path("/run/systemd/system").is_dir(), "Run on a booted systemd host, not an ordinary application container")
    check("python", sys.version_info >= (3, 11), "Python 3.11+ is required")
    ancestor = Path("/opt")
    while not ancestor.exists():
        ancestor = ancestor.parent
    check("staging_space", shutil.disk_usage(ancestor).free >= 2 * 1024**3, "At least 2 GiB free is needed for staging, in addition to application and rollback storage")
    app = Path("/opt/selfhost-nas")
    check("application_path", not app.is_symlink() and not os.path.ismount(app) and (not app.exists() or app.is_dir()), "Application code must use a regular OS directory, not a symlink or mountpoint")
    for port in (80, 8090):
        free = _port_free(port)
        check(f"port_{port}", free or app.is_dir(), f"TCP {port} must be available or owned by the existing NAS installation; existing ownership still needs runtime verification")
    if shutil.which("docker"):
        check("docker_daemon", _command(["docker", "info"]), "Docker must be reachable for installation; non-root users may need to rerun diagnostics with sudo", "warn")
        check("docker_compose", _command(["docker", "compose", "version"]), "Docker Compose v2 must be available; do not replace existing Docker blindly", "warn")
    check("installation_matrix", False, "Fresh-install, reboot, rollback and ARM64 validation on disposable VMs remain release gates", "warn")
    return checks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    checks = collect_checks()
    result = {"read_only": True, "ready": not any(not item["ok"] and item["severity"] == "error" for item in checks), "checks": checks}
    if args.json:
        print(json.dumps(result))
    else:
        for item in checks:
            print(f"{'OK' if item['ok'] else 'WARN' if item['severity'] == 'warn' else 'FAIL'}: {item['code']}: {item['detail']}")
    return 0 if result["ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
