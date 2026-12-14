# 09 · Detection and geotagging pipeline (Garuda + Kala, on the GCS)

**Design-review row 5:** Survivor Detection, Geotagging & Accuracy (30) · **Flight:** 25 per correctly geotagged survivor (250)

There is no onboard computer, so the drone cannot stamp frames with its own pose. Instead the
**Garuda** on the GCS stamps each captured frame. **Kala** subtracts a **calibrated video-pipeline delay** and looks up the
drone's pose at that moment in a buffer of MAVLink telemetry.

```mermaid
flowchart LR
  CAM["Camera drone<br/>Walksnail or analog"] -->|5.8 GHz| VRX["Own receiver<br/>VRX or analog RX"]
  VRX -->|HDMI / composite| CAP["USB capture card<br/>latest-frame grab, t_capture"]
  CAP --> DET["Garuda YOLO 1280 px<br/>or 2×2 tiles, GPU"]
  FC["ArduCopter via Narada<br/>pose 10 Hz"] -->|MAVLink| BUF["Pose buffer<br/>last 5 s per drone"]
  CAL["Kala delay table<br/>LED calib + drift check"] --> T["t_frame =<br/>t_capture − delay"]
  OSD["OSD OCR backup<br/>(diagram 09b)"] -.->|telemetry lost| SYNC
  CAP --> T
  T --> SYNC["Interpolate pose<br/>at t_frame"]
  BUF --> SYNC
  DET --> PX["Box centre<br/>undistort"]
  PX --> RAY["Pixel ray<br/>× camera mount"]
  SYNC --> RAY
  RAY --> GND["Intersect ground<br/>at AGL"]
  GND --> SDB["Brahma survivors<br/>lat, lon, σ, score"]
```

**Frame-to-pose sync (details in [09b](09b-frame-sync.md)).**
- **Primary:** a calibrated delay per drone · VRX · capture-card chain (≈ 80–130 ms). It is
  measured automatically at setup by blinking a small LED in the camera view over MAVLink, then
  rechecked in flight every 10 s. Only the jitter (≈ ±20 ms) adds geotag error: ≈ 25 ms in total,
  or ≈ 0.18 m.
- **Backup (Walksnail drones only):** the Walksnail OSD (ArduPilot MSP DisplayPort) shows lat, lon, altitude, heading
  and roll/pitch in one corner, and a template-matching OCR (< 1 ms on CPU) reads them. This gives
  geotags when telemetry drops and an online cross-check of the delay. The OSD corner is masked
  before YOLO.

**Pixel budget.** The survey uses the full 147° (16:9) FOV at 30–33 m AGL: ~203 m across 1280 px
≈ 6.3 px/m at 720p, so a lying adult (~1.7 m) spans ~11 px at the image centre (fewer at the edges).
That is small for a person detector; use 1080p (~16 px) or the 2×2 tiles of D16, and field-test it.

**Geotag error budget (1σ, single frame, 25 m AGL)**

| Source | BOM GNSS | With RTK [+BOM] | Mitigation |
|---|---|---|---|
| Drone position | 1.2 m | 0.03 m | RTK rover + local base |
| Attitude (1°) | 0.44 m | 0.44 m | Rigid camera mount, mount angle calibrated |
| Frame ↔ pose timing (≈ 25 ms at 7 m/s) | 0.18 m | 0.18 m | Per-chain calibrated delay, drift check, 10 Hz pose, interpolated (09b) |
| Lens / pixel centre | 0.2 m | 0.2 m | Checkerboard calibration of the Walksnail lens, undistort |
| Altitude above ground | 0.3 m | 0.2 m | Rangefinder AGL if fitted, else barometric + home altitude |
| **RSS, one frame** | **≈ 1.4 m** | **≈ 0.55 m** | Averaging ≥ 3 frames (and ≥ 2 passes when possible) |

- **What this means for scoring:** the geotag score needs the survivor "correctly geotagged";
  ≈ 1–1.5 m after averaging is expected to pass. Drop accuracy does **not** depend on the geotag,
  because the drop is re-tagged from directly overhead (nadir re-tag, diagram 10).
- **Speed trade-off:** if bench tests show larger timing jitter, scouts slow to 5 m/s over a
  candidate, which shrinks the timing term.
- **Detector (C8, C9):** a closed-set nano YOLO (v8n / v11n) at **1280 px input** (or 2×2 tiles of 640 px), fine-tuned on aerial people (including lying and partly
  covered people and dummies), run batched on the laptop GPU. Each capture card has its own grab thread that keeps only the newest frame, so a slow inference never builds a backlog. The OSD corner is masked before inference. Weights and all dependencies are stored on the laptop; nothing is fetched at runtime. YOLO-World in `sanjeevani/garuda/nidar_yolo.py` stays
  the labelling and bench tool.

Rendered: [SVG](svg/09-detection-geotag.svg) · [PNG](png/09-detection-geotag.png)
