import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.fixture
def checker(monkeypatch):
    script = Path(__file__).resolve().parents[2] / "scripts" / "install_check.py"
    spec = importlib.util.spec_from_file_location("install_diagnostics", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module.platform, "system", lambda: "Linux")
    monkeypatch.setattr(module.platform, "machine", lambda: "x86_64")
    monkeypatch.setattr(module, "_os_release", lambda: {"ID": "ubuntu", "VERSION_ID": "24.04"})
    monkeypatch.setattr(module.shutil, "disk_usage", lambda _: SimpleNamespace(free=20 * 1024**3))
    monkeypatch.setattr(module.shutil, "which", lambda _: None)
    monkeypatch.setattr(module, "_port_free", lambda _: True)
    monkeypatch.setattr(module, "_configuration", lambda: ({}, None))
    monkeypatch.setattr(module, "_probe", lambda *args: "Python 3.12.0" if args == ("python3", "--version") else None)
    return module


@pytest.mark.parametrize("release,expected", [
    ({"ID": "ubuntu", "VERSION_ID": "24.04"}, True),
    ({"ID": "ubuntu", "VERSION_ID": "22.04"}, False),
    ({"ID": "debian", "VERSION_ID": "12"}, True),
    ({"ID": "debian", "VERSION_ID": "11"}, False),
    ({"ID": "other", "VERSION_ID": "99"}, False),
    ({"ID": "ubuntu", "VERSION_ID": "invalid"}, False),
])
def test_platform_diagnostics_reject_unsupported_hosts(checker, monkeypatch, release, expected):
    monkeypatch.setattr(checker, "_os_release", lambda: release)
    assert next(item for item in checker.collect_checks()[0] if item["code"] == "platform")["ok"] is expected


def test_low_staging_space_and_unsupported_arch_are_reported(checker, monkeypatch):
    monkeypatch.setattr(checker.shutil, "disk_usage", lambda _: SimpleNamespace(free=1))
    monkeypatch.setattr(checker.platform, "machine", lambda: "i686")
    checks = {item["code"]: item for item in checker.collect_checks()[0]}
    assert not checks["staging_space"]["ok"] and not checks["architecture"]["ok"]


def test_compose_accepts_the_ubuntu_packaged_version_suffix(checker, monkeypatch):
    version = "2.40.3+ds1-0ubuntu1~24.04.1"
    monkeypatch.setattr(checker, "_probe", lambda *args: version)
    assert checker.compose_version() == version


def test_platform_check_never_invokes_package_or_service_mutations(checker, monkeypatch):
    commands = []
    monkeypatch.setattr(checker.shutil, "which", lambda _: "/usr/bin/docker")
    monkeypatch.setattr(checker, "_docker_endpoint", lambda: "unix:///var/run/docker.sock")
    monkeypatch.setattr(checker, "_probe", lambda *argv: commands.append(argv) or None)
    checker.collect_checks()
    assert all(cmd[0] in {"python3", "dpkg-query", "docker", "systemctl", "node", "restic", "rsync"} for cmd in commands)
    assert [cmd[1] for cmd in commands if cmd[0] == "docker"] == ["info", "compose"]
    assert [cmd[1] for cmd in commands if cmd[0] == "systemctl"] == ["show"]
    assert ("rsync", "--help") in commands


def test_an_existing_directory_does_not_approve_an_unowned_port(checker, monkeypatch):
    monkeypatch.setattr(checker, "_port_free", lambda _: False)

    def unowned(*args, **kwargs):
        raise ValueError("Unverified listener")

    monkeypatch.setattr(checker, "check_proxy_port", unowned)
    monkeypatch.setattr(checker, "check_control_port", unowned)
    assert [check["ok"] for check in checker.collect_checks()[0] if check["code"].startswith("port_")] == [False, False]


def test_fresh_install_distinguishes_installable_base_from_optional_modules(checker, monkeypatch):
    original = Path.is_dir
    monkeypatch.setattr(Path, "is_dir", lambda self: str(self) == "/run/systemd/system" or original(self))
    result = checker.readiness()
    checks = {check["code"]: check for check in result["checks"]}
    assert result["can_install"] and not result["ready"]
    assert checks["docker_daemon"]["status"] == "installable"
    assert checks["samba"]["scope"] == "feature" and checks["encrypted_backup"]["status"] == "optional"


