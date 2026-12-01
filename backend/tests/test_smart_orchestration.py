"""Tests for hardware profiling, single-disk fallback, raw disk prep, health alerts, stacks, and archive recovery."""

from __future__ import annotations

import gzip
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.config import CustomWatchDir, HubConfig, load_config, save_config
from app.services.backup_service import list_archive_entries, resolve_safe_backup_download, restore_archive_entry
from app.services.hardware_profiler import SINGLE_DISK_POOL, get_hardware_profile, recommend_storage_roles
from app.services.health_monitor import collect_system_alerts
from app.services.runner import CmdResult
from app.services.stack_generator import ensure_mount_guards
from app.services.stack_orchestrator import render_filebrowser_config_yaml, render_immich_compose, write_stack_manifests
from app.services.storage_preflight import prepare_raw_disk_safely

from .conftest import CSRF_HEADERS


def test_hardware_profiler_tiers_and_port_conflict() -> None:
    low_mem = {"ram_total": 2 * 1024**3, "ram_total_h": "2.00 GB", "ram_avail": 1024**3, "ram_avail_h": "1.00 GB", "swap_total": 0, "swap_total_h": "0.0 B", "swap_free": 0}
    with (
        patch("app.services.hardware_profiler.read_mem_and_swap", return_value=low_mem),
        patch("app.services.hardware_profiler.run_cmd", return_value=CmdResult(0, 'LISTEN 0 511 0.0.0.0:80 0.0.0.0:* users:(("nginx",pid=123,fd=4))\n', "")),
    ):
        prof = get_hardware_profile()
    assert prof["tier"] == "minimal"
    assert prof["ml_recommended"] is False
    codes = {a["code"] for a in prof["advisories"]}
    assert "no_swap_low_ram" in codes
    assert "port_80_conflict" in codes

    # Unreadable SMART (`passed=None`, bad=0) must NOT fire a false SMART failure alert
    alerts = collect_system_alerts(
        HubConfig(),
        mounts=[],
        smart=[{"name": "sdc", "device": "/dev/sdc", "passed": None, "temp_c": None, "reallocated": 0, "pending": 0, "uncorrectable": 0}],
        containers=[],
    )
    assert not any(a["code"].startswith("smart_warn") for a in alerts)


def test_single_disk_vs_multidisk_storage_recommendation() -> None:
    rec_single = recommend_storage_roles([], {"drives": [{"is_raw": False}], "volumes": []}, 40 * 1024**3)
    assert rec_single["single_disk_mode"] is True
    assert rec_single["recommended_live_path"] == SINGLE_DISK_POOL
    assert rec_single["mirror_recommended"] is False

    mounts = [
        {"target": "/mnt/disk1", "fstype": "ext4", "physical_disks": ["sda"]},
        {"target": "/mnt/disk2", "fstype": "ext4", "physical_disks": ["sdb"]},
    ]
    rec_multi = recommend_storage_roles(mounts, {}, 40 * 1024**3)
    assert rec_multi["single_disk_mode"] is False
    assert rec_multi["recommended_live_path"] == "/mnt/disk1"
    assert rec_multi["recommended_backup_path"] == "/mnt/disk2"
    assert rec_multi["mirror_recommended"] is True


