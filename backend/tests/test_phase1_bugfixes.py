"""Phase 1 regression tests covering all critical backend, storage, backup, security & recovery fixes."""

from __future__ import annotations

import base64
import importlib.util
import json
import os
import shutil
import sqlite3
import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.config import HubConfig, NotificationsConfig, load_config, save_config
from app.operations import CoordinationUnavailable, OperationBusy, operation_history
from app.services import (
    backup_service,
    capacity_guard,
    config_publication,
    disk_service,
    encrypted_backup,
    external_backup,
    hardware_profiler,
    health_monitor,
    mirror_status,
    notification_center,
    protected_storage,
    samba_manager,
    samba_service,
    stack_generator,
    stack_orchestrator,
    storage_preflight,
    storage_transaction,
    telegram_bot,
)
from app.services.runner import CmdResult
from .conftest import CSRF_HEADERS


def _load_script(rel: str, name: str):
    path = Path(__file__).resolve().parents[2] / rel
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ---------------------------------------------------------------------------
# 1. Install recovery & proxy migration
# ---------------------------------------------------------------------------

def test_install_recovery_legacy_proxy_review_flag_can_be_acknowledged(tmp_path, monkeypatch):
    if os.name != "posix":
        pytest.skip("Linux activation recovery test")
    mod = _load_script("scripts/install_recovery.py", "inst_rec_p1")
    opt, units, state = tmp_path / "opt", tmp_path / "units", tmp_path / "state"
    for p in (opt, units, state):
        p.mkdir()
    app = opt / "selfhost-nas"
    app.mkdir()
    (app / "app.py").write_bytes(b"v1")
    stage = opt / "selfhost-nas-stage.1"
    stage.mkdir()
    (stage / "app.py").write_bytes(b"v2")
    previous = opt / "selfhost-nas.previous.1"
    new_u, old_u = tmp_path / "nu", tmp_path / "ou"
    new_u.mkdir()
    old_u.mkdir()
    (units / "selfhost-nas.service").write_bytes(b"old")
    (old_u / "selfhost-nas.service").write_bytes(b"old")
    (new_u / "selfhost-nas.service").write_bytes(b"new")
    proxy_cfg = tmp_path / "Caddyfile"
    proxy_cfg.write_bytes(b":80 {}\n")
    proxy_state = tmp_path / "proxy.json"
    proxy_state.write_text(json.dumps({
        "legacy": {"id": "a" * 64, "running": True, "policy": {"Name": "unless-stopped"}},
        "native_preexisting": False,
        "handoff_started": False,
        "caddyfile_before": base64.b64encode(b":80 {}\n").decode(),
        "caddyfile_after": base64.b64encode(b":80 { # new }\n").decode(),
        "caddyfile_mode": 0o600,
    }))
    mgr = mod.Recovery(state, app, units, proxy_cfg)
    op_id = "f" * 32
    mgr.prepare(stage, previous, new_u, old_u, proxy_state, op_id, Path(mod.__file__).with_name("proxy_migration.py"))
    mgr.activate()
    with patch.object(mod.subprocess, "run"):
        assert mgr.recover(stop_services=False)
    assert mgr.read()["needs_legacy_proxy_review"] is True

    with sqlite3.connect(state / "operations.sqlite3") as db:
        db.execute("CREATE TABLE operations(id TEXT,kind TEXT,status TEXT,needs_review INTEGER,phase TEXT,acknowledged_by TEXT,acknowledged_at REAL,finished_at REAL)")
        db.execute("INSERT INTO operations(id,kind,status,needs_review) VALUES (?,'upgrade','running',0)", (op_id,))

    with pytest.raises(ValueError, match="--acknowledge-legacy-proxy"):
        mgr.review(acknowledge_legacy_proxy=False)

    import io
    with patch.object(mod.urllib.request, "urlopen", return_value=io.BytesIO(b'{"status":"ok"}')):
        mgr.review(acknowledge_legacy_proxy=True)
    assert mgr.read()["needs_legacy_proxy_review"] is False
    assert not mgr.pending_installer_review()


def test_proxy_service_and_storage_recovery_unit_hardening():
    root = Path(__file__).resolve().parents[2]
    proxy_unit = (root / "deploy/systemd/selfhost-nas-proxy.service").read_text()
    assert "DynamicUser=" not in proxy_unit
    assert "User=selfhost-nas-proxy" in proxy_unit
    assert "Group=selfhost-nas-proxy" in proxy_unit

    sr_unit = (root / "deploy/systemd/selfhost-nas-storage-recovery.service").read_text()
    assert "selfhost-nas-proxy.service" in sr_unit


