"""ArduCopter SITL for SANJEEVANI on Windows, macOS and Linux (no WSL, no Docker). Standard library only.

* Windows: ArduPilot's prebuilt Cygwin SITL (the build Mission Planner's "Simulation" tab runs), downloaded once
  and cached in the gitignored ``tools/sitl/`` folder.
* macOS / Linux: ArduPilot publishes no prebuilt SITL for these, so build ``arducopter`` once from an ArduPilot
  checkout (``./waf configure --board sitl && ./waf copter``, native arm64 or x86_64). This script then uses the
  first of: ``$SANJEEVANI_SITL_BIN``, ``tools/sitl/bin/arducopter``, ``$ARDUPILOT_HOME/build/sitl/bin/arducopter``,
  ``~/ardupilot/build/sitl/bin/arducopter``. ``copter.parm`` comes from that checkout or is downloaded once.

    python scripts/sitl.py start -n 2      # starts 2 copters, prints SANJEEVANI_MAVLINK
    python scripts/sitl.py status
    python scripts/sitl.py stop            # kills only the PIDs this script started

Instance ``i`` gets ``-I i``, ``SYSID_THISMAV = i+1`` and a home 5 m north of the previous one, at the same field
origin as the ``--sim`` drones (sanjeevani/narada/sim.py). SANJEEVANI connects to SERIAL1 on tcp:127.0.0.1:5762+10*i
(the same ports as config/presets/gazebo.yaml). SERIAL0 streams to udp:127.0.0.1:14550+10*i for Mission Planner or
QGroundControl: this build exits when a SERIAL0 TCP client disconnects, so SERIAL0 must not be the stack's link.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "tools" / "sitl"
BIN = CACHE / "bin"
RUN = CACHE / "run"
PIDS = CACHE / "pids.json"
SITL_URL = "https://firmware.ardupilot.org/Tools/MissionPlanner/sitl/{channel}/"  # rulecheck: allow OFFLINE dev-time download, cached in tools/sitl
PARM_URL = "https://raw.githubusercontent.com/ArduPilot/ardupilot/master/Tools/autotest/default_params/copter.parm"  # rulecheck: allow OFFLINE dev-time download, cached
FILES = ["ArduCopter.elf", "cygatomic-1.dll", "cyggcc_s-1.dll", "cyggcc_s-seh-1.dll", "cyggomp-1.dll",
         "cygiconv-2.dll", "cygintl-8.dll", "cygquadmath-0.dll", "cygssp-0.dll", "cygstdc++-6.dll",
         "cygwin1.dll", "git.txt"]
HOME = (28.5466, 77.1930, 216.0, 0.0)   # lat, lon, AMSL m, heading (same origin as the --sim drones)
# Per-instance overrides on top of ArduPilot's copter.parm (the SITL defaults ArduPilot's autotest uses).
SITL_PARAMS = {
    "SERVO9_FUNCTION": 0,    # bay servos driven by DO_SET_SERVO (sanjeevani Dhanvantari drop)
    "SERVO10_FUNCTION": 0,
    "RTL_ALT": 1500,
}


def _get(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    with urllib.request.urlopen(url, timeout=60) as r, open(tmp, "wb") as f:
        shutil.copyfileobj(r, f)
    tmp.replace(dest)


IS_WIN = os.name == "nt"
BUILD_HINT = ("no ArduCopter SITL binary found. ArduPilot has no prebuilt SITL for this OS; build it once:\n"
              "  git clone --recurse-submodules https://github.com/ArduPilot/ardupilot ~/ardupilot\n"  # rulecheck: allow OFFLINE dev-time build instructions
              "  cd ~/ardupilot && Tools/environment_install/install-prereqs-mac.sh -y   # Linux: install-prereqs-ubuntu.sh\n"
              "  ./waf configure --board sitl && ./waf copter\n"
              "then run this again, or point SANJEEVANI_SITL_BIN at build/sitl/bin/arducopter")


def _posix_candidates() -> list[Path]:
    out = []
    if os.environ.get("SANJEEVANI_SITL_BIN"):
        out.append(Path(os.environ["SANJEEVANI_SITL_BIN"]).expanduser())
    out.append(BIN / "arducopter")
    if os.environ.get("ARDUPILOT_HOME"):
        out.append(Path(os.environ["ARDUPILOT_HOME"]).expanduser() / "build" / "sitl" / "bin" / "arducopter")
    out.append(Path.home() / "ardupilot" / "build" / "sitl" / "bin" / "arducopter")
    return out


def find_posix_binary() -> Path | None:
    for c in _posix_candidates():
        if c.is_file() and os.access(c, os.X_OK):
            return c
    return None


def _posix_parm(exe: Path, force: bool) -> Path:
    """copter.parm in the cache: copied from the ArduPilot checkout that built ``exe``, else downloaded."""
    dest = BIN / "copter.parm"
    if dest.exists() and not force:
        return dest
    for root in exe.resolve().parents:
        src = root / "Tools" / "autotest" / "default_params" / "copter.parm"
        if src.is_file():
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest)
            return dest
    _get(PARM_URL, dest)
    return dest


def download(channel: str = "CopterStable", force: bool = False) -> Path:
    """The SITL executable to run (Windows: downloaded and cached; macOS / Linux: a local build)."""
    if not IS_WIN:
        exe = find_posix_binary()
        if exe is None:
            sys.exit(BUILD_HINT)
        _posix_parm(exe, force)
        return exe
    exe = BIN / "ArduCopter.exe"
    if exe.exists() and (BIN / "copter.parm").exists() and not force:
        return exe
    base = SITL_URL.format(channel=channel)
    for name in FILES:
        print(f"  {base}{name}")
        _get(base + urllib.parse.quote(name), BIN / name)
    _get(PARM_URL, BIN / "copter.parm")
    shutil.copyfile(BIN / "ArduCopter.elf", exe)   # a Windows PE despite the name; needs .exe to launch
    print(f"cached in {BIN}")
    return exe


def port(i: int) -> int:
    return 5762 + 10 * i


def endpoints(n: int, base: int = 0) -> str:
    return ",".join(f"r{i + 1}=tcp:127.0.0.1:{port(base + i)}" for i in range(n))


def preset(n: int) -> str:
    """The SITL fleet preset matching ``n`` copters (sysid i+1 on radio r{i+1})."""
    return {8: "config/presets/sitl-5p3.yaml"}.get(n, "config/presets/sitl.yaml")


def _load_pids() -> list[dict]:
    try:
        return json.loads(PIDS.read_text())
    except (OSError, ValueError):
        return []


def _alive(pid: int) -> bool:
    if IS_WIN:
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True).stdout
        return str(pid) in out.split()
    try:
        os.waitpid(pid, os.WNOHANG)  # reap it if it is our own exited child (start's dead-instance check)
    except ChildProcessError:
        pass
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:  # a zombie still answers kill(pid, 0)
        st = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    except OSError:
        return True
    return bool(st) and not st.startswith("Z")


def _spawn(cmd: list[str], wd: Path, log) -> subprocess.Popen:
    """Start one copter detached, so it outlives the shell (and any job object) that ran ``start``."""
    kw = dict(cwd=wd, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
    if not IS_WIN:
        return subprocess.Popen(cmd, start_new_session=True, **kw)
    base = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
    try:
        return subprocess.Popen(cmd, creationflags=base | subprocess.CREATE_BREAKAWAY_FROM_JOB, **kw)
    except OSError:  # the job forbids breakaway: start without it
        return subprocess.Popen(cmd, creationflags=base, **kw)


def start(n: int, speedup: float, wipe: bool, home: tuple[float, ...], base: int = 0) -> None:
    running = [p for p in _load_pids() if _alive(p["pid"])]
    if running:
        sys.exit(f"SITL already running (PIDs {[p['pid'] for p in running]}); run 'stop' first")
    exe = download()
    procs = []
    for i in range(n):
        wd = RUN / f"i{base + i}"
        wd.mkdir(parents=True, exist_ok=True)
        parm = wd / "sanjeevani.parm"
        parm.write_text("".join(f"{k} {v}\n" for k, v in {**SITL_PARAMS, "SYSID_THISMAV": i + 1}.items()))
        lat = home[0] + i * 5e-5
        k = base + i   # SITL instance: ports 5760+10*k, so --instance-base keeps a second set off the first
        cmd = [str(exe), "-M", "quad", "-I", str(k), "--sysid", str(i + 1), "-s", f"{speedup:g}",
               "--home", f"{lat:.7f},{home[1]:.7f},{home[2]:g},{home[3]:g}",
               "--defaults", f"{BIN / 'copter.parm'},{parm}", "--serial0", f"udpclient:127.0.0.1:{14550 + 10 * k}"]
        if wipe:
            cmd.append("-w")
        log = open(wd / "sitl.log", "w")
        p = _spawn(cmd, wd, log)
        procs.append({"pid": p.pid, "instance": k, "sysid": i + 1, "port": port(k)})
        print(f"  copter {i + 1}: PID {p.pid}  sysid {i + 1}  tcp:127.0.0.1:{port(k)}  log {wd / 'sitl.log'}")
    PIDS.write_text(json.dumps(procs, indent=1))
    time.sleep(1.0)
    dead = [p for p in procs if not _alive(p["pid"])]
    if dead:
        sys.exit(f"SITL instance(s) exited at once: {dead}; see the sitl.log files")
    mav = endpoints(n, base)
    print("\nSANJEEVANI_MAVLINK=" + mav)
    if IS_WIN:
        print(f'PowerShell:  $env:SANJEEVANI_MAVLINK = "{mav}"')
    else:
        print(f'bash/zsh:    export SANJEEVANI_MAVLINK="{mav}"')
    print(f"Then:        python -m sanjeevani --fleet {preset(n)} --sitl")


def stop() -> None:
    for p in _load_pids():
        if _alive(p["pid"]):
            if IS_WIN:
                subprocess.run(["taskkill", "/PID", str(p["pid"]), "/T", "/F"], capture_output=True)
            else:
                try:  # each copter leads its own session and process group (start_new_session)
                    if os.getpgid(p["pid"]) == p["pid"]:
                        os.killpg(p["pid"], signal.SIGTERM)
                    else:
                        os.kill(p["pid"], signal.SIGTERM)
                except (ProcessLookupError, PermissionError):
                    pass
            print(f"stopped PID {p['pid']} (copter {p['sysid']})")
    PIDS.unlink(missing_ok=True)


def status() -> None:
    procs = _load_pids()
    if not procs:
        print("no SITL started by this script")
    for p in procs:
        print(f"copter {p['sysid']}: PID {p['pid']} tcp:127.0.0.1:{p['port']} "
              f"{'running' if _alive(p['pid']) else 'exited'}")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="python scripts/sitl.py", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("download", help="Windows: fetch and cache the SITL binaries; macOS/Linux: locate the local build")
    d.add_argument("--channel", default="CopterStable", help="CopterStable (default), Beta or '' for latest")
    d.add_argument("--force", action="store_true")
    s = sub.add_parser("start", help="start N copters")
    s.add_argument("-n", type=int, default=2)
    s.add_argument("--speedup", type=float, default=1.0)
    s.add_argument("--wipe", action="store_true", help="wipe each instance's saved parameters (eeprom.bin)")
    s.add_argument("--home", default=",".join(f"{v:g}" for v in HOME), help="lat,lon,alt,heading of copter 1")
    s.add_argument("--instance-base", type=int, default=0,
                   help="first SITL instance number (ports 5762+10*k); use e.g. 20 to run beside another SITL set")
    sub.add_parser("stop", help="stop the copters this script started")
    sub.add_parser("status")
    e = sub.add_parser("env", help="print the SANJEEVANI_MAVLINK value")
    e.add_argument("-n", type=int, default=2)
    e.add_argument("--instance-base", type=int, default=0)
    a = ap.parse_args(argv)
    if a.cmd == "download":
        download(a.channel.replace("''", ""), a.force)
    elif a.cmd == "start":
        start(a.n, a.speedup, a.wipe, tuple(float(v) for v in a.home.split(",")), a.instance_base)
    elif a.cmd == "stop":
        stop()
    elif a.cmd == "status":
        status()
    else:
        print(endpoints(a.n, a.instance_base))


if __name__ == "__main__":
    main()
