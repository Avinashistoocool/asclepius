"""Vishnu root: the single launch command. Runs the bus proxy and supervises every SANJEEVANI process (C4).

``python -m sanjeevani --fleet config/presets/3p2.yaml [--sim]`` (same as ``python -m sanjeevani.vishnu``).

* Binds the XSUB/XPUB proxy on 127.0.0.1 (in a thread of this process, so it never needs a restart).
* Starts the children in dependency order (SANJEEVANI.md Â§5) with the same flags.
* A child that exits, or whose ``sys.hb`` is older than 1 s after its first beat, is restarted at once.
  Brahma rebuilds from its journal, Smriti re-attaches to the mission row, the drones keep flying AUTO.
  A child that keeps dying within 10 s of starting backs off (1, 2, 4 ... 30 s); after 8 such failures in a
  row Vishnu stops the stack with the child's log path.
* Every launch is a fresh mission in ``data/runs/<time>/`` (``data/runs/LATEST`` names it); ``--resume``
  continues the latest run and replays its journal.
* Refuses to start, naming the PID, if a bus port or the web port is taken (an old stack still running).
* Nothing outlives Vishnu: on Windows every child is in a kill-on-close job object, and Ctrl+C, Ctrl+Break,
  closing the console or ``python -m sanjeevani stop`` kill the whole process tree.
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
from pathlib import Path

import zmq

from ..common import bus, cli, proc
from ..common import contract as C
from ..common.config import ConfigError, load_fleet

log = logging.getLogger("vishnu")
HB_TIMEOUT_S = 1.0
FIRST_HB_GRACE_S = 30.0  # first beat may take a while (model load, imports)
STABLE_S = 10.0          # a child that ran this long before failing is restarted at once
BACKOFF_BASE_S = 1.0     # otherwise wait 1, 2, 4 ... s
BACKOFF_MAX_S = 30.0
MAX_FAST_FAILS = 8       # then stop the stack: something is wrong that a restart will not fix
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
    next_restart: float | None = None  # restart pending (backoff)
    fast_fails: int = 0                # consecutive restarts that died within STABLE_S
    uptime: float = 0.0
    why: str = ""
    extra: list[str] = field(default_factory=list)


def _proc_name(mod: str) -> str:
    return mod.replace(".", "-")


class Supervisor:
    def __init__(self, args: argparse.Namespace, modules: tuple[str, ...] = STARTUP_ORDER):
        self.args = args
        self.ctx = zmq.Context.instance()
        self.stop = threading.Event()
        self.children = {_proc_name(m): Child(m, _proc_name(m)) for m in modules}
        self.proxy: threading.Thread | None = None
        self.logs = os.path.join(args.run_dir, "logs")
        os.makedirs(self.logs, exist_ok=True)
        os.environ["SANJEEVANI_RUN_TOKEN"] = run_token(Path(args.run_dir))
        os.environ["SANJEEVANI_RUN_DIR"] = str(args.run_dir)
        os.environ[proc.SUPERVISOR_ENV] = str(os.getpid())  # POSIX workers stop if this process vanishes

    def spawn(self, c: Child) -> None:
        argv = [sys.executable, "-m", f"sanjeevani.{c.name}", *cli.child_argv(self.args), *c.extra]
        c.log_path = os.path.join(self.logs, f"{c.proc_name}.log")
        fh = open(c.log_path, "ab")
        try:
            c.popen = subprocess.Popen(argv, stdout=fh, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                       env=os.environ.copy(), **proc.popen_flags())
        finally:
            fh.close()
        c.t_start, c.last_hb, c.next_restart = time.monotonic(), None, None
        log.info("started %s pid %d", c.name, c.popen.pid)

    def kill(self, c: Child, grace_s: float = 2.0) -> None:
        """Stop ``c`` and everything it started (the .venv shim's real python included)."""
        p = c.popen
        if p is None:
            return
        if p.poll() is None and grace_s > 0:
            proc.ask_stop(p)
            try:
                p.wait(grace_s)
            except subprocess.TimeoutExpired:
                pass
        proc.kill_tree(p.pid)  # the whole tree: a .venv shim's real python too
        try:
            p.wait(2)
        except subprocess.TimeoutExpired:
            log.error("%s pid %d did not exit", c.name, p.pid)

    def restart_delay(self, c: Child) -> float:
        """0 s for an isolated crash; doubling backoff when the child keeps dying soon after start."""
        if c.restarts == 0 or c.uptime >= STABLE_S:
            c.fast_fails = 0
            return 0.0
        c.fast_fails += 1
        return min(BACKOFF_MAX_S, BACKOFF_BASE_S * 2 ** (c.fast_fails - 1))

    def schedule_restart(self, c: Child, why: str) -> None:
        c.uptime = time.monotonic() - c.t_start
        self.kill(c, grace_s=0.0 if c.popen.poll() is not None else 2.0)
        delay = self.restart_delay(c)
        if c.fast_fails >= MAX_FAST_FAILS:
            self.give_up(c, f"{c.name} keeps failing ({why}); gave up after {c.fast_fails} quick restarts. "
                            f"See {c.log_path}")
            return
        c.next_restart = time.monotonic() + delay
        c.why = why
        if delay:
            log.warning("%s failed again (%s); restarting in %.0f s", c.name, why, delay)

    def give_up(self, c: Child, text: str) -> None:
        """Stop the whole stack with ``text``: ``c`` failed in a way a restart cannot fix."""
        log.error(text)
        self.pub.send(C.SYS_EVENT, level="ERROR", text=text, data={"proc": c.proc_name, "restarts": c.restarts})
        self.failed = text
        self.stop.set()

    def on_exit(self, c: Child) -> None:
        if c.popen.returncode == C.EXIT_CONFIG:
            reason = self.config_error(c)
            if reason:
                self.give_up(c, f"{reason}\nFix the fleet YAML (radio ports: ls /dev/cu.* on macOS, "
                                f"or set usb_serial so the radio is found on any OS), then launch again")
            else:
                self.give_up(c, "SITL not running / SANJEEVANI_MAVLINK not set: run "
                                "python scripts/sitl.py start, then launch again")
        else:
            self.schedule_restart(c, f"exit code {c.popen.returncode}")

    @staticmethod
    def config_error(c: Child) -> str:
        """The ``CONFIG ERROR: ...`` line a child printed before exiting 78, or ``""``."""
        try:
            with open(c.log_path, "rb") as fh:
                fh.seek(0, os.SEEK_END)
                fh.seek(max(0, fh.tell() - 8192))
                tail = fh.read().decode("utf-8", "replace")
        except OSError:
            return ""
        i = tail.rfind("CONFIG ERROR:")
        return tail[i:].strip() if i >= 0 else ""

    def restart(self, c: Child) -> None:
        c.restarts += 1
        self.spawn(c)
        text = f"restarted {c.name} ({c.why}); restart #{c.restarts}"
        log.warning(text)
        self.pub.send(C.SYS_EVENT, level="WARN", text=text, data={"proc": c.proc_name, "restarts": c.restarts})

    def health(self) -> list[dict]:
        now = time.monotonic()
        return [{"proc": c.proc_name, "pid": c.popen.pid if c.popen else 0,
                 "alive": bool(c.popen and c.popen.poll() is None),
                 "hb_age_s": None if c.last_hb is None else round(now - c.last_hb, 2), "restarts": c.restarts}
                for c in self.children.values()]

    def preflight(self) -> None:
        """Refuse to start on a busy bus or web port, naming who holds it (usually a stack left running)."""
        ports = proc.stack_ports(C.PORT_BASE, self.args.web_port if "sanjaya" in self.mods() else None)
        busy = proc.busy_ports(ports)
        if busy:
            lines = [f"  port {p}: " + (proc.describe(pid) if pid else "unknown process") for p, pid in busy]
            raise StackError("SANJEEVANI ports already in use (another stack still running?):\n" + "\n".join(lines)
                             + "\nStop it with:  python -m sanjeevani stop"
                             + (f" --port-base {C.PORT_BASE}" if C.PORT_BASE != 5550 else "")
                             + "\nor pick other ports: SANJEEVANI_PORT_BASE=<n> and --web-port <n>.")

    def mods(self) -> list[str]:
        return [c.name for c in self.children.values()]

    def write_stackfile(self) -> None:
        proc.write_stackfile({"launcher": os.getpid(), "run_dir": str(self.args.run_dir),
                              "port_base": C.PORT_BASE, "web_port": self.args.web_port,
                              "pids": [os.getpid()] + [c.popen.pid for c in self.children.values() if c.popen]})

    def run(self) -> int:
        self.failed = ""
        self.preflight()
        try:
            xsub, xpub = bus.bind_proxy(self.ctx)
        except bus.PortInUse as exc:
            port = int(str(exc).rsplit(":", 1)[1])
            owner = proc.port_owner(port)
            raise StackError(f"bus port {port} is already in use by "
                             f"{proc.describe(owner) if owner else 'another process'}. "
                             "Stop the old stack with:  python -m sanjeevani stop") from exc
        self.proxy = threading.Thread(target=bus.pump_proxy, args=(xsub, xpub, self.stop), name="proxy",
                                      daemon=True)
        self.proxy.start()
        self.pub = bus.Publisher(self.ctx, "vishnu")
        sub = bus.Subscriber(self.ctx, (C.SYS_HB,))
        time.sleep(0.2)
        try:
            for c in self.children.values():
                if self.stop.is_set():
                    break
                self.spawn(c)
                time.sleep(0.15)
            self.write_stackfile()
            self.pub.send(C.SYS_EVENT, level="INFO", text=f"SANJEEVANI up: {len(self.children)} processes",
                          data={"fleet": str(self.args.fleet), "sim": bool(self.args.sim),
                                "run_dir": str(self.args.run_dir)})
            log.info("run dir %s", self.args.run_dir)
            log.info("Sanjaya web UI on %s:%d  (Ctrl+C stops everything)", C.HOST, self.args.web_port)
            last_health = 0.0
            while not self.stop.is_set():
                msg = sub.recv(50)
                while msg is not None:
                    c = self.children.get(msg["proc"])
                    if c:
                        c.last_hb = time.monotonic()
                    msg = sub.recv(0)
                now = time.monotonic()
                spawned = False
                for c in self.children.values():
                    if self.stop.is_set():
                        break
                    if c.next_restart is not None:
                        if now >= c.next_restart:
                            self.restart(c)
                            spawned = True
                    elif c.popen.poll() is not None:
                        self.on_exit(c)
                    elif c.last_hb is not None and now - c.last_hb > HB_TIMEOUT_S:
                        self.schedule_restart(c, f"no heartbeat for {now - c.last_hb:.1f} s")
                    elif c.last_hb is None and now - c.t_start > FIRST_HB_GRACE_S:
                        self.schedule_restart(c, "never sent a heartbeat")
                if spawned:
                    self.write_stackfile()
                if now - last_health >= 0.5:
                    last_health = now
                    self.pub.send(C.SYS_HEALTH, procs=self.health())
        finally:
            log.info("stopping %d processes", len(self.children))
            for c in self.children.values():  # ask everyone at once, then wait and kill what is left
                if c.popen and c.popen.poll() is None:
                    proc.ask_stop(c.popen)
            deadline = time.monotonic() + 3.0
            for c in reversed(list(self.children.values())):
                self.kill(c, grace_s=max(0.0, deadline - time.monotonic()))
            sub.close()
            self.pub.close()
            self.stop.set()
            self.proxy.join(1)
            proc.stackfile().unlink(missing_ok=True)
            log.info("all processes stopped; run dir %s", self.args.run_dir)
        return 1 if self.failed else 0


class StackError(SystemExit):
    """Startup refused with a message for the operator (exit code 2)."""

    def __init__(self, text: str):
        super().__init__(text)
        self.text = text


def run_token(run_dir: Path) -> str:
    """Mission name for Smriti; kept in the run dir so --resume re-attaches to the same mission row."""
    path = run_dir / "run_token"
    try:
        token = path.read_text(encoding="utf-8").strip()
        if token:
            return token
    except OSError:
        pass
    token = time.strftime("run-%Y%m%d-%H%M%S")
    path.write_text(token + "\n", encoding="utf-8")
    return token


def stop_main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="python -m sanjeevani stop",
                                 description="Kill a running SANJEEVANI stack (launcher and every module).")
    ap.add_argument("--port-base", type=int, default=C.PORT_BASE, help="bus port base of the stack to stop")
    ap.add_argument("--web-port", type=int, default=C.SANJAYA_HTTP[1])
    ap.add_argument("--all", action="store_true",
                    help="kill every 'python -m sanjeevani...' process on this machine, whatever its ports")
    a = ap.parse_args(argv)
    proc.stop_stack(a.port_base, a.web_port, every=a.all)
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv[:1] == ["stop"]:
        return stop_main(argv[1:])
    ap = cli.parser("vishnu")
    ap.add_argument("--only", default="", help="comma list of modules to run (default: all), e.g. brahma,narada")
    args = cli.parse("vishnu", argv, ap)
    try:
        load_fleet(args.fleet)   # a bad YAML would make every module fail: say why once, start nothing
    except ConfigError as exc:
        log.error("CONFIG ERROR: %s\nFix the fleet YAML (radio ports: ls /dev/cu.* on macOS, or set usb_serial "
                  "so the radio is found on any OS), then launch again", exc)
        return C.EXIT_CONFIG
    cli.mark_latest(Path(args.run_dir))
    proc.kill_on_exit()  # Windows: closing the console or killing Vishnu takes every child with it
    mods = tuple(m for m in STARTUP_ORDER if not args.only or m in args.only.split(","))
    sup = Supervisor(args, mods)

    def _stop(*_: object) -> None:
        sup.stop.set()

    signal.signal(signal.SIGINT, _stop)
    for sig in ("SIGTERM", "SIGBREAK", "SIGHUP"):  # SIGHUP: the macOS / Linux terminal was closed
        try:
            signal.signal(getattr(signal, sig), _stop)
        except (AttributeError, ValueError):
            pass
    try:
        return sup.run()
    except StackError as exc:
        log.error("%s", exc.text)
        return 2


if __name__ == "__main__":
    sys.exit(main())
