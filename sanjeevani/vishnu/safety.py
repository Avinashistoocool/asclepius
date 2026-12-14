"""Vishnu safety: recall, abort, low battery, video loss and the landing sequencer (11-failsafe, C11, C12).

Watches Brahma's ``state.*`` and sends flight-safety commands to Narada at priority 0:

* Mission clock T+14:00 -> ``vishnu.alert T14_RECALL`` (Brahma moves to RECALL) and recall the fleet.
* RECALL (operator or T+14:00) -> every airborne drone gets its own ``RTL_ALT`` layer (3 m apart, C11) then RTL.
* ABORT -> LAND in place for every airborne drone.
* Low battery -> RTL that drone (the FC ``BATT_LOW_*`` failsafe is the primary layer).
* Video lost > 2 s -> alert only; the drone continues AUTO (C12).
* Landing sequencer: one drone at a time descends onto the pad; the others hold at their layer over home,
  lowest battery first.
"""
from __future__ import annotations

import logging
import threading
import time

from ..common import bus, cli, geo, mavcmd
from ..common import contract as C
from ..common.config import load_fleet

log = logging.getLogger("vishnu.safety")
T14_S = 14 * 60
RTL_BASE_M = 15.0
RTL_LAYER_M = 3.0
LOW_BATTERY_PCT = 25.0
PAD_RADIUS_M = 6.0
LANDED_ALT_M = 0.5


