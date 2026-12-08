# 12 · Sanjaya operator UI layout (single GCS, single operator)

**Design-review row 8:** GCS, Mission Map & Multi-Drone Status Reporting (20) · **Flight:** single GCS (50) · **Rule 8.14**

**Sanjaya** is SANJEEVANI's UI, named after the narrator who described the whole battlefield to the
blind king. It is one operator UI with two front ends, a web app and a native desktop app (see
*Two front ends, one contract* below). Both:
- run on the GCS laptop against **localhost** only;
- use **offline cached map tiles**, with no internet, CDN or cloud at runtime.

The layout is generated from the fleet YAML, so it shows **N** drone cards and **N** video tiles
(8 in the 5+3 preset, 5 in the 3+2 preset).

```mermaid
flowchart TB
  subgraph TOP["Top bar"]
    direction LR
    T1["Mission clock<br/>T+ / 15:00 bonus"]
    T2["Phase + progress<br/>search % · tagged · delivered"]
    T3["Link health<br/>telemetry · video · processes"]
    T4["LOAD · START<br/>RECALL · ABORT"]
  end
  subgraph MID["Main area"]
    direction LR
    MAP["Mission map, offline tiles<br/>boundary · fence · sectors<br/>staging · tracks · survivor pins"]
    VID["Video wall: one tile per drone<br/>5 Walksnail + 3 analog<br/>detection boxes overlaid"]
  end
  subgraph BOT["Bottom panels"]
    direction LR
    CARDS["Drone cards × N<br/>role · mode · battery · link · task · kits"]
    SURV["Survivor table<br/>id · lat/lon · σ · status · drone"]
    LOG["Event log (Smriti)<br/>+ mission report export"]
  end
  TOP --> MID --> BOT
```

| Rule 8.14 item | Where Sanjaya shows it |
|---|---|
| Mission status | Top bar phase from Brahma (SETUP / READY / SEARCH / DELIVER / RECALL / DONE) |
| Live camera feed from each drone | Video wall, one tile per drone. Walksnail tiles come through VRX → HDMI capture, analog tiles through RX → analog capture. Search tiles show Garuda boxes; drop tiles show the re-tag crosshair. A `none` drone shows a red "no video, Rule 8.14" tile. |
| Position of each drone | Map icons and tracks, drone cards |
| Assigned search area or task | Map sectors in each drone's colour, staging point, current Dhanvantari task on each card |
| Detected and geotagged survivors | Map pins + survivor table (candidate grey, confirmed red, delivered green) |
| Survival-kit delivery status | Survivor table status + kits left on each card (from the YAML `kits`, decremented on the bay sensor) |
| Communication and system health | Per-card telemetry RSSI, video fps and latency, Kala delay and sync source (calibrated / OSD), GNSS fix, battery; Vishnu process status |
| Consolidated progress and reporting | Progress bar, event log, end-of-mission report (CSV + KML, saved locally) |

**Video wall: every feed at once.** All drone feeds are on screen at the same time in one grid,
with no paging, tabs or feed switching:
- One tile per drone in the fleet YAML: 5 tiles for 3+2 and up to 8 for 5+3. At least 5 tiles are
  always visible together.
- Each tile shows the drone name and role, **fps** and **latency** (age of the last frame, from
  Garuda's `garuda.video`), and Garuda's detection boxes.
- A tile with no frames (link lost, capture card missing, or `video: none`) shows a **NO VIDEO**
  state in red instead of a frozen frame.
- **Intervention-proof:** after START, every control except RECALL and ABORT is locked: no
  waypoint, mode, payload or restart buttons. A slip cannot cost −50, and Vishnu handles process
  restarts on its own.
- **Grouped by role:** searching drones' cards and tiles sit on the left and deliverers' on the right.
  The operator reads search progress and delivery progress at a glance.
- **Built on** `swarm_lab/dashboard.py` (Leaflet map, drone cards, alerts). Leaflet, the JS assets
  and the map tiles are all bundled on the laptop and served on `127.0.0.1`. The page makes no
  external requests.

**Two front ends, one contract.** Sanjaya has two front ends on the same bus contract
(`sanjeevani/common/`: topics, messages and the LOAD / START / ABORT / RECALL command API):
- **Web:** stdlib `http.server` on `127.0.0.1`; any browser on the GCS laptop opens it.
- **Native desktop:** PySide6, in `sanjeevani/sanjaya/desktop/`; it reads video frames directly from Garuda's shared-memory ring.

Both show the same layout, run fully offline and lock everything except RECALL and ABORT after START.

Rendered: [SVG](svg/12-gcs-ui.svg) · [PNG](png/12-gcs-ui.png)
