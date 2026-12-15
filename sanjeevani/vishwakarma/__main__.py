"""Vishwakarma process: boundary -> keep-out -> sweep fronts -> per-drone missions (07-area-division).

Listens to ``state.mission``; whenever Brahma's boundary changes (LOAD) it plans and publishes ``plan.missions``
``[{sysid, sector_id, alt_m, items, planner, swath_m, length_m}]``. Brahma uploads them through Narada and gates
READY on the read-back.

The default planner is the ``swarm_lab`` sweep (level-set fronts, one lane per drone, nadir altitudes sized to the
147 deg x 62.22 deg Walksnail footprint and coverage re-verified on a grid). ``SANJEEVANI_PLANNER=lawnmower`` selects
the old parallel-lane planner explicitly; it is also used if the sweep planner fails.
"""
from __future__ import annotations

import logging
import math
import os
import sys
import threading
from pathlib import Path

from ..common import bus, cli, geo
from ..common import contract as C
from ..common.config import load_fleet
from ..garuda import camera

log = logging.getLogger("vishwakarma")
SWARM_LAB = Path(__file__).resolve().parents[2] / "swarm_lab"
# Survey band (07, D5): the sweep's required altitude is raised to the floor (a higher camera only widens the
# footprint) and capped below the 35-39 m deliverer layers so a searcher never shares a deliverer altitude.
SURVEY_MIN_ALT_M = 30.0
SURVEY_MAX_ALT_M = 33.0
SURVEY_STAGGER_M = 2.0      # per-drone altitude step inside the band
SURVEY_OVERLAP = 0.1        # swarm_lab side-overlap margin on altitude
SWEEP_GRID = 200            # coverage verification grid (cells per side)
SWEEP_METHODS = ("harmonic", "mat", "geodesic")  # tie-break order (paper: harmonic first); lawnmower never auto-picked
PATH_TOL_M, ALT_TOL_M = 1.0, 1.0
# Old lawnmower fallback (07 v0.4): parallel lanes, 30 m swath at 25 m.
LANE_ALT_M = 25.0
LANE_STAGGER_M = 2.0
LANE_SWATH_M = 30.0
WP, RTL = 16, 20


def swath_m(alt_m: float) -> float:
    """Across-track ground footprint of the nadir camera at ``alt_m``."""
    return camera.ground_width_m(alt_m)


def _length_m(items: list[dict], lat0: float, lon0: float) -> float:
    pts = [geo.to_en(it["lat"], it["lon"], lat0, lon0) for it in items if it["cmd"] == WP]
    return sum(math.dist(a, b) for a, b in zip(pts, pts[1:]))


def _inner(boundary: list[list[float]], keepout_m: float):
    from shapely.geometry import Polygon

    lat0, lon0 = geo.centroid(boundary)
    raw = Polygon([geo.to_en(p[0], p[1], lat0, lon0) for p in boundary]).buffer(0)
    inner = raw.buffer(-keepout_m)
    if inner.geom_type == "MultiPolygon":
        inner = max(inner.geoms, key=lambda g: g.area)
    if inner.is_empty or inner.area < 0.05 * raw.area:
        inner = raw  # field too small for the keep-out: plan on the boundary itself
        log.warning("keep-out %.1f m leaves no usable polygon; planning on the raw boundary", keepout_m)
    return lat0, lon0, inner


def plan(boundary: list[list[float]], searchers: list[int], keepout_m: float) -> list[dict]:
    """Pure planner: returns plan.missions entries for the searching drones (sysids in order)."""
    if os.environ.get("SANJEEVANI_PLANNER", "sweep").strip().lower() == "lawnmower":
        return plan_lawnmower(boundary, searchers, keepout_m)
    return plan_sweep(boundary, searchers, keepout_m)


def _import_sweep():
    if str(SWARM_LAB) not in sys.path:
        sys.path.insert(0, str(SWARM_LAB))
    import ardupilot_export as ax  # swarm_lab: CanvasMap, coverage_at, _segments, _simplify_run
    import nadir
    import sweep
    return ax, nadir, sweep


