"""Smriti's data-access layer over the SQLite mission database (schema: migrations/0001_init.sql).

Smriti is the only writer. Readers (Sanjaya, replay tools) open the file with :func:`open_readonly`.

Brahma's mission phases map onto the ``missions.phase`` column as follows (the DB keeps the wider
design-time set from docs/software/04-db-schema.md):

======== ========
Brahma   DB
======== ========
SETUP    IDLE
READY    READY
SEARCH   SEARCH
DELIVER  DELIVER
RECALL   RTL
DONE     DONE
(ABORT)  ABORTED
======== ========
"""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any, Iterable

MIGRATIONS = Path(__file__).with_name("migrations")
DB_NAME = "sanjeevani.db"

PHASE_TO_DB = {"SETUP": "IDLE", "READY": "READY", "SEARCH": "SEARCH", "DELIVER": "DELIVER",
               "RECALL": "RTL", "DONE": "DONE", "ABORT": "ABORTED"}


def connect(path: str | Path) -> sqlite3.Connection:
    con = sqlite3.connect(str(path), timeout=5.0, isolation_level=None, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA synchronous=NORMAL")
    con.execute("PRAGMA foreign_keys=ON")
    return con


def open_readonly(path: str | Path) -> sqlite3.Connection:
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    con = sqlite3.connect(uri, uri=True, timeout=5.0, check_same_thread=False)
    con.row_factory = sqlite3.Row
    return con


def migrate(con: sqlite3.Connection) -> int:
    """Apply every migration newer than ``PRAGMA user_version``; returns the resulting version."""
    version = con.execute("PRAGMA user_version").fetchone()[0]
    for f in sorted(MIGRATIONS.glob("[0-9][0-9][0-9][0-9]_*.sql")):
        n = int(f.name[:4])
        if n > version:
            con.executescript(f.read_text(encoding="utf-8"))
            version = con.execute("PRAGMA user_version").fetchone()[0]
    return version


class MissionDB:
    """Write API used by the Smriti process. Every method commits immediately (autocommit + WAL)."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.con = connect(self.path)
        migrate(self.con)
        self.mission_id: int | None = None
        self._drone_ids: dict[int, int] = {}
        self._survivor_ids: dict[int, int] = {}

    def close(self) -> None:
        self.con.close()

    # ------------------------------------------------------------------ mission and fleet
    def start_mission(self, name: str, fleet: Any, source_path: str | None, kind: str = "FIELD",
                      yaml_text: str | None = None) -> int:
        now = time.time()
        c = self.con
        c.execute("BEGIN")
        try:
            cur = c.execute("INSERT INTO missions(name, kind, started_at) VALUES (?,?,?)", (name, kind, now))
            mid = cur.lastrowid
            text = yaml_text if yaml_text is not None else json.dumps(fleet.snapshot(), sort_keys=True)
            snap = c.execute("INSERT INTO fleet_snapshots(mission_id, preset, source_path, yaml_text, sha256, created_at)"
                             " VALUES (?,?,?,?,?,?)",
                             (mid, fleet.preset, source_path, text, fleet.source_sha256 or "-", now)).lastrowid
            for d in fleet.drones:
                did = c.execute(
                    "INSERT INTO drones(mission_id, snapshot_id, sysid, name, role, radio, kits_loaded, search,"
                    " video_type, video_channel, video_capture) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (mid, snap, d.sysid, d.name, d.role, d.radio, d.kits, int(bool(d.search)), d.video.type,
                     d.video.channel, None if d.video.capture is None else str(d.video.capture))).lastrowid
                self._drone_ids[d.sysid] = did
                for i, b in enumerate(d.bays):
                    c.execute("INSERT INTO bays(drone_id, bay_index, servo, pwm_hold, pwm_release) VALUES (?,?,?,?,?)",
                              (did, i, b.servo, b.pwm_hold, b.pwm_release))
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK")
            raise
        self.mission_id = mid
        return mid

    def resume_mission(self, mission_id: int) -> None:
        """Re-attach to an open mission after a Smriti restart (Vishnu C4) instead of starting a new one."""
        self.mission_id = mission_id
        self._drone_ids = {r[0]: r[1] for r in self.con.execute(
            "SELECT sysid, drone_id FROM drones WHERE mission_id=?", (mission_id,))}
        self._survivor_ids = {r[0]: r[1] for r in self.con.execute(
            "SELECT sid, survivor_id FROM survivors WHERE mission_id=?", (mission_id,))}

    def drone_id(self, sysid: int) -> int | None:
        return self._drone_ids.get(sysid)

    def set_phase(self, brahma_phase: str, t: float | None = None, aborted: bool = False) -> None:
        phase = "ABORTED" if aborted else PHASE_TO_DB[brahma_phase]
        self.con.execute("UPDATE missions SET phase=? WHERE mission_id=?", (phase, self.mission_id))
        if phase in ("DONE", "ABORTED"):
            self.con.execute("UPDATE missions SET ended_at=COALESCE(ended_at, ?) WHERE mission_id=?",
                             (t or time.time(), self.mission_id))

    def set_boundary(self, boundary: list[list[float]] | None) -> None:
        geo = None
        if boundary:
            ring = [[lon, lat] for lat, lon in boundary]
            ring.append(ring[0])
            geo = json.dumps({"type": "Polygon", "coordinates": [ring]})
        self.con.execute("UPDATE missions SET boundary=? WHERE mission_id=?", (geo, self.mission_id))

    def set_t_start(self, t_start: float | None) -> None:
        if t_start:
            self.con.execute("UPDATE missions SET t_start=COALESCE(t_start, ?) WHERE mission_id=?",
                             (t_start, self.mission_id))

    # ------------------------------------------------------------------ telemetry and states
    def add_telemetry(self, rows: Iterable[dict], t: float) -> int:
        data = []
        for r in rows:
            did = self._drone_ids.get(r["sysid"])
            if did is None:
                continue
            data.append((did, t, r.get("lat"), r.get("lon"), r.get("alt_rel_m"), r.get("heading_deg"),
                         r.get("battery_pct"), r.get("mode"), int(bool(r.get("armed"))), int(bool(r.get("link_ok")))))
        self.con.executemany("INSERT INTO telemetry(drone_id, t, lat, lon, alt_rel_m, heading_deg, battery_pct,"
                             " flight_mode, armed, link_ok) VALUES (?,?,?,?,?,?,?,?,?,?)", data)
        return len(data)

    def add_drone_state(self, sysid: int, state: str, t: float, reason: str | None = None) -> None:
        did = self._drone_ids.get(sysid)
        if did is not None:
            self.con.execute("INSERT INTO drone_states(drone_id, t, state, reason) VALUES (?,?,?,?)",
                             (did, t, state, reason))

    def add_delay(self, sysid: int, capture: str, delay_ms: float, drift_ms: float, source: str, t: float) -> None:
        did = self._drone_ids.get(sysid)
        if did is not None:
            self.con.execute("INSERT INTO delay_chains(drone_id, capture, delay_ms, drift_ms, source, t)"
                             " VALUES (?,?,?,?,?,?)", (did, capture, delay_ms, drift_ms, source, t))

    # ------------------------------------------------------------------ detections
    def add_detection(self, det: dict, model: str | None = None) -> int | None:
        """garuda.det -> frames (upsert) + detections + geotags (when lat/lon present). Returns det_id."""
        did = self._drone_ids.get(det["sysid"])
        if did is None:
            return None
        c = self.con
        row = c.execute("SELECT frame_id FROM frames WHERE drone_id=? AND cam_seq=?", (did, det["cam_seq"])).fetchone()
        if row:
            fid = row[0]
        else:
            fid = c.execute("INSERT INTO frames(drone_id, cam_seq, t_capture, t_frame, pose_src, pose_lat, pose_lon)"
                            " VALUES (?,?,?,?,?,?,?)",
                            (did, det["cam_seq"], det["t_capture"], det["t_frame"], det["pose_src"],
                             det.get("lat"), det.get("lon"))).lastrowid
        x1, y1, x2, y2 = (float(v) for v in det["bbox"])
        purpose = "NADIR_RETAG" if det.get("purpose") == "NADIR_RETAG" else "SEARCH"
        det_id = c.execute("INSERT INTO detections(frame_id, cls, conf, x1, y1, x2, y2, model, purpose)"
                           " VALUES (?,?,?,?,?,?,?,?,?)",
                           (fid, det["cls"], float(det["conf"]), x1, y1, x2, y2, model, purpose)).lastrowid
        if det.get("lat") is not None and det.get("lon") is not None:
            c.execute("INSERT INTO geotags(det_id, lat, lon, sigma_m, source, t) VALUES (?,?,?,?,?,?)",
                      (det_id, det["lat"], det["lon"], float(det.get("sigma_m") or 0.0), det["pose_src"], det["t"]))
        return det_id

    # ------------------------------------------------------------------ survivors and deliveries
    def upsert_survivors(self, rows: Iterable[dict]) -> None:
        for r in rows:
            found = self._drone_ids.get(r["found_by"]) if r.get("found_by") is not None else None
            sid = r["sid"]
            if sid in self._survivor_ids:
                self.con.execute("UPDATE survivors SET lat=?, lon=?, sigma_m=?, n_hits=?, status=?, last_seen=?"
                                 " WHERE survivor_id=?",
                                 (r["lat"], r["lon"], r["sigma_m"], r["n_hits"], r["status"], time.time(),
                                  self._survivor_ids[sid]))
            else:
                self._survivor_ids[sid] = self.con.execute(
                    "INSERT INTO survivors(mission_id, sid, lat, lon, sigma_m, n_hits, status, first_seen, last_seen,"
                    " found_by) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (self.mission_id, sid, r["lat"], r["lon"], r["sigma_m"], r["n_hits"], r["status"],
                     r["first_seen"], r["first_seen"], found)).lastrowid

    def upsert_tasks(self, rows: Iterable[dict]) -> None:
        for r in rows:
            sv = self._survivor_ids.get(r["sid"])
            did = self._drone_ids.get(r["sysid"])
            if sv is None or did is None:
                continue
            bay = self.con.execute("SELECT bay_id FROM bays WHERE drone_id=? AND bay_index=?",
                                   (did, r["bay"])).fetchone()
            if bay is None:
                continue
            prev = self.con.execute("SELECT delivery_id, state FROM deliveries WHERE mission_id=? AND tid=?",
                                    (self.mission_id, r["tid"])).fetchone()
            done_t = time.time() if r["state"] in ("DONE", "FAILED", "CANCELLED") else None
            if prev is None:
                self.con.execute("INSERT INTO deliveries(mission_id, tid, survivor_id, drone_id, bay_id, kind, state,"
                                 " cost, t_assigned, t_done) VALUES (?,?,?,?,?,?,?,?,?,?)",
                                 (self.mission_id, r["tid"], sv, did, bay[0], r["kind"], r["state"], r.get("cost"),
                                  r["t_assigned"], done_t))
            elif prev["state"] != r["state"]:
                self.con.execute("UPDATE deliveries SET state=?, t_done=COALESCE(t_done, ?) WHERE delivery_id=?",
                                 (r["state"], done_t, prev["delivery_id"]))
            if r.get("t_release") and r["state"] in ("RELEASED", "DONE"):
                self._record_drop(r, bay[0])

    def _record_drop(self, task: dict, bay_id: int) -> None:
        dl = self.con.execute("SELECT delivery_id FROM deliveries WHERE mission_id=? AND tid=?",
                              (self.mission_id, task["tid"])).fetchone()[0]
        if self.con.execute("SELECT 1 FROM drops WHERE delivery_id=?", (dl,)).fetchone():
            return
        pos = self.con.execute("SELECT lat, lon, alt_rel_m FROM v_fleet_latest WHERE drone_id="
                               "(SELECT drone_id FROM deliveries WHERE delivery_id=?)", (dl,)).fetchone()
        lat, lon, alt = (pos["lat"], pos["lon"], pos["alt_rel_m"]) if pos and pos["lat"] is not None else (0.0, 0.0, None)
        self.con.execute("INSERT INTO drops(delivery_id, t_release, lat, lon, alt_rel_m, aligned, servo_acked)"
                         " VALUES (?,?,?,?,?,1,1)", (dl, task["t_release"], lat, lon, alt))
        self.con.execute("UPDATE bays SET state='RELEASED' WHERE bay_id=?", (bay_id,))

    # ------------------------------------------------------------------ events
    def add_event(self, source: str, topic: str, level: str, message: str, payload: dict | None = None,
                  sysid: int | None = None, t: float | None = None) -> None:
        level = level if level in ("DEBUG", "INFO", "WARN", "ERROR", "CRITICAL") else "INFO"
        self.con.execute("INSERT INTO events(mission_id, drone_id, t, source, topic, level, message, payload)"
                         " VALUES (?,?,?,?,?,?,?,?)",
                         (self.mission_id, self._drone_ids.get(sysid) if sysid is not None else None,
                          t or time.time(), source, topic, level, message,
                          json.dumps(payload, default=str) if payload is not None else None))


# ---------------------------------------------------------------------- read helpers (any process)
def latest_mission(con: sqlite3.Connection) -> sqlite3.Row | None:
    return con.execute("SELECT * FROM missions ORDER BY mission_id DESC LIMIT 1").fetchone()


def fleet_latest(con: sqlite3.Connection, mission_id: int) -> list[dict]:
    return [dict(r) for r in con.execute("SELECT * FROM v_fleet_latest WHERE mission_id=? ORDER BY sysid",
                                         (mission_id,))]


def survivors(con: sqlite3.Connection, mission_id: int) -> list[dict]:
    return [dict(r) for r in con.execute("SELECT * FROM survivors WHERE mission_id=? ORDER BY sid", (mission_id,))]


def recent_detections(con: sqlite3.Connection, mission_id: int, limit: int = 50) -> list[dict]:
    q = ("SELECT d.det_id, dr.sysid, dr.name, f.cam_seq, f.t_frame, d.cls, d.conf, d.purpose, g.lat, g.lon,"
         " g.sigma_m, g.source FROM detections d JOIN frames f ON f.frame_id=d.frame_id"
         " JOIN drones dr ON dr.drone_id=f.drone_id LEFT JOIN geotags g ON g.det_id=d.det_id"
         " WHERE dr.mission_id=? ORDER BY d.det_id DESC LIMIT ?")
    return [dict(r) for r in con.execute(q, (mission_id, limit))]


def events(con: sqlite3.Connection, mission_id: int, limit: int = 100) -> list[dict]:
    return [dict(r) for r in con.execute("SELECT t, source, topic, level, message FROM events WHERE mission_id=?"
                                         " ORDER BY event_id DESC LIMIT ?", (mission_id, limit))]
