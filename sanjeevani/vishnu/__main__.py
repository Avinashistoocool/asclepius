"""Vishnu root: the single launch command. Runs the bus proxy and supervises every SANJEEVANI process (C4).

``python -m sanjeevani --fleet config/presets/3p2.yaml [--sim]`` (same as ``python -m sanjeevani.vishnu``).

* Binds the XSUB/XPUB proxy on 127.0.0.1 (in a thread of this process, so it never needs a restart).
* Starts the children in dependency order (SANJEEVANI.md §5) with the same flags.
* A child that exits, or whose ``sys.hb`` is older than 1 s after its first beat, is restarted at once.
  Brahma rebuilds from its journal, Smriti re-attaches to the mission row, the drones keep flying AUTO.
* Publishes ``sys.health`` at 2 Hz and ``sys.event`` on every start or restart.
"""
from __future__ import annotations

import argparse
import logging
import os
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field

import zmq

from ..common import bus, cli
from ..common import contract as C

log = logging.getLogger("vishnu")
HB_TIMEOUT_S = 1.0
FIRST_HB_GRACE_S = 30.0  # first beat may take a while (model load, imports)
STARTUP_ORDER = ("smriti", "brahma", "narada", "garuda", "kala", "vishwakarma", "dhanvantari", "vishnu.safety",
                 "sanjaya")


@dataclass
class Child:
    name: str          # module under sanjeevani., e.g. "vishnu.safety"
    proc_name: str     # name in sys.hb, e.g. "vishnu-safety"
    popen: subprocess.Popen | None = None
    t_start: float = 0.0
    last_hb: float | None = None
    restarts: int = 0
    log_path: str = ""
    extra: list[str] = field(default_factory=list)


def _proc_name(mod: str) -> str:
    return mod.replace(".", "-")


class Supervisor:
    def __init__(self, args: argparse.Namespace, modules: tuple[str, ...] = STARTUP_ORDER):
        self.args = args
        self.ctx = zmq.Context.instance()
        self.stop = threading.Event()
        self.children = {_proc_name(m): Child(m, _proc_name(m)) for m in modules}
        self.proxy = threading.Thread(target=bus.run_proxy, args=(self.ctx, self.stop), name="proxy", daemon=True)
        self.logs = os.path.join(args.run_dir, "logs")
        os.makedirs(self.logs, exist_ok=True)
        os.environ.setdefault("SANJEEVANI_RUN_TOKEN", time.strftime("run-%Y%m%d-%H%M%S"))

    def spawn(self, c: Child) -> None:
        argv = [sys.executable, "-m", f"sanjeevani.{c.name}", *cli.child_argv(self.args), *c.extra]
        c.log_path = os.path.join(self.logs, f"{c.proc_name}.log")
        fh = open(c.log_path, "ab")
        flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
        c.popen = subprocess.Popen(argv, stdout=fh, stderr=subprocess.STDOUT, env=os.environ.copy(),
                                   creationflags=flags)
        fh.close()
        c.t_start, c.last_hb = time.monotonic(), None
        log.info("started %s pid %d", c.name, c.popen.pid)

    def kill(self, c: Child) -> None:
        p = c.popen
        if p and p.poll() is None:
            p.terminate()
            try:
                p.wait(2)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait(2)

    def restart(self, c: Child, why: str) -> None:
        self.kill(c)
        c.restarts += 1
        self.spawn(c)
        text = f"restarted {c.name} ({why}); restart #{c.restarts}"
        log.warning(text)
        self.pub.send(C.SYS_EVENT, level="WARN", text=text, data={"proc": c.proc_name, "restarts": c.restarts})

    def health(self) -> list[dict]:
        now = time.monotonic()
        return [{"proc": c.proc_name, "pid": c.popen.pid if c.popen else 0,
                 "alive": bool(c.popen and c.popen.poll() is None),
                 "hb_age_s": None if c.last_hb is None else round(now - c.last_hb, 2), "restarts": c.restarts}
                for c in self.children.values()]

    def run(self) -> int:
        self.proxy.start()
        time.sleep(0.2)
        self.pub = bus.Publisher(self.ctx, "vishnu")
        sub = bus.Subscriber(self.ctx, (C.SYS_HB,))
        for c in self.children.values():
            self.spawn(c)
            time.sleep(0.15)
        self.pub.send(C.SYS_EVENT, level="INFO", text=f"SANJEEVANI up: {len(self.children)} processes",
                      data={"fleet": str(self.args.fleet), "sim": bool(self.args.sim)})
        host, port = C.HOST, self.args.web_port
        log.info("Sanjaya web UI on %s:%d", host, port)
        last_health = 0.0
        try:
            while not self.stop.is_set():
                msg = sub.recv(50)
                while msg is not None:
                    c = self.children.get(msg["proc"])
                    if c:
                        c.last_hb = time.monotonic()
                    msg = sub.recv(0)
                now = time.monotonic()
                for c in self.children.values():
                    if c.popen.poll() is not None:
                        self.restart(c, f"exit code {c.popen.returncode}")
                    elif c.last_hb is not None and now - c.last_hb > HB_TIMEOUT_S:
                        self.restart(c, f"no heartbeat for {now - c.last_hb:.1f} s")
                    elif c.last_hb is None and now - c.t_start > FIRST_HB_GRACE_S:
                        self.restart(c, "never sent a heartbeat")
                if now - last_health >= 0.5:
                    last_health = now
                    self.pub.send(C.SYS_HEALTH, procs=self.health())
        finally:
            for c in reversed(list(self.children.values())):
                self.kill(c)
            sub.close()
            self.pub.close()
            self.stop.set()
            self.proxy.join(1)
        return 0


def main(argv: list[str] | None = None) -> int:
    ap = cli.parser("vishnu")
    ap.add_argument("--only", default="", help="comma list of modules to run (default: all), e.g. brahma,narada")
    args = cli.parse("vishnu", argv, ap)
    mods = tuple(m for m in STARTUP_ORDER if not args.only or m in args.only.split(","))
    sup = Supervisor(args, mods)

    def _stop(*_: object) -> None:
        sup.stop.set()

    signal.signal(signal.SIGINT, _stop)
    try:
        signal.signal(signal.SIGTERM, _stop)
    except ValueError:
        pass
    if hasattr(signal, "SIGBREAK"):
        signal.signal(signal.SIGBREAK, _stop)
    return sup.run()


if __name__ == "__main__":
    sys.exit(main())
