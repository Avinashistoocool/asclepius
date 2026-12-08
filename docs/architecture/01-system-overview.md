# 01 · System overview

**Design-review row 2:** Overall Mission Architecture & System Design (20) · **Flight:** multi-drone (50), single GCS (50)

One swarm, one brain, one screen. Six identical Asclepius R02 drones each scout their own
sector *and* carry two kits. Perception runs on each drone; coordination (sectors, survivor
fusion, delivery allocation, safety) runs in one Mission Manager on the single GCS.

```mermaid
flowchart LR
  OP(["Operator<br/>load · start · recall · abort"])
  FILE[/"Boundary file<br/>(given at setup)"/]

  subgraph GCS["Ground segment (one GCS)"]
    UI["Mission Control UI"]
    MM["Mission Manager<br/>sectors · survivors · tasks"]
    RTK["RTK base<br/>(on pad)"]
    MESH["Mesh ground node<br/>2.4 GHz, mast"]
    BK["868 MHz backup<br/>ground radio"]
  end

  subgraph FLEET["Fleet: 6 × R02 (identical, 2 kits each)"]
    D1["R02-1"]
    D2["R02-2"]
    DN["R02-3 … R02-6"]
  end

  SV(("Survivors<br/>≤ 10"))

  FILE --> UI
  OP --> UI
  UI <--> MM
  RTK -->|RTCM| MM
  MM <--> MESH
  MM <--> BK
  MESH <-->|MAVLink · video · tasks| D1 & D2 & DN
  BK -.->|heartbeat · recall| D1 & D2 & DN
  D1 & D2 & DN -->|detect · geotag · drop| SV
```

- **Homogeneous fleet:** any drone can scout or deliver, so allocation is dynamic and losing a
  drone degrades the mission instead of ending it. 6 × 2 = 12 kits for 10 survivors.
- **Edge perception, central coordination:** detection uses full-resolution frames onboard; the
  GCS fuses detections from all drones and assigns drops, so there is exactly one mission system.
- **Two independent links:** IP mesh for data and video, 868 MHz for heartbeat and recall.
- **No external network:** every link is a local radio; nothing touches GSM, LTE, internet or cloud.

Rendered: [SVG](svg/01-system-overview.svg) · [PNG](png/01-system-overview.png)
