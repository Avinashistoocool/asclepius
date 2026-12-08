# 04 · Software stack (all on the GCS)

**Design-review rows 2, 7:** architecture, autonomous execution · reuses the existing repo modules

The drones run **stock ArduCopter only**. All mission software runs on the GCS laptop as
single-purpose Python processes connected by local queues.

```mermaid
flowchart TB
  subgraph GCS["GCS laptop (offline, RTX-class GPU)"]
    CAPW["Capture workers × 8<br/>one per USB card"]
    DET["Detector<br/>YOLOv8n, batched on GPU"]
    GEO["Geotagger<br/>frame time ↔ telemetry"]
    SDB["Survivor DB<br/>fuse, dedupe, confirm"]
    PLAN["Planner + exporter<br/>(swarm_lab, ardupilot_export)"]
    FM["FleetManager<br/>sectors, lanes"]
    TA["TaskAllocator<br/>(TargetManager)"]
    DEL["Delivery controller<br/>GUIDED legs, alignment, release"]
    SAFE["Safety Supervisor<br/>timers, deconfliction"]
    RT["MAVLink router<br/>+ telemetry buffer"]
    UI["Mission Control UI<br/>(swarm_lab/dashboard)"]
  end

  subgraph DRONE["Each drone × 8"]
    AP["ArduCopter<br/>AUTO / GUIDED, fence, RTL"]
  end

  CAPW --> DET --> GEO --> SDB --> TA
  RT -->|pose history| GEO
  PLAN --> FM --> TA
  TA --> DEL --> RT
  CAPW -->|frames| DEL
  SAFE --> RT
  RT <-->|MAVLink radio| AP
  SDB --> UI
  CAPW -->|8 tiles| UI
```

| Component | Starts from | New work |
|---|---|---|
| Capture workers | new (OpenCV / UVC) | One process per card, pinned by USB path; stamps each frame with capture time |
| Detector | `NIDAR_YOLO.py` (YOLO-World `person`) | Closed-set YOLOv8n fine-tuned on aerial people, batched across 8 feeds; YOLO-World kept for labelling |
| Geotagger | new | Interpolate buffered pose at (capture time − calibrated video delay); pixel ray → ground |
| Planner + exporter | `swarm_lab/` planners, `ardupilot_export.py` (fence, `RTL_ALT` stagger, upload with read-back) | Sector split by makespan including pad transit |
| FleetManager | `Fleet_manager.py` `FleetManager`, `CameraParams` | Walksnail camera model; live re-split on drone loss |
| TaskAllocator | `Fleet_manager.py` `TargetManager` | Two roles (scouts × 1 kit, deliverers 2 / 1 / 2), finder drops first, min-cost assignment |
| Delivery controller | new (replaces the v0.2 onboard agent) | GUIDED leg, video-aligned hover, `DO_SET_SERVO` release, resume AUTO |
| Safety Supervisor | `swarm_lab/dashboard.py` alerts | Mission clock, recall, deconfliction, landing order |
| Mission Control UI | `swarm_lab/dashboard.py` | 8-tile video wall, survivor table, control lock |

- **ArduCopter owns flight safety.** If the laptop or the radio dies, each FC keeps its uploaded
  mission, fence and failsafes, and RTLs.
- **The GCS owns coordination.** Every task goes out as a MAVLink mission item or GUIDED
  command and is only counted once the FC acknowledges it.
- **No ROS** (decision D12): there is no onboard computer to host it, and MAVLink is the native
  protocol of the drones.
- **Offline everything:** model weights, map tiles and Python wheels live on the laptop.

Rendered: [SVG](svg/04-software-stack.svg) · [PNG](png/04-software-stack.png)
