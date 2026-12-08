# Asclepius RescueSwarm: System Architecture (NIDAR 2026-27, Track 1 / PS1)

Status: **v0.3 architecture baseline** (design only, no flight code yet).
- v0.3 matches the team BOM (`NIDAR_drone_design/preliminary_bom.csv`): **no companion computer**.
  The drones are plain ArduCopter. Detection, geotagging, allocation and drop timing all run on
  the single GCS laptop from the downlinked Walksnail video and MAVLink telemetry.
- Fleet stays **5 + 3**: 5 scouts with a camera and 1 kit, 3 deliverers carrying 2, 1 and 2 kits.
- Open decisions and new risks are in §4 and §5, each with a recommendation.
- Anything **beyond the BOM** is marked **[+BOM]**.

## 1. Chosen architecture in one paragraph

**8 in-house Asclepius R02 quads of two types** share one airframe and avionics fit: a 480 mm
team-made frame, 6S, 8 in props, a Cube/Pixhawk on ArduCopter, Radiolink GNSS, a MAVLink telemetry
radio, an RC receiver (safety pilot only), a **Walksnail Avatar Ascent Lite camera/VTX** looking
down, and servo-latched payload bays.
- **5 scouts (R02-S):** 1 bay and 1 kit each. Each flies its own search sector as an AUTO mission
  and drops its kit on its first confirmed find.
- **3 deliverers (R02-D):** 2 bays, carrying **2, 1 and 2 kits** (10 kits in total). They wait at
  a central staging point and deliver to every other survivor.
- **Video and detection on the ground:** each drone's Walksnail feed goes to its own
  **Walksnail VRX → HDMI → USB capture card → GCS laptop**. The laptop runs the person detector
  (`NIDAR_YOLO.py`) on all 8 feeds and shows them on the one operator screen.
- **Geotag on the ground:** each frame's capture time is matched to buffered MAVLink telemetry
  (position, attitude, AGL), corrected for a calibrated per-chain video delay (LED blink at setup,
  drift-checked in flight). The Walksnail OSD, read by a tiny OCR, is the backup (D13).
- **Tasks and drops from the GCS:** the Mission Manager plans sectors, fuses detections, allocates
  drops and sends every task as MAVLink mission items or GUIDED commands. The kit is released by
  **`MAV_CMD_DO_SET_SERVO`**, sent automatically by the mission logic, never by the operator.
- **Comms:** MAVLink telemetry (recommended: one multipoint radio network) + 8 Walksnail video
  links on 5.8 GHz + RC for the safety pilot. No internet anywhere.
- **Failsafes:** ArduCopter on each drone handles RTL, GCS-loss, low battery, fence and EKF loss
  without the GCS. The GCS Safety Supervisor adds fleet-level recall, abort and deconfliction.

![Whole system on one page](png/00-one-page.png)

## 2. Diagram index (mapped to the scoring rows)

| # | Diagram | Design-review row (pts) | Flight score it protects |
|---|---|---|---|
| 00 | [**Whole system on one page (poster)**](00-one-page.md) | Overall architecture (20) | all |
| 01 | [System overview](01-system-overview.md) | Overall architecture (20) | all |
| 02a | [Scout hardware](02a-scout-hardware.md) | Drone design & indigenisation (20), Detection (30) | detect + geotag 250 |
| 02b | [Deliverer hardware](02b-deliverer-hardware.md) | Drone design & indigenisation (20), Payload (25) | drop accuracy 200 |
| 03 | [Comms topology](03-comms-topology.md) | Overall architecture (20), Failsafe (15) | single GCS 50, no manual-input penalty |
| 04 | [Software stack (GCS-side)](04-software-stack.md) | Overall architecture (20), Autonomy (30) | all |
| 05 | [Mission timeline](05-mission-timeline.md) | Autonomy & time efficiency (30) | fast bonus 50 |
| 06 | [Drone state machine](06-drone-state-machine.md) | Autonomy & time efficiency (30) | no manual-input penalty |
| 07 | [Area division](07-area-division.md) | Collaboration & task allocation (30) | multi-drone 50, geofence penalties |
| 08 | [Task allocation](08-task-allocation.md) | Collaboration & task allocation (30) | drops 200, fast bonus 50 |
| 09 | [Detection & geotag (ground pipeline)](09-detection-geotag.md) | Detection & geotag accuracy (30) | detect + geotag 250 |
| 09b | [Frame-to-pose sync: calibrated delay + OSD OCR backup](09b-frame-sync.md) | Detection & geotag accuracy (30), Failsafe (15) | detect + geotag 250 |
| 10 | [Delivery sequence](10-delivery-sequence.md) | Payload drop accuracy (25) | drops 200 (Zone A) |
| 11 | [Failsafe](11-failsafe.md) | Failsafe & safety (15) | crash / fence / pad penalties |
| 12 | [GCS UI](12-gcs-ui.md) | GCS (20) | single GCS 50 |

