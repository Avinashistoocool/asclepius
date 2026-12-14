"""Common command line for every SANJEEVANI process (Vishnu root passes the same flags to each child)."""
from __future__ import annotations

import argparse
import logging
import os
from pathlib import Path

from . import contract as C
from . import netguard


def parser(name: str) -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog=f"python -m sanjeevani.{name}")
    ap.add_argument("--fleet", required=True, help="fleet YAML (config/presets/5p3.yaml or 3p2.yaml)")
    ap.add_argument("--sim", action="store_true", help="simulated drones and video (no radios, no capture cards)")
    ap.add_argument("--sitl", action="store_true",
                    help="ArduPilot SITL: Narada uses real MAVLink (SANJEEVANI_MAVLINK), video and detector stay simulated")
    ap.add_argument("--run-dir", default=os.environ.get("SANJEEVANI_RUN_DIR", "data/run"),
                    help="journal, database and logs for this run")
    ap.add_argument("--accept-no-video", action="store_true",
                    help="allow drones with video.type none (Rule 8.14 compliance warning)")
    ap.add_argument("--web-port", type=int, default=C.SANJAYA_HTTP[1])
    ap.add_argument("--tiles", default="data/tiles", help="offline map tiles: XYZ folder or .mbtiles file")
    return ap


def parse(name: str, argv: list[str] | None = None, ap: argparse.ArgumentParser | None = None) -> argparse.Namespace:
    args = (ap or parser(name)).parse_args(argv)
    if getattr(args, "sitl", False):
        args.sim = True   # everything but Narada's link (narada checks args.sitl first)
    netguard.install()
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
