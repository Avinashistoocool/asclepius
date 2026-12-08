-- SANJEEVANI mission database: migration 0001 (DESIGN DRAFT, not yet used by code)
-- Design doc: docs/software/04-db-schema.md
-- Engine: SQLite 3 (WAL), one file per GCS at data/sanjeevani.db, local only.
-- Writer: Smriti only (records bus topics). Readers: Sanjaya (read-only), replay and analysis tools.
-- Times: REAL seconds since Unix epoch, GCS monotonic-corrected wall clock.
-- Coordinates: WGS84 degrees; altitudes in metres (alt_rel_m = above home).

PRAGMA foreign_keys = ON;

CREATE TABLE schema_migrations (
  version     INTEGER PRIMARY KEY,
  name        TEXT    NOT NULL,
  applied_at  REAL    NOT NULL
);

-- One row per run (SITL, replay or field).
CREATE TABLE missions (
  mission_id   INTEGER PRIMARY KEY,
  name         TEXT    NOT NULL,
  kind         TEXT    NOT NULL DEFAULT 'FIELD' CHECK (kind IN ('FIELD','SITL','REPLAY','BENCH')),
  phase        TEXT    NOT NULL DEFAULT 'IDLE'
               CHECK (phase IN ('IDLE','PREFLIGHT','READY','SEARCH','DELIVER','RTL','LANDED','DONE','ABORTED')),
  boundary     TEXT,                    -- GeoJSON polygon loaded by the operator (LOAD)
  home_lat     REAL, home_lon REAL, home_alt_m REAL,
  started_at   REAL    NOT NULL,
  t_start      REAL,                    -- operator START
  ended_at     REAL,
  notes        TEXT
);

-- Frozen copy of the fleet YAML used for a mission (config is adjustable, the record is not).
CREATE TABLE fleet_snapshots (
  snapshot_id  INTEGER PRIMARY KEY,
  mission_id   INTEGER NOT NULL REFERENCES missions(mission_id) ON DELETE CASCADE,
  preset       TEXT    NOT NULL,        -- e.g. '5+3', '3+2'
  source_path  TEXT,                    -- e.g. config/presets/5p3.yaml
  yaml_text    TEXT    NOT NULL,
  sha256       TEXT    NOT NULL,
  created_at   REAL    NOT NULL,
  UNIQUE (mission_id, sha256)
);

-- One row per airframe per mission, materialised from the snapshot.
CREATE TABLE drones (
  drone_id     INTEGER PRIMARY KEY,
  mission_id   INTEGER NOT NULL REFERENCES missions(mission_id) ON DELETE CASCADE,
  snapshot_id  INTEGER NOT NULL REFERENCES fleet_snapshots(snapshot_id),
  sysid        INTEGER NOT NULL CHECK (sysid BETWEEN 1 AND 254),
  name         TEXT    NOT NULL,
  role         TEXT    NOT NULL CHECK (role IN ('scout','deliverer','hunter-dropper')),
  radio        TEXT    NOT NULL,
  kits_loaded  INTEGER NOT NULL CHECK (kits_loaded BETWEEN 0 AND 2),
  search       INTEGER NOT NULL DEFAULT 1 CHECK (search IN (0,1)),
  video_type   TEXT    NOT NULL CHECK (video_type IN ('walksnail-hd','analog','none')),
  video_channel INTEGER,
  video_capture TEXT,
  sector_id    INTEGER,
  UNIQUE (mission_id, sysid),
  UNIQUE (mission_id, name)
);

-- Kit bays per drone (servo mapping from the YAML).
CREATE TABLE bays (
  bay_id       INTEGER PRIMARY KEY,
  drone_id     INTEGER NOT NULL REFERENCES drones(drone_id) ON DELETE CASCADE,
  bay_index    INTEGER NOT NULL,        -- 0-based order in drones[].bays
  servo        INTEGER NOT NULL,
  pwm_hold     INTEGER NOT NULL,
  pwm_release  INTEGER NOT NULL,
  state        TEXT    NOT NULL DEFAULT 'LOADED' CHECK (state IN ('LOADED','RESERVED','RELEASED','FAULT')),
  UNIQUE (drone_id, bay_index)
);

-- Drone state transitions (IDLE/SEARCH/TRANSIT/ALIGN/DROP/RTL/LANDED/LOST).
CREATE TABLE drone_states (
  id           INTEGER PRIMARY KEY,
  drone_id     INTEGER NOT NULL REFERENCES drones(drone_id) ON DELETE CASCADE,
  t            REAL    NOT NULL,
  state        TEXT    NOT NULL
               CHECK (state IN ('IDLE','SEARCH','TRANSIT','ALIGN','DROP','RTL','LANDED','LOST')),
  reason       TEXT
);

