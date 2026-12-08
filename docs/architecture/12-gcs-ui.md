# 12 · Mission Control UI layout (single GCS, single operator)

**Design-review row 8:** GCS, Mission Map & Multi-Drone Status Reporting (20) · **Flight:** single GCS (50) · **Rule 8.14**

```mermaid
flowchart TB
  subgraph TOP["Top bar"]
    direction LR
    T1["Mission clock<br/>T+ / 15:00 bonus"]
    T2["Progress<br/>search % · tagged · delivered"]
    T3["Telemetry + video<br/>link health"]
    T4["LOAD · START<br/>RECALL · ABORT"]
  end
  subgraph MID["Main area"]
    direction LR
    MAP["Mission map<br/>boundary · fence · 5 sectors<br/>staging · tracks · survivor pins"]
    VID["Video wall 8 feeds<br/>Walksnail via capture cards<br/>detection boxes overlaid"]
  end
  subgraph BOT["Bottom panels"]
    direction LR
    CARDS["Drone cards ×8<br/>role · mode · battery · link · task · kits"]
    SURV["Survivor table<br/>id · lat/lon · σ · status · drone"]
    LOG["Event log<br/>+ mission report export"]
  end
  TOP --> MID --> BOT
```

| Rule 8.14 item | Where it is shown |
|---|---|
| Mission status | Top bar state (SETUP / READY / RUNNING / RECALL / DONE) |
| Live camera feed from each drone | Video wall with 8 tiles: fed by the 8 Walksnail VRX → USB capture chains; scouts with detection boxes, deliverers with the alignment overlay |
| Position of each drone | Map icons and tracks, drone cards |
| Assigned search area or task | Map sectors in scout colours, staging point for deliverers, task on each card |
| Detected and geotagged survivors | Map pins + survivor table (candidate grey, confirmed red, delivered green) |
| Survival-kit delivery status | Survivor table status + kits left on each card (scouts 1, deliverers 2 / 1 / 2) |
| Communication and system health | Top bar telemetry / video health, per-card telemetry RSSI, video fps and latency, GNSS fix, battery |
| Consolidated progress and reporting | Progress bar, event log, end-of-mission report (CSV + KML) |

- **Intervention-proof:** after START, every control except RECALL and ABORT is locked (no
  waypoint, mode or payload buttons), so a slip cannot cost −50.
- **Grouped by role:** the scouts' cards and tiles sit on the left and the deliverers' on the
  right, so the operator can read search progress and delivery progress at a glance.
- **Built on** `swarm_lab/dashboard.py` (Leaflet map, drone cards, alerts, tlogs), served locally
  with offline map tiles; one laptop, one screen.

Rendered: [SVG](svg/12-gcs-ui.svg) · [PNG](png/12-gcs-ui.png)
