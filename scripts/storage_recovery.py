#!/usr/bin/env python3
"""Recover managed storage configuration without loading the web application."""
import fcntl
import argparse
import os
import subprocess
import sys
from pathlib import Path

source = Path(__file__).resolve().parents[1] / 'backend/app/services'
if source.is_dir():
    sys.path.insert(0, str(source))
import storage_transaction as transaction


def recover_storage(state_parent, *, boot):
    state_parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (state_parent / 'operation.lock').open('a+b') as lock:
        try:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            # The first start of Samba may follow a completed publication
            # while the initiating API request still holds the operation lock.
            if boot:
                record = transaction.read()
                if not record or record['phase'] != 'prepared':
                    return
            raise SystemExit("Another NAS operation is active; storage recovery deferred") from None
        record = transaction.read()
        if not record or record['phase'] != 'prepared':
            return
        if transaction.recover(reconcile=None if boot else transaction.reconcile_runtime):
            if boot:
                subprocess.run(['systemctl', 'daemon-reload'], check=True, timeout=20)
            print('Previous storage configuration restored; no data files or services were started. Review the interrupted operation.')


def main(*, boot=False):
    if os.geteuid() != 0:
        raise RuntimeError('Storage recovery requires OS root')
    # A shell invocation must use the same dedicated paths as the installed
    # services. Parse only path variables, never evaluate a private env file.
    environment=Path('/etc/selfhost-nas/.env')
    if environment.is_file():
        import re
        names={'SELFHOST_NAS_STATE_DIR','SELFHOST_NAS_CONFIG','SELFHOST_NAS_SMB_CONF','SELFHOST_NAS_SAM_DB','SELFHOST_NAS_SYSTEMD_DIR','SELFHOST_NAS_CADDYFILE'}
        for line in environment.read_text().splitlines():
            match=re.fullmatch(r'\s*([A-Z_]+)\s*=\s*(.*?)\s*',line)
            if match and match.group(1) in names:
                name,raw_val=match.groups()
                if raw_val and raw_val[0] in ('"', "'") and raw_val[0] in raw_val[1:]:
                    quote=raw_val[0]
                    value=raw_val[1:raw_val.index(quote,1)]
                else:
                    value=raw_val.split('#',1)[0].strip()
                if not Path(value).is_absolute() or Path(value).resolve()!=Path(value):
                    raise RuntimeError('Installed recovery path is not canonical')
                if name in os.environ and os.environ[name]!=value:
                    raise RuntimeError('Recovery paths differ from the installed services')
                os.environ[name]=value
    recover_storage(transaction.state_path().parent, boot=boot)


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--boot',action='store_true')
    main(boot=parser.parse_args().boot)
