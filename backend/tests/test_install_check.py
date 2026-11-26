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
    assert next(item for item in checker.collect_checks() if item["code"] == "platform")["ok"] is expected


def test_low_staging_space_and_unsupported_arch_are_reported(checker, monkeypatch):
    monkeypatch.setattr(checker.shutil, "disk_usage", lambda _: SimpleNamespace(free=1))
    monkeypatch.setattr(checker.platform, "machine", lambda: "i686")
    checks = {item["code"]: item for item in checker.collect_checks()}
    assert not checks["staging_space"]["ok"] and not checks["architecture"]["ok"]
    assert checks["installation_matrix"]["severity"] == "warn"


def test_platform_check_never_invokes_package_or_service_mutations(checker, monkeypatch):
    commands = []
    monkeypatch.setattr(checker.shutil, "which", lambda _: "/usr/bin/docker")
    monkeypatch.setattr(checker, "_command", lambda argv: commands.append(argv) or True)
    checker.collect_checks()
    assert commands == [["docker", "info"], ["docker", "compose", "version"]]
