# Asclepius RescueSwarm: System Architecture (NIDAR 2026-27, Track 1 / PS1)

Status: **v0.4, the authoritative architecture** (design only, no flight code yet). It supersedes all
earlier versions. Where this file and an older document disagree, this file wins.
- **Drones:** plain ArduCopter. They match the team BOM (`NIDAR_drone_design/preliminary_bom.csv`) and
  carry **no companion computer** (no RPi, no accelerator).
- **Ground software:** detection, geotagging, allocation and drop commands all run in **SANJEEVANI**, the
  ground software on the single GCS laptop ([../software/SANJEEVANI.md](../software/SANJEEVANI.md)).
- **Fleet:** an **adjustable YAML file**, not code. The baseline preset is **5+3** (5 scouts with 1 kit
  each, 3 deliverers with 2 / 1 / 2 kits); **3+2** is the alternative preset.
- **Video:** one Walksnail VRX per Walksnail drone → HDMI → USB capture card → laptop. The team has
  **5 Walksnail Ascent sets**, so in 5+3 the deliverers carry an **analog** camera/VTX.
- Open decisions and risks are in §5 and §6, each with a recommendation. Anything **beyond the BOM** is
  marked **[+BOM]**.

## 1. Chosen architecture in one paragraph

**Asclepius R02 quads** share one airframe and avionics fit: a 480 mm team-made frame, 6S, 8 in props,
a Cube/Pixhawk on ArduCopter, Radiolink GNSS, a MAVLink telemetry radio, an RC receiver (safety pilot
only), a downward camera/VTX and servo-latched payload bays.
- **Baseline fleet, preset 5+3 (8 drones, 10 kits):**
  - **5 scouts (R02-S):** 1 bay and 1 kit each, with a **Walksnail Avatar Ascent Lite**. Each flies its
    own search sector as an AUTO mission and drops its kit on its first confirmed find.
  - **3 deliverers (R02-D):** 2 bays, loaded with **2, 1 and 2 kits**, and an **analog** camera/VTX. They
    wait at a central staging point and deliver to every other survivor.
- **Video and detection on the ground:**
  - Each Walksnail drone has its own **Walksnail VRX → HDMI → USB capture card → GCS laptop** chain.
  - Each analog drone has an analog receiver → USB capture.
  - **Garuda** runs YOLO at 1280 px (or 2×2 tiles) on every feed. Sanjaya shows all feeds on the one
    operator screen.
- **Geotag on the ground (Kala):** each frame's capture time, minus a calibrated per-chain video delay,
  is matched to buffered MAVLink pose.
  - The delay is measured by an LED blink at setup and drift-checked in flight.
  - The Walksnail OSD, read by a tiny OCR, is the backup.
- **Tasks and drops (Dhanvantari):** Hungarian assignment, re-run on every event. Every task goes out as
  MAVLink mission items or GUIDED position targets. The drop sequence is: fly to the target → nadir
  re-tag → position-target alignment → release at ~3 m AGL with **`MAV_CMD_DO_SET_SERVO`**. It is sent
  automatically, never by the operator.
- **Comms:**
  - **Narada** owns the single MAVLink telemetry network (multipoint recommended): pose at 10 Hz,
    everything else at 2 Hz.
  - Video runs on 5.8 GHz links, plus RC for the safety pilot.
  - **Fully local and offline:** everything runs on the one GCS laptop. The SQLite DB, the ZeroMQ bus
    and the Sanjaya UI bind to localhost only, and map tiles are cached on disk. Nothing uses
    internet, cloud or a CDN at runtime.
- **Failsafes:**
  - **On each drone (ArduCopter):** geofence (3–4 m inset), battery and EKF failsafes. On GCS loss it
    continues AUTO (`FS_OPTIONS`); the RC failsafe is enabled.
  - **On the ground (Vishnu):** auto-restarts any crashed GCS process, runs the staggered RTL and the
    sequenced landing, and executes RECALL / ABORT.

![Whole system on one page](png/00-one-page.png)

## 2. Diagram index (mapped to the scoring rows)

