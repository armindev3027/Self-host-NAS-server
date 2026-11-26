import json
import os
import secrets

import pytest

from app.services import setup_pairing
from .conftest import CSRF_HEADERS


def prepare(monkeypatch):
    monkeypatch.setenv('SELFHOST_NAS_REQUIRE_SETUP_TOKEN','1')
    path=setup_pairing.token_path(); path.write_text(secrets.token_hex(32)); path.chmod(0o600)
    return path,path.read_text()


@pytest.mark.skipif(os.name=='posix' and os.geteuid()!=0,reason='Native pairing requires an actual root-owned installation file; covered in root Linux and VM/browser runs')
def test_only_local_installation_code_can_claim_first_owner(client,monkeypatch):
    path,token=prepare(monkeypatch)
    state=client.get('/api/auth/state').json()
    assert state['setup_token_required'] and token not in json.dumps(state)
    account={'username':'owner','password':'a secure fixture passphrase'}
    assert client.post('/api/auth/setup',headers=CSRF_HEADERS,json=account).status_code==403
    assert client.post('/api/auth/setup',headers=CSRF_HEADERS,json={**account,'setup_token':'f'*64}).status_code==403
    assert not client.get('/api/auth/state').json()['initialized']
    assert client.post('/api/auth/setup',headers=CSRF_HEADERS,json={**account,'setup_token':token}).status_code==200
    assert not path.exists()
    assert client.get('/api/auth/state').json()['authenticated']
    assert client.post('/api/auth/setup',headers=CSRF_HEADERS,json={**account,'setup_token':token}).status_code==409
    assert not client.get('/api/auth/state').json()['setup_token_required']


def test_missing_code_does_not_fall_back_to_open_setup(client,monkeypatch):
    monkeypatch.setenv('SELFHOST_NAS_REQUIRE_SETUP_TOKEN','1')
    response=client.post('/api/auth/setup',headers=CSRF_HEADERS,json={'username':'owner','password':'fixture passphrase 2026'})
    assert response.status_code==503
    assert not client.get('/api/auth/state').json()['initialized']


def test_pairing_never_resets_an_existing_owner(client,monkeypatch):
    assert client.post('/api/auth/setup',headers=CSRF_HEADERS,json={'username':'owner','password':'fixture passphrase 2026'}).status_code==200
    if os.name=='posix' and os.geteuid()==0:
        assert setup_pairing.ensure_token(rotate=True) is None
    path,token=prepare(monkeypatch)
    response=client.post('/api/auth/setup',headers=CSRF_HEADERS,json={'username':'other','password':'a different passphrase','setup_token':token})
    assert response.status_code==409


@pytest.mark.skipif(os.name!='posix',reason='Linux private pairing file')
def test_world_readable_pairing_code_is_refused(client,monkeypatch):
    path,token=prepare(monkeypatch); path.chmod(0o644)
    response=client.post('/api/auth/setup',headers=CSRF_HEADERS,json={'username':'owner','password':'fixture passphrase 2026','setup_token':token})
    assert response.status_code==503
