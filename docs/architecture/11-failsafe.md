# 11 · Failsafe state machine

**Design-review row 9:** Fail-Safe Features & Safety (15) · **Rule 8.19:** RTH, link loss, low battery, geofence, abort

Layered: ArduCopter failsafes work on their own (companion or GCS can die); the GCS Safety
Supervisor adds fleet-level rules on top.

```mermaid
stateDiagram-v2
  [*] --> Nominal
  Nominal --> MeshLost: no mesh 3 s
  MeshLost --> Nominal: mesh back
  MeshLost --> RTL: no link at all 10 s
  Nominal --> RTL: battery reserve hit
  Nominal --> RTL: RECALL (both links)
  Nominal --> RTL: T+14:00 or companion dead
  Nominal --> FenceBreach: inner fence crossed
  FenceBreach --> RTL: ArduCopter fence action
  Nominal --> Land: GNSS lost or critical battery
  RTL --> Land: over own slot
  Nominal --> Abort: operator ABORT
  RTL --> Abort: operator ABORT
  Abort --> Land: LAND in place
  Land --> [*]
```

| Trigger | Detected by | Action | Params / notes |
|---|---|---|---|
| Mesh lost (3 s) | Agent + GCS | Finish current lane, hold drops; keep 868 MHz C2 | Detections queued and sent on reconnect |
| All links lost (10 s) | FC (`FS_GCS_ENABLE`) | RTL | 868 MHz heartbeat keeps FC GCS-failsafe clear while mesh is down |
| Low battery | FC (`BATT_LOW_*`) + GCS energy model | RTL | GCS RTLs earlier if energy-to-home + 30 % > remaining |
| Critical battery | FC (`BATT_CRT_*`) | LAND | Last resort |
| Inner fence crossed | FC (`FENCE_*`, action RTL) | RTL | Fence 8 m inside boundary, so no real breach |
| Companion dead | FC (no heartbeat) | Continue AUTO search, then RTL | ArduCopter `AUTO` keeps the uploaded mission |
| GNSS lost | FC EKF failsafe | LAND | |
| Mission clock T+14:00 | GCS | RECALL all | Protects fast bonus and 30 min limit |
| Drone-to-drone < 8 m | GCS deconfliction | Lower-priority drone holds | Backed by altitude layers |
| RECALL (operator) | both links | All RTL | Allowed input, no penalty |
| ABORT (operator) | both links | All LAND in place / motors safe | Allowed input, no penalty |

- **Landing:** each drone returns to its own RTK-surveyed slot on the 12 × 12 ft pad on its own
  altitude layer; final descents are sequenced in pairs by the Supervisor.
- **Payload safety:** bays cannot open outside Deliver state; safety pins stay in until preflight.

Rendered: [SVG](svg/11-failsafe.svg) · [PNG](png/11-failsafe.png)
