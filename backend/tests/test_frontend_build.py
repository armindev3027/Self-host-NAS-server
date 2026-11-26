"""Network fallback uses the same lockfile and propagates final/build failures."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import pytest


@pytest.fixture
def executable_directory(tmp_path):
    # Docker's /tmp tmpfs deliberately has noexec. Keep executable shims in
    # a private, cleaned directory on the disposable container overlay.
    with tempfile.TemporaryDirectory(prefix='nas-build-',dir='/var/tmp' if os.name=='posix' else None) as directory:
        yield Path(directory)


@pytest.mark.skipif(not shutil.which('sh'),reason='POSIX installer build helper')
@pytest.mark.parametrize('mode,expected',[('retry',0),('offline',7),('typecheck',8)])
def test_bounded_build_download_retry(executable_directory,mode,expected):
    tmp_path=executable_directory
    npm=tmp_path/'npm'
    npm.write_text('''#!/bin/sh
printf '%s|%s\\n' "$*" "${NODE_OPTIONS:-}" >> "$NAS_BUILD_TEST_LOG"
case "$1" in
ci)
 if [ "$NAS_BUILD_TEST_MODE" = offline ]; then exit 7; fi
 if [ "$NAS_BUILD_TEST_MODE" = retry ] && [ ! -e "$NAS_BUILD_TEST_MARKER" ]; then touch "$NAS_BUILD_TEST_MARKER"; exit 7; fi
 ;;
run) if [ "$NAS_BUILD_TEST_MODE" = typecheck ] && [ "$2" = typecheck ]; then exit 8; fi ;;
esac
''')
    npm.chmod(0o755)
    log=tmp_path/'commands'
    env={**os.environ,'PATH':str(tmp_path)+os.pathsep+os.environ['PATH'],'NAS_BUILD_TEST_LOG':str(log),'NAS_BUILD_TEST_MARKER':str(tmp_path/'retried'),'NAS_BUILD_TEST_MODE':mode}
    script=Path(__file__).resolve().parents[2]/'scripts/build_frontend.sh'
    result=subprocess.run(['sh',str(script)],cwd=tmp_path,env=env,capture_output=True)
    assert result.returncode==expected
    lines=log.read_text().splitlines()
    ci=[line for line in lines if line.startswith('ci ')]
    assert len(ci)==(1 if mode=='typecheck' else 2)
    assert all('--fetch-timeout=30000' in line and '--fetch-retries=1' in line for line in ci)
    if mode!='typecheck': assert '--no-network-family-autoselection' in ci[1]
    if expected: assert not any(line.startswith('run build') for line in lines)
