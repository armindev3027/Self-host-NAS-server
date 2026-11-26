"""Assess matching recovery inputs without publishing or authorizing access.

Format-1 snapshots omit policies; format-2 capture alone does not restore them.
Verified private preparation is useful evidence, not an activation certificate.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from ..operations import operation_history, state_dir
from . import host_recovery as recovery, recovery_accounts as accounts
from . import recovery_credentials as credentials, recovery_ownership as ownership
from . import samba_identity as identities

TransferError = recovery.TransferError


def _history():
    history = operation_history()
    if history['busy'] or history['current'] or history['needs_review']:
        raise TransferError('Finish the active operation and review interrupted work before assessing activation')
    return identities.fingerprint(history)


def _inputs(cfg, staged_directory, account_journal, ownership_journal, bundle_name):
    verified = recovery.verify_staging(staged_directory)
    job, account_hash = credentials._job(account_journal, verified['receipt_sha256'])
    data = ownership.verify(staged_directory, ownership_journal)
    secret = credentials.verify(cfg, staged_directory, account_journal, bundle_name)
    if data.get('ownership_verified') is not True or secret.get('credentials_verified') is not True or any(
        result.get('access_enabled') is not False or result.get('activation_authorized') is not False
        for result in (data, secret)
    ):
        raise TransferError('Only verified closed private preparations can be assessed')
    raw = identities._private_bytes(Path(ownership_journal), 32 * 1024**2)
    data_job = json.loads(raw)
    if not isinstance(data_job, dict) or not isinstance(data_job.get('proposal'), dict) or data_job.get('source_receipt_sha256') != verified['receipt_sha256'] or data_job['proposal'].get('private_homes') != data['private_homes'] or data_job['proposal'].get('workspace') != data['workspace']:
        raise TransferError('The ownership journal and staged backup are not a matching verified preparation')
    rows = job['confirmed']
    expected = {r['source']: {k: r[k] for k in ('target', 'uid', 'gid')} for r in rows}
    actual = {name: {k: home[k] for k in ('target', 'uid', 'gid')} for name, home in data['private_homes'].items()}
    if actual != expected or len(rows) != len(actual) or secret.get('account_count') != len(rows):
        raise TransferError('Private files and credentials must map to exactly the same current account IDs')
    document = identities.staged_snapshot(verified['root'])
    if {a['name'] for a in document['accounts']} != set(expected):
        raise TransferError('The recovered source account inventory differs between preparations')
    main = accounts._samba(cfg)
    if not isinstance(main, dict) or not isinstance(main.get('accounts'), list) or not isinstance(main.get('shares'), dict):
        raise TransferError('The stopped main Samba inventory could not be confirmed')
    targets = {r['target'] for r in rows}
    if targets.intersection(a['name'] for a in main['accounts']) or targets.intersection(main['shares']):
        raise TransferError('A recovered target conflicts with main Samba credentials or share names')
    bundle = state_dir() / 'recovery-credentials' / bundle_name
    ready = identities._private_bytes(bundle / credentials.READY, 4 * 1024**2)
    state = {
        'receipt': verified['receipt_sha256'], 'staging_entries': verified['entries'],
        'account_job': account_hash, 'ownership_job': hashlib.sha256(raw).hexdigest(),
        'credential_ready': hashlib.sha256(ready).hexdigest(), 'ownership': data, 'credentials': secret,
        'main': identities.fingerprint(main), 'config': cfg.model_dump(mode='json'), 'policy': accounts._policy(),
        'main_policy_conflict': document['format']==2 and (
            not isinstance(main.get('account_policies'),dict) or main['account_policies'].get('global')!=document['account_policies']['global']),
    }
    return state, document


def assess(cfg, staged_directory, account_journal, ownership_journal, bundle_name):
    """Return an inspection with explicit blockers; never an executable proposal."""
    accounts._root()
    recovery._private_directory(state_dir())
    before = _history()
    first, document = _inputs(cfg, staged_directory, account_journal, ownership_journal, bundle_name)
    second, current_document = _inputs(cfg, staged_directory, account_journal, ownership_journal, bundle_name)
    if first != second or document != current_document or _history() != before:
        raise TransferError('Recovery inputs, identities, Samba state or operation history changed during assessment')
    # No version/token can turn this report into an activation request. Unknown
    # policy fields on a format-1 document do not establish policy capture.
    captured = document['format'] == 2
    restored = captured and first['credentials'].get('account_policies_restored') is True
    policy_blocker = (
        {'code': 'private_credential_policies_not_restored',
         'message': 'Native account policies are captured, but the prepared private database has not restored and verified those restrictions.'}
        if captured else
        {'code': 'source_account_policies_not_captured',
         'message': 'This backup lacks verified native account policy capture; preserving live restrictions cannot be confirmed.'}
    )
    blockers = ([] if restored else [policy_blocker]) + [
        {'code': 'ancestor_access_not_prepared',
         'message': 'Private copies remain behind their closed root gate; reviewed publication paths and ancestor access are still required.'},
        {'code': 'publication_transaction_not_implemented',
         'message': 'Main passdb, share configuration and service activation require a durable transaction with interruption recovery.'},
    ]
    unhandled = sorted(set(document['shares']) - set(first['ownership']['private_homes']))
    if restored and first['main_policy_conflict']:
        blockers.append({'code':'main_account_policies_conflict',
                         'message':'Target global account policies differ or are unverified; existing account behavior must not be changed automatically.'})
    if unhandled:
        blockers.append({'code': 'additional_source_shares_not_restored',
                         'message': 'Additional source shares need separate mapping and policy review.'})
    return {
        'assessment_completed': True, 'verified_inputs_match': True,
        'account_count': first['credentials']['account_count'],
        'private_homes': first['ownership']['private_homes'], 'unhandled_shares': unhandled,
        'account_policies_captured': captured, 'account_policies_restored': restored,
        'blockers': blockers, 'activation_eligible': False, 'activation_authorized': False,
        'access_enabled': False, 'server_started': False, 'main_passdb_modified': False,
        'live_configuration_changed': False, 'source_deleted': False,
    }
