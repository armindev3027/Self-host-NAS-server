import copy
import json
from types import SimpleNamespace

import pytest

from app.services import samba_policy as policy, samba_identity as identity


def sample_policy(names=('fixtureuser',)):
    account = {field: 0 for field in (*policy.TIME_FIELDS, *policy.COUNT_FIELDS)}
    account.update(acct_ctrl=16, pass_last_set_time=0x12345678,
                   workstations='OFFICE-PC', logon_divs=168, hours_len=21,
                   hours='ff'*21, pw_history='')
    return {'format': 1, 'kind': 'samba-native-account-policies',
            'global': {key: 0 for key in policy.GLOBAL_KEYS},
            'accounts': {name: copy.deepcopy(account) for name in names}}


def expected():
    return [{'name':'fixtureuser','nt_hash':'A'*32,'last_change':'LCT-12345678'}]


class Database:
    def __init__(self):
        self.document = sample_policy(); self.calls = []

    def get_account_policy(self):
        self.calls.append('global')
        return copy.deepcopy(self.document['global'])

    def getsampwnam(self, name):
        self.calls.append(name)
        row = copy.deepcopy(self.document['accounts'][name])
        row.update(nt_passwd=bytes.fromhex('A'*32), hours=[-1]*21, pw_history=None)
        return SimpleNamespace(**row)


def test_native_getters_capture_restrictions_without_any_account_update():
    db = Database(); result = policy.capture_database(db, expected())
    assert result == sample_policy()
    assert db.calls == ['global','fixtureuser','fixtureuser','global']
    assert 'nt_hash' not in json.dumps(result) and 'A'*32 not in json.dumps(result)


@pytest.mark.parametrize('attack', ['format','missing_global','unknown_global','wrong_accounts','missing_field','unknown_field','bool_time','negative_time','large_time','bool_count','negative_count','divisions','hours_len','hours_bitmap','history_odd','history_nonhex','history_size','workstations_nul','workstations_newline','workstations_size'])
def test_partial_or_unsupported_policy_capture_is_refused(attack):
    doc = sample_policy(); row = doc['accounts']['fixtureuser']
    if attack == 'format': doc['format'] = True
    elif attack == 'missing_global': doc['global'].pop('password history')
    elif attack == 'unknown_global': doc['global']['future unknown policy'] = 1
    elif attack == 'wrong_accounts': doc['accounts'] = {}
    elif attack == 'missing_field': row.pop('kickoff_time')
    elif attack == 'unknown_field': row['policy_complete'] = True
    elif attack == 'bool_time': row['kickoff_time'] = True
    elif attack == 'negative_time': row['kickoff_time'] = -1
    elif attack == 'large_time': row['kickoff_time'] = 2**63
    elif attack == 'bool_count': row['bad_password_count'] = False
    elif attack == 'negative_count': row['bad_password_count'] = -1
    elif attack == 'divisions': row['logon_divs'] = 336
    elif attack == 'hours_len': row['hours_len'] = 22
    elif attack == 'hours_bitmap': row['hours'] = 'ff'*20
    elif attack == 'history_odd': row['pw_history'] = 'a'
    elif attack == 'history_nonhex': row['pw_history'] = 'xx'
    elif attack == 'history_size': row['pw_history'] = 'ab'*65537
    elif attack == 'workstations_nul': row['workstations'] = 'PC\x00OTHER'
    elif attack == 'workstations_newline': row['workstations'] = 'PC\nOTHER'
    else: row['workstations'] = 'a'*2049
    with pytest.raises(ValueError): policy.validate(doc, ['fixtureuser'])


@pytest.mark.parametrize('attack', ['credential','timestamp','account_policy','global_policy'])
def test_changed_credentials_or_restrictions_during_native_read_are_refused(attack):
    db = Database(); original = db.getsampwnam; reads = 0
    def user(name):
        nonlocal reads
        value = original(name); reads += 1
        if reads == 2:
            if attack == 'credential': value.nt_passwd = b'B'*16
            elif attack == 'timestamp': value.pass_last_set_time += 1
            elif attack == 'account_policy': value.workstations = 'DIFFERENT-PC'
            else: db.document['global']['password history'] = 8
        return value
    db.getsampwnam = user
    with pytest.raises(ValueError): policy.capture_database(db, expected())


def test_format_two_requires_matching_structured_policy_not_a_complete_flag():
    from .test_samba_identity import snapshot
    doc = snapshot(); doc.update(format=2, account_policies=sample_policy())
    assert identity.validate(doc) is doc
    doc['account_policies'] = {'complete':True}
    with pytest.raises(ValueError): identity.validate(doc)


def test_format_two_policy_cannot_describe_a_different_password_generation():
    from .test_samba_identity import snapshot
    doc=snapshot();doc.update(format=2,account_policies=sample_policy())
    doc['account_policies']['accounts']['fixtureuser']['pass_last_set_time']+=1
    with pytest.raises(ValueError,match='different password metadata'):identity.validate(doc)


def test_password_history_is_retained_as_private_metadata():
    db = Database(); original = db.getsampwnam
    def user(name):
        value = original(name); value.pw_history = bytes(range(32)); return value
    db.getsampwnam = user
    result = policy.capture_database(db, expected())
    assert result['accounts']['fixtureuser']['pw_history'] == bytes(range(32)).hex()


@pytest.mark.parametrize('accounts', [None, [{'name':'root\n','nt_hash':'A'*32,'last_change':'LCT-12345678'}], expected()*2])
def test_invalid_expected_inventory_is_refused_before_native_access(accounts):
    db=Database()
    with pytest.raises(ValueError): policy.capture_database(db, accounts)
    assert not db.calls
