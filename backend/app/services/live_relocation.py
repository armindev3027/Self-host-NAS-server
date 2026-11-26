"""Plan dependent path changes before an offline live-pool copy; publish once."""
from __future__ import annotations

import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path

from ..config import HubConfig
from .atomic_file import replace_bytes
from .runner import run_cmd
from .samba_manager import get_smb_conf_path

MIGRATED_FOLDERS = ("CloudData", "appdata", "immich", "_Local_Safety_Snapshots")


@dataclass
class Relocation:
    path: Path
    before: bytes | None
    after: bytes
    shares: list
    watches: list
    applied: bool = False


def plan_relocation(cfg: HubConfig, old: str, new: str) -> Relocation:
    source, destination = Path(old).resolve(), Path(new).resolve()
    def mapped(raw: str) -> str:
        if not raw:
            return raw
        original, resolved = Path(os.path.abspath(raw)), Path(raw).resolve()
        if original.is_relative_to(source) and not resolved.is_relative_to(source):
            raise ValueError("A live-pool share redirects outside the pool; review that link before migration")
        if not resolved.is_relative_to(source):
            return raw
        relative = resolved.relative_to(source)
        if not relative.parts or relative.parts[0] not in MIGRATED_FOLDERS:
            raise ValueError(f"A share or watched folder is outside the managed copy scope: {raw}. Copy it separately and review its path before migration")
        return str(destination / relative)
    path = get_smb_conf_path()
    before = path.read_bytes() if path.is_file() else None
    text = before.decode("utf-8") if before is not None else ""
    output = []
    section = ""
    for line in text.splitlines(keepends=True):
        header = re.fullmatch(r"\s*\[([^]]+)\]\s*", line.strip())
        if header:
            section = header.group(1).casefold()
        match = re.match(r"^(\s*path\s*=\s*)([^\r\n]*)(\r?\n)?$", line, re.I)
        if section and section != "global" and match:
            line = match.group(1) + mapped(match.group(2).strip()) + (match.group(3) or "")
        output.append(line)
    shares = [share.model_copy(update={"path": mapped(share.path)}) for share in cfg.modules.samba.shares]
    watches = [watch.model_copy(update={"path": mapped(watch.path)}) for watch in cfg.storage.custom_watch_dirs]
    return Relocation(path, before, "".join(output).encode("utf-8"), shares, watches)


def validate_relocation(plan: Relocation) -> None:
    current = plan.path.read_bytes() if plan.path.is_file() else None
    if current != plan.before:
        raise ValueError("Samba configuration changed during the copy; no live role was switched")
    if plan.before is not None and plan.after != plan.before:
        fd, name = tempfile.mkstemp(prefix=".smb-relocation-", suffix=".conf", dir=plan.path.parent)
        temporary = Path(name)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(plan.after)
            checked = run_cmd(["testparm", "-s", str(temporary)], timeout=10)
            if checked.returncode:
                raise ValueError(checked.stderr.strip() or "The relocated Samba configuration is invalid")
        finally:
            temporary.unlink(missing_ok=True)


def apply_relocation(cfg: HubConfig, plan: Relocation) -> None:
    # Kept for callers which explicitly manage rollback. Storage-role API
    # publication uses the durable multi-file transaction instead.
    validate_relocation(plan)
    if plan.before is not None and plan.after != plan.before:
        replace_bytes(plan.path, plan.after, plan.path.stat().st_mode & 0o777)
        plan.applied = True
    # Do not restart Samba: it was required to be inactive during the copy.
    cfg.modules.samba.shares = plan.shares
    cfg.storage.custom_watch_dirs = plan.watches


def rollback_relocation(plan: Relocation) -> None:
    if not plan.applied:
        return
    current = plan.path.read_bytes() if plan.path.is_file() else None
    if current != plan.after:
        raise RuntimeError("Samba changed outside the operation; runtime paths require owner review")
    if plan.before is not None:
        replace_bytes(plan.path, plan.before, plan.path.stat().st_mode & 0o777)
    plan.applied = False
