"""Brahma FSM, Kala pose sync and the Garuda sim detector (pure logic, no bus)."""
import math

import numpy as np

from sanjeevani.brahma.core import PREFLIGHT_PARAMS, Core
from sanjeevani.common import contract as C
from sanjeevani.common.config import load_fleet
from sanjeevani.garuda.sim import detect_red
from sanjeevani.kala.sync import PoseBuffer, Sample

SQUARE = [[28.5466, 77.1930], [28.5466, 77.1950], [28.5482, 77.1950], [28.5482, 77.1930]]


def cmd(name, t=1.0, **args):
    return {"k": "cmd", "t": t, "cmd": {"schema_version": C.SCHEMA_VERSION, "cmd": name, "args": args,
                                        "req_id": f"t-{name}"}}


def core():
    return Core(load_fleet("config/presets/3p2.yaml"))


def test_start_rejected_before_ready():
    c = core()
    assert c.phase == "SETUP"
    assert c.apply(cmd("START")) == []
    assert c.reply["ok"] is False and c.phase == "SETUP"
    assert c.preflight() == ["no boundary: LOAD the mission area"]


def test_load_sets_boundary_and_requests_failsafe_params():
    c = core()
    acts = c.apply(cmd("LOAD", boundary=SQUARE))
    assert c.reply["ok"] and c.boundary == SQUARE
    assert len(acts) == len(c.drones) * len(PREFLIGHT_PARAMS)
    assert {a[2][0][0] for a in acts} == {"PARAM_SET"}
    assert any("not confirmed" in w for w in c.preflight())


def test_reload_same_boundary_keeps_plan_and_reuploads():
    # Vishwakarma replans only on a new boundary, so a repeat LOAD must not wait for a plan forever.
    c = core()
    c.apply(cmd("LOAD", boundary=SQUARE))
    s = c.searchers[0]
    c.apply({"k": "plan", "t": 2.0, "missions": [{"sysid": s, "sector_id": 0, "items": [{"lat": 1, "lon": 2}]}]})
    acts = c.apply(cmd("LOAD", t=3.0, boundary=SQUARE))
    assert s in c.plan and ("seq", s, [("MISSION_UPLOAD", {"items": [{"lat": 1, "lon": 2}]})], 0.0, "upload") in acts
    c.apply(cmd("LOAD", t=4.0, boundary=[[p[0] + 0.001, p[1]] for p in SQUARE]))
    assert c.plan == {}
    assert all(a[4] != "upload" for a in c.recover_actions())

def test_load_rejects_degenerate_polygon():
    c = core()
    c.apply(cmd("LOAD", boundary=[[28.5, 77.1], [28.5, 77.1], [28.5, 77.1]]))
    assert c.reply["ok"] is False and c.boundary is None


def test_abort_on_ground_is_noop():
    c = core()
    c.apply(cmd("ABORT"))
    assert c.reply["ok"] and c.phase == "SETUP"


def test_pose_buffer_interpolates():
    pb = PoseBuffer()
    pb.add(Sample(0.0, 28.0, 77.0, 10.0, 0.0, 0.0, math.radians(170)))
    pb.add(Sample(1.0, 28.001, 77.0, 20.0, 0.0, 0.0, math.radians(-170)))
    s, gap = pb.at(0.5)
    assert abs(s.lat - 28.0005) < 1e-9 and abs(s.alt_rel_m - 15.0) < 1e-9
    assert abs(abs(s.yaw) - math.pi) < 1e-6          # wraps through 180 deg, not through 0
    assert abs(gap - 500.0) < 1e-6
    s, gap = pb.at(3.0)
    assert s.lat == 28.001 and abs(gap - 2000.0) < 1e-6


def test_pose_buffer_drops_out_of_order():
    pb = PoseBuffer()
    pb.add(Sample(2.0, 1, 1, 1, 0, 0, 0))
    pb.add(Sample(1.0, 2, 2, 2, 0, 0, 0))
    assert pb.latest().t == 2.0


def test_detect_red_finds_blob():
    img = np.zeros((90, 160, 3), np.uint8)
    img[40:50, 60:80] = (0, 0, 255)
    dets = detect_red(img)
    assert len(dets) == 1
    (x1, y1, x2, y2), conf = dets[0]
    assert (x1, y1, x2, y2) == (60.0, 40.0, 80.0, 50.0) and 0.55 < conf <= 0.95
    assert detect_red(np.zeros((10, 10, 3), np.uint8)) == []


