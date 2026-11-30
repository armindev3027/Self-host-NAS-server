"""Docker containers and host systemd unit control routes."""

from __future__ import annotations

import os
import json
import sys
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from ..config import load_config
from ..deps import require_auth, require_csrf, require_owner
from ..operations import serialized
from ..services.runner import run_cmd
from ..services import hub_upgrade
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


class HubUpgradeRequest(BaseModel, extra="forbid"):
    version: str
    manifest_sha256: str
    confirmed: bool = False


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


@router.get("/readiness", dependencies=[Depends(require_owner)])
def get_host_readiness() -> dict:
    script = Path(__file__).resolve().parents[3] / "scripts" / "install_check.py"
    result = run_cmd([sys.executable, "-B", str(script), "--json"], timeout=60)
    try:
        report = json.loads(result.stdout)
        if result.returncode not in (0, 1) or not isinstance(report, dict) or report.get("read_only") is not True:
            raise ValueError()
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=503, detail="Host readiness could not be checked. Try again or run install.sh --diagnose on the host.") from exc
    return report


@router.get("/hub-upgrade", dependencies=[Depends(require_owner)])
def get_hub_upgrade_status() -> dict:
    try:
        return {"installed_version": hub_upgrade.installed_version(), "job": hub_upgrade.upgrade_status()}
    except hub_upgrade.UpgradeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get("/hub-upgrade/plan", dependencies=[Depends(require_owner)])
def get_hub_upgrade_plan() -> dict:
    return hub_upgrade.upgrade_plan()


@router.post("/hub-upgrade", status_code=202, dependencies=[Depends(require_owner), Depends(require_csrf)])
def apply_hub_upgrade(body: HubUpgradeRequest) -> dict:
    if not body.confirmed:
        raise HTTPException(status_code=400, detail="Explicit confirmation is required for a Hub upgrade.")
    try:
        return hub_upgrade.start_upgrade(body.version, body.manifest_sha256)
    except hub_upgrade.UpgradeError as exc:
        raise HTTPException(status_code=503 if str(exc) == "launch_unconfirmed" else 409, detail=str(exc)) from exc


@router.post("/hub-upgrade/{job}/cancel", status_code=202, dependencies=[Depends(require_owner), Depends(require_csrf)])
def cancel_hub_upgrade(job: str) -> dict:
    try:
        return hub_upgrade.cancel_upgrade(job)
    except hub_upgrade.UpgradeError as exc:
        status = {"no_matching_upgrade": 404, "status_unavailable": 503}.get(str(exc), 409)
        raise HTTPException(status_code=status, detail=str(exc)) from exc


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