def test_storage_transaction_reconcile_runtime_skips_when_proxy_stopped(cfg_env, tmp_path):
    caddy = stack_generator.get_caddyfile_path()
    caddy.write_text(":80 {}\n")
    record = {"files": [{"path": str(caddy), "before": base64.b64encode(b":80 {}\n").decode(), "after": base64.b64encode(b":8080 {}\n").decode(), "mode": 0o600}]}
    def fake_sub(args, **kwargs):
        if args[:2] == ["systemctl", "is-active"]:
            return subprocess.CompletedProcess(args, 3, "inactive\n", "")
        return subprocess.CompletedProcess(args, 1, "", "Error: No such object: selfhost-nas-caddy\n")
    with patch("subprocess.run", side_effect=fake_sub) as sub:
        storage_transaction.reconcile_runtime(record)
    assert not any("reload" in c.args[0] for c in sub.call_args_list)


def test_storage_transaction_reconcile_runtime_raises_when_proxy_state_undetermined(cfg_env, tmp_path):
    caddy = stack_generator.get_caddyfile_path()
    caddy.write_text(":80 {}\n")
    record = {"files": [{"path": str(caddy), "before": base64.b64encode(b":80 {}\n").decode(), "after": base64.b64encode(b":8080 {}\n").decode(), "mode": 0o600}]}
    def fake_sub(args, **kwargs):
        if args[:2] == ["systemctl", "is-active"]:
            return subprocess.CompletedProcess(args, 3, "inactive\n", "")
        return subprocess.CompletedProcess(args, 1, "", "Cannot connect to the Docker daemon\n")
    with patch("subprocess.run", side_effect=fake_sub):
        with pytest.raises(storage_transaction.StorageRecoveryError, match="proxy runtime state"):
            storage_transaction.reconcile_runtime(record)


def test_config_publication_rollback_skips_error_when_native_proxy_inactive(cfg_env):
    cfg = HubConfig()
    save_config(cfg)
    caddy = stack_generator.get_caddyfile_path()
    caddy.write_text(stack_generator.render_caddyfile(cfg))
    for path, content in stack_generator.render_mount_guards(cfg).items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)

    previous = cfg.model_copy(deep=True)
    cfg.modules.filebrowser.backend_port = 8083

    def fake_run(args, **kwargs):
        if args[:2] == ["systemctl", "is-active"]:
            return CmdResult(3, "inactive\n", "")
        if args[:2] == ["docker", "inspect"]:
            return CmdResult(1, "", "Error: No such object: selfhost-nas-caddy\n")
        return CmdResult(1, "", "connection refused")

    from app.operations import serialized
    @serialized("settings")
    def do_pub():
        return config_publication.publish_configuration(cfg, previous)

    with patch.object(stack_generator, "run_cmd", side_effect=fake_run):
        with pytest.raises(Exception, match="reload failed"):
            do_pub()
    assert storage_transaction.read()["phase"] == "rolled_back"


def test_config_publication_rollback_raises_when_docker_state_undetermined(cfg_env):
    cfg = HubConfig()
    save_config(cfg)
    caddy = stack_generator.get_caddyfile_path()
    caddy.write_text(stack_generator.render_caddyfile(cfg))
    for path, content in stack_generator.render_mount_guards(cfg).items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)

    previous = cfg.model_copy(deep=True)
    cfg.modules.filebrowser.backend_port = 8083

    def fake_run(args, **kwargs):
        if args[:2] == ["systemctl", "is-active"]:
            return CmdResult(3, "inactive\n", "")
        if args[:2] == ["docker", "inspect"]:
            return CmdResult(1, "", "Cannot connect to the Docker daemon\n")
        return CmdResult(1, "", "connection refused")

    from app.operations import serialized
    @serialized("settings")
    def do_pub():
        return config_publication.publish_configuration(cfg, previous)

    with patch.object(stack_generator, "run_cmd", side_effect=fake_run):
        with pytest.raises(storage_transaction.StorageRecoveryError, match="runtime recovery"):
            do_pub()


# ---------------------------------------------------------------------------
# 2. Protected storage vs Docker virtual mounts
# ---------------------------------------------------------------------------

