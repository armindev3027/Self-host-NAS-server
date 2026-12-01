import os
from pathlib import Path
from unittest.mock import patch

from app.services import storage_preflight as storage
from app.services.runner import CmdResult


def test_mount_probes_real_filesystem_when_udev_metadata_is_stale(tmp_path, cfg_env, same_host_mount_namespace):
    topology = {"volumes": [{"dev_path": "/dev/sdb1", "is_os": False, "is_swap": False, "is_lvm_pv": False, "mountpoint": None, "fstype": None, "uuid": None}]}
    commands = []
    def command(argv, **kwargs):
        commands.append(argv)
        if argv[0] == "blkid":
            return CmdResult(0, "UUID=actually-formatted\nTYPE=ext4\n", "")
        return CmdResult(0, "", "")
    with patch.object(storage, "inspect_disk_topology", return_value=topology), patch.object(storage, "run_cmd", side_effect=command), patch.object(storage, "filesystem_location", return_value={"uuid": "actually-formatted", "mount": str(Path(os.environ["SELFHOST_NAS_MNT_BASE"]) / "fresh-volume")}):
        ok, message, target = storage.mount_partition_safely("/dev/sdb1", "fresh-volume")
    assert ok, message
    assert ["mount", "/dev/sdb1", target] in commands
    assert not any(argv[0].startswith("mkfs") for argv in commands)
    assert "UUID=actually-formatted" in Path(os.environ["SELFHOST_NAS_FSTAB"]).read_text()
