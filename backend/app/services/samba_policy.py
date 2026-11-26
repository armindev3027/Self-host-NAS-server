"""Bounded native Samba policy metadata, with no account modification code."""
from __future__ import annotations

import hmac
import json
import re

MAX_BYTES = 2 * 1024**2
GLOBAL_KEYS = frozenset(('min password length', 'password history', 'user must logon to change password',
                         'maximum password age', 'minimum password age', 'lockout duration',
                         'reset count minutes', 'bad lockout attempt', 'disconnect time',
                         'refuse machine password change'))
TIME_FIELDS = ('kickoff_time', 'logoff_time', 'pass_can_change_time', 'pass_must_change_time',
               'pass_last_set_time', 'bad_password_time', 'logon_time')
COUNT_FIELDS = ('acct_ctrl', 'bad_password_count', 'logon_count')
ACCOUNT_KEYS = frozenset((*TIME_FIELDS, *COUNT_FIELDS, 'workstations', 'logon_divs', 'hours_len', 'hours', 'pw_history'))


def _integer(value, low, high):
    if type(value) is not int or not low <= value <= high:
        raise ValueError('Unsupported Samba policy integer')


def validate(document, names):
    if not isinstance(document, dict) or set(document) != {'format', 'kind', 'global', 'accounts'} or type(document.get('format')) is not int or document['format'] != 1 or document.get('kind') != 'samba-native-account-policies':
        raise ValueError('Unsupported Samba policy capture')
    global_policy = document['global']; accounts = document['accounts']
    if not isinstance(global_policy, dict) or set(global_policy) != GLOBAL_KEYS or not isinstance(accounts, dict) or set(accounts) != set(names):
        raise ValueError('Incomplete Samba policy inventory')
    for value in global_policy.values():
        _integer(value, -1, 2**31-1)
    for policy in accounts.values():
        if not isinstance(policy, dict) or set(policy) != ACCOUNT_KEYS:
            raise ValueError('Incomplete Samba account policy')
        for field in TIME_FIELDS:
            _integer(policy[field], 0, 2**63-1)
        for field in COUNT_FIELDS:
            _integer(policy[field], 0, 2**32-1)
        if type(policy['logon_divs']) is not int or policy['logon_divs'] != 168 or type(policy['hours_len']) is not int or policy['hours_len'] != 21:
            raise ValueError('Unsupported Samba logon-hours layout')
        if not isinstance(policy['hours'], str) or not re.fullmatch('[0-9a-f]{42}', policy['hours']):
            raise ValueError('Invalid Samba logon-hours bitmap')
        if not isinstance(policy['pw_history'], str) or len(policy['pw_history']) > 131072 or not re.fullmatch('(?:[0-9a-f]{2})*', policy['pw_history']):
            raise ValueError('Unsupported Samba password history')
        workstations = policy['workstations']
        if not isinstance(workstations, str) or len(workstations.encode('utf-8')) > 2048 or any(c in workstations for c in '\x00\r\n'):
            raise ValueError('Unsupported Samba workstation restriction')
    if len(json.dumps(document, sort_keys=True, separators=(',', ':')).encode()) > MAX_BYTES:
        raise ValueError('Samba policy capture exceeds its size bound')
    return document


def _bytes(value):
    if value is None:
        return b''
    if isinstance(value, (bytes, bytearray)):
        return bytes(value)
    if isinstance(value, list) and all(type(v) is int and -128 <= v <= 255 for v in value):
        return bytes(v & 255 for v in value)
    raise ValueError('Unsupported native Samba byte field')


def _account(user, expected):
    nt = _bytes(user.nt_passwd)
    if len(nt) != 16 or not hmac.compare_digest(nt.hex(), expected['nt_hash'].lower()):
        raise ValueError('Samba credential changed during policy capture')
    result = {field: getattr(user, field) for field in (*TIME_FIELDS, *COUNT_FIELDS, 'workstations', 'logon_divs', 'hours_len')}
    if result['pass_last_set_time'] != int(expected['last_change'][4:], 16):
        raise ValueError('Samba password metadata changed during policy capture')
    result['hours'] = _bytes(user.hours).hex()
    result['pw_history'] = _bytes(user.pw_history).hex()
    return result


def capture_database(database, expected_accounts):
    """Native getters only; bind policies to the exact private portable export."""
    if not isinstance(expected_accounts, list) or len(expected_accounts) > 1024:
        raise ValueError('Unsupported Samba expected account inventory')
    names = set()
    for row in expected_accounts:
        if not isinstance(row, dict) or not isinstance(row.get('name'), str) or not re.fullmatch('[a-z][a-z0-9_-]{1,24}', row['name']) or row['name'] in names or not isinstance(row.get('nt_hash'), str) or not re.fullmatch('[a-fA-F0-9]{32}', row['nt_hash']) or not isinstance(row.get('last_change'), str) or not re.fullmatch('LCT-[a-fA-F0-9]{8}', row['last_change']):
            raise ValueError('Invalid expected Samba account inventory')
        names.add(row['name'])
    global_policy = dict(database.get_account_policy())
    first = {row['name']: _account(database.getsampwnam(row['name']), row) for row in expected_accounts}
    second = {row['name']: _account(database.getsampwnam(row['name']), row) for row in expected_accounts}
    if first != second or global_policy != dict(database.get_account_policy()):
        raise ValueError('Samba policies changed during capture')
    return validate({'format': 1, 'kind': 'samba-native-account-policies', 'global': global_policy, 'accounts': first}, names)
