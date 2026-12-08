# 10 · Kit delivery sequence (scout first-find and deliverer)

**Design-review row 6:** Payload Delivery & Drop Accuracy (25) · **Flight:** Zone A ≤ 1 m = 20 per drop (200)

Both drone types run the same Deliver behaviour. A scout starts it from its search lane with the
survivor already in view. A deliverer starts it from the staging point and re-acquires the
survivor with its downward camera on arrival.

```mermaid
sequenceDiagram
  autonumber
  participant TA as GCS TaskAllocator
  participant AG as Drone Agent
  participant CAM as Camera + detector
  participant FC as ArduCopter
  participant BAY as Payload bay
  TA->>AG: TASK(survivor id, fused lat/lon)
  AG-->>TA: ACK
  AG->>FC: GUIDED, goto aim point at layer alt
  FC-->>AG: arrived
  AG->>FC: descend to 10 m AGL
  CAM-->>AG: re-detect survivor (local crop)
  AG-->>TA: refined geotag
  loop until error < 0.3 m for 1 s
    CAM-->>AG: pixel error
    AG->>FC: velocity correction
  end
  AG->>FC: descend to 4 m AGL (LiDAR), hold
  AG->>BAY: release bay k
  BAY-->>AG: released (sensor)
  AG-->>TA: DELIVERED(id, release lat/lon)
  AG->>FC: climb, resume search or staging
```

- **Aim point:** 0.7 m from the survivor's fused position, on the side the drone approaches from,
  so the box lands inside Zone A without landing on the person.
- **Scout:** it uses the Hailo detector on its search camera. It resumes its lane afterwards.
- **Deliverer:** it runs a small CPU detector on a 640 px crop around the expected position.
  The search is already done, so ~5 FPS is enough while hovering. Afterwards it returns to staging
  or RTLs if empty.
- **If the deliverer has no camera** (the open decision in ARCHITECTURE.md §4): steps 6–9 are
  skipped, and the drop uses the fused geotag and RTK hover alone. The expected error is ≈ 0.5 m:
  still Zone A, but with much less margin.
- **Release at 4 m AGL:** a 200 g box falls in ~0.9 s, so wind drift is small (< 0.2 m in 5 m/s
  wind). That is low enough to be accurate and high enough to keep prop wash and the drone away
  from people.

| Drop error source (1σ) | With visual alignment | GNSS only |
|---|---|---|
| Survivor position | 0.15 m (re-detected) | 0.30 m (fused geotag) |
| Hover hold at release (RTK) | 0.15 m | 0.15 m |
| Release dynamics (door, tumbling) | 0.15 m | 0.15 m |
| Wind drift during 0.9 s fall | 0.15 m | 0.25 m (uncorrected) |
| **RSS** | **≈ 0.3 m** | **≈ 0.5 m** |

- **Bay safety:** a drop is blocked unless the drone is in Deliver state, inside the fence and at
  3–6 m AGL.

Rendered: [SVG](svg/10-delivery-sequence.svg) · [PNG](png/10-delivery-sequence.png)
