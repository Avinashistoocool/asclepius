"""Smoke test: start the --sim stack, hit /api/state and the web UI, stop it, and check nothing is left behind.

    python scripts/smoke_sim.py [--port-base 17750] [--web-port 18780] [--playwright]
    python scripts/smoke_sim.py --no-hardware [--fleet config/presets/5p3.yaml] [--duration 20]

``--no-hardware`` launches a hardware preset without ``--sim`` and with no radios or capture cards attached, keeps
it up for ``--duration`` seconds and fails if Vishnu restarted any module (missing devices must not crash-loop).

Used by CI on Windows, macOS and Linux. Uses a temporary SANJEEVANI_DATA and its own ports, so it never touches
a stack running on the default ports. Exit code 0 only if every check passed.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sanjeevani.common import proc  # noqa: E402


def get(url: str, timeout: float = 3.0) -> tuple[int, bytes]:
    with urllib.request.urlopen(url, timeout=timeout) as r:  # loopback only
        return r.status, r.read()


def wait_state(base: str, launcher: subprocess.Popen, deadline_s: float, need_drones: bool = True) -> dict:
    end = time.monotonic() + deadline_s
    last = ""
    while time.monotonic() < end:
        if launcher.poll() is not None:
            raise RuntimeError(f"launcher exited early with code {launcher.returncode}")
        try:
            code, body = get(base + "/api/state")
            st = json.loads(body)
            if code == 200 and (st.get("drones") or not need_drones):
                return st
            last = f"HTTP {code}, {len(st.get('drones') or [])} drones"
        except Exception as e:  # noqa: BLE001 - not up yet
            last = repr(e)
        time.sleep(1.0)
    raise RuntimeError(f"/api/state not ready after {deadline_s:.0f} s ({last})")


def playwright_check(base: str, shots: Path) -> None:
    from playwright.sync_api import sync_playwright
    errors: list[str] = []
    with sync_playwright() as p:
        b = p.chromium.launch()
        page = b.new_page(viewport={"width": 1440, "height": 900})
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(base + "/", wait_until="domcontentloaded")
        # locator waits avoid wait_for_function's eval, which the GCS CSP blocks
        page.locator(".dcard").first.wait_for(state="attached", timeout=30000)
        page.wait_for_timeout(1500)
        shots.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(shots / f"gcs-{sys.platform}.png"))
        b.close()
    if errors:
        raise RuntimeError("page errors: " + "; ".join(errors[:5]))
    print("playwright: GCS loaded, drone cards rendered, no page errors")


def hold_without_restarts(base: str, launcher: subprocess.Popen, log_path: Path, duration_s: float) -> None:
    """Keep a no-hardware stack up for ``duration_s``; raise if any module exited, was restarted or went silent."""
    end = time.monotonic() + duration_s
    health: list = []
    while time.monotonic() < end:
        if launcher.poll() is not None:
            raise RuntimeError(f"launcher exited with code {launcher.returncode} during the hold")
        time.sleep(1.0)
    _code, body = get(base + "/api/state")
    health = json.loads(body).get("health") or []
    text = log_path.read_text(errors="replace")
    bad = [ln for ln in text.splitlines() if re.search(r"restarted |failed again|gave up|keeps failing", ln)]
    if bad:
        raise RuntimeError("Vishnu restarted modules:\n  " + "\n  ".join(bad[:20]))
    if not health:
        raise RuntimeError("no sys.health in /api/state")
    dead = [h["proc"] for h in health if not h.get("alive") or h.get("restarts")]
    if dead:
        raise RuntimeError(f"modules down or restarted: {dead} ({health})")
    print(f"no-hardware hold {duration_s:.0f} s: {len(health)} modules alive, 0 restarts", flush=True)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port-base", type=int, default=17750)
    ap.add_argument("--web-port", type=int, default=18780)
    ap.add_argument("--fleet", default=None, help="default 3p2 (sim) or 5p3 (--no-hardware)")
    ap.add_argument("--timeout", type=float, default=120.0)
    ap.add_argument("--playwright", action="store_true", help="also load the GCS in headless Chromium")
    ap.add_argument("--shots", default="smoke-shots")
    ap.add_argument("--no-hardware", action="store_true",
                    help="launch the hardware preset without --sim (no radios / capture cards) and assert 0 restarts")
    ap.add_argument("--duration", type=float, default=20.0, help="--no-hardware hold time, s")
    a = ap.parse_args()
    fleet = a.fleet or ("config/presets/5p3.yaml" if a.no_hardware else "config/presets/3p2.yaml")

    data = Path(tempfile.mkdtemp(prefix="sjv-smoke-"))
    env = dict(os.environ, SANJEEVANI_DATA=str(data), SANJEEVANI_PORT_BASE=str(a.port_base), PYTHONUNBUFFERED="1")
    env.pop("SANJEEVANI_MAVLINK", None)
    log_path = data / "launcher.log"
    base = f"http://127.0.0.1:{a.web_port}"
    mode = [] if a.no_hardware else ["--sim"]
    print(f"starting {'no-hardware' if a.no_hardware else '--sim'} stack ({fleet}): port base {a.port_base}, "
          f"web {a.web_port}, data {data}", flush=True)
    with open(log_path, "wb") as log:
        launcher = subprocess.Popen([sys.executable, "-m", "sanjeevani", "--fleet", fleet, *mode,
                                     "--web-port", str(a.web_port)], cwd=ROOT, env=env, stdout=log,
                                    stderr=subprocess.STDOUT, **proc.popen_flags())
    ok = False
    tree: set[int] = {launcher.pid}
    try:
        st = wait_state(base, launcher, a.timeout, need_drones=not a.no_hardware)
        tree |= set(proc.descendants(launcher.pid))
        print(f"/api/state: phase={st.get('mission', {}).get('phase')} drones={len(st.get('drones') or [])}",
              flush=True)
        if a.no_hardware:
            hold_without_restarts(base, launcher, log_path, a.duration)
        code, html = get(base + "/")
        assert code == 200 and b"<html" in html.lower(), f"GET / -> {code}"
        for path in ("/static/sanjaya.js", "/static/sanjaya.css", "/static/sanjaya3d.js"):
            code, _ = get(base + path)
            assert code == 200, f"GET {path} -> {code}"
        code, _ = get(base + "/tiles/sat/14/0/0")
        assert code in (200, 204), f"tile -> {code}"
        print(f"GET / ok ({len(html)} bytes); tile route ok ({code})", flush=True)
        if a.playwright:
            playwright_check(base, ROOT / a.shots)
        tree |= set(proc.descendants(launcher.pid))
        ok = True
    except Exception as e:  # noqa: BLE001
        print(f"FAIL: {e}", flush=True)
    finally:
        print(f"stack processes before stop: {sorted(tree)}", flush=True)
        rc = subprocess.run([sys.executable, "-m", "sanjeevani", "stop", "--port-base", str(a.port_base),
                             "--web-port", str(a.web_port)], cwd=ROOT, env=env, timeout=120).returncode
        try:
            launcher.wait(timeout=20)
        except subprocess.TimeoutExpired:
            print("FAIL: launcher still running after stop", flush=True)
            proc.kill_tree(launcher.pid)
            ok = False
        if rc != 0:
            print(f"FAIL: sanjeevani stop exited {rc}", flush=True)
            ok = False
        time.sleep(1.0)
        left = [p for p in tree if proc.alive(p)]
        if left:
            print(f"FAIL: processes left after stop: {left} {proc.cmdlines(left)}", flush=True)
            ok = False
        if os.environ.get("CI"):
            stray = {p: c for p, c in proc.cmdlines().items() if proc.is_stack_process(c) and p != os.getpid()}
            if stray:
                print(f"FAIL: stray sanjeevani processes: {stray}", flush=True)
                ok = False
        busy = proc.busy_ports(proc.stack_ports(a.port_base, a.web_port))
        if busy:
            print(f"FAIL: ports still held after stop: {busy}", flush=True)
            ok = False
        if not ok:
            print("---- launcher log (tail) ----")
            print(log_path.read_text(errors="replace")[-6000:])
            for f in sorted(data.rglob("*.log")):
                if f != log_path:
                    print(f"---- {f.name} (tail) ----")
                    print(f.read_text(errors="replace")[-3000:])
        elif a.no_hardware:
            for f in sorted(data.rglob("*.log")):
                print(f"---- {f.name} (head) ----")
                print(f.read_text(errors="replace")[:1500])
    print("SMOKE OK" if ok else "SMOKE FAILED", flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
