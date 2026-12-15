# SANJEEVANI — GCS software stack (v0.1, design)

> Status: design only, no implementation yet. Parent architecture: [../architecture/ARCHITECTURE.md](../architecture/ARCHITECTURE.md).
> Diagrams: [01 Modules](01-modules.md) · [02 Frame → drop](02-frame-to-drop.md) · [03 Data model](03-data-model.md)

## 1. Names

**SANJEEVANI** is the life-restoring herb Hanuman carried across India to revive Lakshmana. Team Asclepius builds
the swarm; SANJEEVANI is the ground software that finds survivors and carries a kit to each of them.
Every module has a Sanskrit / Hindu-mythology name chosen to match its job:

| Name | Meaning | Module role |
|---|---|---|
| **Brahma** | the creator who holds the order of the world | fleet core, mission orchestrator, single state store |
| **Garuda** | the divine eagle, known for its keen sight | video capture, YOLO detection, geotag |
| **Kala** | time itself | frame-to-pose time sync |
| **Dhanvantari** | physician of the gods, who rose from the churning ocean carrying the pot of amrita (a life-saving delivery) | task allocation, delivery/drop controller |
| **Sanjaya** | the narrator who described the Kurukshetra battle live to Dhritarashtra | operator UI |
| **Narada** | the wandering sage who carries messages between the worlds | MAVLink link layer |
| **Vishnu** | the preserver | supervisor: keeps processes alive (watchdog/auto-restart) and drones safe (failsafes) |
| **Smriti** | "that which is remembered" | logger and replay |
| **Vishwakarma** | the divine architect | planner (sectors, lanes, missions) |

SANJEEVANI runs on **one GCS laptop**, as Rule 8.13 requires a single GCS. The drones run stock ArduCopter with no onboard
compute (see D2 and D12 in ARCHITECTURE.md), so all autonomy runs GCS-side over MAVLink.

## 2. Modules

| Module | Responsibility | Inputs → Outputs | Process / thread | Lang |
|---|---|---|---|---|
| **Vishnu (root)** | Launches every worker from the config, watches heartbeats, and auto-restarts a dead worker from Brahma's journal. Never asks the operator. Hosts the ZMQ proxy. | config, `sys.hb` → spawn/restart, `sys.health` | main process (parent of all) | Python |
| **Brahma** | Fleet core / mission orchestrator / **state store**. Owns the mission phase machine and the one authoritative state (drones, survivors, tasks), and journals every change. | all `*.evt` topics → `state.*` snapshots, journal | 1 process, single-writer event loop | Python |
| **Narada** | MAVLink link layer. One reader thread per radio, routing by SYSID. Sets stream rates and sends commands with ACK/retry. The only module that touches serial. | radios ↔ `mav.rx.<id>`, `mav.cmd` | 1 process, 1 thread per radio | Python (pymavlink) |
| **Vishwakarma** | Planner. Boundary → sectors → harmonic / medial-axis / geodesic sweep paths (never lawnmower unless forced) → ArduPilot missions. Applies the 8 m planner keep-out and re-plans the sweep when a searcher is lost. | boundary file, fleet config → `plan.missions` | 1 process, on demand | Python (swarm_lab) |
| **Garuda** | Video capture + YOLO + geotag. A latest-frame grab thread per capture card feeds YOLO at 1280 px (or 2×2 tiles). Each detection is ray-cast to the ground using the pose from Kala. | capture devices, `kala.pose` → `garuda.det`, shm frames | 1 capture process per camera + 1 shared detector process (GPU) | Python (OpenCV, Ultralytics) |
| **Kala** | Frame-to-pose sync. Calibrates the delay per chain from an LED blink, interpolates the MAVLink pose ring buffer, and runs a drift check. OSD OCR is the backup ([09b](../architecture/09b-frame-sync.md)). | `mav.rx.*`, shm frames → `kala.pose`, `kala.delay` | 1 process; OCR in a thread pool | Python (NumPy; template OCR) |
| **Dhanvantari** | Task allocation + delivery/drop controller. Hungarian assignment with dynamic re-allocation. Drop sequence: fly-to → nadir re-tag → position-target align → release. | `state.*` → `dhanvantari.task`, `mav.cmd` | 1 process | Python (SciPy) |
| **Vishnu (safety)** | Safety supervisor. Watches the geofence, battery reserve and link/video-loss policy; runs the staggered RTL and the landing sequencer; executes operator abort/recall. | `mav.rx.*`, `state.*`, `ui.cmd` → `mav.cmd`, `vishnu.alert` | 1 process, highest command priority | Python |
| **Smriti** | Logger + replay. Writes tlogs, the event journal, detection crops and an MP4 per camera, and replays a run into the bus for tests. | all topics → disk; disk → bus | 1 process | Python |
| **Sanjaya** | Operator UI: map, per-drone cards, N video tiles, survivor table, kit status, progress and alerts. Exposes only LOAD / START / ABORT / RECALL. | `state.*`, frames, `vishnu.alert` → `ui.cmd` | 1 process (local web server + browser) | Python + HTML/JS (swarm_lab dashboard) |

