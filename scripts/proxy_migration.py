#!/usr/bin/env python3
"""Preserve an owned legacy proxy and its TLS state during native activation.

Only called by the root installer under its host lock. No user containers are
removed, no data volumes are deleted, and the original restart policy is saved
durably before any mutation. The saved state is also used by installer rollback.
"""
import argparse
import base64
import json
import os
import re
import shlex
import socket
import subprocess
import tempfile
from pathlib import Path

NAME = "selfhost-nas-caddy"
UNIT = Path("/etc/systemd/system/selfhost-nas-proxy.service")
DATA = Path("/var/lib/selfhost-nas-proxy")
MARKER = ".selfhost-nas-owned-proxy"
CADDYFILE = Path("/etc/selfhost-nas/Caddyfile")
ADMIN = 'unix//run/selfhost-nas-proxy/admin.sock'


def secure_admin(text):
    """Preserve custom site/global rules, refuse unknown admin policies."""
    lines = text.splitlines(keepends=True)
    first = next((i for i,line in enumerate(lines) if line.strip() and not line.lstrip().startswith('#')), None)
    if first is None:
        raise ValueError('The proxy configuration is empty')
    admins = [(i,re.fullmatch(r'([ \t]*)admin[ \t]+([^#\r\n]*?)([ \t]*(?:#[^\r\n]*)?)(\r?\n)?',line))
              for i,line in enumerate(lines) if re.match(r'^[ \t]*admin(?:[ \t]|$)',line)]
    if len(admins)>1:
        raise ValueError('Multiple proxy admin directives require manual review')
    if admins:
        if not re.fullmatch(r'\s*\{[ \t]*(?:#[^\r\n]*)?\r?\n?',lines[first]):
            raise ValueError('Proxy admin directive must be in a recognized global block')
        i,match=admins[0]
        if not match or match.group(2).strip() not in (ADMIN,'localhost:2019','127.0.0.1:2019'):
            raise ValueError('Custom proxy admin policy requires manual review before switching to the protected local socket')
        lines[i]=match.group(1)+'admin '+ADMIN+match.group(3)+(match.group(4) or '')
        return ''.join(lines)
    if lines[first].lstrip().startswith('{'):
        if not re.fullmatch(r'\s*\{[ \t]*(?:#[^\r\n]*)?\r?\n?',lines[first]):
            raise ValueError('Compact or dynamic proxy global configuration requires manual review')
        lines.insert(first+1,'    admin '+ADMIN+'\n')
        return ''.join(lines)
    return '{\n    admin '+ADMIN+'\n}\n\n'+text


def run(args, *, check=True):
    result = subprocess.run(args, capture_output=True, text=True, timeout=90)
    if check and result.returncode:
        raise RuntimeError(f"Proxy migration command failed: {args[:2]}: {result.stderr.strip()[:400]}")
    return result


def write_state(path, state):
    write_content(path, json.dumps(state).encode())


