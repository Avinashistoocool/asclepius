"""Sanjaya (web front end): caches the bus state and serves the operator UI on 127.0.0.1.

``python -m sanjeevani.sanjaya --fleet config/presets/3p2.yaml [--web-port 8080] [--tiles data/tiles]``
(normally started by Vishnu as the last process). The HTTP server runs on its own threads; the worker
loop only updates the cache, so a slow browser can never stall the heartbeat.
The native PySide6 front end lives in ``sanjeevani/sanjaya/desktop/`` and uses the same bus contract.
"""
from __future__ import annotations

import collections
import copy
import logging
import threading
import time

from ..common import bus, cli
from ..common import contract as C
from ..common.config import load_fleet
from .web.server import WebServer, new_req_id

log = logging.getLogger("sanjaya")

EVENT_KEEP = 200
VIDEO_STALE_S = 3.0
DET_KEEP_S = 1.5
OPTIONAL_MISSION_KEYS = ("survivors_expected", "count_uncertain")


class Sanjaya(bus.Worker):
    name = "sanjaya"
    topics = (C.STATE_MISSION, C.STATE_DRONES, C.STATE_SURVIVORS, C.STATE_TASKS, C.GARUDA_VIDEO, C.GARUDA_DET, C.KALA_DELAY,
              C.SYS_EVENT, C.VISHNU_ALERT, C.PLAN_MISSIONS, C.SYS_HEALTH, C.UI_CMD)
    tick_hz = 2.0

    def setup(self) -> None:
        args = self.opts["args"]
        fleet = load_fleet(args.fleet)
        self.fleet = {
            "preset": fleet.preset,
            "drones": [{"sysid": d.sysid, "name": d.name, "role": d.role, "kits": d.kits,
                        "video_type": d.video.type, "search": bool(d.search)} for d in fleet.drones],
            "warnings": list(fleet.warnings),
        }
        self.lock = threading.Lock()
        self.cache: dict[str, object] = {"mission": None, "drones": [], "survivors": [], "tasks": [], "plan": [],
                                         "health": [], "video": {}, "delay": {}, "dets": {}}
        self.events: collections.deque = collections.deque(maxlen=EVENT_KEEP)
        self.video_t: dict[int, float] = {}
        self.web = WebServer(args.web_port, self.snapshot, self.command, args.tiles, video=True)
        self.web.start()
        log.info("web UI on %s:%d (tiles: %s)", C.HOST, self.web.port, args.tiles)

    def on_message(self, msg: dict) -> None:
        topic = msg["topic"]
        with self.lock:
            if topic == C.STATE_MISSION:
                self.cache["mission"] = {k: msg[k] for k in ("phase", "preset", "t_start", "clock_s", "boundary",
                                                             "warnings", "not_ready", "progress")}
                for k in OPTIONAL_MISSION_KEYS:  # newer Brahma fields; the UI degrades when absent
                    if k in msg:
                        self.cache["mission"][k] = msg[k]
            elif topic == C.STATE_DRONES:
                self.cache["drones"] = msg["drones"]
            elif topic == C.STATE_SURVIVORS:
                self.cache["survivors"] = msg["survivors"]
            elif topic == C.STATE_TASKS:
                self.cache["tasks"] = msg["tasks"]
            elif topic == C.PLAN_MISSIONS:
                self.cache["plan"] = [{"sysid": m["sysid"], "sector_id": m.get("sector_id"), "swath_m": m.get("swath_m"),
                                       "path": [[it["lat"], it["lon"]] for it in m.get("items", [])
                                                if it.get("lat") or it.get("lon")]}
                                      for m in msg["missions"]]
            elif topic == C.SYS_HEALTH:
                self.cache["health"] = msg["procs"]
            elif topic == C.GARUDA_VIDEO:
                self.cache["video"][msg["sysid"]] = {"ok": msg["ok"], "fps": msg["fps"],
                                                     "age_s": msg["last_frame_age_s"]}
                self.video_t[msg["sysid"]] = time.monotonic()
            elif topic == C.GARUDA_DET:
                keep = [d for d in self.cache["dets"].get(msg["sysid"], []) if msg["t"] - d["t"] < DET_KEEP_S]
                keep.append({"t": msg["t"], "bbox": msg["bbox"], "conf": round(msg["conf"], 2), "cls": msg["cls"],
                             "purpose": msg["purpose"]})
                self.cache["dets"][msg["sysid"]] = keep[-8:]
            elif topic == C.KALA_DELAY:
                self.cache["delay"][msg["sysid"]] = {"delay_ms": msg["delay_ms"], "source": msg["source"]}
            elif topic == C.SYS_EVENT:
                self.events.append({"t": msg.get("t"), "level": msg["level"], "src": msg.get("src"),
                                    "text": msg["text"]})
            elif topic == C.VISHNU_ALERT:
                self.events.append({"t": msg.get("t"), "level": msg["level"], "src": "vishnu",
                                    "text": f"[{msg['code']}] {msg['text']}"})
            elif topic == C.UI_CMD:
                self.events.append({"t": msg.get("t"), "level": "INFO", "src": "brahma",
                                    "text": f"command {msg['cmd']} accepted ({msg['operator']})"})

    def tick(self) -> None:
        now = time.monotonic()
        with self.lock:
            for sysid, t in self.video_t.items():
                if now - t > VIDEO_STALE_S:  # Garuda stopped reporting this feed
                    self.cache["video"][sysid] = {"ok": False, "fps": 0.0, "age_s": None}

    def snapshot(self) -> dict:
        with self.lock:
            out = copy.deepcopy(self.cache)
            out["events"] = list(self.events)[-60:]
        out["video"] = {str(k): v for k, v in out["video"].items()}
        out["delay"] = {str(k): v for k, v in out["delay"].items()}
        t_now = time.time()
        out["dets"] = {str(k): [d for d in v if t_now - d["t"] < DET_KEEP_S] for k, v in out["dets"].items()}
        out["fleet"] = self.fleet
        out["server_time"] = time.time()
        out["commands"] = list(C.COMMANDS)
        return out

    def command(self, cmd: str, args: dict) -> dict:
        try:
            payload = C.Command(cmd, args, new_req_id(), "sanjaya-web").to_dict()
            C.Command.from_dict(payload)
        except C.ContractError as exc:
            return {"ok": False, "detail": str(exc)}
        resp = bus.request(self.ctx, C.CMD_ENDPOINT, payload, timeout_ms=3000)
        if resp is None:
            return {"ok": False, "detail": "Brahma did not answer (is it running?)"}
        return {"ok": bool(resp.get("ok")), "detail": resp.get("detail", ""), "phase": resp.get("phase")}

    def teardown(self) -> None:
        self.web.close()


def main(argv: list[str] | None = None) -> None:
    Sanjaya(args=cli.parse("sanjaya", argv)).run()


if __name__ == "__main__":
    main()
