# 02b · Deliverer hardware (R02-D, × 3)

**Design-review row 3:** Drone Design & Indigenisation (20) · **Row 6:** Payload Delivery & Drop Accuracy (25)

The deliverer is the scout airframe (diagram 02a) with a **second payload bay**: same frame,
propulsion, Cube/Pixhawk, Radiolink GNSS, telemetry radio, RC receiver and **Walksnail Avatar
Ascent Lite** camera/VTX. D1 and D3 carry 2 kits; D2 carries 1 kit in the same airframe.
There is no onboard computer.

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
  CAM["Walksnail Avatar<br/>Ascent Lite camera/VTX<br/>downward: live feed + alignment"]
  REG --> CAM
  REG --> BAYS
  FC -->|SERVO 1, 2| BAYS["2 × payload bay<br/>servo latch + sensor"]
  BAYS -->|release sensors| FC

  classDef inhouse fill:#d8f3dc,stroke:#2d6a4f
  classDef sourced fill:#dbe9ff,stroke:#1d4ed8
  classDef open fill:#fff3bf,stroke:#b08900
  class BAYS,REG inhouse
  class FC,GNSS,TEL,CAM,RC sourced
  class ESC,BAT,PM open
```

Legend: green = designed in-house · blue = sourced per BOM · yellow = vendor still open.

| Block | Scout (02a) | Deliverer | Why different |
|---|---|---|---|
| Payload | 1 bay | 2 bays (D2 loaded with 1 kit) | Same bay module, mounted twice; separate servo outputs |
| Take-off mass | ≈ 1.97 kg | ≈ 2.23 kg (D2 ≈ 2.03 kg) | Extra bay + kit |
| Camera | Walksnail Avatar Ascent Lite | Same | Rule 8.14 live feed from each drone; video-aligned drop |
| Everything else | — | identical | One spare pool, one tuning baseline |

- **Bays:** two independent bottom-door bays, each with its own servo output, release sensor and
  ground safety lock. The GCS only sends the release when the drone is in its Deliver state,
    inside the fence and at 3–6 m AGL.
- **Do deliverers need a camera? Yes** (ARCHITECTURE.md §4). Rule 8.14 asks for a live feed from
  each drone, and the camera is what lets the GCS centre the survivor before release, which puts
  drops in Zone A without RTK. If 8 digital channels cannot coexist, the fallback is a light
  analog 5.8 GHz camera/VTX on the deliverers (ARCHITECTURE.md §5.1).

Rendered: [SVG](svg/02b-deliverer-hardware.svg) · [PNG](png/02b-deliverer-hardware.png)