Each module is a single-purpose OS process. This gives the modular-nodes property that D12 promises, without ROS.

### Mapping to existing code

| Module | Reuses |
|---|---|
| Vishwakarma | `swarm_lab/boundary.py`, `sweep.py`, `exact.py`, `medial_axis.py`, `ardupilot_export.py`; lane logic in `sanjeevani/dhanvantari/fleet_manager.py` (`FleetManager`, `Lane`, `CameraParams`) |
| Dhanvantari | `sanjeevani/dhanvantari/fleet_manager.py` `TargetManager`, `DeliveryDrone`, `DispatchPolicy` (greedy dispatch replaced by Hungarian) |
| Garuda | `sanjeevani/garuda/nidar_yolo.py`, `swarm_lab/nadir.py` (ground projection) |
| Narada, Sanjaya, Smriti | `swarm_lab/dashboard.py` / `server.py` (MAVLink reader, web UI, tlog writer) |

## 3. IPC

**Choice:** plain Python processes, with **ZeroMQ** for messages and **shared memory** for video frames.

| Channel | Transport | Why |
|---|---|---|
| Events and state (`mav.rx.*`, `garuda.det`, `state.*`, `dhanvantari.task`, `vishnu.alert`, `ui.cmd`) | ZeroMQ PUB/SUB through a tiny XPUB/XSUB proxy hosted in Vishnu (root), over `tcp://127.0.0.1` (`ipc://` on Linux) | Brokerless, ~50 µs on localhost, topic-prefix filtering, no daemons. Messages are msgpack dicts carrying `schema_version`. |
| Commands that need a reply (`mav.cmd` → ACK, Brahma snapshot request) | ZeroMQ ROUTER/DEALER | Explicit ACK and timeout semantics |
| Video frames (up to 8 × 1080p) | `multiprocessing.shared_memory` ring of 3 slots per camera, plus a ZMQ notify carrying (cam, slot, seq, t_capture) | A 6 MB frame at 8 × 30 fps must not be copied through sockets |

**Why not ROS 2** (see D12): there is no onboard computer and every node lives on one laptop, so DDS discovery buys
nothing. It would cost a large install, a fragile step inside the 5-min setup, and Windows/WSL friction. ZeroMQ gives the same
pub/sub decoupling with one `pip` dependency. If a ZMQ↔ROS 2 bridge is ever wanted, it can be added without touching any module.

**Single-writer rule:**
- Only Brahma mutates mission state. Every other module publishes *events* (`garuda.det`, `dhanvantari.task.done`, `vishnu.alert`). Brahma folds them into state and republishes `state.*` snapshots at 5 Hz and on change.
- Only Narada writes to radios.
- `mav.cmd` may come only from Vishnu (priority 0), Brahma's phase machine (1) or Dhanvantari (2). Vishnu always wins.

## 4. Fleet configuration (adjustable, not hard-coded)

All fleet facts come from one YAML file, selected with `python -m sanjeevani --fleet config/presets/5p3.yaml`.
No module assumes a drone count, role mix or kit count: N, the roles and the cameras are all data.

### Schema

