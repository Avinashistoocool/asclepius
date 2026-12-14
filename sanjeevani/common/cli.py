"""Common command line for every SANJEEVANI process (Vishnu root passes the same flags to each child)."""
from __future__ import annotations

import argparse
import logging
import os
import time
from pathlib import Path

from . import contract as C
from . import netguard


def parser(name: str) -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog=f"python -m sanjeevani.{name}")
    ap.add_argument("--fleet", required=True, help="fleet YAML (config/presets/5p3.yaml or 3p2.yaml)")
    ap.add_argument("--sim", action="store_true", help="simulated drones and video (no radios, no capture cards)")
    ap.add_argument("--sitl", action="store_true",
                    help="ArduPilot SITL: Narada uses real MAVLink (SANJEEVANI_MAVLINK), video and detector stay simulated")
    ap.add_argument("--run-dir", default=os.environ.get("SANJEEVANI_RUN_DIR"),
                    help="journal, database and logs for this run (default: a new data/runs/<time> per launch; "
                         "a module started on its own uses the latest run)")
    ap.add_argument("--resume", action="store_true",
                    help="continue the latest run (or --run-dir) and replay its journal instead of starting fresh")
    ap.add_argument("--accept-no-video", action="store_true",
                    help="allow drones with video.type none (Rule 8.14 compliance warning)")
    ap.add_argument("--web-port", type=int, default=C.SANJAYA_HTTP[1])
    ap.add_argument("--tiles", default="data/tiles", help="offline map tiles: XYZ folder or .mbtiles file")
    return ap


def runs_root() -> Path:
    return Path(os.environ.get("SANJEEVANI_DATA", "data")) / "runs"


def latest_run() -> Path | None:
    """The run directory the last launch used (``data/runs/LATEST``), if it still exists."""
    try:
        p = Path((runs_root() / "LATEST").read_text(encoding="utf-8").strip())
    except OSError:
        return None
    return p if p.is_dir() else None


def new_run_dir() -> Path:
    root = runs_root()
    stamp = time.strftime("%Y%m%d-%H%M%S")
    path, n = root / stamp, 1
    while path.exists():
        n += 1
        path = root / f"{stamp}-{n}"
    return path


def mark_latest(run_dir: Path) -> None:
    root = runs_root()
    root.mkdir(parents=True, exist_ok=True)
    (root / "LATEST").write_text(str(run_dir) + "\n", encoding="utf-8")


def launch_run_dir(run_dir: str | None, resume: bool) -> Path:
    """Run directory for a Vishnu launch: fresh unless ``resume``. Raises SystemExit with a clear message."""
    if run_dir:
        path = Path(run_dir)
        if not resume and (path / "journal.jsonl").exists():
            raise SystemExit(f"{path} already holds a mission (journal.jsonl). Pass --resume to continue it, "
                             "or drop --run-dir for a fresh run.")
        return path
    if resume:
        path = latest_run()
        if path is None:
            raise SystemExit(f"--resume: no previous run under {runs_root()}")
        return path
    return new_run_dir()


def parse(name: str, argv: list[str] | None = None, ap: argparse.ArgumentParser | None = None) -> argparse.Namespace:
    args = (ap or parser(name)).parse_args(argv)
    if getattr(args, "sitl", False):
        args.sim = True   # everything but Narada's link (narada checks args.sitl first)
    netguard.install()
    if name == "vishnu":
        args.run_dir = str(launch_run_dir(args.run_dir, args.resume))
    elif not args.run_dir:
        args.run_dir = str(latest_run() or Path("data/run"))  # a module started on its own joins the latest run
    Path(args.run_dir).mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format=f"%(asctime)s {name:<11} %(levelname)s %(message)s")
    return args


def child_argv(args: argparse.Namespace) -> list[str]:
    """Flags Vishnu root forwards to every child."""
    out = ["--fleet", str(args.fleet), "--run-dir", str(args.run_dir), "--web-port", str(args.web_port),
           "--tiles", str(args.tiles)]
    if getattr(args, "sitl", False):
        out.append("--sitl")
    elif args.sim:
        out.append("--sim")
    if args.accept_no_video:
        out.append("--accept-no-video")
    return out
