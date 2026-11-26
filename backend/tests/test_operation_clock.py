"""Wall-clock correction must not hide a newer failure behind older success."""
from unittest.mock import patch
import pytest

from app.operations import Operation, _database, latest_operation, operation_history
from app.config import HubConfig
from app.services.health_monitor import _last_backup_failed
from app.services.runner import CmdResult


def finished(kind,when,error=None):
    with patch('app.operations.time.time',return_value=when):
        value=Operation(kind)
        value.finish(error=error)
    return value.id


@pytest.mark.parametrize('old_time,new_time,old_error,new_error',[
    (2000,1000,None,'new backup failed'),
    (2000,1000,'previous failure',None),
    (1000,1000,None,'new backup failed'),
    (1000,1000,'previous failure',None),
])
def test_latest_operation_uses_creation_order_after_clock_correction(old_time,new_time,old_error,new_error):
    old=finished('backup',old_time,old_error)
    new=finished('backup',new_time,new_error)
    other=finished('verification',new_time)
    assert latest_operation('backup')['id']==new
    assert latest_operation('backup')['status']==('failed' if new_error else 'succeeded')
    assert [row['id'] for row in operation_history()['items']]==[other,new,old]


def test_health_alert_cannot_hide_new_failure_behind_future_dated_success():
    finished('backup',2_100_000_000)
    latest=finished('backup',1000,'synthetic recent backup failure')
    with patch('app.services.health_monitor.run_cmd',return_value=CmdResult(0,'Result=success','')):
        failed,message=_last_backup_failed(HubConfig())
    assert failed and 'synthetic recent backup failure' in message
    assert operation_history(limit=1)['items'][0]['id']==latest


def test_interrupted_reviews_are_newest_by_creation_not_timestamp():
    old=finished('storage',2000)
    new=finished('storage',1000)
    # Model two persisted workers whose processes exited before completion.
    with _database() as db:db.execute("UPDATE operations SET status='running'")
    history=operation_history(limit=1)
    assert history['items'][0]['id']==new
    assert [row['id'] for row in history['needs_review']]==[new,old]
    assert all(row['status']=='interrupted' for row in history['needs_review'])
