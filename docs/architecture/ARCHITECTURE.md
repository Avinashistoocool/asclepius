# Asclepius RescueSwarm: System Architecture (NIDAR 2026-27, Track 1 / PS1)

Status: **v0.1 architecture baseline** (design only, no flight code yet). Open decisions are
listed in §4, each with a recommendation, so work can continue without waiting on them.

## 1. Chosen architecture in one paragraph

A **homogeneous swarm of 6 in-house Asclepius R02 quads**. Every drone is both a scout and a
deliverer and carries **2 kits** (12 kits for up to 10 survivors). Each drone runs **person
detection on board** (RPi 5 + Hailo-8L) and sends compact detections plus a low-rate video
stream. A **single GCS laptop** runs the Mission Manager. It plans the sectors from the boundary
file, fuses detections into one survivor list, and **allocates each drop dynamically** to the
cheapest drone. It is also the only operator screen. Comms run over a **2.4 GHz IP mesh**
(MAVLink, video, tasks), with an **independent 868 MHz MAVLink link** for heartbeat and recall.
An **RTK base on the pad** gives cm-level positions for geotagging, drops and landing inside the
12 × 12 ft pad. All failsafes run in ArduCopter on each drone and do not depend on the GCS.

![System overview](png/01-system-overview.png)

## 2. Diagram index (mapped to the scoring rows)

