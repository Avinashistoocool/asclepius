"""Build the local wheelhouse while online, so the GCS laptop installs with no internet.

    python scripts/build_wheelhouse.py            # runtime deps -> wheelhouse/
    python scripts/build_wheelhouse.py --ml       # + ultralytics/torch for live Garuda
    python scripts/build_wheelhouse.py --check    # offline: verify everything installs from wheelhouse/
    python scripts/build_wheelhouse.py --target macos-arm64 --python 3.12   # for another laptop's OS/CPU

Wheels are per OS, CPU and Python version: build the wheelhouse on (or --target) the GCS laptop's platform.
Targets: windows (win_amd64), macos-arm64 (Apple silicon), macos-x86 (Intel Mac), linux (manylinux x86_64).

Then, on the GCS laptop (offline):
    pip install --no-index --find-links wheelhouse -r requirements.txt
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGETS = {
    "windows": ["win_amd64"],
    "macos-arm64": ["macosx_14_0_arm64", "macosx_12_0_arm64", "macosx_11_0_arm64"],
    "macos-x86": ["macosx_13_0_x86_64", "macosx_11_0_x86_64", "macosx_10_9_x86_64"],
    "linux": ["manylinux_2_28_x86_64", "manylinux2014_x86_64", "manylinux_2_17_x86_64"],
}


def pip(*args: str) -> int:
    cmd = [sys.executable, "-m", "pip", *args]
    print("+", " ".join(cmd), flush=True)
    return subprocess.call(cmd, cwd=ROOT)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dest", default="wheelhouse")
    ap.add_argument("--ml", action="store_true", help="also fetch requirements-ml.txt")
    ap.add_argument("--check", action="store_true", help="dry-run install with --no-index from the wheelhouse")
    ap.add_argument("--target", choices=sorted(TARGETS), help="download wheels for this OS/CPU instead of this one")
    ap.add_argument("--python", default="", help="with --target: Python version of the GCS laptop, e.g. 3.12")
    a = ap.parse_args()
    cross: list[str] = []
    if a.target:
        for tag in TARGETS[a.target]:
            cross += ["--platform", tag]
        cross += ["--python-version", a.python or f"{sys.version_info.major}.{sys.version_info.minor}"]
    reqs = ["-r", "requirements.txt"] + (["-r", "requirements-ml.txt"] if a.ml else [])
    if a.check:
        return pip("install", "--dry-run", "--no-index", "--find-links", a.dest, *reqs)
    Path(ROOT / a.dest).mkdir(exist_ok=True)
    rc = pip("download", "--dest", a.dest, "--only-binary=:all:", *cross, *reqs)
    if rc == 0:
        rc = pip("download", "--dest", a.dest, "--only-binary=:all:", *cross, "pip", "setuptools", "wheel")
    if rc == 0:
        print(f"wheelhouse ready: {ROOT / a.dest}")
    return rc


if __name__ == "__main__":
    sys.exit(main())
