import json
import os
import shutil
from pathlib import Path

import pytest

from app.services import encrypted_backup as encrypted
from app.services import verified_transfer as transfer
from .test_external_backup import backup, sample

PASSWORD = 'Synthetic lab recovery passphrase 2026'


@pytest.fixture
def protected_backup(backup, monkeypatch):
    if os.name!='posix' or shutil.which('restic') is None:
        pytest.skip('Real Linux restic roundtrip')
    backup.cfg.modules.samba.enabled=False
    # File-only Restic fixtures must not inspect a real host's Samba accounts.
    # Credential tests explicitly supply their synthetic identity document.
    monkeypatch.setattr(encrypted.samba_identity,'capture',lambda _:None)
    monkeypatch.setattr(encrypted,'filesystem_location',backup.location)
    monkeypatch.setattr(encrypted,'data_roots',lambda:[backup.source.parent,backup.parent])
    return backup


def create(fixture, name='Encrypted'):
    plan=encrypted.preview_encrypted(fixture.cfg,str(fixture.parent),name)
    return encrypted.create_encrypted(fixture.cfg,str(fixture.parent),name,plan['version'],PASSWORD)


def test_format_two_native_policy_metadata_survives_real_encrypted_roundtrip(protected_backup,monkeypatch):
    from .test_samba_identity import snapshot
    from .test_samba_policy import sample_policy
    doc=snapshot();doc.update(format=2,account_policies=sample_policy())
    doc['account_policies']['accounts']['fixtureuser']['hours']='00'+'ff'*20
    doc['account_policies']['accounts']['fixtureuser']['pw_history']='ab'*32
    monkeypatch.setattr(encrypted.samba_identity,'capture',lambda _:json.loads(json.dumps(doc)))
    fixture=protected_backup;result=create(fixture,'Policy-Encrypted')
    bundle=Path(result['destination'])
    plan=encrypted.preview_encrypted_restore(fixture.cfg,str(bundle),str(fixture.parent),'Policy-Recovered',PASSWORD)
    recovered=encrypted.restore_encrypted(fixture.cfg,str(bundle),str(fixture.parent),'Policy-Recovered',plan['version'],PASSWORD)
    assert encrypted.samba_identity.staged_snapshot(Path(recovered['destination']))==doc
    for path in bundle.rglob('*'):
        if path.is_file():
            content=path.read_bytes()
            assert b'OFFICE-PC' not in content and ('ab'*32).encode() not in content


def test_real_encrypted_backup_wrong_password_and_staged_recovery(protected_backup):
    fixture=protected_backup
    originals={p.name:p.read_bytes() for p in fixture.source.iterdir() if p.is_file()}
    result=create(fixture)
    bundle=Path(result['destination'])
    assert result['verified'] and result['encrypted'] and not result['password_stored']
    with pytest.raises(transfer.TransferError):
        encrypted.inspect_encrypted(fixture.cfg,str(bundle),'a wrong recovery passphrase')
    inspected=encrypted.inspect_encrypted(fixture.cfg,str(bundle),PASSWORD)
    assert inspected['bytes']>0
    # A plaintext copy of source content, passphrase or private configuration
    # must not have been placed on the external repository disk.
    for p in bundle.rglob('*'):
        if p.is_file():
            raw=p.read_bytes()
            assert PASSWORD.encode() not in raw
            assert all(content not in raw for content in originals.values())
    plan=encrypted.preview_encrypted_restore(fixture.cfg,str(bundle),str(fixture.source.parent),'Recovered',PASSWORD)
    recovered=encrypted.restore_encrypted(fixture.cfg,str(bundle),str(fixture.source.parent),'Recovered',plan['version'],PASSWORD)
    assert recovered['verified'] and recovered['staged_only'] and not recovered['live_configuration_changed']
    for name,content in originals.items():
        assert (fixture.source/name).read_bytes()==content
        restored=Path(recovered['destination'])/'contents'/str(fixture.source).lstrip('/')/name
        assert restored.read_bytes()==content
        assert restored.stat().st_mode & 0o777 == 0o600


