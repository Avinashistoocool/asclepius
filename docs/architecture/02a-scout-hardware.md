# 02a · Scout hardware (R02-S, × 5)

**Design-review row 3:** Technical Approach, Drone Design & Indigenisation (20) · **Row 5:** Detection & geotag (30)

Both drone types use the team's own 480 mm fixed-arm X quad (team BOM,
`preliminary_bom.csv`). The frame, covers, landing gear and payload bays are designed and built
in-house; there is no RTF airframe. There is **no companion computer**: the flight controller
runs stock ArduCopter, and all perception happens on the GCS from the Walksnail video.
The scout has **one kit bay**.

```mermaid
flowchart LR
  BAT["6S 5000 mAh<br/>LiPo"] --> PM["Power module"]
  PM --> ESC["4 × 6S ESC<br/>+ 2808 motors, 8 in"]
  PM --> REG["Servo regulator<br/>+ VTX supply"]
  FC["Cube / Pixhawk<br/>ArduCopter"]
  PM --> FC
  FC -->|PWM / DShot| ESC
  GNSS["Radiolink GNSS<br/>+ compass on mast"] --> FC
  RC["RC receiver<br/>safety pilot only"] --> FC
  FC <-->|TELEM1| TEL["MAVLink<br/>telemetry radio"]
  CAM["Walksnail Avatar<br/>Ascent Lite camera/VTX<br/>fixed downward"]
  REG --> CAM
  REG --> BAY
  FC -->|SERVO out| BAY["1 × payload bay<br/>servo latch + sensor"]
  BAY -->|release sensor| FC

  classDef inhouse fill:#d8f3dc,stroke:#2d6a4f
  classDef sourced fill:#dbe9ff,stroke:#1d4ed8
  classDef open fill:#fff3bf,stroke:#b08900
  class BAY,REG inhouse
  class FC,GNSS,TEL,CAM,RC sourced
  class ESC,BAT,PM open
```

Legend: green = designed in-house · blue = sourced per BOM · yellow = vendor still open.

| Block | Part (BOM) | Notes |
|---|---|---|
| Frame, gear, covers, bay, latch | Team design, CNC laminate / CF-ABS, 480 mm X | Mandatory (no RTF); indigenisation story |
| Flight controller | Cube / Pixhawk on vibration mount + power module | Stock ArduCopter: AUTO, GUIDED, fence, RTL, GCS failsafe |
| GNSS | Radiolink GNSS + compass on mast | RTK rover is an optional upgrade **[+BOM]** (ARCHITECTURE.md D4) |
| Propulsion | 4 × 2808-class 1100–1300 KV, 8×4 in props, 4 × 6S 50–60 A ESC | ≈ 1.97 kg take-off mass, hover ~490 g per motor |
| Battery | 6S 5000 mAh LiPo (111 Wh) | ≈ 15 min available vs ≈ 6 min planned |
| Camera / video | **Walksnail Avatar Ascent Lite** camera/VTX, fixed downward mount | 1080p/720p, 147° FOV, ~35 ms link latency; feeds the ground detector |
| Telemetry | MAVLink telemetry radio, point-to-point pair (one ground radio per drone on the GCS USB hub) | Position, attitude, AGL to the GCS at 10 Hz, status at 2 Hz (C1); missions and commands up |
| RC link | RC receiver | Safety pilot only; never used in the mission (−50) |
| Payload | 1 × bay: bottom door, servo latch, release sensor, ground safety lock | Released by `DO_SET_SERVO` from Dhanvantari on the GCS |

- **Why the camera points straight down:** a fixed nadir view keeps the geotag maths simple
  (pixel → ray → ground) and gives the same view used for drop alignment.
- **Nothing to boot or crash:** with no companion, preflight is only FC, GNSS, telemetry and video.

Rendered: [SVG](svg/02a-scout-hardware.svg) · [PNG](png/02a-scout-hardware.png)
