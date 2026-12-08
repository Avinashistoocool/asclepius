"""Kinematic copter simulator for ``--sim`` (no radios). Not a flight model: enough to drive the whole stack.

Behaviour follows ArduCopter closely enough for Brahma/Dhanvantari/Vishnu: GUIDED takeoff and goto, AUTO along
the uploaded mission (ends in RTL), RTL climbs to its RTL_ALT, flies home and lands, LAND descends in place.
"""
from __future__ import annotations

import math
import os

from ..common import geo

HOME = (28.5466, 77.1930)          # same field origin as swarm_lab/examples/fake_vehicle.py
CRUISE_MS = float(os.environ.get("SANJEEVANI_SIM_SPEED", "8"))
CLIMB_MS, SINK_MS = 3.0, 1.5
MODES = ("STABILIZE", "GUIDED", "AUTO", "LOITER", "RTL", "LAND", "BRAKE")


class SimDrone:
    def __init__(self, sysid: int, index: int):
        self.sysid = sysid
        self.home = (HOME[0] + index * 5e-5, HOME[1])
        self.lat, self.lon, self.alt = self.home[0], self.home[1], 0.0
        self.mode, self.armed = "STABILIZE", False
        self.heading, self.speed, self.climb = 0.0, 0.0, 0.0
        self.items: list[dict] = []
        self.seq = 0
        self.target: tuple[float, float, float] | None = None
        self.battery = 100.0
        self.params: dict[str, float] = {"RTL_ALT": 1500.0}
        self.servos: dict[int, int] = {}

    # ------------------------------------------------------------------ commands (return (ok, detail))
    def command(self, kind: str, a: dict) -> tuple[bool, str]:
        if kind == "SET_MODE":
            mode = str(a.get("mode", "")).upper()
            if mode not in MODES:
                return False, f"unknown mode {mode}"
            if mode == "AUTO" and not self.items:
                return False, "no mission"
            if mode == "AUTO" and self.seq == 0:
                self.seq = 1 if len(self.items) > 1 else 0
            self.mode = mode
            if mode == "GUIDED":
                self.target = (self.lat, self.lon, self.alt)
            return True, "ok"
        if kind == "ARM":
            if a.get("arm", True):
                if self.mode not in ("GUIDED", "STABILIZE", "LOITER"):
                    return False, "arm refused in " + self.mode
                self.armed = True
            else:
                if self.alt > 0.5:
                    return False, "disarm refused: airborne"
                self.armed = False
            return True, "ok"
        if kind == "TAKEOFF":
            if not self.armed or self.mode != "GUIDED":
                return False, "takeoff needs GUIDED and armed"
            self.target = (self.lat, self.lon, float(a["alt_m"]))
            return True, "ok"
        if kind == "MISSION_UPLOAD":
            self.items = [dict(i) for i in a.get("items", [])]
            self.seq = 0
            return True, f"{len(self.items)} items"
        if kind == "MISSION_SET_CURRENT":
            seq = int(a["seq"])
            if not 0 <= seq < len(self.items):
                return False, "seq out of range"
            self.seq = seq
            return True, "ok"
        if kind in ("GOTO", "POSITION_TARGET"):
            if self.mode != "GUIDED":
                return False, "needs GUIDED"
            self.target = (float(a["lat"]), float(a["lon"]), float(a.get("alt_m", self.alt)))
            return True, "ok"
        if kind == "SERVO":
            self.servos[int(a["servo"])] = int(a["pwm"])
            return True, "ok"
        if kind == "PARAM_SET":
            self.params[str(a["name"])] = float(a["value"])
            return True, f"{a['name']}={float(a['value']):g}"
        if kind == "RTL":
            self.mode = "RTL"
            return True, "ok"
        if kind == "LAND":
            self.mode = "LAND"
            return True, "ok"
        return False, f"unsupported {kind}"

    # ------------------------------------------------------------------ motion
    def _dist(self, lat: float, lon: float) -> float:
        return geo.dist_m(self.lat, self.lon, lat, lon)

    def step(self, dt: float) -> None:
        target = None
        if not self.armed:
            self.speed = self.climb = 0.0
            return
        if self.mode == "GUIDED":
            target = self.target
        elif self.mode == "AUTO":
            while self.seq < len(self.items) and self.items[self.seq].get("cmd", 16) == 20:
                self.mode = "RTL"
                break
            if self.mode == "AUTO":
                if self.seq >= len(self.items):
                    self.mode = "RTL"
                else:
                    it = self.items[self.seq]
                    target = (float(it["lat"]), float(it["lon"]), float(it.get("alt_m", 25.0)))
                    if self._dist(*target[:2]) < 1.5 and abs(self.alt - target[2]) < 1.0:
                        self.seq += 1
        if self.mode == "RTL":
            rtl_alt = self.params.get("RTL_ALT", 1500.0) / 100.0
            if self._dist(*self.home) > 1.0:
                if self.alt < rtl_alt - 0.5:
                    target = (self.lat, self.lon, rtl_alt)
                else:
                    target = (self.home[0], self.home[1], max(self.alt, rtl_alt))
            else:
                target = (self.home[0], self.home[1], 0.0)
        elif self.mode == "LAND":
            target = (self.lat, self.lon, 0.0)
        if target is None:
            self.speed = self.climb = 0.0
        else:
            e, n = geo.to_en(target[0], target[1], self.lat, self.lon)
            horiz = math.hypot(e, n)
            move = min(horiz, CRUISE_MS * dt)
            if horiz > 0.01:
                self.heading = math.degrees(math.atan2(e, n)) % 360.0
                self.lat, self.lon = geo.from_en(move * e / horiz, move * n / horiz, self.lat, self.lon)
            rise = max(-SINK_MS * dt, min(CLIMB_MS * dt, target[2] - self.alt))
            self.alt = max(0.0, self.alt + rise)
            self.speed, self.climb = move / dt, rise / dt
        if self.alt < 0.1 and self.mode in ("LAND", "RTL") and (self.mode == "LAND" or self._dist(*self.home) < 1.5):
            self.armed, self.alt = False, 0.0
        drain = 0.09 if self.armed else 0.002     # ~18 min hover endurance in %/s
        self.battery = max(0.0, self.battery - drain * dt)

    # ------------------------------------------------------------------ telemetry (mav.rx data dicts)
    def fast(self) -> list[tuple[str, dict]]:
        return [("GLOBAL_POSITION_INT", {"lat": int(self.lat * 1e7), "lon": int(self.lon * 1e7),
                                         "relative_alt": int(self.alt * 1000), "hdg": int(self.heading * 100),
                                         "vx": int(self.speed * 100 * math.cos(math.radians(self.heading))),
                                         "vy": int(self.speed * 100 * math.sin(math.radians(self.heading))),
                                         "vz": int(-self.climb * 100)}),
                ("ATTITUDE", {"roll": 0.0, "pitch": -0.05 * self.speed / max(CRUISE_MS, 1.0),
                              "yaw": math.radians(self.heading)})]

    def slow(self) -> list[tuple[str, dict]]:
        return [("HEARTBEAT", {"mode": self.mode, "armed": self.armed}),
                ("BATTERY_STATUS", {"battery_remaining": int(self.battery)}),
                ("GPS_RAW_INT", {"fix_type": 3, "satellites_visible": 14}),
                ("MISSION_CURRENT", {"seq": self.seq, "total": len(self.items)})]
