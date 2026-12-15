"""Dhanvantari process: survivor -> kit assignment and the automatic drop sequence (08, 10).

Allocation (08, C5)
  * A CONFIRMED survivor whose finder still has a kit and is searching goes to the finder (DROP_OWN).
  * Every other open CONFIRMED survivor goes through a Hungarian assignment
    (``scipy.optimize.linear_sum_assignment``) over one column per free kit x open survivors.
    Cost = flight time + a penalty for pulling a searcher off its sector + a battery-reserve penalty.
  * Re-solved on every event (state change); candidates are never assigned.
  * An assignment exists only once the FC acknowledged GUIDED + the goto (2 s); otherwise the task fails
    and the survivor returns to the pool.

Drop sequence (10, C2/C6/C7), one thread per task, all commands through Narada's ``mav.cmd``:
  GUIDED goto at layer alt -> descend to ~8 m -> nadir re-tag loop (position target = re-tag + 0.3 m
  aim offset on the approach side) until error < 0.3 m or 10 s -> descend to ~3 m, settle 1 s ->
  DO_SET_SERVO release (only below 4 m AGL, inside the fence) -> climb; the finder resumes AUTO at its
  saved mission item, a deliverer returns to staging.
"""
from __future__ import annotations

import itertools
import logging
import math
import threading
import time

from ..common import bus, cli, geo, mavcmd
from ..common import contract as C
from ..common.config import load_fleet

log = logging.getLogger("dhanvantari")

ACK_TIMEOUT_S = 2.0
RETAG_ALT_M = 8.0
RELEASE_ALT_M = 3.0
RELEASE_MAX_AGL_M = 4.0
AIM_OFFSET_M = 0.3
ALIGN_ERR_M = 0.3
ALIGN_TIMEOUT_S = 10.0
SETTLE_S = 1.0
ARRIVE_M = 1.5
TRANSIT_TIMEOUT_S = 180.0
RETAG_GATE_M = 5.0
LINK_LOST_S = 3.0
CRUISE_MS = 8.0
SECTOR_PENALTY_S = 60.0
BATTERY_RESERVE_PCT = 40.0
BATTERY_PENALTY_S = 120.0
MIN_LAYER_ALT_M = 15.0
STAGING_ALT_M = 35.0       # deliverer layers 35 / 37 / 39 m (brahma.core.staging_alt)
ALT_STEP_M = 2.0
CLIMB_MS = 1.0             # conservative climb rate for the post-drop timeout
CLIMB_MARGIN_S = 30.0
ASSIGNABLE_PHASES = ("SEARCH", "DELIVER")
OPEN_TASK = ("PENDING", "ACTIVE", "ALIGNING")


class Cancelled(Exception):
    pass


def cost_s(drone: dict, survivor: dict, battery_pct: float | None, finder: bool) -> float:
    """Assignment cost in seconds (08)."""
    if drone["lat"] is None:
        return math.inf
    c = geo.dist_m(drone["lat"], drone["lon"], survivor["lat"], survivor["lon"]) / CRUISE_MS
    if drone["state"] == "SEARCH" and not finder:
        c += SECTOR_PENALTY_S
    if battery_pct is not None and battery_pct < BATTERY_RESERVE_PCT:
        c += BATTERY_PENALTY_S * (BATTERY_RESERVE_PCT - battery_pct) / BATTERY_RESERVE_PCT
    return c


def may_deliver(phase: str, searcher: bool, state: str) -> bool:
    """Role gate: searchers never deliver while the search runs; deliverers take the queue as survivors are
    confirmed. Once the search has ended (DELIVER) every drone with a kit may deliver."""
    if phase == "SEARCH":
        return not searcher and state == "IDLE"
    if phase == "DELIVER":
        return state in ("IDLE", "SEARCH")
    return False