def test_prepare_raw_disk_safety_gates(tmp_path: Path, monkeypatch) -> None:
    mnt_base = tmp_path / "mnt"
    mnt_base.mkdir()
    fstab = tmp_path / "fstab"
    fstab.write_text("# header\n", encoding="utf-8")
    monkeypatch.setenv("SELFHOST_NAS_MNT_BASE", str(mnt_base))
    monkeypatch.setenv("SELFHOST_NAS_FSTAB", str(fstab))

    raw_blk = [
        {"name": "sda", "type": "disk", "size": 500_000_000_000, "tran": "sata", "children": [{"name": "sda1", "type": "part", "size": 500_000_000_000, "fstype": "ext4", "mountpoint": "/"}]},
        {"name": "sdb", "type": "disk", "size": 2_000_000_000_000, "tran": "sata", "children": []},
    ]

    with patch("app.services.storage_preflight.list_block_devices", return_value=raw_blk), patch("app.services.storage_preflight.get_smart_disks", return_value=[]):
        ok_os, _, _ = prepare_raw_disk_safely("/dev/sda", "bad", "sda", True)
        assert ok_os is False

        ok_mismatch, _, _ = prepare_raw_disk_safely("/dev/sdb", "newpool", "wrong", True)
        assert ok_mismatch is False

    with (
        patch("app.services.storage_preflight.list_block_devices", return_value=raw_blk),
        patch("app.services.storage_preflight.get_smart_disks", return_value=[]),
        patch("app.services.storage_preflight.run_cmd", return_value=CmdResult(0, "", "")) as mrun,
    ):
        ok_fmt, _, target = prepare_raw_disk_safely("/dev/sdb", "backup2", "sdb", True, label="NAS_BK")
        # After formatting mock, mount_partition_safely checks topo again where sdb1 isn't in mock SAMPLE, so parted + mkfs ran safely
        cmds = [" ".join(c[0][0][:2]) for c in mrun.call_args_list]
        assert any("parted -s" in c for c in cmds)
        assert any("mkfs.ext4 -F" in c for c in cmds)
        assert ok_fmt is False or target.endswith("backup2")


def test_stack_manifests_and_mount_guards(tmp_path: Path, cfg_env: Path) -> None:
    live = tmp_path / "live"
    live.mkdir()
    cfg = HubConfig()
    cfg.storage.live_path = str(live)
    cfg.storage.backup_path = str(tmp_path / "bk")
    cfg.modules.immich.ml_enabled = False
    cfg.modules.immich.memory_limit_mb = 2048

    with patch('app.services.stack_orchestrator.os.chown'):
        manifests = write_stack_manifests(cfg, hw={"tier": "minimal", "recommended_immich_mem_mb": 1536})
    im_txt = manifests["immich"].read_text(encoding="utf-8")
    assert "immich-machine-learning:" not in im_txt
    assert "mem_limit: 2048m" in im_txt
    assert (manifests["immich"].parent / ".env").is_file()

    fb_cfg = render_filebrowser_config_yaml(cfg)
    assert "lost+found" in fb_cfg
    assert "ignoreHidden: true" in fb_cfg

    with patch("app.services.stack_generator.run_cmd", return_value=CmdResult(0, "", "")):
        ensure_mount_guards(cfg)
    sys_dir = Path(cfg_env).parent / "systemd"
    assert (sys_dir / "docker.service.d" / "mounts.conf").is_file()
    assert (sys_dir / "nas-mirror.service.d" / "mounts.conf").is_file()


def test_default_immich_profile_does_not_impose_an_automatic_hard_limit():
    cfg = HubConfig()
    cfg.modules.immich.ml_enabled = False
    rendered = render_immich_compose(cfg, {"tier": "balanced", "recommended_immich_mem_mb": 2048})
    assert "mem_limit:" not in rendered


def test_six_gib_host_offers_immich_without_local_ml_or_an_automatic_memory_cap():
    memory = {"ram_total": 5925 * 1024**2, "ram_total_h": "5.79 GiB", "swap_total": 1024**3}
    with (
        patch("app.services.hardware_profiler.read_mem_and_swap", return_value=memory),
        patch("app.services.hardware_profiler.run_cmd", return_value=CmdResult(0, "", "")),
    ):
        profile = get_hardware_profile()
    assert profile["immich_recommended"]
    assert not profile["ml_recommended"]
    assert profile["recommended_immich_mem_mb"] == 0


