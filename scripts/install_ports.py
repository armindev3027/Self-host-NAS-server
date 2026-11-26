#!/usr/bin/env python3
"""Read-only verification of an existing control listener before host changes."""
import os
from pathlib import Path
import re
import socket
import subprocess


def check_control_port():
    try:
        with socket.socket() as listener:
            listener.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
            listener.bind(('0.0.0.0',8090))
        return
    except OSError:
        pass
    unit=Path('/etc/systemd/system/selfhost-nas.service')
    if not unit.is_file() or unit.is_symlink():
        raise ValueError('TCP 8090 is occupied by an unverified service; choose another port for that application before installing')
    info=unit.stat()
    if info.st_uid!=0 or info.st_mode&0o022 or 'ExecStart=/opt/selfhost-nas/.venv/bin/' not in unit.read_text():
        raise ValueError('The existing control service requires OS-owner review')
    main=subprocess.run(['systemctl','show','selfhost-nas.service','--property=MainPID','--value'],capture_output=True,text=True,timeout=10)
    sockets=subprocess.run(['ss','-H','-ltnp','sport = :8090'],capture_output=True,text=True,timeout=10)
    pids=set(re.findall(r'pid=(\d+)',sockets.stdout))
    if main.returncode or sockets.returncode or main.stdout.strip() in ('','0') or pids!={main.stdout.strip()}:
        raise ValueError('TCP 8090 is not owned exclusively by the installed NAS service. The unrelated listener was left untouched')


if __name__=='__main__':
    if os.geteuid()!=0:raise SystemExit('Run listener ownership verification as root')
    try:check_control_port()
    except (OSError,ValueError,subprocess.SubprocessError) as exc:raise SystemExit(str(exc))
