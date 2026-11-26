#!/usr/bin/env python3
"""Inspect recovery activation prerequisites; never publish or authorize access."""
import argparse
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from app.config import load_config
from app.operations import OperationBusy, RecoveryRequired, CoordinationUnavailable
from app.services.recovery_activation import assess, TransferError


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('staged_directory')
    parser.add_argument('account_journal')
    parser.add_argument('ownership_journal')
    parser.add_argument('credential_bundle')
    args = parser.parse_args()
    if os.name != 'posix' or os.geteuid() != 0:
        parser.error('Run locally as Linux root')
    try:
        result = assess(load_config(), args.staged_directory, args.account_journal,
                        args.ownership_journal, args.credential_bundle)
    except (OSError, ValueError, KeyError, TypeError, OperationBusy, RecoveryRequired, CoordinationUnavailable):
        print(json.dumps({'assessment_completed': False, 'activation_authorized': False,
                          'access_enabled': False, 'error': 'Recovery inputs could not be confirmed together. Review staging, account/ownership journals, private credentials, stopped Samba and operation history.'}))
        raise SystemExit(1)
    print(json.dumps(result, indent=2))
    # A completed inspection with blockers is distinct from an inspection error;
    # neither exit status grants permission to publish or open the private gate.
    raise SystemExit(2 if result['blockers'] else 0)


if __name__ == '__main__':
    main()
