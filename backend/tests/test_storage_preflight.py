"""Unit tests for home-NAS OS tagging, NTFS/unmounted/raw diagnostics, and safe mount."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from app.config import HubConfig
from app.services.runner import CmdResult
from app.services.storage_preflight import analyze_storage_preflight, mount_partition_safely

SAMPLE_BLK = [
    {
        "name": "sda",
        "type": "disk",
        "size": 1000204886016,
        "tran": "sata",
        "model": "ST1000DM003",
        "children": [
            {"name": "sda1", "type": "part", "size": 60000000000, "fstype": "ext4", "mountpoint": "/"},
            {"name": "sda2", "type": "part", "size": 500000000000, "fstype": "ntfs", "mountpoint": "/mnt/winhdd", "uuid": "WIN-123"},
        ],
    },
    {
        "name": "sdb",
        "type": "disk",
        "size": 1000204886016,
        "tran": "sata",
        "model": "WD Blue",
        "children": [
            {"name": "sdb1", "type": "part", "size": 900000000000, "fstype": "ext4", "mountpoint": None, "uuid": "EXT4-999"},
        ],
    },
    {
        "name": "sdc",
        "type": "disk",
        "size": 2000000000000,
        "tran": "usb",
        "model": "Raw USB HDD",
        "children": [],
    },
]


def test_preflight_detects_os_disk_ntfs_unmounted_and_raw(tmp_path: Path) -> None:
    win_dir = tmp_path / "winhdd"
    win_dir.mkdir()
    cfg = HubConfig()

    def fake_iso(live: str, bk: str) -> dict:
        return {"live_disks": ["sda"], "backup_disks": ["sda"], "isolated": False, "overlap": ["sda"]}

    with (
        patch("app.services.storage_preflight.list_block_devices", return_value=SAMPLE_BLK),
        patch("app.services.storage_preflight.get_smart_disks", return_value=[]),
        patch("app.services.storage_preflight.check_backup_isolation", side_effect=fake_iso),
        patch("app.services.storage_preflight.os.path.exists", return_value=True),
        patch("app.services.storage_preflight.os.path.realpath", side_effect=lambda p: p),
    ):
        report = analyze_storage_preflight(cfg, live_path="/mnt/winhdd", pc_data_path="", backup_path="/")

    codes = {a["code"] for a in report["alerts"]}
    assert "os_partition_selected" in codes
    assert "windows_filesystem" in codes
    assert "shared_os_disk" in codes
    assert "same_disk_backup" in codes
    assert "unmounted_partitions" in codes
    assert "raw_disks" in codes

    drives = {d["name"]: d for d in report["topology"]["drives"]}
    assert drives["sda"]["hosts_os"] is True
    assert drives["sdb"]["hosts_os"] is False
    assert drives["sdc"]["is_raw"] is True
    # Beginners must use the guarded Initialize action, never a pasted mkfs line.
    raw_alert = next(a for a in report["alerts"] if a["code"] == "raw_disks")
    assert not raw_alert.get("command_hint")


def test_floppy_and_tiny_devices_are_not_offered_as_nas_disks() -> None:
    stubs = [
        {"name": "fd0", "type": "disk", "size": 4096, "tran": None, "model": None, "children": []},
        {"name": "sdd", "type": "disk", "size": 64 * 1024**2, "tran": "usb", "model": "Card reader", "children": []},
    ]
    with (
        patch("app.services.storage_preflight.list_block_devices", return_value=SAMPLE_BLK + stubs),
        patch("app.services.storage_preflight.get_smart_disks", return_value=[]),
        patch("app.services.storage_preflight.check_backup_isolation",
              return_value={"live_disks": [], "backup_disks": [], "isolated": True, "overlap": []}),
    ):
        report = analyze_storage_preflight(HubConfig(), live_path="", pc_data_path="", backup_path="")
    names = {d["name"] for d in report["topology"]["drives"]}
    assert "fd0" not in names and "sdd" not in names and "sdc" in names


def test_mount_partition_safely_refuses_os_and_mounts_unmounted(tmp_path: Path, monkeypatch, same_host_mount_namespace) -> None:
    mnt_base = tmp_path / "mnt"
    mnt_base.mkdir()
    fstab = tmp_path / "fstab"
    fstab.write_text("# header\n", encoding="utf-8")
    monkeypatch.setenv("SELFHOST_NAS_MNT_BASE", str(mnt_base))
    monkeypatch.setenv("SELFHOST_NAS_FSTAB", str(fstab))

    with (
        patch("app.services.storage_preflight.list_block_devices", return_value=SAMPLE_BLK),
        patch("app.services.storage_preflight.get_smart_disks", return_value=[]),
        patch("app.services.storage_preflight.run_cmd", side_effect=lambda argv, **kw: CmdResult(0, "TYPE=ext4\nUUID=EXT4-999\n" if argv[0] == "blkid" else "", "")) as mocked_run,
        patch("app.services.storage_preflight.filesystem_location", return_value={"uuid": "EXT4-999", "mount": str(mnt_base / "newdisk")}),
    ):
        ok_os, msg_os, _ = mount_partition_safely("/dev/sda1", "rootcopy", True)
        assert ok_os is False
        assert "OS" in msg_os

        ok_mnt, _, target = mount_partition_safely("/dev/sdb1", "newdisk", True)
        assert ok_mnt is True
        assert target.endswith("/newdisk") or target.endswith("\\newdisk")
        assert mocked_run.call_args[0][0][0] == "mount"
        assert "UUID=EXT4-999" in fstab.read_text(encoding="utf-8")