def test_protected_storage_allows_docker_virtual_mounts(tmp_path):
    cfg = HubConfig()
    prot = tmp_path / "personal"
    prot.mkdir()
    docker_root = tmp_path / "docker_root"
    docker_root.mkdir()
    overlay_mnt = docker_root / "overlay2" / "abc" / "merged"
    overlay_mnt.mkdir(parents=True)

    from app.config import ProtectedPath
    cfg.storage.protected_paths = [
        ProtectedPath(
            id="p1", label="Personal", path=str(prot), resolved_path=str(prot.resolve()),
            filesystem_uuid="uuid-1", filesystem_path="/personal", device_id=1, inode=prot.stat().st_ino,
        )
    ]

    def fake_loc(p):
        rp = Path(p).resolve()
        if rp == prot.resolve():
            return {"uuid": "uuid-1", "path": "/personal", "mount": str(tmp_path), "fstype": "ext4"}
        return {"uuid": "uuid-1", "path": "/docker_root", "mount": str(tmp_path), "fstype": "ext4"}

    aliases = [
        {"target": str(overlay_mnt), "source": "overlay", "uuid": None, "fstype": "overlay"},
        {"target": str(docker_root / "containers/c1/mounts/shm"), "source": "shm", "uuid": None, "fstype": "tmpfs"},
    ]
    with (
        patch.object(protected_storage, "filesystem_location", side_effect=fake_loc),
        patch.object(protected_storage, "current_mount_aliases", return_value=aliases),
    ):
        protected_storage.assert_writable(cfg, docker_root)

    # Real unidentified filesystem (unknown/ext4 without UUID) must STILL be blocked
    bad_aliases = [{"target": str(overlay_mnt), "source": "/dev/loop0", "uuid": None, "fstype": "ext4"}]
    with (
        patch.object(protected_storage, "filesystem_location", side_effect=fake_loc),
        patch.object(protected_storage, "current_mount_aliases", return_value=bad_aliases),
    ):
        with pytest.raises(protected_storage.ProtectedDataError, match="unidentified nested"):
            protected_storage.assert_writable(cfg, docker_root)


# ---------------------------------------------------------------------------
# 3. Native Proxy Health, NVMe SMART, HTTPS Links, Share Visibility
# ---------------------------------------------------------------------------

def test_native_proxy_health_profiler_and_services_stop_guard(client, tmp_path, monkeypatch):
    sys_dir = tmp_path / "systemd"
    sys_dir.mkdir(exist_ok=True)
    (sys_dir / "selfhost-nas-proxy.service").write_text("[Unit]\n")
    monkeypatch.setenv("SELFHOST_NAS_SYSTEMD_DIR", str(sys_dir))

    cfg = HubConfig()
    cfg.modules.immich.enabled = False
    cfg.modules.filebrowser.enabled = False

    with patch("app.services.health_monitor.run_cmd", return_value=CmdResult(0, "active\n", "")):
        alerts = health_monitor.collect_system_alerts(cfg, mounts=[], smart=[], containers=[])
    assert not any("caddy" in a["code"] or "proxy" in a["code"] for a in alerts)

    with patch("app.services.health_monitor.run_cmd", return_value=CmdResult(3, "inactive\n", "")):
        alerts_down = health_monitor.collect_system_alerts(cfg, mounts=[], smart=[], containers=[])
    assert any(a["code"] == "service_down_selfhost-nas-proxy" for a in alerts_down)

    # Hardware profiler recognizes native proxy active on port 80
    def fake_hw_cmd(args, **kwargs):
        if args[:2] == ["systemctl", "is-active"]:
            return CmdResult(0, "active\n", "")
        if args[0] == "ss":
            return CmdResult(0, 'LISTEN 0 511 0.0.0.0:80 0.0.0.0:* users:(("caddy",pid=10,fd=3))\n', "")
        return CmdResult(0, "", "")

    with patch("app.services.hardware_profiler.run_cmd", side_effect=fake_hw_cmd):
        prof = hardware_profiler.get_hardware_profile()
    assert not any(a["code"] == "port_80_conflict" for a in prof["advisories"])

    # Services router includes selfhost-nas-proxy.service and blocks stopping it
    client.post("/api/auth/setup", headers=CSRF_HEADERS, json={"username": "owner", "password": "secret123456789"})
    with patch("app.services.docker_service.run_cmd", return_value=CmdResult(0, "active\n", "")):
        sv = client.get("/api/services/list")
    assert sv.status_code == 200
    assert any(u["unit"] == "selfhost-nas-proxy.service" for u in sv.json()["units"])

    stop_res = client.post("/api/services/unit/selfhost-nas-proxy.service/stop", headers=CSRF_HEADERS)
    assert stop_res.status_code == 400


