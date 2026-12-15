# 03 · Communications topology (preset 5+3, 8 drones)

**Design-review rows 2, 8, 9:** architecture, GCS reporting, fail-safe · **Rule 8.17:** no external network

Each drone has three radio links, all local:
- MAVLink telemetry;
- a video downlink: Walksnail or analog, set per drone in the fleet YAML;
- an RC link for the safety pilot.

Optional RTK corrections ride the telemetry link **[+BOM]**.

```mermaid
flowchart TB
  subgraph GS["Ground station (pad edge, one GCS)"]
    LAP["GCS laptop: SANJEEVANI<br/>Narada · Garuda · Sanjaya"]
    HUB["2 × powered USB hubs<br/>separate root ports"]
    CAP["8 × USB capture<br/>5 HDMI + 3 analog"]
    VRX["5 × Walksnail VRX<br/>one per scout"]
    ARX["3 × analog 5.8 GHz RX<br/>one per deliverer"]
    GTEL["MAVLink ground radios<br/>one per drone on a USB hub, SYSID 1–8"]
    BASE["RTK base [+BOM]"]
    RCTX["RC transmitter<br/>safety pilot"]
  end

  VRX -->|HDMI| CAP
  ARX -->|composite| CAP
  CAP --> HUB -->|USB| LAP
  GTEL <-->|USB| LAP
  BASE -.->|RTCM| LAP

  S["Scouts S1 … S5"]
  D["Deliverers D1 … D3"]

  GTEL <==>|MAVLink 2: pose 10 Hz, status 2 Hz up;<br/>missions, GUIDED, DO_SET_SERVO down| S & D
  S ==>|Walksnail, 5.725–5.829 GHz,<br/>10 MHz mode| VRX
  D ==>|analog 5.8 GHz| ARX
  RCTX -.->|RC, safety only| S & D
```

| Link | Carries | Rate per drone | Notes |
|---|---|---|---|
| MAVLink telemetry (primary C2), owned by **Narada** | **Up:** `GLOBAL_POSITION_INT` + `ATTITUDE` at **10 Hz**; `SYS_STATUS`, `BATTERY_STATUS`, `GPS_RAW_INT`, `MISSION_CURRENT` at **2 Hz**; heartbeat. **Down:** mission upload, GUIDED position targets, `DO_SET_SERVO`, RTL / LAND, optional RTCM | ~5–8 kbps | One point-to-point radio pair per drone (different `NETID` per pair), each ground radio on its own USB port through a hub, one `gcs.radios[]` entry each; `SYSID` from the fleet YAML (1–5 scouts, 6–8 deliverers). Narada runs each radio on its own thread and reconnects it on its own, so one radio dropping does not stall the others. |
| Walksnail video (× 5, scouts) | 720p H.265 from the **Walksnail Avatar Ascent Lite** | 10 MHz channel each | The Ascent band is 5.725–5.829 GHz: 3 channels at 20 MHz, **5 may fit at 10 MHz** (bench test, ARCHITECTURE.md §6.1) |
| Analog video (× 3, deliverers) | Composite PAL/NTSC | ~20 MHz each | Channels outside the Walksnail band; licence check for any below 5.725 GHz (§6.1) |
| RC | Stick inputs for the safety pilot | — | Never used during the mission (−50). The **RC failsafe is enabled** (`FS_THR_ENABLE`) so a dead safety link is handled by the FC. |
| RTK corrections [+BOM] | RTCM 3 from a local base | ~1 kbps | Injected via MAVLink `GPS_RTCM_DATA`; no NTRIP or internet |

- **Single network, single GCS:** all telemetry arrives at Narada on the laptop, and all video at
  Garuda on the same laptop, so one UI (Sanjaya) shows and commands the whole fleet.
- **Channel plan:**
  - Walksnail scouts use `band_mhz: 10`, spread across 5.725–5.829 GHz.
  - The analog deliverers sit outside that band.
  - Ground antennas are spaced ≥ 1 m apart.
- **USB plan:** hub A carries 4 HDMI cards; hub B carries 1 HDMI card + 3 analog grabbers. The
  telemetry radio has its own port. Each feed is pinned by its USB path in `video.capture`
  (ARCHITECTURE.md §6.2).
- **Recall:** RECALL / ABORT go from Vishnu to every SYSID over MAVLink.
- **If telemetry is lost:** the FC GCS failsafe with `FS_OPTIONS` keeps the drone flying its AUTO
  sector instead of RTL-ing at once.

Rendered: [SVG](svg/03-comms-topology.svg) · [PNG](png/03-comms-topology.png)