| # | Diagram | Design-review row (pts) | Flight score it protects |
|---|---|---|---|
| 00 | [**Whole system on one page (poster)**](00-one-page.md) | Overall architecture (20) | all |
| 01 | [System overview](01-system-overview.md) | Overall architecture (20) | all |
| 02a | [Scout hardware](02a-scout-hardware.md) | Drone design & indigenisation (20), Detection (30) | detect + geotag 250 |
| 02b | [Deliverer hardware](02b-deliverer-hardware.md) | Drone design & indigenisation (20), Payload (25) | drop accuracy 200 |
| 03 | [Comms topology](03-comms-topology.md) | Overall architecture (20), Failsafe (15) | single GCS 50, no manual-input penalty |
| 04 | [Software stack (SANJEEVANI)](04-software-stack.md) | Overall architecture (20), Autonomy (30) | all |
| 05 | [Mission timeline](05-mission-timeline.md) | Autonomy & time efficiency (30) | fast bonus 50 |
| 06 | [Drone state machine](06-drone-state-machine.md) | Autonomy & time efficiency (30) | no manual-input penalty |
| 07 | [Area division](07-area-division.md) | Collaboration & task allocation (30) | multi-drone 50, geofence penalties |
| 08 | [Task allocation](08-task-allocation.md) | Collaboration & task allocation (30) | drops 200, fast bonus 50 |
| 09 | [Detection & geotag (Garuda)](09-detection-geotag.md) | Detection & geotag accuracy (30) | detect + geotag 250 |
| 09b | [Frame-to-pose sync (Kala)](09b-frame-sync.md) | Detection & geotag accuracy (30), Failsafe (15) | detect + geotag 250 |
| 10 | [Delivery sequence](10-delivery-sequence.md) | Payload drop accuracy (25) | drops 200 (Zone A) |
| 11 | [Failsafe](11-failsafe.md) | Failsafe & safety (15) | crash / fence / pad penalties |
| 12 | [GCS UI (Sanjaya)](12-gcs-ui.md) | GCS (20) | single GCS 50 |

Rendered images: [`svg/`](svg/) and [`png/`](png/). The poster PNG is over 3,000 px wide for slides.

## 3. Key decisions and rationale

