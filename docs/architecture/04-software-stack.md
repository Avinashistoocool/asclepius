# 04 · Software stack: SANJEEVANI (all on the GCS)

**Design-review rows 2, 7:** architecture, autonomous execution · reuses the existing repo modules

The drones run **stock ArduCopter only**. All mission software is **SANJEEVANI**, a set of
single-purpose Python processes on the GCS laptop:
- They talk over a ZeroMQ bus, with shared memory for video frames.
- They are launched and kept alive by Vishnu.
- Full design: [../software/SANJEEVANI.md](../software/SANJEEVANI.md).

```mermaid
flowchart TB
  subgraph GCS["GCS laptop: SANJEEVANI (offline, RTX-class GPU)"]
    VR["Vishnu (root)<br/>launch · watchdog · auto-restart"]
    CFG[/"Fleet YAML<br/>5+3 · 3+2"/]
    BR["Brahma<br/>state store · phase machine · journal"]
    VK["Vishwakarma<br/>boundary → sectors → missions"]
    GA["Garuda<br/>grab thread per card · YOLO 1280"]
    KA["Kala<br/>delay table · pose interp · OSD OCR"]
    DH["Dhanvantari<br/>Hungarian assign · drop control"]
    VS["Vishnu (safety)<br/>fence · battery · RTL stagger · landing"]
    NA["Narada<br/>MAVLink router, 10 / 2 Hz"]
    SJ["Sanjaya<br/>operator UI"]
    SM["Smriti<br/>tlogs · journal · MP4 · replay"]
  end
  AP["ArduCopter × N<br/>AUTO / GUIDED, fence, failsafes"]

  CFG --> VR --> BR
  VK --> BR
  GA -->|detections| BR
  KA -->|pose at t_frame| GA
  NA -->|pose| KA
  BR --> DH --> NA
  VS --> NA
  BR --> SJ
  SJ -->|LOAD/START/RECALL/ABORT| VS
  NA <-->|MAVLink radio| AP
  BR --> SM
```

| Module | Meaning of the name | Starts from | Job |
|---|---|---|---|
| **Vishnu (root)** | the preserver | new | Launches every worker from the fleet YAML; restarts a dead worker within 1 s from Brahma's journal. The operator never restarts anything (C4). |
| **Brahma** | the creator, holder of order | new | Single writer of mission state: drones, survivors, tasks, phase. Validates the fleet YAML and the FC params (`FS_OPTIONS`, RC failsafe, fence inset) before START. |
| **Vishwakarma** | the divine architect | `swarm_lab/` planners, `ardupilot_export.py`, `sanjeevani/dhanvantari/fleet_manager.py` lanes | Sectors for every searching drone (scout / hunter-dropper), 8 m planner keep-out, staging point, `RTL_ALT` stagger, re-sweep of unseen sectors |
| **Garuda** | the eagle of keen sight | `sanjeevani/garuda/nidar_yolo.py`, `swarm_lab/nadir.py` | One capture process per `video.capture` with a latest-frame grab thread (C9); YOLO at 1280 px or 2×2 tiles (C8), OSD corner masked; ray-cast to ground |
| **Kala** | time itself | new | Per-chain delay table, LED calibration, `TIMESYNC`, pose interpolation, drift check; OSD OCR backup on Walksnail feeds (09b) |
| **Dhanvantari** | physician of the gods, bearer of amrita | `sanjeevani/dhanvantari/fleet_manager.py` `TargetManager` | Hungarian assignment re-run on every event (C5); drop sequence with nadir re-tag (C6), position targets (C2), 0.3 m / 3 m / 10 s geometry (C7) |
| **Vishnu (safety)** | the preserver | `swarm_lab/dashboard.py` alerts | Geofence and battery watch, video-loss policy (continue AUTO, C12), mission clock and recall, staggered RTL and sequenced landing (C11). Its commands outrank all others. |
| **Narada** | messenger between worlds | `swarm_lab/server.py` MAVLink reader | The only module touching radios; sets stream rates (C1); ACK and retry |
| **Sanjaya** | narrator of the battle | `swarm_lab/dashboard.py` | Map, one video tile per drone, survivor table, kits, health; only LOAD / START / RECALL / ABORT |
| **Smriti** | that which is remembered | tlog writer in `swarm_lab` | Event journal (Vishnu restarts from it), tlogs, detection crops, MP4 per camera, replay into the bus |

- **ArduCopter owns flight safety.** If the laptop or the radio dies, each FC keeps its uploaded
  mission, fence and failsafes. With `FS_OPTIONS` it continues AUTO and RTLs at the mission end.
- **SANJEEVANI owns coordination.** Every task goes out as a MAVLink mission item or GUIDED position
  target, and only counts once the FC acknowledges it.
- **No ROS** (decision D12): there is no onboard computer to host it. MAVLink is the drones' native
  protocol, and ZeroMQ gives the same node separation on one laptop.
- **Offline everything:** model weights, map tiles and Python wheels live on the laptop.

Rendered: [SVG](svg/04-software-stack.svg) · [PNG](png/04-software-stack.png)

**Sanjaya front ends.** Sanjaya has two front ends on the same bus contract (`sanjeevani/common/`: topics, messages,
and the LOAD / START / ABORT / RECALL command API):
- **Web:** stdlib `http.server` on `127.0.0.1`, serving the HTML/JS UI with vendored Leaflet and offline tiles.
- **Native desktop:** PySide6, in `sanjeevani/sanjaya/desktop/`. It reads video frames directly from Garuda's shared-memory ring.

Both are fully offline and expose the same four commands only.
