"""Cross-process exclusion and a durable journal for host-changing operations.

The OS lock is held for the whole operation, including background work. It has
no time-based expiry: a slow copy must never lose its protection to another job.
"""

from __future__ import annotations

import contextvars
import errno
import functools
import inspect
import json
import os
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable

_ACTIVE: contextvars.ContextVar[Operation | None] = contextvars.ContextVar("nas_operation", default=None)


class OperationBusy(RuntimeError):
    pass


class RecoveryRequired(RuntimeError):
    pass


class CoordinationUnavailable(RuntimeError):
    pass


def state_dir() -> Path:
    path = Path(os.environ.get("SELFHOST_NAS_STATE_DIR", "/var/lib/selfhost-nas"))
    if not path.is_absolute():
        raise ValueError("SELFHOST_NAS_STATE_DIR must be an absolute path shared by all NAS processes")
    return path


class _HostLock:
    def __init__(self, inherited_fd: int | None = None):
        root = state_dir()
        try:
            root.mkdir(parents=True, exist_ok=True, mode=0o700)
            path = root / "operation.lock"
            if inherited_fd is not None:
                if os.name != "posix":
                    raise ValueError("External operation locks require Linux")
                expected, actual = path.stat(), os.fstat(inherited_fd)
                if (expected.st_dev, expected.st_ino) != (actual.st_dev, actual.st_ino):
                    raise ValueError("Inherited descriptor is not the NAS operation lock")
                self.file = os.fdopen(os.dup(inherited_fd), "a+b")
            else:
                self.file = path.open("a+b")
        except OSError as exc:
            raise CoordinationUnavailable("Operation coordination is unavailable. Check system disk space and access permissions before retrying.") from exc
        try:
            if os.name == "nt":
                import msvcrt
                if self.file.seek(0, 2) == 0:
                    self.file.write(b"\0")
                    self.file.flush()
                self.file.seek(0)
                msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            self.file.close()
            if exc.errno not in (errno.EACCES, errno.EAGAIN):
                raise CoordinationUnavailable("This filesystem cannot provide the required operation lock. Changes have been blocked.") from exc
            raise OperationBusy("Another operation is using the server. Wait for it to finish, then try again.") from exc

    def close(self):
        if not self.file.closed:
            if os.name == "nt":
                import msvcrt
                self.file.seek(0)
                msvcrt.locking(self.file.fileno(), msvcrt.LK_UNLCK, 1)
            self.file.close()


@contextmanager
def _database():
    root = state_dir()
    try:
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        connection = sqlite3.connect(root / "operations.sqlite3", timeout=10)
    except (OSError, sqlite3.Error) as exc:
        raise CoordinationUnavailable("Operation history cannot be opened. Check system disk space and access permissions before retrying.") from exc
    connection.row_factory = sqlite3.Row
    try:
        connection.execute("PRAGMA synchronous=FULL")
        connection.execute("""CREATE TABLE IF NOT EXISTS operations (
            id TEXT PRIMARY KEY, kind TEXT NOT NULL, status TEXT NOT NULL,
            phase TEXT NOT NULL, started_at REAL NOT NULL, updated_at REAL NOT NULL,
            finished_at REAL, error TEXT, result TEXT,
            needs_review INTEGER NOT NULL DEFAULT 0,
            acknowledged_by TEXT, acknowledged_at REAL
        )""")
        connection.execute("CREATE INDEX IF NOT EXISTS operation_kind_time ON operations(kind, started_at DESC)")
        connection.execute("CREATE INDEX IF NOT EXISTS operation_time ON operations(started_at DESC)")
        connection.execute("CREATE INDEX IF NOT EXISTS operation_kind ON operations(kind)")
        yield connection
        connection.commit()
    except sqlite3.Error as exc:
        raise CoordinationUnavailable("Operation history could not be saved or read, so completion cannot be confirmed. Check the system disk and operation history before retrying.") from exc
    finally:
        connection.close()


def _recover(connection):
    # Call only while owning the OS lock: an acquired lock proves no older
    # cooperating worker is still alive, regardless of its age or stored PID.
    now = time.time()
    connection.execute("""UPDATE operations SET status='interrupted',
        error='The worker stopped before recording completion. This operation was not resumed.',
        finished_at=?, updated_at=?,
        needs_review=CASE WHEN kind IN ('storage','setup','settings','shares','backup','backup_schedule','deployment','upgrade') THEN 1 ELSE 0 END
        WHERE status='running'""", (now, now))


def _row(row) -> dict[str, Any]:
    data = dict(row)
    data["needs_review"] = bool(data["needs_review"])
    data["result"] = json.loads(data["result"]) if data["result"] is not None else None
    return data