| # | Decision | Rationale tied to the rules |
|---|---|---|
| D1 | **Fleet as data. Baseline preset 5+3: 5 scouts (camera + 1 kit) + 3 deliverers (2 / 1 / 2 kits) = 8 drones, 10 kits.** Alternative preset 3+2: 3 hunter-droppers + 2 deliverers, 2 kits each (§4) | **Coverage:** 5 parallel searchers finish 10 ha in about 3 min. **Speed:** each scout drops its own kit on its first find, with no transit. **Deliverers:** they wait centrally, so any survivor is ≤ ~200 m away. **Rules:** 8 drones clearly show collaboration (multi-drone 50, collaboration row 30). **Flexibility:** the YAML lets the team fly whatever is airworthy on the day without a code change. |
| D2 | **No companion computer: detection runs on the GCS laptop (Garuda) from the downlinked video** | **Fit:** matches the BOM, and saves weight, power and an extra failure point on every drone. **Reuse:** the GCS must show a live feed from each drone anyway (Rule 8.14), so the same frames feed the detector. **One list:** central detection gives one survivor list with no duplicates (geotag 250, drops 200). **Cost:** video link quality now limits detection, so §6 covers channels, capture and latency. |
| D3 | **Cube/Pixhawk on stock ArduCopter, everything commanded over MAVLink** | **Failsafes:** mature RTL, fence, battery, GCS-loss and EKF failsafes cover Rule 8.19 on the drone itself. **No custom firmware:** AUTO missions, GUIDED and `DO_SET_SERVO` are standard. **Reuse:** builds on `swarm_lab/ardupilot_export.py`. |
| D4 | **GNSS per BOM (Radiolink); RTK recommended as an upgrade [+BOM]** | **Without RTK:** non-RTK GNSS gives roughly 1.5–2.5 m geotag error, and landing 8 drones on a 12 × 12 ft pad is tight. Drops still reach Zone A because the final approach is aligned from a nadir re-tag (D8), not from the first geotag. **With RTK** (~+40 g per drone, base on the ground): geotag ≈ 0.5 m and repeatable slot landing. |
| D5 | **Scout search at 25 m, 7 m/s; deliverers on 35–39 m layers** | **Swath:** the 147° FOV gives a wide footprint, but the planned 30 m swath keeps to the image centre (less distortion). **Frames:** ≥ 3 frames per survivor at detection rate. **Separation:** deliverers never share an altitude with a searching scout. |
| D6 | **FC geofence inset 3–4 m from the boundary (`fence_margin_m` 3.5) + an 8 m planner-only keep-out (`keepout_m`)** (C10) | **Two layers:** Vishwakarma never routes within 8 m of the edge, and the FC fence is an independent second layer (−20 per breach). **Why not 8 m on the FC:** an 8 m FC fence would trip on drop approaches to survivors near the edge. The 3–4 m inset still absorbs non-RTK GNSS error. |
| D7 | **Dhanvantari: Hungarian assignment (`linear_sum_assignment`) of free kit-bays × open survivors, re-run on every new survivor, drop, drone loss or low battery** (C5) | **Finder first:** the finder scout's own kit costs zero transit, so it wins its first find. **Rest:** the remaining drops are optimally spread over the deliverers and idle scouts. **Acceptance:** a task counts only when the FC acknowledges it (`MISSION_ACK` / `COMMAND_ACK`); otherwise it is re-assigned after 2 s. |
| D8 | **Drop geometry: GUIDED to the target → nadir re-tag → `SET_POSITION_TARGET_GLOBAL_INT` position alignment (no velocity loop) → release at ~3 m AGL, 0.3 m aim offset, 10 s align timeout then release at the best position** (C2, C6, C7) | **Accuracy:** re-detecting the survivor in the nadir frame removes most of the GNSS geotag error before release, so Zone A (≤ 1 m = 20 pts) does not depend on RTK. **Stability:** position targets let ArduCopter's own controller absorb the ~150 ms video latency (no ground-side velocity loop to oscillate). **Bounded time:** the timeout limits time per drop. **Rules:** automatic release is not operator input (Rule 8.16). |
| D9 | **Sanjaya exposes only LOAD / START / RECALL / ABORT. Vishnu auto-restarts any crashed process from Brahma's journal; the operator never restarts anything** (C4) | Any other input costs −50, so the UI cannot produce a penalised action. A software crash is recovered automatically, not by a human. |
| D10 | **Automatic recall at T+14:00, bonus guard at T+12:00; staggered RTL (`RTL_ALT` in 3 m steps) and sequenced landing** (C11) | Protects the 50-point fast bonus, and lands every drone inside the 12 × 12 ft pad one at a time without conflicts. |
| D11 | **Everything local and offline on the single GCS laptop: no internet, cellular, cloud or CDN at runtime** | Required by Rule 8.17, and it removes a failure mode. **Network:** all SANJEEVANI services bind to `127.0.0.1` only: the ZeroMQ bus, the Brahma state store (SQLite file on the laptop), the Sanjaya web UI and the Smriti logs. **Offline assets:** map tiles are pre-cached for the venue; Leaflet/JS assets, model weights and Python wheels are bundled on disk. **Comms:** the only RF links are the drones' own radios. No remote server, sync or telemetry upload exists. |
| D12 | **No ROS: ROS is moot because there is no onboard computer.** SANJEEVANI is plain Python processes with ZeroMQ + shared memory, and pymavlink to the drones | See "Why not ROS 2" below. |
| D13 | **Frame-to-pose sync (Kala): calibrated per-chain video delay + MAVLink pose interpolation (primary); Walksnail OSD read by a tiny OCR (backup)** | **Why:** every geotag (250 pts) needs the pose at the moment a frame was exposed, and with no onboard computer the frame carries no pose. **Primary:** delay measured per drone · VRX · capture card by blinking a small LED [+BOM, ~3 g] in view over MAVLink, re-checked every 10 s in flight; timing error ≈ 25 ms ≈ 0.18 m. **Backup:** ArduPilot MSP DisplayPort (`OSD_TYPE 5`) puts lat/lon/alt/heading/roll/pitch in one masked corner; a template-matching OCR (< 1 ms, CPU, ≤ 1 MB) gives geotags when telemetry drops and an independent delay estimate. Walksnail drones only; whether the VRX HDMI carries the OSD is a week-1 bench test. Details: [09b](09b-frame-sync.md). |
| D14 | **Telemetry: pose (`GLOBAL_POSITION_INT`, `ATTITUDE`) at 10 Hz; status, battery, GPS and mission messages at 2 Hz** (C1) | Interpolating 10 Hz pose leaves well under 5 ms of timing error. The rate fits 8 drones on one multipoint network with headroom for commands and RTCM. |
| D15 | **Failsafe policy: GCS loss or video loss → continue the AUTO mission (`FS_OPTIONS`), not RTL; RC failsafe enabled** (C3, C12) | A momentary radio or video drop must not cost a whole sector. ArduCopter's own fence, battery and EKF failsafes still RTL or LAND. The RC failsafe covers a safety-pilot link failure. |
| D16 | **Garuda: YOLO at 1280 px (or 2×2 tiles of 640 px), with a latest-frame grab thread per capture card** (C8, C9) | A lying person at 25 m AGL is only ~36 px long. 1280 px input keeps them detectable, and the latest-frame grab means the detector never works through a backlog of stale frames. |