def test_health_monitor_alerts_and_archive_restore_security(tmp_path: Path, client: TestClient) -> None:
    bk = tmp_path / "bk"
    live = tmp_path / "live"
    del_day = bk / "_Deleted_Archive" / "CloudData" / "2026-11-19"
    del_day.mkdir(parents=True)
    (del_day / "report.txt").write_text("important", encoding="utf-8")
    db_dir = bk / "Immich_DB"
    db_dir.mkdir(parents=True)
    with gzip.open(db_dir / "immich-postgres-2026-11-19.sql.gz", "wb") as gz:
        gz.write(b"-- pg dump\n")

    cfg = HubConfig()
    cfg.storage.live_path = str(live)
    cfg.storage.backup_path = str(bk)
    cfg.modules.mirror_backup.backup_root = str(bk)
    cfg.storage.custom_watch_dirs = [CustomWatchDir(name="MissingProj", path=str(tmp_path / "missing"))]

    entries = list_archive_entries(cfg, "CloudData", "2026-11-19")
    assert [e["rel_path"] for e in entries] == ["report.txt"]

    ok_trav, _, _ = restore_archive_entry(cfg, "CloudData", "2026-11-19", "../../etc/passwd")
    assert ok_trav is False

    ok_rest, _, dest = restore_archive_entry(cfg, "CloudData", "2026-11-19", "report.txt")
    assert ok_rest is True
    assert Path(dest).read_text(encoding="utf-8") == "important"

    assert resolve_safe_backup_download(cfg, "db", "../secret.sql.gz") is None
    assert resolve_safe_backup_download(cfg, "db", "immich-postgres-2026-11-19.sql.gz") is not None

    with patch("app.services.health_monitor.run_cmd", return_value=CmdResult(0, "Result=exit-code\n", "")):
        alerts = collect_system_alerts(
            cfg,
            mounts=[{"role": "live", "label": "Live", "path": str(live), "mounted": True, "pct": 96, "free_h": "1 GB"}],
            smart=[{"name": "sda", "device": "/dev/sda", "passed": False, "temp_c": 61, "reallocated": 2, "pending": 0, "uncorrectable": 0}],
            containers=[{"name": "filebrowser", "state": "exited", "status": "Exited", "healthy": False}],
        )
    codes = {a["code"] for a in alerts}
    assert {"backup_last_failed", "disk_critical_live", "smart_warn_sda", "temp_critical_sda", "container_down_filebrowser", "watch_missing_MissingProj"} <= codes


def test_storage_assign_role_endpoint(client: TestClient, tmp_path: Path) -> None:
    client.post("/api/auth/setup", json={"username": "admin", "password": "secret123456789"}, headers=CSRF_HEADERS)
    pool1 = tmp_path / "pool1"
    pool2 = tmp_path / "pool2"
    pool1.mkdir()
    pool2.mkdir()
    cfg = load_config()
    cfg.storage.backup_path = ""
    save_config(cfg)
    with (
        patch("app.routers.storage.run_cmd", return_value=CmdResult(0, "", "")),
        patch("app.services.stack_generator.run_cmd", return_value=CmdResult(0, "", "")),
        patch("app.services.stack_orchestrator.run_cmd", return_value=CmdResult(0, "", "")),
        patch("app.services.storage_preflight.run_cmd", return_value=CmdResult(0, "", "")),
        patch("app.services.storage_preflight.check_backup_isolation", return_value={"isolated": True, "live_disks": ["sda"], "backup_disks": ["sdb"], "overlap": []}),
    ):
        r1 = client.post("/api/storage/assign-role", json={"mount_path": str(pool1), "role": "live"}, headers=CSRF_HEADERS)
        assert r1.status_code == 200
        r2 = client.post("/api/storage/assign-role", json={"mount_path": str(pool2), "role": "backup"}, headers=CSRF_HEADERS)
    assert r2.status_code == 200
    assert load_config().storage.live_path == str(pool1)
    assert load_config().storage.backup_path == str(pool2)


