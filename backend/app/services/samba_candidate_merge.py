"""Additive SAM merge engine for guarded, unsealed private clones only.

This does not open paths, publish databases, translate SIDs or enable access.
The caller supplies one private target handle and a separately captured source.
Never open two Samba configurations in the same native process.
"""
from __future__ import annotations

import hashlib
import json
import re
from types import SimpleNamespace

from . import samba_policy as policy

STRING_FIELDS = ('username', 'nt_username', 'domain', 'full_name', 'home_dir',
                 'dir_drive', 'logon_script', 'profile_path', 'acct_desc',
                 'workstations', 'comment', 'munged_dial')
INTEGER_FIELDS = (*policy.TIME_FIELDS, *policy.COUNT_FIELDS, 'logon_divs',
                  'hours_len', 'country_code', 'code_page')
BYTE_FIELDS = ('nt_passwd', 'lanman_passwd', 'hours', 'pw_history')
SID_FIELDS = ('user_sid', 'group_sid')
SAM_FIELDS = frozenset((*STRING_FIELDS, *INTEGER_FIELDS, *BYTE_FIELDS, *SID_FIELDS,
                        'plaintext_passwd'))
MAX_BYTES = 16 * 1024**2


def _encode(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':')).encode()


def _account(user, name, domain_sid):
    # A newly introduced SDK field must be reviewed rather than silently lost.
    if {key for key in dir(user) if not key.startswith('_')} != SAM_FIELDS:
        raise ValueError('Unsupported native SAM field inventory')
    result = {}
    for field in STRING_FIELDS:
        value = getattr(user, field)
        if not isinstance(value, str) or len(value.encode()) > 65536 or '\x00' in value:
            raise ValueError('Unsupported native SAM string')
        result[field] = value
    if result['username'] != name:
        raise ValueError('SAM account name differs from its inventory')
    for field in INTEGER_FIELDS:
        value = getattr(user, field)
        if type(value) is not int or not 0 <= value < 2**63:
            raise ValueError('Unsupported native SAM integer')
        result[field] = value
    for field in BYTE_FIELDS:
        result[field] = policy._bytes(getattr(user, field)).hex()
    if len(result['nt_passwd']) != 32 or len(result['lanman_passwd']) not in (0, 32):
        raise ValueError('Unsupported native SAM credential layout')
    for field in SID_FIELDS:
        result[field] = str(getattr(user, field))
    sid = result['user_sid']
    if not sid.startswith(domain_sid + '-') or not re.fullmatch(r'[1-9][0-9]{0,9}', sid[len(domain_sid)+1:]):
        raise ValueError('Account SID belongs to a different namespace')
    rid = int(sid[len(domain_sid)+1:])
    if not 1000 <= rid < 2**32 or result['group_sid'] != domain_sid + '-513':
        raise ValueError('Custom or reserved account/group SIDs require separate review')
    return result


def _domain_sid(domain_sid):
    component = r'(?:0|[1-9][0-9]{0,9})'
    if not isinstance(domain_sid, str) or not re.fullmatch(r'S-1-5-21-' + component + '-' + component + '-' + component, domain_sid) or any(int(v) >= 2**32 for v in domain_sid.split('-')[4:]):
        raise ValueError('A verified standalone domain SID is required')


def validate_snapshot(document):
    """Validate detached native input without opening another Samba context."""
    raw = _encode(document)
    if len(raw) > MAX_BYTES:
        raise ValueError('Private SAM inventory exceeds the supported bound')
    result = json.loads(raw)
    if not isinstance(result,dict) or set(result) != {'domain_sid','accounts','policies'} or not isinstance(result['accounts'],dict) or len(result['accounts']) > 1024:
        raise ValueError('Invalid private SAM snapshot')
    _domain_sid(result['domain_sid'])
    policy.validate(result['policies'],result['accounts'])
    seen = set()
    for name,saved in result['accounts'].items():
        if not isinstance(name,str) or not re.fullmatch(r'[a-z][a-z0-9_-]{1,24}',name) or not isinstance(saved,dict) or set(saved) != SAM_FIELDS - {'plaintext_passwd'}:
            raise ValueError('Invalid incoming native SAM record')
        values = dict(saved)
        for key in BYTE_FIELDS:
            if not isinstance(saved[key],str):raise ValueError('Invalid private SAM bytes')
            values[key] = bytes.fromhex(saved[key])
        values['plaintext_passwd'] = None
        user = SimpleNamespace(**values)
        if _encode(_account(user,name,result['domain_sid'])) != _encode(saved):
            raise ValueError('Private SAM fields are not canonical')
        expected = {'nt_hash':saved['nt_passwd'],'last_change':'LCT-%08X' % saved['pass_last_set_time']}
        if _encode(policy._account(user,expected)) != _encode(result['policies']['accounts'][name]):
            raise ValueError('Private SAM fields and captured policies disagree')
        if saved['user_sid'] in seen:raise ValueError('Duplicated private SAM SID')
        seen.add(saved['user_sid'])
    return result


