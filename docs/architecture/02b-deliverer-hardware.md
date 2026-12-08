# 02b · Deliverer hardware (R02-D, × 3)

**Design-review row 3:** Drone Design & Indigenisation (20) · **Row 6:** Payload Delivery & Drop Accuracy (25)

The deliverer uses the same frame, propulsion, flight controller, GNSS and radios as the scout
(diagram 02a), so the spares and tuning are shared. It differs in three ways:
- **Two payload bays.** D1 and D3 carry 2 kits; D2 carries 1 kit in the same airframe.
- **A light downward alignment camera** instead of the 12 MP search camera.
- **A Raspberry Pi 5 without the Hailo accelerator.** It only has to find one already-known person
  directly below it, not search a whole sector.

```mermaid
flowchart LR
  BAT["6S 6000 mAh<br/>battery"] --> PM["Power module<br/>+ PDB"]
  PM --> ESC["4 × ESC + motors<br/>10 in props"]
  PM --> CC
  FC["Flight controller<br/>ArduCopter"]
  FC -->|DShot| ESC
  GNSS["RTK GNSS<br/>+ compass"] --> FC
  LID["Downward LiDAR<br/>AGL"] --> FC
  FC <-->|MAVLink UART| CC["Companion<br/>RPi 5 (no Hailo)"]
  CAM["Downward camera<br/>alignment + live feed"] -->|CSI| CC
  CC <-->|Ethernet| MESH["Mesh radio<br/>2.4 GHz"]
  FC <-->|TELEM2| R868["868 MHz<br/>backup radio"]
  FC -->|PWM| BAYS["2 × payload bay<br/>latch + sensor"]

  classDef inhouse fill:#d8f3dc,stroke:#2d6a4f
  classDef sourced fill:#dbe9ff,stroke:#1d4ed8
  classDef open fill:#fff3bf,stroke:#b08900
  class BAYS,PM inhouse
  class FC,GNSS,CC,CAM,MESH,R868,LID sourced
  class ESC,BAT open
```

Legend: green = designed in-house · blue = sourced, non-Chinese candidate · yellow = origin still open.

| Block | Scout (02a) | Deliverer | Why different |
|---|---|---|---|
| Camera | 12 MP wide search camera | Pi Camera Module 3 (standard 75° FOV) | Narrow FOV gives more pixels on the target at 10 m; needed for the live feed (Rule 8.14) |
| Companion | RPi 5 + Hailo-8L | RPi 5 only | Final alignment needs ~5 FPS on a 640 px crop around a known point, which the CPU can do |
| Payload | 1 bay | 2 bays (D2 loaded with 1 kit) | Same bay module, mounted twice |
| Everything else | — | identical | One spare pool, one tuning baseline |

- **Bays:** two independent bottom-door bays with separate latches, closed/released sensors and
  ground safety pins. A drop is blocked unless the drone is in Deliver state, inside the fence and
  at 3–6 m AGL.
- **Open decision (ARCHITECTURE.md §4):** whether to fit the downward camera at all. The
  recommendation is **yes**: the rules require a live feed from every drone, and the camera turns a
  ~0.5 m GNSS-only drop into a ~0.3 m visually aligned drop.

Rendered: [SVG](svg/02b-deliverer-hardware.svg) · [PNG](png/02b-deliverer-hardware.png)