def plan_sweep(boundary: list[list[float]], searchers: list[int], keepout_m: float,
               method: str | None = None) -> list[dict]:
    """swarm_lab sweep planner: every method is planned, the fastest one with 100 % verified coverage wins."""
    import numpy as np

    if not searchers:
        return []
    ax, nadir, sweep = _import_sweep()
    lat0, lon0, inner = _inner(boundary, keepout_m)
    en = np.asarray(inner.exterior.coords[:-1], dtype=float)
    canvas = ax.CanvasMap.fit(en)
    polygon = ax.validate_polygon(ax.simplify_ring(canvas.to_canvas(en)))
    hfov, vfov = camera.HFOV_DEG, camera.VFOV_DEG
    result = sweep.compare(polygon.tolist(), drones=len(searchers), size=SWEEP_GRID, hfov=hfov, vfov=vfov,
                           overlap=SURVEY_OVERLAP)
    method = method or os.environ.get("SANJEEVANI_SWEEP_METHOD", "").strip().lower() or None
    candidates = [method] if method else list(SWEEP_METHODS)
    best = None
    for name in candidates:
        m = result["methods"][name]
        paths = [np.asarray(d["path"], dtype=float).reshape(-1, 2) for d in m["drones"]]
        heads = [np.asarray(d["heading"], dtype=float) for d in m["drones"]]
        alts = [np.minimum(np.clip(np.asarray(d["altitude"], dtype=float) * canvas.scale, SURVEY_MIN_ALT_M,
                                   SURVEY_MAX_ALT_M) + i * SURVEY_STAGGER_M, SURVEY_MAX_ALT_M)
                for i, d in enumerate(m["drones"])]
        cov = ax.coverage_at(polygon, paths, heads, [a / canvas.scale for a in alts], hfov, vfov, SWEEP_GRID)
        longest = m["stats"]["longestDronePath"] * canvas.scale
        needed = m["stats"]["maxAltitude"] * canvas.scale
        log.info("sweep %-9s needs %.1f m, coverage at %.0f-%.0f m %.1f %%, longest path %.0f m", name, needed,
                 SURVEY_MIN_ALT_M, SURVEY_MAX_ALT_M, 100 * cov, longest)
        key = (cov < 0.999, -cov if cov < 0.999 else 0.0, longest)
        if best is None or key < best[0]:
            best = (key, name, paths, alts, cov)
    _, name, paths, alts, cov = best
    if cov < 0.999:
        log.warning("sweep %s: only %.1f %% coverage under the %.0f m cap; add searchers", name, 100 * cov,
                    SURVEY_MAX_ALT_M)
    jump = nadir.JUMP
    out = []
    for i, sysid in enumerate(searchers):
        path, alt = paths[i], alts[i]
        pen = canvas.to_metres(path) if len(path) else np.zeros((0, 2))
        items = []
        for run in ax._segments(path, jump):
            keep = ax._simplify_run(pen[run], alt[run], PATH_TOL_M, ALT_TOL_M)
            prev = 0
            for k in keep:
                # Never fly lower than any dropped sample needed: altitude is the max over the simplified span.
                a = float(np.max(alt[run][prev:k + 1]))
                prev = k
                lat, lon = geo.from_en(float(pen[run][k][0]), float(pen[run][k][1]), lat0, lon0)
                items.append({"cmd": WP, "lat": lat, "lon": lon, "alt_m": round(a, 1)})
        if items:
            items.append({"cmd": RTL, "lat": 0.0, "lon": 0.0, "alt_m": 0.0})
        a0 = items[0]["alt_m"] if items else SURVEY_MIN_ALT_M + SURVEY_STAGGER_M * i
        out.append({"sysid": sysid, "sector_id": i + 1, "alt_m": a0, "items": items,
                    "planner": f"sweep:{name}", "swath_m": round(swath_m(a0), 1),
                    "length_m": round(_length_m(items, lat0, lon0), 1), "coverage_pct": round(100 * cov, 1)})
    return out


def plan_lawnmower(boundary: list[list[float]], searchers: list[int], keepout_m: float) -> list[dict]:
    """Fallback planner: parallel lawnmower lanes from Dhanvantari's FleetManager (30 m swath at 25 m)."""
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
    cam = CameraParams(altitude_m=LANE_ALT_M)
    overlap = max(0.0, 1.0 - LANE_SWATH_M / cam.footprint_width())
    fm = FleetManager(list(inner.exterior.coords)[:-1], cam, num_search_drones=len(searchers),
                      overlap_fraction=overlap)
    plans = fm.balance_across_fleet()
    out = []
    for i, sysid in enumerate(searchers):
        alt = LANE_ALT_M + LANE_STAGGER_M * i
        items = []
        lanes = plans[i].lanes if i < len(plans) else []
        for lane in lanes:
            for e, n in (lane.start, lane.end):
                lat, lon = geo.from_en(e, n, lat0, lon0)
                items.append({"cmd": WP, "lat": lat, "lon": lon, "alt_m": alt})
        if items:
            items.append({"cmd": RTL, "lat": 0.0, "lon": 0.0, "alt_m": 0.0})
        out.append({"sysid": sysid, "sector_id": i + 1, "alt_m": alt, "items": items, "planner": "lawnmower",
                    "swath_m": LANE_SWATH_M, "length_m": round(_length_m(items, lat0, lon0), 1)})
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
        _import_sweep()  # pay the scipy / scikit-image import before the first beat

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
                how = missions[0].get("planner", "?") if missions else "-"
                alts = "/".join(f"{m['alt_m']:g}" for m in missions)
                log.info("planned %d sectors, %d waypoints (%s, %s m)", len(missions), n, how, alts)
                self.pub.send(C.SYS_EVENT, level="INFO",
                              text=f"vishwakarma: {how} {len(missions)} sectors, {n} waypoints, {alts} m", data={})

    def _plan(self, boundary: list) -> None:
        try:
            self.result = (boundary, plan(boundary, self.searchers, self.fleet.mission.keepout_m))
        except Exception as exc:  # noqa: BLE001 - report, never crash the planner
            log.exception("sweep planning failed; falling back to lawnmower lanes")
            try:
                self.result = (boundary, plan_lawnmower(boundary, self.searchers, self.fleet.mission.keepout_m))
            except Exception:  # noqa: BLE001
                log.exception("lawnmower fallback failed")
                self.result = exc


def main(argv: list[str] | None = None) -> None:
    Vishwakarma(args=cli.parse("vishwakarma", argv)).run()


if __name__ == "__main__":
    main()
