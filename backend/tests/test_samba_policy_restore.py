import copy
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.services import samba_policy_restore as restore, samba_policy as policy
from .test_samba_policy import sample_policy, expected


class User(SimpleNamespace):
    @property
    def pass_must_change_time(self): return self.derived_expiry


class Database:
    def __init__(self):
        self.document=sample_policy();self.updates=0
        data=copy.deepcopy(self.document['accounts']['fixtureuser'])
        data['derived_expiry']=data.pop('pass_must_change_time')
        data.update(nt_passwd=bytes.fromhex('A'*32),workstations='OLD-PC',hours=[0]*21,pw_history=None)
        self.user=User(**data)

    def get_account_policy(self):return copy.deepcopy(self.document['global'])
    def getsampwnam(self,name):assert name=='fixtureuser';return copy.deepcopy(self.user)
    def update_sam_account(self,user):self.user=copy.deepcopy(user);self.updates+=1


def test_supported_policies_and_history_are_restored_with_complete_readback():
    db=Database();document=sample_policy();document['accounts']['fixtureuser']['pw_history']='ab'*32
    checks=[];result=restore.restore_database(db,document,expected(),lambda:checks.append(True))
    assert result=={'format':1,'policies_verified':True,'policy_fingerprint':restore.fingerprint(document)}
    assert policy.capture_database(db,expected())==document and db.updates==1 and len(checks)>=3
    assert db.user.nt_passwd==bytes.fromhex('A'*32)
    before=db.updates
    assert restore.verify_database(db,document,expected(),lambda:None)==result and db.updates==before


@pytest.mark.parametrize('attack',['nt','global','derived_expiry','discarded_restriction'])
def test_policy_or_credential_mismatch_is_never_confirmed(attack):
    db=Database();document=sample_policy()
    if attack=='nt':db.user.nt_passwd=b'B'*16
    elif attack=='global':db.document['global']['minimum password age']=7
    elif attack=='derived_expiry':db.user.derived_expiry=123
    else:
        actual=db.update_sam_account
        def ignored(user):user.workstations='IGNORED';actual(user)
        db.update_sam_account=ignored
    with pytest.raises(ValueError):restore.restore_database(db,document,expected(),lambda:None)
    if attack in ('nt','global'):assert db.updates==0


def test_gate_failure_stops_before_native_user_update():
    db=Database()
    def failed():raise OSError('closed gate changed')
    with pytest.raises(OSError):restore.restore_database(db,sample_policy(),expected(),failed)
    assert db.updates==0


root_only=pytest.mark.skipif(os.name!='posix' or os.geteuid()!=0,reason='Actual root-owned private policy gate')


@root_only
@pytest.mark.parametrize('attack',['none','sealed','candidate_sealed','main_sealed','config','symlink','hardlink','open_gate','outside_parent'])
def test_generated_unsealed_bundle_guard_refuses_unsafe_targets(tmp_path,attack):
    state=tmp_path/'state';state.mkdir(mode=0o700)
    parent=state/'recovery-credentials';parent.mkdir(mode=0o700)
    bundle=parent/'fresh-private';bundle.mkdir(mode=0o700)
    (bundle/'private').mkdir(mode=0o700)
    file=bundle/'private/passdb.tdb';file.write_bytes(b'private fixture');file.chmod(0o600)
    config=bundle/'smb.conf';config.write_bytes(restore.private_config(bundle));config.chmod(0o600)
    if attack=='sealed':(bundle/'credentials-ready.json').write_text('{}')
    elif attack=='candidate_sealed':(bundle/'candidate-ready.json').write_text('{}')
    elif attack=='main_sealed':(bundle/'main-clone-ready.json').write_text('{}')
    elif attack=='config':config.write_text('[global]\npassdb backend = tdbsam\n')
    elif attack=='symlink':file.unlink();file.symlink_to('/etc/passwd')
    elif attack=='hardlink':os.link(file,state/'outside-link')
    elif attack=='open_gate':bundle.chmod(0o755)
    elif attack=='outside_parent':config=state/'smb.conf';config.write_text('[global]')
    fd=os.open(bundle,os.O_RDONLY|os.O_DIRECTORY)
    try:
        if attack=='none':restore.guard(config,fd)
        else:
            with pytest.raises((ValueError,OSError)):restore.guard(config,fd)
    finally:os.close(fd)
