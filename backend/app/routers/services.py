"""Docker containers and host systemd unit control routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from ..config import load_config
from ..deps import require_auth, require_csrf
from ..services.docker_service import (
    control_container,
    control_systemd_unit,
    get_container_logs,
    list_containers,
    list_systemd_units,
)

router = APIRouter(prefix="/api/services", tags=["services"], dependencies=[Depends(require_auth)])


@router.get("/list")
def get_services() -> dict:
    cfg = load_config()
    units = list(cfg.system_units)
    if cfg.modules.mirror_backup.enabled and cfg.modules.mirror_backup.timer_unit not in units:
        units.append(cfg.modules.mirror_backup.timer_unit)
    return {
        "containers": list_containers(cfg),
        "units": list_systemd_units(units),
    }


@router.get("/container/{name}/logs")
def read_container_logs(name: str, lines: int = 120) -> dict:
    return {"name": name, "lines": get_container_logs(name, lines=lines).splitlines()}


@router.post("/container/{name}/{action}", dependencies=[Depends(require_csrf)])
def mutate_container(name: str, action: str) -> dict:
    ok, msg = control_container(name, action)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"ok": True, "message": msg}


@router.post("/unit/{unit}/{action}", dependencies=[Depends(require_csrf)])
def mutate_unit(unit: str, action: str) -> dict:
    cfg = load_config()
    allowlist = list(cfg.system_units)
    if cfg.modules.mirror_backup.enabled:
        allowlist.append(cfg.modules.mirror_backup.timer_unit)
    ok, msg = control_systemd_unit(unit, action, allowlist)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"ok": True, "message": msg}
