"""Publish desired Hub/proxy/share/guard files through the recovery journal."""
import os
import shlex
import tempfile
from pathlib import Path

from ..config import ConfigConflictError, save_managed_config
from . import stack_generator as proxy
from .samba_manager import get_smb_conf_path
from .storage_transaction import StorageRecoveryError


def _tokens(text):
    parser=shlex.shlex(text,posix=True)
    parser.whitespace_split=True
    parser.commenters='#'
    return list(parser)


def _validate_samba(before, after):
    path=get_smb_conf_path()
    current=path.read_bytes() if path.is_file() else None
    if current!=before:
        raise ConfigConflictError('Samba changed outside this request; refresh before changing settings')
    fd,name=tempfile.mkstemp(prefix='.samba-proposal-',suffix='.conf',dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as stream:
            stream.write(after)
        checked=proxy.run_cmd(['testparm','-s',name],timeout=10)
        if checked.returncode:
            raise ConfigConflictError('The proposed Samba configuration is invalid; no settings were changed')
    finally:
        Path(name).unlink(missing_ok=True)


def publish_configuration(cfg, previous, *, samba=None):
    files={}
    path=proxy.get_caddyfile_path()
    before=path.read_bytes() if path.is_file() else None
    after=proxy.render_caddyfile(cfg).encode()
    old_render=proxy.render_caddyfile(previous).encode()
    legacy = proxy.legacy_caddyfiles(previous)
    try:
        before_tokens = _tokens(before.decode()) if before is not None else None
    except (ValueError, UnicodeError):
        before_tokens = None
    legacy_matches = before_tokens in [_tokens(item) for item in legacy]
    proxy_changed=before is None or after!=old_render or legacy_matches
    if proxy_changed:
        if before is not None and not (legacy_matches or before_tokens in (_tokens(old_render.decode()), _tokens(after.decode()))):
            raise ConfigConflictError('Custom proxy configuration was detected. Review it before changing proxy settings; it was not overwritten')
        files[path]=(before,after,0o600)
    if samba is not None:
        smb_before,smb_after=samba
        _validate_samba(smb_before,smb_after)
        if smb_before!=smb_after:
            smb_path=get_smb_conf_path()
            files[smb_path]=(smb_before,smb_after,smb_path.stat().st_mode&0o777 if smb_path.is_file() else 0o644)
    for guard,content in proxy.render_mount_guards(cfg).items():
        files[guard]=(guard.read_bytes() if guard.is_file() else None,content,0o644)
    def apply():
        if proxy_changed:
            result=proxy.reload_caddy_content(after.decode())
            if result.returncode:
                raise ConfigConflictError('Proxy reload failed; previous configuration was restored')
    def rollback(record):
        if proxy_changed and before is not None:
            result=proxy.reload_caddy_content(before.decode())
            if result.returncode:
                state = proxy.run_cmd(['systemctl', 'is-active', 'selfhost-nas-proxy.service'], timeout=5)
                legacy = proxy.run_cmd(['docker', 'inspect', '-f', '{{.State.Running}}', 'selfhost-nas-caddy'], timeout=5)
                native_stopped = state.returncode in (3, 4) and state.stdout.strip() in ('inactive', 'failed', 'unknown')
                legacy_err = (legacy.stderr or '').lower()
                legacy_stopped = (
                    (legacy.returncode == 0 and legacy.stdout.strip().lower() == 'false')
                    or (legacy.returncode != 0 and ('no such object' in legacy_err or 'no such container' in legacy_err))
                )
                if native_stopped and legacy_stopped:
                    return
                raise StorageRecoveryError('Previous files were restored, but proxy runtime recovery needs OS-owner review')
    save_managed_config(cfg,files,apply=apply,rollback=rollback)
    if proxy.run_cmd(['systemctl','daemon-reload'],timeout=10).returncode:
        raise StorageRecoveryError('Configuration committed, but systemd reload failed; inspect service status before resuming data writers')
    return 'Proxy configuration applied' if proxy_changed else 'Proxy configuration unchanged'
