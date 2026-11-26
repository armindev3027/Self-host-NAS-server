"""Perform mount changes in PID 1's namespace, not a systemd-private view."""
import os

from .runner import CmdResult, run_cmd


def mount_command(args: list[str], timeout: int = 15, runner=None) -> CmdResult:
    if not args or args[0] not in ("mount", "umount"):
        raise ValueError("Only fixed mount/unmount commands may enter the host mount namespace")
    invoke = runner or run_cmd
    if os.name == "posix":
        try:
            own = os.readlink("/proc/self/ns/mnt")
            host = os.readlink("/proc/1/ns/mnt")
        except OSError as exc:
            raise ValueError("The host mount namespace cannot be identified; no mount changes were made") from exc
        if own != host:
            return invoke(["nsenter", "--mount=/proc/1/ns/mnt", "--", *args], timeout=timeout)
    return invoke(args, timeout=timeout)
