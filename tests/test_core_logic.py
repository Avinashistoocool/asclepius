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