| Key | Type | Notes |
|---|---|---|
| `preset` | str | Free label |
| `mission.max_survivors` / `fence_margin_m` / `keepout_m` | int / float / float | 10 / 3.5 / 8.0 |
| `gcs.radios[]` | `{id, port, usb_serial?, baud}` | One entry per telemetry radio: one radio per drone on a USB hub, each drone's `radio` names its own. `port` is a plain name (`COM5`, `/dev/cu.usbserial-A10K1234`), a per-OS map `{windows: COM5, darwin: /dev/cu.usbserial-A10K1234, linux: /dev/ttyUSB0}`, or `auto`. `usb_serial` (the FTDI/CP210x serial number from `python -m serial.tools.list_ports -v`) finds the radio on any OS and wins over `port` when it is plugged in. On macOS `/dev/tty.*` is rewritten to `/dev/cu.*`. |
| `gcs.gpu` | `cuda:0` / `cpu` | Garuda detector device |
| `video.band_mhz` | 5 / 10 / 20 | Walksnail Ascent bandwidth mode |
| `drones[]` | list, N ≥ 2 | One entry per airframe |
| `drones[].name` | str | Display name, e.g. `S1` |
| `drones[].sysid` | int 1–254 | Unique. Must match the FC's `SYSID_THISMAV` (checked at preflight). |
| `drones[].radio` | radio id | Which `gcs.radios` entry carries this drone |
| `drones[].role` | `scout` / `deliverer` / `hunter-dropper` | `scout`: searches and drops its own kit on its first find. `deliverer`: delivery only. `hunter-dropper`: searches and delivers all its kits. |
| `drones[].kits` | int 0–2 | Number of kits loaded |
| `drones[].bays[]` | `{servo, pwm_hold, pwm_release}` | One entry per kit |
| `drones[].video.type` | `walksnail-hd` / `analog` / `none` | `none` raises a Rule 8.14 warning (§4.3) |
| `drones[].video.channel` | int | Walksnail channel, or analog frequency in MHz |
| `drones[].video.capture` | device path or index, or a per-OS map | e.g. `video=USB Video #2` (Windows DirectShow name), an AVFoundation index such as `1` on macOS, `/dev/video2` on Linux or `file://rec.mp4`; `{windows: ..., darwin: ..., linux: ...}` picks one per OS |
| `drones[].video.delay_ms` | float, optional | Seed for Kala; overwritten by calibration |
| `drones[].search` | bool | Whether it gets a sweep sector from Vishwakarma (defaults to true for scout and hunter-dropper) |

Validation runs at load time (pydantic) and checks:
- SYSIDs are unique.
- Capture paths are unique.
- Total kits ≥ `max_survivors` (warning only).
- There is at least one searcher.
- Every Walksnail channel is valid for the chosen `band_mhz`.
- No more than 5 `walksnail-hd` entries (hardware on hand; warning only).

### 4.1 Preset 5+3 (current design, 10 kits)

