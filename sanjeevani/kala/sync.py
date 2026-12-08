"""Kala's pose buffer: 10 Hz MAVLink pose history, interpolated at ``t_frame = t_capture - delay`` (09b).

Pure functions/classes, no bus: the Kala worker uses it, and so does Garuda's simulator to draw each
frame from where the drone really was when that frame was exposed.
"""
from __future__ import annotations

import bisect
import math
import threading
from collections import deque
from dataclasses import dataclass

BUFFER_S = 5.0
MAX_GAP_MS = 500.0      # beyond this the MAVLink pose is stale -> OSD backup (09b)


@dataclass(frozen=True)
class Sample:
    t: float
    lat: float
    lon: float
    alt_rel_m: float
    roll: float
    pitch: float
    yaw: float


def _lerp_angle(a: float, b: float, f: float) -> float:
    d = (b - a + math.pi) % (2 * math.pi) - math.pi
    return (a + f * d + math.pi) % (2 * math.pi) - math.pi


class PoseBuffer:
    """Merges GLOBAL_POSITION_INT and ATTITUDE (each ~10 Hz) into time-stamped samples."""

    def __init__(self, horizon_s: float = BUFFER_S):
        self.horizon_s = horizon_s
        self._t: deque[float] = deque()
        self._s: deque[Sample] = deque()
        self._att = (0.0, 0.0, 0.0)
        self._pos: tuple[float, float, float] | None = None
        self._lock = threading.Lock()

    def feed(self, msg: str, data: dict, t: float) -> None:
        if msg == "ATTITUDE":
            self._att = (float(data.get("roll", 0.0)), float(data.get("pitch", 0.0)), float(data.get("yaw", 0.0)))
            if self._pos is None:
                return
        elif msg == "GLOBAL_POSITION_INT":
            self._pos = (data["lat"] / 1e7, data["lon"] / 1e7, data.get("relative_alt", 0) / 1000.0)
        else:
            return
        self.add(Sample(t, *self._pos, *self._att))

    def add(self, s: Sample) -> None:
        with self._lock:
            if self._t and s.t < self._t[-1]:
                return
            self._t.append(s.t)
            self._s.append(s)
            while self._t and self._t[0] < s.t - self.horizon_s:
                self._t.popleft()
                self._s.popleft()

    def latest(self) -> Sample | None:
        with self._lock:
            return self._s[-1] if self._s else None

    def at(self, t: float) -> tuple[Sample, float] | None:
        """Interpolated sample at ``t`` and the gap (ms) to the nearest real sample. None if empty."""
        with self._lock:
            if not self._s:
                return None
            ts = list(self._t)
            i = bisect.bisect_left(ts, t)
            if i <= 0:
                s = self._s[0]
                return Sample(t, s.lat, s.lon, s.alt_rel_m, s.roll, s.pitch, s.yaw), (ts[0] - t) * 1000.0
            if i >= len(ts):
                s = self._s[-1]
                return Sample(t, s.lat, s.lon, s.alt_rel_m, s.roll, s.pitch, s.yaw), (t - ts[-1]) * 1000.0
            a, b = self._s[i - 1], self._s[i]
            f = (t - a.t) / max(b.t - a.t, 1e-9)
            gap = min(t - a.t, b.t - t) * 1000.0
            return Sample(
                t,
                a.lat + f * (b.lat - a.lat),
                a.lon + f * (b.lon - a.lon),
                a.alt_rel_m + f * (b.alt_rel_m - a.alt_rel_m),
                _lerp_angle(a.roll, b.roll, f),
                _lerp_angle(a.pitch, b.pitch, f),
                _lerp_angle(a.yaw, b.yaw, f),
            ), gap
