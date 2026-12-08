# 07 · Area division (boundary file → per-drone sectors)

**Design-review row 4:** Multi-Drone Collaboration & Task Allocation (30) · **Rule 8.15:** area allocation

Runs once, automatically, inside the 5-minute setup. The operator only picks the file.

```mermaid
flowchart LR
  F[/"Boundary file<br/>KML / .poly / .waypoints"/] --> P["Parse + validate<br/>(boundary.py)"]
  P --> G["Inner geofence<br/>boundary − 8 m"]
  P --> PAD["Pad position<br/>from RTK base"]
  G --> L["Lanes at 30 m swath<br/>(FleetManager)"]
  L --> S["Split into 6 sectors<br/>min makespan incl. transit"]
  PAD --> S
  S --> A["Altitude layers<br/>25 m + stagger"]
  A --> W["Per-drone mission<br/>(ardupilot_export)"]
  W --> U["Upload + read back<br/>mission, fence, params"]
  U --> OK{"All 6<br/>verified?"}
  OK -->|yes| RDY["UI: READY<br/>START enabled"]
  OK -->|no| RE["Re-split for<br/>healthy drones"]
  RE --> W
```

- **Makespan, not area:** sectors are balanced on *flight time* (lane length + transit from the
  pad + turn count), so the far sectors are smaller. This is the existing `DronePlan.total_distance`
  balancing in `Fleet_manager.py` with a transit term added.
- **Inner fence 8 m inside the boundary** (lanes stay ≥ 10 m inside): the FC fence trips before a
  real breach (−20 per breach). The rulebook fence is the organiser boundary itself.
- **Altitude layers:** each drone searches at 25 m plus a 2 m stagger and transits/RTLs on its
  own layer (`RTL_ALT` stagger already produced by the exporter), so paths that cross cannot collide.
- **Degraded start:** if one drone fails preflight, the plan is re-split over the rest before START
  (setup-time action, not an in-mission intervention).

Rendered: [SVG](svg/07-area-division.svg) · [PNG](png/07-area-division.png)