def test_configured_missing_storage_blocks_upgrade_without_hiding_network_paths(checker, monkeypatch, tmp_path):
    monkeypatch.setattr(checker, "APP_DIR", tmp_path)
    monkeypatch.setattr(checker, "_configuration", lambda: ({
        "app": {"wizard_completed": True},
        "storage": {"live_path": "/missing-nas-disk"},
        "modules": {"caddy_https": True, "immich": {"port": 2288}, "samba": {"enabled": False}},
    }, None))
    report = checker.readiness()
    assert not report["upgrade_ready"]
    assert any(item["code"] == "storage_live" and item["status"] == "blocked" for item in report["checks"])
    assert report["network_paths"] == [
        {"service": "dashboard", "access": "proxy", "port": 443},
        {"service": "filebrowser", "access": "proxy", "port": 443},
        {"service": "immich", "access": "direct", "port": 2288},
    ]


def test_remote_docker_context_is_rejected_without_contacting_the_daemon(checker, monkeypatch):
    calls = []
    monkeypatch.setattr(checker.shutil, "which", lambda _: "/usr/bin/docker")
    monkeypatch.setattr(checker, "_docker_endpoint", lambda: "ssh://remote.example")
    monkeypatch.setattr(checker, "_probe", lambda *args: calls.append(args) or None)
    result = checker.readiness()
    assert not result["can_install"]
    assert not any(command[0] == "docker" for command in calls)


@pytest.mark.parametrize("backup,expected", [({"8:0"}, "blocked"), (set(), "blocked"), ({"8:16"}, "ready")])
def test_scheduled_backup_requires_evidence_of_separate_physical_disks(checker, monkeypatch, backup, expected):
    monkeypatch.setattr(checker, "_configuration", lambda: ({
        "app": {"wizard_completed": True},
        "storage": {"live_path": "/mnt/live", "backup_path": "/mnt/backup"},
        "modules": {"mirror_backup": {"enabled": True}},
    }, None))
    monkeypatch.setattr(checker, "_storage_check", lambda *args: ("ready", "fixture"))
    monkeypatch.setattr(checker, "_physical_disks", lambda path: {"8:0"} if path == "/mnt/live" else backup)
    checks = {item["code"]: item for item in checker.readiness()["checks"]}
    assert checks["backup_isolation"]["status"] == expected


def test_dashboard_serves_the_same_owner_only_report(client, monkeypatch):
    import json
    from app.routers import services
    from app.services.runner import CmdResult
    from .conftest import CSRF_HEADERS

    report = {"read_only": True, "ready": False, "can_install": True, "upgrade_ready": False, "checks": [], "network_paths": []}
    calls = []
    monkeypatch.setattr(services, "run_cmd", lambda args, **kwargs: calls.append(args) or CmdResult(0, json.dumps(report), ""))
    assert client.get("/api/services/readiness").status_code == 401
    owner = {"username": "owner", "password": "fixture owner passphrase"}
    assert client.post("/api/auth/setup", json=owner, headers=CSRF_HEADERS).status_code == 200
    assert client.get("/api/services/readiness").json() == report
    assert len(calls) == 1 and calls[0][-1] == "--json" and calls[0][-2].endswith("install_check.py")


@pytest.mark.parametrize("http_status", [None, 403])
def test_apt_probe_has_private_indexes_and_reports_sanitized_errors(checker, monkeypatch, http_status):
    monkeypatch.setattr(checker.shutil, "which", lambda _: "/usr/bin/apt-get")

    def run(argv, **kwargs):
        config = Path(argv[argv.index("-c") + 1])
        lists = Path(next(arg.partition("=")[2] for arg in argv if arg.startswith("Dir::State::lists=")))
        assert lists.parent == config.parent
        assert (lists / "partial").is_dir()
        assert "#clear Acquire::IndexTargets;" in config.read_text()
        assert "#clear APT::Update::Post-Invoke-Success;" in config.read_text()
        assert "APT::Update::Error-Mode=any" in argv and argv[-1] == "update"
        assert kwargs["timeout"] <= 30
        if http_status:
            return SimpleNamespace(returncode=100, stdout="",
                                   stderr="E: Failed to fetch https://user:secret@example.invalid/InRelease  403  Forbidden")
        (lists / "example_InRelease").touch()
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(checker.subprocess, "run", run)
    status, detail = checker.check_package_sources()
    assert status == ("blocked" if http_status else "ready")
    assert "secret" not in detail and "example.invalid" not in detail
    if http_status:
        assert "HTTP 403" in detail
