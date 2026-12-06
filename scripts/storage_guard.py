#!/usr/bin/env python3
"""Read-only systemd startup guard; verify real mounts, UUIDs and headroom."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.config import load_config
from app.operations import CoordinationUnavailable, operation_history
from app.services.capacity_guard import require_capacity
from app.services.protected_storage import filesystem_location, registered_pool_roles, storage_pool_available, unregistered_pool_roles
from app.services.storage_transaction import require_settled, StorageRecoveryError


def check_storage(cfg, role):
    require_settled()
    if operation_history()["needs_review"]:
        raise ValueError("An interrupted operation requires owner review; data writers remain stopped while management stays available")
    pending = unregistered_pool_roles(cfg)
    if pending:
        raise ValueError(f"Confirm the original disks in Storage before starting data services: {', '.join(pending)}")
    if not cfg.app.wizard_completed and not any((cfg.storage.live_filesystem_uuid,cfg.storage.pc_data_filesystem_uuid,cfg.storage.backup_filesystem_uuid)):
        return  # Initial setup and the control plane must remain reachable.
    roles = ["live"]
    if role in ("samba", "mirror") and cfg.storage.pc_data_path:
        roles.append("pc_data")
    if role == "mirror":
        if not cfg.modules.mirror_backup.enabled:
            return
        roles.append("backup")
    require_capacity(cfg, Path("/"))
    # A configured secondary pool may hold Samba shares or a container bind
    # mount. If it is missing, a plain directory on the OS disk is unsafe.
    for name in dict.fromkeys([*roles, *registered_pool_roles(cfg)]):
        raw = getattr(cfg.storage, f"{name}_path")
        if not raw or not storage_pool_available(raw, single_disk=name == "live" and cfg.storage.single_disk_mode):
            raise ValueError(f"Storage unavailable at startup: {name}. Reconnect and mount the original disk")
        location = filesystem_location(raw)
        expected = getattr(cfg.storage, f"{name}_filesystem_uuid")
        expected_path = getattr(cfg.storage, f"{name}_filesystem_path")
        if not location or expected and location["uuid"] != expected or expected_path and location["path"] != expected_path:
            raise ValueError(f"Storage identity changed at startup: {name}")
        require_capacity(cfg, raw)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--role", choices=("live", "samba", "mirror"), required=True)
    args = parser.parse_args()
    try:
        check_storage(load_config(), args.role)
    except (ValueError, OSError, StorageRecoveryError, CoordinationUnavailable) as error:
        print(str(error), file=sys.stderr)
        raise SystemExit(1)
