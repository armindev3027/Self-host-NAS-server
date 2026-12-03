import gzip
import hashlib
import io
import json
import shutil
import subprocess
import tarfile

import pytest

from app.services import hub_upgrade as upgrade
from app.services.runner import CmdResult
from .conftest import CSRF_HEADERS


@pytest.fixture
def release_assets(tmp_path, monkeypatch):
    openssl = shutil.which("openssl")
    if openssl is None or shutil.which("/usr/bin/openssl") is None:
        pytest.skip("System OpenSSL required")
    published = tmp_path / "published"
    published.mkdir()
    private = tmp_path / "private.pem"
    public = tmp_path / "public.pem"
    subprocess.run([openssl, "genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256",
                    "-out", str(private)], check=True, capture_output=True)
    subprocess.run([openssl, "pkey", "-in", str(private), "-pubout", "-out", str(public)],
                   check=True, capture_output=True)
    manifest = published / upgrade.MANIFEST
    manifest.write_text(json.dumps({"schema": 1, "project": upgrade.REPO, "version": "1.0.1",
                                    "min_version": "1.0.0", "sha256": "a" * 64}), encoding="ascii")
    subprocess.run([openssl, "dgst", "-sha256", "-sign", str(private), "-out", str(published / upgrade.SIGNATURE),
                    str(manifest)], check=True, capture_output=True)
    (published / "latest").write_text(json.dumps({
        "tag_name": "v1.0.1", "draft": False, "prerelease": False,
        "assets": [{"name": name, "state": "uploaded"} for name in (upgrade.MANIFEST, upgrade.SIGNATURE, upgrade.BUNDLE)],
    }), encoding="ascii")
    monkeypatch.setattr(upgrade, "_download",
                        lambda url, target, *args, **kw: shutil.copyfile(published / url.rsplit("/", 1)[-1], target))
    working = tmp_path / "working"
    working.mkdir()
    return working, public.read_bytes(), manifest


def test_valid_signed_manifest_is_bound_to_its_preview_and_tag(release_assets):
    working, key, manifest = release_assets
    release = upgrade._release(working, key)
    assert release["version"] == "1.0.1"
    assert release["manifest_sha256"] == hashlib.sha256(manifest.read_bytes()).hexdigest()
    upgrade._compatibility("1.0.0", release)
    for version, code in (("0.9.9", "intermediate_required"), ("1.0.1", "up_to_date"), ("1.0.2", "up_to_date")):
        with pytest.raises(upgrade.UpgradeError, match=code):
            upgrade._compatibility(version, release)


def test_modified_manifest_fails_signature_before_any_bundle_fetch(release_assets):
    working, key, manifest = release_assets
    manifest.write_bytes(manifest.read_bytes().replace(b"1.0.0", b"0.0.1"))
    with pytest.raises(upgrade.UpgradeError, match="invalid_signature"):
        upgrade._release(working, key, expected="1.0.1")


@pytest.mark.parametrize("member_name,member_type", [
    ("../outside", tarfile.REGTYPE), ("/outside", tarfile.REGTYPE), ("link", tarfile.SYMTYPE),
    ("link", tarfile.LNKTYPE), ("device", tarfile.CHRTYPE),
])
def test_unpacked_bundle_cannot_escape_its_private_staging_directory(tmp_path, member_name, member_type):
    bundle = tmp_path / "test.tar.gz"
    with tarfile.open(bundle, "w:gz") as archive:
        unsafe = tarfile.TarInfo(member_name)
        unsafe.type = member_type
        unsafe.linkname = "/etc/passwd"
        archive.addfile(unsafe)
    with pytest.raises(upgrade.UpgradeError, match="invalid_bundle"):
        upgrade._unpack(bundle, tmp_path, "1.0.1")
    assert not (tmp_path / "outside").exists()


def test_unpacked_contents_must_match_the_signed_release_version(tmp_path):
    bundle = tmp_path / "test.tar.gz"
    with tarfile.open(bundle, "w:gz") as archive:
        for name, data in (("VERSION", b"1.0.2\n"), ("scripts/install.sh", b"exit 0\n")):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    with pytest.raises(upgrade.UpgradeError, match="invalid_bundle"):
        upgrade._unpack(bundle, tmp_path, "1.0.1")


def test_decompression_limit_is_enforced_before_reading_the_archive(tmp_path, monkeypatch):
    monkeypatch.setattr(upgrade, "MAX_UNPACKED", 64)
    bundle = tmp_path / "too-large.tar.gz"
    bundle.write_bytes(gzip.compress(bytes(65)))
    with pytest.raises(upgrade.UpgradeError, match="release_too_large"):
        upgrade._unpack(bundle, tmp_path, "1.0.1")