Rendered images: [`svg/`](svg/) and [`png/`](png/). The poster PNG is about 3,200 px wide for slides.

## 3. Key decisions and rationale

| # | Decision | Rationale tied to the rules |
|---|---|---|
| D1 | **5 scouts (camera + 1 kit) + 3 deliverers (2 / 1 / 2 kits) = 8 drones, 10 kits** (team decision) | **Coverage:** 5 parallel searchers finish 10 ha in about 3 min. **Speed:** each scout drops its own kit on its first find with no transit. **Deliverers:** they wait centrally, so any survivor is ≤ ~200 m away. **Rules:** 8 drones clearly show collaboration (multi-drone 50, collaboration row 30). One airframe for both roles keeps one spare pool. |
| D2 | **No companion computer: detection runs on the GCS laptop from the downlinked Walksnail video** | Matches the BOM and saves weight, power and an extra failure point on every drone. The GCS already has to show 8 live feeds (Rule 8.14), so the same frames feed the detector. Central detection also gives one survivor list with no duplicates (geotag 250, drops 200). Cost: video link quality now limits detection, so §5 covers channels, USB capture and latency. |
| D3 | **Cube/Pixhawk on stock ArduCopter, everything commanded over MAVLink** | Mature RTL, fence, battery, GCS-loss and EKF failsafes cover Rule 8.19 on the drone itself. AUTO missions, GUIDED and `DO_SET_SERVO` are standard, so no custom firmware is needed. Reuses `swarm_lab/ardupilot_export.py`. |
| D4 | **GNSS per BOM (Radiolink); RTK recommended as an upgrade [+BOM]** | Non-RTK GNSS gives roughly 1.5–2.5 m geotag error and makes 8 drones landing inside a 12 × 12 ft pad tight. Drops still reach Zone A because the final approach is aligned from the video (D8), not from GNSS. RTK (~+40 g per drone, base on the ground) brings the geotag to ≈ 0.5 m and makes slot landing repeatable. Recommendation: buy it if the budget allows. |
| D5 | **Scout search at 25 m, 7 m/s; deliverers on 35–39 m layers** | 147° FOV gives a wide footprint. A 30 m planned swath keeps the centre of the image (less distortion) and ≥ 3 frames per survivor at 8–10 fps detection. Deliverers never share an altitude with a searching scout. |
| D6 | **Inner fence 8 m inside the boundary plus the FC fence** | The planner never routes near the edge, and the FC fence is a second, independent layer (−20 per breach). The 8 m margin also absorbs non-RTK GNSS error. |
| D7 | **GCS TaskAllocator: finder drops first; remaining drops go to the min-cost drone with a kit; tasks sent as mission items / GUIDED with read-back** | Zero-transit first drops. Deliverers win most remaining tasks; an idle scout with a kit can take a nearby one. A task counts as accepted only when the FC acknowledges it (`MISSION_ACK` / `COMMAND_ACK`), otherwise it is re-queued after 2 s. |
| D8 | **Video-aligned drop: hover at 6 m, the GCS centres the survivor in the frame with GUIDED velocity commands, then releases at 4 m AGL with `DO_SET_SERVO`, aiming 0.7 m off the person** | Closing the loop on the image removes the GNSS error before release, so Zone A (≤ 1 m = 20 pts) does not depend on RTK. ~150 ms of ground-side latency is fine at hover with gentle gains. Automatic release is not operator input (Rule 8.16). |
| D9 | **Operator controls lock after START, leaving only RECALL / ABORT; RC transmitter held by the safety pilot, untouched unless safety requires** | Any other input costs −50. The UI cannot produce a penalised action. |
| D10 | **Automatic recall at T+14:00, bonus guard at T+12:00** | Protects the 50-point fast bonus. |
| D11 | **No internet, cellular or cloud anywhere in the loop** | Required by Rule 8.17. Offline map tiles; all compute is on the GCS laptop. |
| D12 | **No ROS: ROS is moot because there is no onboard computer.** The drones run stock ArduCopter; all coordination is GCS-side Python + pymavlink | See "Why not ROS 2" below. |
| D13 | **Frame-to-pose sync: calibrated per-chain video delay + MAVLink pose interpolation (primary); Walksnail OSD read by a tiny OCR (backup)** | Every geotag (250 pts) depends on knowing the pose at the moment a frame was exposed, and with no onboard computer the frame carries no pose. **Primary:** delay per drone · VRX · capture card, measured at setup by blinking a small LED [+BOM, ~3 g] in the camera view over MAVLink, re-checked every 10 s in flight; timing error ≈ 25 ms ≈ 0.18 m. **Backup:** ArduPilot MSP DisplayPort (`OSD_TYPE 5`) puts lat/lon/alt/heading/roll/pitch in one masked corner; template-matching OCR (< 1 ms, CPU, ≤ 1 MB) gives geotags when telemetry drops (σ ≈ 2.5–3.5 m) and an independent online delay estimate. Two independent paths also strengthen the failsafe story (row 9). Whether the VRX HDMI carries the OSD is a week-1 bench test. Details: [09b](09b-frame-sync.md). |

