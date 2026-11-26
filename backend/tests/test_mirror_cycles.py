"""Repeated real rsync/tar copies with deterministic faults, in temporary storage.

Systemd, physical disk identity and Docker writer ownership have separate VM
coverage. These tests deliberately stub that host boundary, not file copying.
"""
import contextlib
import gzip
import hashlib
import importlib.util
import os
from pathlib import Path
import random
import shutil
import tarfile

import pytest

from app.config import HubConfig, save_config
from app.services import backup_service, mirror_status


def module():
    spec=importlib.util.spec_from_file_location('mirror_cycle_test',Path(__file__).resolve().parents[2]/'scripts/backup_mirror.py')
    value=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


def test_retention_pins_current_run_when_previous_files_are_future_dated(tmp_path):
    mirror=module()
    old=tmp_path/'system-configs-future.tar.gz';old.write_bytes(b'previous')
    current=tmp_path/'system-configs-current.tar.gz';current.write_bytes(b'new verified run')
    os.utime(old,(2_100_000_000,2_100_000_000));os.utime(current,(1000,1000))
    mirror.prune_old_files(tmp_path,'system-configs-*.tar.gz',1,current=current)
    assert current.read_bytes()==b'new verified run' and not old.exists()


def test_retention_refuses_missing_current_snapshot_without_deleting_history(tmp_path):
    previous=tmp_path/'system-configs-previous.tar.gz';previous.write_bytes(b'keep')
    with pytest.raises(RuntimeError,match='retention was not applied'):
        module().prune_old_files(tmp_path,'system-configs-*.tar.gz',1,current=tmp_path/'missing')
    assert previous.read_bytes()==b'keep'


