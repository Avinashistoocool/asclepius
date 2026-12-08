# 10 · Kit delivery sequence (scout first-find and deliverer)

**Design-review row 6:** Payload Delivery & Drop Accuracy (25) · **Flight:** Zone A ≤ 1 m = 20 per drop (200)

The whole drop is run by the GCS Delivery controller over MAVLink. The drone only flies the
commands it receives; the survivor is centred using the drone's own downlinked video.

```mermaid
sequenceDiagram
  autonumber
  participant TA as GCS TaskAllocator
  participant DC as GCS Delivery ctrl
  participant VID as GCS video + detector
  participant FC as ArduCopter
  participant BAY as Payload bay
  TA->>DC: task (survivor id, fused lat/lon, drone, bay k)
  DC->>FC: set GUIDED, goto aim point at layer alt
  FC-->>DC: COMMAND_ACK, position reached
  DC->>FC: descend to 6 m AGL
  VID-->>DC: re-detect survivor in this drone's feed
  loop until pixel error < 0.3 m for 1.5 s
    VID-->>DC: pixel error (≈150 ms old)
    DC->>FC: SET_POSITION_TARGET velocity (gentle gain)
  end
  DC->>FC: descend to 4 m AGL, hold 1 s
  DC->>FC: DO_SET_SERVO (bay k, open)
  BAY-->>FC: release sensor
  FC-->>DC: servo / sensor state in telemetry
  DC-->>TA: DELIVERED (id, release lat/lon)
  DC->>FC: climb, resume AUTO (scout) or staging (deliverer)
```

- **Aim point:** 0.7 m from the survivor, on the approach side, so the box lands in Zone A
  without landing on the person.
- **Latency is fine at hover:** the alignment loop works on ≈ 150 ms old frames, so it uses low
  gains and a speed limit of 0.5 m/s, and only releases after the error has stayed small for 1.5 s.
- **Automatic release is not manual intervention:** `DO_SET_SERVO` is sent by the Delivery
  controller, not by the operator (Rule 8.16). There is no release button in the UI.
- **If the video drops out during alignment:** hold 5 s, then release on the GNSS position (Zone
  B/C rather than lose the kit) and log it.
- **Release at 4 m AGL:** a 200 g box falls in ~0.9 s, so wind drift is small (< 0.2 m in 5 m/s
  wind) and the prop wash stays away from people.

| Drop error source (1σ) | Video-aligned (plan) | GNSS only (fallback) |
|---|---|---|
| Survivor position | 0.2 m (centred in image) | 1.0–1.4 m (BOM GNSS geotag) |
| Hover hold at release | 0.25 m (BOM GNSS, short hold) | 0.25 m |
| Release dynamics (door, tumbling) | 0.15 m | 0.15 m |
| Wind drift during 0.9 s fall | 0.15 m | 0.25 m |
| **RSS** | **≈ 0.4 m → Zone A** | **≈ 1.1–1.5 m → Zone B** |

- **Bay safety:** the GCS only sends the release in the Deliver state, inside the fence and at
  3–6 m AGL; each bay has a ground safety lock removed at preflight.

Rendered: [SVG](svg/10-delivery-sequence.svg) · [PNG](png/10-delivery-sequence.png)