### D12. Why not ROS 2 (defence for judges)

> GCS software design (module names, IPC, config, data model): [../software/SANJEEVANI.md](../software/SANJEEVANI.md).

1. **There is nothing on the drone to run ROS.** Per the BOM, each drone is a flight controller
   with radios. ArduCopter owns flight safety, and **MAVLink is its native protocol**. Any ROS layer
   would sit on the ground and still talk MAVLink to the drones through MAVROS, adding a translation
   step without adding a capability.
2. **The radio link cannot carry DDS.** The telemetry radios run at tens to a few hundred kbps
   across 8 nodes. DDS discovery and QoS traffic over a lossy, low-rate radio would compete with the
   heartbeats that keep the failsafes quiet. MAVLink was designed for exactly this link.
3. **GCS headroom goes to inference.** The laptop decodes 8 video feeds and runs the detector on
   all of them. CPU, RAM and GPU are kept for that, not for middleware.
4. **Fewer dependencies for a 5-minute setup.** One Python environment and Mission Planner-compatible
   logs. There is no workspace build, DDS configuration or discovery server to fail on the day.
5. **It is still modular.** The Mission Manager runs as single-purpose processes: 8 capture
   workers, detector, geotagger, Survivor DB, TaskAllocator, Safety Supervisor, MAVLink router and
   UI. They talk over local queues, the same separation ROS nodes would give.
6. **The path to ROS stays open.** If a later version adds onboard compute, MAVROS or a Zenoh
   bridge can expose the same topics without touching the flight side. ROS 2 can also be used on
   the bench now for SITL simulation and log replay, outside the flight path.

## 4. Open decisions (with recommendation)

| Topic | Options | Recommendation | Decide by |
|---|---|---|---|
| **Cameras on the deliverers** | (a) Walksnail Avatar Ascent Lite on all 3 · (b) no camera · (c) cheap analog 5.8 GHz camera/VTX | **(a)**. Rule 8.14 asks for a "live camera feed from each drone", so (b) risks the single-GCS 50 and the GCS row (20). The camera also enables the video-aligned drop (D8), which is what puts deliverer drops in Zone A without RTK. (c) is the fallback if 8 digital channels cannot coexist (§5.1). | Before the deliverer CAD freeze |
| **Telemetry topology** | (a) 8 point-to-point MAVLink radio pairs · (b) one multipoint network (e.g. RFD868x multipoint) [+BOM if not already bought] | **(b)**: one ground radio, one USB port, one MAVLink stream with `SYSID` 1–8. (a) works (different `NETID` per pair) but costs 8 ground USB ports on a laptop that already needs 8 capture cards. | Before ordering radios |
| **RTK GNSS [+BOM]** | Radiolink GNSS (BOM) · F9P-class RTK + base | **Add RTK** if the budget allows: better geotags and safe 8-slot landing. Not needed for Zone A drops (D8). | After the first geotag test |
| **Second capture unit** | One laptop for everything · laptop + a headless capture/inference box | **Start with one laptop**; add the box only if the bench test in §5.2 fails. See the single-GCS flag in §5.4. | After the 8-feed bench test |
| **Detector model** | `NIDAR_YOLO` (YOLOv8n fine-tuned for people) · YOLO-World | **YOLOv8n at 640 px** in flight (fast on 8 feeds). YOLO-World only for offline labelling and zero-shot tests. | After the GPU throughput test |
| **Battery** | 6S 5000 mAh (BOM) · 6000 mAh · 6S2P Li-ion | **5000 mAh** on both types; endurance margin is ≥ 35 % (§7). | After the thrust-stand test |
| **Spare kit** | 10 kits exactly · 11th kit in D2's empty bay | **Keep 2 / 1 / 2**, but D2's second bay can take an 11th kit for misdrop margin; the weight margin allows it. | After the drop tests |

