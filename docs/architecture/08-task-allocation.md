# 08 · Survivor fusion and delivery task allocation

**Design-review row 4:** Multi-Drone Collaboration & Task Allocation (30) · **Flight:** multi-drone (50)

```mermaid
flowchart TB
  D["DETECTION msgs<br/>from all drones"] --> C["Cluster in 3 m<br/>(Survivor DB)"]
  C --> N{"New<br/>cluster?"}
  N -->|yes| CAND["CANDIDATE<br/>shown grey"]
  N -->|no| UPD["Update fused<br/>position + score"]
  CAND --> CONF{"≥ 3 frames and<br/>score ≥ 0.6?"}
  UPD --> CONF
  CONF -->|yes| TAG["CONFIRMED<br/>geotag on map"]
  TAG --> Q["Task queue"]
  Q --> COST["Insertion cost per drone<br/>detour s + search delay s"]
  COST --> PICK["Assign min-cost drone<br/>with a free kit"]
  PICK --> ACK{"Drone<br/>ACK ≤ 2 s?"}
  ACK -->|yes| EXEC["ASSIGNED → in flight"]
  ACK -->|no| COST
  EXEC --> DONE["DELIVERED<br/>(bay sensor)"]
```

- **One survivor, one kit:** clusters merge detections from any drone; a survivor seen by two
  drones is still a single task. Confirmation needs several frames, which kills one-frame false positives.
- **Insertion cost:** for each drone with a free kit, the extra seconds if the drop is inserted at
  its next lane end, plus a weighted delay to its remaining search. Drones that have finished
  searching usually win. This extends the CONTINUOUS policy of `TargetManager` to a homogeneous
  fleet with capacity 2 (no return to the GCS between kits).
- **Re-assignment:** if the assigned drone fails, RTLs or misses its ACK, the task returns to the
  queue. Twelve kits for ten survivors leaves two spare.
- **Unconfirmed candidates** at search end get a low-altitude re-look by the nearest free drone.
- Every step is automatic; the operator never tags or assigns.

Rendered: [SVG](svg/08-task-allocation.svg) · [PNG](png/08-task-allocation.png)
