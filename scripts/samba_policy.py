#!/usr/bin/env python3
"""Capture native Samba policies into a private encrypted-backup pipeline."""
import argparse
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from app.services.samba_policy import MAX_BYTES, capture_database


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', required=True)
    args = parser.parse_args()
    if os.name != 'posix' or os.geteuid() != 0:
        parser.error('Run locally as Linux root')
    try:
        raw = sys.stdin.buffer.read(MAX_BYTES+1)
        if len(raw) > MAX_BYTES:
            raise ValueError('Input exceeds bound')
        expected = json.loads(raw)
        from samba.samba3 import passdb
        passdb.set_smb_config(args.config)
        database = passdb.PDB('tdbsam')
        document = capture_database(database, expected)
        print(json.dumps(document, sort_keys=True, separators=(',', ':')))
    except Exception:
        # Native libraries may include authentication material in diagnostics.
        # Never forward exception text, input or native stdout/stderr here.
        print('Native Samba policy capture was not confirmed', file=sys.stderr)
        raise SystemExit(1)


if __name__ == '__main__':
    main()
