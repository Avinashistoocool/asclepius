# 01 · System overview

**Design-review row 2:** Overall Mission Architecture & System Design (20) · **Flight:** multi-drone (50), single GCS (50)

Simple drones, one smart ground station, one screen. The fleet is a YAML file (ARCHITECTURE.md §4).
The baseline preset **5+3** has **8 drones of two types**:
- **5 scouts (S1–S5):** each flies its own search sector, carries **1 kit** and a **Walksnail Avatar
  Ascent Lite**.
- **3 deliverers (D1–D3):** they carry **2, 1 and 2 kits** and an **analog** camera/VTX. They deliver
  to the survivors the scouts find.

Every drone is plain ArduCopter with **no onboard computer**. Detection, geotagging, allocation and
drop commands all run in **SANJEEVANI** on the GCS laptop.

```mermaid
flowchart LR
  OP(["Operator<br/>LOAD · START · RECALL · ABORT"])
  FILE[/"Boundary file<br/>+ fleet YAML"/]

  subgraph GCS["Ground segment: one GCS laptop running SANJEEVANI"]
    UI["Sanjaya UI<br/>map + one tile per drone"]
    BR["Brahma core<br/>+ Vishnu supervisor"]
    GA["Garuda + Kala<br/>detect · sync · geotag"]
    DH["Dhanvantari<br/>assign + drop"]
    RX["5 Walksnail VRX + 3 analog RX<br/>→ USB capture"]
    NA["Narada<br/>MAVLink radio"]
  end

  subgraph SC["5 scouts: Walksnail + 1 kit"]
    S1["S1 … S5<br/>ArduCopter"]
  end
  subgraph DL["3 deliverers: analog + 2/1/2 kits"]
    D1["D1 · D2 · D3<br/>ArduCopter"]
  end
  SV(("Survivors<br/>≤ 10"))

  FILE --> UI
  OP --> UI
  UI <--> BR
  RX -->|frames| GA --> BR
  BR <--> DH
  DH --> NA
  BR <--> NA
  NA <-->|MAVLink: telemetry up;<br/>missions, GUIDED, DO_SET_SERVO down| S1 & D1
  S1 & D1 -->|5.8 GHz video| RX
  S1 -->|first-find drop| SV
  D1 -->|remaining drops| SV
```

- **Role split:** scouts cover the field fast and each drops its own kit on its first confirmed find.
  Deliverers wait at a central staging point and take every remaining survivor. The 3+2 preset uses
  hunter-droppers (search + 2 kits) and 2 deliverers instead.
- **Ground-side perception:** each drone's video comes down on its own link. A Walksnail drone has its
  own VRX → HDMI → USB capture card; an analog drone has its own analog receiver → USB capture. Garuda
  runs YOLO on every feed.
- **Ground-side geotag:** Kala matches frame time minus a calibrated delay to the MAVLink pose (09, 09b).
- **The GCS commands everything over MAVLink:**
  - sector missions;
  - GUIDED position targets for drops;
  - the release itself (`DO_SET_SERVO`).

  All of it is automatic; the operator only loads, starts, recalls or aborts.
- **No external network:** every link is a local radio. Nothing touches GSM, LTE, internet or cloud.

Rendered: [SVG](svg/01-system-overview.svg) · [PNG](png/01-system-overview.png)
