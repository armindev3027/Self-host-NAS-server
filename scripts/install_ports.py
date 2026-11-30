#!/usr/bin/env python3
"""Read-only verification of an existing control listener before host changes."""
import os
import errno
import json
from pathlib import Path
import re
import socket
import subprocess


def port_free(port):
    for family, address in ((socket.AF_INET, "0.0.0.0"), (socket.AF_INET6, "::")):
        try:
            with socket.socket(family) as listener:
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                if family == socket.AF_INET6:
                    listener.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
                listener.bind((address, port))
        except OSError as exc:
            if family == socket.AF_INET6 and exc.errno in (errno.EAFNOSUPPORT, errno.EPROTONOSUPPORT, errno.EADDRNOTAVAIL):
                continue
            return False
    return True


def check_control_port():
    if port_free(8090):
        return
    unit=Path('/etc/systemd/system/selfhost-nas.service')
    if not unit.is_file() or unit.is_symlink():
        raise ValueError('TCP 8090 is occupied by an unverified service; choose another port for that application before installing')
    info=unit.stat()
    if info.st_uid!=0 or info.st_mode&0o022 or 'ExecStart=/opt/selfhost-nas/.venv/bin/' not in unit.read_text():
        raise ValueError('The existing control service requires OS-owner review')
    main=subprocess.run(['systemctl','show','selfhost-nas.service','--property=MainPID','--value'],capture_output=True,text=True,timeout=10)
    sockets=subprocess.run(['ss','-H','-ltnp','sport = :8090'],capture_output=True,text=True,timeout=10)
    pids=set(re.findall(r'pid=(\d+)',sockets.stdout))
    if main.returncode or sockets.returncode or main.stdout.strip() in ('','0') or pids!={main.stdout.strip()} or any('pid=' not in line for line in sockets.stdout.splitlines()):
        raise ValueError('TCP 8090 is not owned exclusively by the installed NAS service. The unrelated listener was left untouched')


def check_proxy_port(port=80, *, allow_legacy=True):
    from proxy_migration import NAME, UNIT, validate_legacy

    owners = set()
    if UNIT.is_file() and not UNIT.is_symlink():
        info = UNIT.stat()
        if info.st_uid == 0 and not info.st_mode & 0o022 and 'ExecStart=/opt/selfhost-nas/bin/caddy run ' in UNIT.read_text():
            main = subprocess.run(['systemctl', 'show', UNIT.name, '--property=MainPID', '--value'], capture_output=True, text=True, timeout=10)
            if main.returncode == 0 and main.stdout.strip().isdigit() and main.stdout.strip() != "0":
                owners.add(main.stdout.strip())
    if not owners and allow_legacy:
        inspected = subprocess.run(['docker', 'inspect', NAME], capture_output=True, text=True, timeout=10)
        if inspected.returncode == 0:
            rows = json.loads(inspected.stdout)
            if len(rows) == 1:
                legacy = validate_legacy(rows[0])
                if legacy["running"] and rows[0]["State"].get("Pid"):
                    owners.add(str(rows[0]["State"]["Pid"]))
    sockets = subprocess.run(['ss', '-H', '-ltnp', f'sport = :{port}'], capture_output=True, text=True, timeout=10)
    observed = re.findall(r'pid=(\d+)', sockets.stdout)
    if sockets.returncode or not observed or set(observed) != owners or any('pid=' not in line for line in sockets.stdout.splitlines()):
        raise ValueError(f'TCP {port} is occupied by an unverified service; review the listener before installing')


if __name__=='__main__':
    if os.geteuid()!=0:raise SystemExit('Run listener ownership verification as root')
    try:check_control_port()
    except (OSError,ValueError,subprocess.SubprocessError) as exc:raise SystemExit(str(exc))
