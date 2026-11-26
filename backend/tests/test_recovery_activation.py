import copy
import json
import os
from pathlib import Path
from types import SimpleNamespace
import uuid

import pytest

from app.services import recovery_activation as activation, recovery_credentials as credentials
from app.services import recovery_accounts as accounts, recovery_ownership as ownership, samba_identity as identities
from app.services.verified_transfer import TransferError
from .test_recovery_credentials import credential_job
from .test_recovery_accounts import reservation, staged, sample

pytestmark = pytest.mark.skipif(os.name != 'posix', reason='Local Linux recovery assessment')


@pytest.fixture
def inputs(credential_job, monkeypatch):
    r = credential_job
    monkeypatch.setattr(accounts, '_samba', lambda cfg: {'accounts': [], 'shares': {}})
    plan = credentials.preview(r.cfg, str(r.root), r.account_journal, r.bundle_name)
    prepared = credentials.prepare(r.cfg, str(r.root), r.account_journal, r.bundle_name, plan['version'])
    account = json.loads(Path(r.account_journal).read_text())['confirmed'][0]
    workspace = r.parent / 'Closed'; workspace.mkdir(mode=0o700)
    homes = {account['source']: {k: account[k] for k in ('target', 'uid', 'gid')}}
    homes[account['source']]['path'] = str(workspace / 'data' / account['source'])
    data = {'ownership_verified': True, 'workspace': str(workspace), 'private_homes': homes,
            'access_enabled': False, 'activation_authorized': False}
    journal = activation.state_dir() / 'recoveries' / (uuid.uuid4().hex + '.ownership.json')
    journal.parent.mkdir(mode=0o700)
    def write_journal():
        journal.write_bytes(identities.encode({'source_receipt_sha256': activation.recovery.verify_staging(str(r.root))['receipt_sha256'],
                                               'proposal': {k: data[k] for k in ('workspace', 'private_homes')}}))
        journal.chmod(0o600)
    write_journal()
    # This suite exercises cross-component matching; native proofs exercise the
    # real ownership verifier with actual accounts/chown rather than this stub.
    def verified(stage, path):
        assert stage == str(r.root) and path == str(journal)
        return copy.deepcopy(data)
    monkeypatch.setattr(ownership, 'verify', verified)
    return SimpleNamespace(**vars(r), ownership_journal=journal, data=data,
                           credential_bundle=Path(prepared['bundle']), write_journal=write_journal)


def assess(r):
    return activation.assess(r.cfg, str(r.root), r.account_journal, str(r.ownership_journal), r.bundle_name)


def test_matching_preparations_report_blockers_without_authorization_or_secret_output(inputs):
    r = inputs
    files = [r.ownership_journal, Path(r.account_journal), *[p for p in r.credential_bundle.rglob('*') if p.is_file()]]
    before = {p: (p.read_bytes(), p.stat().st_mode) for p in files}
    calls = list(r.tool_calls)
    result = assess(r)
    assert result['assessment_completed'] and result['verified_inputs_match']
    assert not result['activation_eligible'] and not result['activation_authorized'] and not result['access_enabled']
    assert not result['server_started'] and not result['main_passdb_modified'] and not result['live_configuration_changed']
    assert {b['code'] for b in result['blockers']} == {'source_account_policies_not_captured', 'ancestor_access_not_prepared', 'publication_transaction_not_implemented'}
    assert 'version' not in result and 'A'*32 not in json.dumps(result) and 'nt_hash' not in json.dumps(result)
    assert r.tool_calls == calls
    assert all((p.read_bytes(), p.stat().st_mode) == value for p, value in before.items())


@pytest.mark.parametrize('field,value', [('target','differentuser'), ('uid',23000), ('gid',23000)])
def test_individually_verified_files_cannot_be_combined_with_other_account_mapping(inputs, field, value):
    inputs.data['private_homes']['fixtureuser'][field] = value; inputs.write_journal()
    with pytest.raises(TransferError, match='same current account IDs'): assess(inputs)


@pytest.mark.parametrize('mode', ['busy', 'running', 'review'])
def test_pending_or_active_operation_blocks_assessment_before_reading_inputs(inputs, monkeypatch, mode):
    history = {'busy': mode=='busy', 'current': {'id':'running'} if mode=='running' else None,
               'needs_review': [{'id':'interrupted'}] if mode=='review' else [], 'items': []}
    monkeypatch.setattr(activation, 'operation_history', lambda: history)
    monkeypatch.setattr(activation, '_inputs', lambda *a: pytest.fail('Sensitive inputs must not be read under an active/review gate'))
    with pytest.raises(TransferError, match='review interrupted'): assess(inputs)


@pytest.mark.parametrize('mode', ['account', 'share'])
def test_main_samba_name_conflicts_refuse_even_when_private_bundles_verify(inputs, monkeypatch, mode):
    monkeypatch.setattr(accounts, '_samba', lambda cfg: {'accounts': [{'name':'freshuser'}] if mode=='account' else [],
                                                       'shares': {'freshuser':{}} if mode=='share' else {}})
    with pytest.raises(TransferError, match='conflicts with main Samba'): assess(inputs)


def test_corrupt_private_credential_database_cannot_receive_a_matching_inputs_report(inputs):
    (inputs.credential_bundle/'private/passdb.tdb').write_bytes(b'changed')
    with pytest.raises(TransferError): assess(inputs)


