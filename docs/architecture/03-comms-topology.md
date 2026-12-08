# 03 · Communications topology (8 drones)

**Design-review rows 2, 8, 9:** architecture, GCS reporting, fail-safe · **Rule 8.17:** no external network

Each drone has three radio links, all local: MAVLink telemetry, a Walksnail video downlink and
an RC link for the safety pilot. Optional RTK corrections ride the telemetry link **[+BOM]**.

```mermaid
flowchart TB
  subgraph GS["Ground station (pad edge, one GCS)"]
    LAP["GCS laptop<br/>Mission Manager + UI"]
    HUB["2 × powered USB hubs"]
    CAP["8 × USB capture card"]
    VRX["8 × Walksnail VRX<br/>spaced antennas"]
    GTEL["MAVLink ground radio<br/>multipoint, SYSID 1-8"]
    BASE["RTK base [+BOM]"]
    BTN["Hardware<br/>RECALL / ABORT"]
    RCTX["RC transmitter<br/>safety pilot"]
  end

  VRX -->|HDMI| CAP --> HUB -->|USB| LAP
  GTEL <-->|USB| LAP
  BASE -.->|RTCM| LAP
  BTN -->|USB| LAP

  S["Scouts S1 … S5"]
  D["Deliverers D1 … D3"]

  GTEL <==>|MAVLink 2: telemetry up,<br/>missions, GUIDED, DO_SET_SERVO down| S & D
  S & D ==>|5.8 GHz Walksnail video,<br/>one channel per drone| VRX
  RCTX -.->|RC, safety only| S & D
```

| Link | Carries | Rate per drone | Notes |
|---|---|---|---|
| MAVLink telemetry (primary C2) | Up: `GLOBAL_POSITION_INT`, `ATTITUDE`, `DISTANCE_SENSOR` / AGL, battery, heartbeat. Down: mission upload, GUIDED targets, `DO_SET_SERVO`, RTL / LAND, optional RTCM | ~10–20 kbps | Recommended: one multipoint network, one ground USB port, `SYSID` 1–5 scouts, 6–8 deliverers |
| Walksnail video (×8) | 720p H.265 from the **Walksnail Avatar Ascent Lite** | ~20–40 MHz occupied each | 5.725–5.875 GHz licence-free in India; fitting 8 clean channels is the top comms risk (ARCHITECTURE.md §5.1) |
| RC | Stick inputs for the safety pilot | — | Never used during the mission (−50); FC RC failsafe disabled so that RC loss does not trigger RTL by itself |
| RTK corrections [+BOM] | RTCM 3 from a local base | ~1 kbps | Injected via MAVLink `GPS_RTCM_DATA`; no NTRIP or internet |

- **Single network, single GCS:** all telemetry arrives at one MAVLink router on the laptop, and
  all video at the same laptop, so one UI shows and commands the whole fleet.
- **Channel plan:** scouts get the cleanest, widest-spaced channels; deliverers take the rest
  (or the analog fallback). Ground VRX antennas are spaced ≥ 1 m apart.
- **USB plan:** 8 capture cards across 2 powered hubs on separate root ports; telemetry radio and
  the RECALL / ABORT box on their own ports (ARCHITECTURE.md §5.2).
- **Recall:** RECALL / ABORT is a MAVLink command to all 8 SYSIDs. If telemetry is lost, the FC's
  own GCS failsafe performs RTL after 10 s.

Rendered: [SVG](svg/03-comms-topology.svg) · [PNG](png/03-comms-topology.png)
