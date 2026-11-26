"""Cross-disk backup redundancy and LVM physical disk resolution tests."""

from __future__ import annotations

from unittest.mock import patch

from app.services.disk_service import check_backup_isolation
from app.services.runner import CmdResult


def test_cross_disk_isolation_detects_separate_disks(tmp_path) -> None:
    live = tmp_path / "disk1"
    bk = tmp_path / "storage2"
    live.mkdir()
    bk.mkdir()

    def fake_run(args: list[str], timeout: int = 15) -> CmdResult:
        cmd = " ".join(args)
        if "findmnt -no FSTYPE" in cmd:
            return CmdResult(0, "ext4\n", "")
        if "findmnt" in cmd and str(live) in cmd:
            return CmdResult(0, "/dev/mapper/vg_nas-lv_mobile\n", "")
        if "findmnt" in cmd and str(bk) in cmd:
            return CmdResult(0, "/dev/sdb1\n", "")
        if "lsblk -no TYPE,PKNAME /dev/mapper/vg_nas-lv_mobile" in cmd:
            return CmdResult(0, "lvm dm-0\n", "")
        if "lvs --noheadings" in cmd:
            return CmdResult(0, "  vg_nas\n", "")
        if "pvs --noheadings" in cmd:
            return CmdResult(0, "  /dev/sda1 vg_nas\n  /dev/sda5 vg_nas\n", "")
        if "lsblk -no PKNAME /dev/sda" in cmd:
            return CmdResult(0, "sda\n", "")
        if "lsblk -no TYPE,PKNAME /dev/sdb1" in cmd:
            return CmdResult(0, "part sdb\n", "")
        return CmdResult(1, "", "")

    with patch("app.services.disk_service.run_cmd", side_effect=fake_run):
        res = check_backup_isolation(str(live), str(bk))
    assert res["live_disks"] == ["sda"]
    assert res["backup_disks"] == ["sdb"]
    assert res["isolated"] is True
    assert res["overlap"] == []


def test_cross_disk_isolation_warns_on_same_disk(tmp_path) -> None:
    live = tmp_path / "disk1"
    bk = tmp_path / "part2"
    live.mkdir()
    bk.mkdir()

    def fake_run(args: list[str], timeout: int = 15) -> CmdResult:
        cmd = " ".join(args)
        if "findmnt -no FSTYPE" in cmd:
            return CmdResult(0, "ext4\n", "")
        if "findmnt" in cmd and str(live) in cmd:
            return CmdResult(0, "/dev/sda5\n", "")
        if "findmnt" in cmd and str(bk) in cmd:
            return CmdResult(0, "/dev/sda2\n", "")
        if "lsblk -no TYPE,PKNAME" in cmd:
            return CmdResult(0, "part sda\n", "")
        return CmdResult(1, "", "")

    with patch("app.services.disk_service.run_cmd", side_effect=fake_run):
        res = check_backup_isolation(str(live), str(bk))
    assert res["isolated"] is False
    assert res["overlap"] == ["sda"]
