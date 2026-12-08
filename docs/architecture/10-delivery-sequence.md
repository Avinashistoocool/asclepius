# 10 · Kit delivery sequence

**Design-review row 6:** Payload Delivery & Drop Accuracy (25) · **Flight:** Zone A ≤ 1 m = 20 per drop (200)

```mermaid
sequenceDiagram
  autonumber
  participant TA as GCS TaskAllocator
  participant AG as Drone Agent
  participant PER as Perception
  participant FC as ArduCopter
  participant BAY as Payload bay
  TA->>AG: TASK(survivor id, fused lat/lon)
  AG-->>TA: ACK
  AG->>FC: GUIDED, goto aim point at layer alt
  FC-->>AG: arrived
  AG->>FC: descend to 10 m AGL
  PER-->>AG: re-detect, refined survivor position
  AG-->>TA: refined geotag
  loop until error < 0.3 m for 1 s
    PER-->>AG: pixel error
    AG->>FC: velocity correction
  end
  AG->>FC: descend to 4 m AGL (LiDAR), hold
  AG->>BAY: release bay k
  BAY-->>AG: released (sensor)
  AG-->>TA: DELIVERED(id, release lat/lon)
  AG->>FC: climb to layer alt, resume
```

- **Aim point:** 0.7 m from the survivor's fused position, on the side the drone approaches from,
  so the box lands inside Zone A without landing on the person.
- **Visual servoing in the final metres** removes most of the geotag error; RTK keeps the hover tight.
- **Release at 4 m AGL:** a 200 g box falls in ~0.9 s, so wind drift is small (< 0.2 m in 5 m/s wind);
  low enough to be accurate, high enough to keep prop wash and the drone away from people.

| Drop error source (1σ) | Error |
|---|---|
| Survivor position after re-detection | 0.15 m |
| Hover hold at release (RTK, calm–moderate wind) | 0.15 m |
| Release dynamics (door, tumbling) | 0.15 m |
| Wind drift during 0.9 s fall | 0.15 m |
| **RSS** | **≈ 0.3 m** → Zone A with large margin |

- **Bay design:** existing R01/R02 bottom-door bays with independent latch, closed/released sensor
  and ground safety pin. Drop is blocked unless the drone is in Deliver state, inside the fence
  and at 3–6 m AGL.

Rendered: [SVG](svg/10-delivery-sequence.svg) · [PNG](png/10-delivery-sequence.png)
