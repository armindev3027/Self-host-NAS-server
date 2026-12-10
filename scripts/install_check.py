#!/usr/bin/env python3
"""Read-only host readiness used by the installer and the owner dashboard."""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path, PurePosixPath

sys.path.insert(0, str(Path(__file__).resolve().parent))
from install_ports import check_control_port, check_proxy_port, port_free as _port_free

APP_DIR = Path("/opt/selfhost-nas")
CONFIG_PATH = Path("/etc/selfhost-nas/config.yaml")
MIN_STAGING_BYTES = 2 * 1024**3
CORE_PACKAGES = ("python3", "python3-venv", "python3-pip", "python3-yaml", "rsync", "curl", "openssl", "git", "iproute2", "util-linux")
OPTIONAL_PROFILES = {
    "samba": ("samba", "samba-common-bin", "python3-samba"),
    "encrypted_backup": ("restic",),
    "discovery": ("avahi-daemon",),
    "smart": ("smartmontools",),
    "lvm": ("lvm2",),
    "disk_tools": ("parted", "e2fsprogs", "btrfs-progs", "ntfs-3g", "exfatprogs"),
}
MIN_RESTIC = (0, 14, 0)


def _probe(*argv):
    try:
        result = subprocess.run(argv, capture_output=True, text=True, timeout=4, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout.strip() if result.returncode == 0 else None


def _version(output):
    match = re.fullmatch(r"v?(\d+)\.(\d+)(?:\.(\d+))?(?:[-+][\w.+~:-]+)?", output or "")
    if not match:
        return None
    return tuple(int(part or "0") for part in match.groups())


def _os_release():
    try:
        return platform.freedesktop_os_release()
    except OSError:
        return {}


def _configuration():
    path = Path(os.environ.get("SELFHOST_NAS_CONFIG", str(CONFIG_PATH)))
    if not path.exists():
        return {}, "The installed NAS configuration is missing." if APP_DIR.is_dir() else None
    if not path.is_file():
        return {}, "The installed configuration path does not refer to a regular file."
    try:
        import yaml
    except ImportError:
        return {}, "Install python3-yaml or run diagnostics with the installed NAS Python environment to inspect settings."
    try:
        loaded = yaml.safe_load(path.read_bytes())
        if not isinstance(loaded, dict) or any(not isinstance(loaded.get(key, {}), dict) for key in ("app", "storage", "modules")):
            raise ValueError()
        if any(not isinstance(loaded.get("modules", {}).get(key, {}), dict) for key in ("immich", "filebrowser", "mirror_backup", "samba")):
            raise ValueError()
        if not isinstance(loaded.get("storage", {}).get("custom_watch_dirs", []), list):
            raise ValueError()
        return loaded, None
    except (OSError, ValueError, yaml.YAMLError):
        return {}, "The installed NAS settings could not be read. Review the configuration before relying on upgrade readiness."


def host_build():
    node = _probe("node", "--version")
    version = _version(node)
    supported = version and ((version[0] == 20 and version[1] >= 19) or version >= (22, 12, 0))
    npm = _probe("npm", "--version") if supported else None
    return bool(npm and _version(npm)), node


def compose_version():
    output = _probe("docker", "compose", "version", "--short")
    version = _version(output)
    return output if version and version >= (2, 0, 0) else None


def _docker_endpoint():
    if os.environ.get("DOCKER_HOST") and not os.environ.get("DOCKER_CONTEXT"):
        return os.environ["DOCKER_HOST"]
    return _probe("docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}")


def _storage_check(path, uuid, filesystem_path, single_disk, reserve_bytes):
    target = Path(path)
    if not target.is_absolute() or not target.is_dir():
        return "blocked", "The configured storage folder is unavailable. Reconnect or mount the original disk."
    output = _probe("findmnt", "-J", "-o", "TARGET,UUID,FSTYPE,FSROOT", "--target", path)
    try:
        rows = json.loads(output or "{}")["filesystems"]
        if len(rows) != 1:
            raise ValueError()
        row = rows[0]
        mount = Path(row["target"]).resolve()
        relative = target.resolve().relative_to(mount)
        registered_path = str(PurePosixPath(row.get("fsroot") or "/") / relative.as_posix())
        if row["fstype"] not in {"ext4", "xfs", "btrfs", "zfs"}:
            return "incompatible", "The configured NAS storage needs a supported local Linux filesystem."
        on_system_disk = mount == Path(mount.anchor)
        if on_system_disk and not (single_disk and target.resolve() == Path("/srv/selfhost-nas")):
            return "blocked", "The path resolves to the OS filesystem instead of the original mounted disk."
        if not uuid:
            return "blocked", "Confirm the original disk in Storage before allowing writes or dashboard upgrades."
        if uuid != row.get("uuid") or filesystem_path and filesystem_path != registered_path:
            return "blocked", "The mounted filesystem does not match the saved identity."
        if shutil.disk_usage(target).free <= reserve_bytes:
            return "blocked", "Free space on the configured disk is below its safety reserve."
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return "blocked", "The mounted filesystem identity or available space could not be confirmed."
    return "ready", "The original filesystem is present with enough free space."


def _physical_disks(path):
    output = _probe("findmnt", "-J", "-o", "SOURCE,FSTYPE", "--target", path)
    try:
        row, = json.loads(output or "{}")["filesystems"]
        if row["fstype"] == "btrfs":
            topology = _probe("btrfs", "filesystem", "show", "--raw", path) or ""
            count = re.search(r"Total devices\s+(\d+)", topology)
            members = re.findall(r"devid\s+\d+\s+size\s+\d+\s+used\s+\d+\s+path\s+(.+)", topology)
            if not count or len(members) != int(count[1]):
                return set()
        elif row["fstype"] in {"ext4", "xfs"}:
            members = [row["source"].split("[", 1)[0]]
        else:
            return set()
    except (KeyError, TypeError, ValueError, AttributeError):
        return set()
    disks = set()
    for member in members:
        member = member.strip()
        if not member.startswith("/dev/"):
            return set()
        rows = _probe("lsblk", "--inverse", "--raw", "--noheadings", "--output", "TYPE,MAJ:MIN", "--", member) or ""
        ancestors = re.findall(r"^disk\s+(\d+:\d+)$", rows, flags=re.MULTILINE)
        if not ancestors:
            return set()
        disks.update(ancestors)
    return disks


def _network_paths(cfg, configuration_known):
    if not configuration_known:
        return []
    modules = cfg.get("modules", {})
    https = modules.get("caddy_https") is True
    web_port = 443 if https else 80
    paths = [{"service": "dashboard", "access": "proxy", "port": web_port}]
    defaults = {"filebrowser": 80, "samba": 445, "immich": 2283}
    for service, port in defaults.items():
        selection = modules.get(service, {})
        if not isinstance(selection, dict):
            continue
        if selection.get("enabled", True) is not True:
            continue
        access = "proxy" if service == "filebrowser" else "direct"
        port = web_port if access == "proxy" else selection.get("port", port) if service == "immich" else port
        if type(port) is int and 1 <= port <= 65535:
            paths.append({"service": service, "access": access, "port": port})
    return paths


def collect_checks():
    checks = []
    cfg, config_issue = _configuration()
    configured = cfg.get("app", {}).get("wizard_completed") is True
    features = cfg.get("modules", {})

    def check(code, label, status, detail, *, scope="base", version=None):
        ok = status == "ready"
        severity = "error" if scope == "base" and status in ("blocked", "incompatible") else "info" if ok else "warn"
        checks.append({"code": code, "label": label, "status": status, "scope": scope, "ok": ok,
                       "severity": severity, "detail": detail, "version": version})

    release = _os_release()
    name, release_version = release.get("ID"), release.get("VERSION_ID", "")
    try:
        version = tuple(int(piece) for piece in release_version.split("."))
    except ValueError:
        version = (0,)
    supported = platform.system() == "Linux" and (name == "ubuntu" and version >= (24, 4) or name == "debian" and version >= (12,))
    check("platform", "Operating system", "ready" if supported else "incompatible",
          "Use Ubuntu 24.04 or Debian 12 for the tested release profile.", version=release.get("PRETTY_NAME") or release_version)
    arch = platform.machine()
    check("architecture", "Architecture", "ready" if arch in ("x86_64", "aarch64") else "incompatible",
          "The release test matrix covers x86-64; ARM64 needs separate validation.", version=arch)
    check("systemd", "systemd", "ready" if Path("/run/systemd/system").is_dir() else "blocked",
          "A booted Linux host with systemd is required.")
    python = _probe("python3", "--version")
    python_version = python.removeprefix("Python ") if python else None
    host_python = _version(python_version)
    python_status = "ready" if host_python and host_python >= (3, 11, 0) else "incompatible" if python else "installable"
    check("python", "Python", python_status, "The system Python must be 3.11 or newer.", version=python_version)
    venv_missing = _probe("dpkg-query", "-W", "-f=${db:Status-Status}", "python3-venv") != "installed"
    missing = [tool for tool in ("rsync", "curl", "openssl", "git", "ss", "flock", "findmnt") if not shutil.which(tool)]
    if venv_missing:
        missing.append("python3-venv")
    if importlib.util.find_spec("yaml") is None:
        missing.append("python3-yaml")
    check("base_tools", "Base system packages", "installable" if missing else "ready",
          f"Installer provisions: {', '.join(missing)}." if missing else "The base command-line tools and Python packages were found.")
    ancestor = next((path for path in (APP_DIR.parent, Path("/")) if path.exists()), Path("/"))
    try:
        free = shutil.disk_usage(ancestor).free
    except OSError:
        free = None
    check("staging_space", "Staging and rollback space", "ready" if free is not None and free >= MIN_STAGING_BYTES else "blocked",
          "Allow at least 2 GiB free under /opt for staging in addition to the installation and the previous release."
          + (f" Available: {free / 1024**3:.2f} GiB." if free is not None else " Space could not be measured."))
    app_valid = not APP_DIR.is_symlink() and not os.path.ismount(APP_DIR) and (not APP_DIR.exists() or APP_DIR.is_dir())
    check("application_path", "Installation directory", "ready" if app_valid else "blocked",
          "/opt/selfhost-nas must be a regular directory on the host filesystem.")

    docker = shutil.which("docker")
    endpoint = _docker_endpoint() if docker else None
    local_docker = endpoint in ("unix:///var/run/docker.sock", "unix:///run/docker.sock")
    daemon = _probe("docker", "info", "--format", "{{.ServerVersion}}") if local_docker else None
    if not docker:
        docker_status, docker_detail = "installable", "The installer can provision the local Docker Engine used to prepare the NAS release."
    elif os.path.realpath(docker).startswith("/snap/"):
        # Ubuntu Server's installer offers Docker as a snap; it has no
        # docker.service and cannot be managed or guarded by this NAS.
        docker_status, docker_detail = "blocked", "Docker from Snap is not supported. Remove it with: sudo snap remove docker   then run this check again; the installer sets up Docker itself."
    elif not local_docker:
        docker_status, docker_detail = "blocked", "Select the local system Docker Engine. A remote or unverified context is not suitable for NAS installation."
    elif daemon:
        docker_status, docker_detail = "ready", "The local Docker Engine is reachable."
    else:
        state = _probe("systemctl", "show", "docker.service", "--property=ActiveState", "--value")
        docker_status = "installable" if state == "inactive" else "blocked"
        docker_detail = "The local Docker service is installed and stopped." if state == "inactive" else "Check the local Docker service and permissions. Run CLI diagnostics with sudo."
    check("docker_daemon", "Docker Engine", docker_status, docker_detail, version=daemon)
    compose = compose_version() if local_docker else None
    compose_hint = ("Needed for Immich and FileBrowser. On Debian 12, add Docker's official APT repository first (see README); the installer then installs docker-compose-plugin."
                    if _os_release().get("ID") == "debian" else
                    "Needed for Immich and FileBrowser. The installer installs it automatically (docker-compose-v2).")
    compose_needed = configured and any(
        features.get(module, {}).get("enabled", True) and features.get(module, {}).get("managed_by_hub")
        for module in ("immich", "filebrowser")
    )
    check("docker_compose", "Docker Compose", "ready" if compose else "blocked" if compose_needed else "optional",
          "Required for the Immich and FileBrowser deployment actions." if compose else compose_hint,
          scope="configured" if compose_needed else "feature", version=compose)
    host_node, node = host_build()
    check("web_build", "Web build", "ready" if host_node else "optional",
          "Compatible local Node.js and npm were found." if host_node else "The installer can build with pinned Node 22 artifacts.",
          scope="feature", version=node)

    for port in (80, 8090, 443) if features.get("caddy_https") is True else (80, 8090):
        label = f"TCP {port}"
        if _port_free(port):
            check(f"port_{port}", label, "ready", f"{label} is available.")
            continue
        try:
            if port == 8090:
                check_control_port()
            else:
                check_proxy_port(port, allow_legacy=local_docker)
        except (ValueError, OSError, subprocess.SubprocessError):
            output = _probe("ss", "-H", "-ltnp", f"sport = :{port}") or ""
            processes = sorted(set(re.findall(r'\("([A-Za-z0-9_.+-]{1,48})",pid=', output)))
            owner = " Listener: " + ", ".join(processes[:4]) + "." if processes else ""
            check(f"port_{port}", label, "blocked",
                  f"{label} is used by another program.{owner} The NAS dashboard needs this port. If you do not need that program, stop it "
                  f"(for example: sudo systemctl disable --now apache2) and run this check again. Run the check with sudo to see the program name.")
        else:
            check(f"port_{port}", label, "ready", f"{label} belongs to this installation.")

    samba = all(shutil.which(tool) for tool in ("smbd", "testparm", "smbpasswd", "pdbedit"))
    samba_required = configured and features.get("samba", {}).get("enabled", True)
    check("samba", "Samba", "ready" if samba else "blocked" if samba_required else "optional",
          "Samba and its account tools are available." if samba else "Needed for LAN file sharing. The installer installs it automatically.",
          scope="configured" if samba_required else "feature")
    restic = _probe("restic", "version")
    restic_match = re.match(r"restic (\d+\.\d+\.\d+)", restic or "")
    restic_version = restic_match[1] if restic_match else None
    restic_status = "ready" if restic_version and _version(restic_version) >= MIN_RESTIC else "incompatible" if shutil.which("restic") else "optional"
    check("encrypted_backup", "Restic", restic_status, "Encrypted backups require Restic 0.14 or newer.",
          scope="feature", version=restic_version)
    mirror_enabled = configured and features.get("mirror_backup", {}).get("enabled", True)
    rsync_fsync = "--fsync" in (_probe("rsync", "--help") or "")
    check("mirror_rsync", "Mirror rsync", "ready" if rsync_fsync else "blocked" if mirror_enabled else "optional",
          "Scheduled mirroring needs rsync with --fsync support.",
          scope="configured" if mirror_enabled else "feature")
    for code, label, commands in (
        ("smart", "SMART monitoring", ("smartctl",)),
        ("lvm", "LVM management", ("lvs", "vgs", "pvs")),
        ("discovery", "mDNS discovery", ("avahi-daemon",)),
        ("disk_tools", "Disk preparation", ("parted", "mkfs.ext4", "mkfs.btrfs", "ntfs-3g", "mkfs.exfat")),
    ):
        absent = [command for command in commands if not shutil.which(command)]
        check(code, label, "optional" if absent else "ready",
              "Missing: " + ", ".join(absent) + "." if absent else "The tools for this feature are present.", scope="feature")

    if config_issue:
        check("configuration", "Installed settings", "blocked", config_issue, scope="configured")
    if configured:
        storage = cfg.get("storage", {})
        confirmed = {}
        for role in ("live", "pc_data", "backup"):
            path = storage.get(f"{role}_path")
            if not path:
                if role == "live":
                    check("storage_live", "Live storage", "blocked", "Assign the data disk in Storage.", scope="configured")
                elif role == "backup" and mirror_enabled:
                    check("storage_backup", "Backup storage", "blocked", "Assign a separate backup disk or disable the mirror.", scope="configured")
                continue
            mirror = features.get("mirror_backup", {})
            if role == "backup" and isinstance(mirror, dict) and mirror.get("enabled") is False and not storage.get("archive_path"):
                continue
            try:
                reserve = float(storage.get("system_reserve_gb", 15) if role == "live" and storage.get("single_disk_mode")
                                else storage.get("minimum_free_gb", 1))
                if not 0 <= reserve <= 200:
                    raise ValueError()
                status, detail = _storage_check(path, storage.get(f"{role}_filesystem_uuid"),
                                                storage.get(f"{role}_filesystem_path"),
                                                role == "live" and storage.get("single_disk_mode"),
                                                int(reserve * 1024**3))
            except (TypeError, ValueError, OverflowError):
                status, detail = "blocked", "Review the configured storage path and reserve."
            label = {"live": "Live storage", "pc_data": "PC data storage", "backup": "Backup storage"}[role]
            check(f"storage_{role}", label, status, detail, scope="configured")
            if status == "ready":
                confirmed[role] = path
        if mirror_enabled and "live" in confirmed and "backup" in confirmed:
            source = _physical_disks(confirmed["live"])
            backup = _physical_disks(confirmed["backup"])
            backup_source = source
            if features.get("mirror_backup", {}).get("include_pc_data") is True:
                pc = _physical_disks(confirmed["pc_data"]) if "pc_data" in confirmed else set()
                backup_source = source | pc if source and pc else set()
            for watch in storage.get("custom_watch_dirs") or []:
                if not isinstance(watch, dict) or not watch.get("backup_to_mirror"):
                    continue
                path = watch.get("path")
                disks = _physical_disks(path) if isinstance(path, str) and Path(path).is_absolute() else set()
                backup_source = backup_source | disks if backup_source and disks else set()
            separate = bool(backup_source and backup and not backup_source & backup)
            check("backup_isolation", "Backup disk isolation", "ready" if separate else "blocked",
                  "The selected source and backup filesystems are on separate detected disks." if separate
                  else "Physical separation could not be confirmed. Review the source and backup disks in Storage.",
                  scope="configured")
    return checks, _network_paths(cfg, not config_issue)


def check_package_sources():
    """Verify APT's signed release metadata without changing its live indexes or running hooks."""
    apt = shutil.which("apt-get")
    if not apt:
        return "blocked", "APT is unavailable on this host."
    try:
        with tempfile.TemporaryDirectory(prefix="nas-apt-readiness-") as directory:
            root = Path(directory)
            # Let APT's sandbox access temporary downloads.
            root.chmod(0o755)
            lists = root / "lists"
            (lists / "partial").mkdir(parents=True)
            policy = root / "probe.conf"
            policy.write_text(
                "#clear APT::Update::Pre-Invoke;\n"
                "#clear APT::Update::Post-Invoke;\n"
                "#clear APT::Update::Post-Invoke-Success;\n"
                "#clear Acquire::IndexTargets;\n",
                encoding="ascii",
            )
            result = subprocess.run(
                [apt, "-c", str(policy), "-o", f"Dir::State::lists={lists}",
                 "-o", "Dir::Cache::pkgcache=", "-o", "Dir::Cache::srcpkgcache=",
                 "-o", "APT::Update::Error-Mode=any", "-o", "Acquire::Retries=0",
                 "-o", "Acquire::http::Timeout=6", "-o", "Acquire::https::Timeout=6",
                 "update"],
                capture_output=True, text=True, timeout=24,
                env={**os.environ, "LC_ALL": "C"}, check=False,
            )
            if result.returncode == 0 and any(
                path.name.endswith(("_InRelease", "_Release.gpg")) for path in lists.iterdir()
            ):
                return "ready", "APT verified release metadata from the configured package sources."
            # APT output can include credentials or internal repository paths.
            failure = re.search(r"(?m)^(?:E: Failed to fetch|Err:).*?\s([45][0-9]{2})\s+[A-Za-z]", result.stderr + "\n" + result.stdout)
            detail = f" Repository returned HTTP {failure[1]}." if failure else ""
            return "blocked", "APT could not verify the configured package sources." + detail
    except (OSError, subprocess.TimeoutExpired):
        return "blocked", "APT package sources could not be checked within the time limit."


def readiness(*, check_apt=False):
    checks, paths = collect_checks()
    if check_apt:
        status, detail = check_package_sources()
        checks.append({
            "code": "apt_sources", "label": "APT package sources", "status": status, "detail": detail,
            "scope": "configured", "ok": status == "ready", "severity": "info" if status == "ready" else "warn",
            "version": None,
        })
    base = [item for item in checks if item["scope"] == "base"]
    ready = all(item["ok"] for item in base)
    can_install = all(item["status"] in ("ready", "installable") for item in base)
    return {"read_only": True, "ready": ready, "can_install": can_install,
            "upgrade_ready": APP_DIR.is_dir() and ready and all(item["ok"] for item in checks if item["scope"] == "configured"),
            "checks": checks, "network_paths": paths}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--json", action="store_true")
    action.add_argument("--packages", choices=("base", *OPTIONAL_PROFILES))
    action.add_argument("--host-build", action="store_true")
    action.add_argument("--compose", action="store_true")
    action.add_argument("--upgrade-ready", action="store_true")
    parser.add_argument("--summary", action="store_true", help="End the text report with a ready/not-ready verdict")
    args = parser.parse_args()
    if args.packages:
        print(" ".join(CORE_PACKAGES if args.packages == "base" else OPTIONAL_PROFILES[args.packages]))
        return 0
    if args.host_build:
        return 0 if host_build()[0] else 1
    if args.compose:
        return 0 if compose_version() else 1
    result = readiness(check_apt=args.json or args.upgrade_ready)
    if args.json:
        print(json.dumps(result))
    else:
        for item in result["checks"]:
            print(f"{item['status'].upper()}: {item['label']}: {item['detail']}")
        for route in result["network_paths"]:
            policy = ("Caddy policy" if route["access"] == "proxy" else
                      "direct, limited to trusted networks by the NAS firewall rule" if route["service"] == "immich" else
                      "direct, host network and firewall policy")
            print(f"ACCESS: {route['service']} on TCP {route['port']} ({policy})")
        if args.summary:
            if result["can_install"]:
                print("RESULT: Ready. OPTIONAL lines are not problems; the installer adds what it can. Next: sudo ./scripts/install.sh")
            else:
                print("RESULT: Not ready. Fix the BLOCKED or INCOMPATIBLE lines above, then run this check again.")
    return 0 if result["upgrade_ready" if args.upgrade_ready else "can_install"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
