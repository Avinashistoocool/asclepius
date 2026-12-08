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

  subgraph DRONE["Each drone (scout or deliverer)"]
    AG["Drone Agent<br/>task executor"]
    PER["Perception<br/>search detector or<br/>alignment detector"]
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
| TaskAllocator | `Fleet_manager.py` `TargetManager` (CONTINUOUS / TWO_WAVE) | Two roles (5 scouts × 1 kit, deliverers 2 / 1 / 2), finder drops first, min-cost assignment, re-assignment |
| Perception | `NIDAR_YOLO.py` (YOLO-World `person`) | Scouts: closed-set aerial person model compiled for Hailo, pose-synced geotag. Deliverers: CPU detector on a crop for final alignment |
| Mission Control UI | `swarm_lab/dashboard.py` (Leaflet map, drone cards, RTL buttons) | Video wall, survivor table, intervention-proof control lock |
| Drone Agent | new | One agent for both roles (role set by `SYSID_THISMAV`): drop legs in GUIDED, visual alignment, bay control, task acks |

- **ArduCopter owns flight safety.** The agent only *requests* behaviour (mission items, GUIDED
  targets). If the companion dies, the FC keeps flying its uploaded mission and then RTLs.
- **The GCS owns coordination.** Drones never accept tasks from each other.
- **No ROS.** The companion runs a plain Python agent with pymavlink over the mesh; see decision D12 in ARCHITECTURE.md.
- **Offline everything:** model weights, map tiles (pre-cached satellite tiles for the venue) and
  Python wheels live on the laptop.

Rendered: [SVG](svg/04-software-stack.svg) · [PNG](png/04-software-stack.png)
