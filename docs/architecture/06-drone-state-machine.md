# 06 · Per-drone mission state machine (scout and deliverer)

**Design-review row 7:** Autonomous Mission Execution (30) · **Flight:** zero manual intervention (avoids −50 per input)

These states live in **Brahma** (SANJEEVANI's state store), one instance per drone declared in the fleet YAML. Searching drones are scouts (5+3) or hunter-droppers (3+2). Each state maps to an
ArduCopter mode the GCS sets over MAVLink (shown in brackets). Every transition is automatic.
The only operator inputs are START and RECALL / ABORT, handled by the failsafe machine (diagram 11).

```mermaid
stateDiagram-v2
  [*] --> Preflight
  Preflight --> Ready: checks pass
  Ready --> Takeoff: operator START
  Takeoff --> Search: scout [AUTO]
  Takeoff --> Standby: deliverer [GUIDED loiter]
  Search --> Search: survivor seen, report
  Search --> Deliver: first find, own kit [GUIDED]
  Deliver --> Search: scout, drop done [AUTO resume]
  Standby --> Deliver: task assigned [GUIDED]
  Deliver --> Standby: deliverer, kits left
  Search --> Assist: sector done, help needed
  Assist --> Deliver: task with spare kit
  Search --> RTL: sector done [RTL]
  Standby --> RTL: no tasks left
  Deliver --> RTL: kits empty
  RTL --> Land: over own slot
  Land --> [*]: disarmed
```

- **Preflight** (automatic, during setup): GNSS fix, battery, telemetry, video feed live on its
  capture card (or a Rule 8.14 warning for `video.type: none`), Kala delay calibrated, bay latch-closed sensors, fence, mission and failsafe params (`FS_OPTIONS`, RC failsafe) read back.
- **Scout:** flies its sector as an uploaded AUTO mission. On its first confirmed survivor Dhanvantari
  switches it to GUIDED, runs the drop (diagram 10) and then resumes AUTO at the same waypoint
  (`MISSION_SET_CURRENT`). Further finds are reported only.
- **Deliverer:** loiters at the staging point (field centre, its own altitude layer). When Dhanvantari's Hungarian solve
  assigns a task it flies the GUIDED leg, drops, then returns to Standby while it still has kits.
- **Assist:** a scout that finishes early gets a new AUTO mission covering part of a lost or slow
  scout's sector. A scout that never found anyone still has its kit and can take a drop.

Rendered: [SVG](svg/06-drone-state-machine.svg) · [PNG](png/06-drone-state-machine.png)
