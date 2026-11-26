import json
import os
from unittest.mock import patch

import pytest

from app.config import HubConfig
from app.services import filebrowser_profile as profile
from app.services.runner import CmdResult
from app.services import stack_orchestrator as stacks


def test_mutable_or_unknown_filebrowser_is_never_recreated(tmp_path):
    cfg=HubConfig()
    cfg.storage.live_path=str(tmp_path)
    row={'Config':{'Image':'ghcr.io/gtsteffaniak/filebrowser:stable'},'Mounts':[]}
    with patch.object(profile,'run_cmd',side_effect=[CmdResult(0,'fixture-id',''),CmdResult(0,json.dumps([row]),'')]):
        with pytest.raises(ValueError,match='outside the fixed profile'):
            profile.require_compatible_filebrowser(cfg)


def test_orphan_filebrowser_database_requires_review(tmp_path):
    cfg=HubConfig()
    cfg.storage.live_path=str(tmp_path)
    data=profile.data_directory(cfg)
    data.mkdir(parents=True)
    (data/'database.sqlite').write_bytes(b'old data must remain')
    with patch.object(profile,'run_cmd',return_value=CmdResult(0,'','')):
        with pytest.raises(ValueError,match='no verified application'):
            profile.require_compatible_filebrowser(cfg)
    assert (data/'database.sqlite').read_bytes()==b'old data must remain'


def test_composition_pins_version_and_protects_archive():
    cfg=HubConfig()
    cfg.storage.archive_path='/backup/archive'
    text=stacks.render_filebrowser_compose(cfg)
    assert profile.FILEBROWSER_IMAGE in text
    assert '/backup/archive:/archive:ro' in text


def test_false_management_flag_does_not_adopt_an_external_stack():
    cfg=HubConfig()
    cfg.modules.filebrowser.managed_by_hub=True
    with patch.object(stacks,'_container_workdir',return_value=(True,'/outside/my-files')):
        assert stacks.inspect_stack_ownership(cfg)['filebrowser']=='adopted_external'


@pytest.mark.skipif(os.name!='posix',reason='Linux link policy')
def test_redirected_metadata_parent_is_refused_even_when_empty(tmp_path):
    cfg=HubConfig();cfg.storage.live_path=str(tmp_path/'live')
    (tmp_path/'live').mkdir();(tmp_path/'personal').mkdir()
    (tmp_path/'live/appdata').symlink_to(tmp_path/'personal',target_is_directory=True)
    with patch.object(profile,'run_cmd',return_value=CmdResult(0,'','')):
        with pytest.raises(ValueError,match='Redirected'):
            profile.require_compatible_filebrowser(cfg)
