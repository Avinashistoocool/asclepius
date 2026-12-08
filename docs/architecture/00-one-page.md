# 00 · Asclepius RescueSwarm: the whole system on one page

**Design-review row 1:** System Architecture (20), with links to every other row · v0.3, matches the team BOM (no companion computer)

This is a single dense poster meant for a design-review slide. Each zone is covered in detail in
diagrams 01–12. High-resolution renders: [PNG](png/00-one-page.png) · [SVG](svg/00-one-page.svg)

```mermaid
flowchart TB
  subgraph Z1["① GROUND CONTROL STATION: one laptop, one operator (Rules 8.13, 8.14)"]
    direction LR
    subgraph RX["Video ingest ×8"]
      direction TB
      VRX["8× Walksnail VRX"] -->|HDMI| CAPC["8× USB capture card"]
      CAPC --> HUB["2 powered USB hubs<br/>4 cards each, separate ports"]
    end
    subgraph PER["Perception (GPU)"]
      direction TB
      CW["Capture workers ×8<br/>stamp t_capture"] --> DET["YOLOv8n detector<br/>batched, 8–10 fps/feed"]
      DET --> GEO["Geotagger<br/>pose @ t − d_chain"]
      FS["Frame sync<br/>per-chain delay, LED calib,<br/>drift check every 10 s"] --> GEO
      OCR["OSD OCR backup<br/>template match, CPU<br/>lat, lon, alt, hdg"] -.->|telemetry lost| GEO
      OCR -.->|delay re-estimate| FS
      GEO --> SDB[("Survivor DB<br/>fuse, dedupe")]
    end
    subgraph MIS["Mission + autonomy"]
      direction TB
      PLN["Planner<br/>boundary → 5 sectors"] --> FM["FleetManager<br/>8 drone states"]
      TA["TaskAllocator<br/>scout own kit, then deliverers"] --> DC["Delivery controller<br/>align + DO_SET_SERVO"]
      SS["Safety Supervisor<br/>fence, battery, clock, spacing"]
    end
    subgraph OPS["Operator + links"]
      direction TB
      UI["Unified UI: map, 8 feeds,<br/>tags, kits, health, progress"]
      BTN["LOAD · START ·<br/>RECALL · ABORT only"]
      MR["MAVLink router<br/>SYSID 1–8"]
    end
    HUB --> CW
    CW -->|OSD corner| OCR
    SDB --> TA
    FM --> TA
    SDB --> UI
    FM --> UI
    BTN --> FM
    DC --> MR
    FM --> MR
    SS --> MR
  end

  subgraph Z2["② LINKS: no GSM, LTE, Wi-Fi internet or cloud (Rule 8.17)"]
    direction LR
    L1["MAVLink telemetry<br/>multipoint radio, 1 ground node<br/>missions, GUIDED, servo, heartbeat"]
    L2["8× Walksnail 5.8 GHz video<br/>~4–6 clean channels → see ⑦"]
    L3["RC 2.4 GHz<br/>safety pilot only"]
    L4["RTCM via telemetry<br/>local RTK base [+BOM]"]
  end

  subgraph Z3["③ SCOUT ×5 (SYSID 1–5): plain ArduCopter, 1,965 g"]
    direction LR
    S1["480 mm team frame<br/>2808 motors, 8 in props"]
    S2["6S 5000 mAh<br/>power module"]
    S3["Cube / Pixhawk<br/>ArduCopter AUTO + GUIDED"]
    S4["Radiolink GNSS<br/>RTK rover [+BOM]"]
    S5["Telemetry radio<br/>+ RC receiver"]
    S6["Walksnail Avatar<br/>Ascent Lite, nadir<br/>MSP DisplayPort OSD"]
    S8["Calibration LED<br/>in view [+BOM]"]
    S7["1 servo bay<br/>1 kit, 200 g"]
  end

  subgraph Z4["④ DELIVERER ×3 (SYSID 6–8): same airframe, 2,030–2,230 g"]
    direction LR
    D1["Same frame, FC,<br/>GNSS, radios"]
    D2["Walksnail Avatar<br/>Ascent Lite (Rule 8.14)"]
    D3["2 / 1 / 2 servo bays<br/>5 kits"]
    D4["Staging hover<br/>near pad, 30 m"]
  end

  subgraph Z5["⑤ MISSION PHASES"]
    direction LR
    P0["Setup ≤ 5 min<br/>load boundary,<br/>LED delay calib ×8"] --> P1["Launch<br/>staggered, layers"]
    P1 --> P2["Search<br/>5 sectors, 25 m, 30 m swath"]
    P2 --> P3["Detect + geotag<br/>on GCS"]
    P3 --> P4["Allocate<br/>nearest free kit"]
    P4 --> P5["Deliver<br/>align 6 m, drop 4 m"]
    P5 --> P6["RTL<br/>own pad slot"]
  end

  subgraph Z6["⑥ FAILSAFES: FC layer + GCS layer (Rule 8.19)"]
    direction LR
    F1["Telemetry lost 10 s<br/>→ RTL (FC)"]
    F2["Video lost<br/>→ hold drop, RTL 20 s"]
    F3["Battery low → RTL<br/>critical → LAND"]
    F4["Inner fence 8 m<br/>+ FC fence → RTL"]
    F5["GNSS / EKF lost<br/>→ LAND"]
    F6["T+14:00 or RECALL<br/>→ all RTL; ABORT → LAND"]
  end

  subgraph Z7["⑦ KEY NUMBERS"]
    direction LR
    N1["Fleet AUW<br/>16.3 / 25 kg<br/>8.7 kg margin"]
    N2["All landed<br/>T+9:00 / 15:00<br/>fast bonus"]
    N3["Drop<br/>≈ 0.4 m → Zone A<br/>video-aligned"]
    N4["Geotag<br/>≈ 1.4 m BOM GNSS<br/>≈ 0.5 m RTK<br/>sync ≈ 25 ms ≈ 0.18 m"]
    N5["Video chain<br/>8 cards / 2 hubs<br/>100–160 ms"]
    N6["8 drones<br/>10 kits / 10 survivors"]
  end

  MR <==> L1
  L1 <==> S5
  L1 <==> D1
  S6 -.-> L2
  D2 -.-> L2
  L2 -.-> VRX
  L3 -.-> S5
  L4 -.-> L1

  Z3 ~~~ Z5
  Z4 ~~~ Z6
  Z5 ~~~ Z7
  Z6 ~~~ Z7

  classDef gcs fill:#e7f0ff,stroke:#1d4ed8,color:#0f172a
  classDef ground fill:#eef2f7,stroke:#475569,color:#0f172a
  classDef comms fill:#fff1e6,stroke:#c2410c,color:#0f172a
  classDef scout fill:#e6f7ee,stroke:#2d6a4f,color:#0f172a
  classDef deliv fill:#f3e8ff,stroke:#7e22ce,color:#0f172a
  classDef phase fill:#fef9c3,stroke:#a16207,color:#0f172a
  classDef fail fill:#fee2e2,stroke:#b91c1c,color:#0f172a
  classDef num fill:#0f172a,stroke:#0f172a,color:#ffffff
  class VRX,CAPC,HUB ground
  class CW,DET,GEO,FS,OCR,SDB,PLN,FM,TA,DC,SS,UI,BTN,MR gcs
  class L1,L2,L3,L4 comms
  class S1,S2,S3,S4,S5,S6,S7,S8 scout
  class D1,D2,D3,D4 deliv
  class P0,P1,P2,P3,P4,P5,P6 phase
  class F1,F2,F3,F4,F5,F6 fail
  class N1,N2,N3,N4,N5,N6 num
```

**How to read it**
- **Solid thick arrows:** MAVLink, carrying all commands and telemetry.
- **Dotted arrows:** video and RC.
- **The drones only fly:** every decision (detect, geotag, allocate, drop) is made in zone ①.
- **[+BOM]:** an addition beyond the current team BOM.