-- Decimated MAVLink telemetry (full-rate data stays in the tlog). ~2 Hz per drone.
CREATE TABLE telemetry (
  id           INTEGER PRIMARY KEY,
  drone_id     INTEGER NOT NULL REFERENCES drones(drone_id) ON DELETE CASCADE,
  t            REAL    NOT NULL,        -- GCS receive time
  t_boot_ms    INTEGER,                 -- FC time_boot_ms (TIMESYNC-corrected)
  lat REAL, lon REAL, alt_rel_m REAL, alt_amsl_m REAL,
  vx REAL, vy REAL, vz REAL,            -- m/s NED
  roll REAL, pitch REAL, yaw REAL,      -- rad
  heading_deg  REAL,
  gps_fix      INTEGER, gps_sats INTEGER, hdop REAL,
  battery_v    REAL, battery_pct REAL,
  flight_mode  TEXT,
  armed        INTEGER CHECK (armed IN (0,1)),
  mission_seq  INTEGER,
  link_ok      INTEGER CHECK (link_ok IN (0,1)),
  rssi         INTEGER
);

-- Calibrated video delay per drone/capture chain (Kala).
CREATE TABLE delay_chains (
  chain_id     INTEGER PRIMARY KEY,
  drone_id     INTEGER NOT NULL REFERENCES drones(drone_id) ON DELETE CASCADE,
  vrx          TEXT,
  capture      TEXT    NOT NULL,
  delay_ms     REAL    NOT NULL,
  drift_ms     REAL    NOT NULL DEFAULT 0,
  source       TEXT    NOT NULL CHECK (source IN ('SEED','LED','OSD')),
  t            REAL    NOT NULL
);

-- Frames that produced at least one detection (or were sampled for audit). Pixels live on disk.
CREATE TABLE frames (
  frame_id     INTEGER PRIMARY KEY,
  drone_id     INTEGER NOT NULL REFERENCES drones(drone_id) ON DELETE CASCADE,
  cam_seq      INTEGER NOT NULL,        -- per-camera frame counter
  t_capture    REAL    NOT NULL,        -- GCS time the capture card delivered it
  t_frame      REAL    NOT NULL,        -- t_capture - delay (Kala)
  chain_id     INTEGER REFERENCES delay_chains(chain_id),
  width        INTEGER, height INTEGER,
  -- pose used for the geotag (interpolated MAVLink, or OSD OCR backup)
  pose_src     TEXT    NOT NULL CHECK (pose_src IN ('MAVLINK','OSD')),
  pose_lat REAL, pose_lon REAL, pose_alt_rel_m REAL,
  pose_roll REAL, pose_pitch REAL, pose_yaw REAL,
  pose_gap_ms  REAL,                    -- distance to nearest MAVLink sample
  image_path   TEXT,                    -- optional saved frame / crop dir
  UNIQUE (drone_id, cam_seq)
);

-- Raw detector output (image space).
CREATE TABLE detections (
  det_id       INTEGER PRIMARY KEY,
  frame_id     INTEGER NOT NULL REFERENCES frames(frame_id) ON DELETE CASCADE,
  cls          TEXT    NOT NULL DEFAULT 'person',
  conf         REAL    NOT NULL CHECK (conf BETWEEN 0 AND 1),
  x1 REAL NOT NULL, y1 REAL NOT NULL, x2 REAL NOT NULL, y2 REAL NOT NULL,  -- px
  model        TEXT,                    -- weights file name
  crop_path    TEXT,
  purpose      TEXT    NOT NULL DEFAULT 'SEARCH' CHECK (purpose IN ('SEARCH','NADIR_RETAG'))
);

-- Ground projection of a detection (one per detection; separate so re-geotagging keeps history).
CREATE TABLE geotags (
  geotag_id    INTEGER PRIMARY KEY,
  det_id       INTEGER NOT NULL REFERENCES detections(det_id) ON DELETE CASCADE,
  lat          REAL    NOT NULL,
  lon          REAL    NOT NULL,
  sigma_m      REAL    NOT NULL CHECK (sigma_m >= 0),   -- 1-sigma horizontal error
  source       TEXT    NOT NULL CHECK (source IN ('MAVLINK','OSD')),
  method       TEXT    NOT NULL DEFAULT 'FLAT_RAYCAST',
  t            REAL    NOT NULL,
  survivor_id  INTEGER REFERENCES survivors(survivor_id)  -- set when fused
);

-- Fused survivor tracks (Brahma gate: <= 3 m, >= 2 hits or 1 hit with conf >= 0.8).
CREATE TABLE survivors (
  survivor_id  INTEGER PRIMARY KEY,
  mission_id   INTEGER NOT NULL REFERENCES missions(mission_id) ON DELETE CASCADE,
  sid          INTEGER NOT NULL,        -- Brahma's id, shown in Sanjaya
  lat          REAL    NOT NULL,
  lon          REAL    NOT NULL,
  sigma_m      REAL    NOT NULL,
  n_hits       INTEGER NOT NULL DEFAULT 1,
  status       TEXT    NOT NULL DEFAULT 'CANDIDATE'
               CHECK (status IN ('CANDIDATE','CONFIRMED','ASSIGNED','DELIVERED','REJECTED')),
  first_seen   REAL    NOT NULL,
  last_seen    REAL    NOT NULL,
  found_by     INTEGER REFERENCES drones(drone_id),
  UNIQUE (mission_id, sid)
);

