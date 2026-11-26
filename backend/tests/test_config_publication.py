from pathlib import Path
from unittest.mock import patch

import pytest

from app.config import ConfigConflictError, HubConfig, load_config, save_config
from app.operations import serialized
from app.services import config_publication as publication, stack_generator as proxy, storage_transaction as transaction
from app.services.runner import CmdResult


@pytest.fixture
def installed(cfg_env):
    cfg=HubConfig(); save_config(cfg)
    proxy.get_caddyfile_path().write_text(proxy.render_caddyfile(cfg))
    for path,content in proxy.render_mount_guards(cfg).items():
        path.parent.mkdir(parents=True,exist_ok=True); path.write_bytes(content)
    return cfg_env


@serialized('settings')
def update(change):
    cfg=load_config(); previous=cfg.model_copy(deep=True)
    change(cfg)
    return publication.publish_configuration(cfg,previous)


def test_proxy_reload_failure_restores_hub_proxy_and_guard_bytes(installed):
    paths=[installed,proxy.get_caddyfile_path(),*proxy.render_mount_guards(load_config())]
    before={path:path.read_bytes() for path in paths}
    def reload_command(args,**kwargs):
        if 'reload' in args and ':8083' in kwargs.get('input_text',''):
            return CmdResult(1,'','injected invalid runtime')
        return CmdResult(0,'','')
    with patch.object(proxy,'run_cmd',side_effect=reload_command):
        with pytest.raises(ConfigConflictError,match='reload failed'):
            update(lambda cfg:setattr(cfg.modules.filebrowser,'backend_port',8083))
    assert all(path.read_bytes()==contents for path,contents in before.items())
    assert transaction.read()['phase']=='rolled_back'


def test_custom_proxy_is_preserved_for_unrelated_settings_and_refuses_replacement(installed):
    path=proxy.get_caddyfile_path()
    custom=path.read_text().replace('    encode gzip zstd','    encode gzip zstd\n    header X-Custom kept')
    path.write_text(custom)
    with patch.object(proxy,'run_cmd',return_value=CmdResult(0,'','')) as command:
        update(lambda cfg:setattr(cfg.app,'theme','dark'))
    assert path.read_text()==custom and load_config().app.theme=='dark'
    assert not any('reload' in call.args[0] for call in command.call_args_list)
    with pytest.raises(ConfigConflictError,match='Custom proxy'):
        update(lambda cfg:setattr(cfg.modules.filebrowser,'backend_port',8083))
    assert load_config().modules.filebrowser.backend_port==8082


def test_normal_publication_commits_all_selected_files(installed):
    with patch.object(proxy,'run_cmd',return_value=CmdResult(0,'','')):
        update(lambda cfg:setattr(cfg.modules.filebrowser,'backend_port',8083))
    record=transaction.read()
    assert record['phase']=='committed'
    assert ':8083' in proxy.get_caddyfile_path().read_text()
    assert load_config().modules.filebrowser.backend_port==8083


def test_second_runtime_rollback_failure_stays_blocked_for_root_review(installed):
    with patch.object(proxy,'run_cmd',return_value=CmdResult(1,'','unavailable')):
        with pytest.raises(transaction.StorageRecoveryError,match='runtime recovery'):
            update(lambda cfg:setattr(cfg.modules.filebrowser,'backend_port',8083))
    assert transaction.read()['phase']=='prepared'
    with pytest.raises(transaction.StorageRecoveryError):
        save_config(load_config())


def test_runtime_failure_after_rollback_files_does_not_mark_transaction_settled(cfg_env):
    cfg=HubConfig(); save_config(cfg)
    path=proxy.get_caddyfile_path(); path.write_bytes(b'before')
    files={path:(b'before',b'after',0o600)}
    def fail(): raise OSError('injected runtime failure')
    def not_reconciled(record): raise transaction.StorageRecoveryError('runtime needs review')
    with pytest.raises(transaction.StorageRecoveryError):
        transaction.publish(files,'a'*32,apply=fail,rollback=not_reconciled)
    assert path.read_bytes()==b'before' and transaction.read()['phase']=='prepared'
