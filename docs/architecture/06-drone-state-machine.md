# 06 · Per-drone mission state machine (scout and deliverer)

**Design-review row 7:** Autonomous Mission Execution (30) · **Flight:** zero manual intervention (avoids −50 per input)

Both drone types run the same agent and state machine; the role only decides which branch is used.
Every transition is automatic. The only operator inputs are START and RECALL / ABORT, which the
failsafe machine handles (diagram 11).

```mermaid
stateDiagram-v2
  [*] --> Preflight
  Preflight --> Ready: checks pass
  Ready --> Takeoff: operator START
  Takeoff --> Search: scout, sector entry
  Takeoff --> Standby: deliverer, at staging
  Search --> Search: survivor seen, report
  Search --> Deliver: first find, own kit
  Deliver --> Search: scout, drop done
  Standby --> Deliver: task assigned
  Deliver --> Standby: deliverer, kits left
  Search --> Assist: sector done, help needed
  Assist --> Deliver: task with spare kit
  Search --> RTL: sector done
  Standby --> RTL: no tasks left
  Deliver --> RTL: kits empty
  RTL --> Land: over own slot
  Land --> [*]: disarmed
```

- **Preflight** (automatic, during setup): RTK fix, battery, both links, camera and detector
  heartbeat, bay latch-closed sensors, fence and mission read back.
- **Scout:** searches its sector. On its first confirmed survivor it switches to Deliver, drops
  its one kit, then resumes the sector from the same lane. Further finds are reported only.
- **Deliverer:** loiters at the staging point (field centre, its own altitude layer). When a task
  is assigned it delivers, then returns to Standby while it still has kits.
- **Assist:** a scout that finishes early re-sweeps part of a lost or slow scout's sector, so
  coverage stays at 100 %. A scout that never found anyone still has its kit, so it can take a drop.
- **Deliver** is expanded in diagram 10.

Rendered: [SVG](svg/06-drone-state-machine.svg) · [PNG](png/06-drone-state-machine.png)
