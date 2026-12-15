"""Brahma core: the one authoritative mission state (pure, no I/O).

``Core.apply(event)`` folds one event into the state and returns the actions it implies. The process wrapper
(``__main__``) feeds it bus messages, journals the state-changing events, executes the actions through
``mav.cmd`` and publishes ``state.*``. Replaying the journal through ``apply`` (ignoring actions) rebuilds the
same state after a crash (SANJEEVANI.md §3, §8).

Event kinds (every event has ``k`` and ``t``):

======== ========== ===================================================================
kind     journaled  body
======== ========== ===================================================================
cmd      yes        ``cmd``: Command dict (LOAD / START / ABORT / RECALL)
plan     yes        ``missions``: plan.missions list from Vishwakarma
result   yes        ``tag, sysid, ok, detail``: outcome of an action Brahma issued
det      yes        garuda.det body (fusion, §7)
task     yes        dhanvantari.task body
alert    yes        vishnu.alert body (``T14_RECALL`` moves the phase to RECALL)
mav      no         ``sysid, msg, data``: mav.rx telemetry (refreshes within a second)
video    no         ``sysid, ok``: garuda.video health
tick     no         link staleness and automatic phase transitions
======== ========== ===================================================================

Actions: ``("seq", sysid, [(kind, args), ...], delay_s, tag)``: run the mav.cmd steps in order after ``delay_s``,
stop at the first failure, then feed back one ``result`` event with ``tag``.
"""
from __future__ import annotations

import math
from typing import Any

from ..common import contract as C
from ..common import geo
from ..common.config import Fleet

JOURNALED = ("cmd", "plan", "result", "det", "task", "alert")

FUSE_GATE_M = 3.0          # §7: detections <= 3 m apart merge
CONFIRM_HITS = 2           # §7: >= 2 hits ...
CONFIRM_CONF = 0.8         # ... or one hit with conf >= 0.8
RETAG_GATE_M = 5.0         # nadir re-tag refines the nearest survivor within this distance
LINK_STALE_S = 3.0
LOST_S = 10.0              # link gone this long while airborne -> LOST
START_STAGGER_S = 2.0      # staggered ARM / TAKEOFF
SEARCH_ALT_M = 25.0        # CameraParams(altitude_m=25) footprint used by Vishwakarma
STAGING_ALT_M = 35.0       # 07-area-division: deliverers loiter at 35 / 37 / 39 m
ALT_STEP_M = 2.0
MIN_START_BATTERY_PCT = 80.0
DEFAULT_SURVIVORS = 10     # search ends after this many confirmed survivors unless the count is uncertain
CONFIRMED = ("CONFIRMED", "ASSIGNED", "DELIVERED")
# C3 failsafe params, set and read back (PARAM_VALUE echo) before START is allowed.
# FS_OPTIONS bit 1 (value 2) = continue in AUTO on GCS failsafe.
PREFLIGHT_PARAMS = {"FS_GCS_ENABLE": 1.0, "FS_OPTIONS": 2.0, "FS_THR_ENABLE": 1.0}
ACTIVE_TASK = ("PENDING", "ACTIVE", "ALIGNING", "RELEASED")
TASK_TO_DRONE = {"PENDING": "TRANSIT", "ACTIVE": "TRANSIT", "ALIGNING": "ALIGN", "RELEASED": "DROP"}


def staging_alt(index: int) -> float:
    return STAGING_ALT_M + ALT_STEP_M * index


