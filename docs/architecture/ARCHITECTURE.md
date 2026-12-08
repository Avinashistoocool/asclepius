# Asclepius RescueSwarm: System Architecture (NIDAR 2026-27, Track 1 / PS1)

Status: **v0.2 architecture baseline** (design only, no flight code yet).
- v0.2 moves to the team's **5 + 3 fleet**: 5 scouts with a camera and 1 kit each, and
  3 deliverers carrying 2, 1 and 2 kits.
- Open decisions are listed in §4 with recommendations, so work can continue without waiting on them.

## 1. Chosen architecture in one paragraph

A swarm of **8 in-house Asclepius R02 quads of two types**, all sharing one airframe,
powertrain, flight controller and radio fit.
- **5 scouts (R02-S):** each has a 12 MP search camera, an **onboard person detector**
  (RPi 5 + Hailo-8L) and **1 kit**. Each scout searches its own sector and drops its kit on its
  first confirmed find.
- **3 deliverers (R02-D):** they carry **2, 1 and 2 kits** (10 kits in total) and a light
  downward camera. They wait at a central staging point and deliver to every other survivor.
- **Single GCS laptop:** runs the Mission Manager and is the only operator screen. It plans
  5 sectors from the boundary file, fuses all detections into one survivor list, and gives each
  remaining drop to the cheapest drone with a kit.
- **Comms:** a **2.4 GHz IP mesh** (MAVLink, video, tasks), with an **independent 868 MHz MAVLink
  link** for heartbeat and recall.
- **Positioning:** an **RTK base on the pad** gives cm-level positions for geotagging, drops and
  landing inside the 12 × 12 ft pad.
- **Failsafes:** all run in ArduCopter on each drone and do not depend on the GCS.
- **Companion software:** a plain Python agent using pymavlink (no ROS; see D12).

![System overview](png/01-system-overview.png)

## 2. Diagram index (mapped to the scoring rows)

| # | Diagram | Design-review row (pts) | Flight score it protects |
|---|---|---|---|
| 01 | [System overview](01-system-overview.md) | Overall architecture (20) | all |
| 02a | [Scout hardware](02a-scout-hardware.md) | Drone design & indigenisation (20), Detection (30) | detect + geotag 250 |
| 02b | [Deliverer hardware](02b-deliverer-hardware.md) | Drone design & indigenisation (20), Payload (25) | drop accuracy 200 |
| 03 | [Comms topology](03-comms-topology.md) | Overall architecture (20), Failsafe (15) | single GCS 50, no manual-input penalty |
| 04 | [Software / autonomy stack](04-software-stack.md) | Overall architecture (20), Autonomy (30) | all |
| 05 | [Mission timeline](05-mission-timeline.md) | Autonomy & time efficiency (30) | fast bonus 50 |
| 06 | [Drone state machine](06-drone-state-machine.md) | Autonomy & time efficiency (30) | no manual-input penalty |
| 07 | [Area division](07-area-division.md) | Collaboration & task allocation (30) | multi-drone 50, geofence penalties |
| 08 | [Task allocation](08-task-allocation.md) | Collaboration & task allocation (30) | drops 200, fast bonus 50 |
| 09 | [Detection & geotag](09-detection-geotag.md) | Detection & geotag accuracy (30) | detect + geotag 250 |
| 10 | [Delivery sequence](10-delivery-sequence.md) | Payload drop accuracy (25) | drops 200 (Zone A) |
| 11 | [Failsafe](11-failsafe.md) | Failsafe & safety (15) | crash / fence / pad penalties |
| 12 | [GCS UI](12-gcs-ui.md) | GCS (20) | single GCS 50 |

Rendered images: [`svg/`](svg/) and [`png/`](png/).

## 3. Key decisions and rationale

