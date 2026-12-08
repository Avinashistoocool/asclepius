# 04 — SANJEEVANI mission database (design)

> Status: **design only**. No code uses it yet; implementation waits for the final system architecture.
> Draft migration: [db/0001_init.sql](db/0001_init.sql) (compiles on SQLite 3; `PRAGMA user_version = 1`).
> Related: [03 Data model](03-data-model.md) (in-memory objects) · [SANJEEVANI.md](SANJEEVANI.md)

## Decisions

| Topic | Choice |
|---|---|
| Engine | SQLite 3 in WAL mode, one file `data/sanjeevani.db` on the GCS laptop. Local only, no server, no network. |
| Writer | **Smriti only.** It subscribes to the bus and records it. Brahma keeps live state in memory + `journal.jsonl` (crash recovery); the DB is the queryable record. |
| Readers | Sanjaya (read-only connection), replay, post-flight analysis. |
| Migrations | Numbered SQL files `NNNN_name.sql`, applied in order, tracked in `schema_migrations` and `PRAGMA user_version`. Forward-only. |
| Time | `REAL` seconds since the Unix epoch on the GCS clock. `t_frame = t_capture − delay_ms` (Kala). |
| Position | WGS84 degrees; `alt_rel_m` is above home. |
| Big data | Pixels, MP4 and full-rate tlogs stay on disk. The DB holds paths, decimated telemetry (~2 Hz per drone) and only the frames that produced detections. |
| Config | The fleet YAML is adjustable, so each mission stores a frozen `fleet_snapshots` copy (text + sha256), and `drones`/`bays` are materialised from it. |

## Changes from 03-data-model.md

- `Detection` is split into **frames** (pose and timing, shared by all boxes in a frame), **detections** (image-space box) and **geotags** (ground position with `sigma_m` and `source` = MAVLINK/OSD). Re-geotagging after a Kala delay correction adds a row instead of overwriting one.
- `Task` becomes **deliveries**; the physical release is a separate **drops** row (miss distance, aligned vs. 10 s timeout, servo ACK, attempts).
- New **bays** (servo mapping and per-bay state), **drone_states** (transition history), **telemetry**, **delay_chains** (with `SEED` for the YAML seed value) and **events** (alerts, operator commands, restarts, warnings).
- Extra enum values: survivor `REJECTED`, delivery `CANCELLED`, detection purpose `NADIR_RETAG`.
- View `v_fleet_latest` gives Sanjaya the latest pose and `kits_left` per drone.

## ER diagram

```mermaid
erDiagram
  missions ||--|{ fleet_snapshots : "frozen config"
  fleet_snapshots ||--|{ drones : materialises
  missions ||--|{ drones : flies
  drones ||--|{ bays : carries
  drones ||--o{ drone_states : transitions
  drones ||--o{ telemetry : reports
  drones ||--o{ delay_chains : "Kala calib"
  drones ||--o{ frames : captures
  delay_chains |o--o{ frames : "times"
  frames ||--|{ detections : contains
  detections ||--o{ geotags : "projected to"
  survivors |o--o{ geotags : "fused from"
  missions ||--o{ survivors : finds
  survivors ||--o{ deliveries : "served by"
  drones ||--o{ deliveries : executes
  bays ||--o{ deliveries : uses
  deliveries ||--o| drops : "released as"
  missions ||--o{ events : logs

  missions {
    int mission_id PK
    text name
    text kind "FIELD SITL REPLAY BENCH"
    text phase
    text boundary "GeoJSON"
    real started_at
  }
  fleet_snapshots {
    int snapshot_id PK
    int mission_id FK
    text preset "5+3 or 3+2"
    text yaml_text
    text sha256
  }
  drones {
    int drone_id PK
    int mission_id FK
    int snapshot_id FK
    int sysid "1-254"
    text name
    text role "scout deliverer hunter-dropper"
    int kits_loaded
    text video_type "walksnail-hd analog none"
    text video_capture
  }
  bays {
    int bay_id PK
    int drone_id FK
    int bay_index
    int servo
    text state "LOADED RESERVED RELEASED FAULT"
  }
  drone_states {
    int id PK
    int drone_id FK
    real t
    text state "IDLE SEARCH TRANSIT ALIGN DROP RTL LANDED LOST"
  }
  telemetry {
    int id PK
    int drone_id FK
    real t
    real lat
    real lon
    real alt_rel_m
    real battery_pct
    text flight_mode
    int link_ok
  }
  delay_chains {
    int chain_id PK
    int drone_id FK
    text capture
    real delay_ms
    real drift_ms
    text source "SEED LED OSD"
  }
  frames {
    int frame_id PK
    int drone_id FK
    int chain_id FK
    int cam_seq
    real t_capture
    real t_frame
    text pose_src "MAVLINK OSD"
    real pose_lat
    real pose_lon
  }
  detections {
    int det_id PK
    int frame_id FK
    text cls
    real conf
    real x1_y1_x2_y2 "bbox px"
    text purpose "SEARCH NADIR_RETAG"
  }
  geotags {
    int geotag_id PK
    int det_id FK
    int survivor_id FK
    real lat
    real lon
    real sigma_m
    text source "MAVLINK OSD"
  }
  survivors {
    int survivor_id PK
    int mission_id FK
    int sid
    real lat
    real lon
    real sigma_m
    int n_hits
    text status "CANDIDATE CONFIRMED ASSIGNED DELIVERED REJECTED"
  }
  deliveries {
    int delivery_id PK
    int survivor_id FK
    int drone_id FK
    int bay_id FK
    text kind "DROP_OWN DELIVER"
    text state "PENDING ACTIVE ALIGNING RELEASED DONE FAILED CANCELLED"
    real cost
  }
  drops {
    int drop_id PK
    int delivery_id FK
    real t_release
    real miss_m
    int aligned
    int servo_acked
  }
  events {
    int event_id PK
    int mission_id FK
    int drone_id FK
    real t
    text source
    text topic
    text level
    text payload "JSON"
  }
```

Rendered: [SVG](svg/04-db-schema.svg) · [PNG](png/04-db-schema.png)

## Tables

| Table | Written on | Rows per mission (8 drones, 20 min) |
|---|---|---|
| `missions` | LOAD, START, phase change, end | 1 |
| `fleet_snapshots` | LOAD | 1 |
| `drones`, `bays` | LOAD | 8, ~13 |
| `drone_states` | `state.*` drone change | ~100 |
| `telemetry` | `mav.rx.*`, decimated to 2 Hz | ~19 k |
| `delay_chains` | `kala.delay` | ~10–50 |
| `frames`, `detections`, `geotags` | `garuda.det` | ~1–5 k |
| `survivors` | `state.survivors` change | ≤ ~20 |
| `deliveries`, `drops` | `dhanvantari.task` | ≤ ~15 |
| `events` | `vishnu.alert`, `ui.cmd`, `sys.*`, warnings | ~100s |

Total is a few MB per mission. Smriti batches inserts in one transaction per 200 ms.

## Open points (to settle with the final architecture)

- Store full-rate telemetry in the DB or only in the tlog (currently: tlog only).
- Whether `sector_id` / planned lanes from Vishwakarma get their own table.
- Exact `sigma_m` model for OSD-sourced poses (see 09b frame sync).