```yaml
preset: "5+3"
mission: {max_survivors: 10, fence_margin_m: 3.5, keepout_m: 8.0}
gcs:
  gpu: cuda:0
  radios:   # one radio per drone on a USB hub. Placeholders: Windows COM from Device Manager, macOS `ls /dev/cu.*`;
            # or add usb_serial: <FTDI serial> (python -m serial.tools.list_ports -v) to find it on any OS
    - {id: r1, port: {windows: COM5, darwin: /dev/cu.usbserial-R1, linux: /dev/ttyUSB0}, baud: 57600}
    - {id: r2, port: {windows: COM6, darwin: /dev/cu.usbserial-R2, linux: /dev/ttyUSB1}, baud: 57600}
    - {id: r3, port: {windows: COM7, darwin: /dev/cu.usbserial-R3, linux: /dev/ttyUSB2}, baud: 57600}
    - {id: r4, port: {windows: COM8, darwin: /dev/cu.usbserial-R4, linux: /dev/ttyUSB3}, baud: 57600}
    - {id: r5, port: {windows: COM9, darwin: /dev/cu.usbserial-R5, linux: /dev/ttyUSB4}, baud: 57600}
    - {id: r6, port: {windows: COM10, darwin: /dev/cu.usbserial-R6, linux: /dev/ttyUSB5}, baud: 57600}
    - {id: r7, port: {windows: COM11, darwin: /dev/cu.usbserial-R7, linux: /dev/ttyUSB6}, baud: 57600}
    - {id: r8, port: {windows: COM12, darwin: /dev/cu.usbserial-R8, linux: /dev/ttyUSB7}, baud: 57600}
video: {band_mhz: 10}
bay1: &bay1 {servo: 9,  pwm_hold: 1100, pwm_release: 1900}
bay2: &bay2 {servo: 10, pwm_hold: 1100, pwm_release: 1900}
drones:
  # video.type: walksnail-hd | analog | none  (none raises a Rule 8.14 warning)
  - {name: S1, sysid: 1, radio: r1, role: scout, kits: 1, bays: [*bay1], video: {type: walksnail-hd, channel: 1, capture: {windows: "video=USB Video", darwin: 0, linux: /dev/video0}}}
  - {name: S2, sysid: 2, radio: r2, role: scout, kits: 1, bays: [*bay1], video: {type: walksnail-hd, channel: 2, capture: {windows: "video=USB Video #2", darwin: 1, linux: /dev/video2}}}
  - {name: S3, sysid: 3, radio: r3, role: scout, kits: 1, bays: [*bay1], video: {type: walksnail-hd, channel: 3, capture: {windows: "video=USB Video #3", darwin: 2, linux: /dev/video4}}}
  - {name: S4, sysid: 4, radio: r4, role: scout, kits: 1, bays: [*bay1], video: {type: walksnail-hd, channel: 4, capture: {windows: "video=USB Video #4", darwin: 3, linux: /dev/video6}}}
  - {name: S5, sysid: 5, radio: r5, role: scout, kits: 1, bays: [*bay1], video: {type: walksnail-hd, channel: 5, capture: {windows: "video=USB Video #5", darwin: 4, linux: /dev/video8}}}
  - {name: D1, sysid: 6, radio: r6, role: deliverer, kits: 2, bays: [*bay1, *bay2], video: {type: analog, channel: 5658, capture: {windows: "video=USB Video #6", darwin: 5, linux: /dev/video10}}}
  - {name: D2, sysid: 7, radio: r7, role: deliverer, kits: 1, bays: [*bay1],        video: {type: analog, channel: 5695, capture: {windows: "video=USB Video #7", darwin: 6, linux: /dev/video12}}}
  - {name: D3, sysid: 8, radio: r8, role: deliverer, kits: 2, bays: [*bay1, *bay2], video: {type: analog, channel: 5880, capture: {windows: "video=USB Video #8", darwin: 7, linux: /dev/video14}}}
```

The 5 Walksnail Ascent VTX+VRX pairs on hand go to the scouts. The deliverers are shown with analog cameras
on channels outside 5.725–5.829 GHz so that Rule 8.14 is met. `type: none` is also accepted (§4.3).

### 4.2 Preset 3+2 (fewer airframes, 10 kits)

```yaml
preset: "3+2"
mission: {max_survivors: 10, fence_margin_m: 3.5, keepout_m: 8.0}
gcs:
  gpu: cuda:0
  radios:   # one radio per drone on a USB hub. Placeholders: Windows COM from Device Manager, macOS `ls /dev/cu.*`;
            # or add usb_serial: <FTDI serial> (python -m serial.tools.list_ports -v) to find it on any OS
    - {id: r1, port: {windows: COM5, darwin: /dev/cu.usbserial-R1, linux: /dev/ttyUSB0}, baud: 57600}
    - {id: r2, port: {windows: COM6, darwin: /dev/cu.usbserial-R2, linux: /dev/ttyUSB1}, baud: 57600}
    - {id: r3, port: {windows: COM7, darwin: /dev/cu.usbserial-R3, linux: /dev/ttyUSB2}, baud: 57600}
    - {id: r4, port: {windows: COM8, darwin: /dev/cu.usbserial-R4, linux: /dev/ttyUSB3}, baud: 57600}
    - {id: r5, port: {windows: COM9, darwin: /dev/cu.usbserial-R5, linux: /dev/ttyUSB4}, baud: 57600}
video: {band_mhz: 10}
bay1: &bay1 {servo: 9,  pwm_hold: 1100, pwm_release: 1900}
bay2: &bay2 {servo: 10, pwm_hold: 1100, pwm_release: 1900}
drones:
  - {name: H1, sysid: 1, radio: r1, role: hunter-dropper, kits: 2, bays: [*bay1, *bay2], video: {type: walksnail-hd, channel: 1, capture: {windows: "video=USB Video", darwin: 0, linux: /dev/video0}}}
  - {name: H2, sysid: 2, radio: r2, role: hunter-dropper, kits: 2, bays: [*bay1, *bay2], video: {type: walksnail-hd, channel: 2, capture: {windows: "video=USB Video #2", darwin: 1, linux: /dev/video2}}}
  - {name: H3, sysid: 3, radio: r3, role: hunter-dropper, kits: 2, bays: [*bay1, *bay2], video: {type: walksnail-hd, channel: 3, capture: {windows: "video=USB Video #3", darwin: 2, linux: /dev/video4}}}
  - {name: D1, sysid: 4, radio: r4, role: deliverer,      kits: 2, bays: [*bay1, *bay2], video: {type: walksnail-hd, channel: 4, capture: {windows: "video=USB Video #4", darwin: 3, linux: /dev/video6}}}
  - {name: D2, sysid: 5, radio: r5, role: deliverer,      kits: 2, bays: [*bay1, *bay2], video: {type: walksnail-hd, channel: 5, capture: {windows: "video=USB Video #5", darwin: 4, linux: /dev/video8}}}
```

