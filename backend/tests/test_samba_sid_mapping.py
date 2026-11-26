import copy
from types import SimpleNamespace

import pytest

from app.services import samba_candidate_merge as merge, samba_sid_mapping as mapping
from .test_samba_candidate_merge import Database, user, SID

DEST = 'S-1-5-21-44-55-66'


class Target(Database):
    def __init__(self):
        existing=user('existing',1001)
        existing.user_sid=DEST+'-1001';existing.group_sid=DEST+'-513';existing.domain='DEST'
        super().__init__(existing)
        self.reservations=0
    def new_rid(self):self.reservations+=1;return 2000+self.reservations


def make_user(saved):
    data=copy.deepcopy(saved)
    for key in merge.BYTE_FIELDS:data[key]=bytes.fromhex(data[key])
    data['plaintext_passwd']=None
    return SimpleNamespace(**data)


def confirm(row):
    return {'name':row['target'],'uid':row['uid'],'gid':row['gid'],'groups':[row['target']],
            'shell':'/usr/sbin/nologin','unix_password_locked':True}


@pytest.fixture
def inputs():
    source=merge.capture(Database(user('recovered',1001)),SID,lambda:None)
    rows=[{'source':'original','target':'recovered','uid':20001,'gid':20001}]
    return Target(),source,rows


def run(inputs,**kwargs):
    target,source,rows=inputs
    return mapping.remap_and_merge(target,source,DEST,'DEST',rows,kwargs.pop('check',lambda:None),
                                   kwargs.pop('confirm',confirm),make_user=make_user,**kwargs)


def test_different_namespace_uses_reserved_rid_and_keeps_old_accounts_and_all_restrictions(inputs):
    target,source,rows=inputs;original=copy.deepcopy(source)
    before=merge.capture(target,DEST,lambda:None)
    result=run(inputs)
    assert result['sid_mapping_verified'] and not result['access_enabled'] and not result['activation_authorized']
    assert result['mapping']==[{**rows[0],'source_sid':SID+'-1001','target_sid':DEST+'-2001'}]
    actual=merge.capture(target,DEST,lambda:None)
    assert actual['accounts']['existing']==before['accounts']['existing']
    expected={**source['accounts']['recovered'],'user_sid':DEST+'-2001','group_sid':DEST+'-513','domain':'DEST'}
    assert actual['accounts']['recovered']==expected and source==original
    assert target.reservations==target.writes==1


@pytest.mark.parametrize('attack',['name','global','group','profile','domain','nt_name','missing_row','uid','shared_gid','duplicate','unlocked','extra_group','identity_changed','guard'])
def test_unsafe_mapping_refuses_before_rid_allocation_or_addition(inputs,attack):
    target,source,rows=inputs;verifier=confirm;check=lambda:None
    if attack=='name':
        record=source['accounts'].pop('recovered');record['username']='existing';source['accounts']['existing']=record
        source['policies']['accounts']['existing']=source['policies']['accounts'].pop('recovered')
    elif attack=='global':source['policies']['global']['min password length']+=1
    elif attack=='group':source['accounts']['recovered']['group_sid']=SID+'-512'
    elif attack=='profile':source['accounts']['recovered']['profile_path']='\\\\old-server\\profile'
    elif attack=='domain':source['accounts']['recovered']['domain']='custom domain'
    elif attack=='nt_name':source['accounts']['recovered']['nt_username']='other'
    elif attack=='missing_row':rows.clear()
    elif attack=='uid':rows[0]['uid']=rows[0]['gid']=True
    elif attack=='shared_gid':rows[0]['gid']=20002
    elif attack=='duplicate':rows.append(dict(rows[0]))
    elif attack=='unlocked':verifier=lambda r:{**confirm(r),'unix_password_locked':False}
    elif attack=='extra_group':verifier=lambda r:{**confirm(r),'groups':[r['target'],'sudo']}
    elif attack=='identity_changed':verifier=lambda r:{**confirm(r),'uid':20009}
    else:
        def check():raise ValueError('private gate changed')
    with pytest.raises(ValueError):run(inputs,confirm=verifier,check=check)
    assert target.reservations==target.writes==0


@pytest.mark.parametrize('rid',[True,999,2**32,1001,None])
def test_native_allocator_refusal_never_falls_back_to_a_guessed_rid(inputs,rid):
    target=inputs[0];target.new_rid=lambda:rid
    with pytest.raises(ValueError):run(inputs)
    assert target.writes==0


def test_local_identity_change_after_reservation_blocks_before_addition(inputs):
    calls=0
    def changed(row):
        nonlocal calls
        calls+=1
        return {**confirm(row),'uid':row['uid'] if calls==1 else row['uid']+1}
    with pytest.raises(ValueError):run(inputs,confirm=changed)
    assert inputs[0].reservations==1 and inputs[0].writes==0


def test_native_write_that_discards_mapped_sid_cannot_receive_proof(inputs):
    target=inputs[0];actual=target.add_sam_account
    def discarded(u):u.user_sid=DEST+'-9009';actual(u)
    target.add_sam_account=discarded
    with pytest.raises(ValueError):run(inputs)
    assert target.writes==1


def test_only_exact_standard_home_and_profile_paths_are_rebased(inputs):
    target,source,rows=inputs
    source['accounts']['recovered'].update(home_dir='\\\\LAB\\recovered',profile_path='\\\\LAB\\recovered\\profile')
    result=run(inputs)
    assert result['sid_mapping_verified']
    assert target.users['recovered'].home_dir=='\\\\DEST\\recovered'
    assert target.users['recovered'].profile_path=='\\\\DEST\\recovered\\profile'


def test_identity_change_after_account_addition_leaves_no_success_result(inputs):
    calls=0
    def changed(row):
        nonlocal calls
        calls+=1
        return {**confirm(row),'unix_password_locked':calls<3}
    with pytest.raises(ValueError):run(inputs,confirm=changed)
    assert inputs[0].writes==1


def test_duplicated_native_rid_reservations_do_not_add_any_accounts(inputs):
    target,source,rows=inputs
    second=copy.deepcopy(source['accounts']['recovered'])
    second.update(username='another',user_sid=SID+'-1002')
    source['accounts']['another']=second
    source['policies']['accounts']['another']=copy.deepcopy(source['policies']['accounts']['recovered'])
    rows.append({'source':'anotherold','target':'another','uid':20002,'gid':20002})
    target.new_rid=lambda:2001
    with pytest.raises(ValueError):run(inputs)
    assert target.writes==0


def test_destination_change_during_reservation_refuses_before_addition(inputs):
    target=inputs[0]
    def changed():target.users['existing'].comment='independent change';return 2001
    target.new_rid=changed
    with pytest.raises(ValueError):run(inputs)
    assert target.writes==0 and target.users['existing'].comment=='independent change'


def test_identical_namespace_requires_the_untranslated_merge_path(inputs):
    target,source,rows=inputs
    source['domain_sid']=DEST
    source['accounts']['recovered'].update(user_sid=DEST+'-9001',group_sid=DEST+'-513')
    with pytest.raises(ValueError):run(inputs)
    assert target.reservations==target.writes==0


def test_existing_long_samba_server_label_is_preserved_without_truncation(inputs):
    target,source,rows=inputs;label='NAS-DISPOSABLE-LAB'
    result=mapping.remap_and_merge(target,source,DEST,label,rows,lambda:None,confirm,make_user=make_user)
    assert result['sid_mapping_verified'] and target.users['recovered'].domain==label
