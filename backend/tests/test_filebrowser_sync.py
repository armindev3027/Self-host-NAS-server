from unittest.mock import patch
from contextlib import nullcontext
import json

from app.config import HubConfig, AdminUser
from app.services import filebrowser_sync as sync
from app.services.runner import CmdResult


def test_filebrowser_password_uses_stdin_and_not_process_arguments():
    password='a private fixture passphrase'
    cfg=HubConfig()
    cfg.auth.admins=[AdminUser(username='owner',role='owner',password_hash='fixture')]
    def command(args,**kwargs):
        if args[:2]==['docker','inspect']:
            return CmdResult(0,json.dumps([{'Id':'fixture-id','State':{'Running':True}}]),'')
        assert password not in ' '.join(args)
        assert kwargs.get('input_text')==password+'\n'
        assert args[:4]==['docker','run','--rm','-i']
        assert '--network' in args and '--volumes-from' in args
        return CmdResult(0,'','')
    with patch.object(sync,'run_cmd',side_effect=command), patch.object(sync,'require_compatible_filebrowser'), patch.object(sync,'quiet_writers',return_value=nullcontext()):
        assert sync.sync_filebrowser_user(cfg,'owner',password,confirmed_reset_2fa=True)[0]


def test_filebrowser_cli_rejects_option_names_and_multiline_passwords():
    with patch.object(sync,'run_cmd') as command:
        assert not sync.sync_filebrowser_user(HubConfig(),'--admin','a valid fixture password')[0]
        assert not sync.sync_filebrowser_user(HubConfig(),'owner','a valid\nfixture password')[0]
        command.assert_not_called()


def test_independent_web_users_are_not_granted_broad_source_access():
    with patch.object(sync,'run_cmd') as command:
        assert not sync.sync_filebrowser_user(HubConfig(),'someone','a valid fixture password')[0]
        command.assert_not_called()


def test_unsupported_web_user_removal_is_explicit_and_never_calls_fake_cli():
    with patch.object(sync,'run_cmd') as command:
        ok,message=sync.remove_filebrowser_user(HubConfig(),'someone')
        assert not ok and 'not been confirmed' in message
        command.assert_not_called()


def test_owner_recovery_requires_specific_two_factor_reset_confirmation():
    cfg=HubConfig()
    cfg.auth.admins=[AdminUser(username='owner',role='owner',password_hash='fixture')]
    with patch.object(sync,'run_cmd') as command:
        assert not sync.sync_filebrowser_user(cfg,'owner','a valid fixture password')[0]
        command.assert_not_called()


def test_api_refuses_implicit_two_factor_reset_before_lan_password_change(client):
    from .conftest import CSRF_HEADERS
    client.post('/api/auth/setup',headers=CSRF_HEADERS,json={'username':'owner','password':'a valid fixture passphrase'})
    with patch('app.routers.shares.update_samba_password') as changed:
        response=client.put('/api/shares/users/owner/password',headers=CSRF_HEADERS,json={'new_password':'another valid fixture passphrase','sync_filebrowser':True})
    assert response.status_code==400 and 'two-factor' in response.json()['detail']
    changed.assert_not_called()
