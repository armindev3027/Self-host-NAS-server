"""Local installation pairing for the very first owner, never an account reset."""
import hmac
import os
import re
import secrets
from pathlib import Path

from ..config import get_all_admins, get_config_path, load_config
from .atomic_file import replace_bytes


def required():
    return os.environ.get('SELFHOST_NAS_REQUIRE_SETUP_TOKEN')=='1'


def token_path():
    return get_config_path().parent/'setup-token'


def read_token():
    path=token_path()
    if path.is_symlink() or not path.is_file() or path.stat().st_size>128:
        raise RuntimeError('Installation pairing code is unavailable. Rerun the installer locally to prepare first-owner setup')
    if os.name=='posix' and (path.stat().st_uid!=0 or path.stat().st_mode&0o077):
        raise RuntimeError('Installation pairing code permissions are unsafe; review them locally')
    token=path.read_text().strip()
    if not re.fullmatch('[a-f0-9]{64}',token):
        raise RuntimeError('Installation pairing code is damaged; regenerate it locally before setup')
    return token


def ensure_token(*, rotate=False):
    if os.name!='posix' or os.geteuid()!=0:
        raise RuntimeError('Only OS root can prepare the first-owner installation code')
    if get_all_admins(load_config()):
        return None  # Never turn pairing into an existing-account bypass.
    path=token_path()
    if path.is_symlink():
        raise RuntimeError('Installation pairing file redirects to another location')
    if path.exists() and not rotate:
        return read_token()
    token=secrets.token_hex(32)
    replace_bytes(path,token.encode(),0o600)
    return token


def verify_token(supplied):
    expected=read_token()
    return isinstance(supplied,str) and bool(re.fullmatch('[a-f0-9]{64}',supplied)) and hmac.compare_digest(supplied,expected)


def consume_token():
    # Existing-account checks already prevent reuse if cleanup is interrupted.
    # Do not report a successfully created account as failed over cleanup.
    try:
        token_path().unlink(missing_ok=True)
    except OSError:
        pass
