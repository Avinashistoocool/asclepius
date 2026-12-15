"""Narada process: the only MAVLink owner (SANJEEVANI.md §2).

* Publishes every decoded message as ``mav.rx.<sysid>`` (C1: position/attitude 10 Hz, the rest 2 Hz).
* Serves ``mav.cmd`` on the MAV ROUTER, highest priority first (Vishnu 0 > Brahma 1 > Dhanvantari 2),
  retries each command 3 times and publishes ``mav.cmd.result``.
* ``--sim`` replaces the radios with :mod:`sanjeevani.narada.sim`; otherwise one pymavlink link per radio
  in the fleet YAML (or ``SANJEEVANI_MAVLINK=tcp:127.0.0.1:5760`` style overrides for ArduPilot SITL).
"""
from __future__ import annotations

import logging
import os
import time

from ..common import bus, cli
from ..common import contract as C
from ..common.config import load_fleet
from .sim import SimDrone

log = logging.getLogger("narada")
FAST_HZ, SLOW_HZ = 10.0, 2.0
RETRIES = 3


class Narada(bus.Worker):
    name = "narada"
    tick_hz = 50.0

    def setup(self) -> None:
        args = self.opts["args"]
        self.fleet = load_fleet(args.fleet)
        self.router = bus.Router(self.ctx, C.MAV_ENDPOINT)
        self._t_fast = self._t_slow = 0.0
        self._t_step = time.monotonic()
        real = args.sitl or not args.sim
        if real:
            from .link import MavLink, sitl_problem  # pymavlink only needed with real radios / SITL
            problem = sitl_problem(self.fleet) if args.sitl else None
            if problem:
                log.error("%s", problem)
                raise SystemExit(C.EXIT_NO_SITL)   # Vishnu stops the stack: a restart would only fail again
            self.link = MavLink(self.fleet, alive=self.heartbeat)
        else:
            self.link = SimLink(self.fleet)
        log.info("narada up (%s), %d drones", "mavlink" if real else "sim", len(self.fleet.drones))

    def handle(self, req: dict) -> dict:
        C.validate(req)
        if req["topic"] != C.MAV_CMD:
            raise C.ContractError("MAV endpoint takes mav.cmd only")
        ok, detail = False, "no attempt"
        for attempt in range(RETRIES):
            ok, detail = self.link.command(int(req["sysid"]), req["kind"], req["args"])
            if ok:
                break
            if detail.startswith(("unknown", "unsupported", "no drone", "radio ", "no telemetry")):
                break
            if attempt + 1 < RETRIES:
                time.sleep(0.05)
        res = {"req_id": req["req_id"], "sysid": int(req["sysid"]), "kind": req["kind"], "ok": bool(ok),
               "detail": str(detail)}
        self.pub.send(C.MAV_CMD_RESULT, **res)
        return res

    def tick(self) -> None:
        # Drain queued requests highest priority first (lower prio number wins).
        pending = []
        while self.router.sock.poll(0):
            frames = self.router.sock.recv_multipart()
            pending.append((frames[0], bus.unpack(frames[-1])))
        pending.sort(key=lambda p: p[1].get("prio", 9) if isinstance(p[1], dict) else 9)
        for ident, req in pending:
            try:
                resp = self.handle(req)
            except C.ContractError as exc:
                resp = {"req_id": str(req.get("req_id", "")) if isinstance(req, dict) else "", "ok": False,
                        "detail": str(exc)}
            self.router.sock.send_multipart([ident, b"", bus.pack(resp)])
        now = time.monotonic()
        self.link.step(now - self._t_step)
        self._t_step = now
        if now - self._t_fast >= 1.0 / FAST_HZ:
            self._t_fast = now
            self._emit(self.link.fast())
        if now - self._t_slow >= 1.0 / SLOW_HZ:
            self._t_slow = now
            self._emit(self.link.slow())

    def _emit(self, msgs: list[tuple[int, str, dict]]) -> None:
        for sysid, name, data in msgs:
            self.pub.send(f"{C.MAV_RX}{sysid}", sysid=sysid, msg=name, data=data)

    def teardown(self) -> None:
        self.router.close()
        self.link.close()


class SimLink:
    def __init__(self, fleet):
        self.drones = {d.sysid: SimDrone(d.sysid, i) for i, d in enumerate(fleet.drones)}
        self.fail = set(int(s) for s in os.environ.get("SANJEEVANI_SIM_SILENT", "").split(",") if s.strip())

    def command(self, sysid: int, kind: str, args: dict) -> tuple[bool, str]:
        d = self.drones.get(sysid)
        if d is None:
            return False, f"no drone {sysid}"
        return d.command(kind, args)

    def step(self, dt: float) -> None:
        for d in self.drones.values():
            d.step(dt)

    def fast(self):
        return [(s, n, data) for s, d in self.drones.items() if s not in self.fail for n, data in d.fast()]

    def slow(self):
        return [(s, n, data) for s, d in self.drones.items() if s not in self.fail for n, data in d.slow()]

    def close(self) -> None:
        pass


def main(argv: list[str] | None = None) -> None:
    Narada(args=cli.parse("narada", argv)).run()


if __name__ == "__main__":
    main()