### D12. Why not ROS 2 (defence for judges)

> GCS software design (module names, IPC, config, data model): [../software/SANJEEVANI.md](../software/SANJEEVANI.md).

1. **There is nothing on the drone to run ROS.** Per the BOM, each drone is a flight controller
   with radios. ArduCopter owns flight safety, and **MAVLink is its native protocol**. Any ROS layer
   would sit on the ground and still talk MAVLink to the drones through MAVROS, adding a translation
   step without adding a capability.
2. **The radio link cannot carry DDS.** The telemetry radios run at tens to a few hundred kbps
   across up to 8 nodes. DDS discovery and QoS traffic over a lossy, low-rate radio would compete
   with the heartbeats that keep the failsafes quiet. MAVLink was designed for exactly this link.
3. **GCS headroom goes to inference.** The laptop decodes every video feed and runs YOLO at 1280 px
   on all of them. CPU, RAM and GPU are kept for that, not for middleware.
4. **Fewer dependencies for a 5-minute setup.** One Python environment; ZeroMQ is a single `pip`
   dependency. There is no workspace build, DDS configuration or discovery server to fail on the day.
5. **It is still modular.** SANJEEVANI is single-purpose OS processes on a ZeroMQ bus, with shared
   memory for frames:
   - Brahma: state store.
   - Garuda: detection.
   - Kala: frame sync.
   - Dhanvantari: tasking and drops.
   - Narada: MAVLink link.
   - Vishnu: supervisor and safety.
   - Smriti: logger and replay.
   - Sanjaya: UI.
   - Vishwakarma: planner.

   This is the same separation ROS nodes would give.
6. **The path to ROS stays open.** If a later version adds onboard compute, a ZeroMQ↔ROS 2 bridge,
   MAVROS or Zenoh can expose the same topics without touching any module. ROS 2 can also be used on
   the bench now for SITL simulation, outside the flight path.

## 4. Fleet configuration (adjustable)

No module assumes a drone count, role mix or kit count. One YAML file declares the fleet, selected
at start (`python -m sanjeevani --fleet config/presets/5p3.yaml`). Brahma validates it at load time. The
full schema and both preset files are in [SANJEEVANI.md §4](../software/SANJEEVANI.md).

| Per-drone key | Values | Used by |
|---|---|---|
| `name`, `sysid`, `radio` | e.g. `S1`, 1–254 (must match `SYSID_THISMAV`), radio id | Narada routing, Sanjaya labels |
| `role` | `scout` (searches, drops own kit on first find) · `deliverer` (delivery only) · `hunter-dropper` (searches and delivers all its kits) | Vishwakarma sectors, Dhanvantari tasks |
| `kits`, `bays[]` | 0–2 kits; servo number and hold/release PWM per bay | Dhanvantari release |
| `video.type` | `walksnail-hd` · `analog` · `none` | Garuda, Kala, Sanjaya tiles |
| `video.channel`, `video.capture` | Walksnail channel or analog MHz; capture device path | Garuda capture worker |

| Preset | Drones | Kits | Video | AUW (§7) | Use when |
|---|---|---|---|---:|---|
| **5+3 (baseline)** | S1–S5 scouts (1 kit) + D1–D3 deliverers (2 / 1 / 2) | 10 | 5 Walksnail + 3 analog | 16.27 kg | 8 airframes ready; fastest search |
| **3+2** | H1–H3 hunter-droppers + D1–D2 deliverers, all 2 kits | 10 | 5 Walksnail, no analog | 11.15 kg | Fewer airframes; all-digital video |

- **Validation:**
  - SYSIDs and capture paths must be unique, with at least one searcher.
  - Total kits must be ≥ survivors (warning only).
  - Walksnail channels must be valid for the chosen bandwidth mode, with a warning beyond the 5
    Walksnail sets on hand.
