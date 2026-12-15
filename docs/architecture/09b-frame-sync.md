# 09b · Kala: frame-to-pose sync, calibrated delay (primary) + OSD OCR (backup)

**Design-review row 5:** Survivor Detection, Geotagging & Accuracy (30) · **Flight:** detect + geotag (250)

The drones have no onboard computer, so a video frame does not carry its own pose. Every geotag
therefore depends on answering one question: **what was the drone's pose when this frame was
exposed?** SANJEEVANI's **Kala** module (Sanskrit: time) answers it in two independent ways. The primary path works for every camera drone, Walksnail or analog. The OSD backup exists only on Walksnail drones, because the analog deliverers carry no MSP OSD in this design.

```mermaid
flowchart LR
  subgraph PRI["Primary: calibrated delay + MAVLink pose"]
    direction TB
    CAP["Capture card<br/>t_capture"] --> TF["t_frame =<br/>t_capture − d_chain"]
    DT[("Delay table<br/>per drone · VRX · card")] --> TF
    BUF["MAVLink pose buffer<br/>10 Hz via Narada"] --> INT["Interpolate pose<br/>at t_frame"]
    TF --> INT
  end
  subgraph BAK["Backup: Walksnail OSD + tiny OCR"]
    direction TB
    ROI["OSD corner cells<br/>lat, lon, alt, hdg, roll, pitch"] --> OCR["Template OCR<br/>CPU, under 1 ms"]
    OCR --> PLAU["Plausibility gate<br/>speed, jumps"]
  end
  LED["Calibration LED<br/>flash via MAVLink relay"] --> DT
  PLAU -->|cross-correlate with log| DRIFT["Online delay<br/>re-estimate + drift alarm"]
  BUF --> DRIFT
  DRIFT --> DT
  INT --> GEO["Garuda geotag"]
  PLAU -->|telemetry lost| GEO
```

## 1. Primary path: calibrated delay + pose interpolation

**What is being measured.** `d_chain` is the time from photons hitting the camera sensor to
the frame being timestamped by Garuda's grab thread on the laptop. It covers the video link,
the receiver (Walksnail VRX or analog RX), the USB capture card and the driver queue. It differs per
chain, so it is stored
**per (drone SYSID, receiver serial, capture-card USB path)**. Swapping any part of a chain forces a
recalibration.

**Calibration marker [+BOM, ~3 g].** The camera looks straight down, so it cannot see the drone's
own buzzer or bay. Instead, a small high-brightness LED is fitted on one landing-gear leg so that
it sits in a corner of the image. It is wired to an FC relay/GPIO pin. A buzzer is not usable
(video has no audio), and a servo flick is only a fallback if the bay door is in view.

**Procedure (automatic, during the 5-min setup, no operator action):**

1. The GCS sends `MAV_CMD_DO_SET_RELAY` (or `DO_REPEAT_RELAY`) to blink the LED in a
   pseudo-random 8-pulse pattern. The GCS logs the send time of each command.
2. The FC reports each relay change back in telemetry. The GCS uses the **FC timestamp**
   (`SYSTEM_TIME` / message `time_boot_ms` mapped to laptop time with `TIMESYNC`), so radio
   latency drops out of the measurement.
3. The capture worker finds the LED blinks by watching brightness in its fixed corner region,
   and matches the pattern to the commands.
4. `d_chain` is the median of (blink seen in a captured frame) − (relay switched on the FC), and
   the spread gives the jitter. The run passes if the spread is ≤ 25 ms; otherwise the chain is
   flagged on the UI health bar.
5. The result is written to `delay_table.json` with the chain key and a time stamp.

Every camera drone in the fleet YAML calibrates in parallel in about 10 s (step "video-delay calibration" in the setup
budget, ARCHITECTURE.md §9).

**Clock discipline.** Telemetry and frames are both put on the laptop's monotonic clock:
`TIMESYNC` with each FC every 5 s gives an FC-to-laptop clock offset; capture workers stamp
frames with the same monotonic clock as they leave the driver.

**Pose at frame time.** Position (`GLOBAL_POSITION_INT`), attitude (`ATTITUDE`) and AGL
(`DISTANCE_SENSOR` or relative altitude) are streamed at **10 Hz** (C1: pose 10 Hz, everything else 2 Hz, to leave each telemetry link headroom for commands and RTCM). Each is linearly interpolated
(attitude with quaternion slerp) at `t_frame` from a 5 s ring buffer.

**Drift check (in flight, three ways).**
- **LED heartbeat:** the LED blinks once every 10 s through the whole mission, and each blink
  re-measures `d_chain`.
- **Lane-end turns:** at each lane end the drone yaws; image rotation (from optical flow) is
  cross-correlated with the `ATTITUDE` yaw rate to give a second delay estimate.
- **OSD cross-correlation:** see §2(b) below.
- **Alarm:** if any estimate moves more than 30 ms away from the table value for 3 checks in a
  row, the table is updated and the UI shows a "delay drift" warning. Geotags from that window
  get a larger σ.

## 2. Backup path: Walksnail OSD read by a tiny OCR model