class Operation:
    def __init__(self, kind: str, *, inherited_fd: int | None = None, operation_id: str | None = None):
        self.lock = _HostLock(inherited_fd)
        self.id = operation_id or uuid.uuid4().hex
        self.kind = kind
        self.deferred = False
        self.pending_failure: str | None = None
        self.closed = False
        self._finish_lock = threading.Lock()
        try:
            from .services.storage_transaction import require_settled
            require_settled()
            with _database() as db:
                _recover(db)
                pending = db.execute("SELECT id FROM operations WHERE needs_review=1 LIMIT 1").fetchone()
                if pending:
                    # Commit crash recovery before reporting the review gate.
                    db.commit()
                    raise RecoveryRequired("A storage or deployment operation was interrupted. Review it in the operation history before making more changes.")
                now = time.time()
                db.execute("INSERT INTO operations (id,kind,status,phase,started_at,updated_at) VALUES (?,?,'running','checking',?,?)", (self.id, kind, now, now))
        except BaseException:
            self.lock.close()
            raise

    def progress(self, phase: str):
        with self._finish_lock:
            if not self.closed:
                with _database() as db:
                    db.execute("UPDATE operations SET phase=?, updated_at=? WHERE id=? AND status='running'", (phase, time.time(), self.id))

    def record_paused_writers(self, writers: dict[str, str]):
        """Publish confirmed container identities while this backup owns the lock."""
        with self._finish_lock:
            if not self.closed:
                with _database() as db:
                    db.execute(
                        "UPDATE operations SET result=? WHERE id=? AND status='running'",
                        (json.dumps({"paused_writers": writers}), self.id),
                    )

    def finish(self, error: str | None = None, result: Any = None):
        with self._finish_lock:
            if self.closed:
                return
            if self.pending_failure:
                error = f"{self.pending_failure}; {error}" if error and error != self.pending_failure else self.pending_failure
            try:
                with _database() as db:
                    now = time.time()
                    db.execute("UPDATE operations SET status=?, phase=?, updated_at=?, finished_at=?, error=?, result=? WHERE id=?", (
                        "failed" if error else "succeeded", "failed" if error else "done", now, now,
                        error, json.dumps(result, ensure_ascii=False) if result is not None else None, self.id,
                    ))
            finally:
                self.closed = True
                self.lock.close()


def current_operation() -> Operation | None:
    return _ACTIVE.get()


def subprocess_lock_options() -> dict[str, Any]:
    """Local child commands retain protection even if their Python parent dies."""
    operation = current_operation()
    if operation and not operation.closed and os.name == "posix":
        return {"pass_fds": (operation.lock.file.fileno(),)}
    return {}


def progress(phase: str):
    operation = current_operation()
    if operation:
        operation.progress(phase)


def note_failure(message: str):
    """Keep a partial failure when a request hands off more work to a thread."""
    operation = current_operation()
    if operation:
        with operation._finish_lock:
            operation.pending_failure = message
            with _database() as db:
                db.execute("UPDATE operations SET error=?,updated_at=? WHERE id=? AND status='running'", (message, time.time(), operation.id))


def serialized(kind: str, *, wait_for_backup_request: bool = False):
    """Guard a synchronous API/service function; nested calls reuse its lock."""
    def decorate(function):
        @functools.wraps(function)
        def guarded(*args, **kwargs):
            if current_operation() is not None:
                return function(*args, **kwargs)
            deadline = time.monotonic() + 15
            while True:
                try:
                    operation = Operation(kind)
                    break
                except OperationBusy:
                    current = operation_history()["current"] if wait_for_backup_request else None
                    if not current or current["kind"] not in ('backup_request','backup_schedule','settings','setup') or time.monotonic() >= deadline:
                        raise
                    time.sleep(0.05)
            token = _ACTIVE.set(operation)
            try:
                result = function(*args, **kwargs)
                if not operation.deferred:
                    proxy_failed = isinstance(result, dict) and result.get("caddy_applied") is False
                    failed = isinstance(result, tuple) and result and result[0] is False
                    failed = failed or isinstance(result, dict) and result.get("ok") is False
                    failed = failed or isinstance(result, int) and not isinstance(result, bool) and result != 0
                    failure = str(result[1]) if isinstance(result, tuple) and failed else ("Operation reported failure" if failed else None)
                    if proxy_failed:
                        failure = str(result.get("caddy") or "Settings were saved, but proxy changes were not applied")
                    operation.finish(error=failure)
                return result
            except BaseException as exc:
                if not operation.deferred:
                    operation.finish(error=str(getattr(exc, "detail", exc)))
                raise
            finally:
                _ACTIVE.reset(token)
        # FastAPI must see evaluated types from the original module, not this
        # decorator's globals when the route uses postponed annotations.
        guarded.__signature__ = inspect.signature(function, eval_str=True)
        return guarded
    return decorate