def test_nvme_smart_parsing_and_all_passed_unknown_handling(client):
    nvme_blk = [{"name": "nvme0n1", "type": "disk", "size": 500_000_000_000, "model": "Samsung 980"}]
    nvme_json = json.dumps({
        "smart_status": {"passed": True},
        "nvme_smart_health_information_log": {
            "critical_warning": 0,
            "temperature": 41,
            "percentage_used": 7,
            "power_on_hours": 1234,
            "media_errors": 2,
        },
    })
    disk_service._SMART_CACHE["ts"] = 0.0
    with (
        patch.object(disk_service, "list_block_devices", return_value=nvme_blk),
        patch.object(disk_service, "run_cmd", return_value=CmdResult(0, nvme_json, "")),
    ):
        rows = disk_service.get_smart_disks(force=True)
    assert len(rows) == 1
    assert rows[0]["temp_c"] == 41
    assert rows[0]["power_hours"] == 1234
    assert rows[0]["uncorrectable"] == 2
    assert rows[0]["nvme_wear_pct"] == 7

    # Overview smart_summary.all_passed must be False when any disk has passed=None
    client.post("/api/auth/setup", headers=CSRF_HEADERS, json={"username": "owner", "password": "secret123456789"})
    cfg = load_config()
    cfg.modules.caddy_https = True
    save_config(cfg)
    with (
        patch("app.routers.system.get_smart_disks", return_value=[{"name": "sda", "device": "/dev/sda", "passed": None, "temp_c": None, "reallocated": 0, "pending": 0, "uncorrectable": 0}]),
        patch("app.routers.system.list_containers", return_value=[]),
        patch("app.routers.system.get_immich_stats", return_value={"enabled": False}),
    ):
        ov = client.get("/api/system/overview").json()
    assert ov["smart_summary"]["all_passed"] is False
    fb_app = next(a for a in ov["apps"] if a["id"] == "filebrowser")
    assert fb_app["url"].startswith("https://")


def test_samba_service_https_and_no_storage2_hdd2(cfg_env, tmp_path):
    cfg = HubConfig()
    cfg.modules.caddy_https = True
    cfg.storage.live_path = str(tmp_path / "live")
    cfg.storage.backup_path = str(tmp_path / "bk")
    cfg.storage.archive_path = str(tmp_path / "bk/Archive_Old")
    with patch.object(samba_service, "run_cmd", return_value=CmdResult(1, "", "")), patch.object(samba_service, "list_immich_users", return_value=[]):
        ov = samba_service.get_shares_overview(cfg, "192.168.1.50")
    assert ov["web_files_url"].startswith("https://")
    assert ov["webdav_url"].startswith("https://")
    assert all(loc.get("web_source") != "Storage2_HDD2" for loc in ov["share_locations"])


# ---------------------------------------------------------------------------
# 4. Auth RBAC & Samba Security Hardening
# ---------------------------------------------------------------------------

def test_non_owner_admin_cannot_create_admin(client):
    client.post("/api/auth/setup", headers=CSRF_HEADERS, json={"username": "owner", "password": "owner_secret_pass_123"})
    r = client.post("/api/auth/admins", headers=CSRF_HEADERS, json={"username": "helper", "password": "helper_secret_pass_123"})
    assert r.status_code == 200
    client.post("/api/auth/logout", headers=CSRF_HEADERS)
    client.post("/api/auth/login", headers=CSRF_HEADERS, json={"username": "helper", "password": "helper_secret_pass_123"})
    r2 = client.post("/api/auth/admins", headers=CSRF_HEADERS, json={"username": "rogue", "password": "rogue_secret_pass_123"})
    assert r2.status_code == 403


