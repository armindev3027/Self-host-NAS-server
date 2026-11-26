import copy
from types import SimpleNamespace

import pytest

from app.services import samba_candidate_merge as merge
from .test_samba_policy import sample_policy

SID = 'S-1-5-21-11-22-33'


def user(name, rid):
    restrictions = sample_policy()['accounts']['fixtureuser']
    data = {key: '' for key in merge.STRING_FIELDS}
    data.update({key: 0 for key in merge.INTEGER_FIELDS})
    data.update({key: restrictions[key] for key in (*merge.policy.TIME_FIELDS, *merge.policy.COUNT_FIELDS, 'logon_divs', 'hours_len')})
    data.update(username=name, domain='LAB', nt_passwd=b'A'*16, lanman_passwd=None,
                hours=bytes.fromhex(restrictions['hours']), pw_history=b'',
                user_sid=SID+'-'+str(rid), group_sid=SID+'-513', plaintext_passwd=None)
    return SimpleNamespace(**data)


class Database:
    def __init__(self, *users):
        self.users = {u.username: copy.deepcopy(u) for u in users}
        self.global_policy = sample_policy()['global']
        self.writes = 0

    def search_users(self, flags):
        return [{'account_name': name, 'rid': int(u.user_sid.rsplit('-', 1)[1]),
                 'acct_flags': u.acct_ctrl} for name, u in self.users.items()]

    def getsampwnam(self, name): return copy.deepcopy(self.users[name])
    def get_account_policy(self): return copy.deepcopy(self.global_policy)
    def add_sam_account(self, u):
        self.writes += 1
        self.users[u.username] = copy.deepcopy(u)


def run_merge(target, incoming, sid, check):
    def make(saved):
        data=copy.deepcopy(saved)
        for key in merge.BYTE_FIELDS:data[key]=bytes.fromhex(data[key])
        data['plaintext_passwd']=None
        return SimpleNamespace(**data)
    return merge.merge_database(target,merge.capture(incoming,sid,check),sid,check,make_user=make)


def test_addition_preserves_all_old_and_new_native_fields_without_access():
    old, new = user('existing', 1001), user('recovered', 1002)
    new.workstations='ONLY-PC';new.acct_ctrl |= 16;new.pw_history=b'ab'*16
    target, incoming = Database(old), Database(new)
    before = merge.capture(target, SID, lambda: None)
    result = run_merge(target, incoming, SID, lambda: None)
    assert result['existing_accounts'] == result['added_accounts'] == 1
    assert result['private_merge_verified'] and not result['access_enabled'] and not result['activation_authorized']
    assert merge.capture(target, SID, lambda: None)['accounts']['existing'] == before['accounts']['existing']
    assert merge.capture(target,SID,lambda:None)['accounts']['recovered'] == merge.capture(incoming,SID,lambda:None)['accounts']['recovered']
    assert incoming.writes == 0


@pytest.mark.parametrize('attack', ['name', 'sid', 'namespace', 'group', 'global', 'unknown_field', 'search', 'empty', 'guard'])
def test_conflicts_or_unverified_inputs_refuse_before_any_addition(attack):
    target, incoming = Database(user('existing', 1001)), Database(user('recovered', 1002))
    check = lambda: None
    if attack=='name':incoming = Database(user('existing', 1002))
    elif attack=='sid':incoming.users['recovered'].user_sid=SID+'-1001'
    elif attack=='namespace':incoming.users['recovered'].user_sid='S-1-5-21-44-55-66-1002'
    elif attack=='group':incoming.users['recovered'].group_sid=SID+'-512'
    elif attack=='global':incoming.global_policy['min password length'] += 1
    elif attack=='unknown_field':incoming.users['recovered'].future_security_field=1
    elif attack=='search':incoming.search_users=lambda flags:[{'account_name':'recovered','rid':1009,'acct_flags':0}]
    elif attack=='empty':incoming = Database()
    else:
        def check(): raise ValueError('private gate changed')
    with pytest.raises(ValueError):run_merge(target, incoming, SID, check)
    assert target.writes == incoming.writes == 0


def test_mutation_during_inspection_refuses_before_writes():
    target, incoming = Database(user('existing',1001)), Database(user('recovered',1002))
    original = incoming.getsampwnam
    calls = 0
    def changing(name):
        nonlocal calls
        calls += 1
        u=original(name);u.comment=str(calls)
        return u
    incoming.getsampwnam=changing
    with pytest.raises(ValueError):run_merge(target,incoming,SID,lambda:None)
    assert target.writes == 0


def test_native_backend_discarding_a_restriction_cannot_get_confirmation():
    target, incoming = Database(user('existing',1001)), Database(user('recovered',1002))
    incoming.users['recovered'].workstations='ONLY-PC'
    original = target.add_sam_account
    def discarded(u):u.workstations='';original(u)
    target.add_sam_account=discarded
    with pytest.raises(ValueError):run_merge(target,incoming,SID,lambda:None)
    assert target.writes == 1


@pytest.mark.parametrize('sid',['S-1-5-21-1-2-4294967296','S-1-5-32','relative','S-1-5-21-1-2-03'])
def test_unverified_domain_identifiers_are_refused(sid):
    # Noncanonical identifiers must not acquire meaning through coercion.
    with pytest.raises(ValueError):merge.capture(Database(),sid,lambda:None)


@pytest.mark.parametrize('attack',['namespace','unknown_field','inconsistent_policy','duplicate_sid','boolean_integer'])
def test_serialized_source_is_checked_before_native_writes(attack):
    target=Database(user('existing',1001))
    source=merge.capture(Database(user('recovered',1002)),SID,lambda:None)
    if attack=='namespace':source['domain_sid']='S-1-5-21-44-55-66'
    elif attack=='unknown_field':source['accounts']['recovered']['future_field']=1
    elif attack=='inconsistent_policy':source['policies']['accounts']['recovered']['workstations']='DIFFERENT'
    elif attack=='duplicate_sid':
        source['accounts']['another']=copy.deepcopy(source['accounts']['recovered'])
        source['accounts']['another']['username']='another'
        source['policies']['accounts']['another']=copy.deepcopy(source['policies']['accounts']['recovered'])
    else:source['accounts']['recovered']['country_code']=False
    def make(saved):
        data=copy.deepcopy(saved)
        for key in merge.BYTE_FIELDS:data[key]=bytes.fromhex(data[key])
        data['plaintext_passwd']=None
        return SimpleNamespace(**data)
    with pytest.raises(ValueError):merge.merge_database(target,source,SID,lambda:None,make_user=make)
    assert target.writes==0
