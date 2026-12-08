# 01 · System overview

**Design-review row 2:** Overall Mission Architecture & System Design (20) · **Flight:** multi-drone (50), single GCS (50)

Simple drones, one smart ground station, one screen. The swarm has **8 drones of two types**:
- **5 scouts (S1–S5):** each flies its own search sector and carries **1 kit**.
- **3 deliverers (D1–D3):** they carry **2, 1 and 2 kits** and deliver to the survivors the scouts find.

Every drone is plain ArduCopter with a Walksnail camera; there is **no onboard computer**.
Detection, geotagging, allocation and drop commands all run in one Mission Manager on the GCS.

```mermaid
flowchart LR
  OP(["Operator<br/>load · start · recall · abort"])
  FILE[/"Boundary file<br/>(given at setup)"/]

  subgraph GCS["Ground segment (one GCS)"]
    UI["Mission Control UI<br/>map + 8 video tiles"]
    MM["Mission Manager<br/>detect · geotag · allocate"]
    VRX["8 × Walksnail VRX<br/>→ HDMI → USB capture"]
    TEL["MAVLink telemetry<br/>ground radio"]
  end

  subgraph SC["5 scouts (camera + 1 kit)"]
    S1["S1 … S5<br/>ArduCopter"]
  end

  subgraph DL["3 deliverers (2 + 1 + 2 kits)"]
    D1["D1 · D2 · D3<br/>ArduCopter"]
  end

  SV(("Survivors<br/>≤ 10"))

  FILE --> UI
  OP --> UI
  UI <--> MM
  VRX -->|frames| MM
  MM <--> TEL
  TEL <-->|MAVLink: telemetry,<br/>missions, GUIDED, DO_SET_SERVO| S1 & D1
  S1 & D1 -->|5.8 GHz video| VRX
  S1 -->|first-find drop| SV
  D1 -->|remaining drops| SV
```

- **Role split:** scouts cover the field fast, and each drops its own kit on its first confirmed
  find. Deliverers wait at a central staging point and take every remaining survivor.
- **Ground-side perception:** each drone's video comes down on its own Walksnail link and is
  captured by the laptop, which runs the person detector on all 8 feeds.
- **Ground-side geotag:** frame time is matched to MAVLink position and attitude (diagram 09).
- **GCS commands everything over MAVLink:** sector missions, GUIDED legs for drops, and the
  release itself (`DO_SET_SERVO`). All of it is automatic; the operator only loads, starts,
  recalls or aborts.
- **No external network:** every link is a local radio. Nothing touches GSM, LTE, internet or cloud.

Rendered: [SVG](svg/01-system-overview.svg) · [PNG](png/01-system-overview.png)
