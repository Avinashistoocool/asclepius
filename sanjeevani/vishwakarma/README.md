# Vishwakarma

**Planner.**

Boundary to per-drone ArduPilot missions; wraps `swarm_lab/`.

| Inputs | Outputs |
|---|---|
| boundary file, fleet config | `plan.missions` |

- **Default:** the `swarm_lab/sweep.py` level-set sweep. The harmonic, MAT and geodesic fields are planned with the 147° × 62.22° camera; the one with full coverage at 30–33 m and the
  shortest longest-drone path wins. The lawnmower field is never auto-selected; force a method (lawnmower
  included) with `SANJEEVANI_SWEEP_METHOD=<name>`.
- **Fallback:** parallel 30 m lanes at 25 m (`plan_lawnmower`), with `SANJEEVANI_PLANNER=lawnmower`
  or automatically when the sweep raises.
- Each mission also carries `planner`, `swath_m` and `length_m`.
- `python scripts/compare_planners.py <field.kml>` plots both planners side by side.

Design: [SANJEEVANI.md](../../docs/software/SANJEEVANI.md).