def test_redirects_cannot_leave_the_official_asset_host():
    from urllib.request import Request
    request = Request("https://github.com/armindev3027/Self-host-NAS-server/releases/download/v1.0.1/nas-source.tar.gz")
    redirect = upgrade.ReleaseRedirect()
    for url in ("http://release-assets.githubusercontent.com/source", "https://127.0.0.1/source",
                "https://release-assets.githubusercontent.com@other.test/source"):
        with pytest.raises(upgrade.UpgradeError, match="unsafe_download"):
            redirect.redirect_request(request, None, 302, "redirect", {}, url)


@pytest.mark.parametrize("blocker", ["operation_busy", "review_required", "upgrade_running"])
def test_ineligible_host_cannot_queue_an_upgrade(monkeypatch, blocker):
    monkeypatch.setattr(upgrade, "installed_version", lambda: "1.0.0")
    monkeypatch.setattr(upgrade, "_local_blockers", lambda version: [blocker])
    monkeypatch.setattr(upgrade, "run_cmd", lambda *a, **kw: pytest.fail("No systemd launch allowed"))
    with pytest.raises(upgrade.UpgradeError, match=blocker):
        upgrade.start_upgrade("1.0.1", "b" * 64)


def test_transient_worker_uses_fixed_command_and_cannot_install_same_or_older_version(monkeypatch):
    calls = []
    monkeypatch.setattr(upgrade, "installed_version", lambda: "1.0.0")
    monkeypatch.setattr(upgrade, "_local_blockers", lambda version: [])
    monkeypatch.setattr(upgrade, "_trust_key", lambda: b"public")
    monkeypatch.setattr(upgrade, "run_cmd", lambda argv, **kw: calls.append(argv) or CmdResult(0, "", ""))
    for version in ("1.0.0", "0.9.9"):
        with pytest.raises(upgrade.UpgradeError, match="up_to_date"):
            upgrade.start_upgrade(version, "b" * 64)
    with pytest.raises(upgrade.UpgradeError, match="invalid_release"):
        upgrade.start_upgrade("https://example.com/1.0.1", "b" * 64)
    job = upgrade.start_upgrade("1.0.1", "b" * 64)
    assert calls[0][0] == "/usr/bin/systemd-run"
    assert calls[0][-7:] == ["-B", "-m", "app.services.hub_upgrade", job["id"], "1.0.0", "1.0.1", "b" * 64]


@pytest.mark.parametrize("digest_matches", [False, True])
def test_worker_rejects_changed_manifest_or_archive_without_installing(tmp_path, monkeypatch, digest_matches):
    monkeypatch.setattr(upgrade, "APP_DIR", tmp_path / "app")
    monkeypatch.setattr(upgrade, "installed_version", lambda: "1.0.0")
    monkeypatch.setattr(upgrade, "host_readiness", lambda: {"upgrade_ready": True})
    monkeypatch.setattr(upgrade, "_trust_key", lambda: b"public")
    monkeypatch.setattr(upgrade, "_release", lambda *a, **kw: {"version": "1.0.1", "min_version": "1.0.0",
                                                               "manifest_sha256": "a" * 64, "sha256": "b" * 64})
    monkeypatch.setattr(upgrade, "_download", lambda url, target, *a, **kw: target.write_bytes(b"wrong archive"))
    monkeypatch.setattr(upgrade, "_unpack", lambda *a: pytest.fail("Unverified archive must not be extracted"))
    code = upgrade._execute("0" * 32, "1.0.0", "1.0.1", ("a" if digest_matches else "c") * 64)
    assert code == 1
    assert upgrade.upgrade_status()["error"] == ("invalid_checksum" if digest_matches else "release_changed")


@pytest.mark.parametrize("journal,version,outcome", [
    ({"status": "succeeded", "result": None}, "1.0.1", ("succeeded", None)),
    ({"status": "failed", "result": {"rollback": "restored"}}, "1.0.0", ("failed", "rolled_back")),
    ({"status": "failed", "result": {"rollback": "not_started"}}, "1.0.0", ("failed", "install_failed")),
    ({"status": "interrupted", "result": {"rollback": "unconfirmed"}}, "1.0.0", ("interrupted", "recovery_unconfirmed")),
    (None, "1.0.1", ("interrupted", "recovery_unconfirmed")),
])
def test_final_status_requires_recorded_health_and_matching_installed_version(monkeypatch, journal, version, outcome):
    monkeypatch.setattr(upgrade, "read_operation", lambda job: journal)
    monkeypatch.setattr(upgrade, "installed_version", lambda: version)
    entry = {"id": "0" * 32, "installed_version": "1.0.0", "target_version": "1.0.1"}
    assert upgrade._installation_result(entry) == outcome


