from unittest.mock import patch
import pytest
from app.config import HubConfig
from app.services import samba_runtime as runtime
from app.services.runner import CmdResult


def test_rate_limit_from_deliberate_transactions_is_retried_once():
    results=[CmdResult(1,'',''),CmdResult(0,'start-limit-hit\n',''),CmdResult(0,'',''),CmdResult(0,'',''),CmdResult(0,'active\n','')]
    with patch.object(runtime,'verify_pool_identities'),patch.object(runtime,'run_cmd',side_effect=results) as command:
        runtime.resume_samba(HubConfig())
    assert sum(call.args[0][1]=='start' for call in command.call_args_list)==2
    assert sum(call.args[0][1]=='reset-failed' for call in command.call_args_list)==1


def test_daemon_crash_is_not_retried_or_reset_as_rate_limit():
    results=[CmdResult(1,'',''),CmdResult(0,'exit-code\n',''),CmdResult(3,'failed\n','')]
    with patch.object(runtime,'verify_pool_identities'),patch.object(runtime,'run_cmd',side_effect=results) as command:
        with pytest.raises(RuntimeError,match='not confirmed'):
            runtime.resume_samba(HubConfig())
    assert not any(call.args[0][1]=='reset-failed' for call in command.call_args_list)


def test_missing_disk_never_starts_samba():
    with patch.object(runtime,'verify_pool_identities',side_effect=ValueError('missing disk')),patch.object(runtime,'run_cmd') as command:
        with pytest.raises(ValueError):runtime.resume_samba(HubConfig())
    command.assert_not_called()
