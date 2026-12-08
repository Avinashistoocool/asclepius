# 09 · Detection and geotagging pipeline

**Design-review row 5:** Survivor Detection, Geotagging & Accuracy (30) · **Flight:** 25 per correctly geotagged survivor (250)

```mermaid
flowchart LR
  CAM["Camera 12 MP<br/>HW timestamp"] --> TILE["Tile 2 × 2<br/>640 px each"]
  TILE --> DET["Person detector<br/>Hailo-8L, 10 FPS"]
  CAM --> ENC["H.264 640×360<br/>to GCS"]
  FC["FC pose<br/>RTK + attitude 50 Hz"] --> SYNC["Interpolate pose<br/>at frame time"]
  LID["LiDAR AGL"] --> SYNC
  DET --> PX["Box centre<br/>undistort"]
  PX --> RAY["Pixel ray<br/>× camera mount"]
  SYNC --> RAY
  RAY --> GND["Intersect ground<br/>plane at AGL"]
  GND --> MSG["DETECTION<br/>lat, lon, σ, score"]
  MSG --> GCS["Survivor DB<br/>fuse (diagram 08)"]
  DET --> OVL["Box overlay<br/>on video"]
  OVL --> ENC
```

**Pixel budget.** At 25 m the 102° horizontal FOV covers ~62 m on 4608 px ≈ 75 px/m; a lying adult
(~1.7 m) spans ~125 px, and still ~40 px after 2 × 2 tiling to the detector input. Plenty for a
small closed-set detector.

**Geotag error budget (1σ, single frame, 25 m AGL)**

| Source | Error | Mitigation |
|---|---|---|
| Drone position (RTK fixed) | 0.03 m | Local base on pad |
| Attitude (1°) | 0.44 m | EKF attitude, camera rigidly mounted, mount angle calibrated |
| Frame ↔ pose timing (10 ms at 7 m/s) | 0.07 m | Hardware frame timestamp, FC time sync (`TIMESYNC`) |
| Lens / pixel centre | 0.15 m | Checkerboard calibration, undistort |
| Terrain (flat-ground assumption) | 0.20 m | LiDAR AGL instead of home-relative altitude |
| **RSS, one frame** | **≈ 0.5 m** | Averaging ≥ 3 frames and ≥ 1 drone → **≈ 0.3 m** |

- The delivering drone re-detects the survivor at low altitude and refines the tag (diagram 10).
- Detector model: a closed-set person model (YOLOv8n/s-class) fine-tuned on aerial person data
  (incl. lying / partially covered people and dummies), compiled for Hailo. YOLO-World in
  `NIDAR_YOLO.py` remains the labelling and bench tool; GCS-side inference on the video feed is
  the fallback if the companion is dropped.

Rendered: [SVG](svg/09-detection-geotag.svg) · [PNG](png/09-detection-geotag.png)
