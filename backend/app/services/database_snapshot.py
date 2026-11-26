"""Stream PostgreSQL dumps into private gzip files and publish atomically."""
import gzip
import os
import subprocess
import tempfile
import threading
from pathlib import Path

from ..config import load_config
from ..operations import subprocess_lock_options
from .capacity_guard import require_capacity


def create_postgres_dump(container: str, target: Path, timeout: int = 600) -> None:
    cfg = load_config()
    require_capacity(cfg, target.parent, 1024**2)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".postgres-", suffix=".tmp", dir=target.parent)
    staging = Path(name)
    process = None
    timer = None
    errors_thread = None
    expired = threading.Event()
    error_tail = bytearray()
    command = ["docker", "exec", container, "sh", "-c", 'PGPASSWORD="$POSTGRES_PASSWORD" pg_dumpall -U postgres']
    try:
        with os.fdopen(fd, "wb") as raw:
            process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **subprocess_lock_options())

            def expire():
                expired.set()
                if process.poll() is None:
                    process.kill()

            def drain_errors():
                for block in iter(lambda: process.stderr.read(4096), b""):
                    error_tail.extend(block)
                    del error_tail[:-4096]

            timer = threading.Timer(timeout, expire)
            timer.daemon = True
            timer.start()
            errors_thread = threading.Thread(target=drain_errors, daemon=True)
            errors_thread.start()
            total = 0
            with gzip.GzipFile(fileobj=raw, mode="wb") as compressed:
                for block in iter(lambda: process.stdout.read(64 * 1024), b""):
                    require_capacity(cfg, target.parent, len(block) + 128 * 1024)
                    compressed.write(block)
                    total += len(block)
            code = process.wait(timeout=5)
            errors_thread.join(timeout=5)
            if expired.is_set():
                raise subprocess.TimeoutExpired(command, timeout)
            if code:
                raise RuntimeError(f"PostgreSQL dump failed ({code}): {error_tail.decode('utf-8', errors='replace')}")
            if not total:
                raise RuntimeError("PostgreSQL dump returned no data")
            raw.flush()
            os.fsync(raw.fileno())
        os.replace(staging, target)
        if os.name == "posix":
            directory = os.open(target.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
    finally:
        if timer:
            timer.cancel()
        if process:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=5)
            if errors_thread:
                errors_thread.join(timeout=5)
            process.stdout.close()
            process.stderr.close()
        staging.unlink(missing_ok=True)
