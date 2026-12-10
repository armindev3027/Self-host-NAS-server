import importlib.util
import json
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

from app.config import HubConfig
from app.services import stack_generator
from app.services.runner import CmdResult


def module():
    spec = importlib.util.spec_from_file_location("proxy_migration", Path(__file__).resolve().parents[2] / "scripts/proxy_migration.py")
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


def legacy():
    return {"Id": "a" * 64, "Config": {"Labels": {"com.docker.compose.project": "selfhost-nas-proxy", "com.docker.compose.service": "caddy"}},
            "State": {"Running": True}, "HostConfig": {"RestartPolicy": {"Name": "unless-stopped", "MaximumRetryCount": 0}},
            "Mounts": [{"Type": "bind", "Source": "/etc/selfhost-nas/Caddyfile", "Destination": "/etc/caddy/Caddyfile", "RW": False},
                       {"Type": "bind", "Source": "/opt/selfhost-nas/frontend/dist", "Destination": "/srv/hub", "RW": False}]}


def test_unowned_proxy_or_redirected_mount_is_never_adopted():
    manager = module()
    row = legacy()
    row["Config"]["Labels"] = {}
    with pytest.raises(ValueError, match="not owned"):
        manager.validate_legacy(row)
    row = legacy()
    row["Mounts"][1]["Source"] = "/home/personal-data"
    with pytest.raises(ValueError, match="mount ownership"):
        manager.validate_legacy(row)


def test_durable_intent_precedes_legacy_stop_and_rollback_restores_policy(tmp_path, monkeypatch):
    manager = module()
    monkeypatch.setattr(manager, "UNIT", tmp_path / "unit")
    monkeypatch.setattr(manager, "DATA", tmp_path / "owned-state")
    state = tmp_path / "state.json"
    row = legacy()
    manager.write_state(state, {"legacy": manager.validate_legacy(row), "native_preexisting": False, "handoff_started": False})
    calls = []
    def command(args, **kwargs):
        if args[:2] == ["docker", "inspect"]:
            return subprocess.CompletedProcess(args, 0, json.dumps([row]), "")
        assert json.loads(state.read_text())["handoff_started"]
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, "", "")
    monkeypatch.setattr(manager, "run", command)
    manager.handoff(state)
    assert calls[0][:3] == ["docker", "update", "--restart=no"]
    assert calls[1][:2] == ["docker", "stop"]
    assert len([args for args in calls if args[:2] == ["docker", "cp"]]) == 2
    manager.rollback(state)
    assert ["docker", "update", "--restart=unless-stopped", row["Id"]] in calls
    assert calls[-1] == ["docker", "start", row["Id"]]
    assert all(args[1] not in ("rm", "volume") for args in calls if args[0] == "docker")


def test_unowned_native_state_blocks_before_any_legacy_mutation(tmp_path, monkeypatch):
    manager = module()
    data = tmp_path / "state"
    data.mkdir()
    (data / "existing-cert.key").write_text("synthetic private key")
    monkeypatch.setattr(manager, "DATA", data)
    state = tmp_path / "snapshot.json"
    manager.write_state(state, {"legacy": None, "native_preexisting": False, "handoff_started": False})
    with patch.object(manager, "run") as command:
        with pytest.raises(ValueError, match="unowned data"):
            manager.handoff(state)
    command.assert_not_called()
    assert not json.loads(state.read_text())["handoff_started"]


def test_native_proxy_reload_does_not_need_docker(cfg_env):
    original = Path.is_file
    def is_file(path):
        return str(path) == "/opt/selfhost-nas/bin/caddy" or original(path)
    with patch.object(Path, "is_file", is_file), patch.object(stack_generator, "run_cmd", return_value=CmdResult(0, "", "")) as command:
        assert stack_generator.write_and_reload_caddy(HubConfig())[0]
    assert command.call_args.args[0] == ["/opt/selfhost-nas/bin/caddy", "reload", "--address", "unix//run/selfhost-nas-proxy/admin.sock", "--config", "-", "--adapter", "caddyfile"]
    assert "reverse_proxy 127.0.0.1:8090" in command.call_args.kwargs["input_text"]


