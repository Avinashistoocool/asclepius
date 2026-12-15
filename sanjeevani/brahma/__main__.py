"""Brahma process: owns mission state, serves operator commands, journals, publishes state.* (SANJEEVANI.md §3).

Run: ``python -m sanjeevani.brahma --fleet config/presets/3p2.yaml [--sim]`` (normally started by Vishnu).
"""
from __future__ import annotations

import json
import logging
import os
import queue
import threading
import time
from pathlib import Path

from ..common import bus, cli, mavcmd
from ..common import contract as C
from ..common.config import load_fleet
from .core import JOURNALED, Core

log = logging.getLogger("brahma")
PUBLISH_HZ = 5.0
FSYNC_S = 1.0
TAKEOFF_WAIT_S = 20.0      # a takeoff that has not climbed by then has failed (copter disarms on the ground)
TAKEOFF_CLIMB_M = 3.0      # climbing past this lets the next start step (staging GOTO) go out


class Journal:
    """Append-only JSONL of state-changing events, fsync'd every second (§3)."""

    def __init__(self, path: Path):
        self.path = path
        self.f = open(path, "a", encoding="utf-8")
        self._last_sync = time.monotonic()

    @staticmethod
    def replay(path: Path) -> list[dict]:
        if not path.exists():
            return []
        out = []
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                break  # torn last line after a crash
        return out

    def write(self, ev: dict) -> None:
        self.f.write(json.dumps(ev, separators=(",", ":")) + "\n")

    def maybe_sync(self, force: bool = False) -> None:
        if force or time.monotonic() - self._last_sync >= FSYNC_S:
            self.f.flush()
            os.fsync(self.f.fileno())
            self._last_sync = time.monotonic()

    def close(self) -> None:
        self.maybe_sync(force=True)
        self.f.close()