# ---------------------------------------------------------------- mission rules: search end, readiness, roles
def searching(preset="config/presets/sitl.yaml", sim=False, **load):
    c = Core(load_fleet(preset), sim=sim)
    c.apply(cmd("LOAD", boundary=SQUARE, **load))
    c.phase, c.t_start = "SEARCH", 0.0
    return c


def confirm(c, n):
    for i in range(n):
        c.survivors[i] = {"sid": i, "status": "CONFIRMED"}


def test_search_ends_when_n_survivors_confirmed():
    c = searching(survivors_expected=2)
    assert c.target_n == 2 and not c.uncertain
    confirm(c, 1)
    c.apply({"k": "tick", "t": 5.0})
    assert c.phase == "SEARCH"
    confirm(c, 2)
    c.apply({"k": "tick", "t": 6.0})
    assert c.phase == "DELIVER" and c.search_end == "target"
    assert c.mission_body(6.0)["progress"]["search_end_reason"] == "target"


def test_count_uncertain_ignores_n():
    c = searching(survivors_expected=1, count_uncertain=True)
    confirm(c, 5)
    c.apply({"k": "tick", "t": 5.0})
    assert c.phase == "SEARCH" and c.search_end is None


def test_coverage_end_holds_searcher_with_kits():
    c = searching(count_uncertain=True)
    s = c.searchers[0]
    d = c.drones[s]
    d.update(armed=True, mode="AUTO", kits_left=1, state="RTL")    # on the sweep's trailing RTL item
    out = c.apply({"k": "tick", "t": 30.0})
    assert c.phase == "DELIVER" and c.search_end == "coverage"
    assert ("seq", s, [("SET_MODE", {"mode": "GUIDED"})], 0.0, "search-end") in out


def test_not_ready_lists_reasons_and_sim_battery_only_warns():
    c = Core(load_fleet("config/presets/sitl.yaml"))
    assert c.mission_body(0.0)["not_ready"] == ["no boundary: LOAD the mission area"]
    for sim in (False, True):
        c = Core(load_fleet("config/presets/sitl.yaml"), sim=sim)
        c.boundary = SQUARE
        c.drones[1]["battery_pct"] = 50.0
        low = [w for w in c.preflight() if "battery" in w]
        assert bool(low) is not sim
        assert any("no telemetry" in w for w in c.mission_body(0.0)["not_ready"])
    assert any("sim: not blocking" in w for w in c.warnings())


def test_start_args_validated():
    C.Command.from_dict({"schema_version": 1, "cmd": "START", "req_id": "x",
                         "args": {"survivors_expected": 3, "count_uncertain": True}})
    for bad in ({"survivors_expected": 0}, {"survivors_expected": "x"}, {"count_uncertain": "yes"}, {"foo": 1}):
        try:
            C.Command.from_dict({"schema_version": 1, "cmd": "START", "req_id": "x", "args": bad})
        except C.ContractError:
            continue
        raise AssertionError(f"START accepted {bad}")


def test_searchers_never_deliver_during_search():
    from sanjeevani.dhanvantari.__main__ import after_drop, may_deliver
    assert not may_deliver("SEARCH", searcher=True, state="SEARCH")
    assert not may_deliver("SEARCH", searcher=True, state="IDLE")
    assert may_deliver("SEARCH", searcher=False, state="IDLE")
    assert may_deliver("DELIVER", searcher=True, state="IDLE")
    assert not may_deliver("SETUP", searcher=False, state="IDLE")
    assert after_drop("SEARCH", True, True, 4, 0) == "auto"          # searcher resumes its sector
    assert after_drop("SEARCH", False, False, None, 1) == "stage"    # deliverer with kits waits for the queue
    assert after_drop("DELIVER", True, True, 4, 0) == "rtl"          # no kits, no task: home
    assert after_drop("DELIVER", True, False, None, 1) == "stage"


def test_lawnmower_never_auto_selected():
    from sanjeevani.vishwakarma.__main__ import SWEEP_METHODS
    assert "lawnmower" not in SWEEP_METHODS and SWEEP_METHODS