@pytest.mark.parametrize('mode', ['receipt', 'workspace', 'homes'])
def test_journal_must_still_match_its_independently_verified_result(inputs, mode):
    doc=json.loads(inputs.ownership_journal.read_text())
    if mode=='receipt':doc['source_receipt_sha256']='b'*64
    elif mode=='workspace':doc['proposal']['workspace']='/another/workspace'
    else:doc['proposal']['private_homes']={}
    inputs.ownership_journal.write_bytes(identities.encode(doc))
    with pytest.raises(TransferError, match='matching verified preparation'): assess(inputs)


@pytest.mark.parametrize('mode', ['journal', 'main', 'policy', 'history'])
def test_late_changes_cannot_receive_a_stable_matching_inputs_report(inputs, monkeypatch, mode):
    actual=activation._inputs; calls=0
    def changed(*args):
        nonlocal calls
        result=actual(*args); calls+=1
        if calls==1:
            if mode=='journal':inputs.ownership_journal.write_bytes(inputs.ownership_journal.read_bytes()+b' ')
            elif mode=='main':monkeypatch.setattr(accounts, '_samba', lambda cfg: {'accounts':[{'name':'unrelateduser'}], 'shares':{}})
            elif mode=='policy':monkeypatch.setattr(accounts, '_policy', lambda:'changed-provider-policy')
            else:monkeypatch.setattr(activation, 'operation_history', lambda:{'busy':False,'current':None,'needs_review':[],'items':[{'id':'new-success'}]})
        return result
    monkeypatch.setattr(activation, '_inputs', changed)
    with pytest.raises(TransferError, match='changed during assessment'): assess(inputs)


def test_claimed_policy_flag_in_legacy_snapshot_cannot_authorize_activation(inputs, monkeypatch):
    actual=identities.staged_snapshot
    def claimed(root):return {**actual(root), 'activation_policy':{'complete':True}, 'activation_authorized':True}
    monkeypatch.setattr(identities, 'staged_snapshot', claimed)
    result=assess(inputs)
    assert not result['activation_authorized'] and not result['activation_eligible']
    assert 'source_account_policies_not_captured' in {b['code'] for b in result['blockers']}


def test_additional_source_shares_are_explicitly_unhandled(inputs, monkeypatch):
    actual=identities.staged_snapshot
    monkeypatch.setattr(identities, 'staged_snapshot', lambda root:{**actual(root), 'shares':{'LegacyShared':{}}})
    result=assess(inputs)
    assert result['unhandled_shares']==['LegacyShared']
    assert 'additional_source_shares_not_restored' in {b['code'] for b in result['blockers']}
    assert not result['activation_authorized']


def test_structured_policy_capture_does_not_claim_private_policy_restoration(inputs, monkeypatch):
    from .test_samba_policy import sample_policy
    actual=identities.staged_snapshot
    monkeypatch.setattr(identities,'staged_snapshot',lambda root:{**actual(root),'format':2,'account_policies':sample_policy()})
    result=assess(inputs)
    assert result['account_policies_captured'] and not result['account_policies_restored']
    assert 'private_credential_policies_not_restored' in {b['code'] for b in result['blockers']}
    assert 'source_account_policies_not_captured' not in {b['code'] for b in result['blockers']}
    assert not result['activation_authorized']


def test_verified_policy_restoration_removes_only_its_own_blocker(inputs,monkeypatch):
    from .test_samba_policy import sample_policy
    source=identities.staged_snapshot;verified=credentials.verify
    monkeypatch.setattr(identities,'staged_snapshot',lambda root:{**source(root),'format':2,'account_policies':sample_policy()})
    monkeypatch.setattr(credentials,'verify',lambda *a,**k:{**verified(*a,**k),'account_policies_restored':True})
    monkeypatch.setattr(accounts,'_samba',lambda cfg:{'accounts':[],'shares':{},'account_policies':sample_policy(())})
    result=assess(inputs)
    assert result['account_policies_restored']
    assert {b['code'] for b in result['blockers']}=={'ancestor_access_not_prepared','publication_transaction_not_implemented'}
    assert not result['activation_authorized'] and not result['activation_eligible'] and not result['access_enabled']


@pytest.mark.parametrize('kind',['different','missing'])
def test_existing_host_global_account_policies_are_not_silently_replaced(inputs,monkeypatch,kind):
    from .test_samba_policy import sample_policy
    source=identities.staged_snapshot;verified=credentials.verify
    monkeypatch.setattr(identities,'staged_snapshot',lambda root:{**source(root),'format':2,'account_policies':sample_policy()})
    monkeypatch.setattr(credentials,'verify',lambda *a,**k:{**verified(*a,**k),'account_policies_restored':True})
    main={'accounts':[{'name':'existinguser'}],'shares':{}}
    if kind=='different':
        main['account_policies']=sample_policy(('existinguser',));main['account_policies']['global']['maximum password age']=86400
    monkeypatch.setattr(accounts,'_samba',lambda cfg:main)
    result=assess(inputs)
    assert 'main_account_policies_conflict' in {b['code'] for b in result['blockers']}
    assert not result['activation_authorized'] and not result['access_enabled']
