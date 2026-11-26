import asyncio
import base64
import json
import os
import socket
import struct
import tempfile
import threading
from unittest.mock import AsyncMock
from concurrent.futures import Future
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from app import gateway
from app.control_protocol import MAX_REQUEST, ProtocolError, decode_request, encode
from app.control_worker import ControlWorker
from app.main import app as administrative_app
from .conftest import CSRF_HEADERS


def request_value(path='/api/health'):
    return {'v': 1, 'method': 'GET', 'path': path, 'query': '', 'headers': [['host', 'testserver']], 'body': '', 'client': '127.0.0.1'}


@pytest.fixture
def boundary(cfg_env, monkeypatch):
    if os.name != 'posix' or not hasattr(socket, 'SO_PEERCRED'):
        pytest.skip('Linux Unix peer credentials')
    with tempfile.TemporaryDirectory(prefix='nas-rpc-') as directory:
        path = str(Path(directory) / 'control.sock')
        loop, ready = asyncio.new_event_loop(), Future()
        worker = ControlWorker(administrative_app, os.getuid())
        def serve():
            asyncio.set_event_loop(loop)
            server = loop.run_until_complete(asyncio.start_unix_server(worker.connection, path=path, limit=MAX_REQUEST+4))
            ready.set_result(server)
            loop.run_forever()
            server.close()
            loop.run_until_complete(server.wait_closed())
            loop.close()
        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        ready.result(timeout=5)
        monkeypatch.setattr(gateway, 'SOCKET_PATH', path)
        try:
            with TestClient(gateway.app, client=('127.0.0.1', 1234)) as client:
                yield client, path, worker
        finally:
            loop.call_soon_threadsafe(loop.stop)
            thread.join(timeout=5)


def test_gateway_reaches_health_but_worker_still_checks_auth_and_csrf(boundary):
    client, _, _ = boundary
    assert client.get('/api/health').json() == {'status': 'ok'}
    assert client.get('/api/storage/overview').status_code == 401
    account = {'username': 'owner', 'password': 'a boundary fixture passphrase'}
    assert client.post('/api/auth/setup', json=account).status_code == 403
    assert client.post('/api/auth/setup', headers=CSRF_HEADERS, json=account).status_code == 200
    assert client.get('/api/auth/state').json()['authenticated']
    assert client.get('/api/settings/config').status_code == 200
    assert client.post('/api/auth/login', headers={**CSRF_HEADERS, 'Origin': 'https://other.example'}, json=account).status_code == 403


def test_non_gateway_uid_never_dispatches_api(boundary):
    client, _, worker = boundary
    worker.peer_uid = os.getuid() + 10000
    worker.app = AsyncMock()
    # The socket may close before the relay finishes writing; both visible
    # errors are fail-closed. The security assertion is no ASGI dispatch.
    assert client.get('/api/health').status_code in (400,503)
    worker.app.assert_not_awaited()


@pytest.mark.parametrize('changed', [
    {'path': '/etc/shadow'}, {'path': '/api/health\x00'}, {'method': 'EXEC'},
    {'headers': [['host','a'],['host','b']]}, {'headers': [['host','a\r\nb']]},
    {'headers': [['host','a'],['authorization','root']]}, {'client': 'not-an-address'},
    {'body': base64.b64encode(b'x'*(1024*1024+1)).decode()}, {'body': 'invalid!'},
])
def test_worker_rejects_untrusted_protocol_fields(changed):
    with pytest.raises((ProtocolError, ValueError)):
        decode_request({**request_value(), **changed})


def test_unknown_routes_do_not_reach_spa_or_file_fallback(boundary):
    client, _, _ = boundary
    assert client.get('/api/arbitrary-module/call').status_code == 404
    assert client.get('/api/%2e%2e/etc/shadow').status_code == 404


def test_request_limit_and_worker_failure_are_visible(boundary, monkeypatch):
    client, _, _ = boundary
    assert client.post('/api/auth/login', content=b'x'*(1024*1024+1)).status_code == 413
    monkeypatch.setattr(gateway, 'SOCKET_PATH', '/tmp/no-such-nas-control-socket')
    response = client.get('/api/health')
    assert response.status_code == 503
    assert response.json()['code'] == 'administrative_service_unavailable'


def test_length_prefix_is_bounded_before_payload_read(boundary):
    _, path, _ = boundary
    with socket.socket(socket.AF_UNIX) as connection:
        connection.settimeout(3)
        connection.connect(path)
        connection.sendall(struct.pack('!I', MAX_REQUEST+1))
        size = struct.unpack('!I', connection.recv(4))[0]
        assert json.loads(connection.recv(size))['status'] == 400


def test_static_files_are_served_without_administrative_worker(tmp_path, monkeypatch):
    (tmp_path/'index.html').write_text('public interface')
    monkeypatch.setenv('SELFHOST_NAS_DIST', str(tmp_path))
    with TestClient(gateway.app) as client:
        assert client.get('/').text == 'public interface'
        assert client.get('/files/private').status_code == 404
