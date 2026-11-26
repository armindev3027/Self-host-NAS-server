import os
import subprocess
import sys
import time

import pytest

from app.services.monitored_command import run_monitored


def test_monitor_captures_bounded_output_and_rechecks_safety():
    checks = []
    result = run_monitored([sys.executable, "-c", "import sys; sys.stdout.write('x'*200000); sys.stderr.write('warning')"], lambda: checks.append(True))
    assert result.returncode == 0 and len(result.stdout) == 65536
    assert result.stderr == "warning" and len(checks) >= 2


def test_lost_capacity_stops_a_running_copy():
    checks = 0
    def check():
        nonlocal checks
        checks += 1
        if checks >= 3:
            raise ValueError("space exhausted")
    with pytest.raises(ValueError, match="space exhausted"):
        run_monitored([sys.executable, "-c", "import time; time.sleep(60)"], check)


@pytest.mark.skipif(os.name != "posix", reason="Linux process group cleanup")
def test_timeout_stops_forked_writers_too(tmp_path):
    marker = tmp_path / "child-wrote-after-failure"
    code = "import subprocess,sys,time; subprocess.Popen([sys.executable,'-c',sys.argv[1]]); time.sleep(60)"
    child = f"import time; from pathlib import Path; time.sleep(1); Path({str(marker)!r}).write_text('unsafe late write')"
    with pytest.raises(subprocess.TimeoutExpired):
        run_monitored([sys.executable, "-c", code, child], lambda: None, timeout=0.3)
    time.sleep(1.1)
    assert not marker.exists()
