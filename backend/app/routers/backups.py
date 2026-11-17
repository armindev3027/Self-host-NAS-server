"""Backup mirror status, trigger, verify, schedule, and restore guide routes."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from ..config import load_config
from ..deps import require_auth, require_csrf
from ..services.backup_service import (
    get_backup_summary,
    prune_deleted_now,
    trigger_backup_run,
    trigger_verify,
    update_schedule,
)

router = APIRouter(prefix="/api/backups", tags=["backups"], dependencies=[Depends(require_auth)])


class VerifyRequest(BaseModel):
    deep: bool = False


class ScheduleRequest(BaseModel):
    enabled: bool = True
    mode: Literal["5x", "1x"] = "5x"
    times: list[str] = Field(default_factory=lambda: ["02:00", "07:00", "12:00", "17:00", "22:00"])
    single_time: str = "02:00"


@router.get("/summary")
def backup_summary() -> dict:
    return get_backup_summary(load_config())


@router.post("/run-now", dependencies=[Depends(require_csrf)])
def run_backup_now() -> dict:
    ok, msg = trigger_backup_run(load_config())
    if not ok:
        raise HTTPException(status_code=409, detail=msg)
    return {"ok": True, "message": msg}


@router.post("/verify", dependencies=[Depends(require_csrf)])
def verify_backup(body: VerifyRequest) -> dict:
    ok, msg = trigger_verify(load_config(), deep=body.deep)
    if not ok:
        raise HTTPException(status_code=409, detail=msg)
    return {"ok": True, "message": msg}


@router.post("/schedule", dependencies=[Depends(require_csrf)])
def save_schedule(body: ScheduleRequest) -> dict:
    ok, msg = update_schedule(body.enabled, body.mode, body.times, body.single_time)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"ok": True, "message": msg}


@router.post("/prune-deleted", dependencies=[Depends(require_csrf)])
def prune_deleted() -> dict:
    ok, msg = prune_deleted_now(load_config())
    return {"ok": ok, "message": msg}


@router.get("/readme")
def get_readme(download: bool = False):
    cfg = load_config()
    readme_file = Path(cfg.modules.mirror_backup.backup_root) / "README_RESTORE.txt"
    if not readme_file.is_file():
        raise HTTPException(status_code=404, detail="README_RESTORE.txt not found")
    txt = readme_file.read_text(encoding="utf-8", errors="replace")
    if download:
        return PlainTextResponse(
            txt,
            headers={"Content-Disposition": 'attachment; filename="README_RESTORE.txt"'},
        )
    return {"ok": True, "path": str(readme_file), "text": txt}
