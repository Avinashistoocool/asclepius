# 02a · Scout hardware (R02-S, × 5)

**Design-review row 3:** Technical Approach, Drone Design & Indigenisation (20) · **Row 5:** Detection & geotag (30)

Both drone types use the team's own 480 mm fixed-arm X quad. The frame, arms, payload bays and
PDB are designed and built in-house; there is no RTF airframe or frame kit. The two types share the
frame, propulsion, flight controller, GNSS and radios, and differ only in the payload and sensor
fit. The scout carries the high-resolution search camera, the onboard detector and **one kit bay**.

```mermaid
flowchart LR
  BAT["6S 6000 mAh<br/>battery"] --> PM["Power module<br/>+ PDB"]
  PM --> ESC["4 × ESC + motors<br/>10 in props"]
  PM --> CC
  FC["Flight controller<br/>ArduCopter"]
  FC -->|DShot| ESC
  GNSS["RTK GNSS<br/>+ compass"] --> FC
  LID["Downward LiDAR<br/>AGL"] --> FC
  FC <-->|MAVLink UART| CC["Companion<br/>RPi 5 + Hailo-8L"]
  CAM["12 MP wide<br/>search camera"] -->|CSI| CC
  CC <-->|Ethernet| MESH["Mesh radio<br/>2.4 GHz"]
  FC <-->|TELEM2| R868["868 MHz<br/>backup radio"]
  FC -->|PWM| BAY["1 × payload bay<br/>latch + sensor"]

  classDef inhouse fill:#d8f3dc,stroke:#2d6a4f
  classDef sourced fill:#dbe9ff,stroke:#1d4ed8
  classDef open fill:#fff3bf,stroke:#b08900
  class BAY,PM inhouse
  class FC,GNSS,CC,CAM,MESH,R868,LID sourced
  class ESC,BAT open
```

Legend: green = designed in-house · blue = sourced, non-Chinese candidate · yellow = origin still open.

| Block | Candidate (recommendation) | Origin | Why |
|---|---|---|---|
| Frame, arms, bay, latch, PDB | Team design, CF laminate + CF-ABS (R01/R02 CAD) | India (in-house) | Mandatory (no RTF); indigenisation story |
| Flight controller | ARKV6X (Pixhawk FMUv6X) running ArduCopter | US | Non-Chinese; replaces the Pixhawk 6C in the R01 BOM |
| RTK GNSS | u-blox ZED-F9P module (e.g. ARK RTK GPS) | CH / US | cm-level position for geotag, drop and pad landing |
| Companion | Raspberry Pi 5 + Hailo-8L (13 TOPS) | UK / IL | Onboard detector at ≥ 10 FPS, ~8 W, ~120 g |
| Search camera | Raspberry Pi Camera Module 3 Wide (12 MP, 120° diag.) | UK / JP | Matches `CameraParams` (12 MP, ~120°) in `Fleet_manager.py` |
| Rangefinder | LightWare LW20/C | ZA | True AGL for the geotag ray and the release height |
| Mesh radio | Doodle Labs Mesh Rider (Mini OEM) | SG / US | One IP network for MAVLink, video and tasks |
| Backup radio | RFD868x (multipoint firmware) | AU | Independent C2 path for heartbeat and recall |
| Motors / ESCs / battery | 6S, 10 in class; prefer KDE Direct (US) or Indian-assembled packs | open | Thrust and endurance (see ARCHITECTURE.md §6) |

- **One kit:** a single bottom-door bay (from the R01/R02 CAD) with a positive latch, a
  closed/released sensor and a ground safety pin. The scout drops it on its first confirmed find
  using its own camera for alignment (diagram 10).
- **Camera:** the Camera Module 3 is rolling-shutter. At 7 m/s and 1/2000 s the blur is ~4 mm and
  the skew is small; a global-shutter sensor stays an option if field tests show artefacts.

Rendered: [SVG](svg/02a-scout-hardware.svg) · [PNG](png/02a-scout-hardware.png)
