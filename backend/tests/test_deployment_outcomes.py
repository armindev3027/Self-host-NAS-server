"""Deployment failures must preserve partial outcomes and never report success."""

from unittest.mock import patch

from app.config import HubConfig
from app.services import stack_orchestrator as stacks
from app.services.runner import CmdResult


def test_reconcile_rejects_unavailable_storage_before_writes():
    with (
        patch.object(stacks, "validate_storage_selection", side_effect=ValueError("pool is offline")),
        patch.object(stacks, "prepare_storage_skeleton") as prepare,
        patch.object(stacks, "write_stack_manifests") as manifests,
    ):
        stacks._reconcile_worker(HubConfig(), False)
    prepare.assert_not_called()
    manifests.assert_not_called()
    assert stacks.get_deploy_status()["error"] == "pool is offline"


def test_disabling_managed_stack_checks_stop_result(cfg_env):
    cfg = HubConfig()
    cfg.modules.filebrowser.enabled = False
    cfg.modules.immich.enabled = False
    compose = stacks.get_stacks_dir() / "filebrowser" / "docker-compose.yml"
    compose.parent.mkdir(parents=True)
    compose.write_text("existing managed configuration")
    with (
        patch.object(stacks, "validate_storage_selection"),
        patch.object(stacks, "prepare_storage_skeleton"),
        patch.object(stacks, "inspect_stack_ownership", return_value={"filebrowser": "hub_managed", "immich": "uninstalled"}),
        patch.object(stacks, "get_hardware_profile", return_value={}),
        patch.object(stacks, "write_stack_manifests", return_value={}),
        patch.object(stacks, "run_cmd", return_value=CmdResult(1, "", "stop failed")) as command,
    ):
        stacks._reconcile_worker(cfg, False)
    assert command.call_args.args[0][-1] == "stop"
    assert stacks.get_deploy_status()["error"] == "stop failed"
    assert stacks.get_deploy_status()["results"].get("filebrowser") != "stopped"


def test_partial_update_failure_keeps_completed_stack_results():
    cfg = HubConfig()
    with (
        patch.object(stacks, "validate_storage_selection"),
        patch.object(stacks, "_find_compose_file", side_effect=["filebrowser.yml", None]),
        patch.object(stacks, "require_compatible_filebrowser"),
        patch.object(stacks, "run_cmd", return_value=CmdResult(0, "", "")),
    ):
        stacks._update_worker(cfg)
    state = stacks.get_deploy_status()
    assert state["results"] == {"filebrowser": "updated"}
    assert "compose configuration" in state["error"]