class Brahma(bus.Worker):
    name = "brahma"
    topics = (C.MAV_RX, C.GARUDA_DET, C.GARUDA_VIDEO, C.DHANVANTARI_TASK, C.VISHNU_ALERT, C.PLAN_MISSIONS)
    tick_hz = 20.0

    def setup(self) -> None:
        args = self.opts["args"]
        self.core = Core(load_fleet(args.fleet), sim=bool(getattr(args, "sim", False)))
        jpath = Path(args.run_dir) / "journal.jsonl"
        replayed = Journal.replay(jpath)
        for ev in replayed:
            try:
                self.core.apply(ev)  # actions are not re-executed on replay
            except Exception as exc:  # noqa: BLE001 - a bad line must not stop recovery
                log.warning("journal replay skipped %s: %s", ev.get("k"), exc)
        self.journal = Journal(jpath)
        if replayed:
            log.info("replayed %d journal events; phase %s", len(replayed), self.core.phase)
            self.pub.send(C.SYS_EVENT, level="INFO", text=f"brahma recovered {len(replayed)} events",
                          data={"phase": self.core.phase})
        self.results: queue.Queue = queue.Queue()
        self.router = bus.Router(self.ctx, C.CMD_ENDPOINT)
        self._pub_rev = -1
        self._last_pub = 0.0
        self._last_tick = 0.0
        for action in self.core.recover_actions() if replayed else []:
            self.execute(action)

    # ------------------------------------------------------------------ events
    def feed(self, ev: dict) -> None:
        if ev["k"] in JOURNALED:
            self.journal.write(ev)
        for action in self.core.apply(ev):
            self.execute(action)

    def execute(self, action: tuple) -> None:
        _kind, sysid, steps, delay, tag = action

        def run() -> None:
            if delay:
                time.sleep(delay)
            ok, detail = True, "ok"
            for kind, a in steps:
                if self.core.phase in ("RECALL", "DONE"):
                    # Vishnu owns the fleet from RECALL on; never fight its RTL/LAND.
                    ok, detail = False, f"cancelled by {self.core.phase}"
                    break
                r = mavcmd.send(self.ctx, "brahma", sysid, kind, a,
                                timeout_s=15.0 if kind == "MISSION_UPLOAD" else 5.0)
                if not r.get("ok"):
                    ok, detail = False, f"{kind}: {r.get('detail', '')}"
                    break
                if kind == "TAKEOFF" and not self.wait_climb(sysid, float(a["alt_m"])):
                    # ArduCopter drops a GUIDED takeoff when a position target arrives first: it stays on the
                    # ground and auto-disarms. Hold the next step (staging GOTO) until the climb is under way.
                    ok, detail = False, "TAKEOFF: no climb"
                    break
            self.results.put({"k": "result", "t": time.time(), "tag": tag, "sysid": sysid, "ok": ok,
                              "detail": detail})

        threading.Thread(target=run, daemon=True, name=f"seq-{sysid}-{tag}").start()

    def wait_climb(self, sysid: int, alt_m: float, timeout_s: float = TAKEOFF_WAIT_S) -> bool:
        """True once ``sysid`` is above half its takeoff altitude (or cancelled by RECALL/DONE)."""
        end = time.monotonic() + timeout_s
        while time.monotonic() < end:
            if self.core.phase in ("RECALL", "DONE"):
                return True
            if (self.core.drones[sysid].get("alt_rel_m") or 0.0) >= min(TAKEOFF_CLIMB_M, alt_m / 2):
                return True
            time.sleep(0.2)
        return False

    def on_cmd(self, req: dict) -> dict:
        self.core.reply = None
        self.feed({"k": "cmd", "t": time.time(), "cmd": req})
        rep = self.core.reply or C.reply(str(req.get("req_id", "")), False, "no reply")
        if rep["ok"]:
            cmd = C.Command.from_dict(req)
            self.pub.send(C.UI_CMD, cmd=cmd.cmd, args=cmd.args, req_id=cmd.req_id, operator=cmd.operator)
        self.journal.maybe_sync(force=True)
        self.publish(force=True)
        return rep

    def on_message(self, msg: dict) -> None:
        topic, t = msg["topic"], float(msg["t"])
        if topic.startswith(C.MAV_RX):
            self.feed({"k": "mav", "t": t, "sysid": msg["sysid"], "msg": msg["msg"], "data": msg["data"]})
        elif topic == C.GARUDA_DET:
            body = {k: msg[k] for k in C.SCHEMAS[C.GARUDA_DET]}
            self.feed({"k": "det", "t": t, **body})
        elif topic == C.GARUDA_VIDEO:
            self.feed({"k": "video", "t": t, "sysid": msg["sysid"], "ok": msg["ok"]})
        elif topic == C.DHANVANTARI_TASK:
            self.feed({"k": "task", "t": t, **{k: msg[k] for k in C.SCHEMAS[C.DHANVANTARI_TASK]}})
        elif topic == C.VISHNU_ALERT:
            self.feed({"k": "alert", "t": t, **{k: msg[k] for k in C.SCHEMAS[C.VISHNU_ALERT]}})
        elif topic == C.PLAN_MISSIONS:
            self.feed({"k": "plan", "t": t, "missions": msg["missions"]})

    # ------------------------------------------------------------------ periodic
    def tick(self) -> None:
        while self.router.poll(self.on_cmd, 0):
            pass
        while True:
            try:
                self.feed(self.results.get_nowait())
            except queue.Empty:
                break
        now = time.time()
        if now - self._last_tick >= 0.2:
            self._last_tick = now
            self.feed({"k": "tick", "t": now})
        self.journal.maybe_sync()
        self.publish()

    def publish(self, force: bool = False) -> None:
        now = time.monotonic()
        if not force and self.core.rev == self._pub_rev and now - self._last_pub < 1.0 / PUBLISH_HZ:
            return
        if not force and now - self._last_pub < 0.05:
            return
        self._last_pub, self._pub_rev = now, self.core.rev
        c = self.core
        self.pub.send(C.STATE_MISSION, **c.mission_body(time.time()))
        self.pub.send(C.STATE_DRONES, drones=c.drone_rows())
        self.pub.send(C.STATE_SURVIVORS, survivors=c.survivor_rows())
        self.pub.send(C.STATE_TASKS, tasks=c.task_rows())

    def teardown(self) -> None:
        self.journal.close()
        self.router.close()


def main(argv: list[str] | None = None) -> None:
    Brahma(args=cli.parse("brahma", argv)).run()


if __name__ == "__main__":
    main()
