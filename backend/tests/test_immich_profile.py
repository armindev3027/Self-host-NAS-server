import json
from unittest.mock import patch

import pytest
import yaml

from app.config import HubConfig
from app.services import immich_profile as profile, stack_orchestrator as stacks
from app.services.runner import CmdResult


def test_generated_profile_uses_fixed_images_and_current_media_mount():
    result = yaml.safe_load(stacks.render_immich_compose(HubConfig(), {}))["services"]
    assert result["immich-server"]["image"] == profile.SERVER_IMAGE
    assert "@sha256:" in result["immich-server"]["image"]
    assert any(item.endswith(":/data") for item in result["immich-server"]["volumes"])
    assert all("/usr/src/app/upload" not in item for item in result["immich-server"]["volumes"])
    assert result["database"]["image"] == profile.DATABASE_IMAGE


def test_unknown_existing_version_blocks_before_update(tmp_path):
    cfg = HubConfig()
    cfg.storage.live_path = str(tmp_path)
    rows = [{"Config": {"Image": "ghcr.io/immich-app/immich-server:release"}, "Mounts": []}]
    with patch.object(profile, "run_cmd", side_effect=[CmdResult(0, "container-id", ""), CmdResult(0, json.dumps(rows), "")]):
        with pytest.raises(ValueError, match="unverified version"):
            profile.require_compatible_immich(cfg)


def test_orphaned_database_is_not_automatically_migrated(tmp_path):
    cfg = HubConfig()
    cfg.storage.live_path = str(tmp_path)
    data = tmp_path / "immich/pgdata"
    data.mkdir(parents=True)
    (data / "PG_VERSION").write_text("14")
    with patch.object(profile, "run_cmd", return_value=CmdResult(0, "", "")):
        with pytest.raises(ValueError, match="data already exists"):
            profile.require_compatible_immich(cfg)


def test_matching_version_with_wrong_mount_is_not_accepted(tmp_path):
    cfg = HubConfig()
    cfg.storage.live_path = str(tmp_path)
    rows = [{"Config": {"Image": profile.SERVER_IMAGE}, "Mounts": [{"Source": str(tmp_path / "immich/upload"), "Destination": "/usr/src/app/upload", "Type": "bind"}]}]
    with patch.object(profile, "run_cmd", side_effect=[CmdResult(0, "container-id", ""), CmdResult(0, json.dumps(rows), "")]):
        with pytest.raises(ValueError, match="storage layout"):
            profile.require_compatible_immich(cfg)


def test_existing_manifest_cannot_reintroduce_floating_version(tmp_path):
    cfg = HubConfig()
    cfg.storage.live_path = str(tmp_path)
    manifest = tmp_path / "compose.yml"
    manifest.write_text("services:\n  immich-server:\n    image: ghcr.io/immich-app/immich-server:release\n")
    with patch.object(profile, "run_cmd", return_value=CmdResult(0, "", "")):
        with pytest.raises(ValueError, match="manifest is outside"):
            profile.require_compatible_immich(cfg, manifest)