- **`video.type: none`** is accepted for a camera-less drone, but Brahma raises a **Rule 8.14
  compliance warning**, Sanjaya shows a red badge, and START needs `--accept-no-video`. The
  recommendation is to never fly it: fit a ~15 g analog camera instead (§5).
- **Degraded start:** if a drone fails preflight, Vishwakarma re-splits the field over the remaining
  searchers and Dhanvantari re-plans with the remaining kits. This is a setup-time re-plan, not an
  in-mission intervention.

## 5. Open decisions (with recommendation)

| Topic | Options | Recommendation | Decide by |
|---|---|---|---|
| **Fleet preset** | 5+3 (8 drones) · 3+2 (5 drones) | **5+3** for search speed and the collaboration story; keep the 3+2 YAML ready if fewer than 8 airframes pass flight tests. | After the airframe build count is known |
| **Cameras on the deliverers (5+3)** | (a) Walksnail on all 8 (3 more sets, and 8 links in a 104 MHz band) · (b) analog 5.8 GHz camera/VTX · (c) none (`video.type: none`) | **(b) analog.** It meets Rule 8.14's "live camera feed from each drone" and gives the nadir re-tag and alignment view (D8). It needs no further Walksnail sets and is not limited by the Walksnail band (§6.1). (c) puts the single-GCS 50 and the GCS row (20) at risk. | Before the deliverer CAD freeze |
| **Telemetry topology** | (a) one point-to-point radio pair per drone · (b) one multipoint network (e.g. RFD868x multipoint) [+BOM if not already bought] | **(b)**: one ground radio, one USB port, one MAVLink stream with `SYSID` 1–8. (a) works (different `NETID` per pair) and is supported by the config (`gcs.radios[]`), but costs a USB port per drone on a laptop that already holds up to 8 capture cards. | Before ordering radios |
| **RTK GNSS [+BOM]** | Radiolink GNSS (BOM) · F9P-class RTK + base | **Add RTK** if the budget allows: better geotags and safe slot landing. Not needed for Zone A drops (D8). | After the first geotag test |
| **Second capture unit** | One laptop for everything · laptop + a headless capture/inference box | **Start with one laptop**; add the box only if the §6.2 bench test fails. See the single-GCS flag in §6.4. | After the all-feeds bench test |
| **Detector model** | YOLOv8n/v11n fine-tuned on aerial people, 1280 px · 2×2 tiles of 640 px · YOLO-World (`sanjeevani/garuda/nidar_yolo.py`) | **Fine-tuned nano model at 1280 px** (tiles if the GPU allows full rate). YOLO-World only for offline labelling and zero-shot tests. | After the GPU throughput test |
| **Battery** | 6S 5000 mAh (BOM) · 6000 mAh · 6S2P Li-ion | **5000 mAh** on both types; endurance margin is ≥ 35 % (§8). | After the thrust-stand test |
| **Spare kit** | 10 kits exactly · 11th kit in D2's empty bay | **Keep 2 / 1 / 2**, but D2's second bay can take an 11th kit for misdrop margin; the weight margin allows it. | After the drop tests |

## 6. Video chain feasibility and risks

Per Walksnail drone the chain is: **Walksnail Avatar Ascent Lite camera/VTX → Walksnail VRX → HDMI →
USB capture card → GCS laptop** (one VRX per VTX). Per analog drone it is: analog camera + VTX → analog
receiver → composite → USB capture. The team has **5 Walksnail Ascent VTX + 5 VRX** sets.

### 6.1 How many video links can run at once?

**Walksnail Ascent band.**
- **Band:** the Ascent operates in **5.725–5.829 GHz** (104 MHz) with **3 nominal channels at 20 MHz**
  bandwidth. It also has **10 MHz and 5 MHz** modes.
- **At 10 MHz:** **5 links may fit** in the band.
- **8 Walksnail links do not fit** at any useful bitrate. Older notes claiming "8 channel slots" were
  wrong.

**Plan.**

| Preset | Walksnail links | Other links |
|---|---|---|
| 5+3 | 5, on the scouts (`band_mhz: 10`) | 3 analog deliverers |
| 3+2 | 5 (all drones) | none |

**Analog frequency plan.**
- **Example:** the 5+3 preset file uses 5658 / 5695 / 5880 MHz, outside the Walksnail band.
- **Check the licence:** in India the licence-free outdoor band is 5.725–5.875 GHz. Channels below
  5.725 GHz may not be licence-free. Before the event, either:
  - confirm the frequencies with the organisers, or
  - pack the analog channels into 5.829–5.875 GHz (room for about 2 channels), and put the third
    deliverer on the lowest-traffic slot.