class Safety(bus.Worker):
    name = "vishnu-safety"
    topics = (C.STATE_MISSION, C.STATE_DRONES, C.GARUDA_VIDEO)
    tick_hz = 5.0

    def setup(self) -> None:
        self.fleet = load_fleet(self.opts["args"].fleet)
        self.home: dict[int, tuple[float, float]] = {}
        self.drones: dict[int, dict] = {}
        self.phase = "SETUP"
        self.t_start = None
        self.aborted = False
        self.recalled = False
        self.landed_all = False
        self.t14_sent = False
        self.low_batt: set[int] = set()
        self.video: dict[int, bool] = {}
        self.layer: dict[int, float] = {}
        self.slot: int | None = None
        self.recall_sent: set[int] = set()
        self.holding: set[int] = set()
        self.busy: set[int] = set()
        self.lock = threading.Lock()

    # ------------------------------------------------------------------ helpers
    def alert(self, level: str, code: str, text: str, sysid: int | None = None) -> None:
        log.log(logging.WARNING if level != "INFO" else logging.INFO, "%s %s", code, text)
        self.pub.send(C.VISHNU_ALERT, level=level, sysid=sysid, code=code, text=text)

    def run_steps(self, sysid: int, steps: list[tuple[str, dict]], why: str) -> None:
        """Send steps to Narada in a thread so the tick keeps running; one sequence per drone at a time."""
        with self.lock:
            if sysid in self.busy:
                return
            self.busy.add(sysid)

        def go() -> None:
            try:
                for kind, args in steps:
                    r = mavcmd.send(self.ctx, "vishnu", sysid, kind, args, 5.0)
                    if not r.get("ok"):
                        self.alert("ERROR", "SAFETY_CMD_FAILED", f"{why}: {kind} failed ({r.get('detail')})", sysid)
                        return
            finally:
                with self.lock:
                    self.busy.discard(sysid)

        threading.Thread(target=go, name=f"safety-{sysid}", daemon=True).start()

    def airborne(self, d: dict) -> bool:
        return bool(d.get("armed")) and d.get("state") not in ("LANDED",)

    # ------------------------------------------------------------------ bus
    def on_message(self, msg: dict) -> None:
        t = msg["topic"]
        if t == C.STATE_MISSION:
            self.phase, self.t_start = msg["phase"], msg["t_start"]
            self.aborted = bool(msg["progress"].get("aborted"))
        elif t == C.STATE_DRONES:
            for r in msg["drones"]:
                s = r["sysid"]
                self.drones[s] = r
                if s not in self.home and r["lat"] is not None and not r["armed"]:
                    self.home[s] = (r["lat"], r["lon"])
        elif t == C.GARUDA_VIDEO:
            s, ok = msg["sysid"], bool(msg["ok"])
            if self.video.get(s, True) != ok and self.phase in ("SEARCH", "DELIVER", "RECALL"):
                if ok:
                    self.alert("INFO", "VIDEO_BACK", "video restored", s)
                else:
                    self.alert("WARN", "VIDEO_LOST", "no frames for 2 s: continuing AUTO, sector marked unseen", s)
            self.video[s] = ok

    def tick(self) -> None:
        now = time.time()
        if self.t_start and not self.t14_sent and now - self.t_start >= T14_S and self.phase in ("SEARCH", "DELIVER"):
            self.t14_sent = True
            self.alert("CRITICAL", "T14_RECALL", "mission clock T+14:00: recalling the fleet")
            self.recall()
        if self.phase == "RECALL":
            if self.aborted:
                self.land_all()
            else:
                self.recall()
        if self.phase in ("SEARCH", "DELIVER"):
            for s, d in self.drones.items():
                b = d.get("battery_pct")
                if b is not None and b < LOW_BATTERY_PCT and self.airborne(d) and s not in self.low_batt:
                    self.low_batt.add(s)
                    self.alert("WARN", "LOW_BATTERY", f"battery {b:.0f}%: RTL", s)
                    self.layer.setdefault(s, RTL_BASE_M + RTL_LAYER_M * len(self.layer))
                    self.run_steps(s, [("PARAM_SET", {"name": "RTL_ALT", "value": self.layer[s] * 100}),
                                       ("SET_MODE", {"mode": "RTL"})], "low battery")
        if not self.aborted:
            self.sequence_landing()

    # ------------------------------------------------------------------ recall / abort
    def recall(self) -> None:
        # Called every tick in RECALL: a drone still finishing its START sequence arms later and must be caught too.
        air = sorted((s for s, d in self.drones.items() if self.airborne(d) and s not in self.recall_sent),
                     key=lambda s: self.drones[s].get("battery_pct") or 0.0)
        for s in air:
            self.recall_sent.add(s)
            if s not in self.layer:
                self.layer[s] = RTL_BASE_M + RTL_LAYER_M * len(self.layer)
            self.run_steps(s, [("PARAM_SET", {"name": "RTL_ALT", "value": self.layer[s] * 100}),
                               ("SET_MODE", {"mode": "RTL"})], "recall")
        if air:
            self.alert("WARN", "RECALL", f"RTL on staggered layers for {len(air)} drones")
        self.recalled = True

    def land_all(self) -> None:
        if self.landed_all:
            return
        self.landed_all = True
        for s, d in self.drones.items():
            if self.airborne(d):
                with self.lock:
                    self.busy.discard(s)  # ABORT pre-empts any running sequence
                self.run_steps(s, [("SET_MODE", {"mode": "LAND"})], "abort")
        self.alert("CRITICAL", "ABORT", "LAND in place for the whole fleet")

    # ------------------------------------------------------------------ landing sequencer (C11)
    def sequence_landing(self) -> None:
        if self.slot is not None:
            d = self.drones.get(self.slot, {})
            if not d.get("armed") or (d.get("alt_rel_m") or 0.0) < LANDED_ALT_M:
                self.slot = None
        near = []
        for s, d in self.drones.items():
            if s not in self.home or not self.airborne(d) or d.get("lat") is None:
                continue
            if d.get("mode") not in ("RTL", "GUIDED") or s not in self.layer:
                continue
            if geo.dist_m(d["lat"], d["lon"], *self.home[s]) <= PAD_RADIUS_M:
                near.append(s)
        near.sort(key=lambda s: self.drones[s].get("battery_pct") or 0.0)
        for s in near:
            if self.slot is None:
                self.slot = s
                if s in self.holding:
                    self.holding.discard(s)
                    self.run_steps(s, [("SET_MODE", {"mode": "LAND"})], "landing slot")
            elif s != self.slot and s not in self.holding and self.drones[s].get("mode") == "RTL":
                self.holding.add(s)
                lat, lon = self.home[s]
                self.run_steps(s, [("SET_MODE", {"mode": "GUIDED"}),
                                   ("GOTO", {"lat": lat, "lon": lon, "alt_m": self.layer[s]})], "hold for pad")


def main(argv: list[str] | None = None) -> None:
    Safety(args=cli.parse("vishnu.safety", argv)).run()


if __name__ == "__main__":
    main()
