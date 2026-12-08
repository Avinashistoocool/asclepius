# 02 · Drone hardware (Asclepius R02, one design × 6)

**Design-review row 3:** Technical Approach, Drone Design & Indigenisation (20) · **Row 6:** Payload delivery (25)

The R02 is the team's own 480 mm fixed-arm X quad (frame and payload bays designed and built
in-house, no RTF airframe or frame kit). This diagram adds the autonomy electronics to the
existing CAD concept.

```mermaid
flowchart LR
  BAT["6S 6000 mAh<br/>battery"] --> PM["Power module<br/>+ PDB"]
  PM --> ESC["4 × ESC<br/>+ motors, 10 in props"]
  PM --> BEC["Servo BEC"]
  PM --> CC

  FC["Flight controller<br/>ArduCopter"]
  FC -->|DShot| ESC
  GNSS["RTK GNSS<br/>+ compass"] --> FC
  LID["Downward LiDAR<br/>AGL"] --> FC
  FC <-->|MAVLink UART| CC["Companion<br/>RPi 5 + Hailo-8L"]
  CAM["12 MP wide<br/>nadir camera"] -->|CSI| CC
  CC <-->|Ethernet| MESH["Mesh radio<br/>2.4 GHz"]
  FC <-->|TELEM2| R868["868 MHz<br/>backup radio"]
  FC -->|PWM| BAYS["2 × payload bay<br/>latch + sensor"]
  BEC --> BAYS

  classDef inhouse fill:#d8f3dc,stroke:#2d6a4f
  classDef sourced fill:#dbe9ff,stroke:#1d4ed8
  classDef open fill:#fff3bf,stroke:#b08900
  class BAYS,PM inhouse
  class FC,GNSS,CC,CAM,MESH,R868,LID sourced
  class ESC,BAT,BEC open
```

Legend: green = designed in-house · blue = sourced, non-Chinese candidate · yellow = origin still open.

| Block | Candidate (recommendation) | Origin | Why |
|---|---|---|---|
| Frame, arms, bays, latches, PDB | Team design, CF laminate + CF-ABS (R01/R02 CAD) | India (in-house) | Mandatory (no RTF); indigenisation story |
| Flight controller | ARKV6X (Pixhawk FMUv6X) running ArduCopter | US | Non-Chinese; replaces the Pixhawk 6C in the R01 BOM |
| RTK GNSS | u-blox ZED-F9P module (e.g. ARK RTK GPS) | CH / US | cm-level position for geotag, drop and pad landing |
| Companion | Raspberry Pi 5 + Hailo-8L (13 TOPS) | UK / IL | Onboard detector at ≥ 10 FPS, ~8 W, ~120 g |
| Camera | Raspberry Pi Camera Module 3 Wide (12 MP, 120° diag.) | UK / JP | Matches `CameraParams` (12 MP, ~120°) in `Fleet_manager.py` |
| Rangefinder | LightWare LW20/C | ZA | True AGL for the geotag ray and release height |
| Mesh radio | Doodle Labs Mesh Rider (Mini OEM) | SG / US | One IP network for MAVLink, video and tasks |
| Backup radio | RFD868x (multipoint firmware) | AU | Independent C2 path for heartbeat and recall |
| Motors / ESCs / battery | 6S, 10 in class; prefer KDE Direct (US) or Indian-assembled packs | open | Thrust and endurance (see ARCHITECTURE.md §6) |

- **Payload:** two independent bottom-door bays per drone (existing R01/R02 CAD), each with its own
  positive latch, closed/released sensor and ground safety pin.
- **Props:** moving from 8 in to 10 in props (fits the 480 mm frame with ~85 mm tip clearance)
  is the recommended change; see the endurance check in ARCHITECTURE.md §6.
- **Camera:** the Camera Module 3 is rolling-shutter. At 7 m/s and 1/2000 s the blur is ~4 mm and
  the skew is small; a global-shutter sensor stays an option if field tests show artefacts.

Rendered: [SVG](svg/02-drone-hardware.svg) · [PNG](png/02-drone-hardware.png)
