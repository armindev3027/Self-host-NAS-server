import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.services import recovery_accounts as accounts,samba_identity as identity,recovery_ownership as ownership
from app.services.runner import CmdResult
from app.services.verified_transfer import TransferError
from .test_host_recovery import staged
from .test_verified_transfer import sample
from .test_samba_identity import snapshot

pytestmark=pytest.mark.skipif(os.name!='posix',reason='Native Linux account reservation')
REAL_TARGET=ownership._target


@pytest.fixture
def reservation(staged,monkeypatch):
    import pwd,grp
    doc=snapshot();file=staged.root/'contents/old/metadata'/identity.SNAPSHOT;file.write_bytes(identity.encode(doc));file.chmod(0o600)
    receipt=json.loads(staged.receipt.read_text());receipt['samba_identity_file']=file.relative_to(staged.root/'contents').as_posix()
    receipt['files'][receipt['samba_identity_file']]=hashlib.sha256(file.read_bytes()).hexdigest();staged.receipt.write_text(json.dumps(receipt))
    users={};groups={};calls=[]
    def byname(table,name):
        if name not in table:raise KeyError(name)
        return table[name]
    def byid(table,field,number):
        for row in table.values():
            if getattr(row,field)==number:return row
        raise KeyError(number)
    monkeypatch.setattr(pwd,'getpwnam',lambda n:byname(users,n));monkeypatch.setattr(pwd,'getpwuid',lambda n:byid(users,'pw_uid',n));monkeypatch.setattr(pwd,'getpwall',lambda:list(users.values()))
    monkeypatch.setattr(grp,'getgrnam',lambda n:byname(groups,n));monkeypatch.setattr(grp,'getgrgid',lambda n:byid(groups,'gr_gid',n));monkeypatch.setattr(grp,'getgrall',lambda:list(groups.values()))
    monkeypatch.setattr(os,'getgrouplist',lambda n,g:[g])
    monkeypatch.setattr(accounts,'_root',lambda:None);monkeypatch.setattr(accounts,'_policy',lambda:'local-policy')
    monkeypatch.setattr(accounts,'_subids',lambda:('no-delegations',[]))
    monkeypatch.setattr(accounts,'_samba',lambda cfg:None)
    monkeypatch.setattr(ownership,'_target',REAL_TARGET)
    monkeypatch.setattr(ownership,'run_cmd',lambda argv,**kw:CmdResult(0,argv[-1]+':!:1:0:99999:7:::\n',''))
    def command(argv,**kwargs):
        calls.append(argv)
        if argv[0]=='/usr/sbin/groupadd':
            name=argv[-1];number=int(argv[argv.index('--gid')+1]);groups[name]=SimpleNamespace(gr_name=name,gr_gid=number,gr_mem=[])
        elif argv[0]=='/usr/sbin/useradd':
            name=argv[-1]
            assert argv[argv.index('--password')+1]=='!' and '--no-create-home' in argv
            assert 'SUB_UID_COUNT=0' in argv and 'SUB_GID_COUNT=0' in argv
            users[name]=SimpleNamespace(pw_name=name,pw_uid=int(argv[argv.index('--uid')+1]),pw_gid=int(argv[argv.index('--gid')+1]),pw_shell=argv[argv.index('--shell')+1],pw_dir=argv[argv.index('--home-dir')+1])
        else:raise AssertionError('Unexpected command in synthetic account fixture')
        return CmdResult(0,'','')
    monkeypatch.setattr(accounts,'run_cmd',command)
    return SimpleNamespace(**vars(staged),doc=doc,users=users,groups=groups,calls=calls,mapping={'fixtureuser':'freshuser'})


def propose(r):return accounts.preview(r.cfg,str(r.root),r.mapping)
def create(r,plan=None):return accounts.create(r.cfg,str(r.root),r.mapping,(plan or propose(r))['version'])


def test_read_only_proposal_and_locked_creation_do_not_import_credentials(reservation):
    r=reservation;plan=propose(r)
    assert not r.calls and not (accounts.state_dir()/'recovery-accounts').exists()
    result=create(r,plan)
    assert result['creation_confirmed'] and not result['access_enabled'] and not result['credentials_imported']
    assert result['accounts'][0]['uid']==20000 and r.users['freshuser'].pw_dir=='/nonexistent'
    job=json.loads(Path(result['journal_path']).read_text());assert job['state']=='locked_accounts_verified' and job['operation_id']
    assert json.loads((accounts.state_dir()/'recovery-accounts/reservations.json').read_text())['ids']==[20000]
    assert 'nt_hash' not in json.dumps(result) and 'A'*32 not in json.dumps(result)
    with pytest.raises(TransferError,match='already in use'):propose(r)


@pytest.mark.parametrize('kind',['user','group','samba','reserved','missing_mapping'])
def test_existing_names_and_ambiguous_maps_refused_without_commands(reservation,monkeypatch,kind):
    r=reservation
    if kind=='user':r.users['freshuser']=SimpleNamespace(pw_uid=1501,pw_gid=1501)
    elif kind=='group':r.groups['freshuser']=SimpleNamespace(gr_gid=1501)
    elif kind=='samba':monkeypatch.setattr(accounts,'_samba',lambda cfg:{'accounts':[{'name':'freshuser'}]})
    elif kind=='reserved':r.mapping['fixtureuser']='root'
    else:r.mapping.clear()
    with pytest.raises(TransferError):propose(r)
    assert not r.calls