@pytest.mark.skipif(not shutil.which('rsync') or not shutil.which('tar'),reason='Real Linux rsync/tar required')
@pytest.mark.parametrize('seed',[19,73,211])
def test_repeated_mirrors_reject_faults_preserve_versions_and_recover(tmp_path,cfg_env,monkeypatch,seed):
    mirror=module()
    cfg=HubConfig()
    cfg.modules.immich.enabled=False
    cfg.modules.filebrowser.enabled=False
    cfg.storage.live_path=str(tmp_path/'live')
    cfg.storage.backup_path=str(tmp_path/'external')
    cfg.modules.mirror_backup.backup_root=str(tmp_path/'external/Server_Backups')
    cfg.modules.mirror_backup.log_file=str(tmp_path/'scheduled.log')
    cfg.modules.mirror_backup.sys_configs_keep=1
    source=Path(cfg.storage.live_path)/'CloudData';source.mkdir(parents=True)
    Path(cfg.storage.backup_path).mkdir()
    save_config(cfg)
    config_fixture=tmp_path/'config-input';config_fixture.mkdir()
    (config_fixture/'synthetic-config.txt').write_text('No production settings')
    monkeypatch.setattr(mirror,'CONFIG_PATH',str(cfg_env))
    monkeypatch.setattr(mirror,'LOCK_FILE',str(tmp_path/'mirror.lock'))
    monkeypatch.setattr(mirror,'check_mount',lambda _:True)
    monkeypatch.setattr(mirror,'validate_managed_scopes',lambda _:None)
    monkeypatch.setattr(mirror,'assert_writable',lambda *_:None)
    monkeypatch.setattr(mirror,'verify_pool_identities',lambda _:None)
    monkeypatch.setattr(mirror,'check_backup_isolation',lambda *_:{'isolated':True})
    monkeypatch.setattr(mirror,'backup_write_check',lambda *_:None)
    monkeypatch.setattr(mirror,'send_success_alert',lambda *_:None)
    monkeypatch.setattr(mirror,'send_failure_alert',lambda *_:None)
    actual=mirror.run_monitored
    fault={'copy':False,'resume':False}
    @contextlib.contextmanager
    def quiet(*_):
        yield
        if fault['resume']:raise RuntimeError('injected writer resumption failure')
    monkeypatch.setattr(mirror,'quiet_writers',quiet)
    def monitored(argv,check,**kwargs):
        if argv[0]=='tar':
            # Execute real tar/gzip but archive only the generated fixture.
            argv=argv[:argv.index('-czf')+2]+['-C',str(config_fixture),'.']
        result=actual(argv,check,**kwargs)
        if fault['copy'] and argv[0]=='rsync' and '--fsync' in argv:
            copied=Path(argv[-1])/'photo.bin'
            copied.write_bytes(b'corrupted destination')
        return result
    monkeypatch.setattr(mirror,'run_monitored',monitored)
    rng=random.Random(seed)
    root=Path(cfg.modules.mirror_backup.backup_root)
    all_payloads=[]
    for cycle in range(8):
        payload=rng.randbytes(64*1024+cycle)
        (source/'photo.bin').write_bytes(payload)
        # Future-dated history previously displaced the new run at keep=1.
        for path in (root/'System_Configs').glob('*.tar.gz'):
            os.utime(path,(2_100_000_000,2_100_000_000))
        if cycle in (2,5):
            fault['copy']=True
            previous=set((root/'System_Configs').glob('*.tar.gz'))
            with pytest.raises(RuntimeError,match='checksum verification'):
                mirror.main()
            assert mirror_status.verified_generation(root,False) is None
            assert all(path.exists() for path in previous)
            assert (source/'photo.bin').read_bytes()==payload
            fault['copy']=False
        if cycle==4:
            previous={path:path.read_bytes() for path in (root/'System_Configs').glob('*.tar.gz')}
            fault['resume']=True
            with pytest.raises(RuntimeError,match='writer resumption failure'):
                mirror.main()
            assert mirror_status.verified_generation(root,False) is None
            assert all(path.read_bytes()==content for path,content in previous.items())
            assert (source/'photo.bin').read_bytes()==payload
            fault['resume']=False
        assert mirror.main()==0
        _,snapshots=mirror_status.verified_snapshot(root,False)
        assert gzip.decompress(snapshots['System_Configs'].read_bytes())
        with tarfile.open(snapshots['System_Configs']) as archive:
            assert archive.extractfile('./synthetic-config.txt').read()==b'No production settings'
        assert (root/'CloudData_Mirror/CloudData/photo.bin').read_bytes()==payload
        assert (source/'photo.bin').read_bytes()==payload
        assert len(list((root/'System_Configs').glob('*.tar.gz')))==1
        all_payloads.append(payload)
    archived={hashlib.sha256(path.read_bytes()).hexdigest() for path in (root/'_Deleted_Archive').rglob('photo.bin')}
    assert {hashlib.sha256(payload).hexdigest() for payload in all_payloads[:-1]}<=archived


def test_archive_verification_uses_generation_artifact_not_newest_mtime(tmp_path,monkeypatch):
    from app.services.runner import CmdResult
    cfg=HubConfig()
    cfg.modules.immich.enabled=cfg.modules.filebrowser.enabled=cfg.modules.samba.enabled=False
    cfg.storage.live_path=str(tmp_path/'live')
    cfg.modules.mirror_backup.backup_root=str(tmp_path/'backup')
    root=Path(cfg.modules.mirror_backup.backup_root)
    generation=mirror_status.begin(root)
    folder=root/'System_Configs';folder.mkdir()
    current=folder/('system-configs-current-'+generation['run_id']+'.tar.gz')
    current.write_bytes(gzip.compress(b'current config'))
    future=folder/'system-configs-future.tar.gz';future.write_bytes(b'corrupted old snapshot')
    os.utime(future,(2_100_000_000,2_100_000_000));os.utime(current,(1000,1000))
    mirror_status.complete(root,generation,False,{'System_Configs':current})
    seen=[]
    def command(argv,**kwargs):
        seen.append(argv)
        assert argv==['gzip','-t',str(current)]
        return CmdResult(0,'','')
    monkeypatch.setattr(backup_service,'run_cmd',command)
    backup_service._verify_worker(cfg,deep=True)
    assert backup_service._VERIFY_STATE['error'] is None
    assert backup_service._VERIFY_STATE['result']['status']=='verified'
    assert len(seen)==1