def start_background(kind: str, target: Callable, args: tuple = (), outcome: Callable | None = None) -> tuple[bool, str]:
    operation = current_operation()
    owned = operation is None
    if operation is not None and operation.deferred:
        return False, "A background operation has already been started for this request"
    if operation is None:
        try:
            operation = Operation(kind)
        except (OperationBusy, RecoveryRequired) as exc:
            return False, str(exc)
    operation.deferred = True

    def worker():
        token = _ACTIVE.set(operation)
        try:
            operation.progress(kind)
            target(*args)
            state = outcome() if outcome else {}
            operation.finish(error=state.get("error"), result=state.get("result", state.get("results")))
        except BaseException as exc:
            operation.finish(error=str(exc))
        finally:
            _ACTIVE.reset(token)

    try:
        with _database() as db:
            db.execute("UPDATE operations SET kind=? WHERE id=?", (kind, operation.id))
        operation.kind = kind
        threading.Thread(target=worker, name=f"nas-{kind}-{operation.id[:8]}", daemon=True).start()
    except BaseException as exc:
        operation.deferred = False
        if owned:
            operation.finish(error=str(exc))
        raise
    return True, operation.id


def latest_operation(kind: str, *, status: str | None = None) -> dict[str, Any] | None:
    with _database() as db:
        # Wall-clock time is for display. This append-only rowid table records
        # creation order even after NTP corrections or equal timestamps.
        query = "SELECT * FROM operations WHERE kind=?"
        parameters = (kind,)
        if status is not None:
            query += " AND status=?"
            parameters += (status,)
        row = db.execute(query + " ORDER BY rowid DESC LIMIT 1", parameters).fetchone()
        return _row(row) if row else None


def read_operation(identifier: str) -> dict[str, Any] | None:
    operation_history()  # Recover interrupted workers before reporting success/status.
    with _database() as db:
        row = db.execute("SELECT * FROM operations WHERE id=?", (identifier,)).fetchone()
        return _row(row) if row else None


def operation_history(limit: int = 25) -> dict[str, Any]:
    held = None
    try:
        held = _HostLock()
    except OperationBusy:
        pass
    try:
        with _database() as db:
            if held:
                _recover(db)
            records = [_row(row) for row in db.execute("SELECT * FROM operations ORDER BY rowid DESC LIMIT ?", (max(1, min(limit, 100)),))]
            reviews = [_row(row) for row in db.execute("SELECT * FROM operations WHERE needs_review=1 ORDER BY rowid DESC")]
            current = db.execute("SELECT * FROM operations WHERE status='running' ORDER BY rowid DESC LIMIT 1").fetchone()
            return {"busy": held is None, "current": _row(current) if current else None, "needs_review": reviews, "items": records}
    finally:
        if held:
            held.close()


def acknowledge_interruption(operation_id: str, username: str):
    held = _HostLock()
    try:
        from .services.storage_transaction import require_settled
        require_settled()
        with _database() as db:
            _recover(db)
            updated = db.execute("UPDATE operations SET needs_review=0, acknowledged_by=?, acknowledged_at=? WHERE id=? AND status='interrupted' AND needs_review=1", (username, time.time(), operation_id))
            if updated.rowcount != 1:
                raise ValueError("Interrupted operation was not found or was already reviewed")
    finally:
        held.close()


def register_external_operation(kind: str, inherited_fd: int, operation_id: str | None = None) -> str:
    if operation_id is not None and uuid.UUID(hex=operation_id).hex != operation_id:
        raise ValueError("Invalid external operation ID")
    operation = Operation(kind, inherited_fd=inherited_fd, operation_id=operation_id)
    operation.lock.close()  # The installer parent retains the same locked description.
    return operation.id


def finish_external_operation(operation_id: str, inherited_fd: int, error: str | None = None, rollback: str | None = None):
    held = _HostLock(inherited_fd)
    try:
        with _database() as db:
            now = time.time()
            uncertain = rollback == "unconfirmed"
            status = "interrupted" if uncertain else "failed" if error else "succeeded"
            result = json.dumps({"rollback": rollback}) if rollback else None
            updated = db.execute("""UPDATE operations SET status=?,phase=?,error=?,updated_at=?,finished_at=?,
                result=?,needs_review=? WHERE id=? AND status='running'""",
                (status, "done" if status == "succeeded" else status, error, now, now, result, int(uncertain), operation_id))
            if updated.rowcount != 1:
                raise ValueError("External operation is not active")
    finally:
        held.close()


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Installer operation journal (inherited lock required)")
    commands = parser.add_subparsers(dest="command", required=True)
    start = commands.add_parser("external-start")
    start.add_argument("--kind", choices=["upgrade"], required=True)
    start.add_argument("--fd", type=int, required=True)
    start.add_argument("--id")
    finish = commands.add_parser("external-finish")
    finish.add_argument("--id", required=True)
    finish.add_argument("--fd", type=int, required=True)
    finish.add_argument("--error")
    finish.add_argument("--rollback", choices=["not_started", "restored", "unconfirmed"])
    arguments = parser.parse_args()
    if arguments.command == "external-start":
        print(register_external_operation(arguments.kind, arguments.fd, arguments.id))
    else:
        finish_external_operation(arguments.id, arguments.fd, arguments.error, arguments.rollback)
