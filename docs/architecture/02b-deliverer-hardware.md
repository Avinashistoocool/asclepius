# 02b · Deliverer hardware (R02-D, × 3 in preset 5+3)

**Design-review row 3:** Drone Design & Indigenisation (20) · **Row 6:** Payload Delivery & Drop Accuracy (25)

The deliverer is the scout airframe (diagram 02a) with a **second payload bay** and an **analog
camera/VTX** in place of the Walksnail. Everything else is the same: frame, propulsion, Cube/Pixhawk,
Radiolink GNSS, telemetry radio and RC receiver.
- **Kits:** D1 and D3 carry 2 kits; D2 carries 1 kit in the same airframe.
- **No onboard computer.**
- **Why analog:** the team has 5 Walksnail Ascent sets, and they go to the scouts. The Walksnail band
  holds only about 5 links (ARCHITECTURE.md §6.1).
- **Camera is set in the YAML:** `video.type` per drone. In the 3+2 preset every drone, deliverers
  included, uses Walksnail.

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
  CAM["Analog camera + 25 mW VTX<br/>downward: live feed + re-tag"]
  REG --> CAM
  REG --> BAYS
  FC -->|SERVO 1, 2| BAYS["2 × payload bay<br/>servo latch + sensor"]
  BAYS -->|release sensors| FC

  classDef inhouse fill:#d8f3dc,stroke:#2d6a4f
  classDef sourced fill:#dbe9ff,stroke:#1d4ed8
  classDef open fill:#fff3bf,stroke:#b08900
  class BAYS,REG inhouse
  class FC,GNSS,TEL,RC sourced
  class ESC,BAT,PM,CAM open
```

Legend: green = designed in-house · blue = sourced per BOM · yellow = vendor still open (the analog camera is [+BOM]).

| Block | Scout (02a) | Deliverer | Why different |
|---|---|---|---|
| Payload | 1 bay | 2 bays (D2 loaded with 1 kit) | Same bay module, mounted twice, on separate servo outputs (`bays[]` in the YAML) |
| Take-off mass | ≈ 1.97 kg | ≈ 2.22 kg (D2 ≈ 2.02 kg) | Extra bay + kit, lighter camera |
| Camera | Walksnail Avatar Ascent Lite (`walksnail-hd`) | Analog camera + 25 mW VTX (`analog`) | Rule 8.14 live feed from each drone + nadir re-tag; only 5 Walksnail sets |
| Frame sync | LED delay calibration + OSD OCR backup | LED delay calibration only (no MSP OSD over analog in this design) | Deliverers do not search, so their geotag needs are lower |
| Everything else | — | identical | One spare pool, one tuning baseline |

- **Bays:** two independent bottom-door bays, each with its own servo output, release sensor and
  ground safety lock. Dhanvantari only sends the release when all of these hold:
  - the drone is in its Deliver state;
  - it is inside the fence;
  - it is near the ~3 m AGL release height.
- **Do deliverers need a camera? Yes, recommended.**
  - Rule 8.14 asks for a live feed from each drone.
  - The nadir re-tag over the survivor is what puts drops in Zone A without RTK (diagram 10).
  - The config allows `video.type: none`, but Brahma then raises a Rule 8.14 compliance warning
    (ARCHITECTURE.md §4–§5). An analog camera is only ~25 g.

Rendered: [SVG](svg/02b-deliverer-hardware.svg) · [PNG](png/02b-deliverer-hardware.png)