class Core:
    def __init__(self, fleet: Fleet, sim: bool = False):
        self.fleet = fleet
        self.sim = sim                     # --sim / --sitl: simulated batteries are not real, warn only
        self.phase = "SETUP"
        self.target_n = int(fleet.mission.max_survivors or DEFAULT_SURVIVORS)
        self.uncertain = False             # survivor count unknown: ignore target_n, cover the whole area
        self.search_end: str | None = None  # why SEARCH ended: "target" (N confirmed) or "coverage"
        self.boundary: list[list[float]] | None = None
        self.t_start: float | None = None
        self.aborted = False
        self.reply: dict | None = None
        self.rev = 0                       # bumps on every change, so the wrapper can publish on change
        self.plan: dict[int, dict] = {}
        self.uploads: dict[int, bool] = {}
        self.params: dict[int, dict[str, bool]] = {}
        self.notes: list[str] = []         # failures worth showing (upload / param / start errors)
        self.drones: dict[int, dict] = {}
        self._x: dict[int, dict] = {}      # per drone internals not in DRONE_ROW
        for d in fleet.drones:
            self.drones[d.sysid] = {
                "sysid": d.sysid, "name": d.name, "role": d.role, "state": "IDLE", "mode": "UNKNOWN",
                "armed": False, "lat": None, "lon": None, "alt_rel_m": None, "heading_deg": None,
                "battery_pct": None, "link_ok": False, "video_type": d.video.type, "video_ok": False,
                "kits_left": d.kits, "sector_id": None, "task_tid": None}
            self._x[d.sysid] = {"t_rx": None, "seq": 0, "total": 0, "fix": None, "flown": False,
                                "search": bool(d.search), "released": set(), "rtl_sent": False}
        self.survivors: dict[int, dict] = {}
        self._conf: dict[int, float] = {}
        self.tasks: dict[int, dict] = {}

    # ------------------------------------------------------------------ helpers
    @property
    def searchers(self) -> list[int]:
        return [s for s, x in self._x.items() if x["search"]]

    def _changed(self) -> None:
        self.rev += 1

    def _airborne(self, sysid: int) -> bool:
        d = self.drones[sysid]
        return bool(d["armed"]) and (d["alt_rel_m"] or 0.0) > 1.0

    def staging_point(self) -> tuple[float, float] | None:
        return geo.centroid(self.boundary) if self.boundary else None

    # ------------------------------------------------------------------ entry point
    def apply(self, ev: dict) -> list[tuple]:
        handler = getattr(self, "_on_" + ev["k"])
        return handler(ev, float(ev["t"])) or []

    # ------------------------------------------------------------------ operator commands
    def _on_cmd(self, ev: dict, t: float) -> list[tuple]:
        cmd = C.Command.from_dict(ev["cmd"])
        rid = cmd.req_id
        if cmd.cmd == "LOAD":
            if self.phase not in ("SETUP", "READY"):
                return self._reply(rid, False, "LOAD is locked after START")
            reason = geo.polygon_ok(cmd.args["boundary"])
            if reason:
                return self._reply(rid, False, reason)
            boundary = [[float(p[0]), float(p[1])] for p in cmd.args["boundary"]]
            # Vishwakarma replans only when the boundary changes: on a re-LOAD of the same area keep its plan and
            # upload it again, or the mission would wait for a plan that never comes.
            keep = self.plan if boundary == self.boundary else {}
            self.boundary = boundary
            self.target_n = int(cmd.args.get("survivors_expected",
                                             self.fleet.mission.max_survivors or DEFAULT_SURVIVORS))
            self.uncertain = bool(cmd.args.get("count_uncertain", False))
            self.phase = "SETUP"
            self.plan, self.uploads, self.params, self.notes = keep, {}, {}, []
            for d in self.drones.values():
                d["sector_id"] = None
            for s, m in keep.items():
                self.drones[s]["sector_id"] = m.get("sector_id")
            self._changed()
            self._reply(rid, True, "boundary loaded; planning", self.phase)
            return [("seq", s, [("PARAM_SET", {"name": n, "value": v})], 0.0, f"param:{n}")
                    for s in self.drones for n, v in PREFLIGHT_PARAMS.items()] + \
                   [("seq", s, [("MISSION_UPLOAD", {"items": m["items"]})], 0.0, "upload") for s, m in keep.items()]
        if cmd.cmd == "START":
            if self.phase != "READY":
                return self._reply(rid, False, f"START needs READY (phase {self.phase})")
            if "survivors_expected" in cmd.args:
                self.target_n = int(cmd.args["survivors_expected"])
            if "count_uncertain" in cmd.args:
                self.uncertain = bool(cmd.args["count_uncertain"])
            self.phase, self.t_start, self.search_end = "SEARCH", t, None
            self._changed()
            self._reply(rid, True, "mission started", self.phase)
            return self._start_actions()
        # ABORT / RECALL
        if self.phase in ("SETUP", "READY"):
            return self._reply(rid, True, "nothing airborne", self.phase)
        if self.phase == "DONE":
            return self._reply(rid, True, "mission already done", self.phase)
        self.phase = "RECALL"
        self.aborted = self.aborted or cmd.cmd == "ABORT"
        self._changed()
        return self._reply(rid, True, f"{cmd.cmd} accepted; Vishnu is landing the fleet", self.phase)

    def recover_actions(self) -> list[tuple]:
        """Preflight work to redo after a journal replay (a restart drops the in-flight PARAM_SET / upload results)."""
        if self.phase not in ("SETUP", "READY") or not self.boundary:
            return []
        out = [("seq", s, [("PARAM_SET", {"name": n, "value": v})], 0.0, f"param:{n}")
               for s in self.drones for n, v in PREFLIGHT_PARAMS.items() if self.params.get(s, {}).get(n) is not True]
        out += [("seq", s, [("MISSION_UPLOAD", {"items": m["items"]})], 0.0, "upload")
                for s, m in self.plan.items() if self.uploads.get(s) is not True]
        return out

    def _reply(self, req_id: str, ok: bool, detail: str, phase: str | None = None) -> list:
        self.reply = C.reply(req_id, ok, detail, phase or self.phase)
        return []

    def _start_actions(self) -> list[tuple]:
        out = []
        order = self.searchers + [s for s in self.drones if s not in self.searchers]
        stage = self.staging_point()
        k = 0
        for i, s in enumerate(order):
            steps: list[tuple[str, dict]] = [("SET_MODE", {"mode": "GUIDED"}), ("ARM", {"arm": True})]
            if s in self.plan:
                steps += [("TAKEOFF", {"alt_m": float(self.plan[s].get("alt_m", SEARCH_ALT_M))}),
                          ("SET_MODE", {"mode": "AUTO"})]
            else:
                alt = staging_alt(k)
                k += 1
                steps.append(("TAKEOFF", {"alt_m": alt}))
                if stage:
                    steps.append(("GOTO", {"lat": stage[0], "lon": stage[1], "alt_m": alt}))
            out.append(("seq", s, steps, i * START_STAGGER_S, "start"))
        return out

    # ------------------------------------------------------------------ planning and preflight
    def _on_plan(self, ev: dict, t: float) -> list[tuple]:
        if self.phase not in ("SETUP", "READY") or not self.boundary:
            return []
        self.plan = {int(m["sysid"]): m for m in ev["missions"] if int(m["sysid"]) in self.drones}
        self.uploads = {}
        for s, m in self.plan.items():
            self.drones[s]["sector_id"] = m.get("sector_id")
        self._changed()
        return [("seq", s, [("MISSION_UPLOAD", {"items": m["items"]})], 0.0, "upload") for s, m in self.plan.items()]

    def _on_result(self, ev: dict, t: float) -> list[tuple]:
        s, ok, tag = int(ev["sysid"]), bool(ev["ok"]), ev["tag"]
        if tag == "upload":
            self.uploads[s] = ok
        elif tag.startswith("param:"):
            self.params.setdefault(s, {})[tag[6:]] = ok
        if not ok:
            self.notes.append(f"{self.drones[s]['name']} {tag} failed: {ev.get('detail', '')}")
            self.notes = self.notes[-20:]
        self._changed()
        return []

    def preflight(self) -> list[str]:
        """Reasons START is not allowed yet (empty = READY)."""
        why = []
        if not self.boundary:
            return ["no boundary: LOAD the mission area"]
        for s in self.searchers:
            if s not in self.plan:
                why.append(f"{self.drones[s]['name']}: no mission planned")
            elif self.uploads.get(s) is not True:
                why.append(f"{self.drones[s]['name']}: mission not uploaded")
        for s, d in self.drones.items():
            got = self.params.get(s, {})
            if any(got.get(n) is not True for n in PREFLIGHT_PARAMS):
                why.append(f"{d['name']}: failsafe params not confirmed (C3)")
            if not d["link_ok"]:
                why.append(f"{d['name']}: no telemetry")
            fix = self._x[s]["fix"]
            if fix is not None and fix < 3:
                why.append(f"{d['name']}: no 3D GPS fix")
            if d["battery_pct"] is not None and d["battery_pct"] < MIN_START_BATTERY_PCT and not self.sim:
                why.append(f"{d['name']}: battery {d['battery_pct']:.0f}% < {MIN_START_BATTERY_PCT:.0f}%")
        return why

    def warnings(self) -> list[str]:
        w = list(self.fleet.warnings)
        if self.fleet.no_video:
            w.append(f"no video on {', '.join(self.fleet.no_video)} (Rule 8.13/8.14 live-feed note)")
        for s, d in self.drones.items():
            if d["video_type"] != "none" and not d["video_ok"]:
                w.append(f"{d['name']}: NO VIDEO")
        if self.phase in ("SETUP", "READY"):
            w += self.preflight()
            if self.sim:
                w += [f"{d['name']}: battery {d['battery_pct']:.0f}% (sim: not blocking START)"
                      for d in self.drones.values()
                      if d["battery_pct"] is not None and d["battery_pct"] < MIN_START_BATTERY_PCT]
        return w + self.notes[-5:]

    def confirmed(self) -> int:
        return sum(1 for v in self.survivors.values() if v["status"] in CONFIRMED)

    # ------------------------------------------------------------------ telemetry
    def _on_mav(self, ev: dict, t: float) -> list[tuple]:
        s = int(ev["sysid"])
        if s not in self.drones:
            return []
        d, x, m, data = self.drones[s], self._x[s], ev["msg"], ev["data"]
        x["t_rx"] = t
        d["link_ok"] = True
        if m == "HEARTBEAT":
            d["mode"] = str(data.get("mode", d["mode"]))
            d["armed"] = bool(data.get("armed", False))
        elif m == "GLOBAL_POSITION_INT":
            d["lat"] = data["lat"] / 1e7
            d["lon"] = data["lon"] / 1e7
            d["alt_rel_m"] = data["relative_alt"] / 1000.0
            hdg = data.get("hdg", 65535)
            d["heading_deg"] = None if hdg == 65535 else hdg / 100.0
        elif m in ("BATTERY_STATUS", "SYS_STATUS"):
            pct = data.get("battery_remaining", -1)
            d["battery_pct"] = None if pct is None or pct < 0 else float(pct)
        elif m == "GPS_RAW_INT":
            x["fix"] = int(data.get("fix_type", 0))
        elif m == "MISSION_CURRENT":
            x["seq"], x["total"] = int(data.get("seq", 0)), int(data.get("total", 0) or 0)
        if self._airborne(s):
            x["flown"] = True
        self._derive(s)
        return []

    def _on_video(self, ev: dict, t: float) -> list[tuple]:
        s = int(ev["sysid"])
        if s in self.drones and self.drones[s]["video_ok"] != bool(ev["ok"]):
            self.drones[s]["video_ok"] = bool(ev["ok"])
            self._changed()
        return []

    def sector_done(self, s: int) -> bool:
        x = self._x[s]
        return self.t_start is not None and x["total"] > 0 and x["seq"] >= x["total"] - 1

    def _derive(self, s: int) -> None:
        d, x = self.drones[s], self._x[s]
        if d["state"] == "LOST" and not d["link_ok"]:
            return
        task = self.tasks.get(d["task_tid"]) if d["task_tid"] is not None else None
        if task and task["state"] in TASK_TO_DRONE:
            st = TASK_TO_DRONE[task["state"]]
        elif not d["armed"]:
            st = "LANDED" if x["flown"] else "IDLE"
        elif d["mode"] in ("RTL", "LAND", "SMART_RTL"):
            st = "RTL"
        elif d["mode"] == "AUTO":
            st = "RTL" if self.sector_done(s) else "SEARCH"
        else:
            st = "IDLE"
        if st != d["state"]:
            d["state"] = st
            self._changed()

    # ------------------------------------------------------------------ fusion (§7)
    def _on_det(self, ev: dict, t: float) -> list[tuple]:
        lat, lon = ev.get("lat"), ev.get("lon")
        if lat is None or lon is None:
            return []
        sigma = max(float(ev.get("sigma_m") or 1.0), 0.1)
        conf = float(ev["conf"])
        retag = ev.get("purpose") == "NADIR_RETAG"
        best, best_d = None, RETAG_GATE_M if retag else FUSE_GATE_M
        for sid, sv in self.survivors.items():
            if sv["status"] == "REJECTED":
                continue
            dd = geo.dist_m(lat, lon, sv["lat"], sv["lon"])
            if dd <= best_d:
                best, best_d = sid, dd
        if best is None:
            if retag:
                return []
            sid = max(self.survivors, default=0) + 1
            self.survivors[sid] = {"sid": sid, "lat": float(lat), "lon": float(lon), "sigma_m": sigma, "n_hits": 1,
                                   "status": "CONFIRMED" if conf >= CONFIRM_CONF else "CANDIDATE",
                                   "first_seen": t, "found_by": int(ev["sysid"]), "delivered_by": None}
            self._conf[sid] = conf
        else:
            sv = self.survivors[best]
            w1, w2 = 1.0 / sv["sigma_m"] ** 2, 1.0 / sigma ** 2
            sv["lat"] = (sv["lat"] * w1 + lat * w2) / (w1 + w2)
            sv["lon"] = (sv["lon"] * w1 + lon * w2) / (w1 + w2)
            sv["sigma_m"] = math.sqrt(1.0 / (w1 + w2))
            if not retag:
                sv["n_hits"] += 1
                self._conf[best] = max(self._conf.get(best, 0.0), conf)
                if sv["status"] == "CANDIDATE" and (sv["n_hits"] >= CONFIRM_HITS or self._conf[best] >= CONFIRM_CONF):
                    sv["status"] = "CONFIRMED"
        self._changed()
        return []

    # ------------------------------------------------------------------ tasks (Dhanvantari events)
    def _on_task(self, ev: dict, t: float) -> list[tuple]:
        tid, s, sid = int(ev["tid"]), int(ev["sysid"]), int(ev["sid"])
        if s not in self.drones or sid not in self.survivors:
            return []
        row = self.tasks.get(tid)
        if row is None:
            row = self.tasks[tid] = {"tid": tid, "sid": sid, "sysid": s, "bay": int(ev["bay"]), "kind": ev["kind"],
                                     "state": ev["state"], "cost": ev.get("cost"), "t_assigned": t, "t_release": None}
        row["state"], row["cost"] = ev["state"], ev.get("cost", row["cost"])
        d, x, sv = self.drones[s], self._x[s], self.survivors[sid]
        if row["state"] in ("RELEASED", "DONE") and tid not in x["released"]:
            x["released"].add(tid)
            row["t_release"] = row["t_release"] or t
            d["kits_left"] = max(0, d["kits_left"] - 1)
        if row["state"] in ACTIVE_TASK:
            d["task_tid"] = tid
            if sv["status"] != "DELIVERED":
                sv["status"] = "ASSIGNED"
        else:
            if d["task_tid"] == tid:
                d["task_tid"] = None
            if row["state"] == "DONE":
                sv["status"], sv["delivered_by"] = "DELIVERED", s
            elif sv["status"] == "ASSIGNED":
                sv["status"] = "CONFIRMED"
        self._derive(s)
        self._changed()
        return []

    # ------------------------------------------------------------------ safety alerts
    def _on_alert(self, ev: dict, t: float) -> list[tuple]:
        if ev.get("code") == "T14_RECALL" and self.phase in ("SEARCH", "DELIVER"):
            self.phase = "RECALL"
            self._changed()
        return []

    # ------------------------------------------------------------------ periodic
    def _on_tick(self, ev: dict, t: float) -> list[tuple]:
        out = []
        for s, d in self.drones.items():
            x = self._x[s]
            age = None if x["t_rx"] is None else t - x["t_rx"]
            link = age is not None and age < LINK_STALE_S
            if link != d["link_ok"]:
                d["link_ok"] = link
                self._changed()
            if age is not None and age > LOST_S and x["flown"] and d["state"] not in ("LANDED", "LOST"):
                d["state"] = "LOST"
                self._changed()
        ph = self.phase
        if ph in ("SETUP", "READY"):
            ready = not self.preflight()
            new = "READY" if ready else "SETUP"
            if new != ph:
                self.phase = new
                self._changed()
        elif self.t_start is not None and t - self.t_start > 20.0:
            if all(d["state"] in ("LANDED", "LOST") or (not d["armed"] and not self._x[s]["flown"])
                   for s, d in self.drones.items()):
                self.phase = "DONE"
                self._changed()
            elif ph == "SEARCH" and all(self.drones[s]["state"] != "SEARCH" for s in self.searchers):
                self.phase, self.search_end = "DELIVER", "coverage"
                self._changed()
                out += self._end_search_actions()   # stop the sweep's trailing RTL item: kits still to drop
        if self.phase == "SEARCH" and not self.uncertain and self.confirmed() >= self.target_n:
            self.phase, self.search_end = "DELIVER", "target"
            self._changed()
            out += self._end_search_actions()
        if self.phase == "DELIVER":
            open_sv = any(sv["status"] in ("CANDIDATE", "CONFIRMED", "ASSIGNED") for sv in self.survivors.values())
            for s, d in self.drones.items():
                x = self._x[s]
                idle = d["task_tid"] is None and d["state"] == "IDLE" and d["armed"]
                if idle and not x["rtl_sent"] and (not open_sv or d["kits_left"] == 0):
                    x["rtl_sent"] = True
                    out.append(("seq", s, [("SET_MODE", {"mode": "RTL"})], 0.0, "standby-rtl"))
        return out

    def _end_search_actions(self) -> list[tuple]:
        """The search ended (N confirmed or full coverage): searchers still in AUTO (sweeping, or on the
        sweep's final RTL item) stop. With kits they hold (GUIDED) and become deliverers; without kits they
        RTL. Searchers already on a task are left to Dhanvantari."""
        out = []
        for s in self.searchers:
            d = self.drones[s]
            if d["task_tid"] is not None or d["mode"] != "AUTO" or not d["armed"]:
                continue
            if d["kits_left"] > 0:
                out.append(("seq", s, [("SET_MODE", {"mode": "GUIDED"})], 0.0, "search-end"))
            else:
                self._x[s]["rtl_sent"] = True
                out.append(("seq", s, [("SET_MODE", {"mode": "RTL"})], 0.0, "search-end"))
        return out

    # ------------------------------------------------------------------ snapshots for state.*
    def mission_body(self, t: float) -> dict[str, Any]:
        sv = list(self.survivors.values())
        kits_total = sum(d.kits for d in self.fleet.drones)
        return {"phase": self.phase, "preset": self.fleet.preset, "t_start": self.t_start,
                "clock_s": None if self.t_start is None else round(t - self.t_start, 1),
                "boundary": self.boundary, "warnings": self.warnings(),
                "not_ready": self.preflight() if self.phase in ("SETUP", "READY") else [],
                "progress": {"survivors": len(sv),
                             "confirmed": self.confirmed(),
                             "survivors_expected": self.target_n, "count_uncertain": self.uncertain,
                             "search_end_reason": self.search_end,
                             "delivered": sum(1 for v in sv if v["status"] == "DELIVERED"),
                             "kits_left": sum(d["kits_left"] for d in self.drones.values()),
                             "kits_total": kits_total,
                             "airborne": sum(1 for s in self.drones if self._airborne(s)),
                             "planned": sorted(self.plan), "aborted": self.aborted}}

    def drone_rows(self) -> list[dict]:
        return [dict(d) for d in self.drones.values()]

    def survivor_rows(self) -> list[dict]:
        return [dict(v) for v in self.survivors.values()]

    def task_rows(self) -> list[dict]:
        return [dict(v) for v in self.tasks.values()]
