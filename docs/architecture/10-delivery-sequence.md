# 10 · Kit delivery sequence (finder drop and deliverer drop)

**Design-review row 6:** Payload Delivery & Drop Accuracy (25) · **Flight:** Zone A ≤ 1 m = 20 per drop (200)

Dhanvantari runs the whole drop from the GCS over MAVLink (via Narada). The drone only flies
**position targets** it receives. The survivor is re-tagged from directly overhead in the drone's
own downlinked video, using Garuda + Kala.

```mermaid
sequenceDiagram
  autonumber
  participant DH as Dhanvantari
  participant GA as Garuda + Kala
  participant NA as Narada
  participant FC as ArduCopter
  participant BAY as Payload bay
  DH->>NA: GUIDED, goto survivor at layer alt
  NA->>FC: SET_POSITION_TARGET_GLOBAL_INT
  FC-->>NA: COMMAND_ACK, position reached
  DH->>FC: descend to re-tag hover (≈ 8 m AGL)
  GA-->>DH: nadir re-tag: survivor lat/lon from this feed
  loop until error < 0.3 m, or 10 s timeout
    DH->>FC: new position target = re-tag + 0.3 m aim offset
    GA-->>DH: updated re-tag (≈ 150 ms old)
  end
  DH->>FC: descend to ≈ 3 m AGL, settle 1 s
  DH->>FC: DO_SET_SERVO (bay k, open)
  BAY-->>FC: release sensor
  FC-->>DH: servo / sensor state in telemetry
  DH-->>DH: DELIVERED (id, release lat/lon) → Brahma
  DH->>FC: climb, resume AUTO (finder) or staging (deliverer)
```

- **Position targets, not velocity commands (C2).** Each re-tag produces an absolute target, and the
  FC's own position controller flies to it. The ~150 ms video latency therefore cannot cause the
  oscillation a video-in-the-loop velocity controller would.
- **Nadir re-tag (C6).** Looking straight down from about 8 m removes most of the geotag error from
  the search pass, which comes from oblique angles, height and delay (09).
- **Aim point (C7):** 0.3 m from the survivor on the approach side. The box lands in Zone A but not
  on the person.
- **Release at ≈ 3 m AGL (C7).**
  - A 200 g box falls in about 0.8 s, so wind drift stays under 0.15 m in a 5 m/s wind.
  - Prop wash is still acceptable at this height.
- **10 s align timeout (C7).** If the error is not below 0.3 m in time, or the video drops out,
  Dhanvantari releases at the best position reached. A Zone B drop is better than a lost kit.
- **Automatic release is not manual intervention.** `DO_SET_SERVO` comes from Dhanvantari, not from
  the operator (Rule 8.16). There is no release button in Sanjaya.

| Drop error source (1σ) | Nadir re-tag (plan) | Search geotag only (fallback) |
|---|---|---|
| Survivor position | 0.2 m (nadir, low height) | 1.0–1.4 m (BOM GNSS, oblique) |
| Hover hold at release | 0.25 m | 0.25 m |
| Release dynamics (door, tumbling) | 0.15 m | 0.15 m |
| Wind drift during 0.8 s fall | 0.12 m | 0.12 m |
| **RSS** | **≈ 0.4 m → Zone A** | **≈ 1.1–1.5 m → Zone B** |

- **Bay safety:** Dhanvantari only sends the release when the drone is in its Deliver state, inside
  the fence, and below 4 m AGL. Each bay has a ground safety lock that is removed at preflight.

Rendered: [SVG](svg/10-delivery-sequence.svg) · [PNG](png/10-delivery-sequence.png)