def test_unowned_listener_blocks_snapshot_before_handoff(tmp_path, monkeypatch):
    manager = module()
    monkeypatch.setattr(manager, "UNIT", tmp_path / "missing-unit")
    monkeypatch.setattr(manager, "run", lambda args: subprocess.CompletedProcess(args, 0, "", ""))
    with patch.object(manager.socket, "socket") as socket:
        socket.return_value.__enter__.return_value.bind.side_effect = OSError("already in use")
        with pytest.raises(ValueError, match="unowned listener"):
            manager.snapshot(tmp_path / "state.json")
    assert not (tmp_path / "state.json").exists()


def test_proxy_port_fix_preserves_custom_rules_and_rolls_back(tmp_path, monkeypatch):
    manager = module()
    unit, config = tmp_path / "unit", tmp_path / "Caddyfile"
    unit.write_text("Self-Host NAS management proxy")
    original = b":80 {\n reverse_proxy 127.0.0.1:8090 {\n  header_up Host {host}\n  header_up X-Custom kept\n }\n}\n"
    config.write_bytes(original)
    monkeypatch.setattr(manager, "UNIT", unit)
    monkeypatch.setattr(manager, "CADDYFILE", config)
    monkeypatch.setattr(manager, "run", lambda args: subprocess.CompletedProcess(args, 0, "", ""))
    state = tmp_path / "state.json"
    manager.snapshot(state)
    manager.handoff(state)
    assert b"Host {hostport}" in config.read_bytes() and b"X-Custom kept" in config.read_bytes()
    manager.rollback(state)
    assert config.read_bytes() == original
    manager.handoff(state)
    config.write_bytes(b"external edit")
    with pytest.raises(ValueError, match="will not overwrite"):
        manager.rollback(state)
    assert config.read_bytes() == b"external edit"


@pytest.mark.parametrize('original', [':80 {\n respond ok\n}\n', '# custom header\n{\n debug\n}\n:80 {\n respond ok\n}\n', '{\n admin localhost:2019\n}\n:80 {\n respond ok\n}\n'])
def test_private_admin_migration_preserves_custom_rules(original):
    manager=module()
    result=manager.secure_admin(original)
    assert 'admin '+manager.ADMIN in result
    assert result.count('admin '+manager.ADMIN)==1
    assert 'respond ok' in result
    if 'debug' in original: assert 'debug' in result
    assert manager.secure_admin(result)==result


@pytest.mark.parametrize('original',['{\n admin off\n}\n:80 {}\n','{\n admin 0.0.0.0:2019\n}\n:80 {}\n','{ debug }\n:80 {}\n'])
def test_unknown_admin_policy_is_refused_without_rewrite(original):
    with pytest.raises(ValueError,match='review'):
        module().secure_admin(original)


def _retire_run(manager, monkeypatch, tmp_path, row, *, native_active=True, ids=("a" * 64,)):
    unit = tmp_path / "selfhost-nas-proxy.service"
    unit.write_text("[Unit]\nDescription=Self-Host NAS management proxy\n")
    monkeypatch.setattr(manager, "UNIT", unit)
    calls = []
    def fake(args, *, check=True):
        calls.append(args)
        if args[:2] == ["systemctl", "is-active"]:
            return subprocess.CompletedProcess(args, 0 if native_active else 3, "", "")
        if args[:2] == ["docker", "ps"]:
            return subprocess.CompletedProcess(args, 0, "\n".join(ids), "")
        if args[:2] == ["docker", "inspect"]:
            return subprocess.CompletedProcess(args, 0, json.dumps([row]), "")
        return subprocess.CompletedProcess(args, 0, "", "")
    monkeypatch.setattr(manager, "run", fake)
    manager.retire()
    return calls


def test_retire_removes_only_a_stopped_owned_legacy_proxy_and_keeps_volumes(tmp_path, monkeypatch):
    manager = module()
    stopped = legacy()
    stopped["State"]["Running"] = False
    calls = _retire_run(manager, monkeypatch, tmp_path, stopped)
    assert ["docker", "rm", "a" * 64] in calls  # no -v: TLS volumes stay

    for row, kwargs in ((legacy(), {}), (stopped, {"native_active": False}), (stopped, {"ids": ()})):
        calls = _retire_run(manager, monkeypatch, tmp_path, row, **kwargs)
        assert not any(call[:2] == ["docker", "rm"] for call in calls)

    unowned = legacy()
    unowned["State"]["Running"] = False
    unowned["Config"]["Labels"] = {}
    with pytest.raises(ValueError, match="not owned"):
        _retire_run(manager, monkeypatch, tmp_path, unowned)
