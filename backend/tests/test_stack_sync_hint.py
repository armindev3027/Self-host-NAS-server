"""App settings changed by an upgrade are surfaced, never applied silently."""
from unittest.mock import patch

from app.config import HubConfig
from app.services import docker_service, health_monitor, stack_orchestrator
from app.services.runner import CmdResult


def _managed_cfg(tmp_path):
    cfg = HubConfig()
    cfg.storage.live_path = str(tmp_path / "pool")
    cfg.modules.immich.managed_by_hub = True
    cfg.modules.filebrowser.managed_by_hub = True
    return cfg


def test_stacks_needing_sync_compares_deployed_compose_with_this_release(tmp_path, monkeypatch):
    monkeypatch.setenv("SELFHOST_NAS_STACKS_DIR", str(tmp_path / "stacks"))
    monkeypatch.setattr(stack_orchestrator, "hardware_tier", lambda: "balanced")
    running = {"want": "redis abc\nimmich-server def\n", "have": "redis abc\nimmich-server def\n"}
    def docker(argv, **kwargs):
        if argv[:2] == ["docker", "compose"]:
            return CmdResult(0, running["want"], "")
        return CmdResult(0, running["have"], "")
    monkeypatch.setattr(stack_orchestrator, "run_cmd", docker)
    cfg = _managed_cfg(tmp_path)
    assert stack_orchestrator.stacks_needing_sync(cfg) == []  # nothing deployed yet

    for key, text in (("immich", stack_orchestrator.render_immich_compose(cfg, {"tier": "balanced"})),
                      ("filebrowser", stack_orchestrator.render_filebrowser_compose(cfg))):
        (tmp_path / "stacks" / key).mkdir(parents=True)
        (tmp_path / "stacks" / key / "docker-compose.yml").write_text(text, encoding="utf-8")
    assert stack_orchestrator.stacks_needing_sync(cfg) == []

    old = (tmp_path / "stacks/immich/docker-compose.yml")
    old.write_text(old.read_text().replace('"0.0.0.0:2283:2283"', '"2283:2283"'), encoding="utf-8")
    assert stack_orchestrator.stacks_needing_sync(cfg) == ["immich"]

    old.write_text(stack_orchestrator.render_immich_compose(cfg, {"tier": "balanced"}), encoding="utf-8")
    assert stack_orchestrator.stacks_needing_sync(cfg) == []
    # File already rewritten, but a failed sync left an old container running.
    running["have"] = "redis OLD\nimmich-server def\n"
    assert set(stack_orchestrator.stacks_needing_sync(cfg)) == {"immich", "filebrowser"}
    running["have"] = "redis abc\n"  # a service whose container is missing also needs a sync
    assert "immich" in stack_orchestrator.stacks_needing_sync(cfg)
    running["have"] = "redis abc\nimmich-server def\n"

    cfg.modules.immich.managed_by_hub = False  # adopted/external stacks are the owner's
    assert stack_orchestrator.stacks_needing_sync(cfg) == []


def test_stale_stack_shows_a_bilingual_services_alert(tmp_path, monkeypatch):
    cfg = _managed_cfg(tmp_path)
    monkeypatch.setattr(stack_orchestrator, "stacks_needing_sync", lambda _cfg: ["immich"])
    with patch.object(health_monitor, "run_cmd", return_value=CmdResult(0, "active", "")), \
         patch.object(health_monitor, "configured_capacity", return_value=[]):
        alerts = health_monitor.collect_system_alerts(cfg, [], [], [])
    alert = next(a for a in alerts if a["code"] == "stack_sync_available")
    assert alert["page"] == "services" and "Immich" in alert["title_en"]
    assert "همگام‌سازی و استقرار استک‌ها" in alert["detail_fa"]

    def broken(_cfg):
        raise OSError("stacks unreadable")
    monkeypatch.setattr(stack_orchestrator, "stacks_needing_sync", broken)
    with patch.object(health_monitor, "run_cmd", return_value=CmdResult(0, "active", "")), \
         patch.object(health_monitor, "configured_capacity", return_value=[]):
        assert not any(a["code"] == "stack_sync_available" for a in health_monitor.collect_system_alerts(cfg, [], [], []))


def test_stopped_legacy_proxy_is_hidden_once_the_native_proxy_exists(cfg_env, monkeypatch):
    rows = ('{"Names":"selfhost-nas-caddy","ID":"1","Image":"caddy","State":"exited","Status":"Exited (0) 13 days ago"}\n'
            '{"Names":"filebrowser","ID":"2","Image":"fb","State":"running","Status":"Up 3 minutes (healthy)"}\n')
    monkeypatch.setattr(docker_service, "run_cmd", lambda argv, **kw: CmdResult(0, rows if argv[1] == "ps" else "", ""))
    monkeypatch.setattr(docker_service, "uses_native_proxy", lambda: True)
    assert [c["name"] for c in docker_service.list_containers(HubConfig())] == ["filebrowser"]
    monkeypatch.setattr(docker_service, "uses_native_proxy", lambda: False)
    assert "selfhost-nas-caddy" in [c["name"] for c in docker_service.list_containers(HubConfig())]
