"""Kala process: frame-to-pose sync (09b).

* Keeps a 5 s pose buffer per drone from Narada's ``mav.rx`` (10 Hz position + attitude).
* Owns the per-drone video-chain delay ``d_chain``: the YAML ``video.delay_ms`` (LED calibration), or
  the sim value. Publishes ``kala.delay`` at 1 Hz; Garuda applies it as ``t_frame = t_capture - d_chain``.
* Publishes ``kala.pose`` (interpolated at ``t_frame``) for each camera at 2 Hz, for Smriti and Sanjaya.
  Garuda interpolates with the same :mod:`kala.sync` code in-process, so a geotag never waits on the bus.
* A MAVLink gap > 500 ms marks the pose ``OSD`` (the OCR backup reads the Walksnail OSD; stubbed until
  the bench test, so the pose is then the last MAVLink one with a widened sigma in Garuda).
"""
from __future__ import annotations

import logging
import time

from ..common import bus, cli
from ..common import contract as C
from ..common.config import load_fleet
from .sync import MAX_GAP_MS, PoseBuffer

log = logging.getLogger("kala")
SIM_DELAY_MS = 150.0
DEFAULT_DELAY_MS = 150.0
POSE_HZ = 10.0


class Kala(bus.Worker):
    name = "kala"
    topics = (C.MAV_RX, C.GARUDA_FRAME)
    tick_hz = 20.0

    def setup(self) -> None:
        args = self.opts["args"]
        self.fleet = load_fleet(args.fleet)
        self.sim = bool(args.sim)
        self.buf = {d.sysid: PoseBuffer() for d in self.fleet.drones}
        self.delay = {}
        self.source = {}
        for d in self.fleet.drones:
            if d.video.type == "none":
                continue
            if self.sim:
                self.delay[d.sysid], self.source[d.sysid] = SIM_DELAY_MS, "SEED"
            elif d.video.delay_ms is not None:
                self.delay[d.sysid], self.source[d.sysid] = float(d.video.delay_ms), "SEED"
            else:
                self.delay[d.sysid], self.source[d.sysid] = DEFAULT_DELAY_MS, "SEED"
                log.warning("%s: no video.delay_ms in the fleet YAML; using %.0f ms until LED calibration",
                            d.name, DEFAULT_DELAY_MS)
        self.last_frame: dict[int, float] = {}
        self.t_pose: dict[int, float] = {}
        self._t_delay = 0.0

    def on_message(self, msg: dict) -> None:
        topic = msg["topic"]
        if topic.startswith(C.MAV_RX):
            b = self.buf.get(msg["sysid"])
            if b is not None:
                b.feed(msg["msg"], msg["data"], msg["t"])
        elif topic == C.GARUDA_FRAME:
            self.last_frame[msg["sysid"]] = float(msg["t_capture"])

    def tick(self) -> None:
        now = time.monotonic()
        if now - self._t_delay >= 1.0:
            self._t_delay = now
            for sysid, d in self.delay.items():
                self.pub.send(C.KALA_DELAY, sysid=sysid, delay_ms=d, drift_ms=0.0, source=self.source[sysid])
        for sysid, t_cap in self.last_frame.items():
            if now - self.t_pose.get(sysid, 0.0) < 1.0 / POSE_HZ:
                continue
            self.t_pose[sysid] = now
            t_frame = t_cap - self.delay.get(sysid, DEFAULT_DELAY_MS) / 1000.0
            r = self.buf[sysid].at(t_frame) if sysid in self.buf else None
            if r is None:
                continue
            p, gap = r
            self.pub.send(C.KALA_POSE, sysid=sysid, t_frame=t_frame, lat=p.lat, lon=p.lon, alt_rel_m=p.alt_rel_m,
                          roll=p.roll, pitch=p.pitch, yaw=p.yaw,
                          pose_src="MAVLINK" if gap <= MAX_GAP_MS else "OSD", gap_ms=round(gap, 1))


def main(argv: list[str] | None = None) -> None:
    Kala(args=cli.parse("kala", argv)).run()


if __name__ == "__main__":
    main()
