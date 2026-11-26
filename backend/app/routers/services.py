"""Docker containers and host systemd unit control routes."""

from __future__ import annotations

import os
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from ..config import load_config
from ..deps import require_auth, require_csrf, require_owner
from ..operations import serialized
from ..services.docker_service import (
    control_container,
    control_systemd_unit,
    get_container_logs,
    list_containers,
    list_systemd_units,
)
from ..services.stack_orchestrator import (
    cleanup_system_space,
    get_deploy_status,
    inspect_stack_ownership,
    trigger_reconcile_stacks,
    trigger_update_containers,
)

router = APIRouter(prefix="/api/services", tags=["services"], dependencies=[Depends(require_auth)])


class ReconcileRequest(BaseModel):
    force_hub_manage: bool = False


def _service_units(cfg) -> list[str]:
    units = list(cfg.system_units)
    if cfg.modules.mirror_backup.enabled and cfg.modules.mirror_backup.timer_unit not in units:
        units.append(cfg.modules.mirror_backup.timer_unit)
    sys_dir = Path(os.environ.get("SELFHOST_NAS_SYSTEMD_DIR", "/etc/systemd/system"))
    if (sys_dir / "selfhost-nas-proxy.service").is_file() and "selfhost-nas-proxy.service" not in units:
        units.append("selfhost-nas-proxy.service")
    return units


@router.get("/list")
def get_services() -> dict:
    cfg = load_config()
    units = _service_units(cfg)
    return {
        "containers": list_containers(cfg),
        "units": list_systemd_units(units),
        "stack_ownership": inspect_stack_ownership(cfg),
        "deploy": get_deploy_status(),
    }


@router.get("/deploy-status")
def read_deploy_status() -> dict:
    return get_deploy_status()


@router.post("/reconcile", dependencies=[Depends(require_csrf), Depends(require_owner)])
@serialized("deployment")
def trigger_reconcile(body: ReconcileRequest | None = None) -> dict:
    cfg = load_config()
    ok, msg = trigger_reconcile_stacks(cfg, force_hub_manage=bool(body and body.force_hub_manage))
    if not ok:
        raise HTTPException(status_code=409, detail=msg)
    return {"ok": True, "message": msg}


@router.post("/update-stacks", dependencies=[Depends(require_csrf), Depends(require_owner)])
@serialized("deployment")
def update_stacks() -> dict:
    cfg = load_config()
    ok, msg = trigger_update_containers(cfg)
    if not ok:
        raise HTTPException(status_code=409, detail=msg)
    return {"ok": True, "message": msg}


@router.post("/cleanup-system", dependencies=[Depends(require_csrf), Depends(require_owner)])
@serialized("maintenance")
def cleanup_system() -> dict:
    ok, msg = cleanup_system_space()
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"ok": True, "message": msg}


@router.get("/container/{name}/logs", dependencies=[Depends(require_owner)])
def read_container_logs(name: str, lines: int = 120) -> dict:
    return {"name": name, "lines": get_container_logs(name, lines=lines).splitlines()}


@router.post("/container/{name}/{action}", dependencies=[Depends(require_csrf), Depends(require_owner)])
@serialized("service")
def mutate_container(name: str, action: str) -> dict:
    ok, msg = control_container(name, action)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"ok": True, "message": msg}


@router.post("/unit/{unit}/{action}", dependencies=[Depends(require_csrf), Depends(require_owner)])
@serialized("service")
def mutate_unit(unit: str, action: str) -> dict:
    cfg = load_config()
    allowlist = _service_units(cfg)
    if unit == "selfhost-nas-proxy.service" and action == "stop":
        raise HTTPException(status_code=400, detail="Stopping the management proxy from the dashboard would cut off your connection; use restart instead")
    ok, msg = control_systemd_unit(unit, action, allowlist)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"ok": True, "message": msg}