def capture(database, domain_sid, check):
    """Read all supported native fields twice; keep authentication data private."""
    _domain_sid(domain_sid)

    def once():
        check()
        rows = database.search_users(0)
        if not isinstance(rows, list) or len(rows) > 1024:
            raise ValueError('Unsupported native SAM account inventory')
        users = {}
        for row in rows:
            name = row.get('account_name') if isinstance(row, dict) else None
            if not isinstance(name, str) or not re.fullmatch(r'[a-z][a-z0-9_-]{1,24}', name) or name in users:
                raise ValueError('Unsupported or duplicated native SAM name')
            users[name] = _account(database.getsampwnam(name), name, domain_sid)
            if type(row.get('rid')) is not int or str(row['rid']) != users[name]['user_sid'].rsplit('-', 1)[1] or type(row.get('acct_flags')) is not int or row['acct_flags'] != users[name]['acct_ctrl']:
                raise ValueError('Native SAM search and account values disagree')
        if len({u['user_sid'] for u in users.values()}) != len(users):
            raise ValueError('Duplicated native SAM account SID')
        expected = [{'name': name, 'nt_hash': u['nt_passwd'],
                     'last_change': 'LCT-%08X' % u['pass_last_set_time']} for name, u in users.items()]
        restrictions = policy.capture_database(database, expected)
        result = {'domain_sid': domain_sid, 'accounts': users, 'policies': restrictions}
        if len(_encode(result)) > MAX_BYTES:
            raise ValueError('Private SAM inventory exceeds the supported bound')
        check()
        return result

    first, second = once(), once()
    if first != second:
        raise ValueError('Native SAM changed during inspection')
    return first


def native_user(saved):
    """Reconstruct supported writable fields in the target's isolated process."""
    from samba.samba3 import passdb
    from samba.dcerpc.security import dom_sid
    user = passdb.Samu()
    for field in STRING_FIELDS:
        setattr(user, field, saved[field])
    for field in INTEGER_FIELDS:
        if field != 'pass_must_change_time':
            setattr(user, field, saved[field])
    user.nt_passwd = bytes.fromhex(saved['nt_passwd'])
    if saved['lanman_passwd']:
        user.lanman_passwd = bytes.fromhex(saved['lanman_passwd'])
    user.hours = [b if b < 128 else b-256 for b in bytes.fromhex(saved['hours'])]
    user.pw_history = bytes.fromhex(saved['pw_history'])
    for field in SID_FIELDS:
        setattr(user, field, dom_sid(saved[field]))
    return user


def merge_database(target, incoming, domain_sid, check, *, make_user=native_user):
    """Merge only distinct accounts in one SID namespace into a private clone.

    Never pass the main database. The enclosing private-bundle workflow must
    validate paths, absence of a completion marker and local UID/GID mappings.
    Any failed/interrupted merge leaves an unsealed clone for review/disposal.
    No proof here authorizes publishing the candidate.
    """
    before = capture(target, domain_sid, check)
    source = validate_snapshot(incoming)
    if source['domain_sid'] != domain_sid:
        raise ValueError('Use a separately captured matching SID namespace')
    policy.validate(source['policies'], source['accounts'])
    if not source['accounts'] or len(before['accounts']) + len(source['accounts']) > 1024:
        raise ValueError('A bounded nonempty incoming inventory is required')
    if before['policies']['global'] != source['policies']['global']:
        raise ValueError('Global policies differ; existing restrictions cannot be replaced')
    if set(before['accounts']) & set(source['accounts']):
        raise ValueError('An incoming name already exists')
    if {u['user_sid'] for u in before['accounts'].values()} & {u['user_sid'] for u in source['accounts'].values()}:
        raise ValueError('An incoming SID already exists')
    users = {}
    for name, saved in source['accounts'].items():
        if not isinstance(name,str) or not re.fullmatch(r'[a-z][a-z0-9_-]{1,24}',name) or not isinstance(saved,dict) or set(saved) != SAM_FIELDS - {'plaintext_passwd'}:
            raise ValueError('Invalid incoming native SAM record')
        user = make_user(saved)
        # Expiry is derived from target policy and is checked after insertion.
        actual = _account(user,name,domain_sid)
        actual['pass_must_change_time'] = saved['pass_must_change_time']
        if _encode(actual) != _encode(saved):
            raise ValueError('Native SAM reconstruction changed a source field')
        expected = {'nt_hash':saved['nt_passwd'],'last_change':'LCT-%08X' % saved['pass_last_set_time']}
        if policy._account(user,expected) | {'pass_must_change_time':saved['pass_must_change_time']} != source['policies']['accounts'][name]:
            raise ValueError('Incoming SAM fields and policies disagree')
        users[name] = user
    if len({u['user_sid'] for u in source['accounts'].values()}) != len(users):
        raise ValueError('Incoming SIDs are duplicated')
    # Recheck the complete target immediately before the first write.
    if capture(target, domain_sid, check) != before:
        raise ValueError('Private merge inputs changed')
    for name in sorted(users):
        check()
        target.add_sam_account(users[name])
    after = capture(target, domain_sid, check)
    expected = {'domain_sid': domain_sid,
                'accounts': {**before['accounts'], **source['accounts']},
                'policies': {'format': 1, 'kind': 'samba-native-account-policies',
                             'global': before['policies']['global'],
                             'accounts': {**before['policies']['accounts'], **source['policies']['accounts']}}}
    if after != expected:
        raise ValueError('Private merge failed exact native readback')
    check()
    return {'format': 1, 'private_merge_verified': True,
            'existing_accounts': len(before['accounts']), 'added_accounts': len(source['accounts']),
            'candidate_fingerprint': hashlib.sha256(_encode(after)).hexdigest(),
            'activation_authorized': False, 'access_enabled': False}
