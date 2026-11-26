"""Bounded command output, periodic safety checks and whole-process-group stop."""
import os
import signal
import subprocess
import threading
import time

from ..operations import subprocess_lock_options
from .runner import CmdResult


def run_monitored(args: list[str], check, timeout: float = 3600, *, env: dict | None = None, stdout_consumer=None, extra_fds=()) -> CmdResult:
    check()
    options = subprocess_lock_options()
    if extra_fds:
        options['pass_fds'] = tuple(dict.fromkeys((*options.get('pass_fds', ()), *extra_fds)))
    process = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               start_new_session=os.name == "posix", env=env, **options)
    output, errors = bytearray(), bytearray()
    consumer_errors = []
    def drain(stream, tail):
        for block in iter(lambda: stream.read(4096), b""):
            tail.extend(block)
            del tail[:-65536]
            if stream is process.stdout and stdout_consumer is not None and not consumer_errors:
                try:
                    stdout_consumer(block)
                except Exception as error:
                    consumer_errors.append(error)
    threads = [threading.Thread(target=drain, args=(stream, tail), daemon=True)
               for stream, tail in ((process.stdout, output), (process.stderr, errors))]
    for thread in threads:
        thread.start()
    deadline = time.monotonic() + timeout
    try:
        while process.poll() is None:
            if consumer_errors:
                raise consumer_errors[0]
            check()
            if time.monotonic() >= deadline:
                raise subprocess.TimeoutExpired(args, timeout)
            time.sleep(0.25)
        for thread in threads:
            thread.join(timeout=5)
        if any(thread.is_alive() for thread in threads):
            raise RuntimeError("Command children kept output streams open after the parent exited")
        if consumer_errors:
            raise consumer_errors[0]
        check()
        return CmdResult(process.returncode, output.decode("utf-8", errors="replace"), errors.decode("utf-8", errors="replace"))
    finally:
        # Local rsync forks receiver/generator children. Killing only the
        # parent would leave a writer alive after reporting a failed operation.
        needs_stop = process.returncode is None or any(thread.is_alive() for thread in threads)
        if needs_stop and os.name == "posix":
            try:
                os.killpg(process.pid, signal.SIGTERM)
                # Reap only after the group is killed, so the parent's PID
                # cannot be recycled while we still address its process group.
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        elif needs_stop:
            process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            if os.name == "posix":
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            else:
                process.kill()
            process.wait(timeout=5)
        for thread in threads:
            thread.join(timeout=5)
        process.stdout.close()
        process.stderr.close()
