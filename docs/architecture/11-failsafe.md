# 11 · Failsafe state machine

**Design-review row 9:** Fail-Safe Features & Safety (15) · **Rule 8.19:** RTH, link loss, low battery, geofence, abort

Failsafes work in two layers:
- **On each drone:** ArduCopter's failsafes act on their own, so the drone stays safe if the GCS
  laptop or a radio dies.
- **On the GCS:** **Vishnu (safety)** adds fleet-level rules on top. **Vishnu (root)** keeps the
  SANJEEVANI processes alive.

The guiding rule (C3, C12): **losing video or the GCS link alone does not end a sortie.** The drone
continues its uploaded AUTO mission. Only real flight hazards trigger RTL or LAND.

```mermaid
stateDiagram-v2
  [*] --> Nominal
  Nominal --> VideoLost: no frames 2 s
  VideoLost --> Nominal: video back
  note right of VideoLost: continue AUTO, alert,\nsector marked unseen → re-sweep
  Nominal --> TelemLost: no GCS heartbeat
  TelemLost --> Nominal: link back
  note right of TelemLost: FS_OPTIONS: continue AUTO,\nRTL at mission end
  Nominal --> RTL: battery reserve hit
  Nominal --> RTL: RECALL or T+14:00
  Nominal --> FenceBreach: FC fence (3–4 m inset)
  FenceBreach --> RTL: ArduCopter fence action
  Nominal --> Land: GNSS / EKF lost, critical battery, RC failsafe
  RTL --> Landing: staggered RTL_ALT, queue
  Landing --> Land: Vishnu clears this drone
  Nominal --> Abort: operator ABORT
  RTL --> Abort: operator ABORT
  Abort --> Land: LAND in place
  Land --> [*]
```

| Trigger | Detected by | Action | Params / notes |
|---|---|---|---|
| Video lost (2 s) | Garuda capture process → Vishnu (safety) | **Continue AUTO** (C12): hold any drop on that drone, alert in Sanjaya, mark the sector unseen for a re-sweep | During drop alignment: 10 s timeout, then release at the best position (diagram 10) |
| Telemetry lost | FC (`FS_GCS_ENABLE` on, `FS_OPTIONS` continue in AUTO) | **Continue AUTO**, RTL at mission end | Brahma marks the drone stale and Dhanvantari re-solves its open tasks |
| A SANJEEVANI process crashes | Vishnu (root) heartbeat | Auto-restart within 1 s from the Brahma journal (C4) | Drones unaffected; **no operator restart** (−50) |
| Whole GCS laptop down | FC (no GCS heartbeat) | Same as telemetry lost: finish AUTO, then RTL | |
| Low battery | FC (`BATT_LOW_*`) + Vishnu energy model | RTL | Vishnu RTLs earlier if energy-to-home + 30 % > remaining |
| Critical battery | FC (`BATT_CRT_*`) | LAND | Last resort |
| Fence crossed | FC (`FENCE_*`, action RTL) | RTL | FC fence **3–4 m** inside the boundary (C10); missions keep an **8 m** planner keep-out, so the FC fence is never touched in normal flight |
| GNSS / EKF lost | FC EKF failsafe | LAND | |
| RC lost (safety link) | FC (`FS_THR_ENABLE` on, C3) | LAND / RTL per param | Enabled, so a dead safety link is never ignored |
| Mission clock T+14:00 | Vishnu (safety) | RECALL all | Protects the fast bonus and the 30 min limit |
| Drone-to-drone < 8 m | Vishnu deconfliction | Lower-priority drone holds | Backed by altitude layers |
| RECALL (operator) | Sanjaya → Vishnu → Narada | All RTL, staggered | Allowed input, no penalty |
| ABORT (operator) | Sanjaya → Vishnu → Narada | All LAND in place | Allowed input, no penalty |
| Safety pilot (RC) | RC transmitter | Mode switch to LAND / RTL | Emergency only; counts as manual intervention |

- **Landing (C11):**
  - Each drone returns on its own `RTL_ALT` layer, 3 m apart.
  - Vishnu's landing sequencer lets **one drone at a time** descend onto the 12 × 12 ft pad. The
    lowest battery goes first.
  - The rest loiter on their layers until cleared.
  - RTK **[+BOM]** makes the touchdown point repeatable. Without it, the queue absorbs ±1 m of
    GNSS error.
- **Payload safety:** the release is only sent in the Deliver state, and the ground safety locks stay
  in until preflight.

Rendered: [SVG](svg/11-failsafe.svg) · [PNG](png/11-failsafe.png)
