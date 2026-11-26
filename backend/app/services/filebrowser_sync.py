"""Explicit owner credential synchronization for the fixed FileBrowser profile.

Other users have independent FileBrowser ACLs and are managed in that app.
"""
from __future__ import annotations
import json
import re

from ..config import HubConfig
from .runner import run_cmd
from .filebrowser_profile import FILEBROWSER_IMAGE, data_directory, require_compatible_filebrowser
from .backup_quiescence import quiet_writers


def owner_sync_allowed(cfg, username):
    return any(user.username==username and user.role=='owner' for user in cfg.auth.admins)


def sync_filebrowser_user(cfg: HubConfig, username: str, password: str, *, confirmed_reset_2fa=False) -> tuple[bool, str]:
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{1,31}',username) or len(password)<12 or any(ch in password for ch in '\r\n\x00'):
        return False,'Use a safe account name and a passphrase of at least 12 characters without line breaks'
    if not owner_sync_allowed(cfg, username):
        return False,'FileBrowser users have independent folder permissions. Create and manage this account in FileBrowser Settings instead'
    if not confirmed_reset_2fa:
        return False,'The FileBrowser recovery CLI resets two-factor authentication. Confirm that specific recovery action or change the web password in FileBrowser Settings instead'
    if not cfg.modules.filebrowser.enabled:
        return False,'FileBrowser module disabled'
    try:
        require_compatible_filebrowser(cfg)
        result=run_cmd(['docker','inspect',cfg.modules.filebrowser.container],timeout=10)
        rows=json.loads(result.stdout)
        if result.returncode or len(rows)!=1 or rows[0]['State']['Running'] is not True:
            raise ValueError('FileBrowser must already be installed and running')
        row=rows[0]
        with quiet_writers(cfg,[data_directory(cfg),data_directory(cfg).parents[1]/'CloudData'],data_directory(cfg)):
            result=run_cmd(['docker','run','--rm','-i','--network','none','--read-only','--tmpfs','/tmp',
                            '--volumes-from',row['Id'],'--user','1000:1000',FILEBROWSER_IMAGE,
                            'user','set',username,'--password','-a','-c','/home/filebrowser/data/config.yaml'],
                           timeout=60,input_text=password+'\n')
            if result.returncode:
                raise ValueError('Offline FileBrowser account command failed; review the application before retrying')
        return True,'Owner FileBrowser account updated; independent users retain their existing permissions'
    except (ValueError,RuntimeError,KeyError,TypeError) as exc:
        return False,str(exc)


def remove_filebrowser_user(cfg: HubConfig, username: str) -> tuple[bool, str]:
    # The pinned upstream CLI has no user deletion command. Never invent one or
    # claim a LAN deletion also revoked independent web sessions or shares.
    return False,'Remove this independent account and its sessions/shares in FileBrowser Settings; web revocation has not been confirmed'
