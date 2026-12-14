"""Vishwakarma process: boundary -> keep-out -> lanes -> balanced sectors -> per-drone missions (07-area-division).

Listens to ``state.mission``; whenever Brahma's boundary changes (LOAD) it plans and publishes ``plan.missions``
``[{sysid, sector_id, alt_m, items}]``. Brahma uploads them through Narada and gates READY on the read-back.
"""
from __future__ import annotations

import logging
import os
import threading

from ..common import bus, cli, geo
from ..common import contract as C
from ..common.config import load_fleet

log = logging.getLogger("vishwakarma")
SEARCH_ALT_M = 25.0      # 07: scouts search at 25 m ...
SEARCH_STAGGER_M = 2.0   # ... with a 2 m stagger
SWATH_M = 30.0           # 07: planned swath 30 m at 25 m AGL
WP, RTL = 16, 20


def plan(boundary: list[list[float]], searchers: list[int], keepout_m: float) -> list[dict]:
    """Pure planner: returns plan.missions entries for the searching drones (sysids in order)."""
    os.environ.setdefault("MPLBACKEND", "Agg")
    from shapely.geometry import Polygon

    from ..dhanvantari.fleet_manager import CameraParams, FleetManager

    if not searchers:
        return []
    lat0, lon0 = geo.centroid(boundary)
    xy = [geo.to_en(p[0], p[1], lat0, lon0) for p in boundary]
    inner = Polygon(xy).buffer(-keepout_m)
    if inner.is_empty or inner.geom_type != "Polygon":
        inner = Polygon(xy)  # field too small for the keep-out: plan on the boundary itself
        log.warning("keep-out %.1f m leaves no single polygon; planning on the raw boundary", keepout_m)
    cam = CameraParams(altitude_m=SEARCH_ALT_M)
    overlap = max(0.0, 1.0 - SWATH_M / cam.footprint_width())
    fm = FleetManager(list(inner.exterior.coords)[:-1], cam, num_search_drones=len(searchers),
                      overlap_fraction=overlap)
    plans = fm.balance_across_fleet()
    out = []
    for i, sysid in enumerate(searchers):
        alt = SEARCH_ALT_M + SEARCH_STAGGER_M * i
        items = []
        lanes = plans[i].lanes if i < len(plans) else []
        for lane in lanes:
            for e, n in (lane.start, lane.end):
                lat, lon = geo.from_en(e, n, lat0, lon0)
                items.append({"cmd": WP, "lat": lat, "lon": lon, "alt_m": alt})
        if items:
            items.append({"cmd": RTL, "lat": 0.0, "lon": 0.0, "alt_m": 0.0})
        out.append({"sysid": sysid, "sector_id": i + 1, "alt_m": alt, "items": items})
    return out


class Vishwakarma(bus.Worker):
    name = "vishwakarma"
    topics = (C.STATE_MISSION,)
    tick_hz = 2.0

    def setup(self) -> None:
        self.fleet = load_fleet(self.opts["args"].fleet)
        self.searchers = [d.sysid for d in self.fleet.drones if d.search]
        self.boundary = None
        self.last = None
        self.job: threading.Thread | None = None
        self.result = None
        os.environ.setdefault("MPLBACKEND", "Agg")
        from ..dhanvantari import fleet_manager  # noqa: F401  - pay the matplotlib import before the first beat

    def on_message(self, msg: dict) -> None:
        if msg["phase"] in ("SETUP", "READY"):
            self.boundary = msg["boundary"]

    def tick(self) -> None:
        # Planning takes seconds; it runs in a thread so the heartbeat stays inside Vishnu's 1 s window (C4).
        if self.job is None and self.boundary and self.boundary != self.last:
            self.last = self.boundary
            self.result = None
            self.job = threading.Thread(target=self._plan, args=(self.boundary,), daemon=True)
            self.job.start()
        if self.job is not None and not self.job.is_alive():
            self.job = None
            res, self.result = self.result, None
            if isinstance(res, Exception):
                self.pub.send(C.SYS_EVENT, level="ERROR", text=f"vishwakarma: planning failed: {res}", data={})
            elif res is not None and res[0] == self.boundary:
                missions = res[1]
                self.pub.send(C.PLAN_MISSIONS, missions=missions)
                n = sum(len(m["items"]) for m in missions)
                log.info("planned %d sectors, %d waypoints", len(missions), n)
                self.pub.send(C.SYS_EVENT, level="INFO", text=f"vishwakarma: {len(missions)} sectors, {n} waypoints",
                              data={})

    def _plan(self, boundary: list) -> None:
        try:
            self.result = (boundary, plan(boundary, self.searchers, self.fleet.mission.keepout_m))
        except Exception as exc:  # noqa: BLE001 - report, never crash the planner
            log.exception("planning failed")
            self.result = exc


def main(argv: list[str] | None = None) -> None:
    Vishwakarma(args=cli.parse("vishwakarma", argv)).run()


if __name__ == "__main__":
    main()