3+2 uses exactly the 5 Walksnail pairs, with no analog cameras. Before choosing it, re-check the 2-kit AUW against the
weight budget in ARCHITECTURE.md.

### 4.3 Video facts and the Rule 8.14 flag

- **Walksnail Ascent band:** 5.725–5.829 GHz (104 MHz), 3 nominal channels at 20 MHz. At **10 MHz** bandwidth,
  5 links *may* fit. **Bench test this:**
  1. Power 5 VTXs at 2 m spacing and connect all 5 VRXs to the laptop.
  2. Log frame drops and latency for 5 min.
  3. Repeat at flight distance.

  If the test fails, try 5 MHz mode (lower bitrate), or move 1–2 drones to analog.
- **One VRX per VTX → one USB capture card → laptop.** Garuda opens each `video.capture` path. Spread the cards
  across separate USB root ports or a powered hub (see [03 Comms](../architecture/03-comms-topology.md)).
- **`video.type: none` is allowed by design** (camera-less deliverer), but at load time:
  - Brahma raises a **Rule 8.14 COMPLIANCE WARNING**, because the rule asks for a "live camera feed from each drone".
  - Sanjaya shows a red badge.
  - Starting requires `--accept-no-video`.

  **Recommendation:** fit a ~15 g analog camera + 25 mW VTX on every drone without a Walksnail.

## 5. Consensus fixes (red/blue review): what SANJEEVANI enforces

These values **supersede** older numbers in the architecture docs: 8 m fence, 0.7 m aim tolerance, 4 m release,
velocity alignment, video loss → RTL, and 20–50 Hz telemetry.

| # | Fix | Where | Value |
|---|---|---|---|
| C1 | Telemetry rates | Narada `SET_MESSAGE_INTERVAL` | `GLOBAL_POSITION_INT` and `ATTITUDE` at **10 Hz**; `SYS_STATUS`, `BATTERY_STATUS`, `GPS_RAW_INT` and `MISSION_CURRENT` at **2 Hz** |
| C2 | Position-target alignment, not velocity | Dhanvantari | `SET_POSITION_TARGET_GLOBAL_INT` (position-only type mask) in GUIDED, re-sent at 2 Hz as the nadir re-tag refines the target |
| C3 | Failsafe params | Brahma preflight (refuses START if wrong) | `FS_OPTIONS` set to "continue in AUTO" on GCS failsafe; `FS_GCS_ENABLE` on; **RC failsafe enabled** (`FS_THR_ENABLE`) |
| C4 | Process supervisor | Vishnu (root) | Restarts a dead worker within 1 s, from Brahma's journal. **The operator never restarts anything**, because any action beyond load/start/abort/recall costs −50. |
| C5 | Exact assignment | Dhanvantari | Hungarian assignment (`scipy.optimize.linear_sum_assignment`) over free kit-bays × open survivors. Re-run on every new survivor, drop, drone loss or low battery. |
| C6 | Nadir re-tag | Garuda + Dhanvantari | During the drop hover, re-detect the survivor in the nadir frame and update the target (only if the drone has video) |
| C7 | Drop geometry | Dhanvantari | **0.3 m aim offset** (beside the person, never on them); **release at ~3 m AGL**; **10 s align timeout**, then release at the best position reached |
| C8 | Detector input | Garuda | YOLO at **1280 px**, or 2×2 tiles of 640 px |
| C9 | Latest-frame grab | Garuda | One grab thread per capture card overwrites a single slot, so the detector never processes a backlog |
| C10 | Geofence | Brahma preflight + Vishwakarma | FC `FENCE_*` polygon inset **3–4 m** (`fence_margin_m`); planner keeps waypoints **8 m** inside (`keepout_m`, planner only) |
| C11 | Return and landing | Vishnu | **Staggered RTL** (different `RTL_ALT` per drone, 3 m steps) + **sequenced landing** on the 12×12 ft pad, one at a time in battery order |
| C12 | Video loss | Vishnu | **Continue AUTO**, not RTL. Alert, mark the sector unseen for a Vishwakarma re-sweep, and let the drone finish. RTL only on the FC's own failsafes. |