def write_content(path, content, mode=0o600):
    fd, name = tempfile.mkstemp(prefix=".proxy-state-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            os.fchmod(stream.fileno(), mode)
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
        fd = os.open(path.parent, os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    finally:
        Path(name).unlink(missing_ok=True)


def validate_legacy(row):
    labels = row.get("Config", {}).get("Labels") or {}
    mounts = {mount.get("Destination"): mount for mount in row.get("Mounts", [])}
    if labels.get("com.docker.compose.project") != "selfhost-nas-proxy" or labels.get("com.docker.compose.service") != "caddy":
        raise ValueError("A container named selfhost-nas-caddy is not owned by this project; it was left untouched")
    for destination, source in (("/etc/caddy/Caddyfile", "/etc/selfhost-nas/Caddyfile"), ("/srv/hub", "/opt/selfhost-nas/frontend/dist")):
        mount = mounts.get(destination, {})
        if mount.get("Type") != "bind" or mount.get("Source") != source or mount.get("RW") is not False:
            raise ValueError("Legacy proxy mount ownership could not be confirmed; no container was changed")
    policy = row.get("HostConfig", {}).get("RestartPolicy", {})
    if policy.get("Name") not in ("no", "always", "unless-stopped", "on-failure"):
        raise ValueError("Unrecognized legacy restart policy")
    return {"id": row["Id"], "running": bool(row["State"]["Running"]), "policy": policy}


def snapshot(path, policy=None):
    if UNIT.exists() and "Self-Host NAS management proxy" not in UNIT.read_text():
        raise ValueError("The native proxy service belongs to another installation")
    ids = run(["docker", "ps", "-aq", "--filter", "name=^/" + NAME + "$"]).stdout.split()
    legacy = None
    if ids:
        if len(ids) != 1:
            raise ValueError("Ambiguous legacy proxy identity")
        legacy = validate_legacy(json.loads(run(["docker", "inspect", ids[0]]).stdout)[0])
    if not UNIT.exists() and not (legacy and legacy["running"]):
        ports = [80]
        if CADDYFILE.is_file() and not CADDYFILE.is_symlink() and ":443" in CADDYFILE.read_text(errors="ignore"):
            ports = [80, 443]
        for port in ports:
            try:
                with socket.socket() as listener:
                    listener.bind(("0.0.0.0", port))
            except OSError:
                raise ValueError(f"TCP {port} is occupied by an unowned listener; stop or reconfigure that service before installing the NAS proxy") from None
    state = {"legacy": legacy, "native_preexisting": UNIT.exists(), "handoff_started": False}
    if CADDYFILE.is_symlink():
        raise ValueError("The proxy configuration is a symbolic link; review its target before migrating")
    if not CADDYFILE.is_file():
        raise ValueError("Proxy configuration file was not found; check /etc/selfhost-nas/Caddyfile")
    before = CADDYFILE.read_bytes()
    after = re.sub(r"(?m)^([ \t]*header_up[ \t]+Host[ \t]+)\{host\}([ \t]*\r?)$", r"\1{hostport}\2", before.decode()).encode()
    after = secure_admin(after.decode()).encode()
    if policy:
        proposed = json.loads(policy.read_text())
        tokens = shlex.split(after.decode(), comments=True)
        if any(tokens == shlex.split(previous, comments=True) for previous in proposed["legacy"]):
            after = proposed["candidate"].encode()
    state.update(caddyfile_before=base64.b64encode(before).decode(), caddyfile_after=base64.b64encode(after).decode(), caddyfile_mode=CADDYFILE.stat().st_mode & 0o777)
    write_state(path, state)


def handoff(path):
    state = json.loads(path.read_text())
    legacy = state["legacy"]
    if legacy:
        current = validate_legacy(json.loads(run(["docker", "inspect", legacy["id"]]).stdout)[0])
        if current["id"] != legacy["id"]:
            raise ValueError("Legacy proxy identity changed before activation")
    if not state["native_preexisting"] and DATA.exists() and not (DATA / MARKER).is_file():
        raise ValueError("Native proxy state directory already contains unowned data")
    if "caddyfile_before" in state and CADDYFILE.read_bytes() != base64.b64decode(state["caddyfile_before"]):
        raise ValueError("Proxy configuration changed during staging; no handoff was performed")
    state["handoff_started"] = True
    state["legacy_mutated"] = bool(legacy and (not state["native_preexisting"] or legacy["running"] or legacy["policy"]["Name"] != "no"))
    write_state(path, state)
    if legacy and state["legacy_mutated"]:
        run(["docker", "update", "--restart=no", legacy["id"]])
        run(["docker", "stop", "--time", "20", legacy["id"]])
    if state.get("caddyfile_before") != state.get("caddyfile_after"):
        write_content(CADDYFILE, base64.b64decode(state["caddyfile_after"]), state["caddyfile_mode"])
    if not state["native_preexisting"]:
        DATA.mkdir(mode=0o700, parents=True, exist_ok=True)
        (DATA / MARKER).touch(mode=0o600, exist_ok=True)
        if legacy:
            for name in ("data", "config"):
                target = DATA / name
                # Retain the old state and copy it again after a failed attempt.
                # No destination outside the dedicated owned state is used.
                target.mkdir(mode=0o700, exist_ok=True)
                run(["docker", "cp", legacy["id"] + f":/{name}/.", str(target)])
        try:
            import pwd
            pw = pwd.getpwnam("selfhost-nas-proxy")
            os.chown(DATA, pw.pw_uid, pw.pw_gid)
            for root_dir, dirs, files in os.walk(DATA, followlinks=False):
                for entry in [*dirs, *files]:
                    entry_path = Path(root_dir) / entry
                    if not entry_path.is_symlink():
                        os.chown(entry_path, pw.pw_uid, pw.pw_gid)
        except (KeyError, PermissionError):
            pass
        run(["sync", "-f", str(DATA)])


def rollback(path):
    state = json.loads(path.read_text())
    if not state.get("handoff_started"):
        return
    if "caddyfile_before" in state:
        before, after = (base64.b64decode(state[key]) for key in ("caddyfile_before", "caddyfile_after"))
        current = CADDYFILE.read_bytes()
        if current not in (before, after):
            raise ValueError("Proxy configuration changed outside the upgrade; automatic rollback will not overwrite that edit")
        if current != before:
            write_content(CADDYFILE, before, state["caddyfile_mode"])
    legacy = state["legacy"]
    if legacy and state.get("legacy_mutated", True):
        validate_legacy(json.loads(run(["docker", "inspect", legacy["id"]]).stdout)[0])
        policy = legacy["policy"]["Name"]
        retries = legacy["policy"].get("MaximumRetryCount", 0)
        if policy == "on-failure" and retries:
            policy += f":{int(retries)}"
        run(["docker", "update", "--restart=" + policy, legacy["id"]])
        if legacy["running"]:
            run(["docker", "start", legacy["id"]])


def retire():
    """Remove the stopped legacy proxy container once the native proxy runs.

    Called only after a committed, health-checked installation. Its TLS state
    was copied to the native proxy at handoff; the Docker volumes are kept.
    """
    if not UNIT.exists() or run(["systemctl", "is-active", "--quiet", UNIT.name], check=False).returncode:
        return
    ids = run(["docker", "ps", "-aq", "--filter", "name=^/" + NAME + "$"], check=False).stdout.split()
    if len(ids) != 1:
        return
    legacy = validate_legacy(json.loads(run(["docker", "inspect", ids[0]]).stdout)[0])
    if legacy["running"]:
        return  # Someone started it deliberately; leave it alone.
    run(["docker", "rm", legacy["id"]])
    print("Removed the retired Docker proxy container (the native proxy serves the dashboard).")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("snapshot", "handoff", "rollback", "retire"))
    parser.add_argument("state", type=Path, nargs="?")
    parser.add_argument("--policy", type=Path)
    args = parser.parse_args()
    if os.geteuid() != 0:
        raise SystemExit("Proxy migration requires the root installer")
    if args.action == "retire":
        retire()
    elif args.state is None:
        parser.error("this action needs the state file")
    elif args.action == "snapshot":
        snapshot(args.state, args.policy)
    else:
        globals()[args.action](args.state)