-- Delivery tasks (Dhanvantari). One kit-bay to one survivor.
CREATE TABLE deliveries (
  delivery_id  INTEGER PRIMARY KEY,
  mission_id   INTEGER NOT NULL REFERENCES missions(mission_id) ON DELETE CASCADE,
  tid          INTEGER NOT NULL,        -- Dhanvantari task id
  survivor_id  INTEGER NOT NULL REFERENCES survivors(survivor_id),
  drone_id     INTEGER NOT NULL REFERENCES drones(drone_id),
  bay_id       INTEGER NOT NULL REFERENCES bays(bay_id),
  kind         TEXT    NOT NULL CHECK (kind IN ('DROP_OWN','DELIVER')),
  state        TEXT    NOT NULL DEFAULT 'PENDING'
               CHECK (state IN ('PENDING','ACTIVE','ALIGNING','RELEASED','DONE','FAILED','CANCELLED')),
  cost         REAL,                    -- Hungarian cost (s or m)
  t_assigned   REAL    NOT NULL,
  t_arrived    REAL,
  t_done       REAL,
  fail_reason  TEXT,
  UNIQUE (mission_id, tid)
);

-- The physical release (at most one per delivery).
CREATE TABLE drops (
  drop_id      INTEGER PRIMARY KEY,
  delivery_id  INTEGER NOT NULL UNIQUE REFERENCES deliveries(delivery_id) ON DELETE CASCADE,
  t_release    REAL    NOT NULL,
  lat REAL NOT NULL, lon REAL NOT NULL, alt_rel_m REAL,
  target_lat   REAL, target_lon REAL,   -- aim point (0.3 m offset beside survivor)
  miss_m       REAL,                    -- distance release point to aim point
  aligned      INTEGER NOT NULL CHECK (aligned IN (0,1)),   -- 0 = released on 10 s timeout
  retag_used   INTEGER NOT NULL DEFAULT 0 CHECK (retag_used IN (0,1)),
  servo_acked  INTEGER NOT NULL DEFAULT 0 CHECK (servo_acked IN (0,1)),
  attempts     INTEGER NOT NULL DEFAULT 1
);

-- Everything else: alerts, operator commands, phase changes, process restarts, warnings.
CREATE TABLE events (
  event_id     INTEGER PRIMARY KEY,
  mission_id   INTEGER REFERENCES missions(mission_id) ON DELETE CASCADE,
  drone_id     INTEGER REFERENCES drones(drone_id),
  t            REAL    NOT NULL,
  source       TEXT    NOT NULL,        -- module: brahma, vishnu, narada, ...
  topic        TEXT    NOT NULL,        -- bus topic, e.g. vishnu.alert, ui.cmd, sys.restart
  level        TEXT    NOT NULL DEFAULT 'INFO' CHECK (level IN ('DEBUG','INFO','WARN','ERROR','CRITICAL')),
  message      TEXT,
  payload      TEXT                     -- JSON
);

CREATE INDEX ix_telemetry_drone_t   ON telemetry(drone_id, t);
CREATE INDEX ix_drone_states_drone  ON drone_states(drone_id, t);
CREATE INDEX ix_frames_drone_t      ON frames(drone_id, t_frame);
CREATE INDEX ix_detections_frame    ON detections(frame_id);
CREATE INDEX ix_geotags_det         ON geotags(det_id);
CREATE INDEX ix_geotags_survivor    ON geotags(survivor_id);
CREATE INDEX ix_survivors_status    ON survivors(mission_id, status);
CREATE INDEX ix_deliveries_state    ON deliveries(mission_id, state);
CREATE INDEX ix_events_mission_t    ON events(mission_id, t);
CREATE INDEX ix_events_topic        ON events(topic, t);

-- Latest pose per drone, for Sanjaya's fleet view.
CREATE VIEW v_fleet_latest AS
SELECT d.mission_id, d.drone_id, d.sysid, d.name, d.role, d.video_type,
       t.t, t.lat, t.lon, t.alt_rel_m, t.heading_deg, t.battery_pct, t.flight_mode, t.link_ok,
       d.kits_loaded - (SELECT COUNT(*) FROM bays b WHERE b.drone_id = d.drone_id AND b.state = 'RELEASED') AS kits_left
FROM drones d
LEFT JOIN telemetry t ON t.id = (SELECT id FROM telemetry WHERE drone_id = d.drone_id ORDER BY t DESC LIMIT 1);

INSERT INTO schema_migrations(version, name, applied_at) VALUES (1, '0001_init', strftime('%s','now'));
PRAGMA user_version = 1;
