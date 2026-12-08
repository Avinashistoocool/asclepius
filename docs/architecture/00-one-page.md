# 00 · Asclepius RescueSwarm: the whole system on one page

**Design-review row 1:** System Architecture (20), with links to every other row · v0.4, matches the team BOM (no onboard computer); software stack SANJEEVANI

This is a single dense poster meant for a design-review slide. Each zone is covered in detail in
diagrams 01–12; the software is detailed in [../software/SANJEEVANI.md](../software/SANJEEVANI.md).
Preset shown: **5+3** (the fleet YAML also supports 3+2).
High-resolution renders: [PNG](png/00-one-page.png) · [SVG](svg/00-one-page.svg)

```mermaid
flowchart TB
  subgraph Z1["① GCS: one offline laptop, one operator, localhost only (Rules 8.13, 8.14, 8.17)"]
    direction LR
    subgraph RX["Video ingest: one receiver per drone"]
      direction TB
      VRX["5× Walksnail VRX<br/>(scouts)"] -->|HDMI| CAPC["5× HDMI USB capture"]
      ARX["3× analog 5.8 GHz RX<br/>(deliverers)"] -->|composite| CAPA["3× analog USB capture"]
      CAPC --> HUB["2 powered USB hubs<br/>separate root ports"]
      CAPA --> HUB
    end
    subgraph PER["Perception: Garuda + Kala (GPU)"]
      direction TB
      CW["Garuda grab threads ×N<br/>latest frame, t_capture"] --> DET["Garuda YOLO<br/>1280 px or 2×2 tiles"]
      DET --> GEO["Garuda geotag<br/>ray-cast at t − d_chain"]
      FS["Kala frame sync<br/>LED delay calib,<br/>drift check every 10 s"] --> GEO
      OCR["Kala OSD OCR backup<br/>Walksnail only, CPU"] -.->|telemetry lost| GEO
      OCR -.->|delay re-estimate| FS
    end
    subgraph MIS["Mission: SANJEEVANI core"]
      direction TB
      PLN["Vishwakarma<br/>boundary → sectors,<br/>8 m keep-out"] --> BR[("Brahma<br/>state store + journal<br/>survivors, tasks, phase")]
      BR --> TA["Dhanvantari<br/>Hungarian assign,<br/>nadir re-tag + drop"]
      SS["Vishnu<br/>auto-restart · fence · battery ·<br/>staggered RTL · landing queue"]
      SM["Smriti<br/>tlogs · journal · MP4 · replay"]
    end
    subgraph OPS["Operator + link"]
      direction TB
      UI["Sanjaya UI (localhost)<br/>offline map, N video tiles,<br/>tags, kits, health, progress"]
      BTN["LOAD · START ·<br/>RECALL · ABORT only"]
      MR["Narada MAVLink router<br/>SYSID 1–8, pose 10 Hz / 2 Hz"]
    end
    HUB --> CW
    CW -->|OSD corner| OCR
    GEO --> BR
    BR --> UI
    BR --> SM
    BTN --> SS
    TA --> MR
    SS --> MR
    MR --> FS
  end

  subgraph Z2["② LINKS: local radios only, no GSM, LTE, internet or cloud (Rule 8.17)"]
    direction LR
    L1["MAVLink telemetry<br/>multipoint radio, 1 ground node<br/>missions, position targets, servo"]
    L2["5× Walksnail, 10 MHz mode<br/>5.725–5.829 GHz (bench test)"]
    L3["3× analog 5.8 GHz<br/>deliverers, outside Walksnail band"]
    L4["RC 2.4 GHz safety pilot<br/>RC failsafe enabled"]
    L5["RTCM via telemetry<br/>local RTK base [+BOM]"]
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

  subgraph Z4["④ DELIVERER ×3 (SYSID 6–8): same airframe, 2,015–2,215 g"]
    direction LR
    D1["Same frame, FC,<br/>GNSS, radios, LED"]
    D2["Analog camera<br/>+ 25 mW VTX (Rule 8.14)"]
    D3["2 / 1 / 2 servo bays<br/>5 kits"]
    D4["Staging loiter<br/>field centre, 35–39 m"]
  end

  subgraph Z5["⑤ MISSION PHASES (Brahma)"]
    direction LR
    P0["Setup ≤ 5 min<br/>LOAD boundary, plan,<br/>LED delay calib"] --> P1["Launch<br/>staggered, layers"]
    P1 --> P2["Search<br/>N sectors, 25 m, 30 m swath"]
    P2 --> P3["Detect + geotag<br/>on GCS"]
    P3 --> P4["Allocate<br/>Hungarian, per event"]
    P4 --> P5["Deliver<br/>nadir re-tag, 0.3 m aim,<br/>drop at ~3 m"]
    P5 --> P6["RTL<br/>staggered, one-at-a-time landing"]
  end

  subgraph Z6["⑥ FAILSAFES: FC layer + Vishnu layer (Rule 8.19)"]
    direction LR
    F1["Telemetry lost<br/>→ continue AUTO (FS_OPTIONS)"]
    F2["Video lost<br/>→ continue AUTO, re-sweep"]
    F3["Battery low → RTL<br/>critical → LAND"]
    F4["FC fence 3–4 m → RTL<br/>8 m planner keep-out"]
    F5["GNSS / EKF or RC lost<br/>→ LAND"]
    F6["T+14:00 or RECALL → RTL<br/>ABORT → LAND; crash → restart"]
  end

  subgraph Z7["⑦ KEY NUMBERS"]
    direction LR
    N1["Fleet AUW<br/>16.3 / 25 kg<br/>8.7 kg margin"]
    N2["All landed<br/>T+9:00 / 15:00<br/>fast bonus"]
    N3["Drop<br/>≈ 0.4 m → Zone A<br/>nadir re-tag"]
    N4["Geotag<br/>≈ 1.4 m BOM GNSS<br/>≈ 0.5 m RTK<br/>sync ≈ 25 ms"]
    N5["Video to geotag<br/>8 cards / 2 hubs<br/>115–175 ms"]
    N6["Fleet YAML<br/>5+3 or 3+2<br/>10 kits / 10 survivors"]
  end

  MR <==> L1
  L1 <==> S5
  L1 <==> D1
  S6 -.-> L2
  D2 -.-> L3
  L2 -.-> VRX
  L3 -.-> ARX
  L4 -.-> S5
  L5 -.-> L1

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
  class VRX,ARX,CAPC,CAPA,HUB ground
  class CW,DET,GEO,FS,OCR,PLN,BR,TA,SS,SM,UI,BTN,MR gcs
  class L1,L2,L3,L4,L5 comms
  class S1,S2,S3,S4,S5,S6,S7,S8 scout
  class D1,D2,D3,D4 deliv
  class P0,P1,P2,P3,P4,P5,P6 phase
  class F1,F2,F3,F4,F5,F6 fail
  class N1,N2,N3,N4,N5,N6 num
```

**How to read it**
- **Thick solid arrows:** MAVLink, carrying all commands and telemetry.
- **Dotted arrows:** video and RC.
- **The drones only fly.** Every decision (detect, geotag, allocate, drop) is made in zone ① by the
  SANJEEVANI modules.
- **Everything is on one laptop.**
  - Bus, DB and UI are bound to localhost.
  - Map tiles and model weights are cached offline.
  - Nothing is remote.
- **[+BOM]:** an addition beyond the current team BOM.