**Bench test (week 1, go / no-go).**
1. Power all 5 Walksnail VTXs at 2 m spacing, plus the 3 analog VTXs, with every receiver on the laptop.
2. Log frame drops and latency for 5 min, then repeat at flight distance (~300 m).
3. If 5 Walksnail links fail at 10 MHz, try 5 MHz mode (lower bitrate), or move 1–2 scouts to analog
   (a config change only).

### 6.2 How many USB capture cards can one laptop take?

- **Bandwidth:** a typical HDMI-to-USB card is a USB 2.0 UVC device sending MJPEG; 720p30 needs about
  30–60 Mbps. A 480 Mbps USB 2.0 bus reserves isochronous bandwidth per camera, so **3–4 cards per
  bus** is the practical limit. Analog composite grabbers need much less.
- **Hubs:** each powered USB 3 hub carries its own USB 2.0 bus. Two powered hubs on two different root
  ports (ideally different controllers) carry **8 cards**: 5 HDMI + 3 analog. Many laptops route all
  ports through one controller, so the total must be proved on the actual laptop.
- **Device pinning:** identical cheap cards can enumerate with the same serial, so each feed is pinned
  to its physical USB path through `video.capture` in the fleet YAML.
- **Recommendation:** capture at **720p30 MJPEG**, hub A with 4 HDMI cards, hub B with 1 HDMI + 3
  analog, telemetry on a separate port, and a laptop with ≥ 2 USB controllers and an RTX-class GPU.

### 6.3 End-to-end latency of ground-side detection

| Stage | Estimate |
|---|---:|
| Walksnail link (camera to VRX); analog ≈ 5 ms | ~35 ms |
| VRX HDMI output | 10–20 ms |
| USB capture + MJPEG decode (latest-frame grab, no queue) | 40–70 ms |
| Garuda YOLO at 1280 px (laptop GPU, batched across feeds) | 25–45 ms |
| Geotag (Kala pose lookup) + Brahma state update | ~5 ms |
| **Glass to confirmed geotag** | **≈ 115–175 ms** |

- **Throughput:** 8 feeds × 6–8 detections/s ≈ 50–65 inferences/s at 1280 px, within an RTX-class
  laptop GPU. A CPU-only laptop cannot do it, so the GPU is a hard requirement. If throughput falls
  short, Garuda lowers the per-feed rate for the deliverers first, since they do not search.
- **Effect on geotag:** latency itself does not move the tag. The tag uses the frame time minus the
  calibrated delay (Kala), not the processing time. Only the **jitter** (±20 ms ≈ 0.15 m at 7 m/s)
  adds error.
- **Effect on the drop:** alignment uses position targets (D8), so ArduCopter holds position itself
  and the ~150 ms delay only slows target updates. There is no ground-side velocity loop to go
  unstable.

### 6.4 Fallback if one laptop is not enough, and the single-GCS flag

- **Fallback:** a second, headless **capture/inference box** (a mini-PC, or a second laptop with its
  lid closed) takes some capture cards and runs a second Garuda. It sends detections to Brahma over a
  wired Ethernet ZeroMQ link. It has no operator UI and sends no MAVLink commands.
- **Single-GCS flag (Rule 8.13 and scoring row "Single GCS 50"):** the rule asks for "a single Ground
  Control Station and a unified operator interface". A headless box feeding the one UI is **arguably
  compliant** (one operator, one screen, one MAVLink master), but the rule text does not settle it.
- **Recommendation:**
  - Present it as one GCS rack (laptop + capture box in one case).
  - Show every feed only on Sanjaya.
  - **Confirm with the organisers in writing before relying on it.**

### 6.5 Risk register for the no-companion design

