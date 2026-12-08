"""Build the local wheelhouse while online, so the GCS laptop installs with no internet.

    python scripts/build_wheelhouse.py            # runtime deps -> wheelhouse/
    python scripts/build_wheelhouse.py --ml       # + ultralytics/torch for live Garuda
    python scripts/build_wheelhouse.py --check    # offline: verify everything installs from wheelhouse/

Then, on the GCS laptop (offline):
    pip install --no-index --find-links wheelhouse -r requirements.txt
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def pip(*args: str) -> int:
    cmd = [sys.executable, "-m", "pip", *args]
    print("+", " ".join(cmd), flush=True)
    return subprocess.call(cmd, cwd=ROOT)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dest", default="wheelhouse")
    ap.add_argument("--ml", action="store_true", help="also fetch requirements-ml.txt")
    ap.add_argument("--check", action="store_true", help="dry-run install with --no-index from the wheelhouse")
    a = ap.parse_args()
    reqs = ["-r", "requirements.txt"] + (["-r", "requirements-ml.txt"] if a.ml else [])
    if a.check:
        return pip("install", "--dry-run", "--no-index", "--find-links", a.dest, *reqs)
    Path(ROOT / a.dest).mkdir(exist_ok=True)
    rc = pip("download", "--dest", a.dest, "--only-binary=:all:", *reqs)
    if rc == 0:
        rc = pip("download", "--dest", a.dest, "pip", "setuptools", "wheel")
    if rc == 0:
        print(f"wheelhouse ready: {ROOT / a.dest}")
    return rc


if __name__ == "__main__":
    sys.exit(main())