def test_native_control_routes_enforce_auth_csrf_and_confirmation(client, monkeypatch):
    path = "/api/services/hub-upgrade"
    data = {"version": "1.0.1", "manifest_sha256": "b" * 64, "confirmed": True}
    started = []
    monkeypatch.setattr(upgrade, "start_upgrade", lambda *args: started.append(args) or {"id": "test"})
    assert client.get(path).status_code == 401
    assert client.get(path + "/plan").status_code == 401
    assert client.post(path, json=data, headers=CSRF_HEADERS).status_code == 401
    owner = {"username": "owner", "password": "fixture owner passphrase"}
    assert client.post("/api/auth/setup", json=owner, headers=CSRF_HEADERS).status_code == 200
    assert client.post(path, json=data).status_code == 403
    assert client.post(path, json={**data, "confirmed": False}, headers=CSRF_HEADERS).status_code == 400
    assert client.post(path, json={**data, "url": "https://example.com"}, headers=CSRF_HEADERS).status_code == 422
    assert not started
    assert client.post(path, json=data, headers=CSRF_HEADERS).status_code == 202
    assert started == [(data["version"], data["manifest_sha256"])]


def test_cancel_during_download_never_starts_the_installer(tmp_path, monkeypatch):
    job = "0" * 32
    monkeypatch.setattr(upgrade, "APP_DIR", tmp_path / "app")
    monkeypatch.setattr(upgrade, "installed_version", lambda: "1.0.0")
    monkeypatch.setattr(upgrade, "host_readiness", lambda: {"upgrade_ready": True})
    monkeypatch.setattr(upgrade, "_trust_key", lambda: b"public")
    monkeypatch.setattr(upgrade, "_release", lambda *a, **kw: {
        "version": "1.0.1", "min_version": "1.0.0", "manifest_sha256": "a" * 64, "sha256": "b" * 64,
    })

    def download(*args, check_cancelled):
        status = upgrade.cancel_upgrade(job)
        assert status["cancel_requested"] and status["phase"] == "downloading"
        check_cancelled()

    monkeypatch.setattr(upgrade, "_download", download)
    monkeypatch.setattr(upgrade, "_unpack", lambda *a: pytest.fail("Cancelled archive must not be extracted"))
    assert upgrade._execute(job, "1.0.0", "1.0.1", "a" * 64) == 0
    assert upgrade.upgrade_status()["status"] == "cancelled"
    assert upgrade.cancel_upgrade(job)["status"] == "cancelled"
    assert not list(tmp_path.glob("selfhost-nas-update.*"))


def test_cancel_after_installer_transition_preserves_the_running_job(monkeypatch):
    job = "0" * 32
    entry = {"id": job, "status": "running", "phase": "installing"}
    upgrade.replace_bytes(upgrade.state_dir() / upgrade.STATUS_FILE, json.dumps(entry).encode())
    with pytest.raises(upgrade.UpgradeError, match="cancel_too_late"):
        upgrade.cancel_upgrade(job)
    with pytest.raises(upgrade.UpgradeError, match="no_matching_upgrade"):
        upgrade.cancel_upgrade("1" * 32)
    monkeypatch.setattr(upgrade, "_unit_state", lambda: "active")
    assert upgrade.upgrade_status() == entry


def test_cancellation_route_checks_session_and_csrf(client, monkeypatch):
    job = "0" * 32
    path = f"/api/services/hub-upgrade/{job}/cancel"
    called = []
    monkeypatch.setattr(upgrade, "cancel_upgrade", lambda target: called.append(target) or {"id": target})
    assert client.post(path, headers=CSRF_HEADERS).status_code == 401
    owner = {"username": "owner", "password": "fixture owner passphrase"}
    assert client.post("/api/auth/setup", json=owner, headers=CSRF_HEADERS).status_code == 200
    assert client.post(path).status_code == 403
    assert not called
    assert client.post(path, headers=CSRF_HEADERS).status_code == 202
    assert called == [job]


def test_package_source_failure_blocks_candidate_before_install(monkeypatch):
    monkeypatch.setattr(upgrade, "installed_version", lambda: "1.0.2")
    monkeypatch.setattr(upgrade, "_trust_key", lambda: b"public key")
    monkeypatch.setattr(upgrade, "_release", lambda *_: {
        "version": "1.0.3", "min_version": "1.0.1", "manifest_sha256": "a" * 64,
    })
    monkeypatch.setattr(upgrade, "_local_blockers", lambda _: [])
    monkeypatch.setattr(upgrade, "host_readiness", lambda: {
        "upgrade_ready": False, "checks": [{"code": "apt_sources", "ok": False}],
    })
    assert upgrade.upgrade_plan()["blockers"] == ["package_sources_unavailable"]
