"""Narada links: --sitl precheck and independent per-drone radios (no SITL, no serial hardware)."""
import socket
import time

from sanjeevani.common.config import load_fleet
from sanjeevani.narada import link


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def test_sitl_problem_on_serial_preset(monkeypatch):
    monkeypatch.delenv("SANJEEVANI_MAVLINK", raising=False)
    msg = link.sitl_problem(load_fleet("config/presets/5p3.yaml"))
    assert msg.startswith(link.NO_SITL) and "serial" in msg


def test_sitl_problem_on_refused_port_and_ok_when_one_listens(monkeypatch):
    fleet = load_fleet("config/presets/sitl.yaml")
    dead = _free_port()
    monkeypatch.setenv("SANJEEVANI_MAVLINK", f"r1=tcp:127.0.0.1:{dead},r2=tcp:127.0.0.1:{_free_port()}")
    assert link.sitl_problem(fleet, timeout_s=0.5).startswith(link.NO_SITL)
    srv = socket.create_server(("127.0.0.1", 0))
    try:
        monkeypatch.setenv("SANJEEVANI_MAVLINK",
                           f"r1=tcp:127.0.0.1:{srv.getsockname()[1]},r2=tcp:127.0.0.1:{dead}")
        assert link.sitl_problem(fleet, timeout_s=0.5) is None   # one copter down is only a warning
    finally:
        srv.close()


class _Msg:
    def __init__(self, s):
        self.s = s

    def get_type(self):
        return "SYS_STATUS"

    def get_srcSystem(self):
        return self.s

    def get_srcComponent(self):
        return 1

    def to_dict(self):
        return {"mavpackettype": "SYS_STATUS"}


class _Conn:
    def __init__(self, sysid):
        self.sysid = sysid
        self.mav = self

    def heartbeat_send(self, *a):
        pass

    def recv_match(self, blocking=True, timeout=0.1):
        time.sleep(0.01)
        return _Msg(self.sysid)

    def close(self):
        pass


def test_one_dead_radio_does_not_stall_the_others(monkeypatch):
    monkeypatch.setattr(link, "RECONNECT_S", 0.05)
    tries = []

    def dead():
        tries.append(1)
        raise OSError("could not open port COM9")

    bad = link.Radio("r1", "COM9", 57600, {1}, connect=dead)
    good = link.Radio("r2", "COM10", 57600, {2}, connect=lambda: _Conn(2))
    try:
        assert good.up.wait(2.0)
        deadline = time.monotonic() + 2.0
        while not good.drain() and time.monotonic() < deadline:
            time.sleep(0.02)
        assert good.link_problem(2) is None
        assert bad.link_problem(1) == "radio r1 down"
        assert bad.send(lambda c: None) is False                 # commands to a down radio fail fast
        time.sleep(0.3)
        assert len(tries) >= 2                                   # it keeps retrying on its own thread
    finally:
        bad.close()
        good.close()
