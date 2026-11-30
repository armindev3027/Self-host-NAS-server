import json
from contextlib import contextmanager
from unittest.mock import patch

import pytest

from app.config import HubConfig
from app.services import backup_quiescence as quiet
from app.services.runner import CmdResult


@contextmanager
def fixture_writer(*, owned=True, running=True, unclean=False, resume_failure=False):
    cfg = HubConfig()
    cfg.storage.live_path = '/live'
    row = {'Id':'fixture-id','Name':'/'+cfg.modules.filebrowser.container,'Image':'fixture-image',
           'Config':{'Labels':{'com.docker.compose.project':'filebrowser',
                     'com.docker.compose.project.working_dir':'/stacks/filebrowser' if owned else '/stacks/filebrowser-foreign',
                     'com.docker.compose.project.config_files':'/stacks/filebrowser/docker-compose.yml'}},
           'Mounts':[{'Source':'/live/CloudData','RW':True}],
           'State':{'Running':running,'ExitCode':0,'OOMKilled':False}}
    state = {'samba':True,'commands':[]}
    def command(args,**kwargs):
        state['commands'].append(args)
        if args[:3] == ['docker','ps','-aq']:
            return CmdResult(0,'fixture-id','')
        if args[:2] == ['docker','inspect']:
            return CmdResult(0,json.dumps([row]),'')
        if args[:2] == ['docker','stop']:
            row['State'].update(Running=False, ExitCode=137 if unclean else 0)
        if args[:2] == ['docker','start']:
            if resume_failure: return CmdResult(1,'','failed')
            row['State']['Running']=True
        if args[:2] == ['systemctl','is-active']:
            return CmdResult(0 if state['samba'] else 3,'active' if state['samba'] else 'inactive','')
        if args[:2] == ['systemctl','stop']: state['samba']=False
        if args[:2] == ['systemctl','start']: state['samba']=True
        return CmdResult(0,'','')
    with patch.object(quiet,'run_cmd',side_effect=command), patch.object(quiet,'validate_managed_scopes'), patch.object(quiet,'verify_pool_identities'), patch('app.services.samba_runtime.run_cmd',side_effect=command), patch('app.services.samba_runtime.verify_pool_identities'), patch('app.services.stack_orchestrator.get_stacks_dir',return_value=quiet.Path('/stacks')):
        yield cfg,row,state


def test_writers_are_stopped_during_copy_and_resumed_after_failure():
    with fixture_writer() as (cfg,row,state):
        with pytest.raises(ValueError,match='copy failed'):
            with quiet.quiet_writers(cfg,['/live/CloudData'],'/backup'):
                assert not row['State']['Running'] and not state['samba']
                raise ValueError('copy failed')
        assert row['State']['Running'] and state['samba']


def test_unknown_writer_refused_before_any_service_stop():
    with fixture_writer(owned=False) as (cfg,row,state):
        with pytest.raises(RuntimeError,match='unverified'):
            with quiet.quiet_writers(cfg,['/live/CloudData'],'/backup'): pass
        assert all(args[1] != 'stop' for args in state['commands'])


def test_manual_stopped_application_remains_stopped():
    with fixture_writer(running=False) as (cfg,row,state):
        with quiet.quiet_writers(cfg,['/live/CloudData'],'/backup'): pass
        assert not row['State']['Running']
        assert not any(args[:2] == ['docker','start'] for args in state['commands'])


def test_forced_stop_is_not_backed_up_or_automatically_restarted():
    with fixture_writer(unclean=True) as (cfg,row,state):
        with pytest.raises(RuntimeError,match='manual review'):
            with quiet.quiet_writers(cfg,['/live/CloudData'],'/backup'):
                pytest.fail('must not copy an unclean database')
        assert not row['State']['Running'] and state['samba']


def test_resume_failure_prevents_success():
    with fixture_writer(resume_failure=True) as (cfg,row,state):
        with pytest.raises(RuntimeError,match='recovery requiring review'):
            with quiet.quiet_writers(cfg,['/live/CloudData'],'/backup'): pass
        assert state['samba']


def test_storage_loss_never_resumes_writers():
    with fixture_writer() as (cfg,row,state):
        with patch.object(quiet,'verify_pool_identities',side_effect=[None,RuntimeError('disk missing')]):
            with pytest.raises(RuntimeError,match='disk missing'):
                with quiet.quiet_writers(cfg,['/live/CloudData'],'/backup'): pass
        assert not row['State']['Running'] and not state['samba']


def test_sigterm_exit_143_is_treated_as_clean_stop_and_resumed():
    with fixture_writer() as (cfg,row,state):
        orig_inspect_or_stop = quiet.run_cmd.side_effect
        def sigterm_stop(args, **kwargs):
            res = orig_inspect_or_stop(args, **kwargs)
            if args[:2] == ['docker', 'stop']:
                row['State'].update(Running=False, ExitCode=143, OOMKilled=False, Error='')
            return res
        quiet.run_cmd.side_effect = sigterm_stop
        with quiet.quiet_writers(cfg,['/live/CloudData'],'/backup'):
            assert not row['State']['Running'] and not state['samba']
        assert row['State']['Running'] and state['samba']


def test_only_confirmed_pauses_are_published_during_the_operation(tmp_path, monkeypatch):
    from app.operations import operation_history, serialized

    monkeypatch.setenv("SELFHOST_NAS_STATE_DIR", str(tmp_path))

    @serialized("backup")
    def run(cfg, row, initially_running):
        with quiet.quiet_writers(cfg, ["/live/CloudData"], "/backup"):
            current = operation_history()["current"]
            if initially_running:
                assert current["result"] == {"paused_writers": {cfg.modules.filebrowser.container: row["Id"]}}
            else:
                assert current["result"] is None

    for running in (True, False):
        with fixture_writer(running=running) as (cfg, row, _):
            run(cfg, row, running)
            assert operation_history()["current"] is None
