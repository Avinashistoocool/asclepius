# 04 · Software and autonomy stack

**Design-review rows 2, 7:** architecture, autonomous execution · reuses the existing repo modules

```mermaid
flowchart TB
  subgraph GCS["GCS laptop"]
    UI["Mission Control UI<br/>(from swarm_lab/dashboard)"]
    PLAN["Planner + exporter<br/>(swarm_lab, ardupilot_export)"]
    FM["FleetManager<br/>sectors, lanes"]
    SDB["Survivor DB<br/>fuse, dedupe, confirm"]
    TA["TaskAllocator<br/>(TargetManager)"]
    SAFE["Safety Supervisor<br/>timers, deconfliction"]
    RT["MAVLink router"]
  end

  subgraph DRONE["Each R02"]
    AG["Drone Agent<br/>task executor"]
    PER["Perception<br/>detector on Hailo, geotag"]
    VID["Video encoder<br/>H.264"]
    AP["ArduCopter<br/>AUTO/GUIDED, fence, RTL"]
  end

  UI --> PLAN --> FM
  FM --> TA
  SDB --> TA
  SAFE --> RT
  TA --> RT
  RT <-->|mesh| AG
  PER -->|DETECTION| AG
  AG -->|DETECTION| RT
  RT --> SDB
  AG <-->|MAVLink| AP
  VID -->|RTP| UI
  SDB --> UI
```

| Component | Starts from | New work |
|---|---|---|
| Planner + exporter | `swarm_lab/` planners, `ardupilot_export.py` (fence, `RTL_ALT` stagger, upload with read-back) | Sector split by makespan including pad transit |
| FleetManager | `Fleet_manager.py` `FleetManager`, `CameraParams` | Per-drone sector ownership; live re-split on drone loss |
| TaskAllocator | `Fleet_manager.py` `TargetManager` (CONTINUOUS / TWO_WAVE) | Homogeneous fleet, capacity 2, insertion cost, re-assignment |
| Perception | `NIDAR_YOLO.py` (YOLO-World `person`) | Closed-set aerial person model compiled for Hailo; pose-synced geotag |
| Mission Control UI | `swarm_lab/dashboard.py` (Leaflet map, drone cards, RTL buttons) | Video wall, survivor table, intervention-proof control lock |
| Drone Agent | new | Drop legs in GUIDED, visual alignment, bay control, task acks |

- **ArduCopter owns flight safety.** The agent only *requests* behaviour (mission items, GUIDED
  targets). If the companion dies, the FC keeps flying its uploaded mission and then RTLs.
- **The GCS owns coordination.** Drones never accept tasks from each other.
- **Offline everything:** model weights, map tiles (pre-cached satellite tiles for the venue) and
  Python wheels live on the laptop.

Rendered: [SVG](svg/04-software-stack.svg) · [PNG](png/04-software-stack.png)