## 5. Video chain feasibility (8 links) and new risks

The confirmed chain per drone is: **Walksnail Avatar Ascent Lite camera/VTX → Walksnail VRX →
HDMI → USB capture card → GCS laptop**. Eight of these must run at once.

### 5.1 How many Walksnail channels can run at once?

- **Finding: below 8 in practice.** Walksnail exposes 8 channel slots, but each HD link occupies
  about 20 MHz (25 Mbps) or more. The licence-free 5.725–5.875 GHz band in India fits only about
  4–6 non-overlapping 20 MHz channels. Community and event guidance for HD digital systems is about
  **4 clean simultaneous links**, with more possible only with careful spacing and low power.
- **Recommendation:**
  1. **Bench and field test 8 concurrent links first** (week 1, go / no-go): lowest bitrate mode,
     720p, channels spread across the band, ground antennas spaced ≥ 1 m apart, VTX power set per
     drone, run at the real 300 m range.
  2. **Give the 5 scouts the cleanest channels**, because detection depends on their image.
  3. **If fewer than 8 work cleanly**, move the 3 deliverer feeds to a light analog 5.8 GHz
     camera/VTX (option (c) in §4) on band-edge channels away from the scouts. Analog degrades
     gracefully and still gives the live feed and the alignment view. This is [+BOM].

### 5.2 How many USB capture cards can one laptop take?

- **Bandwidth:** a typical HDMI-to-USB capture card is a USB 2.0 UVC device sending MJPEG. At
  720p30 it needs about 30–60 Mbps. A 480 Mbps USB 2.0 bus reserves isochronous bandwidth per
  camera, so **3–4 cards per bus** is the practical limit.
- **Hubs:** each powered USB 3 hub carries its own USB 2.0 bus. Two powered hubs on two different
  root ports (ideally different controllers) give **8 cards**. Many laptops route all ports through
  one controller, so the total must be bench-proved on the actual laptop.
- **Other limits:** identical cheap cards can enumerate with the same serial; pin each feed to its
  physical USB path. The setup also needs 8 VRX power supplies and 8 HDMI cables.
- **Recommendation:** capture at **720p30 MJPEG**, 2 powered hubs × 4 cards, telemetry on a
  separate port, and a laptop with ≥ 2 USB controllers and an RTX-class GPU.

### 5.3 End-to-end latency of ground-side detection

| Stage | Estimate |
|---|---:|
| Walksnail link (camera to VRX) | ~35 ms |
| VRX HDMI output | 10–20 ms |
| USB capture + MJPEG decode | 40–70 ms |
| Detector (YOLOv8n 640 px, laptop GPU, batched over 8 feeds) | 15–30 ms |
| Geotag + Survivor DB update | ~5 ms |
| **Glass to confirmed geotag** | **≈ 100–160 ms** |

- **Throughput:** 8 feeds × 8–10 detections/s ≈ 80 inferences/s, well inside an RTX-class laptop
  GPU. A CPU-only laptop cannot do it, so the GPU is a hard requirement.
- **Effect on geotag:** latency itself does not move the tag, because the tag uses the frame time
  minus the calibrated delay, not the processing time. Only the **jitter** (±20 ms ≈ 0.15 m at
  7 m/s) adds error.
- **Effect on the drop:** the alignment loop runs at hover with ~150 ms delay. Gentle gains and a
  settle check before release make this stable.

### 5.4 Fallback if one laptop is not enough, and the single-GCS flag

