# 07 · Area division (boundary file → 5 search sectors)

**Design-review row 4:** Multi-Drone Collaboration & Task Allocation (30) · **Rule 8.15:** area allocation

This runs once, automatically, inside the 5-minute setup. The operator only picks the file.
- **Scouts:** the field is split into **5 search sectors**, one per scout.
- **Deliverers:** they get no sector. Each one gets a staging loiter point and altitude layer.

```mermaid
flowchart LR
  F[/"Boundary file<br/>KML / .poly / .waypoints"/] --> P["Parse + validate<br/>(boundary.py)"]
  P --> G["Inner geofence<br/>boundary − 8 m"]
  P --> PAD["Pad position<br/>from FC home"]
  G --> L["Lanes at 30 m swath<br/>(FleetManager)"]
  L --> S["Split into 5 sectors<br/>min makespan incl. transit"]
  PAD --> S
  G --> ST["Staging point<br/>field centroid"]
  S --> A["Altitude layers<br/>scouts 25 m + stagger<br/>deliverers 35–39 m"]
  ST --> A
  A --> W["Per-drone mission<br/>(ardupilot_export)"]
  W --> U["Upload + read back<br/>mission, fence, params"]
  U --> OK{"All 8<br/>verified?"}
  OK -->|yes| RDY["UI: READY<br/>START enabled"]
  OK -->|no| RE["Re-split for<br/>healthy scouts"]
  RE --> W
```

- **Makespan, not area:** sectors are balanced on *flight time*, so the far sectors are smaller.
  Flight time counts lane length, the transit from the pad and the number of turns. This is the
  existing `DronePlan.total_distance` balancing in `Fleet_manager.py` with a transit term added.
- **Inner fence 8 m inside the boundary:** lanes stay ≥ 10 m inside it. The FC fence trips before a
  real breach of the organiser boundary (−20 per breach), even with non-RTK GNSS error.
- **Swath:** the planned swath is 30 m at 25 m AGL, the centre of the Walksnail Avatar Ascent Lite's 147° view, so every survivor is seen in ≥ 3 frames.
- **Altitude layers:**
  - Scouts search at 25 m with a 2 m stagger.
  - Deliverers loiter and transit at 35 / 37 / 39 m and descend only over their target.
  - Each drone transits and RTLs on its own layer (`RTL_ALT` stagger already comes from the
    exporter), so crossing paths cannot collide.
- **Degraded start:** if a scout fails preflight, the field is re-split over 4 scouts before START.
  If a deliverer fails, its kits are lost, but scouts with unused kits can still take drops. Both
  are setup-time actions, not in-mission interventions.

Rendered: [SVG](svg/07-area-division.svg) · [PNG](png/07-area-division.png)
