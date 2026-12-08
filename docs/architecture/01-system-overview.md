# 01 · System overview

**Design-review row 2:** Overall Mission Architecture & System Design (20) · **Flight:** multi-drone (50), single GCS (50)

One swarm, one brain, one screen. The swarm has **8 drones of two types**:
- **5 scouts (S1–S5):** each searches its own sector with a search camera and carries **1 kit**.
- **3 deliverers (D1–D3):** they carry **2, 1 and 2 kits** and deliver to the survivors the scouts find.

That gives 10 kits for up to 10 survivors. Perception runs on the drones. Coordination (sectors,
survivor fusion, delivery allocation, safety) runs in one Mission Manager on the single GCS.

```mermaid
flowchart LR
  OP(["Operator<br/>load · start · recall · abort"])
  FILE[/"Boundary file<br/>(given at setup)"/]

  subgraph GCS["Ground segment (one GCS)"]
    UI["Mission Control UI"]
    MM["Mission Manager<br/>sectors · survivors · tasks"]
    RTK["RTK base<br/>(on pad)"]
    RAD["Mesh node 2.4 GHz<br/>+ 868 MHz backup"]
  end

  subgraph SC["5 scouts (search camera + 1 kit)"]
    S1["S1"]
    SN["S2 … S5"]
  end

  subgraph DL["3 deliverers (2 + 1 + 2 kits)"]
    D1["D1 · D2 · D3"]
  end

  SV(("Survivors<br/>≤ 10"))

  FILE --> UI
  OP --> UI
  UI <--> MM
  RTK -->|RTCM| MM
  MM <--> RAD
  RAD <-->|MAVLink · video · tasks| S1 & SN & D1
  S1 & SN -->|detect · geotag · first drop| SV
  D1 -->|remaining drops| SV
```

- **Role split:** scouts give full coverage quickly, and each drops its own kit on its first
  confirmed find. Deliverers wait at a central staging point and take every remaining survivor.
- **Edge perception, central coordination:** detection uses full-resolution frames on board. The
  GCS fuses detections from all scouts into one survivor list and assigns every drop.
- **Two independent links:** an IP mesh for data and video, and 868 MHz for heartbeat and recall.
- **Live feed from every drone:** deliverers carry a downward camera too (see the open decision in
  ARCHITECTURE.md §4), so the GCS shows 8 feeds.
- **No external network:** every link is a local radio. Nothing touches GSM, LTE, internet or cloud.

Rendered: [SVG](svg/01-system-overview.svg) · [PNG](png/01-system-overview.png)
