import base64
import hashlib
import hmac
import json
from unittest.mock import patch

import pytest

from app import security
from app.services import docker_service, samba_manager
from app.services.runner import CmdResult
from .conftest import CSRF_HEADERS


def test_logout_revokes_a_copied_cookie_and_new_login_works(client):
    client.post("/api/auth/setup", headers=CSRF_HEADERS, json={"username": "owner", "password": "long test passphrase"})
    stolen = client.cookies.get(security.SESSION_COOKIE)
    assert client.post("/api/auth/logout", headers=CSRF_HEADERS).status_code == 200
    client.cookies.set(security.SESSION_COOKIE, stolen)
    assert client.get("/api/storage/overview").status_code == 401
    client.cookies.clear()
    assert client.post("/api/auth/login", headers=CSRF_HEADERS, json={"username": "owner", "password": "long test passphrase"}).status_code == 200
    assert client.get("/api/auth/state").json()["authenticated"]


@pytest.mark.parametrize("payload", [["invalid"], {"u": "owner", "exp": "bad"}, {"u": [], "exp": 99999999999}])
def test_malformed_signed_claims_fail_closed(payload):
    raw = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    signature = hmac.new(security._get_secret(), raw.encode(), hashlib.sha256).hexdigest()
    assert security.verify_session_token_claims(f"{raw}.{signature}") == (None, "")


def test_origin_mismatch_blocks_changes_even_with_security_header(client):
    result = client.post("/api/auth/setup", headers={**CSRF_HEADERS, "Origin": "https://other.invalid"}, json={"username": "owner", "password": "long test passphrase"})
    assert result.status_code == 403


def test_non_owner_cannot_mutate_root_resources_or_read_private_settings(client):
    client.post("/api/auth/setup", headers=CSRF_HEADERS, json={"username": "owner", "password": "long test passphrase"})
    client.post("/api/auth/admins", headers=CSRF_HEADERS, json={"username": "helper", "password": "another long password"})
    client.post("/api/auth/login", headers=CSRF_HEADERS, json={"username": "helper", "password": "another long password"})
    for url, body in (("/api/storage/assign-role", {"role": "live", "mount_path": "/mnt/unused"}), ("/api/services/container/immich-server/stop", {}), ("/api/system/power", {"action": "poweroff"})):
        assert client.post(url, headers=CSRF_HEADERS, json=body).status_code == 403
    settings = client.get("/api/settings/config")
    assert settings.status_code == 200 and settings.json()["notifications"]["telegram_bot_token"] == ""
    assert client.get("/api/wizard/state").status_code == 403
    assert client.get("/api/backups/download/db/unused.sql.gz").status_code == 403


def test_unregistered_container_cannot_be_controlled():
    with patch.object(docker_service, "run_cmd") as command:
        assert not docker_service.control_container("unrelated-business-database", "stop")[0]
    command.assert_not_called()


def test_failed_samba_reload_restores_previous_file(cfg_env):
    path = samba_manager.get_smb_conf_path()
    previous = "[global]\n  workgroup = ORIGINAL\n"
    path.write_text(previous)
    def command(argv, **kwargs):
        if argv[0] == "testparm":
            return CmdResult(0, "", "")
        return CmdResult(1, "", "injected reload failure")
    with patch.object(samba_manager, "run_cmd", side_effect=command):
        ok, message = samba_manager._write_and_reload_smb(["[global]", "  workgroup = CHANGED"], {})
    assert not ok and "previous config restored" in message
    assert path.read_text() == previous


def test_api_responses_are_not_cacheable(client):
    response = client.get("/api/auth/state")
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"


def _session_cookie_headers(response):
    return [value for value in response.headers.get_list("set-cookie") if value.startswith(security.SESSION_COOKIE + "=")]


def test_session_cookie_is_scoped_to_the_api_and_not_sent_to_proxied_apps(client):
    response = client.post("/api/auth/setup", headers=CSRF_HEADERS, json={"username": "owner", "password": "long test passphrase"})
    cookies = _session_cookie_headers(response)
    issued = [value for value in cookies if "Max-Age=0" not in value and 'expires=Thu, 01 Jan 1970' not in value]
    assert len(issued) == 1 and "Path=/api;" in issued[0] + ";" and "HttpOnly" in issued[0]
    # The pre-1.0.5 root-scoped cookie is expired so FileBrowser stops receiving it.
    assert any("Path=/;" in value + ";" and value.startswith(security.SESSION_COOKIE + '="";') for value in cookies)
    token = client.cookies.get(security.SESSION_COOKIE, path="/api")
    assert token and not client.cookies.get(security.SESSION_COOKIE, path="/")


def test_legacy_root_cookie_is_moved_to_the_api_path(client):
    client.post("/api/auth/setup", headers=CSRF_HEADERS, json={"username": "owner", "password": "long test passphrase"})
    token = client.cookies.get(security.SESSION_COOKIE, path="/api")
    client.cookies.clear()
    client.cookies.set(security.SESSION_COOKIE, token, domain="testserver.local", path="/")
    response = client.get("/api/auth/state")
    assert response.json()["authenticated"]
    assert client.cookies.get(security.SESSION_COOKIE, path="/api") == token
    assert not client.cookies.get(security.SESSION_COOKIE, path="/")
    assert client.post("/api/auth/logout", headers=CSRF_HEADERS).status_code == 200
    assert not client.cookies.get(security.SESSION_COOKIE, path="/api")
