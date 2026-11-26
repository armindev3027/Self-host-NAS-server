from unittest.mock import patch

import pytest

from app.services import host_mounts
from app.services.runner import CmdResult


def test_private_service_mount_enters_host_namespace():
    with patch.object(host_mounts.os, "name", "posix"), patch.object(host_mounts.os, "readlink", side_effect=["mnt:[service]", "mnt:[host]"]), patch.object(host_mounts, "run_cmd", return_value=CmdResult(0, "", "")) as run:
        host_mounts.mount_command(["mount", "/dev/sdb1", "/mnt/data"])
    assert run.call_args.args[0] == ["nsenter", "--mount=/proc/1/ns/mnt", "--", "mount", "/dev/sdb1", "/mnt/data"]


def test_host_namespace_does_not_require_an_extra_namespace_switch():
    with patch.object(host_mounts.os, "name", "posix"), patch.object(host_mounts.os, "readlink", return_value="mnt:[host]"), patch.object(host_mounts, "run_cmd", return_value=CmdResult(0, "", "")) as run:
        host_mounts.mount_command(["umount", "/mnt/data"])
    assert run.call_args.args[0] == ["umount", "/mnt/data"]


def test_namespace_failure_and_other_commands_fail_closed():
    with pytest.raises(ValueError):
        host_mounts.mount_command(["sh", "-c", "anything"])
    with patch.object(host_mounts.os, "name", "posix"), patch.object(host_mounts.os, "readlink", side_effect=PermissionError()), patch.object(host_mounts, "run_cmd") as run:
        with pytest.raises(ValueError, match="no mount changes"):
            host_mounts.mount_command(["mount", "/dev/sdb1", "/mnt/data"])
        run.assert_not_called()