| # | Decision | Rationale tied to the rules |
|---|---|---|
| D1 | **5 scouts (camera + 1 kit) + 3 deliverers (2 / 1 / 2 kits) = 8 drones, 10 kits** (team decision; replaces v0.1's 6 identical drones) | **Coverage:** 5 parallel searchers finish 10 ha in about 3 min. **Speed:** every scout drops its own kit on its first find, with no transit, so up to 5 kits land during the search. **Light scouts:** carrying 1 kit keeps them fast and long-endurance. **Deliverers:** they wait centrally, so any survivor is ≤ ~200 m away. **Rules:** 8 drones clearly show collaboration for multi-drone 50 and the collaboration row (30). The same airframe for both roles keeps one spare pool. |
| D2 | **Onboard detection, central fusion and allocation** | Detection does not depend on video link quality, and only small detection messages cross the mesh. Central fusion gives one survivor list, so there are no duplicate tags or drops (geotag 250, drops 200). Fallback: GCS inference on the video stream. |
| D3 | **ArduCopter on a non-Chinese FC (ARKV6X)** | Mature RTL, fence, battery and GCS-loss failsafes cover Rule 8.19 on the drone. Reuses `swarm_lab/ardupilot_export.py`. Helps the indigenisation row. |
| D4 | **RTK GNSS + LiDAR AGL on every drone** | Geotag error ≈ 0.3 m fused and drop error ≈ 0.3 m RSS: inside Zone A (≤ 1 m = 20 pts). Repeatable landing inside the pad (−10 per drone otherwise), which matters more with 8 drones. |
| D5 | **Scout search at 25 m, 30 m effective swath, 7 m/s, 2 m stagger; deliverers on 35–39 m layers** | About 95 s of sweeping per scout. Each survivor is seen in ≥ 3 frames. Deliverers never share an altitude with a searching scout. |
| D6 | **Inner fence 8 m inside the boundary plus an FC fence** | The planner never routes near the edge. The FC fence is a second, independent layer (−20 per breach, −20 more for a repeat). |
| D7 | **Finder drops first; remaining drops go to the min-cost drone with a kit, with ACK** | Zero-transit first drops. Deliverers win most remaining tasks, but an idle scout with an unused kit can take a nearby one. A missed ACK re-queues the task in 2 s. |
| D8 | **Visual-aligned drop: aim 0.7 m off the survivor, release at 4 m AGL** | Stays in Zone A without risk of hitting the person. The camera removes the remaining geotag error before release. |
| D9 | **Operator controls lock after START, leaving only RECALL / ABORT** | Any other input costs −50. The UI cannot produce a penalised action. |
| D10 | **Automatic recall at T+14:00, bonus guard at T+12:00** | Protects the 50-point fast bonus. |
| D11 | **No internet, cellular or cloud anywhere in the loop** | Required by the rules. Offline map tiles; all compute is on the laptop and the drones. |
| D12 | **No ROS: a plain Python agent + pymavlink on the companion; MAVLink 2 over UDP to the GCS** | See the trade-off below. |

**D12 trade-off: ROS 2 vs a plain MAVLink agent on the companion**

| | ROS 2 (+ MAVROS or the micro-ROS bridge) | Python agent + pymavlink (chosen) |
|---|---|---|
| Fit with ArduCopter | MAVROS bridge, or DDS via the ArduPilot DDS interface | ArduCopter speaks MAVLink natively |
| Fit with the existing code | Would need rewriting into ROS nodes | `swarm_lab/` and `Fleet_manager.py` are already Python + MAVLink |
| Multi-drone traffic over the mesh | DDS discovery across 8 nodes on a lossy radio mesh needs tuning (domain IDs, discovery servers, QoS) | One UDP MAVLink stream per drone, routed by `SYSID_THISMAV` |
| Load on the RPi 5 | Extra RAM/CPU for the middleware, competing with the detector | Small; the agent is a few threads |
| Setup and debugging time | Slower builds, more moving parts on the day | Fast to iterate; logs read in Mission Planner |
| What we give up | rviz, rosbag, Nav2 and the SLAM ecosystem (not needed: GNSS field, no obstacles) | Write our own small task protocol (DETECTION / TASK / ACK as MAVLink messages) |

The rules ask for autonomy and a single GCS, not for ROS. The plain MAVLink path is the shortest
and most reliable route with 8 drones on one radio mesh. ROS 2 can still be used on the bench for
simulation and log replay without being in the flight path.

## 4. Open decisions (with recommendation)

| Topic | Options | Recommendation | Decide by |
|---|---|---|---|
| **Downward camera on the deliverers** | (a) Pi Camera 3 + CPU alignment · (b) no camera, GNSS-only drop · (c) full scout camera + Hailo | **(a) Fit the camera.** Rule 8.14 requires a live camera feed from every drone, so (b) risks the single-GCS 50 and the GCS row (20). It also improves the drop from ≈ 0.5 m to ≈ 0.3 m RSS, which protects Zone A in wind. The cost is only ~40 g and ~3 W per deliverer. (c) adds weight without benefit. | Before the deliverer CAD freeze |
| Companion on the deliverers | RPi 5 · RPi 5 + Hailo · RPi Zero 2 W | **RPi 5** (same image as the scouts, no Hailo). Add Hailo only if the CPU alignment runs below 5 FPS. | After the bench FPS test |
| Scout companion | RPi 5 + Hailo-8L · Jetson Orin Nano · GCS-only inference | **RPi 5 + Hailo-8L**: light, ~8 W, non-Chinese. Orin Nano if the detector needs more TOPS. | After the bench FPS test |
| Mesh radio | Doodle Labs Mesh Rider · Microhard pMDDL · Indian SDR mesh | **Doodle Labs** for v1; an Indian vendor if one passes range tests with 8 nodes. | After the range test |
| Backup radio | RFD868x · SiK 868 | **RFD868x** multipoint (8 nodes). | With the mesh |
| Propulsion | 8 in vs 10 in props, 6S | **10 in**, 6S 6000 mAh on both types; see §6. | After the thrust-stand test |
| Scout camera shutter | Pi Camera 3 Wide (rolling) · global-shutter module | **Pi Camera 3 Wide** first. | After the first flight logs |
| Flight controller | ARKV6X · CubeOrange+ · Pixhawk 6C | **ARKV6X** (non-Chinese, FMUv6X). | Before ordering |
| Spare kit | 10 kits exactly · put a 2nd kit on D2 (2 / 2 / 2 = 11) | **Keep 2 / 1 / 2 as decided**, but design D2's empty bay so it can take an 11th kit if a misdrop margin is wanted. | After the drop tests |

## 5. Weight budget (combined AUW ≤ 25 kg, 8 airframes)

Estimates; replace them with scale readings.

| Item (g) | Scout R02-S | Deliverer R02-D (2 kits) |
|---|---:|---:|
| Frame, arms, landing gear (in-house) | 440 | 440 |
| Payload bays + latches (in-house), 80 g each | 80 (1) | 160 (2) |
| 4 × motors (6S, 10 in class) | 420 | 420 |
| ESCs (4-in-1) + power module + PDB + wiring | 180 | 180 |
| 4 × 10 in props | 50 | 50 |
| Battery 6S 6000 mAh | 830 | 830 |
| FC + RTK GNSS/compass + LiDAR | 170 | 170 |
| Companion + camera | 140 (RPi 5 + Hailo + 12 MP) | 100 (RPi 5 + camera) |
| Mesh radio + 868 MHz radio + antennas | 90 | 90 |
| **Dry mass** | **2400** | **2440** |
| Kits (200 g each) | 200 (1) | 400 (2) |
| **Take-off mass** | **2600** | **2840** |

| Fleet | Count × mass | Total |
|---|---|---:|
| Scouts | 5 × 2.60 kg | 13.00 kg |
| Deliverers D1, D3 (2 kits) | 2 × 2.84 kg | 5.68 kg |
| Deliverer D2 (1 kit) | 1 × 2.64 kg | 2.64 kg |
| **Fleet AUW** | 8 drones, 10 kits | **21.32 kg** |
| Limit | | 25.00 kg |
| **Margin** | | **3.68 kg (15 %)** |

**The margin is tight: about 460 g per drone.** Rules for the build:
- Weigh every subsystem as it arrives, and keep this table as a tracked budget.
- If the margin falls below 1.5 kg, first fit 5000 mAh packs on the scouts. Their flight is
  ~6 min (saves ~140 g each, 0.7 kg in total).
- Then drop the deliverers' second-bay hardware where it is not loaded (D2: −80 g).
- Do **not** cut the deliverer camera (see §4).

## 6. Endurance check

| | Scout (2.60 kg) | Deliverer (2.84 kg) |
|---|---:|---:|
| Hover power at ~8.5 g/W on 10 in + avionics | ≈ 330 W | ≈ 355 W |
| Usable energy (6S 6000 mAh, 80 %) | 107 Wh | 107 Wh |
| Hover time / usable with +15 % for forward flight and wind | ≈ 19 / 16.5 min | ≈ 18 / 15.5 min |
| Planned flight time (§7) | ≈ 6 min | ≈ 8 min |
| **Margin** | **> 60 %** | **≈ 50 %** |

- **Low-battery failsafe:** RTL at 30 %, land at 20 % (see [11-failsafe](11-failsafe.md)).
- **On 8 in props** hover power rises 15–20 %. That is still flyable, but it cuts the deliverer
  margin, which is why 10 in is the recommendation.

## 7. Time budget (fast bonus needs mission ≤ 15:00)

Setup (5 min allowed, outside the mission clock):

| Step | Time |
|---|---:|
| Place 8 drones, power on, RTK base on | 1:15 |
| Load boundary, auto-plan 5 sectors + staging | 0:30 |
| Upload and read back missions and fences (8 drones in parallel) | 0:45 |
| Automatic preflight checks, safety pins out | 1:20 |
| **Total / reserve** | **3:50 / 1:10** |

Mission (T0 = START):

| Phase | Scouts | Deliverers | Cumulative |
|---|---|---|---:|
| Staggered take-off (8 drones at 5 s intervals) and transit | 1:00 | to staging by T+1:00 | T+1:00 |
| Sector search, including the first-find drop (~40 s) | 3:00 | standby; first task ~T+2:30 | T+4:00 |
| Remaining drops (≤ 5 survivors over 3 deliverers, ~60 s each incl. transit) | RTL from T+4:00 | 2 rounds → done ~T+5:30 | T+5:30 |
| RTL and slot landing (scouts first, then deliverers) | landed ~T+6:00 | landed ~T+9:00 | **T+9:00** |
| Bonus guard / automatic recall | | | T+12:00 / T+14:00 |
| **Margin to the fast-bonus limit** | | | **6:00** |

See [05-mission-timeline](05-mission-timeline.md) for the Gantt view.

## 8. Business and indigenisation hooks

- **Indigenisation:** the airframe, payload bays, latches, PDB, mission software and GCS are
  designed in-house. Sourced avionics are non-Chinese, and an Indian mesh radio and battery packs
  are being evaluated.
- **Product story:** a scout/deliverer split maps directly onto NDRF / SDRF operations.
  - Cheap, light scouts can be sold and replaced in volume.
  - Deliverers can scale up to heavier payloads (medicine, radios, flotation) without changing
    the search fleet.
  - It works offline with one operator.
- **Cost story:** one shared airframe and avionics stack for both roles keeps the BOM and spares
  simple. The deliverer saves the Hailo accelerator and the high-resolution camera.

## 9. Top risks

| Risk | Effect | Mitigation |
|---|---|---|
| Weight margin only 15 % | Fleet over 25 kg as parts arrive | Track mass per subsystem; fallbacks in §5 |
| No spare kit (10 kits for 10 survivors) | A misdrop or lost drone costs a survivor's 20 pts | Never drop on an unconfirmed candidate; visual alignment; optional 11th kit on D2 |
| Mesh range or interference with 8 nodes | Video and tasks lost | Onboard detection, 868 MHz backup C2, deliverers at the centre act as relays |
| False positives (people at the field edge, judges) | Wasted kits, wrong tags | ≥ 3-frame confirmation, inner fence, tags only inside the boundary |
| Pad congestion with 8 drones | −10 per drone outside the pad, collision risk | Staggered RTL altitudes and timed landing slots, scouts land first |
| Build time for 8 drones | Fewer drones on the day | Shared airframe; 4 scouts + 2 deliverers still cover the field inside the bonus time |