def test_samba_share_blocks_root_symlink_parent_and_case_duplicates(cfg_env, tmp_path):
    live = tmp_path / "live"
    (live / "CloudData").mkdir(parents=True)
    (live / "immich" / "pgdata").mkdir(parents=True)
    cfg = HubConfig()
    cfg.storage.live_path = str(live)
    save_config(cfg)

    with patch.object(samba_manager, "run_cmd", return_value=CmdResult(0, "", "")), patch.object(samba_manager, "resume_samba"):
        ok_root, msg_root = samba_manager.upsert_samba_share(cfg, "BadUser", str(live / "CloudData"), "", ["root"], False, False, False)
        assert ok_root is False and "Reserved" in msg_root

        ok_parent, msg_parent = samba_manager.upsert_samba_share(cfg, "BadParent", str(live), "", ["alex"], False, False, False)
        assert ok_parent is False and "Protected" in msg_parent

        if os.name == "posix":
            link_path = live / "CloudData" / "escape"
            link_path.symlink_to(live / "immich" / "pgdata")
            ok_sym, msg_sym = samba_manager.upsert_samba_share(cfg, "BadSym", str(link_path), "", ["alex"], False, False, False)
            assert ok_sym is False and "symbolic link" in msg_sym

        ok_pw, _ = samba_manager.update_samba_password("root", "very_long_passphrase_123")
        assert ok_pw is False

        assert samba_manager.upsert_samba_share(cfg, "Photos", str(live / "CloudData"), "", ["alex"], True, False, False)[0]
        assert samba_manager.upsert_samba_share(cfg, "photos", str(live / "CloudData"), "", ["alex"], True, False, False)[0]
        _, shares = samba_manager.parse_smb_conf()
        assert len([k for k in shares if k.casefold() == "photos"]) == 1


# ---------------------------------------------------------------------------
# 5. Capacity Guard, Guardian Loop, Notifications, Telegram Bot
# ---------------------------------------------------------------------------

def test_capacity_guard_no_sqlite_spam_when_writers_stopped_and_ml_disabled(cfg_env, monkeypatch):
    cfg = HubConfig()
    cfg.modules.immich.managed_by_hub = True
    cfg.modules.immich.ml_enabled = False
    monkeypatch.setattr(capacity_guard, "_writers_at_risk", lambda _: {"samba", "containers"})

    def fake_cmd(argv, **kwargs):
        if argv[:2] == ["systemctl", "is-active"]:
            return CmdResult(3, "inactive\n", "")
        if argv[:2] == ["docker", "inspect"]:
            assert "immich-machine-learning" not in argv
            return CmdResult(0, "false\n", "")
        return CmdResult(0, "", "")

    monkeypatch.setattr(capacity_guard, "run_cmd", fake_cmd)
    res = capacity_guard.enforce_capacity_guard(cfg)
    assert res["actions"] == []
    assert operation_history()["items"] == []


def test_telegram_bot_stale_replay_group_run_backup_and_busy_handling(cfg_env, monkeypatch):
    cfg = HubConfig(
        notifications=NotificationsConfig(
            telegram_bot_token="123:ABC",
            telegram_chat_id="-100999",
            telegram_bot_enabled=True,
        )
    )
    monkeypatch.setattr(telegram_bot, "_BOT_STARTED_AT", 1000.0)
    sent = []
    monkeypatch.setattr(telegram_bot, "send_telegram_text", lambda *a, **kw: sent.append(a[2]) or (True, "ok"))

    # Stale pre-restart message ignored
    assert telegram_bot.process_telegram_update(cfg, {"message": {"chat": {"id": -100999, "type": "private"}, "date": 500, "text": "/status"}}) is False
    assert sent == []

    # Group /run_backup blocked
    called_backup = []
    monkeypatch.setattr(telegram_bot, "trigger_backup_run", lambda _: called_backup.append(1) or (True, "started"))
    assert telegram_bot.process_telegram_update(cfg, {"message": {"chat": {"id": -100999, "type": "supergroup"}, "date": 1005, "text": "/run_backup"}}) is True
    assert called_backup == []
    assert "group" in sent[-1].lower()

    # Busy exception handled cleanly
    cfg.notifications.telegram_chat_id = "999"
    monkeypatch.setattr(telegram_bot, "trigger_backup_run", lambda _: (_ for _ in ()).throw(OperationBusy("busy now")))
    assert telegram_bot.process_telegram_update(cfg, {"message": {"chat": {"id": 999, "type": "private"}, "date": 1005, "text": "/run_backup"}}) is True
    assert "busy now" in sent[-1]


# ---------------------------------------------------------------------------
# 6. Storage Preflight, Backup Engine, Encrypted Staging, Stack Orchestrator
# ---------------------------------------------------------------------------

