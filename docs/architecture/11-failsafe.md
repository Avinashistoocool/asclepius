# 11 · Failsafe state machine

**Design-review row 9:** Fail-Safe Features & Safety (15) · **Rule 8.19:** RTH, link loss, low battery, geofence, abort

Layered: ArduCopter failsafes on each drone work on their own (the GCS or a radio can die); the
GCS Safety Supervisor adds fleet-level rules on top.

```mermaid
stateDiagram-v2
  [*] --> Nominal
  Nominal --> VideoLost: no video 2 s
  VideoLost --> Nominal: video back
  VideoLost --> RTL: still lost after 20 s
  Nominal --> TelemLost: no GCS heartbeat
  TelemLost --> Nominal: link back < 10 s
  TelemLost --> RTL: 10 s, FC GCS failsafe
  Nominal --> RTL: battery reserve hit
  Nominal --> RTL: RECALL or T+14:00
  Nominal --> FenceBreach: inner fence crossed
  FenceBreach --> RTL: ArduCopter fence action
  Nominal --> Land: GNSS / EKF lost or critical battery
  RTL --> Land: over own slot
  Nominal --> Abort: operator ABORT
  RTL --> Abort: operator ABORT
  Abort --> Land: LAND in place
  Land --> [*]
```

| Trigger | Detected by | Action | Params / notes |
|---|---|---|---|
| Video lost (2 s) | GCS capture worker | Hold drops for that drone; scout keeps flying AUTO; re-fly the missed lanes later | If lost > 20 s, RTL (Rule 8.14 feed) |
| Telemetry lost (10 s) | FC (`FS_GCS_ENABLE`, `FS_GCS_TIMEOUT`) | RTL | GCS marks the drone lost and re-queues its tasks |
| GCS laptop crash | FC (no GCS heartbeat) | RTL after 10 s | Restarted GCS re-attaches to the router |
| Low battery | FC (`BATT_LOW_*`) + GCS energy model | RTL | GCS RTLs earlier if energy-to-home + 30 % > remaining |
| Critical battery | FC (`BATT_CRT_*`) | LAND | Last resort |
| Inner fence crossed | FC (`FENCE_*`, action RTL) | RTL | Fence 8 m inside the boundary absorbs GNSS error |
| GNSS / EKF lost | FC EKF failsafe | LAND | |
| Mission clock T+14:00 | GCS | RECALL all | Protects fast bonus and 30 min limit |
| Drone-to-drone < 8 m | GCS deconfliction | Lower-priority drone holds | Backed by altitude layers |
| RECALL (operator) | GCS → MAVLink | All RTL | Allowed input, no penalty |
| ABORT (operator) | GCS → MAVLink | All LAND in place | Allowed input, no penalty |
| Safety pilot (RC) | RC transmitter | Mode switch to LAND / RTL | Emergency only; counts as manual intervention |

- **Landing:** each drone returns to its own marked slot on the 12 × 12 ft pad on its own altitude
  layer; final descents are sequenced in pairs by the Supervisor. RTK **[+BOM]** makes this
  repeatable; without it, the slots are spaced for ±1 m GNSS error.
- **Payload safety:** the release is only sent in the Deliver state; ground safety locks stay in
  until preflight.

Rendered: [SVG](svg/11-failsafe.svg) · [PNG](png/11-failsafe.png)
