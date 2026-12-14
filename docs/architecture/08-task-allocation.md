# 08 · Survivor fusion and delivery task allocation (Dhanvantari)

**Design-review row 4:** Multi-Drone Collaboration & Task Allocation (30) · **Flight:** multi-drone (50)

```mermaid
flowchart TB
  D["Garuda geotags<br/>from every camera drone"] --> C["Brahma: cluster in 3 m<br/>one survivor record"]
  C --> CONF{"≥ 3 frames and<br/>score ≥ 0.6?"}
  CONF -->|no| CAND["CANDIDATE<br/>shown grey"]
  CONF -->|yes| TAG["CONFIRMED<br/>geotag on map"]
  TAG --> OWN{"Finder still has<br/>a kit?"}
  OWN -->|yes| SELF["Finder drops<br/>(first find)"]
  OWN -->|no| Q["Open task pool"]
  EV(["Event: new survivor, drop done,<br/>drone lost, battery low"]) --> HUN
  Q --> HUN["Dhanvantari: Hungarian<br/>drones-with-kits × open tasks"]
  HUN --> ACK{"FC COMMAND_ACK<br/>≤ 2 s?"}
  ACK -->|no| HUN
  ACK -->|yes| EXEC["ASSIGNED → GUIDED leg"]
  SELF --> DONE["DELIVERED<br/>(bay sensor)"]
  EXEC --> DONE
```

- **Everything is decided on the GCS.** Detections from all camera drones land in one Brahma
  survivor table, so a survivor seen by two drones is still a single task. Confirmation needs
  several frames, which removes one-frame false positives.
- **First find goes to the finder.**
  - The finder is already overhead with the survivor in view, so its own drop is the fastest
    delivery possible.
  - In 5+3 up to 5 kits are placed during the search itself.
  - In 3+2 each hunter-dropper can serve up to 2 of its finds.
- **Exact assignment, not greedy (C5).**
  - Dhanvantari solves a Hungarian assignment (`scipy.optimize.linear_sum_assignment`) over all
    drones with a free kit × all open tasks. A drone with 2 kits gets 2 columns.
  - Cost = flight time from the drone's current position, plus a penalty for pulling a searching
    drone off its sector, plus a battery-reserve penalty.
  - The solve is re-run on **every event**: new confirmation, delivery, drone lost or RTL, battery
    threshold. A not-yet-started task can therefore move to a better drone.
- **Assignment = a MAVLink command the FC acknowledged.** Narada switches the drone to GUIDED and
  sends the position target. If no `COMMAND_ACK` arrives within 2 s, the task returns to the pool.
- **Kit count is exact:** 10 kits for up to 10 survivors, with **no spare**. Dhanvantari never sends
  a drone to an unconfirmed candidate.
- **Recovery:**
  - If a drone fails, RTLs or loses telemetry, its tasks go back to the pool and the next solve picks
    them up.
  - Unconfirmed candidates at the end of the search get a low-altitude re-look by the nearest free
    camera drone.
- **Every step is automatic.** The operator never tags or assigns.

Rendered: [SVG](svg/08-task-allocation.svg) · [PNG](png/08-task-allocation.png)
