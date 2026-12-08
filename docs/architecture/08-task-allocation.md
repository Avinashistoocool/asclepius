# 08 · Survivor fusion and delivery task allocation

**Design-review row 4:** Multi-Drone Collaboration & Task Allocation (30) · **Flight:** multi-drone (50)

```mermaid
flowchart TB
  D["DETECTION msgs<br/>from scouts"] --> C["Cluster in 3 m<br/>(Survivor DB)"]
  C --> CONF{"≥ 3 frames and<br/>score ≥ 0.6?"}
  CONF -->|no| CAND["CANDIDATE<br/>shown grey"]
  CONF -->|yes| TAG["CONFIRMED<br/>geotag on map"]
  TAG --> OWN{"Finder scout<br/>still has its kit?"}
  OWN -->|yes| SELF["Scout drops own kit<br/>(first find)"]
  OWN -->|no| Q["Delivery queue"]
  Q --> COST["Cost per drone with a free kit<br/>deliverers + idle scouts"]
  COST --> PICK["Assign min-cost drone"]
  PICK --> ACK{"ACK ≤ 2 s?"}
  ACK -->|no| COST
  ACK -->|yes| EXEC["ASSIGNED → in flight"]
  SELF --> DONE["DELIVERED<br/>(bay sensor)"]
  EXEC --> DONE
```

- **One survivor, one kit:** clusters merge detections from any scout, so a survivor seen by two
  scouts is still a single task. Confirmation needs several frames, which kills one-frame false
  positives.
- **First find goes to the finder:** the scout is already overhead with the survivor in view, so
  its own drop is the fastest possible delivery (no extra transit). This places up to 5 kits during
  the search itself.
- **Everything else goes to the cheapest drone with a free kit.**
  - The cost is flight time from the drone's current position, plus a penalty for interrupting
    a scout that is still searching.
  - So the deliverers (D1 2 kits, D2 1 kit, D3 2 kits) normally win. A scout that finished its
    sector without a find still has a kit and can win a nearby task.
  - This is the CONTINUOUS policy of `TargetManager` extended to two roles with capacities 1, 2, 1, 2.
- **Kit count is exact:** 5 + 5 = 10 kits for up to 10 survivors, so there is **no spare kit**.
  A failed drop or a lost drone means one survivor goes without a kit. The allocator therefore
  never sends a drone to an unconfirmed candidate.
- **Re-assignment:** if the assigned drone fails, RTLs or misses its ACK, the task returns to the
  queue. Unconfirmed candidates at search end get a low-altitude re-look by the nearest free scout.
- Every step is automatic; the operator never tags or assigns.

Rendered: [SVG](svg/08-task-allocation.svg) · [PNG](png/08-task-allocation.png)
