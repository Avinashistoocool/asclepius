# 03 — SANJEEVANI data model

Owned by Brahma (single writer); defined in `sanjeevani/common/models.py`. Fleet config is loaded from YAML.

```mermaid
classDiagram
  class FleetConfig {
    preset: str
    mission: MissionCfg
    radios: list
    band_mhz: int
    drones: list~DroneCfg~
    validate()
  }
  class DroneCfg {
    name: str
    sysid: int
    radio: str
    role: scout|deliverer|hunter-dropper
    kits: int
    bays: list
    video: VideoCfg
  }
  class VideoCfg {
    type: walksnail-hd|analog|none
    channel: int
    capture: str
    delay_ms: float
  }
  class Drone {
    sysid: int
    state: DroneState
    pose: Pose
    kits_left: int
    battery_pct: float
    link_ok: bool
    video_ok: bool
    sector_id: int
  }
  class Detection {
    det_id: int
    sysid: int
    t_frame: float
    bbox: tuple
    conf: float
    pose_src: MAVLINK|OSD
    lat: float
    lon: float
    sigma_m: float
  }
  class Survivor {
    sid: int
    lat: float
    lon: float
    sigma_m: float
    n_hits: int
    status: CANDIDATE|CONFIRMED|ASSIGNED|DELIVERED
  }
  class Task {
    tid: int
    sid: int
    sysid: int
    bay: int
    kind: DROP_OWN|DELIVER
    state: PENDING|ACTIVE|ALIGNING|RELEASED|DONE|FAILED
    cost: float
  }
  class DelayChain {
    sysid: int
    vrx: str
    capture: str
    delay_ms: float
    drift_ms: float
    source: LED|OSD
  }
  FleetConfig "1" *-- "N" DroneCfg
  DroneCfg "1" *-- "1" VideoCfg
  DroneCfg "1" --> "1" Drone : instantiates
  Drone "1" --> "0..1" DelayChain : Kala
  Drone "1" --> "*" Detection : sees
  Detection "*" --> "1" Survivor : fused into
  Survivor "1" --> "0..1" Task : assigned
  Task "*" --> "1" Drone : executed by
```

Rendered: [SVG](svg/03-data-model.svg) · [PNG](png/03-data-model.png)
