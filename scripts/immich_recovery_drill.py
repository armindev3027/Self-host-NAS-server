#!/usr/bin/env python3
"""Recover a real Immich instance containing only generated lab accounts/media.

Two isolated Docker networks, labeled disposable volumes, no published ports,
no host data mounts, and no production credentials. The source app is stopped
before the Hub's database dump and media archive are taken. A second app is
started only after restoration into a fresh database and media volume.
"""
import argparse
import base64
import gzip
import hashlib
import io
import json
import os
import secrets
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.services.database_snapshot import create_postgres_dump
from app.services.immich_profile import SERVER_IMAGE, DATABASE_IMAGE, REDIS_IMAGE, IMMICH_VERSION
from recovery_drill import sample_png


def command(args, data=None, timeout=240):
    result = subprocess.run(args, input=data, capture_output=True, timeout=timeout)
    if result.returncode:
        raise RuntimeError(f"Lab command {args[:2]} failed ({result.returncode}): {result.stderr.decode(errors='replace')[-500:]}")
    return result.stdout


class API:
    def __init__(self, container):
        self.container = container
        self.token = ""

    def request(self, method, path, body=None, *, content_type="application/json", binary=False, expected=None):
        data = json.dumps(body).encode() if body is not None and not isinstance(body, bytes) else body
        headers = {"Content-Type": content_type}
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        # Execute fetch in this container's loopback namespace. Internal Docker
        # networks need no published ingress or route to the user's LAN.
        program = """(async()=>{let input='';for await(const part of process.stdin)input+=part;
const q=JSON.parse(input);const r=await fetch('http://127.0.0.1:2283/api'+q.path,
{method:q.method,headers:q.headers,body:q.data===null?undefined:Buffer.from(q.data,'base64'),signal:AbortSignal.timeout(55000)});
process.stdout.write(JSON.stringify({status:r.status,body:Buffer.from(await r.arrayBuffer()).toString('base64')}));
})().catch(()=>{process.stderr.write('Lab API unavailable');process.exit(1)});"""
        payload = {"method": method, "path": path, "headers": headers, "data": base64.b64encode(data).decode() if data is not None else None}
        response = json.loads(command(["docker", "exec", "-i", self.container, "node", "-e", program], json.dumps(payload).encode(), timeout=65))
        result = base64.b64decode(response["body"])
        if (expected is not None and response["status"] != expected) or (expected is None and response["status"] >= 400):
            raise RuntimeError(f"Immich {method} {path} failed ({response['status']}): {result.decode(errors='replace')[:400]}")
        return result if binary else json.loads(result)

    def ready(self):
        deadline = time.monotonic() + 240
        while time.monotonic() < deadline:
            try:
                if self.request("GET", "/server/ping").get("res") == "pong":
                    return
            except (OSError, RuntimeError):
                pass
            time.sleep(2)
        raise RuntimeError("Immich did not become healthy")

    def login(self, account):
        result = self.request("POST", "/auth/login", {"email": account["email"], "password": account["password"]})
        self.token = result["accessToken"]
        return result

    def upload(self, name, data, mime):
        boundary = "naslab" + uuid.uuid4().hex
        fields = {"fileCreatedAt": "2026-01-02T03:04:05.000Z", "fileModifiedAt": "2026-01-02T03:04:05.000Z", "isFavorite": "true"}
        body = bytearray()
        for key, value in fields.items():
            body.extend(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode())
        body.extend(f'--{boundary}\r\nContent-Disposition: form-data; name="assetData"; filename="{name}"\r\nContent-Type: {mime}\r\n\r\n'.encode())
        body.extend(data)
        body.extend(f'\r\n--{boundary}--\r\n'.encode())
        return self.request("POST", "/assets", bytes(body), content_type="multipart/form-data; boundary=" + boundary)["id"]


