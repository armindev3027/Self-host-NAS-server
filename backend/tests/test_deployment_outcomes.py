"""Deployment failures must preserve partial outcomes and never report success."""

from unittest.mock import patch

import pytest

from app.config import HubConfig
from app.services import stack_orchestrator as stacks
from app.services.runner import CmdResult


def test_initial_deployment_waits_until_the_container_is_healthy(monkeypatch):
    responses = iter(["running starting", "running healthy"])
    monkeypatch.setattr(stacks.time, "sleep", lambda _: None)
    with patch.object(stacks, "run_cmd", side_effect=lambda *a, **kw: CmdResult(0, next(responses), "")) as run:
        stacks._wait_for_app_health("immich-server")
    assert run.call_count == 2


def test_initial_deployment_cannot_report_a_container_without_health_as_ready():
    with patch.object(stacks, "run_cmd", return_value=CmdResult(0, "running no-healthcheck", "")):
        with pytest.raises(RuntimeError, match="Health was not confirmed"):
            stacks._wait_for_app_health("filebrowser")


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