**OSD setup on the FC (ArduPilot MSP DisplayPort).**
- `OSD_TYPE = 5` (MSP DisplayPort).
- `SERIALn_PROTOCOL = 42` (DisplayPort) on the UART going to the Ascent Lite.
- `MSP_OPTIONS` set as Walksnail requires.
- **Fixed elements, packed in one corner (bottom-left, 3 rows):**

| Element (ArduPilot OSD) | Use | Notes |
|---|---|---|
| `GPSLAT`, `GPSLONG` | Position, and the "fast-changing value" | Changes about 0.6 m per OSD refresh at 7 m/s, so the sequence works as a timestamp |
| `ALTITUDE` (relative) | Ground intersection | Resolution 1 m, a known limit |
| `HEADING` | Image rotation | 1° resolution |
| `ROLL_ANGLE`, `PITCH_ANGLE` | Ray tilt | 1° resolution |
| `FLTIME` | Coarse time (1 s) | Only resolves ambiguity; there is no ms timer element |

- **Optional precise counter:** a small FC Lua script can show `millis()` mod 10,000 in the OSD
  message line, giving an exact timestamp in every frame. **Bench-test whether this floods the
  MAVLink status text before adopting it.**

**OCR model.** The OSD font is fixed and the elements are on fixed character cells, so this is
not general OCR.
- **Default: template matching.** For each known cell, compare the 12×18 px patch against 16
  glyph templates (0–9, `.`, `-`, `N/S/E/W`) with normalised cross-correlation. This runs at
  < 1 ms per frame on the CPU, at 10 Hz per feed.
- **If HDMI scaling or compression blurs the glyphs:** a tiny CRNN (~0.3–1 MB ONNX, 4 conv layers
  + CTC) trained on synthetic renders of the OSD font with blur and noise, also CPU-only.
- **Gate:** a value is only accepted if it parses, is within the boundary, and implies speed
  < 20 m/s versus the last accepted value.

**What the OCR output is used for.**
- **(a) Fallback geotag when telemetry drops.** The geotagger uses the OCR'd lat/lon, relative
  altitude, heading and roll/pitch for that frame. Because the 1 m altitude and 1° angle steps
  are coarse, these tags carry a larger σ (≈ 2.5–3.5 m), are marked "OSD-tag" in Brahma's survivor table
  and on the UI, and are refined as soon as telemetry returns.
- **(b) Online delay re-estimate.** The OCR'd lat/lon sequence is cross-correlated with the logged
  `GLOBAL_POSITION_INT` track over a 10 s sliding window. The lag at the peak equals the video
  delay plus the OSD render lag. The OSD lag is constant per firmware, so it is measured once
  against the LED on the bench and subtracted.

**Detection is not blocked by the OSD.** Everything else on the OSD is switched off. The OSD
corner (about 8 % of the frame) is masked to grey before YOLO, and detections inside it are
ignored. Lane overlap covers that corner on the next lane.

**Unknowns to bench-test in week 1**

| Unknown | Why it matters | Test | If it fails |
|---|---|---|---|
| Does the Walksnail VRX HDMI output include the OSD overlay? | Without it there is no backup path | Plug VRX HDMI into a capture card with DisplayPort OSD enabled | Backup path dropped; rely on primary + LED heartbeat |
| OSD refresh rate over MSP DisplayPort | Sets the OCR sample rate and the delay re-estimate resolution | Film a fast-changing value against a reference clock | Below ~5 Hz: use OCR only for (a), not (b) |
| Digits shown for lat/lon | 6 decimals ≈ 0.11 m; fewer is too coarse | Read the OSD at a known surveyed point | Use the Lua counter for timing; lat/lon only for (a) |
| OSD render lag versus the camera image | Biases (b) | Compare against the LED on the bench | Subtract the measured constant |
| Glyph legibility after HDMI → MJPEG | OCR accuracy | Log 10 min of OSD crops, check the read rate | Switch to the tiny CRNN; raise capture quality |

## 3. Timing budget (geotag timing error, 1σ)

| Term | Primary (delay + MAVLink) | Backup (OSD only) |
|---|---:|---:|
| Delay calibration error (median of 8 pulses) | 5–10 ms | n/a |
| Frame-to-frame jitter (link, HDMI, USB) | ±20 ms | ±20 ms |
| Interpolation residual between 10 Hz pose samples (smooth survey flight) | ≤ 5 ms equivalent | n/a |
| `TIMESYNC` clock offset error | ~5 ms | n/a |
| OSD refresh quantisation (10 Hz, if confirmed) | n/a | ±50 ms |
| **Total timing error** | **≈ 25 ms → ≈ 0.18 m at 7 m/s** | **≈ 55 ms → ≈ 0.4 m at 7 m/s** |
| Plus pose-value error | 1.2 m GNSS, 0.44 m attitude (diagram 09) | 1.2 m GNSS + 1 m alt + 1° tilt steps → ≈ 2.5–3.5 m |

Rendered: [SVG](svg/09b-frame-sync.svg) · [PNG](png/09b-frame-sync.png)
