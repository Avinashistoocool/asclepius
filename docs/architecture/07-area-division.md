# 07 · Area division (boundary file → 5 search sectors)

**Design-review row 4:** Multi-Drone Collaboration & Task Allocation (30) · **Rule 8.15:** area allocation

This runs once, automatically, inside the 5-minute setup, in **Vishwakarma** (the SANJEEVANI planner) on the offline GCS laptop. The operator only presses LOAD and picks the file. The number of sectors comes from the fleet YAML: 5 in the 5+3 preset (scouts), 3 in the 3+2 preset (hunter-droppers).
- **Searching drones:** the field is split into one sector per scout (5+3: **5 sectors**).
- **Deliverers:** they get no sector. Each one gets a staging loiter point and altitude layer.

```mermaid
flowchart LR
  F[/"Boundary file<br/>KML / .poly / .waypoints"/] --> P["Parse + validate<br/>(Vishwakarma)"]
  P --> G["FC fence 3–4 m inset<br/>+ 8 m planner keep-out"]
  P --> PAD["Pad position<br/>from FC home"]
  G --> L["Lanes at 30 m swath<br/>(Vishwakarma)"]
  L --> S["Split into N sectors<br/>one per searching drone"]
  PAD --> S
  G --> ST["Staging point<br/>field centroid"]
  S --> A["Altitude layers<br/>scouts 25 m + stagger<br/>deliverers 35–39 m"]
  ST --> A
  A --> W["Per-drone mission<br/>(ardupilot_export)"]
  W --> U["Upload + read back<br/>mission, fence, params"]
  U --> OK{"All drones<br/>verified?"}
  OK -->|yes| RDY["UI: READY<br/>START enabled"]
  OK -->|no| RE["Re-split for<br/>healthy drones"]
  RE --> W
```

- **Makespan, not area:** sectors are balanced on *flight time*, so the far sectors are smaller.
  Flight time counts lane length, the transit from the pad and the number of turns. This is the
  existing `DronePlan.total_distance` balancing from `sanjeevani/dhanvantari/fleet_manager.py`, moved into Vishwakarma with a transit term added.
- **Two fence layers (C10):**
  - The **FC fence** sits 3–4 m inside the organiser boundary. It is the hard limit and trips before
    a real breach (−20 per breach).
  - The **planner keep-out** is 8 m inside the boundary. All lanes, staging and drop targets stay
    inside it, so normal flight with non-RTK GNSS error never touches the FC fence.
  - A survivor between the keep-out and the fence is still served. Drop targets are the one
    exception to the keep-out: they may sit up to 1 m inside the FC fence, with the 0.3 m aim offset
    pointing inward.
- **Swath:** the planned swath is 30 m at 25 m AGL, the centre of the Walksnail Avatar Ascent Lite's 147° view, so every survivor is seen in ≥ 3 frames.
- **Altitude layers:**
  - Scouts search at 25 m with a 2 m stagger.
  - Deliverers loiter and transit at 35 / 37 / 39 m and descend only over their target.
  - Each drone transits and RTLs on its own layer (`RTL_ALT` stagger already comes from the
    exporter), so crossing paths cannot collide.
- **Degraded start:** if a searching drone fails preflight, Vishwakarma re-splits the field over the healthy ones before START.
  If a deliverer fails, its kits are lost, but scouts with unused kits can still take drops. Both
  are setup-time actions, not in-mission interventions.

Rendered: [SVG](svg/07-area-division.svg) · [PNG](png/07-area-division.png)