- **Fallback:** a second, headless **capture/inference box** (a mini-PC or second laptop with its
  lid closed) takes 4 of the capture cards, runs the detector, and sends frames and detections to
  the main GCS over a wired Ethernet cable. It has no operator UI and sends no commands.
- **Single-GCS flag (Rule 8.13 and scoring row "Single GCS 50"):** the rule asks for "a single
  Ground Control Station and a unified operator interface". A headless box feeding the one UI is
  **arguably compliant** (one operator, one screen, one MAVLink master), but the rule text does not
  settle it. **Recommendation:** present it as one GCS rack (laptop + capture box in one case), show
  all 8 feeds only on the main UI, and **confirm with the organisers in writing before relying on it.**

### 5.5 Risk register for the no-companion design

| Risk | Recommendation |
|---|---|
| Ground-side detection latency | ≈ 100–160 ms. Tag with frame time, not processing time; require ≥ 3 frames; GPU laptop mandatory. |
| 8 video channels | Below 8 clean in practice. Bench-test first; scouts get the clean channels; analog fallback for deliverers (§5.1). |
| 8 USB capture cards | 720p MJPEG, 2 powered hubs × 4 on separate root ports; capture box as fallback (§5.2, §5.4). |
| Geotag accuracy without onboard sync | Stream `GLOBAL_POSITION_INT`, `ATTITUDE` and `DISTANCE_SENSOR` at 20–50 Hz and interpolate at frame time minus a per-chain delay (LED-blink calibration at setup, drift check every 10 s). Backup: OSD OCR (D13, [09b](09b-frame-sync.md)). Expected ≈ 1.4 m per frame on BOM GNSS, ≈ 0.5 m with RTK [+BOM]. |
| Walksnail VRX HDMI may not carry the OSD | Week-1 bench test. If absent, the backup path is dropped and the primary path plus the LED heartbeat stands alone. |
| Deliverers without cameras | Not acceptable: Rule 8.14 requires a feed from each drone, and D8 needs the image. Fit cameras (§4). |
| Video lost during a drop | Hold at 6 m for up to 5 s, then drop on GNSS only (Zone B/C) rather than lose the kit; log it. |
| Lost telemetry | ArduCopter GCS failsafe → RTL after 10 s; scouts continue their uploaded AUTO sector first. |

## 6. Weight budget (combined AUW ≤ 25 kg, 8 airframes)

From BOM-level parts, using the design-note allocations (`preliminary_design.html`). Replace with
scale readings as parts arrive.

| Item (g) | Scout R02-S | Deliverer R02-D (2 bays) |
|---|---:|---:|
| 480 mm frame, landing gear, CF-ABS covers (team-made) | 300 | 300 |
| 4 × 2808-class motors + 4 × 8 in props | 260 | 260 |
| Cube/Pixhawk + vibration mount, 4 × 6S ESC, power module, Radiolink GNSS + mast, RC receiver, MAVLink telemetry radio | 250 | 250 |
| Walksnail Avatar Ascent Lite camera/VTX + antenna + downward mount | 40 | 40 |
| Payload bay(s): door, servo latch, release sensor, safety lock (65 g each) | 65 (1) | 130 (2) |
| Harness, servo regulator, calibration LED [+BOM, ~3 g] | 100 | 100 |
| 6S 5000 mAh LiPo | 750 | 750 |
| **Dry mass** | **1,765** | **1,830** |
| Kits (200 g each) | 200 (1) | 400 (2) |
| **Take-off mass** | **1,965** | **2,230** |

| Fleet | Count × mass | Total |
|---|---|---:|
| Scouts S1–S5 | 5 × 1.965 kg | 9.83 kg |
| Deliverers D1, D3 (2 kits) | 2 × 2.230 kg | 4.46 kg |
| Deliverer D2 (1 kit, 2 bays) | 1 × 2.030 kg | 2.03 kg |
| **Fleet AUW** | 8 drones, 10 kits | **16.32 kg** |
| Limit | | 25.00 kg |
| **Margin** | | **8.68 kg (35 %)** |

- **Ground equipment does not count** toward AUW: VRXs, capture cards, laptop, RTK base, radios.
- **Margin use, in order:** RTK rover modules [+BOM] (+0.32 kg fleet), 11th kit in D2 (+0.2 kg),
  6000 mAh packs if endurance tests demand it (+~0.12 kg per drone). Even all three stay under
  18 kg.