| Risk | Recommendation |
|---|---|
| Ground-side detection latency | ≈ 115–175 ms. Tag with frame time, not processing time; require ≥ 3 frames; GPU laptop mandatory. |
| Number of video links | 5 Walksnail at 10 MHz is unproven; bench-test first. Analog for the rest; licence check on the analog frequencies (§6.1). |
| Up to 8 USB capture cards | 720p MJPEG, 2 powered hubs on separate root ports; capture box as fallback (§6.2, §6.4). |
| Geotag accuracy without onboard sync | Kala: `GLOBAL_POSITION_INT` and `ATTITUDE` at 10 Hz, interpolated at frame time minus the per-chain delay (LED calibration at setup, drift check every 10 s). Backup: OSD OCR (D13). Expected ≈ 1.4 m per frame on BOM GNSS, ≈ 0.5 m with RTK [+BOM]. |
| Walksnail VRX HDMI may not carry the OSD | Week-1 bench test. If absent, the backup path is dropped and the primary path plus the LED heartbeat stands alone. |
| Drones without cameras | Allowed by config (`video.type: none`) but flagged as a Rule 8.14 risk; analog camera recommended (§4, §5). |
| Video lost (any time) | Continue AUTO (C12). Vishnu alerts, the sector is marked unseen for a re-sweep, and the nadir re-tag is skipped. A drop in progress releases at the best position when the 10 s align timeout expires. |
| Lost telemetry | ArduCopter GCS failsafe with `FS_OPTIONS` continue in AUTO. The drone finishes its uploaded sector and RTLs at mission end; Dhanvantari re-assigns its open tasks. |
| GCS process crash | Vishnu restarts it within 1 s from Brahma's journal; no operator action (C4). |

## 7. Weight budget (combined AUW ≤ 25 kg)

From BOM-level parts, using the design-note allocations (`preliminary_design.html`). Replace with
scale readings as parts arrive.

| Item (g) | Scout R02-S (Walksnail, 1 bay) | Deliverer R02-D (analog, 2 bays) |
|---|---:|---:|
| 480 mm frame, landing gear, CF-ABS covers (team-made) | 300 | 300 |
| 4 × 2808-class motors + 4 × 8 in props | 260 | 260 |
| Cube/Pixhawk + vibration mount, 4 × 6S ESC, power module, Radiolink GNSS + mast, RC receiver, MAVLink telemetry radio | 250 | 250 |
| Camera/VTX + antenna + downward mount: Walksnail Avatar Ascent Lite (scout) · analog camera + 25 mW VTX (deliverer) | 40 | 25 |
| Payload bay(s): door, servo latch, release sensor, safety lock (65 g each) | 65 (1) | 130 (2) |
| Harness, servo regulator, calibration LED [+BOM, ~3 g] | 100 | 100 |
| 6S 5000 mAh LiPo | 750 | 750 |
| **Dry mass** | **1,765** | **1,815** |
| Kits (200 g each) | 200 (1) | 400 (2) |
| **Take-off mass** | **1,965** | **2,215** |

| Fleet, preset 5+3 | Count × mass | Total |
|---|---|---:|
| Scouts S1–S5 | 5 × 1.965 kg | 9.83 kg |
| Deliverers D1, D3 (2 kits) | 2 × 2.215 kg | 4.43 kg |
| Deliverer D2 (1 kit, 2 bays) | 1 × 2.015 kg | 2.02 kg |
| **Fleet AUW** | 8 drones, 10 kits | **16.27 kg** |
| Limit | | 25.00 kg |
| **Margin** | | **8.73 kg (35 %)** |

- **Preset 3+2:** 5 drones with a Walksnail and 2 bays, 2 kits each, at 2,230 g = **11.15 kg**
  (13.85 kg margin).
- **Ground equipment does not count** toward AUW: VRXs, analog receivers, capture cards, laptop, RTK
  base, radios.
- **Margin use, in order:**
  - RTK rover modules [+BOM]: +0.32 kg (fleet).
  - An 11th kit in D2: +0.2 kg.
  - 6000 mAh packs if endurance tests demand them: about +0.12 kg per drone.

  Even with all three, the 5+3 fleet stays under 18 kg.
- The design-note review threshold of 2.4 kg per drone still holds for every drone.

## 8. Endurance check (6S 5000 mAh, 8 in props)

| | Scout (1.97 kg) | Deliverer (2.22 kg) |
|---|---:|---:|
| Average power incl. forward flight and wind (design notes: 355 W ceiling for 15 min) | ≈ 340 W | ≈ 400 W |
| Usable energy (111 Wh, 80 %) | 89 Wh | 89 Wh |
| Available flight time | ≈ 15.5 min | ≈ 13.3 min |
| Planned flight time (§9) | ≈ 6 min | ≈ 8.5 min |
| **Margin** | **≈ 60 %** | **≈ 35 %** |