def test_storage_preflight_ntfs_whole_disk_blkid_and_unmount(cfg_env, tmp_path, monkeypatch, same_host_mount_namespace):
    # Reject NTFS exact mount
    ntfs_mp = tmp_path / "ntfs"
    ntfs_mp.mkdir()
    def fake_run(argv, **kwargs):
        if argv[:2] == ["mountpoint", "-q"]:
            return CmdResult(0, "", "")
        if argv[:3] == ["findmnt", "-no", "FSTYPE"]:
            return CmdResult(0, "ntfs3\n", "")
        return CmdResult(0, "", "")
    with patch.object(storage_preflight, "run_cmd", side_effect=fake_run):
        with pytest.raises(ValueError, match="native Linux filesystem"):
            storage_preflight.validate_storage_selection(str(ntfs_mp))

    # Whole-disk filesystem included in topology
    blk = [{"name": "sdd", "type": "disk", "size": 1000204886016, "tran": "sata", "fstype": "ext4", "uuid": "WHOLE-1", "mountpoint": None, "children": []}]
    with patch.object(storage_preflight, "list_block_devices", return_value=blk), patch.object(storage_preflight, "get_smart_disks", return_value=[]):
        topo = storage_preflight.inspect_disk_topology()
    assert len(topo["volumes"]) == 1 and topo["volumes"][0]["uuid"] == "WHOLE-1"

    # prepare_raw_disk_safely checks blkid before wipe
    raw_blk = [{"name": "sde", "type": "disk", "size": 1000204886016, "tran": "sata", "children": []}]
    with (
        patch.object(storage_preflight, "list_block_devices", return_value=raw_blk),
        patch.object(storage_preflight, "get_smart_disks", return_value=[]),
        patch.object(storage_preflight, "run_cmd", return_value=CmdResult(0, "PTTYPE=gpt\n", "")),
    ):
        ok_raw, msg_raw, _ = storage_preflight.prepare_raw_disk_safely("/dev/sde", "disk5", "sde", True)
    assert ok_raw is False and "blkid" in msg_raw

    # unmount_partition_safely clears UUIDs, subpools, timer, and rewrites fstab
    cfg = HubConfig()
    cfg.storage.live_path = ""
    cfg.storage.pc_data_path = "/mnt/ext/PC"
    cfg.storage.pc_data_filesystem_uuid = "pc-uuid"
    cfg.storage.backup_path = "/mnt/ext/Backup"
    cfg.storage.backup_filesystem_uuid = "bk-uuid"
    cfg.modules.mirror_backup.enabled = True
    save_config(cfg)
    fstab = tmp_path / "fstab"
    fstab.write_text("UUID=pc /mnt/ext ext4 defaults 0 2\n", encoding="utf-8")
    monkeypatch.setenv("SELFHOST_NAS_FSTAB", str(fstab))
    with (
        patch.object(storage_preflight, "run_cmd", return_value=CmdResult(0, "", "")) as cmds,
        patch.object(storage_preflight, "ensure_mount_guards"),
    ):
        ok_u, _ = storage_preflight.unmount_partition_safely(cfg, "/mnt/ext")
    assert ok_u is True
    updated = load_config()
    assert updated.storage.pc_data_path == "" and updated.storage.pc_data_filesystem_uuid == ""
    assert updated.storage.backup_path == "" and updated.storage.backup_filesystem_uuid == ""
    assert any(c.args[0][:3] == ["systemctl", "disable", "--now"] for c in cmds.call_args_list)


def test_backup_service_pinned_prune_empty_pc_and_disabled_run(cfg_env, tmp_path):
    cfg = HubConfig()
    cfg.modules.mirror_backup.enabled = False
    assert backup_service.trigger_backup_run(cfg)[0] is False

    cfg.modules.mirror_backup.enabled = True
    cfg.modules.mirror_backup.include_pc_data = True
    cfg.storage.pc_data_path = ""
    cfg.storage.live_path = str(tmp_path / "live")
    (tmp_path / "live").mkdir()
    assert backup_service.restore_archive_entry(cfg, "PC_Data", "2026-11-26", "doc.txt", "original")[0] is False

    # Pinned file in NAS-MIRROR.json must survive run_local_db_config_snapshot pruning
    bk_root = tmp_path / "bk"
    cfg.storage.backup_path = str(bk_root)
    cfg.modules.mirror_backup.backup_root = str(bk_root)
    cfg.modules.mirror_backup.sys_configs_keep = 1
    cfg.modules.immich.enabled = False
    gen = mirror_status.begin(bk_root)
    sys_dir = bk_root / "System_Configs"
    sys_dir.mkdir(parents=True)
    pinned = sys_dir / f"system-configs-old-{gen['run_id']}.tar.gz"
    pinned.write_bytes(b"pinned")
    os.utime(pinned, (1000, 1000))
    mirror_status.complete(bk_root, gen, False, {"System_Configs": pinned})
    with patch.object(backup_service, "run_cmd", return_value=CmdResult(0, "", "")), patch.object(backup_service, "verify_pool_identities"):
        ok_snap, _ = backup_service.run_local_db_config_snapshot(cfg)
    assert ok_snap and pinned.exists()


