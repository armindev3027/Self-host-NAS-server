#!/usr/bin/env python3
"""Apply policies only to an unsealed, generated root-private credential bundle."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import stat
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'backend'))
from app.services.samba_policy import MAX_BYTES
from app.services.samba_policy_restore import guard, restore_database, verify_database


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', required=True)
    parser.add_argument('--payload-fd', type=int, required=True)
    parser.add_argument('--verify-only', action='store_true')
    args = parser.parse_args(); root_fd = None
    if os.geteuid() != 0:
        parser.error('Run locally as Linux root')
    try:
        info = os.fstat(args.payload_fd)
        seals = fcntl.F_SEAL_WRITE | fcntl.F_SEAL_GROW | fcntl.F_SEAL_SHRINK | fcntl.F_SEAL_SEAL
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 0 or not 0 < info.st_size <= MAX_BYTES or fcntl.fcntl(args.payload_fd, fcntl.F_GET_SEALS) & seals != seals:
            raise ValueError('A sealed anonymous payload is required')
        payload = json.loads(os.pread(args.payload_fd, MAX_BYTES+1, 0))
        if not isinstance(payload, dict) or set(payload) != {'accounts','policies'}:
            raise ValueError('Invalid policy restoration payload')
        config = Path(args.config)
        root_fd = os.open(config.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        check = lambda: guard(config, root_fd)
        check()
        from samba.samba3 import passdb
        passdb.set_smb_config(str(config))
        database = passdb.PDB('tdbsam:'+str(config.parent/'private/passdb.tdb'))
        function = verify_database if args.verify_only else restore_database
        result = function(database, payload['policies'], payload['accounts'], check)
        print(json.dumps(result, sort_keys=True, separators=(',', ':')))
    except Exception:
        print('Private Samba policy restoration was not confirmed', file=sys.stderr)
        raise SystemExit(1)
    finally:
        if root_fd is not None: os.close(root_fd)


if __name__ == '__main__':
    main()
