#!/usr/bin/env python3
"""Restore synthetic PostgreSQL data in isolated disposable containers.

No host mounts, published ports, NAS connection or production credentials.
This checks PostgreSQL recovery, not an Immich application recovery drill.
"""
import argparse
import gzip
import hashlib
import json
import os
import secrets
import struct
import subprocess
import sys
import tempfile
import time
import uuid
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.services.database_snapshot import create_postgres_dump


def command(argv, data=None, timeout=180):
    result = subprocess.run(argv, input=data, capture_output=True, timeout=timeout)
    if result.returncode:
        raise RuntimeError(f"Test command failed: {argv[0:2]} (exit {result.returncode})")
    return result.stdout


def sample_png():
    def chunk(kind, content):
        return struct.pack(">I", len(content)) + kind + content + struct.pack(">I", zlib.crc32(kind + content) & 0xffffffff)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">2I5B", 1, 1, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(b"\0\xff\0\0")) + chunk(b"IEND", b"")


def run_drill(image):
    run_id = uuid.uuid4().hex
    containers = []
    old_config = os.environ.get("SELFHOST_NAS_CONFIG")
    try:
        print("Preparing isolated PostgreSQL recovery drill", flush=True)
        command(["docker", "pull", image], timeout=1200)
        source, restored = f"nas-drill-source-{run_id}", f"nas-drill-restored-{run_id}"
        for name, user in ((source, "postgres"), (restored, "restore_admin")):
            command(["docker", "run", "-d", "--name", name, "--label", f"nas.recovery-drill={run_id}",
                     "--network", "none", "-e", f"POSTGRES_USER={user}", "-e", f"POSTGRES_PASSWORD={secrets.token_hex(24)}", image])
            containers.append(name)
            ready = False
            for _ in range(90):
                status = subprocess.run(["docker", "exec", name, "pg_isready", "-U", user], capture_output=True)
                if status.returncode == 0:
                    ready = True
                    break
                time.sleep(1)
            if not ready:
                raise RuntimeError("Isolated database failed to start")
        photo = sample_png()
        photo_hash = hashlib.sha256(photo).hexdigest()
        sql = f"CREATE DATABASE recovery_drill;\n\\connect recovery_drill\nCREATE TABLE assets(id integer PRIMARY KEY, name text, digest text, content bytea);\nINSERT INTO assets VALUES(1,'synthetic-photo.png','{photo_hash}',decode('{photo.hex()}','hex'));\nCREATE TABLE accounts(id integer PRIMARY KEY, name text);\nINSERT INTO accounts VALUES(1,'synthetic-user');\n"
        command(["docker", "exec", "-i", source, "psql", "-X", "-v", "ON_ERROR_STOP=1", "-U", "postgres"], sql.encode())
        with tempfile.TemporaryDirectory(prefix="nas-recovery-drill-") as temporary:
            root = Path(temporary)
            configuration = root / "config.yaml"
            configuration.write_text("storage:\n  system_reserve_gb: 5\n", encoding="utf-8")
            os.environ["SELFHOST_NAS_CONFIG"] = str(configuration)
            dump = root / "postgres.sql.gz"
            create_postgres_dump(source, dump)
            print("Dump created; restoring into a different empty database container", flush=True)
            command(["docker", "exec", "-i", restored, "psql", "-X", "-v", "ON_ERROR_STOP=1", "-U", "restore_admin", "-d", "postgres"], gzip.decompress(dump.read_bytes()))
            recovered = command(["docker", "exec", restored, "psql", "-X", "-A", "-t", "-U", "restore_admin", "-d", "recovery_drill", "-c", "SELECT encode(content,'hex') FROM assets WHERE id=1;"]).decode().strip()
            recovered_user = command(["docker", "exec", restored, "psql", "-X", "-A", "-t", "-U", "restore_admin", "-d", "recovery_drill", "-c", "SELECT name FROM accounts WHERE id=1;"]).decode().strip()
            if bytes.fromhex(recovered) != photo or recovered_user != "synthetic-user":
                raise RuntimeError("Restored content or account metadata differs")
            return {"postgresql_restore_verified": True, "image": image,
                    "image_id": command(["docker", "inspect", "-f", "{{.Image}}", source]).decode().strip(),
                    "photo_sha256": photo_hash, "account_metadata_verified": True,
                    "immich_application_recovery_tested": False, "production_data_used": False}
    finally:
        if old_config is None:
            os.environ.pop("SELFHOST_NAS_CONFIG", None)
        else:
            os.environ["SELFHOST_NAS_CONFIG"] = old_config
        for name in containers:
            label = command(["docker", "inspect", "-f", '{{index .Config.Labels "nas.recovery-drill"}}', name]).decode().strip()
            if label == run_id:
                command(["docker", "rm", "-f", name])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", default="postgres:14-alpine")
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    result = run_drill(args.image)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result))