def run_drill():
    if shutil.disk_usage(Path.cwd()).free < 25 * 1024**3:
        raise RuntimeError("Keep at least 25 GiB free on the host")
    owner = uuid.uuid4().hex
    label = "nas.immich-drill=" + owner
    resources = []
    old_config = os.environ.get("SELFHOST_NAS_CONFIG")
    def create(kind, name, args):
        command(["docker", kind, "create", "--label", label, *args, name])
        resources.append((kind, name))
        return name
    def container(name, args, image, *, start=True, tail=()):
        name = "nas-immich-" + owner[:10] + "-" + name
        command(["docker", "create", "--name", name, "--label", label, *args, image, *tail])
        resources.append(("container", name))
        if start:
            command(["docker", "start", name])
        return name
    def database(name, network, volume, user, password, dbname):
        result = container(name, ["--network", network, "--network-alias", "database", "--shm-size", "128m", "--mount", f"type=volume,source={volume},target=/var/lib/postgresql/data",
                                  "-e", "POSTGRES_USER=" + user, "-e", "POSTGRES_DB=" + dbname, "-e", "POSTGRES_PASSWORD=" + password, "-e", "POSTGRES_INITDB_ARGS=--data-checksums"], DATABASE_IMAGE)
        for _ in range(120):
            if subprocess.run(["docker", "exec", result, "pg_isready", "-U", user], capture_output=True).returncode == 0:
                return result
            time.sleep(1)
        raise RuntimeError("Disposable database did not become ready")
    def server(name, network, media, password):
        result = container(name, ["--network", network, "--mount", f"type=volume,source={media},target=/data",
                                 "-e", "DB_HOSTNAME=database", "-e", "DB_USERNAME=postgres", "-e", "DB_DATABASE_NAME=immich", "-e", "DB_PASSWORD=" + password,
                                 "-e", "REDIS_HOSTNAME=redis", "-e", "IMMICH_CONFIG_FILE=/etc/immich-lab.json"], SERVER_IMAGE, start=False)
        config = json.dumps({"machineLearning": {"enabled": False}, "newVersionCheck": {"enabled": False}}).encode()
        archive = io.BytesIO()
        with tarfile.open(fileobj=archive, mode="w") as tar:
            info = tarfile.TarInfo("immich-lab.json")
            info.size, info.mode = len(config), 0o644
            tar.addfile(info, io.BytesIO(config))
        command(["docker", "cp", "-", result + ":/etc"], archive.getvalue())
        command(["docker", "start", result])
        api = API(result)
        api.ready()
        return result, api
    try:
        print("Starting isolated real Immich recovery drill " + IMMICH_VERSION, flush=True)
        networks, media, databases = [], [], []
        for side in ("source", "restored"):
            prefix = "nas-immich-" + owner[:10] + "-" + side
            networks.append(create("network", prefix, ["--internal"]))
            media.append(create("volume", prefix + "-media", []))
            databases.append(create("volume", prefix + "-db", []))
        password = secrets.token_urlsafe(28)
        source_db = database("source-db", networks[0], databases[0], "postgres", password, "immich")
        container("source-redis", ["--network", networks[0], "--network-alias", "redis"], REDIS_IMAGE)
        source_app, source = server("source-app", networks[0], media[0], password)
        account = {"email": "owner@example.invalid", "name": "Synthetic owner", "password": secrets.token_urlsafe(24)}
        source.request("POST", "/auth/admin-sign-up", account)
        owner_login = source.login(account)
        guest = {"email": "guest@example.invalid", "name": "Synthetic guest", "password": secrets.token_urlsafe(24)}
        guest_user = source.request("POST", "/admin/users", guest)
        photo = sample_png()
        video = command(["docker", "run", "--rm", "--network", "none", "--entrypoint", "ffmpeg", SERVER_IMAGE,
                         "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=blue:s=64x64:r=10", "-t", "1", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-movflags", "frag_keyframe+empty_moov", "-f", "mp4", "pipe:1"])
        samples = [("synthetic-photo.png", photo, "image/png"), ("synthetic-video.mp4", video, "video/mp4")]
        assets = [(source.upload(name, data, mime), name, data) for name, data, mime in samples]
        album = source.request("POST", "/albums", {"albumName": "Synthetic recovery album", "description": "Generated lab media only", "assetIds": [asset[0] for asset in assets], "albumUsers": [{"userId": guest_user["id"], "role": "viewer"}]})
        for identifier, name, data in assets:
            assert source.request("GET", f"/assets/{identifier}/original", binary=True) == data
        print("Created two accounts, photo/video and shared album; stopping source writer", flush=True)
        command(["docker", "stop", "--time", "30", source_app])
        with tempfile.TemporaryDirectory(prefix="nas-immich-recovery-") as temporary:
            root = Path(temporary)
            cfg = root / "config.yaml"
            cfg.write_text("storage:\n  system_reserve_gb: 5\n")
            os.environ["SELFHOST_NAS_CONFIG"] = str(cfg)
            dump = root / "immich.sql.gz"
            create_postgres_dump(source_db, dump)
            helper = container("archive", ["--network", "none", "--mount", f"type=volume,source={media[0]},target=/media,readonly"], "alpine", tail=("sleep", "600"))
            media_archive = command(["docker", "exec", helper, "tar", "-C", "/media", "-cf", "-", "."])
            target_db = database("restored-db", networks[1], databases[1], "restore_admin", secrets.token_urlsafe(28), "restore_bootstrap")
            command(["docker", "exec", "-i", target_db, "psql", "-X", "-v", "ON_ERROR_STOP=1", "-U", "restore_admin", "-d", "postgres"], gzip.decompress(dump.read_bytes()))
            restore_helper = container("restore-media", ["--network", "none", "--mount", f"type=volume,source={media[1]},target=/media"], "alpine", tail=("sleep", "600"))
            command(["docker", "exec", "-i", restore_helper, "tar", "-C", "/media", "-xf", "-"], media_archive)
            container("restored-redis", ["--network", networks[1], "--network-alias", "redis"], REDIS_IMAGE)
            restored_app, restored = server("restored-app", networks[1], media[1], password)
            assert restored.login(account)["userId"] == owner_login["userId"]
            result_assets = []
            for identifier, name, data in assets:
                actual = restored.request("GET", f"/assets/{identifier}/original", binary=True)
                info = restored.request("GET", f"/assets/{identifier}")
                assert actual == data and info["originalFileName"] == name and info["isFavorite"]
                result_assets.append({"name": name, "bytes": len(data), "sha256": hashlib.sha256(actual).hexdigest(), "favorite_preserved": True})
            recovered_album = restored.request("GET", "/albums/" + album["id"])
            assert recovered_album["albumName"] == "Synthetic recovery album"
            assert recovered_album["assetCount"] == len(assets)
            assert next(item for item in recovered_album["albumUsers"] if item["user"]["id"] == guest_user["id"])["role"] == "viewer"
            # Verify the actual membership too, rather than only an album count.
            members = command(["docker", "exec", target_db, "psql", "-X", "-A", "-t", "-U", "restore_admin", "-d", "immich", "-c",
                               'SELECT "assetId" FROM album_asset WHERE "albumId" = \'' + album["id"] + "';"]).decode().split()
            assert set(members) == {asset[0] for asset in assets}
            assert restored.login(guest)["userId"] == guest_user["id"]
            assert restored.request("GET", "/albums/" + album["id"])["id"] == album["id"]
            denied = restored.request("PATCH", "/albums/" + album["id"], {"albumName": "Forbidden edit"}, expected=400)
            assert "album.update" in denied.get("message", "")
            result = {"immich_application_recovery_tested": True, "passed": True, "version": IMMICH_VERSION, "server_image": SERVER_IMAGE, "database_image": DATABASE_IMAGE,
                      "assets": result_assets, "two_accounts_preserved": True, "shared_album_and_permissions_preserved": True, "viewer_edit_blocked": True, "hub_postgres_dump_used": True,
                      "fresh_database_before_application_start": True, "source_media_preserved": True, "production_data_used": False,
                      "limitations": ["Synthetic media only; no real phone library", "Same application/database versions; no version migration", "Machine learning and external libraries not tested", "Media archive drill is not the complete Hub external-bundle activation workflow"]}
            print("PASS: restored accounts, originals, favorites and shared album", flush=True)
            return result
    finally:
        if old_config is None:
            os.environ.pop("SELFHOST_NAS_CONFIG", None)
        else:
            os.environ["SELFHOST_NAS_CONFIG"] = old_config
        errors = []
        for kind, name in reversed(resources):
            try:
                row = json.loads(command(["docker", kind, "inspect", name]))[0]
                labels = row.get("Config", {}).get("Labels", {}) if kind == "container" else row.get("Labels", {})
                if (labels or {}).get("nas.immich-drill") != owner:
                    raise RuntimeError("Ownership marker changed; resource retained")
                command(["docker", kind, "rm", *( ["-f", "-v"] if kind == "container" else []), name])
            except Exception as error:
                errors.append(f"{kind} {name}: {error}")
        if errors:
            print("Lab cleanup requires review: " + "; ".join(errors), file=sys.stderr)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    result = run_drill()
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(result, indent=2) + "\n")
