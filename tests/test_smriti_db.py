import time
from pathlib import Path

import pytest

from sanjeevani.common.config import load_fleet
from sanjeevani.smriti import db

ROOT = Path(__file__).resolve().parents[1]
FLEET = ROOT / "config" / "presets" / "3p2.yaml"


@pytest.fixture()
def mdb(tmp_path):
    fleet = load_fleet(FLEET)
    m = db.MissionDB(tmp_path / "t.db")
    m.start_mission("test", fleet, str(FLEET), kind="SITL")
    yield m
    m.close()


def test_migrate_idempotent(tmp_path):
    con = db.connect(tmp_path / "x.db")
    assert db.migrate(con) == 1
    assert db.migrate(con) == 1
    assert con.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] == 1


def test_fleet_materialised(mdb):
    assert mdb.con.execute("SELECT COUNT(*) FROM drones").fetchone()[0] == 5
    assert mdb.con.execute("SELECT COUNT(*) FROM bays").fetchone()[0] == 10
    assert mdb.con.execute("SELECT preset FROM fleet_snapshots").fetchone()[0] == "3+2"


def test_phase_mapping(mdb):
    mdb.set_phase("RECALL")
    assert db.latest_mission(mdb.con)["phase"] == "RTL"
    mdb.set_phase("SEARCH", aborted=True)
    row = db.latest_mission(mdb.con)
    assert row["phase"] == "ABORTED" and row["ended_at"] is not None


def _det(**kw):
    d = dict(sysid=1, cam_seq=7, t_capture=10.0, t_frame=9.8, bbox=[1, 2, 30, 40], conf=0.9, cls="person",
             pose_src="MAVLINK", lat=28.546, lon=77.192, sigma_m=1.5, purpose="SEARCH", t=10.1)
    d.update(kw)
    return d


def test_detection_frame_geotag(mdb):
    a = mdb.add_detection(_det())
    b = mdb.add_detection(_det(bbox=[5, 5, 9, 9], lat=None, lon=None))
    assert a and b
    assert mdb.con.execute("SELECT COUNT(*) FROM frames").fetchone()[0] == 1
    assert mdb.con.execute("SELECT COUNT(*) FROM geotags").fetchone()[0] == 1
    rows = db.recent_detections(mdb.con, mdb.mission_id)
    assert rows[1]["source"] == "MAVLINK" and rows[1]["sigma_m"] == 1.5
    assert mdb.add_detection(_det(sysid=99)) is None


def test_survivor_task_drop_flow(mdb):
    now = time.time()
    mdb.add_telemetry([{"sysid": 4, "lat": 28.546, "lon": 77.192, "alt_rel_m": 3.0, "heading_deg": 0,
                        "battery_pct": 80, "mode": "GUIDED", "armed": True, "link_ok": True}], now)
    surv = {"sid": 1, "lat": 28.546, "lon": 77.192, "sigma_m": 1.0, "n_hits": 2, "status": "CONFIRMED",
            "first_seen": now, "found_by": 1, "delivered_by": None}
    mdb.upsert_survivors([surv])
    task = {"tid": 1, "sid": 1, "sysid": 4, "bay": 0, "kind": "DELIVER", "state": "ACTIVE", "cost": 12.0,
            "t_assigned": now, "t_release": None}
    mdb.upsert_tasks([task])
    mdb.upsert_tasks([{**task, "state": "DONE", "t_release": now + 5}])
    mdb.upsert_tasks([{**task, "state": "DONE", "t_release": now + 5}])
    assert mdb.con.execute("SELECT state FROM deliveries").fetchone()[0] == "DONE"
    assert mdb.con.execute("SELECT COUNT(*) FROM drops").fetchone()[0] == 1
    fleet = {r["sysid"]: r for r in db.fleet_latest(mdb.con, mdb.mission_id)}
    assert fleet[4]["kits_left"] == 1 and fleet[4]["flight_mode"] == "GUIDED"


def test_events_and_readonly(mdb):
    mdb.add_event("vishnu", "vishnu.alert", "WARN", "battery low", {"pct": 20}, sysid=2)
    ro = db.open_readonly(mdb.path)
    assert db.events(ro, mdb.mission_id)[0]["message"] == "battery low"
    with pytest.raises(Exception):
        ro.execute("DELETE FROM events")
    ro.close()