def test_allocation_skips_source_ids_current_ids_and_durable_reservations(reservation):
    r=reservation;r.users['olduser']=SimpleNamespace(pw_uid=20000,pw_gid=1501);r.groups['oldgroup']=SimpleNamespace(gr_gid=20001)
    path=accounts.state_dir()/'recovery-accounts/reservations.json';path.parent.mkdir(parents=True,mode=0o700)
    path.write_text(json.dumps({'format':1,'kind':'recovery-account-reservations','ids':[20002]}));path.chmod(0o600)
    r.doc['accounts'][0]['uid']=20003;r.doc['accounts'][0]['gid']=20004
    receipt=json.loads(r.receipt.read_text());credential=r.root/'contents'/receipt['samba_identity_file']
    credential.write_bytes(identity.encode(r.doc));receipt['files'][receipt['samba_identity_file']]=hashlib.sha256(credential.read_bytes()).hexdigest()
    r.receipt.write_text(json.dumps(receipt))
    assert propose(r)['accounts'][0]['uid']==20005 and not r.calls


def test_primary_group_ids_are_reserved_even_if_group_record_is_missing(reservation):
    r=reservation;r.users['olduser']=SimpleNamespace(pw_uid=1501,pw_gid=20000)
    assert propose(r)['accounts'][0]['uid']==20001 and not r.calls


def test_stale_reviewed_proposal_creates_no_accounts(reservation):
    r=reservation
    with pytest.raises(TransferError,match='conditions changed'):accounts.create(r.cfg,str(r.root),r.mapping,'stale')
    assert not r.calls


def test_failed_useradd_retains_group_and_permanently_reserved_id(reservation,monkeypatch):
    r=reservation;actual=accounts.run_cmd
    def failed(argv,**kw):
        if argv[0].endswith('useradd'):return CmdResult(1,'','sensitive failure text')
        return actual(argv,**kw)
    monkeypatch.setattr(accounts,'run_cmd',failed)
    with pytest.raises(TransferError,match='not confirmed') as error:create(r)
    assert 'sensitive failure text' not in str(error.value)
    assert 'freshuser' in r.groups and not r.users
    job=json.loads(next(p for p in (accounts.state_dir()/'recovery-accounts').glob('*.json') if p.name!='reservations.json').read_text())
    assert job['state']=='unconfirmed' and job['attempting']['step']=='useradd'
    # Even if an external administrator removes the partial group, never recycle its reserved ID.
    r.groups.clear();r.mapping['fixtureuser']='differentuser'
    assert propose(r)['accounts'][0]['uid']==20001


def test_reservation_failure_prevents_every_os_command(reservation,monkeypatch):
    r=reservation;actual=accounts.replace_bytes
    def full(path,*args,**kw):
        if path.name=='reservations.json':raise OSError('disk full')
        return actual(path,*args,**kw)
    monkeypatch.setattr(accounts,'replace_bytes',full)
    with pytest.raises(TransferError,match='not confirmed'):create(r)
    assert not r.calls


def test_corrupted_reservation_ledger_is_not_reset(reservation):
    r=reservation;path=accounts.state_dir()/'recovery-accounts/reservations.json';path.parent.mkdir(mode=0o700,parents=True)
    path.write_text('{broken');path.chmod(0o600)
    with pytest.raises(ValueError):propose(r)
    assert path.read_text()=='{broken' and not r.calls


@pytest.mark.parametrize('text',['passwd: files sss\ngroup: files\nshadow: files','passwd: files\ngroup: files','passwd: files\npasswd: files\ngroup: files\nshadow: files'])
def test_nonlocal_missing_or_duplicate_account_provider_policies_refused(text):
    with pytest.raises(TransferError):accounts._parse_policy(text.encode())


def test_local_provider_policy_supported():
    assert len(accounts._parse_policy(b'passwd: files systemd\ngroup: files systemd\nshadow: files\n'))==64


def test_missing_samba_configuration_cannot_skip_old_credential_checks(monkeypatch):
    monkeypatch.setattr(accounts,'run_cmd',lambda *a,**kw:CmdResult(3,'inactive',''))
    monkeypatch.setattr(identity,'capture',lambda cfg:None)
    with pytest.raises(TransferError,match='rule out old credentials'):accounts._samba(object())


def test_numeric_delegation_owners_and_subordinate_ranges_cannot_be_allocated(reservation,monkeypatch):
    monkeypatch.setattr(accounts,'_subids',lambda:('delegations',[('20000',100000,65536),('another',20001,2)]))
    assert propose(reservation)['accounts'][0]['uid']==20003


def test_stale_named_subordinate_delegation_refuses_new_account(reservation,monkeypatch):
    monkeypatch.setattr(accounts,'_subids',lambda:('delegations',[('freshuser',100000,65536)]))
    with pytest.raises(TransferError):propose(reservation)
    assert not reservation.calls


@pytest.mark.parametrize('raw',[b'bad row',b'user:100000:0',b'user:4294967290:10'])
def test_invalid_subordinate_records_refused(raw):
    with pytest.raises(TransferError):accounts._parse_subids(raw)


def test_external_subordinate_provider_is_not_implicitly_trusted():
    with pytest.raises(TransferError):accounts._parse_policy(b'passwd: files\ngroup: files\nshadow: files\nsubid: sss\n')


def test_numeric_subordinate_delegation_is_rejected_on_postcheck(reservation,monkeypatch):
    result=create(reservation)
    row=result['accounts'][0]
    monkeypatch.setattr(accounts,'_subids',lambda:('delegated',[('0'+str(row['uid']),100000,65536)]))
    with pytest.raises(TransferError,match='delegation'):accounts._confirm(row)