## 6. Startup sequence

```
 0  python -m sanjeevani --fleet config/presets/5p3.yaml        (before the 5-min setup window)
 1  Vishnu (root): load + validate fleet YAML → start ZMQ proxy
 2  Vishnu (root): spawn Smriti (logging first), then Brahma (restores journal if present)
 3  Vishnu (root): spawn Narada → open radios → wait for HEARTBEAT from every SYSID (10 s each, else red in Sanjaya)
 4  Narada: set stream rates (C1); TIMESYNC with each FC
 5  Vishnu (root): spawn Garuda capture workers (one per video.capture) + detector; spawn Kala
 6  Kala: LED-blink delay calibration per chain (09b) → kala.delay
 7  Brahma preflight: params (C3, C10), SYSID match, GPS fix, battery, bays latched, live video (Rule 8.14)
 8  Vishnu (root): spawn Dhanvantari, Vishnu, Sanjaya → Sanjaya shows READY plus any warnings
 --- setup window (5 min) ---
 9  Operator LOAD boundary → Vishwakarma plans sectors/lanes/missions → Narada uploads and verifies (MISSION_ACK)
10  Operator START → Brahma: phase SEARCH → staggered ARM/TAKEOFF → AUTO
11  No operator input until Vishnu lands the last drone (ABORT / RECALL are the only other inputs)
```

**LOAD / START arguments.** Both accept `survivors_expected` (int ≥ 1, default 10) and `count_uncertain`
(bool, default false). Until the mission is ready, `/api/state` → `mission.not_ready` lists every preflight
reason (for example "no telemetry from sysid 2" or "battery 64% < 80%"); Sanjaya shows the list next to the
disabled START button. In `--sitl`/`--sim` runs the battery check only warns.

**Mission rules.**
- The search ends when `survivors_expected` survivors are CONFIRMED or the area is fully covered, whichever
  comes first. With `count_uncertain` the count is ignored and the whole area is always covered.
  `mission.progress.search_end_reason` says which happened.
- Searchers (scouts and hunter-droppers) never deliver while the search runs. Deliverers take the queue as
  survivors are confirmed. When every kit is used the search carries on, and every confirmed survivor is still
  logged for the report.
- Hunter-droppers (and scouts with kits) deliver only after the search has ended.
- After a drop, the drone climbs back to its altitude layer, then resumes its task (AUTO for a searcher,
  staging for a deliverer with kits left) or RTLs if it has no kits and no task.
- The sweep planner never auto-selects lawnmower lanes (see Vishwakarma).

## 7. Data model (summary; see [03](03-data-model.md))

| Entity | Key fields |
|---|---|
| **Drone** | `sysid`, `name`, `role`, `kits_left`, `video_type`, `state` (IDLE/SEARCH/TRANSIT/ALIGN/DROP/RTL/LANDED/LOST), `pose`, `battery_pct`, `link_ok`, `video_ok`, `sector_id` |
| **Detection** | `det_id`, `sysid`, `frame_seq`, `t_frame`, `bbox`, `conf`, `pose_src` (MAVLINK/OSD), `lat`, `lon`, `sigma_m` |
| **Survivor** | `sid`, `lat`, `lon`, `sigma_m`, `n_hits`, `first_seen`, `status` (CANDIDATE/CONFIRMED/ASSIGNED/DELIVERED), `delivered_by` |
| **Task** | `tid`, `sid`, `sysid`, `bay`, `kind` (DROP_OWN/DELIVER), `state` (PENDING/ACTIVE/ALIGNING/RELEASED/DONE/FAILED), `cost`, `t_assigned`, `t_release` |

- **Fusing detections:** detections merge into Survivors by gating, i.e. ≤ 3 m apart and either ≥ 2 hits or 1 hit with conf ≥ 0.8.
- **Assignment:** a Survivor can only be assigned once it is CONFIRMED.
- **Journal:** Brahma journals every change to an append-only `journal.jsonl`, with an fsync every 1 s.

