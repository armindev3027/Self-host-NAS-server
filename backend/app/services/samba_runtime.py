"""Bounded Samba resume after a validated, deliberate configuration change."""
from .runner import run_cmd
from .capacity_guard import require_configured_capacity
from .protected_storage import verify_pool_identities


def resume_samba(cfg):
    verify_pool_identities(cfg)
    require_configured_capacity(cfg)
    started=run_cmd(['systemctl','start','smbd.service'],timeout=30)
    if started.returncode:
        result=run_cmd(['systemctl','show','smbd.service','--property=Result','--value'],timeout=5)
        if result.returncode==0 and result.stdout.strip()=='start-limit-hit':
            # Several legitimate stop/publish/start transactions can exhaust
            # systemd's burst counter. Reset only that specific state, once.
            # The unit's storage/recovery ExecStartPre guards still run.
            cleared=run_cmd(['systemctl','reset-failed','smbd.service'],timeout=5)
            if cleared.returncode==0:
                started=run_cmd(['systemctl','start','smbd.service'],timeout=30)
    state=run_cmd(['systemctl','is-active','smbd.service'],timeout=5)
    if started.returncode or state.returncode or state.stdout.strip()!='active':
        raise RuntimeError('Samba resume was not confirmed; review service health and storage before retrying')
