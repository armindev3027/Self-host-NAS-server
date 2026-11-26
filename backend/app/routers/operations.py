"""Authenticated operation history and explicit owner acknowledgement of crashes."""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from ..config import find_admin, load_config
from ..deps import require_auth, require_csrf
from ..operations import acknowledge_interruption, operation_history, read_operation
from ..services.storage_transaction import public_status

router = APIRouter(prefix="/api/operations", tags=["operations"], dependencies=[Depends(require_auth)])


@router.get("")
def read_operations() -> dict:
    return {**operation_history(), 'storage_recovery': public_status()}


@router.get("/{operation_id}")
def get_operation(operation_id: str) -> dict:
    result = read_operation(operation_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Operation was not found")
    return result


class AcknowledgeRequest(BaseModel):
    confirmed: bool = False


@router.post("/{operation_id}/acknowledge", dependencies=[Depends(require_csrf)])
def acknowledge_operation(operation_id: str, body: AcknowledgeRequest, user: str = Depends(require_auth)) -> dict:
    admin = find_admin(load_config(), user)
    if not admin or admin.role != "owner":
        raise HTTPException(status_code=403, detail="Only the owner can review interrupted storage or deployment operations")
    if not body.confirmed:
        raise HTTPException(status_code=400, detail="Confirm that the interrupted operation has been reviewed")
    try:
        acknowledge_interruption(operation_id, user)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"ok": True}