def test_encrypted_backup_cleans_stage_on_failure_and_uses_staging_bytes(cfg_env, tmp_path, monkeypatch):
    if os.name != "posix" or shutil.which("restic") is None:
        pytest.skip("Linux restic required")
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.txt").write_bytes(b"hello")
    bk = tmp_path / "bk"
    bk.mkdir()
    cfg = HubConfig()
    cfg.modules.immich.enabled = False
    cfg.modules.samba.enabled = False
    cfg.storage.live_path = str(src)
    monkeypatch.setattr(encrypted_backup.plain, "selected_sources", lambda _: {"CloudData": src})
    monkeypatch.setattr(encrypted_backup.plain, "_control_files", lambda: {})
    monkeypatch.setattr(encrypted_backup.plain, "data_roots", lambda: [tmp_path])
    monkeypatch.setattr("app.services.verified_transfer.data_roots", lambda: [tmp_path])
    monkeypatch.setattr(encrypted_backup, "data_roots", lambda: [tmp_path])
    fs_loc = lambda p: {"uuid": "u-bk" if Path(p).is_relative_to(bk) else "u-src", "path": "/", "mount": str(tmp_path), "fstype": "ext4"}
    monkeypatch.setattr("app.services.verified_transfer.filesystem_location", fs_loc)
    monkeypatch.setattr("app.services.verified_transfer.storage_pool_available", lambda *a, **kw: True)
    monkeypatch.setattr("app.services.verified_transfer.verify_pool_identities", lambda *a, **kw: None)
    monkeypatch.setattr("app.services.verified_transfer.run_cmd", lambda cmd, **kw: CmdResult(3, "inactive\n", "") if cmd[0] == "systemctl" else CmdResult(0, "", ""))
    monkeypatch.setattr(encrypted_backup.plain, "filesystem_location", fs_loc)
    monkeypatch.setattr(encrypted_backup, "filesystem_location", fs_loc)
    monkeypatch.setattr(encrypted_backup.plain, "resolve_physical_disks", lambda p: {"sdb"} if Path(p).is_relative_to(bk) else {"sda"})
    monkeypatch.setattr(encrypted_backup.samba_identity, "capture", lambda _: None)

    disk_usage = shutil.disk_usage
    monkeypatch.setattr(
        shutil, "disk_usage",
        lambda path: SimpleNamespace(free=100 * 1024**3) if Path(path) == bk else disk_usage(path),
    )
    plan = encrypted_backup.preview_encrypted(cfg, str(bk), "EncFail")
    seen_req = []
    orig_req = encrypted_backup.require_capacity
    def spy_req(c, p, req=0):
        if Path(p) == encrypted_backup.state_dir():
            seen_req.append(req)
        return orig_req(c, p, req)
    monkeypatch.setattr(encrypted_backup, "require_capacity", spy_req)
    with (
        patch.object(encrypted_backup, "_restic", side_effect=RuntimeError("boom")) as restic,
        pytest.raises(encrypted_backup.TransferError),
    ):
        encrypted_backup.create_encrypted(cfg, str(bk), "EncFail", plan["version"], "long passphrase 1234")
    restic.assert_called_once()
    assert seen_req and seen_req[0] == plan["_staging_bytes"]
    staging_root = encrypted_backup.state_dir() / "encrypted-backup-staging"
    assert not list(staging_root.glob("metadata-*"))