def after_drop(phase: str, searcher: bool, was_searching: bool, resume_seq: int | None, kits_left: int) -> str:
    """What a drone does once it has climbed back to its layer after a drop:
    ``auto`` resume the sector, ``stage`` go back to the staging point to wait for the next task, ``rtl`` home."""
    if phase == "SEARCH" and searcher and was_searching and resume_seq is not None:
        return "auto"
    if phase in ASSIGNABLE_PHASES and kits_left > 0:
        return "stage"
    return "rtl"


def solve(columns: list[tuple[int, dict, float | None]], survivors: list[dict]) -> list[tuple[int, int, float]]:
    """Hungarian over kit columns (sysid, drone row, battery) x survivors -> [(column index, survivor index, cost)]."""
    if not columns or not survivors:
        return []
    import numpy as np
    from scipy.optimize import linear_sum_assignment
    big = 1e9
    m = np.full((len(columns), len(survivors)), big)
    for i, (_s, d, batt) in enumerate(columns):
        for j, sv in enumerate(survivors):
            c = cost_s(d, sv, batt, finder=sv.get("found_by") == d["sysid"])
            if math.isfinite(c):
                m[i, j] = c
    rows, cols = linear_sum_assignment(m)
    return [(int(r), int(c), float(m[r, c])) for r, c in zip(rows, cols) if m[r, c] < big]


