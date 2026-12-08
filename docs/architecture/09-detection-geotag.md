# 09 · Detection and geotagging pipeline (on the ground)

**Design-review row 5:** Survivor Detection, Geotagging & Accuracy (30) · **Flight:** 25 per correctly geotagged survivor (250)

There is no onboard computer, so the drone cannot stamp frames with its own pose. Instead the
GCS stamps each captured frame, subtracts a **calibrated video-pipeline delay**, and looks up the
drone's pose at that moment in a buffer of MAVLink telemetry.

```mermaid
flowchart LR
  CAM["Walksnail Avatar<br/>Ascent Lite (drone)"] -->|5.8 GHz| VRX["Walksnail VRX"]
  VRX -->|HDMI| CAP["USB capture card<br/>stamp t_capture"]
  CAP --> DET["YOLOv8n on GPU<br/>8–10 fps per feed"]
  FC["ArduCopter<br/>position, attitude, AGL<br/>20–50 Hz"] -->|MAVLink| BUF["Pose buffer<br/>last 5 s per drone"]
  CAL["Delay calibration<br/>LED / servo in view"] --> T["t_frame =<br/>t_capture − delay"]
  CAP --> T
  T --> SYNC["Interpolate pose<br/>at t_frame"]
  BUF --> SYNC
  DET --> PX["Box centre<br/>undistort"]
  PX --> RAY["Pixel ray<br/>× camera mount"]
  SYNC --> RAY
  RAY --> GND["Intersect ground<br/>at AGL"]
  GND --> SDB["Survivor DB<br/>lat, lon, σ, score"]
```

**Delay calibration (during setup, automatic):** the GCS toggles a servo or LED that is visible
in the camera and measures when it appears in the captured stream. The delay (≈ 80–130 ms:
Walksnail ~35 ms + VRX HDMI + USB capture) is then fixed for the mission; only its jitter
(≈ ±20 ms) adds geotag error.

**Pixel budget.** At 25 m AGL, the 147° (16:9) FOV is cropped to the central ~100° to avoid edge
distortion, covering ~60 m on 1280 px ≈ 21 px/m at 720p. A lying adult (~1.7 m) spans ~36 px,
enough for a small person detector. Flying at 20 m or using 1080p raises this if field tests need it.

**Geotag error budget (1σ, single frame, 25 m AGL)**

| Source | BOM GNSS | With RTK [+BOM] | Mitigation |
|---|---|---|---|
| Drone position | 1.2 m | 0.03 m | RTK rover + local base |
| Attitude (1°) | 0.44 m | 0.44 m | Rigid camera mount, mount angle calibrated |
| Frame ↔ pose timing (±20 ms at 7 m/s) | 0.15 m | 0.15 m | Calibrated delay, 50 Hz telemetry |
| Lens / pixel centre | 0.2 m | 0.2 m | Checkerboard calibration of the Walksnail lens, undistort |
| Altitude above ground | 0.3 m | 0.2 m | Rangefinder AGL if fitted, else barometric + home altitude |
| **RSS, one frame** | **≈ 1.4 m** | **≈ 0.55 m** | Averaging ≥ 3 frames (and ≥ 2 passes when possible) |

- **What this means for scoring:** the geotag score needs the survivor "correctly geotagged";
  ≈ 1–1.5 m after averaging is expected to pass. Drop accuracy does **not** depend on the geotag,
  because the final approach is aligned from the video (diagram 10).
- **Speed trade-off:** if bench tests show larger timing jitter, scouts slow to 5 m/s over a
  candidate, which shrinks the timing term.
- **Detector:** a closed-set YOLOv8n fine-tuned on aerial people (including lying and partly
  covered people and dummies), run batched on the laptop GPU. YOLO-World in `NIDAR_YOLO.py` stays
  the labelling and bench tool.

Rendered: [SVG](svg/09-detection-geotag.svg) · [PNG](png/09-detection-geotag.png)