def test_corrupted_ciphertext_is_not_confirmed(protected_backup):
    result=create(protected_backup)
    bundle=Path(result['destination'])
    pack=next(p for p in (bundle/'repository/data').rglob('*') if p.is_file())
    pack.chmod(0o600)  # Simulate an altered disk, including for non-root CI.
    content=bytearray(pack.read_bytes()); content[len(content)//2]^=0xff; pack.write_bytes(content)
    with pytest.raises((ValueError,OSError)):
        encrypted.inspect_encrypted(protected_backup.cfg,str(bundle),PASSWORD)


def test_missing_completion_locator_is_refused(protected_backup):
    bundle=Path(create(protected_backup)['destination'])
    (bundle/encrypted.LOCATOR).unlink()
    with pytest.raises((ValueError,OSError)):
        encrypted.inspect_encrypted(protected_backup.cfg,str(bundle),PASSWORD)


def test_changed_source_never_publishes_completion(protected_backup,monkeypatch):
    real=encrypted._restic
    def changing(repository,password,args,check,**kwargs):
        result=real(repository,password,args,check,**kwargs)
        if args[0]=='backup':
            (protected_backup.source/'changed.txt').write_text('changed while backup ran')
        return result
    monkeypatch.setattr(encrypted,'_restic',changing)
    with pytest.raises(transfer.TransferError):
        create(protected_backup)
    assert not (protected_backup.parent/'Encrypted'/encrypted.LOCATOR).exists()


def test_no_overwrite_of_existing_repository(protected_backup):
    first=create(protected_backup)
    marker=(Path(first['destination'])/encrypted.LOCATOR).read_bytes()
    with pytest.raises(transfer.TransferError):
        create(protected_backup)
    assert (Path(first['destination'])/encrypted.LOCATOR).read_bytes()==marker


@pytest.mark.parametrize('password',['short','a valid length\nwith newline','x'*513])
def test_unsafe_passphrase_is_rejected_before_any_write(password):
    with pytest.raises(transfer.TransferError):
        encrypted.password_value(password)


def test_api_requires_key_confirmation_and_never_silently_exports_plaintext(client,protected_backup):
    from .conftest import CSRF_HEADERS
    account={'username':'owner','password':'owner fixture password'}
    assert client.post('/api/auth/setup',headers=CSRF_HEADERS,json=account).status_code==200
    payload={'parent':str(protected_backup.parent),'name':'Encrypted','version':'fixture','confirmed':True,
             'encrypted':True,'password':PASSWORD,'password_confirm':PASSWORD}
    response=client.post('/api/backups/external/start',headers=CSRF_HEADERS,json=payload)
    assert response.status_code==400 and not (protected_backup.parent/'Encrypted').exists()
    response=client.post('/api/backups/external/start',headers=CSRF_HEADERS,json={**payload,'encrypted':False,'confirmed_plaintext':True})
    assert response.status_code==400
    response=client.post('/api/backups/external/start',headers=CSRF_HEADERS,json={**payload,'password':'short'})
    assert response.status_code==400


def test_secret_fields_are_not_exposed_by_model_representation():
    from app.routers.backups import ExternalRequest
    model=ExternalRequest(password=PASSWORD,password_confirm=PASSWORD)
    assert PASSWORD not in repr(model) and PASSWORD not in model.model_dump_json()


@pytest.mark.parametrize('invalid',[[],{'format':1,'encrypted':True,'complete':True,'snapshot':{},'bundle_id':42}])
def test_invalid_locator_types_are_controlled_errors(protected_backup,invalid):
    path=protected_backup.parent/'Invalid'; path.mkdir()
    (path/encrypted.LOCATOR).write_text(json.dumps(invalid))
    with pytest.raises(transfer.TransferError):
        encrypted.inspect_encrypted(protected_backup.cfg,str(path),PASSWORD)


def test_repository_descriptor_stays_on_original_after_path_replacement(protected_backup):
    bundle=Path(create(protected_backup)['destination'])
    repository=bundle/'repository'; moved=bundle/'retained-repository'; changed=False
    def check():
        nonlocal changed
        if not changed:
            repository.rename(moved); repository.mkdir(); changed=True
    output=encrypted._restic(repository,PASSWORD,['snapshots','--json'],check)
    assert json.loads(output) and not list(repository.iterdir())
    assert (moved/'config').is_file()


def test_replaced_recovery_folder_never_reports_success_or_writes_fallback(protected_backup,monkeypatch):
    fixture=protected_backup; bundle=Path(create(fixture)['destination'])
    plan=encrypted.preview_encrypted_restore(fixture.cfg,str(bundle),str(fixture.source.parent),'Recovered',PASSWORD)
    original=encrypted._restic
    destination=fixture.source.parent/'Recovered'
    def moved(repository,password,args,check,**kwargs):
        if args[0]=='restore':
            destination.rename(destination.with_name('Retained-Recovery'))
            destination.mkdir()
        return original(repository,password,args,check,**kwargs)
    monkeypatch.setattr(encrypted,'_restic',moved)
    with pytest.raises(transfer.TransferError):
        encrypted.restore_encrypted(fixture.cfg,str(bundle),str(fixture.source.parent),'Recovered',plan['version'],PASSWORD)
    assert not list(destination.iterdir())


def test_authenticated_snapshot_with_symlink_is_rejected_before_restore(protected_backup):
    import uuid
    fixture=protected_backup; root=fixture.source.parent/'Hostile'; root.mkdir()
    (root/'link').symlink_to('/etc/shadow')
    bundle=fixture.parent/'Hostile-Encrypted'; bundle.mkdir()
    identifier=uuid.uuid4().hex
    metadata=root/encrypted.METADATA
    metadata.write_text(json.dumps({'format':1,'bundle_id':identifier,'files':{},'directories':[str(root)]}))
    encrypted._restic(bundle/'repository',PASSWORD,['init','--repository-version','2'],lambda:None)
    output=encrypted._restic(bundle/'repository',PASSWORD,['backup','--json','--',str(root)],lambda:None)
    summary=json.loads(output.splitlines()[-1])
    snapshot=encrypted._snapshot_id(bundle/'repository',PASSWORD,summary['snapshot_id'],lambda:None)
    (bundle/encrypted.LOCATOR).write_text(json.dumps({'format':1,'encrypted':True,'complete':True,'bundle_id':identifier,'snapshot':snapshot,'metadata_path':str(metadata)}))
    with pytest.raises(transfer.TransferError,match='Unsafe'):
        encrypted.inspect_encrypted(fixture.cfg,str(bundle),PASSWORD)


@pytest.mark.parametrize('rows',[[],[{'id':'b'*64}],[{'id':'a'*64},{'id':'a'*63+'b'}],[{'id':'a'*64,'tags':['different-bundle']}]] )
def test_short_snapshot_ids_require_unique_matching_authenticated_metadata(monkeypatch,rows):
    monkeypatch.setattr(encrypted,'_restic',lambda *a,**kw:json.dumps(rows))
    with pytest.raises(transfer.TransferError,match='uniquely confirmed'):
        encrypted._snapshot_id(Path('/synthetic-repository'),PASSWORD,'a'*8,lambda:None,tag='expected-bundle')


def test_lan_credentials_remain_encrypted_and_return_as_verified_private_staging(protected_backup,monkeypatch):
    from app.services import samba_identity
    from .test_samba_identity import snapshot
    fixture=protected_backup;doc=snapshot()
    monkeypatch.setattr(samba_identity,'capture',lambda _:json.loads(json.dumps(doc)))
    result=create(fixture)
    bundle=Path(result['destination'])
    for file in bundle.rglob('*'):
        if file.is_file():assert doc['accounts'][0]['nt_hash'].encode() not in file.read_bytes()
    inspected=encrypted.inspect_encrypted(fixture.cfg,str(bundle),PASSWORD)
    assert inspected['metadata']['samba']['accounts']==1
    plan=encrypted.preview_encrypted_restore(fixture.cfg,str(bundle),str(fixture.source.parent),'Recovered-LAN',PASSWORD)
    recovered=encrypted.restore_encrypted(fixture.cfg,str(bundle),str(fixture.source.parent),'Recovered-LAN',plan['version'],PASSWORD)
    assert samba_identity.staged_snapshot(Path(recovered['destination']))==doc
    assert not recovered['live_configuration_changed']


def test_lan_credential_change_during_backup_cannot_publish_completion(protected_backup,monkeypatch):
    from app.services import samba_identity
    from .test_samba_identity import snapshot
    fixture=protected_backup;doc=snapshot()
    monkeypatch.setattr(samba_identity,'capture',lambda _:json.loads(json.dumps(doc)))
    actual=encrypted._restic
    def changed(repository,password,args,check,**kwargs):
        result=actual(repository,password,args,check,**kwargs)
        if args[0]=='backup':doc['accounts'][0]['nt_hash']='B'*32
        return result
    monkeypatch.setattr(encrypted,'_restic',changed)
    with pytest.raises(transfer.TransferError):create(fixture)
    assert not (fixture.parent/'Encrypted'/encrypted.LOCATOR).exists()


def test_encrypted_api_preview_never_exposes_lan_credentials(client,monkeypatch):
    from .conftest import CSRF_HEADERS
    from .test_samba_identity import snapshot
    secret=snapshot()
    client.post('/api/auth/setup',headers=CSRF_HEADERS,json={'username':'owner','password':'long test passphrase'})
    monkeypatch.setattr(encrypted,'preview_encrypted',lambda *a,**kw:{'encrypted':True,'lan_accounts_included':1,'_samba_snapshot':secret,'entries':[secret]})
    response=client.post('/api/backups/external/preview',headers=CSRF_HEADERS,json={'parent':'/synthetic-backup','encrypted':True})
    assert response.status_code==200
    assert response.json()=={'encrypted':True,'lan_accounts_included':1}
    assert secret['accounts'][0]['nt_hash'] not in response.text
