import importlib.util
import errno
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock,patch
import pytest


@pytest.mark.parametrize('listener_pid,main_pid,allowed',[('99','99',True),('100','99',False),('99','0',False),('','99',False)])
def test_only_the_installed_main_process_can_own_control_listener(tmp_path,listener_pid,main_pid,allowed):
    path=Path(__file__).resolve().parents[2]/'scripts/install_ports.py'
    spec=importlib.util.spec_from_file_location('install_ports_under_test',path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    unit=tmp_path/'selfhost-nas.service';unit.write_text('ExecStart=/opt/selfhost-nas/.venv/bin/python -m uvicorn')
    unit_view=MagicMock(wraps=unit)
    unit_view.stat.return_value=SimpleNamespace(st_uid=0,st_mode=0o100644)
    listener=MagicMock();listener.__enter__.return_value.bind.side_effect=OSError('occupied')
    outputs=[SimpleNamespace(returncode=0,stdout=main_pid),SimpleNamespace(returncode=0,stdout='users:(("python",pid='+listener_pid+',fd=3))' if listener_pid else '')]
    with patch.object(module,'Path',return_value=unit_view),patch.object(module.socket,'socket',return_value=listener),patch.object(module.subprocess,'run',side_effect=outputs):
        if allowed:module.check_control_port()
        else:
            with pytest.raises(ValueError,match='not owned exclusively'):
                module.check_control_port()


def test_ipv6_only_listener_is_not_reported_as_a_free_port():
    path = Path(__file__).resolve().parents[2] / "scripts/install_ports.py"
    spec = importlib.util.spec_from_file_location("install_ports_ipv6_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    ipv4 = MagicMock()
    ipv6 = MagicMock()
    ipv6.__enter__.return_value.bind.side_effect = OSError(errno.EADDRINUSE, "occupied")
    with patch.object(module.socket, "socket", side_effect=[ipv4, ipv6]):
        assert module.port_free(443) is False