| # | Diagram | Design-review row (pts) | Flight score it protects |
|---|---|---|---|
| 01 | [System overview](01-system-overview.md) | Overall architecture (20) | all |
| 02 | [Drone hardware](02-drone-hardware.md) | Drone design & indigenisation (20), Payload (25) | drop accuracy 200 |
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
| D1 | **6 identical drones, each scout and deliverer, 2 kits each** (replaces the proposal's 5 search + 3 delivery) | One design to build, tune and spare. Losing a drone loses 1/6 of the capacity, not a whole role. The nearest drone delivers with no handoff, which cuts the time to first drop. 12 kits leave 2 spares for a misdrop. Meets the ≥ 2 drones rule and earns multi-drone 50 with a clear collaboration story. |
| D2 | **Onboard detection, central fusion and allocation** | Detection does not depend on video link quality, and only small detection messages must cross the mesh. Central fusion gives one survivor list, so there are no duplicate tags or drops (geotag 250, drops 200). The GCS fallback is inference on the video stream. |
| D3 | **ArduCopter on a non-Chinese FC (ARKV6X)** | Mature RTL, fence, battery and GCS-loss failsafes cover Rule 8.19 on the drone itself. Reuses `swarm_lab/ardupilot_export.py`. Non-Chinese parts help the indigenisation row. |
| D4 | **RTK GNSS + LiDAR AGL** | Geotag error ≈ 0.3 m fused and drop error ≈ 0.3 m RSS, both well inside Zone A (≤ 1 m = 20 pts). RTK also makes landing inside the 12 × 12 ft pad repeatable (−10 per drone otherwise). |
| D5 | **Search at 25 m, 30 m effective swath, 7 m/s, 2 m altitude stagger** | About 80–120 s of sweeping per drone for 10 ha. The altitude stagger separates drones vertically during transit. Each survivor is seen in ≥ 3 frames for confirmation. |
| D6 | **Inner fence 8 m inside the boundary plus an FC fence on the boundary** | The planner never routes near the edge. The FC fence is a second, independent layer (−20 per breach, −20 more for a repeat). |
| D7 | **Makespan-balanced sectors, then insertion-cost allocation with ACK** | Balances total time including transit, which is what the fast bonus measures. The drone with the cheapest insertion wins each drop and must ACK within 2 s, otherwise the next drone gets it. |
| D8 | **Visual-servo drop: aim 0.7 m off the survivor, release at 4 m AGL** | Stays in Zone A without risk of hitting the person. The camera re-centres on the target before release, which removes the remaining GNSS and geotag error. |
| D9 | **Operator controls lock after START, leaving only RECALL / ABORT** | Any other input costs −50 (manual intervention). The UI cannot produce a penalised action. |
| D10 | **Automatic recall at T+14:00, bonus guard at T+12:00** | Protects the 50-point fast bonus and keeps the mission far from the 30-minute limit. |
| D11 | **No internet, cellular or cloud anywhere in the loop** | Required by the rules. Maps are cached offline and all compute runs on the GCS laptop and the drones. |

## 4. Open decisions (with recommendation)

| Topic | Options | Recommendation | Decide by |
|---|---|---|---|
| Drone count | 4 vs 6 (vs 8) | **6**. 4 is the fallback if the budget or build time is short (search ≈ 3 min, still well inside 15 min). | Before ordering motors |
| Companion computer | RPi 5 + Hailo-8L · Jetson Orin Nano · GCS-only inference | **RPi 5 + Hailo-8L**: light, ~8 W, non-Chinese. Orin Nano if the detector needs more TOPS. | After bench FPS test |
| Mesh radio | Doodle Labs Mesh Rider · Microhard pMDDL · Indian SDR mesh | **Doodle Labs** for v1. An Indian vendor is a plus for indigenisation if one passes range tests. | After range test |
| Backup radio | RFD868x · SiK 868 | **RFD868x** multipoint | With the mesh |
| Propulsion | 8 in (R01) vs 10 in props, 6S | **10 in**, 6S 6000 mAh. See §6. | After thrust-stand test |
| Camera | Pi Camera 3 Wide (rolling) · global-shutter module | **Pi Camera 3 Wide** first. Switch if field tests show skew. | After the first flight logs |
| Flight controller | ARKV6X · CubeOrange+ · Pixhawk 6C | **ARKV6X** (non-Chinese, FMUv6X) | Before ordering |

## 5. Weight budget (combined AUW ≤ 25 kg)

Per R02 drone with 2 kits (estimates; to be replaced by scale readings):

| Item | Mass (g) |
|---|---:|
| Frame, arms, landing gear, 2 payload bays + latches (in-house) | 520 |
| 4 × motors (6S, 10 in class) | 420 |
| ESCs (4-in-1) + power module + PDB + wiring | 180 |
| 4 × 10 in props | 50 |
| Battery 6S 6000 mAh Li-ion/LiPo | 830 |
| FC + RTK GNSS/compass + LiDAR | 170 |
| Companion RPi 5 + Hailo-8L + cooling + camera | 140 |
| Mesh radio + 868 MHz radio + antennas | 90 |
| **Drone without kits** | **2400** |
| 2 × rescue kits (200 g each) | 400 |
| **Take-off weight per drone** | **2800** |

| Fleet | Mass |
|---|---:|
| 6 × 2.8 kg | **16.8 kg** |
| Limit | 25.0 kg |
| Margin | **8.2 kg (33 %)** |

The margin covers growth during the build: each drone could grow to 4.1 kg before the fleet hits
the limit. Fallback: 4 drones = 11.2 kg.

## 6. Endurance check

- Hover power at 2.8 kg on 10 in props at ~8.5 g/W ≈ 330 W, plus ~20 W avionics ≈ **350 W**.
- Battery 6S 6000 mAh ≈ 133 Wh, 80 % usable ≈ 107 Wh, so **≈ 18 min hover**.
  At ~15 % extra for forward flight and wind, that gives **≈ 15 min usable**.
- Needed: about 9 min of flight (§7) with 2 kits on board at the start, so the **margin is about 60 %**.
- Low-battery failsafe: RTL at 30 % and land at 20 % (see [11-failsafe](11-failsafe.md)).
- On 8 in props the hover power rises by about 15–20 %, which is still flyable but cuts the margin.
  That is why 10 in is the recommendation.

## 7. Time budget (fast bonus needs mission ≤ 15:00)

Setup (5 min allowed, outside the mission clock):

| Step | Time |
|---|---:|
| Place drones, power on, RTK base on | 1:00 |
| Load boundary, auto-plan 6 sectors | 0:30 |
| Upload and read back missions and fences | 0:40 |
| Automatic preflight checks, safety pins out | 1:20 |
| **Total / reserve** | **3:30 / 1:30** |

Mission (T0 = START):

| Phase | Time | Cumulative |
|---|---:|---:|
| Staggered take-off and transit to sectors | 1:00 | T+1:00 |
| Parallel sector search (drops start once the first survivor is confirmed) | 2:30 | T+3:30 |
| Remaining kit drops (10 drops over 6 drones, ≤ 2 each) | 1:30 | T+5:00 |
| RTL and slot landing on the pad (staggered) | 3:30 | **T+8:30** |
| Bonus guard / automatic recall | — | T+12:00 / T+14:00 |
| **Margin to the fast-bonus limit** | **6:30** | T+15:00 |

See [05-mission-timeline](05-mission-timeline.md) for the Gantt view.

## 8. Business and indigenisation hooks

- **Indigenisation:** the airframe, payload bays, latches, PDB, mission software and GCS are all
  designed in-house. Sourced avionics are non-Chinese, and an Indian mesh radio and battery packs
  are being evaluated.
- **Product story:** the same architecture scales to NDRF / SDRF flood and landslide response.
  The swarm needs one operator, works offline, and its modular kit bays fit medicine, a radio or a
  flotation device.
- **Cost story:** six identical drones keep the BOM and spares simple. Unit cost and pricing go in
  the business plan.

## 9. Top risks

| Risk | Effect | Mitigation |
|---|---|---|
| Mesh range or interference at 2.4 GHz | Video and tasks lost | Onboard detection, 868 MHz backup C2, and drones finish their sector on their own |
| False positives (people at the field edge, dummies vs judges) | Wasted kits, wrong tags | ≥ 3-frame confirmation, inner fence, and the GCS shows tags only inside the boundary |
| Drop drift in wind | Zone B/C instead of A | Low release height (4 m), visual servo, wind estimate from the FC |
| Pad congestion at landing | −10 per drone outside the pad, collision risk | Staggered RTL altitudes and timed landing slots |
| Build time for 6 drones | Fewer drones on the day | Same design for all; the 4-drone plan still wins the bonus |
