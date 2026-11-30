import hashlib
import importlib.util
import io
from pathlib import Path
import tarfile

import pytest


@pytest.fixture
def artifacts():
    path = Path(__file__).resolve().parents[2] / "scripts/install_artifacts.py"
    spec = importlib.util.spec_from_file_location("install_artifacts", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_upstream_download_checks_the_pinned_digest(artifacts, monkeypatch, tmp_path):
    path = tmp_path / "asset"
    monkeypatch.setattr(artifacts.subprocess, "run", lambda *args, **kwargs: path.write_bytes(b"upstream"))
    valid = hashlib.sha256(b"upstream").hexdigest()
    artifacts.download("https://example.test/asset", valid, path)
    with pytest.raises(ValueError, match="SHA-256"):
        artifacts.download("https://example.test/asset", "0" * 64, path)


def test_caddy_stage_extracts_only_the_regular_binary(artifacts, tmp_path):
    archive = tmp_path / "bundle.tar"
    with tarfile.open(archive, "w") as tar:
        for name in ("../../outside", "/absolute", "README", "caddy"):
            member = tarfile.TarInfo(name)
            member.size = 4
            tar.addfile(member, io.BytesIO(b"data"))
        member = tarfile.TarInfo("link")
        member.type = tarfile.SYMTYPE
        member.linkname = "/etc"
        tar.addfile(member)
    destination = tmp_path / "tools"
    artifacts.extract_tools(archive, destination)
    assert [path.name for path in destination.iterdir()] == ["caddy"]
    assert (destination / "caddy").read_bytes() == b"data"