- **Low-battery failsafe:** RTL at 30 %, land at 20 % (see [11-failsafe](11-failsafe.md)).
  Dhanvantari also drops a drone from assignment when its energy-to-home plus a 30 % reserve exceeds
  what is left.

## 9. Time budget (fast bonus needs mission ≤ 15:00)

Setup (5 min allowed, outside the mission clock):

| Step | Time |
|---|---:|
| Place 8 drones and power on; 5 Walksnail VRXs + 3 analog receivers and capture cards already wired to the GCS | 1:15 |
| Load boundary; Vishwakarma auto-plans 5 sectors + staging | 0:30 |
| Upload and read back missions, fences and params (8 drones over MAVLink); Brahma checks the `FS_*` / `FENCE_*` / `SYSID` params | 0:45 |
| Automatic preflight: GNSS, battery, telemetry, every video feed live, latch sensors, Kala LED delay calibration | 1:20 |
| **Total / reserve** | **3:50 / 1:10** |

Mission (T0 = START):

| Phase | Scouts | Deliverers | Cumulative |
|---|---|---|---:|
| Staggered take-off (8 drones, 5 s apart) and transit | 1:00 | to staging by T+1:00 | T+1:00 |
| Sector search, including the first-find drop (~40 s) | 3:00 | standby; first task ~T+2:30 | T+4:00 |
| Remaining drops (≤ 5 survivors over 3 deliverers, ≤ ~60 s each incl. re-tag and ≤ 10 s align) | RTL from T+4:00 | 2 rounds → done ~T+5:30 | T+5:30 |
| Staggered RTL and sequenced landing, one at a time (scouts first, then deliverers) | landed ~T+6:00 | landed ~T+9:00 | **T+9:00** |
| Bonus guard / automatic recall | | | T+12:00 / T+14:00 |
| **Margin to the fast-bonus limit** | | | **6:00** |

- **Preset 3+2:** 3 searchers take ~5 min to sweep, and most drops are done by the finders. All
  landed by about T+11:00, still inside the bonus.
- See [05-mission-timeline](05-mission-timeline.md) for the Gantt view.

## 10. Business and indigenisation hooks

- **Indigenisation:** designed in-house:
  - the airframe, payload bays, latches and harness;
  - all of the SANJEEVANI mission software: planner, detector, frame sync, allocator, supervisor and
    GCS.

  With no onboard computer, the "intelligence" of the system is entirely Indian-built ground
  software.
- **Product story:** cheap, simple drones (flight controller + camera + bay) and a smart ground
  station. That maps directly onto NDRF / SDRF operations:
  - drones are low-cost and easy to repair or replace in volume;
  - the fleet size and mix are a YAML file;
  - the GCS can be upgraded (better models, more feeds) without touching the fleet;
  - it works fully offline with one operator.
- **Cost story:** one airframe and avionics stack for every role, and no companion computer or AI
  accelerator per drone. Analog cameras on the deliverers cut the per-unit cost further. The expensive
  compute (one GPU laptop) is bought once.

## 11. Top risks (summary)

| Risk | Effect | Mitigation |
|---|---|---|
| Video link count (5 Walksnail at 10 MHz + 3 analog) | Lost feeds → missed detections, Rule 8.14 | §6.1 bench test; fall back to 5 MHz mode or more analog drones; analog licence check |
| Up to 8 capture cards on one laptop | Feeds drop out | §6.2 hub plan; §6.4 capture box (confirm single-GCS) |
| Non-RTK geotag error | Tags off by 1.5–2.5 m | ≥ 3 frames, slow confirm pass, nadir re-tag before drops, RTK [+BOM] |
| Pad congestion with 8 drones, non-RTK | −10 per drone outside the pad, collision risk | Staggered `RTL_ALT`, one-at-a-time sequenced landing into marked slots; RTK [+BOM] |
| No spare kit | A misdrop costs 20 pts | Nadir re-tag + position alignment; never drop on an unconfirmed candidate; optional 11th kit |
| False positives (people at the field edge, judges) | Wasted kits, wrong tags | ≥ 3-frame confirmation; tags only inside the boundary |
| GCS software crash mid-mission | Lost coordination; an operator restart costs −50 | Vishnu auto-restart from the journal; the drones keep flying AUTO meanwhile |
| Build time for 8 drones | Fewer drones on the day | Switch the YAML to 3+2, or fly 4 scouts + 2 deliverers; still inside the bonus time |
