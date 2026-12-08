# Vishnu

**Supervisor: process watchdog + flight safety.**

Root launcher, heartbeat watchdog, auto-restart, ZMQ proxy; safety supervisor (geofence, battery, link/video loss, staggered RTL, landing sequencer).

| Inputs | Outputs |
|---|---|
| config, `sys.hb`, `mav.rx.*`, `state.*`, `ui.cmd` | spawn/restart, `mav.cmd` (prio 0), `vishnu.alert` |

Status: placeholder. Implementation starts once the system architecture is final.
Design: [SANJEEVANI.md](../../docs/software/SANJEEVANI.md).