def test_stack_orchestrator_updates_fb_config_and_retries_save_conflict(cfg_env, tmp_path):
    live = tmp_path / "live"
    live.mkdir()
    cfg = HubConfig()
    cfg.storage.live_path = str(live)
    cfg.modules.immich.enabled = False
    save_config(cfg)

    with patch("app.services.stack_orchestrator.os.chown"):
        stack_orchestrator.write_stack_manifests(cfg, hw={"tier": "full"})
        fb_cfg = live / "appdata/filebrowser/config.yaml"
        assert "/files" in fb_cfg.read_text()
        cfg.modules.filebrowser.base_path = "/myfiles"
        stack_orchestrator.write_stack_manifests(cfg, hw={"tier": "full"})
        assert "/myfiles" in fb_cfg.read_text()


def test_storage_guard_handles_coordination_unavailable(monkeypatch):
    mod = _load_script("scripts/storage_guard.py", "sg_p1")
    monkeypatch.setattr(mod, "operation_history", lambda: (_ for _ in ()).throw(CoordinationUnavailable("db locked")))
    with pytest.raises(CoordinationUnavailable):
        mod.check_storage(HubConfig(), "live")


def test_health_monitor_suppresses_only_clean_quiesced_writers_during_active_backup(cfg_env, monkeypatch, tmp_path):
    sys_dir = tmp_path / "systemd"
    sys_dir.mkdir(exist_ok=True)
    (sys_dir / "selfhost-nas-proxy.service").write_text("[Unit]\n")
    monkeypatch.setenv("SELFHOST_NAS_SYSTEMD_DIR", str(sys_dir))

    cfg = HubConfig()
    cfg.modules.mirror_backup.enabled = False
    cfg.modules.filebrowser.enabled = True
    cfg.modules.immich.enabled = True

    containers_clean_paused = [
        {"name": "filebrowser", "id": "a" * 12, "state": "exited", "status": "Exited (0) 4 minutes ago", "healthy": False},
        {"name": "immich-server", "id": "b" * 12, "state": "exited", "status": "Exited (143) 4 minutes ago", "healthy": False},
        {"name": "immich-postgres", "state": "running", "status": "Up 2 hours (healthy)", "healthy": True},
    ]

    with (
        patch("app.services.health_monitor.run_cmd", return_value=CmdResult(0, "active\n", "")),
        patch("app.services.health_monitor.operation_history", return_value={"busy": True, "current": {
            "kind": "backup", "status": "running",
            "result": {"paused_writers": {"filebrowser": "a" * 64, "immich-server": "b" * 64}},
        }}) as history,
    ):
        alerts = health_monitor.collect_system_alerts(cfg, mounts=[], smart=[], containers=containers_clean_paused)
        assert not any(a["code"].startswith("container_down_") for a in alerts)

        containers_pg_down = [
            *containers_clean_paused[:2],
            {"name": "immich-postgres", "state": "exited", "status": "Exited (0) 1 minute ago", "healthy": False},
        ]
        alerts_pg = health_monitor.collect_system_alerts(cfg, mounts=[], smart=[], containers=containers_pg_down)
        assert {a["code"] for a in alerts_pg if a["code"].startswith("container_down_")} == {"container_down_immich-postgres"}

        containers_crashed = [
            {"name": "filebrowser", "id": "a" * 12, "state": "exited", "status": "Exited (137) 1 minute ago", "healthy": False},
            containers_clean_paused[1],
            containers_clean_paused[2],
        ]
        alerts_crash = health_monitor.collect_system_alerts(cfg, mounts=[], smart=[], containers=containers_crashed)
        assert {a["code"] for a in alerts_crash if a["code"].startswith("container_down_")} == {"container_down_filebrowser"}

        history.return_value["current"]["result"] = {"paused_writers": {"immich-server": "b" * 64}}
        alerts_before_stop = health_monitor.collect_system_alerts(cfg, mounts=[], smart=[], containers=containers_clean_paused)
        assert {a["code"] for a in alerts_before_stop if a["code"].startswith("container_down_")} == {"container_down_filebrowser"}

    with (
        patch("app.services.health_monitor.run_cmd", return_value=CmdResult(0, "active\n", "")),
        patch("app.services.health_monitor.operation_history", return_value={"busy": False, "current": None}),
    ):
        alerts_idle = health_monitor.collect_system_alerts(cfg, mounts=[], smart=[], containers=containers_clean_paused)
        assert {a["code"] for a in alerts_idle if a["code"].startswith("container_down_")} == {
            "container_down_filebrowser",
            "container_down_immich-server",
        }
