# 06 · Per-drone mission state machine

**Design-review row 7:** Autonomous Mission Execution (30) · **Flight:** zero manual intervention (avoids −50 per input)

Every transition below is automatic. The only operator inputs are START (top) and
RECALL / ABORT, which are handled by the failsafe machine (diagram 11).

```mermaid
stateDiagram-v2
  [*] --> Preflight
  Preflight --> Ready: checks pass
  Ready --> Takeoff: operator START
  Takeoff --> Transit: at layer altitude
  Transit --> Search: sector entry
  Search --> Search: survivor seen, report
  Search --> Deliver: task due at lane end
  Deliver --> Search: drop done, sector left
  Search --> Bid: sector complete
  Bid --> Deliver: task won
  Bid --> Assist: no task, kits left
  Assist --> Bid: help sector done
  Bid --> RTL: nothing left to do
  RTL --> Land: over own slot
  Land --> [*]: disarmed
```

- **Preflight** (automatic, during setup): RTK fix, battery, both links, camera + detector
  heartbeat, bay latch-closed sensors, fence and mission read back.
- **Deliver** is expanded in diagram 10.
- **Assist** re-sweeps the unfinished part of a lost or slow drone's sector, so coverage stays
  at 100 % if a drone drops out.
- **Bid** asks the TaskAllocator (diagram 08) for the next job; the GCS decides, the drone obeys.

Rendered: [SVG](svg/06-drone-state-machine.svg) · [PNG](png/06-drone-state-machine.png)
