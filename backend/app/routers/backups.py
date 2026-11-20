"""Backup mirror status, trigger, verify, schedule, and restore guide routes."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, PlainTextResponse
from pydantic import BaseModel, Field

from ..config import load_config
from ..deps import require_auth, require_csrf
from ..services.backup_service import (
    ensure_restore_readme,
    get_backup_summary,
    list_archive_entries,
    prune_deleted_now,
    resolve_safe_backup_download,
    restore_archive_entry,
    run_local_db_config_snapshot,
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


@router.post("/local-snapshot", dependencies=[Depends(require_csrf)])
def create_local_snapshot() -> dict:
    ok, msg = run_local_db_config_snapshot(load_config())
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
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
    try:
        readme_file = ensure_restore_readme(cfg)
    except (FileNotFoundError, OSError):
        raise HTTPException(status_code=404, detail="Backup root is not configured")
    txt = readme_file.read_text(encoding="utf-8", errors="replace")
    if download:
        return PlainTextResponse(
            txt,
            headers={"Content-Disposition": 'attachment; filename="README_RESTORE.txt"'},
        )
    return {"ok": True, "path": str(readme_file), "text": txt}


class RestoreArchiveRequest(BaseModel):
    category: Literal["Immich", "CloudData", "PC_Data"]
    date: str
    rel_path: str
    mode: Literal["restored_folder", "original"] = "restored_folder"


@router.get("/archive-items")
def browse_archive_items(category: str, date: str) -> dict:
    cfg = load_config()
    items = list_archive_entries(cfg, category, date)
    return {"category": category, "date": date, "items": items}


@router.post("/restore-archive", dependencies=[Depends(require_csrf)])
def restore_archived_file(body: RestoreArchiveRequest) -> dict:
    cfg = load_config()
    ok, msg, dest = restore_archive_entry(cfg, body.category, body.date, body.rel_path, body.mode)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"ok": True, "message": msg, "dest": dest}


@router.get("/download/{kind}/{filename}")
def download_backup_file(kind: str, filename: str):
    cfg = load_config()
    path = resolve_safe_backup_download(cfg, kind, filename)
    if not path:
        raise HTTPException(status_code=404, detail="Backup file not found")
    return FileResponse(path, filename=path.name, media_type="application/gzip")