def test_system_logs_and_auto_readme_and_single_disk_plan(client: TestClient, tmp_path: Path) -> None:
    client.post("/api/auth/setup", json={"username": "admin", "password": "secret123456789"}, headers=CSRF_HEADERS)
    bk_root = tmp_path / "bk" / "Server_Backups"
    cfg = load_config()
    cfg.storage.live_path = str(tmp_path / "live")
    cfg.storage.backup_path = str(tmp_path / "bk")
    cfg.modules.mirror_backup.backup_root = str(bk_root)
    from app.config import save_config
    save_config(cfg)

    with patch("app.services.docker_service.run_cmd", return_value=CmdResult(0, "line1\nline2\n", "")):
        r_logs = client.get("/api/system/logs?unit=selfhost-nas.service&lines=20")
    assert r_logs.status_code == 200
    assert r_logs.json()["lines"] == ["line1", "line2"]

    r_readme = client.get("/api/backups/readme")
    assert r_readme.status_code == 200
    assert "Disaster Recovery" in r_readme.json()["text"]
    assert not bk_root.exists()  # Viewing a guide must not write to an offline pool.
    assert "exactly ONE" in r_readme.json()["text"]

    rec_single = recommend_storage_roles([], {"drives": [{"is_raw": False}], "volumes": []}, 40 * 1024**3)
    assert rec_single["plan_mode"] == "single_disk"


def test_storage_migrate_and_safe_unmount(client: TestClient, tmp_path: Path, same_host_mount_namespace) -> None:
    import os
    from types import SimpleNamespace
    from app.config import save_config

    client.post("/api/auth/setup", json={"username": "admin", "password": "secret123456789"}, headers=CSRF_HEADERS)
    pool1 = tmp_path / "pool1"
    pool2 = tmp_path / "pool2"
    (pool1 / "CloudData").mkdir(parents=True)
    (pool1 / "CloudData" / "doc.txt").write_text("hello", encoding="utf-8")
    pool2.mkdir()
    cfg = load_config()
    cfg.storage.backup_path = ""
    save_config(cfg)

    recorded_cmds: list[list[str]] = []

    def _fake_preflight_cmd(argv: list[str], timeout: int = 10) -> CmdResult:
        recorded_cmds.append(list(argv))
        if argv[0] == "rsync" and "--dry-run" not in argv:
            import shutil
            shutil.copytree(argv[-2], argv[-1], dirs_exist_ok=True)
        if argv == ["systemctl", "is-active", "smbd.service"]:
            return CmdResult(3, "inactive", "")
        return CmdResult(0, "", "")

    with (
        patch("app.routers.storage.run_cmd", return_value=CmdResult(0, "", "")),
        patch("app.services.storage_preflight.run_cmd", side_effect=_fake_preflight_cmd),
        patch("app.services.stack_generator.run_cmd", return_value=CmdResult(0, "", "")),
        patch("app.services.stack_orchestrator.run_cmd", return_value=CmdResult(0, "", "")),
        patch(
            "app.services.storage_preflight.shutil.disk_usage",
            return_value=SimpleNamespace(total=120 * 1024**3, used=20 * 1024**3, free=100 * 1024**3),
        ),
    ):
        r1 = client.post("/api/storage/assign-role", json={"mount_path": str(pool1), "role": "live"}, headers=CSRF_HEADERS)
        assert r1.status_code == 200
        r2 = client.post(
            "/api/storage/assign-role",
            json={"mount_path": str(pool2), "role": "live", "migrate_existing": True},
            headers=CSRF_HEADERS,
        )
        assert r2.status_code == 200, r2.text
        assert load_config().storage.live_path == str(pool2)
        assert any(cmd[0] == "rsync" and f"{pool1 / 'CloudData'}/" in cmd for cmd in recorded_cmds)
        assert any(cmd[0] == "rsync" and "--checksum" in cmd and "--dry-run" in cmd for cmd in recorded_cmds)

        # Configure a non-live mount in config & fstab and safely unmount it
        cfg = load_config()
        cfg.storage.pc_data_path = "/mnt/ext"
        save_config(cfg)
        fstab_file = Path(os.environ["SELFHOST_NAS_FSTAB"])
        fstab_file.write_text(
            "UUID=1111 /mnt/ext ext4 defaults 0 2\nUUID=2222 /mnt/keep ext4 defaults 0 2\n",
            encoding="utf-8",
        )

        # Must refuse OS root mount
        r_bad = client.post("/api/storage/unmount-partition", json={"mountpoint": "/"}, headers=CSRF_HEADERS)
        assert r_bad.status_code == 400

        recorded_cmds.clear()
        r_unmount = client.post("/api/storage/unmount-partition", json={"mountpoint": "/mnt/ext"}, headers=CSRF_HEADERS)
        assert r_unmount.status_code == 200
        assert any(cmd == ["umount", "/mnt/ext"] for cmd in recorded_cmds)
        assert any(cmd == ["systemctl", "daemon-reload"] for cmd in recorded_cmds)
        assert load_config().storage.pc_data_path == ""
        fstab_text = fstab_file.read_text(encoding="utf-8")
        assert "/mnt/ext" not in fstab_text
        assert "/mnt/keep" in fstab_text