class Dhanvantari(bus.Worker):
    name = "dhanvantari"
    topics = (C.STATE_MISSION, C.STATE_DRONES, C.STATE_SURVIVORS, C.STATE_TASKS, C.GARUDA_DET, C.MAV_RX)
    tick_hz = 5.0

    def setup(self) -> None:
        args = self.opts["args"]
        self.fleet = load_fleet(args.fleet)
        self.cfg = {d.sysid: d for d in self.fleet.drones}
        import scipy.optimize  # noqa: F401  - first import takes > 1 s; keep it out of tick()
        self.phase = "SETUP"
        self.boundary: list | None = None
        self.drones: dict[int, dict] = {}
        self.survivors: dict[int, dict] = {}
        self.pos: dict[int, tuple[float, float, float, float]] = {}   # sysid -> lat, lon, alt, t
        self.battery: dict[int, float] = {}
        self.mission_seq: dict[int, int] = {}
        self.retag: dict[int, tuple[float, float, float]] = {}      # sysid -> lat, lon, t
        self.used_bays: dict[int, set[int]] = {d.sysid: set() for d in self.fleet.drones}
        self.active: dict[int, dict] = {}                           # tid -> task
        self.busy: dict[int, int] = {}                              # sysid -> tid
        self.lock = threading.Lock()
        self._tids = None
        self._seen_tasks = False
        self._dirty = True
        self.staging_k = {}
        k = 0
        for d in self.fleet.drones:
            if not d.search:
                self.staging_k[d.sysid] = k
                k += 1

    # ------------------------------------------------------------------ bus input
    def on_message(self, msg: dict) -> None:
        t = msg["topic"]
        if t.startswith(C.MAV_RX):
            s, m, data = msg["sysid"], msg["msg"], msg["data"]
            if m == "GLOBAL_POSITION_INT":
                self.pos[s] = (data["lat"] / 1e7, data["lon"] / 1e7, data["relative_alt"] / 1000.0, time.monotonic())
            elif m == "BATTERY_STATUS":
                b = data.get("battery_remaining", -1)
                self.battery[s] = None if b is None or b < 0 else float(b)
            elif m == "MISSION_CURRENT":
                self.mission_seq[s] = int(data.get("seq", 0))
        elif t == C.GARUDA_DET:
            if msg.get("purpose") == "NADIR_RETAG" and msg.get("lat") is not None:
                self.retag[msg["sysid"]] = (msg["lat"], msg["lon"], time.monotonic())
        elif t == C.STATE_MISSION:
            if msg["phase"] != self.phase:
                self.phase = msg["phase"]
                self._dirty = True
            self.boundary = msg.get("boundary")
        elif t == C.STATE_DRONES:
            self.drones = {d["sysid"]: d for d in msg["drones"]}
            self._dirty = True
        elif t == C.STATE_SURVIVORS:
            sv = {s["sid"]: s for s in msg["survivors"]}
            if {k: v["status"] for k, v in sv.items()} != {k: v["status"] for k, v in self.survivors.items()}:
                self._dirty = True
            self.survivors = sv
        elif t == C.STATE_TASKS:
            # Brahma's journal is the record: on (re)start, continue tids and bay usage from it.
            with self.lock:
                for r in msg["tasks"]:
                    if r["state"] in ("RELEASED", "DONE") or r["tid"] in self.active:
                        self.used_bays.setdefault(r["sysid"], set()).add(int(r["bay"]))
                if self._tids is None:
                    self._tids = itertools.count(max((r["tid"] for r in msg["tasks"]), default=0) + 1)
                    for r in msg["tasks"]:
                        if r["state"] in OPEN_TASK and r["tid"] not in self.active:
                            # orphaned by a restart: return it to the pool
                            self._emit(r, "FAILED")
            self._seen_tasks = True

    # ------------------------------------------------------------------ allocation
    def tick(self) -> None:
        if not self._dirty or not self._seen_tasks or self.phase not in ASSIGNABLE_PHASES:
            return
        self._dirty = False
        with self.lock:
            taken = {t["sid"] for t in self.active.values()}
            open_sv = [s for s in self.survivors.values() if s["status"] == "CONFIRMED" and s["sid"] not in taken]
            if not open_sv:
                return
            free = [d for s, d in self.drones.items() if self._available(s)]
            rest = sorted(open_sv, key=lambda v: v["first_seen"])
            # Hungarian over free kits x open survivors (C5); the finder keeps DROP_OWN as the task kind
            cols = []
            for d in free:
                for _bay in self._free_bays(d["sysid"]):
                    cols.append((d["sysid"], d, self.battery.get(d["sysid"])))
            used = set()
            for ci, sj, c in sorted(solve(cols, rest), key=lambda x: x[2]):
                s = cols[ci][0]
                if s in used:        # one task in flight per drone; its other kit waits for the next solve
                    continue
                used.add(s)
                sv = rest[sj]
                self._assign(s, sv, "DROP_OWN" if sv.get("found_by") == s else "DELIVER", round(c, 1))

    def _free_bays(self, sysid: int) -> list[int]:
        cfg = self.cfg.get(sysid)
        if cfg is None:
            return []
        return [i for i in range(cfg.kits) if i not in self.used_bays.get(sysid, set())]

    def _available(self, s: int) -> bool:
        d = self.drones[s]
        if s in self.busy or not d["link_ok"] or not d["armed"] or (d["alt_rel_m"] or 0.0) < 2.0:
            return False
        if not may_deliver(self.phase, bool(self.cfg[s].search), d["state"]):
            return False
        return bool(self._free_bays(s))

    def _assign(self, s: int, sv: dict, kind: str, cost: float) -> None:
        bay = self._free_bays(s)[0]
        task = {"tid": next(self._tids), "sid": sv["sid"], "sysid": s, "bay": bay, "kind": kind, "state": "PENDING",
                "cost": cost, "lat": sv["lat"], "lon": sv["lon"]}
        self.active[task["tid"]] = task
        self.busy[s] = task["tid"]
        self.used_bays.setdefault(s, set()).add(bay)
        self._emit(task, "PENDING")
        log.info("task %d: %s survivor %d -> %s bay %d (cost %.1f s)", task["tid"], kind, sv["sid"],
                 self.drones[s]["name"], bay, cost)
        threading.Thread(target=self._run, args=(task,), name=f"task-{task['tid']}", daemon=True).start()

    def _emit(self, task: dict, state: str) -> None:
        task["state"] = state
        self.pub.send(C.DHANVANTARI_TASK, tid=int(task["tid"]), sid=int(task["sid"]), sysid=int(task["sysid"]),
                      bay=int(task["bay"]), kind=str(task["kind"]), state=state, cost=task.get("cost"))

    # ------------------------------------------------------------------ drop sequence (10)
    def _cmd(self, s: int, kind: str, **args) -> None:
        r = mavcmd.send(self.ctx, "dhanvantari", s, kind, args, timeout_s=ACK_TIMEOUT_S)
        if not r.get("ok"):
            raise RuntimeError(f"{kind}: {r.get('detail')}")

    def _check(self, task: dict, cancel: bool = True) -> tuple[float, float, float]:
        if self.stop.is_set() or (cancel and self.phase not in ASSIGNABLE_PHASES):
            raise Cancelled(self.phase)
        p = self.pos.get(task["sysid"])
        if p is None or time.monotonic() - p[3] > LINK_LOST_S:
            raise RuntimeError("telemetry lost")
        return p[0], p[1], p[2]

    def _fly(self, task: dict, lat: float, lon: float, alt: float, timeout: float, tol: float = ARRIVE_M,
             cancel: bool = True) -> None:
        self._cmd(task["sysid"], "GOTO", lat=lat, lon=lon, alt_m=alt)
        t0 = time.monotonic()
        while True:
            la, lo, al = self._check(task, cancel)
            if geo.dist_m(la, lo, lat, lon) < tol and abs(al - alt) < 0.5:
                return
            if time.monotonic() - t0 > timeout:
                raise RuntimeError(f"goto timeout ({alt:.0f} m)")
            self.stop.wait(0.1)

    def _run(self, task: dict) -> None:
        s = task["sysid"]
        cfg = self.cfg[s]
        resume_seq = self.mission_seq.get(s)
        was_searching = self.drones.get(s, {}).get("state") == "SEARCH"
        state = "FAILED"
        try:
            t0 = time.monotonic()
            while s not in self.pos and time.monotonic() - t0 < LINK_LOST_S:   # fresh after a restart
                self.stop.wait(0.1)
            la, lo, al = self._check(task)
            layer = max(al, MIN_LAYER_ALT_M)
            # 1) GUIDED + goto: the assignment only exists once both are ACKed (08)
            self._cmd(s, "SET_MODE", mode="GUIDED")
            self._cmd(s, "GOTO", lat=task["lat"], lon=task["lon"], alt_m=layer)
            self._emit(task, "ACTIVE")
            self._fly(task, task["lat"], task["lon"], layer, TRANSIT_TIMEOUT_S)
            # approach direction: aim 0.3 m short of the survivor, on the side the drone came from (C7)
            ae, an = geo.to_en(la, lo, task["lat"], task["lon"])
            norm = math.hypot(ae, an) or 1.0
            ux, uy = ae / norm, an / norm
            # 2) descend for the nadir re-tag (C6)
            self._fly(task, task["lat"], task["lon"], RETAG_ALT_M, 60.0)
            self._emit(task, "ALIGNING")
            t0 = time.monotonic()
            tgt = geo.from_en(AIM_OFFSET_M * ux, AIM_OFFSET_M * uy, task["lat"], task["lon"])
            aligned = False
            while time.monotonic() - t0 < ALIGN_TIMEOUT_S:
                rt = self.retag.get(s)
                if rt and rt[2] > t0 and geo.dist_m(rt[0], rt[1], task["lat"], task["lon"]) < RETAG_GATE_M:
                    tgt = geo.from_en(AIM_OFFSET_M * ux, AIM_OFFSET_M * uy, rt[0], rt[1])
                    self._cmd(s, "POSITION_TARGET", lat=tgt[0], lon=tgt[1], alt_m=RETAG_ALT_M)
                    la, lo, _ = self._check(task)
                    if geo.dist_m(la, lo, tgt[0], tgt[1]) < ALIGN_ERR_M:
                        aligned = True
                        break
                else:
                    self._check(task)
                self.stop.wait(0.2)
            if not aligned:
                log.warning("task %d: align timeout, releasing at best position (C7)", task["tid"])
            # 3) descend to ~3 m, settle, release (only below 4 m AGL and inside the fence)
            self._fly(task, tgt[0], tgt[1], RELEASE_ALT_M, 30.0, tol=1.0)
            self.stop.wait(SETTLE_S)
            la, lo, al = self._check(task)
            if al > RELEASE_MAX_AGL_M:
                raise RuntimeError(f"release refused at {al:.1f} m AGL")
            if self.boundary and not geo.inside(la, lo, self.boundary):
                raise RuntimeError("release refused outside the fence")
            bay = cfg.bays[task["bay"]]
            self._cmd(s, "SERVO", servo=bay.servo, pwm=bay.pwm_release)
            self._emit(task, "RELEASED")
            state = "DONE"
            log.info("task %d: released bay %d over survivor %d (%s)", task["tid"], task["bay"], task["sid"],
                     "aligned" if aligned else "timeout")
        except Cancelled as exc:
            state = "CANCELLED"
            log.info("task %d cancelled (%s)", task["tid"], exc)
        except Exception as exc:  # noqa: BLE001 - every failure returns the survivor to the pool
            log.warning("task %d failed: %s", task["tid"], exc)
        with self.lock:
            if state in ("FAILED", "CANCELLED") and task["state"] not in ("RELEASED",):
                self.used_bays.get(s, set()).discard(task["bay"])
            self._emit(task, state)
            self.active.pop(task["tid"], None)
            self.busy.pop(s, None)
            self._dirty = True
        if state == "DONE":
            self._resume(task, was_searching, resume_seq, layer)

    def _resume(self, task: dict, was_searching: bool, resume_seq: int | None, layer: float) -> None:
        """Climb straight up to the drone's layer over the drop point (even if the phase changed meanwhile),
        then resume the sector in AUTO, go back to staging for the next kit, or RTL (``after_drop``)."""
        s = task["sysid"]
        cfg = self.cfg[s]
        try:
            if s in self.staging_k:
                layer = max(layer, STAGING_ALT_M + ALT_STEP_M * self.staging_k[s])
            self._cmd(s, "GOTO", lat=task["lat"], lon=task["lon"], alt_m=layer)
            p = self.pos.get(s)
            climb_s = CLIMB_MARGIN_S + abs(layer - (p[2] if p else 0.0)) / CLIMB_MS
            self._fly(task, task["lat"], task["lon"], layer, climb_s, tol=3.0, cancel=False)
            kits_left = len(self._free_bays(s))
            action = after_drop(self.phase, bool(cfg.search), was_searching, resume_seq, kits_left)
            log.info("task %d: back at %.0f m, %s (phase %s, %d kits left)", task["tid"], layer, action,
                     self.phase, kits_left)
            if action == "auto":
                self._cmd(s, "MISSION_SET_CURRENT", seq=resume_seq)
                self._cmd(s, "SET_MODE", mode="AUTO")
            elif action == "stage" and self.boundary:
                c = geo.centroid(self.boundary)
                self._cmd(s, "GOTO", lat=c[0], lon=c[1], alt_m=layer)
            elif action == "rtl" and self.phase not in ("RECALL", "DONE"):   # RECALL: Vishnu owns the landing
                self._cmd(s, "SET_MODE", mode="RTL")
        except Cancelled as exc:
            log.info("task %d resume skipped (%s)", task["tid"], exc)
        except Exception as exc:  # noqa: BLE001
            log.warning("task %d resume: %s", task["tid"], exc)

    def teardown(self) -> None:
        self.stop.set()


def main(argv: list[str] | None = None) -> None:
    Dhanvantari(args=cli.parse("dhanvantari", argv)).run()


if __name__ == "__main__":
    main()
