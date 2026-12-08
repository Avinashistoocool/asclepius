"""Smriti process: the single writer of the mission database (SANJEEVANI.md §2, 03-data-model).

Every other process reads the DB read-only (``smriti.db.open_readonly``) or listens on the bus.
A launch gets one ``missions`` row named by ``SANJEEVANI_RUN_TOKEN`` (set by Vishnu root); a Smriti restart
inside the same launch re-attaches to that row.
"""
from __future__ import annotations

import logging
import os
import sqlite3
import time
from pathlib import Path

from ..common import bus, cli
from ..common import contract as C
from ..common.config import load_fleet
from .db import MissionDB

log = logging.getLogger("smriti")
TELEMETRY_HZ = 2.0
DB_NAME = "sanjeevani.db"


class Smriti(bus.Worker):
    name = "smriti"
    topics = (C.STATE_MISSION, C.STATE_DRONES, C.STATE_SURVIVORS, C.STATE_TASKS, C.GARUDA_DET, C.KALA_DELAY,
              C.VISHNU_ALERT, C.UI_CMD, C.SYS_EVENT, C.MAV_CMD_RESULT)
    tick_hz = 5.0

    def setup(self) -> None:
        args = self.opts["args"]
        fleet_path = Path(args.fleet)
        self.fleet = load_fleet(fleet_path)
        self.capture = {d.sysid: str(d.video.capture or d.video.type) for d in self.fleet.drones}
        self.db = MissionDB(Path(args.run_dir) / DB_NAME)
        token = os.environ.get("SANJEEVANI_RUN_TOKEN") or time.strftime("run-%Y%m%d-%H%M%S")
        row = self.db.con.execute("SELECT mission_id FROM missions WHERE name=? AND ended_at IS NULL"
                                  " ORDER BY mission_id DESC LIMIT 1", (token,)).fetchone()
        if row:
            self.db.resume_mission(row[0])
            log.info("re-attached to mission %d (%s)", row[0], token)
        else:
            kind = "SITL" if args.sim else "FIELD"
            mid = self.db.start_mission(token, self.fleet, str(fleet_path), kind,
                                        fleet_path.read_text(encoding="utf-8"))
            log.info("mission %d (%s, %s, preset %s)", mid, token, kind, self.fleet.preset)
        self.phase = None
        self.boundary = None
        self.t_start = None
        self.states: dict[int, str] = {}
        self.drones: list[dict] = []
        self.delays: dict[int, tuple] = {}
        self._last_tel = 0.0

    def on_message(self, msg: dict) -> None:
        try:
            self._write(msg)
        except sqlite3.Error as exc:
            # one rejected row must not take the single writer down (it would crash-loop on the same input)
            log.error("rejected %s: %s", msg.get("topic"), exc)

    def _write(self, msg: dict) -> None:
        topic, t, db = msg["topic"], float(msg["t"]), self.db
        if topic == C.STATE_MISSION:
            aborted = bool(msg["progress"].get("aborted"))
            if (msg["phase"], aborted) != self.phase:
                self.phase = (msg["phase"], aborted)
                db.set_phase(msg["phase"], t, aborted and msg["phase"] in ("RECALL", "DONE"))
                db.add_event("brahma", topic, "INFO", f"phase {msg['phase']}", None, None, t)
            if msg["boundary"] != self.boundary:
                self.boundary = msg["boundary"]
                db.set_boundary(self.boundary)
            if msg["t_start"] and msg["t_start"] != self.t_start:
                self.t_start = msg["t_start"]
                db.set_t_start(self.t_start)
        elif topic == C.STATE_DRONES:
            self.drones = msg["drones"]
            for r in self.drones:
                if self.states.get(r["sysid"]) != r["state"]:
                    self.states[r["sysid"]] = r["state"]
                    db.add_drone_state(r["sysid"], r["state"], t)
        elif topic == C.STATE_SURVIVORS:
            db.upsert_survivors(msg["survivors"])
        elif topic == C.STATE_TASKS:
            db.upsert_tasks(msg["tasks"])
        elif topic == C.GARUDA_DET:
            db.add_detection(msg, "sim" if self.opts["args"].sim else None)
        elif topic == C.KALA_DELAY:
            key = (msg["delay_ms"], msg["drift_ms"], msg["source"])
            if self.delays.get(msg["sysid"]) != key:     # kala.delay is 1 Hz; keep only changes
                self.delays[msg["sysid"]] = key
                db.add_delay(msg["sysid"], self.capture.get(msg["sysid"], "-"), msg["delay_ms"], msg["drift_ms"],
                             msg["source"], t)
        elif topic == C.VISHNU_ALERT:
            db.add_event("vishnu", topic, msg["level"], f"{msg['code']}: {msg['text']}", None, msg["sysid"], t)
        elif topic == C.UI_CMD:
            db.add_event("sanjaya", topic, "INFO", f"{msg['cmd']} by {msg['operator']}", msg["args"] or None, None, t)
        elif topic == C.SYS_EVENT:
            db.add_event(msg["src"], topic, msg["level"], msg["text"], msg["data"] or None, None, t)
        elif topic == C.MAV_CMD_RESULT and not msg["ok"]:
            db.add_event("narada", topic, "WARN", f"{msg['kind']} failed: {msg['detail']}", None, msg["sysid"], t)

    def tick(self) -> None:
        now = time.time()
        if self.drones and now - self._last_tel >= 1.0 / TELEMETRY_HZ:
            self._last_tel = now
            self.db.add_telemetry(self.drones, now)

    def teardown(self) -> None:
        self.db.close()


def main(argv: list[str] | None = None) -> None:
    Smriti(args=cli.parse("smriti", argv)).run()


if __name__ == "__main__":
    main()