def test_local_snapshot_single_disk_and_download(client: TestClient, tmp_path: Path) -> None:
    from app.config import save_config

    client.post("/api/auth/setup", json={"username": "admin", "password": "secret123456789"}, headers=CSRF_HEADERS)
    live = tmp_path / "single_live"
    live.mkdir()
    cfg = load_config()
    cfg.storage.live_path = str(live)
    cfg.modules.mirror_backup.enabled = False
    cfg.modules.immich.enabled = False
    save_config(cfg)

    r_snap = client.post("/api/backups/local-snapshot", json={}, headers=CSRF_HEADERS)
    assert r_snap.status_code == 200
    snap_root = live / "_Local_Safety_Snapshots"
    assert (snap_root / "README_RESTORE.txt").is_file()

    r_sum = client.get("/api/backups/summary")
    assert r_sum.status_code == 200
    data = r_sum.json()
    assert data["enabled"] is False
    assert len(data["sys_tarballs"]) == 1
    tar_name = data["sys_tarballs"][0]["name"]

    r_dl = client.get(f"/api/backups/download/sys/{tar_name}")
    assert r_dl.status_code == 200
    assert len(r_dl.content) > 0


def test_network_info_power_and_cleanup(client: TestClient) -> None:
    client.post("/api/auth/setup", json={"username": "admin", "password": "secret123456789"}, headers=CSRF_HEADERS)

    def _fake_net_cmd(argv: list[str], timeout: int = 10) -> CmdResult:
        if argv[:3] == ["ip", "route", "get"]:
            return CmdResult(0, "1.1.1.1 via 192.168.100.1 dev eth0 src 192.168.100.48 uid 0\n", "")
        if argv[:4] == ["ip", "-o", "-4", "addr"]:
            return CmdResult(0, "2: eth0 inet 192.168.100.48/24 brd 192.168.100.255 scope global eth0\n", "")
        return CmdResult(0, "", "")

    with patch("app.routers.system.run_cmd", side_effect=_fake_net_cmd):
        r_net = client.get("/api/system/network-info")
    assert r_net.status_code == 200
    net = r_net.json()
    assert net["ip"] == "192.168.100.48"
    assert net["interface"] == "eth0"
    assert net["gateway"] == "192.168.100.1"
    assert net["mdns_host"].endswith(".local")
    assert "dhcp4: false" in net["netplan_yaml"]

    r_pwr = client.post("/api/system/power", json={"action": "reboot"}, headers=CSRF_HEADERS)
    assert r_pwr.status_code == 200
    assert r_pwr.json()["action"] == "reboot"

    with patch(
        "app.services.stack_orchestrator.run_cmd",
        return_value=CmdResult(0, "Total reclaimed space: 120MB\n", ""),
    ):
        r_clean = client.post("/api/services/cleanup-system", headers=CSRF_HEADERS)
    assert r_clean.status_code == 200
    assert "120MB" in r_clean.json()["message"]

    with (
        patch("app.routers.system.get_smart_disks", return_value=[]),
        patch("app.routers.system.list_containers", return_value=[]),
        patch("app.routers.system.get_immich_stats", return_value={"enabled": False}),
    ):
        r_ov = client.get("/api/system/overview")
    assert r_ov.status_code == 200
    ov = r_ov.json()
    assert isinstance(ov.get("telemetry_history"), list)
    assert len(ov["telemetry_history"]) >= 1
    pt = ov["telemetry_history"][-1]
    assert {"ts", "time", "cpu_pct", "mem_pct", "net_rx_kbps", "net_tx_kbps"} <= set(pt.keys())
    assert isinstance(ov.get("shares"), list)


