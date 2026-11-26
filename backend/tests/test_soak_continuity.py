"""Regression for host sleep that freezes the virtual monotonic clock."""
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
import pytest

spec=importlib.util.spec_from_file_location('soak_under_test',Path(__file__).resolve().parents[2]/'scripts/soak_runner.py')
soak=importlib.util.module_from_spec(spec)
spec.loader.exec_module(soak)


@pytest.mark.parametrize('active,wall',[(30,30),(600,600.02),(600,660)])
def test_continuous_or_small_clock_correction_remains_valid(active,wall):
    soak.validate_elapsed(active,wall)


@pytest.mark.parametrize('active,wall',[(9398,42986),(600,-300),(-1,10)])
def test_frozen_virtual_clock_or_large_correction_invalidates_continuity(active,wall):
    with pytest.raises(soak.ContinuityError):
        soak.validate_elapsed(active,wall)


@pytest.mark.parametrize('pause_phase',['running_tests','waiting'])
def test_main_records_interruption_without_false_completion(tmp_path,monkeypatch,pause_phase):
    root=tmp_path/'workspace';artifacts=tmp_path/'artifacts';artifacts.mkdir()
    marker=tmp_path/'.dockerenv';marker.touch()
    for name in ('backend/requirements.lock','scripts/backup_mirror.py','scripts/soak_runner.py'):
        target=root/name;target.parent.mkdir(parents=True,exist_ok=True);target.write_text('synthetic source')
    def mapped_path(raw):
        return {'/workspace':root,'/artifacts/status.json':artifacts/'status.json','/.dockerenv':marker}.get(str(raw),Path(raw))
    original_temporary=soak.tempfile.TemporaryDirectory
    monkeypatch.setattr(soak,'Path',mapped_path)
    monkeypatch.setattr(soak.tempfile,'TemporaryDirectory',lambda **kwargs:original_temporary(prefix=kwargs.get('prefix'),dir=tmp_path))
    monkeypatch.setattr(soak.signal,'signal',lambda *_:None)
    monkeypatch.setattr('sys.argv',['soak_runner.py','--hours','0.1','--interval','180'])
    clock={'active':1000.,'wall':soak.time.time()}
    monkeypatch.setattr(soak.time,'monotonic',lambda:clock['active'])
    monkeypatch.setattr(soak.time,'time',lambda:clock['wall'])
    def sleeping(_):
        clock['active']+=30;clock['wall']+=3630
    monkeypatch.setattr(soak.time,'sleep',sleeping)
    def command(argv,**_):
        xml=Path(next(arg.split('=',1)[1] for arg in argv if arg.startswith('--junitxml=')))
        xml.write_text('<testsuites><testsuite tests="1" failures="0" errors="0" skipped="0"/></testsuites>')
        clock['active']+=1;clock['wall']+=3601 if pause_phase=='running_tests' else 1
        return SimpleNamespace(returncode=0,stdout='',stderr='')
    monkeypatch.setattr(soak.subprocess,'run',command)
    with pytest.raises(SystemExit) as stopped:
        soak.main()
    assert stopped.value.code==2
    state=json.loads((artifacts/'status.json').read_text())
    assert state['state']=='interrupted' and state['phase']=='stopped'
    assert state['clock_drift_seconds']>=3600
    assert state['completed_rounds']==(0 if pause_phase=='running_tests' else 1)
    assert state['completed_rounds']<state['required_rounds']