- The design-note review threshold of 2.4 kg per drone still holds for every drone.

## 7. Endurance check (6S 5000 mAh, 8 in props)

| | Scout (1.97 kg) | Deliverer (2.23 kg) |
|---|---:|---:|
| Average power incl. forward flight and wind (design notes: 355 W ceiling for 15 min) | ≈ 340 W | ≈ 400 W |
| Usable energy (111 Wh, 80 %) | 89 Wh | 89 Wh |
| Available flight time | ≈ 15.5 min | ≈ 13.3 min |
| Planned flight time (§8) | ≈ 6 min | ≈ 8.5 min |
| **Margin** | **≈ 60 %** | **≈ 35 %** |

- **Low-battery failsafe:** RTL at 30 %, land at 20 % (see [11-failsafe](11-failsafe.md)).
- No onboard computer means ~8–10 W less per drone than v0.2, which partly offsets the smaller
  8 in props.

## 8. Time budget (fast bonus needs mission ≤ 15:00)

Setup (5 min allowed, outside the mission clock):

| Step | Time |
|---|---:|
| Place 8 drones, power on, 8 VRXs + capture cards already wired to the GCS | 1:15 |
| Load boundary, auto-plan 5 sectors + staging | 0:30 |
| Upload and read back missions, fences, params (8 drones over MAVLink) | 0:45 |
| Automatic preflight: GNSS, battery, telemetry, 8 video feeds live, latch sensors, video-delay calibration | 1:20 |
| **Total / reserve** | **3:50 / 1:10** |

Mission (T0 = START):

| Phase | Scouts | Deliverers | Cumulative |
|---|---|---|---:|
| Staggered take-off (8 drones, 5 s apart) and transit | 1:00 | to staging by T+1:00 | T+1:00 |
| Sector search, including the first-find drop (~40 s) | 3:00 | standby; first task ~T+2:30 | T+4:00 |
| Remaining drops (≤ 5 survivors over 3 deliverers, ~60 s each incl. alignment) | RTL from T+4:00 | 2 rounds → done ~T+5:30 | T+5:30 |
| RTL and sequenced landing (scouts first, then deliverers) | landed ~T+6:00 | landed ~T+9:00 | **T+9:00** |
| Bonus guard / automatic recall | | | T+12:00 / T+14:00 |
| **Margin to the fast-bonus limit** | | | **6:00** |

See [05-mission-timeline](05-mission-timeline.md) for the Gantt view.

## 9. Business and indigenisation hooks

- **Indigenisation:** the airframe, payload bays, latches, harness and all mission software
  (planner, detector, geotagger, allocator, GCS) are designed in-house. With no onboard computer,
  the "intelligence" of the system is entirely Indian-built ground software.
- **Product story:** cheap, simple drones (flight controller + camera + bay) and a smart ground
  station. That maps directly onto NDRF / SDRF operations:
  - drones are low-cost, easy to repair and replace in volume;
  - the GCS can be upgraded (better models, more feeds) without touching the fleet;
  - it works fully offline with one operator.
- **Cost story:** one airframe and avionics stack for both roles; no companion or AI accelerator
  per drone. The expensive compute (one GPU laptop) is bought once.

## 10. Top risks (summary)

| Risk | Effect | Mitigation |
|---|---|---|
| 8 simultaneous HD video links | Lost feeds → missed detections, Rule 8.14 | §5.1 bench test; analog fallback for deliverers |
| 8 capture cards on one laptop | Feeds drop out | §5.2 hub plan; §5.4 capture box (confirm single-GCS) |
| Non-RTK geotag error | Tags off by 1.5–2.5 m | Slow confirm pass, ≥ 3 frames, RTK [+BOM] |
| Pad congestion with 8 drones, non-RTK | −10 per drone outside the pad, collision risk | Landing sequenced in pairs into marked slots, scouts first; RTK [+BOM] |
| No spare kit | A misdrop costs 20 pts | Video-aligned drop; never drop on an unconfirmed candidate; optional 11th kit |
| False positives (people at the field edge, judges) | Wasted kits, wrong tags | ≥ 3-frame confirmation; tags only inside the boundary |
| Build time for 8 drones | Fewer drones on the day | Shared airframe; 4 scouts + 2 deliverers still cover the field inside the bonus time |
