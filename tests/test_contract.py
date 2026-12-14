import threading
import time

import pytest
import zmq

from sanjeevani.common import bus, contract as C
from sanjeevani.common.config import load_fleet


def test_commands_are_the_four_allowed():
    assert C.COMMANDS == ("LOAD", "START", "ABORT", "RECALL")
    assert set(C.COMMANDS_AFTER_START) <= set(C.COMMANDS)


@pytest.mark.parametrize("cmd", ["ARM", "TAKEOFF", "RTL", "load"])
def test_unknown_command_rejected(cmd):
    with pytest.raises(C.ContractError):
        C.Command.from_dict({"schema_version": 1, "cmd": cmd, "args": {}, "req_id": "x"})


def test_load_needs_boundary():
    with pytest.raises(C.ContractError):
        C.Command.from_dict({"schema_version": 1, "cmd": "LOAD", "args": {}, "req_id": "x"})
    c = C.Command.from_dict({"schema_version": 1, "cmd": "LOAD", "req_id": "x",
                             "args": {"boundary": [[0, 0], [0, 1], [1, 1]]}})
    assert c.cmd == "LOAD"


def test_mav_cmd_priority_enforced():
    with pytest.raises(C.ContractError):
        C.make(C.MAV_CMD, "sanjaya", sysid=1, kind="RTL", args={}, prio=0, req_id="a")
    with pytest.raises(C.ContractError):
        C.make(C.MAV_CMD, "dhanvantari", sysid=1, kind="RTL", args={}, prio=0, req_id="a")
    C.make(C.MAV_CMD, "vishnu", sysid=1, kind="RTL", args={}, prio=0, req_id="a")


def test_make_validates_fields():
    with pytest.raises(C.ContractError):
        C.make(C.SYS_HB, "x", proc="x")
    msg = C.make(C.MAV_RX + "3", "narada", sysid=3, msg="HEARTBEAT", data={})
    assert msg["schema_version"] == C.SCHEMA_VERSION


def test_endpoints_are_loopback():
    for ep in (C.PUB_ENDPOINT, C.SUB_ENDPOINT, C.CMD_ENDPOINT, C.MAV_ENDPOINT):
        assert ep.startswith("tcp://127.0.0.1:")
    with pytest.raises(C.ContractError):
        bus.Publisher(zmq.Context.instance(), "x", "tcp://0.0.0.0:5999")


def test_pubsub_roundtrip_through_proxy():
    ctx = zmq.Context.instance()
    stop = threading.Event()
    pub_ep, sub_ep = "tcp://127.0.0.1:15550", "tcp://127.0.0.1:15551"
    th = threading.Thread(target=bus.run_proxy, args=(ctx, stop, pub_ep, sub_ep), daemon=True)
    th.start()
    sub = bus.Subscriber(ctx, [C.SYS_HB], sub_ep)
    pub = bus.Publisher(ctx, "t", pub_ep)
    got = None
    deadline = time.time() + 3
    while got is None and time.time() < deadline:
        pub.send(C.SYS_HB, proc="t", pid=1)
        got = sub.recv(100)
    pub.close(); sub.close(); stop.set(); th.join(2)
    assert got and got["proc"] == "t" and got["topic"] == C.SYS_HB


@pytest.mark.parametrize("preset", ["config/presets/5p3.yaml", "config/presets/3p2.yaml"])
def test_presets_load(preset):
    fleet = load_fleet(preset)
    assert len(fleet.drones) >= 2
    assert sum(d.kits for d in fleet.drones) == 10
    assert not fleet.no_video


def test_fleet_rejects_duplicate_sysid(tmp_path):
    p = tmp_path / "f.yaml"
    p.write_text("""
preset: x
gcs: {radios: [{id: r1, port: COM5}]}
drones:
  - {name: A, sysid: 1, radio: r1, role: scout, kits: 1, bays: [{servo: 9, pwm_hold: 1, pwm_release: 2}], video: {type: none}}
  - {name: B, sysid: 1, radio: r1, role: scout, kits: 1, bays: [{servo: 9, pwm_hold: 1, pwm_release: 2}], video: {type: none}}
""")
    with pytest.raises(Exception):
        load_fleet(p)


def test_no_video_warns(tmp_path):
    p = tmp_path / "f.yaml"
    p.write_text("""
preset: x
gcs: {radios: [{id: r1, port: COM5}]}
drones:
  - {name: A, sysid: 1, radio: r1, role: scout, kits: 1, bays: [{servo: 9, pwm_hold: 1, pwm_release: 2}], video: {type: analog, channel: 5658, capture: 0}}
  - {name: B, sysid: 2, radio: r1, role: deliverer, kits: 1, bays: [{servo: 9, pwm_hold: 1, pwm_release: 2}], video: {type: none}}
""")
    fleet = load_fleet(p)
    assert fleet.no_video == ["B"]
    assert any("8.14" in w for w in fleet.warnings)
