# SANJEEVANI bus contract (schema_version 1)

This is the stable interface between SANJEEVANI processes and both Sanjaya front ends:
- the web app (`sanjeevani/sanjaya/`)
- the PySide6 desktop app (`sanjeevani/sanjaya/desktop/`)

The code is the source of truth: [`contract.py`](contract.py). This page explains it.
Design: [SANJEEVANI.md §3](../../docs/software/SANJEEVANI.md).

## Endpoints (loopback only)

| Endpoint | Socket (owner) | Use |
|---|---|---|
| `tcp://127.0.0.1:5550` | XSUB bind (Vishnu proxy) | Publishers `connect` a PUB here |
| `tcp://127.0.0.1:5551` | XPUB bind (Vishnu proxy) | Subscribers `connect` a SUB here |
| `tcp://127.0.0.1:5552` | ROUTER bind (Brahma) | Operator commands (REQ or DEALER) |
| `tcp://127.0.0.1:5553` | ROUTER bind (Narada) | `mav.cmd` requests with ACK/NACK |
| `http://127.0.0.1:8080` | Sanjaya web | Browser UI |

Nothing binds to any other interface (Rule 8.17, no external network).

## Wire format

- **PUB/SUB:** two frames, `[topic utf-8, msgpack(payload)]`. Subscribe by topic prefix.
- **Payload:** a msgpack map. It always carries these envelope keys:
  - `schema_version` = 1
  - `topic`
  - `src` (process name)
  - `t` (unix seconds)
  - `seq`
- **Fields:** readers ignore unknown fields. Within a version, fields can only be added.

## Topics

| Topic | Publisher | Body fields |
|---|---|---|
| `mav.rx.<sysid>` | Narada | `sysid, msg` (MAVLink type), `data` (dict) |
| `mav.cmd` (REQ to 5553) | Vishnu (prio 0), Brahma (1), Dhanvantari (2) | `sysid, kind, args, prio, req_id` |
| `mav.cmd.result` | Narada | `req_id, sysid, kind, ok, detail` |
| `garuda.det` | Garuda | `sysid, cam_seq, t_capture, t_frame, bbox, conf, cls, pose_src` (MAVLINK/OSD), `lat, lon, sigma_m, purpose` |
| `garuda.frame` | Garuda capture | `sysid, cam, slot, seq, t_capture, shm, width, height` (shared-memory ring, 3 slots per camera) |
| `garuda.video` | Garuda capture | `sysid, ok, fps, last_frame_age_s` |
| `kala.pose` | Kala | `sysid, t_frame, lat, lon, alt_rel_m, roll, pitch, yaw, pose_src, gap_ms` |
| `kala.delay` | Kala | `sysid, delay_ms, drift_ms, source` |
| `state.mission` | Brahma | `phase, preset, t_start, clock_s, boundary, warnings, progress` |
| `state.drones` | Brahma | `drones: [DroneRow]` |
| `state.survivors` | Brahma | `survivors: [SurvivorRow]` |
| `state.tasks` | Brahma | `tasks: [TaskRow]` |
| `dhanvantari.task` | Dhanvantari | `tid, sid, sysid, bay, kind, state, cost` |
| `vishnu.alert` | Vishnu | `level` (INFO/WARN/ERROR/CRITICAL), `sysid, code, text` |
| `ui.cmd` | Brahma (accepted commands only) | `cmd, args, req_id, operator` |
| `plan.missions` | Vishwakarma | `missions` |
| `sys.hb` | every process, 5 Hz | `proc, pid` |
| `sys.health` | Vishnu | `procs: [{name, pid, alive, restarts, last_hb_age_s}]` |
| `sys.event` | any | `level, text, data` |

Brahma publishes `state.*` at 5 Hz and on change. Front ends render only from `state.*`, `vishnu.alert`,
`garuda.*` and `sys.*`, and never write state.

### Row shapes

- **DroneRow:**
  - `sysid, name, role, state`, where `state` is IDLE/SEARCH/TRANSIT/ALIGN/DROP/RTL/LANDED/LOST
  - `mode, armed, lat, lon, alt_rel_m, heading_deg, battery_pct, link_ok`
  - `video_type, video_ok, kits_left, sector_id, task_tid`
- **SurvivorRow:**
  - `sid, lat, lon, sigma_m, n_hits`
  - `status`: CANDIDATE/CONFIRMED/ASSIGNED/DELIVERED/REJECTED
  - `first_seen, found_by, delivered_by`
- **TaskRow:**
  - `tid, sid, sysid, bay`
  - `kind`: DROP_OWN/DELIVER
  - `state`: PENDING/ACTIVE/ALIGNING/RELEASED/DONE/FAILED/CANCELLED
  - `cost, t_assigned, t_release`

Mission phases: SETUP → READY → SEARCH → DELIVER → RECALL → DONE.

## Operator command API

Send a REQ to `tcp://127.0.0.1:5552`:

```text
{schema_version: 1, cmd: "LOAD"|"START"|"ABORT"|"RECALL", args: {...}, req_id: str, operator: str}
```

The reply is `{schema_version, req_id, ok, detail, phase}`.

| Command | Args | Allowed in phase |
|---|---|---|
| `LOAD` | `boundary: [[lat, lon], ...]` (≥ 3 points) | SETUP, READY (before START) |
| `START` | none | READY |
| `RECALL` | none | SEARCH, DELIVER |
| `ABORT` | none | any phase except DONE |

These four are the only commands (annex 1180). After START, only RECALL and ABORT are accepted.
Brahma republishes each accepted command on `ui.cmd`, and Vishnu executes RECALL/ABORT (staggered RTL / LAND).
