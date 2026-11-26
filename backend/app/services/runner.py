"""Safe subprocess command wrapper without shell execution."""

from __future__ import annotations

import subprocess
from ..operations import subprocess_lock_options
from dataclasses import dataclass


@dataclass
class CmdResult:
    returncode: int
    stdout: str
    stderr: str


def run_cmd(args: list[str], timeout: int = 15, input_text: str | None = None) -> CmdResult:
    try:
        proc = subprocess.run(
            args,
            shell=False,
            input=input_text,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            **subprocess_lock_options(),
        )
        return CmdResult(proc.returncode, proc.stdout, proc.stderr)
    except FileNotFoundError as exc:
        return CmdResult(127, "", str(exc))
    except subprocess.TimeoutExpired:
        return CmdResult(124, "", f"Timed out after {timeout}s")