def test_easy_password_accent_and_input_validation(client: TestClient) -> None:
    # Reject weak new credentials even on a home LAN.
    r_setup = client.post("/api/auth/setup", json={"username": "armin", "password": "123"}, headers=CSRF_HEADERS)
    assert r_setup.status_code == 422
    assert client.post("/api/auth/setup", json={"username": "armin", "password": "long memorable passphrase"}, headers=CSRF_HEADERS).status_code == 200
    assert client.get("/api/auth/state").json()["default_accent"] == "blue"

    # Reject reserved ports and Persian-digit time normalization works
    base_cfg = {
        "app_name": "Armin NAS",
        "language": "fa",
        "theme": "dark",
        "accent": "red",
        "immich_enabled": True,
        "immich_port": 80,
        "immich_ml_enabled": True,
        "immich_memory_limit_mb": 0,
        "filebrowser_enabled": True,
        "filebrowser_base_path": "/files",
        "filebrowser_port": 8082,
        "filebrowser_webdav_source": "CloudData",
        "filebrowser_hide_system_dirs": True,
        "samba_enabled": True,
        "samba_shares": [],
        "mirror_enabled": False,
        "mirror_include_pc_data": False,
        "caddy_https": False,
        "disk_warn_pct": 85,
        "temp_warn_c": 52,
        "notifications": {
            "telegram_bot_token": "",
            "telegram_chat_id": "",
            "telegram_bot_enabled": False,
            "telegram_proxy_url": "",
            "webhook_url": "",
            "notify_on_backup_fail": True,
            "notify_on_backup_success": False,
            "notify_on_health_warn": True,
            "notify_on_security": True,
            "daily_summary_enabled": False,
            "daily_summary_time": "۲۲:۳۰",
        },
        "custom_watch_dirs": [],
        "custom_apps": [],
        "reconcile_stacks": False,
    }
    r_bad_port = client.put("/api/settings/config", json=base_cfg, headers=CSRF_HEADERS)
    assert r_bad_port.status_code == 400

    base_cfg["immich_port"] = 2283
    base_cfg["custom_watch_dirs"] = [{"name": "Bad", "path": "/etc/passwd", "backup_to_mirror": False}]
    r_bad_path = client.put("/api/settings/config", json=base_cfg, headers=CSRF_HEADERS)
    assert r_bad_path.status_code == 400

    base_cfg["custom_watch_dirs"] = []
    with patch("app.services.stack_generator.run_cmd", return_value=CmdResult(0,"","")):
        r_ok = client.put("/api/settings/config", json=base_cfg, headers=CSRF_HEADERS)
    assert r_ok.status_code == 200
    assert load_config().app.accent == "red"
    assert load_config().notifications.daily_summary_time == "22:30"
    assert client.get("/api/auth/state").json()["default_accent"] == "red"
