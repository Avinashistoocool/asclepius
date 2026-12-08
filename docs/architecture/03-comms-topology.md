# 03 · Communications topology

**Design-review rows 2, 8, 9:** architecture, GCS reporting, fail-safe · **Rule 8.17:** no external network

```mermaid
flowchart TB
  subgraph GS["Ground station (pad edge)"]
    LAP["GCS laptop<br/>Mission Manager + UI"]
    SW["Ethernet switch"]
    GN["Mesh ground node<br/>5 m mast, 2.4 GHz"]
    G868["868 MHz ground radio<br/>multipoint master"]
    BASE["RTK base<br/>F9P survey-in"]
    BTN["Hardware<br/>RECALL / ABORT"]
  end

  LAP --- SW --- GN
  LAP ---|USB| G868
  BASE -->|USB RTCM| LAP
  BTN -->|USB| LAP

  D1["R02-1"]
  D2["R02-2"]
  D3["R02-3 … 6"]

  GN <==>|IP mesh: MAVLink 2, H.264, tasks, RTCM| D1 & D2 & D3
  D1 <-.->|mesh relay| D2
  D2 <-.->|mesh relay| D3
  G868 -.->|heartbeat, RECALL, ABORT| D1 & D2 & D3
```

| Link | Carries | Rate per drone | Notes |
|---|---|---|---|
| IP mesh (primary) | MAVLink 2 (UDP), DETECTION / TASK messages, RTCM, H.264 video 640×360 @ 15 fps | ~1 Mbps | ×6 ≈ 6 Mbps, well under mesh capacity; drones relay for each other |
| 868 MHz (backup) | MAVLink heartbeat, mode commands (RTL, LAND), RTCM fallback | ~2 kbps | Independent of mesh and companion; talks straight to the FC |
| RTK base → GCS | RTCM 3 corrections | ~1 kbps | Local base on the pad edge; no NTRIP, no internet |

- **Single network, single GCS:** drones are addressed by `SYSID_THISMAV` (as in
  `swarm_lab/dashboard.py`), so one laptop sees and commands the whole fleet.
- **Bands:** 2.4 GHz and 865–867 MHz are licence-exempt in India. Video rides the mesh, so no
  separate 5.8 GHz VTX is needed (the Ascent HD kit stays a bench-test fallback only).
- **Recall works with the mesh down:** RECALL / ABORT is sent on both links at once.

Rendered: [SVG](svg/03-comms-topology.svg) · [PNG](png/03-comms-topology.png)
