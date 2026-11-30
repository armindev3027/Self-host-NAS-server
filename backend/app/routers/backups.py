"""Backup mirror status, trigger, verify, schedule, and restore guide routes."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field, SecretStr

from ..config import find_admin, load_config
from ..deps import require_auth, require_csrf, require_owner
from ..operations import serialized, start_background
from ..services.external_backup import create_external, preview_external, restore_external, verify_external
from ..services import encrypted_backup
from ..services.verified_transfer import TransferError, build_transfer_plan
from ..services.backup_service import (
    get_local_snapshot_root,
    render_restore_readme,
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


class ExternalRequest(BaseModel):
    parent: str = Field(default="", max_length=4096)
    name: str = Field(default="NAS-Backup", min_length=1, max_length=64)
    source: str = Field(default="", max_length=4096)
    version: str = Field(default="", max_length=64)
    confirmed: bool = False
    confirmed_plaintext: bool = False
    encrypted: bool = False
    password: SecretStr | None = Field(default=None, repr=False)
    password_confirm: SecretStr | None = Field(default=None, repr=False)
    confirmed_key_saved: bool = False
    files_only: bool = False


def _backup_password(body: ExternalRequest) -> str:
    try:
        return encrypted_backup.password_value(body.password.get_secret_value() if body.password else '')
    except TransferError as error:
        raise HTTPException(status_code=400,detail=str(error)) from error


def _external_owner(user: str):
    cfg = load_config()
    admin = find_admin(cfg, user)
    if not admin or admin.role != "owner":
        raise HTTPException(status_code=403, detail="Only the owner can export or recover external backups")
    return cfg


@router.post("/external/preview", dependencies=[Depends(require_csrf), Depends(require_owner)])
def external_preview(body: ExternalRequest, user: str = Depends(require_auth)) -> dict:
    cfg = _external_owner(user)
    try:
        if body.encrypted:
            plan = (encrypted_backup.preview_encrypted_restore(cfg, body.source, body.parent, body.name, _backup_password(body))
                    if body.source else encrypted_backup.preview_encrypted(cfg,body.parent,body.name,files_only=body.files_only))
            return {key:value for key,value in plan.items() if not key.startswith('_') and key!='entries'}
        if body.source:
            verified = verify_external(Path(body.source))
            plan = build_transfer_plan(cfg, body.source, body.parent, body.name, allow_stopped_containers=True)
            return {**{k: v for k, v in plan.items() if not k.startswith("_") and k != "entries"}, **verified, "staged_only": True}
        return {k: v for k, v in preview_external(cfg, body.parent, body.name, files_only=body.files_only).items() if not k.startswith("_")}
    except TransferError as exc:
        return JSONResponse(status_code=400, content={"code": exc.code, "detail": str(exc)})
    except (ValueError, OSError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/external/start", dependencies=[Depends(require_csrf), Depends(require_owner)])
@serialized("external_backup")
def external_start(body: ExternalRequest, user: str = Depends(require_auth)) -> dict:
    cfg = _external_owner(user)
    if not body.confirmed or not body.version:
        raise HTTPException(status_code=400, detail="Inspect and confirm the backup or staged recovery first")
    password = ''
    if body.encrypted:
        password = _backup_password(body)
        if not body.source and (not body.confirmed_key_saved or not body.password_confirm or password!=body.password_confirm.get_secret_value()):
            raise HTTPException(status_code=400, detail="Confirm the backup passphrase twice and keep a separate safe copy; it cannot be recovered by the NAS")
    elif body.password or body.password_confirm:
        raise HTTPException(status_code=400, detail="Select encrypted backup before entering a backup passphrase")
    elif not body.source and not body.confirmed_plaintext:
        raise HTTPException(status_code=400, detail="Explicitly acknowledge the unencrypted export first")
    result = {}

    def worker():
        nonlocal password
        try:
            if body.encrypted:
                if body.source:
                    result.update(encrypted_backup.restore_encrypted(cfg,body.source,body.parent,body.name,body.version,password))
                else:
                    result.update(encrypted_backup.create_encrypted(cfg,body.parent,body.name,body.version,password,files_only=body.files_only))
            elif body.source:
                result.update(restore_external(cfg, body.source, body.parent, body.name, body.version))
            else:
                result.update(create_external(cfg, body.parent, body.name, body.version, files_only=body.files_only))
        finally:
            password = ''
            body.password = body.password_confirm = None

    ok, identifier = start_background("external_restore" if body.source else "external_backup", worker, outcome=lambda: {"result": result})
    if not ok:
        raise HTTPException(status_code=409, detail=identifier)
    return {"ok": True, "operation_id": identifier}


@router.post("/external/verify", dependencies=[Depends(require_csrf), Depends(require_owner)])
@serialized("verification")
def external_verify(body: ExternalRequest, user: str = Depends(require_auth)) -> dict:
    cfg = _external_owner(user)
    try:
        if body.encrypted:
            inspected=encrypted_backup.inspect_encrypted(cfg,body.source,_backup_password(body))
            return {'verified':True,'encrypted':True,'files':len(inspected['files']),
                    'database_included':bool(inspected['metadata'].get('database')),
                    'backup_coverage':inspected['backup_coverage']}
        return verify_external(Path(body.source))
    except (ValueError, OSError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class ScheduleRequest(BaseModel):
    enabled: bool = True
    mode: Literal["5x", "1x"] = "5x"
    times: list[str] = Field(default_factory=lambda: ["02:00", "07:00", "12:00", "17:00", "22:00"])
    single_time: str = "02:00"


@router.get("/summary")
def backup_summary() -> dict:
    return get_backup_summary(load_config())


@router.post("/run-now", dependencies=[Depends(require_csrf), Depends(require_owner)])
def run_backup_now() -> dict:
    ok, msg = trigger_backup_run(load_config())
    if not ok:
        raise HTTPException(status_code=409, detail=msg)
    return {"ok": True, "message": msg}


@router.post("/local-snapshot", dependencies=[Depends(require_csrf), Depends(require_owner)])
@serialized("snapshot")
def create_local_snapshot() -> dict:
    ok, msg = run_local_db_config_snapshot(load_config())
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"ok": True, "message": msg}


@router.post("/verify", dependencies=[Depends(require_csrf), Depends(require_owner)])
@serialized("verification")
def verify_backup(body: VerifyRequest) -> dict:
    ok, msg = trigger_verify(load_config(), deep=body.deep)
    if not ok:
        raise HTTPException(status_code=409, detail=msg)
    return {"ok": True, "message": msg}


@router.post("/schedule", dependencies=[Depends(require_csrf), Depends(require_owner)])
@serialized("settings")
def save_schedule(body: ScheduleRequest) -> dict:
    ok, msg = update_schedule(body.enabled, body.mode, body.times, body.single_time)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"ok": True, "message": msg}


@router.post("/prune-deleted", dependencies=[Depends(require_csrf), Depends(require_owner)])
@serialized("maintenance")
def prune_deleted() -> dict:
    ok, msg = prune_deleted_now(load_config())
    return {"ok": ok, "message": msg}


@router.get("/readme")
def get_readme(download: bool = False):
    cfg = load_config()
    readme_file = get_local_snapshot_root(cfg) / "README_RESTORE.txt"
    txt = render_restore_readme(cfg)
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


@router.post("/restore-archive", dependencies=[Depends(require_csrf), Depends(require_owner)])
@serialized("restore")
def restore_archived_file(body: RestoreArchiveRequest) -> dict:
    cfg = load_config()
    ok, msg, dest = restore_archive_entry(cfg, body.category, body.date, body.rel_path, body.mode)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"ok": True, "message": msg, "dest": dest}


@router.get("/download/{kind}/{filename}", dependencies=[Depends(require_owner)])
def download_backup_file(kind: str, filename: str):
    cfg = load_config()
    path = resolve_safe_backup_download(cfg, kind, filename)
    if not path:
        raise HTTPException(status_code=404, detail="Backup file not found")
    return FileResponse(path, filename=path.name, media_type="application/gzip")