## 8. Error handling

| Fault | Detected by | Automatic response |
|---|---|---|
| Worker crash | Vishnu (root) heartbeat miss > 1 s | Restart; reload from Brahma's snapshot; Sanjaya logs "recovered". No operator action. |
| Brahma crash | Vishnu (root) | Restart and replay `journal.jsonl`. Drones keep flying AUTO meanwhile (C3). |
| Serial / radio loss | Narada read timeout | Reopen the radio with backoff. The FC continues AUTO (`FS_OPTIONS`) and Vishnu marks the link stale. |
| Drone link lost > FS timeout | Vishnu | The FC failsafe acts. Dhanvantari re-allocates that drone's tasks and Vishwakarma re-assigns its lanes. |
| Video lost | Garuda (no frame > 2 s) | C12: continue AUTO, mark the sector unseen and re-sweep it |
| MAVLink pose gap at a detection | Kala | Use the OSD OCR pose (09b), tagged `pose_src=OSD` with a larger `sigma_m` |
| Delay drift > 40 ms | Kala drift check | Re-estimate the delay from OSD cross-correlation; alert if > 100 ms |
| Align timeout (10 s) | Dhanvantari | Release at the best position reached and log the miss distance |
| Servo command not ACKed | Narada | Retry 3× at 200 ms intervals. If still unacknowledged: task FAILED → re-allocate the kit. |
| Low battery | Vishnu (reserve per drone) | RTL that drone; Dhanvantari re-allocates its tasks |
| Geofence breach | FC fence (3–4 m) | FC action and a Vishnu alert. The 8 m planner keep-out already prevents planned breaches. |
| GPU unavailable | Garuda at start | Fall back to the CPU with 640 px tiles and warn |

## 9. Repo / package layout

```
asclepius/
├── sanjeevani/                 # new package (this design)
│   ├── __main__.py             # Vishnu root entry: python -m sanjeevani --fleet ...
│   ├── brahma/                 # state store, phase machine, journal, preflight
│   ├── narada/                 # MAVLink link layer, stream rates, cmd/ACK
│   ├── vishwakarma/            # wrapper over swarm_lab planner + exporter
│   ├── garuda/                 # capture workers, detector, geotag (wraps nidar_yolo.py, moved here)
│   ├── kala/                   # delay calibration, pose buffer, drift check, OSD OCR
│   ├── dhanvantari/             # Hungarian allocator, drop controller (from fleet_manager.TargetManager, moved here)
│   ├── vishnu/                 # root launcher/watchdog/ZMQ proxy + safety supervisor, RTL stagger, landing
│   ├── smriti/                  # logging, replay
│   ├── sanjaya/                # web UI (from swarm_lab dashboard/server)
│   └── common/                 # models.py (Drone, Survivor, Task, Detection), bus.py, config.py
├── config/presets/             # 5p3.yaml, 3p2.yaml
├── weights/                    # yolov8s-worldv2.pt (Git LFS)
├── swarm_lab/                  # existing planner/export/dashboard (kept; imported)
└── tests/                      # replay + SITL tests
```

The mission database design is in [04-db-schema.md](04-db-schema.md).

Dependencies (9 pip packages): `pymavlink`, `pyzmq`, `msgpack`, `pydantic`, `pyyaml`, `numpy`, `scipy`, `opencv-python`,
`ultralytics`. All are installable offline from `wheelhouse/` (`scripts/build_wheelhouse.py`). There is no ROS, no Docker and no network service.

## 10. Testing hooks

- **SITL:** N ArduCopter SITL instances from the same fleet YAML. `python scripts/sitl.py start -n 2` runs the prebuilt Windows SITL (no WSL) or, on macOS/Linux, a local ArduCopter SITL build (see docs/USAGE.md), then `python -m sanjeevani --fleet config/presets/sitl.yaml --sitl` uses real MAVLink with simulated video (see README). Garuda can also read recorded video files (`video.capture: file://...`). Narada inserts a NAV_TAKEOFF as mission item 1 because ArduCopter refuses AUTO on the ground without it.
- **Replay:** Smriti replays a tlog + MP4 + journal into the bus, for offline regression of Garuda, Kala and Dhanvantari.
- **Chaos:** kill each worker in turn mid-mission and confirm that Vishnu (root) restarts it with zero operator action (C4).
