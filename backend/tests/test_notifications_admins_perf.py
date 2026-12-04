"""Tests for multi-admin management, notification center, fast overview, and two-way Telegram bot."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.config import HubConfig, NotificationsConfig, load_config, save_config
from app.services.notification_center import add_notification, reconcile_health_transitions
from app.services.telegram_bot import handle_bot_command, process_telegram_update

from .conftest import CSRF_HEADERS


def _setup_owner(client: TestClient, username: str = "armin", password: str = "secret123456789") -> None:
    res = client.post(
        "/api/auth/setup",
        headers=CSRF_HEADERS,
        json={"username": username, "password": password},
    )
    assert res.status_code == 200, res.text


def test_multi_admin_lifecycle_and_guardrails(client: TestClient) -> None:
    _setup_owner(client, "armin", "secret123456789")

    st = client.get("/api/auth/state").json()
    assert st["authenticated"] is True
    assert st["username"] == "armin"
    assert st["role"] == "owner"
    assert st["admins_count"] == 1

    # Add second admin
    res = client.post(
        "/api/auth/admins",
        headers=CSRF_HEADERS,
        json={"username": "aida", "password": "aida_password"},
    )
    assert res.status_code == 200, res.text

    admins_res = client.get("/api/auth/admins").json()
    assert admins_res["current_user"] == "armin"
    names = [a["username"] for a in admins_res["admins"]]
    assert names == ["armin", "aida"]

    # Cannot delete own session account or owner
    del_self = client.delete("/api/auth/admins/armin", headers=CSRF_HEADERS)
    assert del_self.status_code == 400

    # Login as second admin and verify auth state switches cleanly
    client.post("/api/auth/logout", headers=CSRF_HEADERS)
    login2 = client.post(
        "/api/auth/login",
        headers=CSRF_HEADERS,
        json={"username": "aida", "password": "aida_password"},
    )
    assert login2.status_code == 200
    st2 = client.get("/api/auth/state").json()
    assert st2["username"] == "aida"
    assert st2["role"] == "admin"

    # Cannot delete owner even when signed in as another admin
    del_owner = client.delete("/api/auth/admins/armin", headers=CSRF_HEADERS)
    assert del_owner.status_code == 400

    # Switch back to owner and remove secondary admin
    client.post("/api/auth/login", headers=CSRF_HEADERS, json={"username": "armin", "password": "secret123456789"})
    del_ok = client.delete("/api/auth/admins/aida", headers=CSRF_HEADERS)
    assert del_ok.status_code == 200
    assert len(client.get("/api/auth/admins").json()["admins"]) == 1


def test_secondary_admin_cannot_reset_owner_password_and_session_invalidates(client: TestClient) -> None:
    _setup_owner(client, "armin", "secret123456789")
    client.post(
        "/api/auth/admins",
        headers=CSRF_HEADERS,
        json={"username": "aida", "password": "aida_password"},
    )
    old_owner_token = client.cookies.get("shnas_session") or ""
    assert old_owner_token

    client.post("/api/auth/logout", headers=CSRF_HEADERS)
    client.post("/api/auth/login", headers=CSRF_HEADERS, json={"username": "aida", "password": "aida_password"})

    # Secondary admin cannot reset owner password
    r_forbid = client.put(
        "/api/auth/admins/armin/password",
        headers=CSRF_HEADERS,
        json={"new_password": "hacked123456789"},
    )
    assert r_forbid.status_code == 403

    # Owner switches back, changes password -> old token invalidated, new token active
    client.cookies.clear()
    relogin = client.post("/api/auth/login", headers=CSRF_HEADERS, json={"username": "armin", "password": "secret123456789"})
    assert relogin.status_code == 200
    old_owner_token = client.cookies.get("shnas_session") or ""
    r_chg = client.post(
        "/api/auth/password",
        headers=CSRF_HEADERS,
        json={"current_password": "secret123456789", "new_password": "new_strong_password"},
    )
    assert r_chg.status_code == 200
    assert client.get("/api/auth/state").json()["authenticated"] is True

    client.cookies.clear()
    client.cookies.set("shnas_session", old_owner_token)
    assert client.get("/api/auth/state").json()["authenticated"] is False


def test_notification_center_filters_mark_read_and_transitions(client: TestClient) -> None:
    _setup_owner(client)
    cfg = HubConfig()

    n1 = add_notification(
        cfg,
        category="backups",
        severity="error",
        code="bk_err",
        title_en="Backup failed",
        title_fa="بکاپ ناموفق",
        detail_en="Disk missing",
        detail_fa="دیسک متصل نیست",
    )
    add_notification(
        cfg,
        category="security",
        severity="info",
        code="login_ok",
        title_en="Admin signed in",
        title_fa="ورود ادمین",
    )

    feed = client.get("/api/notifications").json()
    assert feed["unread_count"] == 2
    assert feed["unread_by_category"]["backups"] == 1
    assert feed["unread_by_category"]["security"] == 1

    only_bk = client.get("/api/notifications?category=backups").json()
    assert len(only_bk["items"]) == 1
    assert only_bk["items"][0]["id"] == n1["id"]

    # Mark one item read
    mr = client.post("/api/notifications/read", headers=CSRF_HEADERS, json={"ids": [n1["id"]]}).json()
    assert mr["unread_count"] == 1

    # Health transition emits error then resolved when alert clears
    reconcile_health_transitions(cfg, [], dispatch_external=False)
    emitted_warn = reconcile_health_transitions(
        cfg,
        [{
            "code": "temp_warn_sda",
            "severity": "warn",
            "page": "storage",
            "title_en": "Drive hot",
            "title_fa": "دمای هارد بالاست",
            "detail_en": "55C",
            "detail_fa": "۵۵ درجه",
        }],
        dispatch_external=False,
    )
    assert len(emitted_warn) == 1
    assert emitted_warn[0]["category"] == "storage"
    assert emitted_warn[0]["severity"] == "warn"

    emitted_res = reconcile_health_transitions(cfg, [], dispatch_external=False)
    assert len(emitted_res) == 1
    assert emitted_res[0]["severity"] == "resolved"

    # Clear security notifications only
    cleared = client.delete("/api/notifications?category=security", headers=CSRF_HEADERS).json()
    assert cleared["ok"] is True
    assert len(client.get("/api/notifications?category=security").json()["items"]) == 0


def test_overview_uses_non_blocking_dir_stats(client: TestClient, tmp_path: Path, monkeypatch) -> None:
    _setup_owner(client)
    live = tmp_path / "live"
    bk = tmp_path / "backup"
    (live / "CloudData").mkdir(parents=True)
    bk.mkdir(parents=True)

    cfg = load_config()
    cfg.storage.live_path = str(live)
    cfg.storage.backup_path = str(bk)
    cfg.modules.immich.enabled = False
    save_config(cfg)

    called_scan = []

    from app.services import backup_service

    orig_scan = backup_service._scan_dir_now

    def spy_scan(path: str):
        called_scan.append(path)
        return orig_scan(path)

    monkeypatch.setattr(backup_service, "_scan_dir_now", spy_scan)

    res = client.get("/api/system/overview")
    assert res.status_code == 200, res.text
    data = res.json()
    assert "unread_notifications" in data
    # Overview skipped blocking recursive tree walk during upload contention
    assert called_scan == []


def test_telegram_bot_chat_allowlist_and_commands(monkeypatch) -> None:
    cfg = HubConfig(
        notifications=NotificationsConfig(
            telegram_bot_token="123:ABC",
            telegram_chat_id="999888",
            telegram_bot_enabled=True,
        )
    )
    cfg.app.language = "fa"

    help_reply = handle_bot_command(cfg, "/help")
    assert "/status" in help_reply
    assert "/smart" in help_reply

    sent_messages: list[tuple[str, str]] = []

    def fake_send(token: str, chat_id: str, text: str, proxy_url: str = "", parse_mode=None):
        sent_messages.append((chat_id, text))
        return True, "ok"

    monkeypatch.setattr("app.services.telegram_bot.send_telegram_text", fake_send)

    # Unauthorized chat_id MUST be dropped silently
    unauthorized = process_telegram_update(cfg, {"message": {"chat": {"id": 111222}, "text": "/status"}})
    assert unauthorized is False
    assert sent_messages == []

    # Authorized chat_id gets response
    authorized = process_telegram_update(cfg, {"message": {"chat": {"id": 999888}, "text": "/help@MyBot"}})
    assert authorized is True
    assert len(sent_messages) == 1
    assert sent_messages[0][0] == "999888"
    assert "/run_backup" in sent_messages[0][1]


def test_guardian_health_step_defers_during_host_boot_and_container_startup(monkeypatch) -> None:
    from app.services import telegram_bot
    from app.services.runner import CmdResult

    cfg = HubConfig()
    cfg.app.wizard_completed = True
    cfg.modules.filebrowser.enabled = True
    cfg.modules.immich.enabled = False

    reconciled: list[list[dict]] = []
    monkeypatch.setattr(telegram_bot, "uses_native_proxy", lambda: True)
    monkeypatch.setattr(telegram_bot, "_collect_mounts", lambda _cfg: [])
    monkeypatch.setattr(telegram_bot, "get_smart_disks", lambda: [])
    monkeypatch.setattr(
        telegram_bot,
        "collect_system_alerts",
        lambda _cfg, _m, _s, containers: [] if all(c.get("healthy") for c in containers) and containers else [{"code": "container_down_filebrowser"}],
    )
    monkeypatch.setattr(
        telegram_bot,
        "reconcile_health_transitions",
        lambda _cfg, alerts, dispatch_external=True: reconciled.append(alerts) or [],
    )

    # 1. Early host boot (uptime < 180s): skip check without inspecting Docker or emitting alerts
    docker_called = []
    monkeypatch.setattr(telegram_bot, "_read_host_uptime_seconds", lambda: 55.0)
    monkeypatch.setattr(telegram_bot, "list_containers", lambda _cfg: docker_called.append(True) or [])
    completed, delay = telegram_bot._run_guardian_health_step(cfg, initial=True)
    assert completed is False
    assert 1.0 <= delay <= telegram_bot._BOOT_STARTING_RETRY_SECONDS
    assert docker_called == []
    assert reconciled == []

    # 2. Past 180s grace, but docker.service is still activating: defer retry
    monkeypatch.setattr(telegram_bot, "_read_host_uptime_seconds", lambda: 190.0)
    monkeypatch.setattr(telegram_bot, "list_containers", lambda _cfg: [])
    monkeypatch.setattr(telegram_bot, "run_cmd", lambda args, timeout=4: CmdResult(3, "activating\n", ""))
    completed, delay = telegram_bot._run_guardian_health_step(cfg, initial=True)
    assert completed is False
    assert delay == telegram_bot._BOOT_STARTING_RETRY_SECONDS
    assert reconciled == []

    # 3. Past 180s grace and container is still in (health: starting) within 300s cap: defer retry
    monkeypatch.setattr(
        telegram_bot,
        "list_containers",
        lambda _cfg: [{"name": "filebrowser", "state": "running", "status": "Up 8 seconds (health: starting)", "healthy": False}],
    )
    completed, delay = telegram_bot._run_guardian_health_step(cfg, initial=True)
    assert completed is False
    assert delay == telegram_bot._BOOT_STARTING_RETRY_SECONDS
    assert reconciled == []

    # 4. Once healthy after boot, initial sweep reconciles cleanly with zero alerts
    monkeypatch.setattr(
        telegram_bot,
        "list_containers",
        lambda _cfg: [{"name": "filebrowser", "state": "running", "status": "Up 40 seconds (healthy)", "healthy": True}],
    )
    completed, delay = telegram_bot._run_guardian_health_step(cfg, initial=True)
    assert completed is True
    assert delay == telegram_bot._HEALTH_CHECK_INTERVAL_SECONDS
    assert reconciled == [[]]


def test_guardian_health_step_reports_real_failures_when_docker_inactive_or_past_cap(monkeypatch) -> None:
    from app.services import telegram_bot
    from app.services.runner import CmdResult

    cfg = HubConfig()
    cfg.app.wizard_completed = True
    cfg.modules.filebrowser.enabled = True
    cfg.modules.immich.enabled = False

    reconciled: list[list[dict]] = []
    monkeypatch.setattr(telegram_bot, "uses_native_proxy", lambda: True)
    monkeypatch.setattr(telegram_bot, "_collect_mounts", lambda _cfg: [])
    monkeypatch.setattr(telegram_bot, "get_smart_disks", lambda: [])
    monkeypatch.setattr(
        telegram_bot,
        "collect_system_alerts",
        lambda _cfg, _m, _s, containers: [{"code": "container_down_filebrowser"}],
    )
    monkeypatch.setattr(
        telegram_bot,
        "reconcile_health_transitions",
        lambda _cfg, alerts, dispatch_external=True: reconciled.append(alerts) or [],
    )

    # 1. Past 180s grace and docker.service is genuinely inactive: must report immediately
    monkeypatch.setattr(telegram_bot, "_read_host_uptime_seconds", lambda: 190.0)
    monkeypatch.setattr(telegram_bot, "list_containers", lambda _cfg: [])
    monkeypatch.setattr(telegram_bot, "run_cmd", lambda args, timeout=4: CmdResult(3, "inactive\n", ""))
    completed, delay = telegram_bot._run_guardian_health_step(cfg, initial=True)
    assert completed is True
    assert delay == telegram_bot._HEALTH_CHECK_INTERVAL_SECONDS
    assert reconciled == [[{"code": "container_down_filebrowser"}]]

    # 2. Past 300s hard settling cap, even a stuck (health: starting) container is reported
    reconciled.clear()
    monkeypatch.setattr(telegram_bot, "_read_host_uptime_seconds", lambda: 305.0)
    monkeypatch.setattr(
        telegram_bot,
        "list_containers",
        lambda _cfg: [{"name": "filebrowser", "state": "running", "status": "Up 5 minutes (health: starting)", "healthy": False}],
    )
    completed, delay = telegram_bot._run_guardian_health_step(cfg, initial=True)
    assert completed is True
    assert delay == telegram_bot._HEALTH_CHECK_INTERVAL_SECONDS
    assert reconciled == [[{"code": "container_down_filebrowser"}]]

    # 3. On an already-running host (e.g. daemon restart after upgrade), runs immediately
    reconciled.clear()
    monkeypatch.setattr(telegram_bot, "_read_host_uptime_seconds", lambda: 86400.0)
    monkeypatch.setattr(telegram_bot, "list_containers", lambda _cfg: [])
    completed, delay = telegram_bot._run_guardian_health_step(cfg, initial=True)
    assert completed is True
    assert reconciled == [[{"code": "container_down_filebrowser"}]]

