"""Compare the live Vishwakarma planners on one field: swarm_lab sweep (default) vs parallel lanes.

    python scripts/compare_planners.py field.kml [--drones 2] [--keepout 8] [--out plot.png]
"""
from __future__ import annotations

import argparse
import math
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "swarm_lab"))
os.environ.setdefault("MPLBACKEND", "Agg")

from sanjeevani.common import geo  # noqa: E402
from sanjeevani.vishwakarma.__main__ import plan_lawnmower, plan_sweep  # noqa: E402

SPEED_M_S, CLIMB_M_S = 7.0, 3.0


def stats(missions):
    rows = []
    for m in missions:
        wps = [i for i in m["items"] if i["cmd"] == 16]
        alts = [w["alt_m"] for w in wps]
        t = m["length_m"] / SPEED_M_S + max(alts) / CLIMB_M_S
        rows.append((m["sysid"], min(alts), max(alts), m["swath_m"], m["length_m"], t))
    return rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("kml")
    ap.add_argument("--drones", type=int, default=2)
    ap.add_argument("--keepout", type=float, default=8.0)
    ap.add_argument("--out", default=str(ROOT / "docs/architecture/png/planner-before-after.png"))
    a = ap.parse_args()
    from ardupilot_export import read_kml
    _, ring = read_kml(a.kml, None)
    boundary = [[lat, lon] for lon, lat in ring]
    sids = list(range(1, a.drones + 1))
    plans = {"before: lawnmower lanes": plan_lawnmower(boundary, sids, a.keepout),
             "after: swarm_lab sweep": plan_sweep(boundary, sids, a.keepout)}

    import matplotlib.pyplot as plt
    lat0, lon0 = boundary[0]
    bx, by = zip(*(geo.to_en(p[0], p[1], lat0, lon0) for p in boundary + boundary[:1]))
    fig, axes = plt.subplots(1, 2, figsize=(13, 6.5))
    for ax, (title, ms) in zip(axes, plans.items()):
        ax.plot(bx, by, "k-", lw=1.5)
        rows = stats(ms)
        for m, c in zip(ms, ("tab:blue", "tab:orange", "tab:green", "tab:red")):
            e, n = zip(*(geo.to_en(i["lat"], i["lon"], lat0, lon0) for i in m["items"] if i["cmd"] == 16))
            ax.plot(e, n, "-o", ms=2.5, color=c, label=f"drone {m['sysid']}")
            ax.plot(e[0], n[0], "^", color=c, ms=9)
        total = sum(r[4] for r in rows)
        scan = max(r[5] for r in rows)
        alt = "/".join(f"{r[1]:g}-{r[2]:g}" if r[1] != r[2] else f"{r[1]:g}" for r in rows)
        sw = "/".join(f"{r[3]:g}" for r in rows)
        ax.set_title(f"{title} ({ms[0]['planner']})\nalt {alt} m · swath {sw} m · path {total:.0f} m · scan ≈ {scan / 60:.1f} min",
                     fontsize=10)
        ax.set_aspect("equal")
        ax.set_xlabel("east (m)")
        ax.set_ylabel("north (m)")
        ax.legend(loc="lower right", fontsize=8)
        print(title, ms[0]["planner"])
        for r in rows:
            print(f"  sysid {r[0]}: alt {r[1]:g}-{r[2]:g} m, swath {r[3]:g} m, path {r[4]:.0f} m, scan {r[5]:.0f} s")
        print(f"  total path {total:.0f} m, scan (longest drone) {scan:.0f} s")
    fig.suptitle(f"{Path(a.kml).name}: {a.drones} scouts, {a.keepout:g} m keep-out, 147° camera, "
                 f"{SPEED_M_S:g} m/s", fontsize=11)
    fig.tight_layout()
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(a.out, dpi=110)
    print("saved", a.out)


if __name__ == "__main__":
    main()
