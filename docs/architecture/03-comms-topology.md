# 03 · Communications topology (8 drones)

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

  S["Scouts S1 … S5"]
  D["Deliverers D1 … D3"]

  GN <==>|IP mesh: MAVLink 2, H.264, tasks, RTCM| S & D
  S <-.->|mesh relay| D
  G868 -.->|heartbeat, RECALL, ABORT| S & D
```

| Link | Carries | Rate per drone | Notes |
|---|---|---|---|
| IP mesh (primary) | MAVLink 2 (UDP), DETECTION / TASK messages, RTCM, H.264 video 640×360 @ 15 fps | ~1 Mbps | 8 nodes ≈ 8 Mbps, well under mesh capacity; drones relay for each other |
| 868 MHz (backup) | MAVLink heartbeat, mode commands (RTL, LAND), RTCM fallback | ~2 kbps | Independent of the mesh and companion; talks straight to the FC. 8 nodes at 1 Hz fit in the multipoint TDM slots |
| RTK base → GCS | RTCM 3 corrections | ~1 kbps | Local base on the pad edge; no NTRIP, no internet |

- **Single network, single GCS:** drones are addressed by `SYSID_THISMAV` (scouts 1–5,
  deliverers 6–8, as in `swarm_lab/dashboard.py`), so one laptop sees and commands the whole fleet.
- **Bands:** 2.4 GHz and 865–867 MHz are licence-exempt in India. Video rides the mesh, so no
  separate 5.8 GHz VTX is needed (the Ascent HD kit stays a bench-test fallback only).
- **Staging point helps the mesh:** the deliverers loiter over the field centre, so they also act as
  mesh relays for scouts in the far sectors.
- **Recall works with the mesh down:** RECALL / ABORT is sent on both links at once.

Rendered: [SVG](svg/03-comms-topology.svg) · [PNG](png/03-comms-topology.png)
