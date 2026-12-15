# Team Asclepius: NIDAR 2026-27 PS1 RescueSwarm

Team Asclepius's entry for **NIDAR 2026-27 Problem Statement 1 (RescueSwarm)**: a search-and-rescue
drone swarm. Scout drones search a field, a YOLO detector on the ground station finds and geotags
survivors, and delivery drones drop survival kits on them.

The ground software is **SANJEEVANI**. It runs **fully offline on one GCS laptop**: there is no
companion computer, no ROS, no cloud and no internet at runtime.

## Architecture (v0.4)

The full design is in [`docs/architecture/ARCHITECTURE.md`](docs/architecture/ARCHITECTURE.md): a
one-page poster, 14 diagrams, key decisions, and the weight and time budgets.

![SANJEEVANI architecture v0.4, one-page overview](docs/architecture/png/00-one-page.png)

Summary:
- The drones fly plain ArduCopter, each with its own video link. Walksnail HD feeds come in through
  HDMI capture and analog feeds through analog capture, both as peripherals of the GCS laptop.
- MAVLink telemetry and commands use the radios on the same laptop.
- All modules are Python processes on that laptop. They talk over a **ZeroMQ bus bound to
  `127.0.0.1` only**.
- The operator has exactly four commands: **LOAD, START, ABORT, RECALL**. Everything else is autonomous.

## SANJEEVANI modules

Software design: [`docs/software/SANJEEVANI.md`](docs/software/SANJEEVANI.md),
with detail in [modules](docs/software/01-modules.md), [frame-to-drop](docs/software/02-frame-to-drop.md),
[data model](docs/software/03-data-model.md) and [DB schema](docs/software/04-db-schema.md).

| Module | Role | Package |
|---|---|---|
| **Brahma** | Mission orchestrator and the single state store; owns the phase machine (SETUP, READY, SEARCH, DELIVER, RECALL, DONE) | [`sanjeevani/brahma/`](sanjeevani/brahma/) |
| **Garuda** | Video capture, YOLO detection and geotagging on the capture-card feeds | [`sanjeevani/garuda/`](sanjeevani/garuda/) |
| **Kala** | Frame-to-pose time sync (calibrated delay, OSD OCR backup) | [`sanjeevani/kala/`](sanjeevani/kala/) |
| **Dhanvantari** | Task allocation (Hungarian) and the delivery/drop controller | [`sanjeevani/dhanvantari/`](sanjeevani/dhanvantari/) |
| **Sanjaya** | Operator UI: a web front end and a native desktop front end | [`sanjeevani/sanjaya/`](sanjeevani/sanjaya/) |
| **Narada** | MAVLink link layer; the only module that touches the radios | [`sanjeevani/narada/`](sanjeevani/narada/) |
| **Vishnu** | Supervisor: launches and auto-restarts the processes, and runs the drone failsafes | [`sanjeevani/vishnu/`](sanjeevani/vishnu/) |
| **Smriti** | Logger and replay; the single writer of the SQLite mission database | [`sanjeevani/smriti/`](sanjeevani/smriti/) |
| **Vishwakarma** | Planner: sectors, search lanes and missions | [`sanjeevani/vishwakarma/`](sanjeevani/vishwakarma/) |

The bus topics, message schemas and the command API live in
[`sanjeevani/common/`](sanjeevani/common/) ([`CONTRACT.md`](sanjeevani/common/CONTRACT.md)).
Both Sanjaya front ends and all workers use this contract.

## Fleet presets

The fleet is an adjustable YAML file. The layout, the video wall and the allocation all follow it.

| Preset | File | Drones | Kits |
|---|---|---|---|
| **5+3** | [`config/presets/5p3.yaml`](config/presets/5p3.yaml) | 5 scouts (Walksnail HD) + 3 deliverers (analog): 8 video tiles | 10 |
| **3+2** | [`config/presets/3p2.yaml`](config/presets/3p2.yaml) | 3 hunter-droppers + 2 deliverers, all Walksnail HD: 5 video tiles | 10 |

Each drone sets its `sysid`, `role`, `kits`, `bays` and its video source: `walksnail-hd`, `analog` or `none`.

## Fully offline on one GCS laptop

- **Network:** the ZMQ bus, the web UI and SQLite are on localhost only. A network guard
  (`sanjeevani/common/netguard.py`) refuses any connection to a non-loopback host.
- **UI assets and maps:** Leaflet and every JS/CSS asset are vendored. Map tiles come from a
  pre-downloaded cache of the arena, with a blank-grid fallback.
- **Model weights** load from the local `weights/` folder.
- **Python packages** install from a local wheelhouse built ahead of time.

## Sanjaya: two front ends, one contract

| Front end | Where | Notes |
|---|---|---|
| **Web UI** | `sanjeevani/sanjaya/web/` | stdlib `http.server` on `127.0.0.1`. Any browser on the laptop can open it. All drone video feeds show at once in a grid: 5 tiles for 3+2, 8 for 5+3, no paging. |
| **Native desktop** | `sanjeevani/sanjaya/desktop/` on branch `avinashistoocool-sanjaya-desktop-app` | PySide6. Reads frames directly from Garuda's shared-memory ring. |

To run the desktop app with fake data (on its branch):

```powershell
python -m sanjeevani.sanjaya.desktop --fake --fleet config/presets/3p2.yaml
```

![Sanjaya native desktop app with fake data, 3+2 preset](docs/software/png/sanjaya-desktop.png)

After START, both front ends lock every control except **RECALL** and **ABORT**.

## Repository layout

```
asclepius/
├── sanjeevani/          SANJEEVANI GCS package
│   ├── common/          bus contract, bus helpers, fleet loader, shm ring, net guard, geo
│   ├── brahma/ garuda/ kala/ dhanvantari/ narada/ vishnu/ smriti/ vishwakarma/
│   └── sanjaya/         operator UI (web/; desktop/ on its own branch)
├── config/presets/      fleet YAML presets (5p3.yaml, 3p2.yaml)
├── weights/             model weights (Git LFS)
├── scripts/             rulecheck.py, install_hooks.py, build_wheelhouse.py
├── tests/               pytest suite
├── docs/
│   ├── architecture/    system architecture v0.4 (Markdown + SVG/PNG)
│   ├── software/        SANJEEVANI design, DB schema (+ db/0001_init.sql), diagrams
│   ├── papers/          published PDFs
│   └── planner/         browser coverage planner (GitHub Pages)
├── swarm_lab/           coverage planner, ArduPilot mission export, telemetry dashboard
└── paper/               LaTeX/Markdown sources for the papers
```

## Quickstart

Requires Windows, Python 3.12+ and Git LFS (for `weights/`). Everything runs offline once installed.

```powershell
git lfs pull
python scripts/build_wheelhouse.py      # with internet, ahead of time: wheels -> wheelhouse/ (--ml adds ultralytics)
python -m pip install --no-index --find-links wheelhouse -r requirements.txt   # offline install on the GCS
python -m pytest -q tests

# the whole stack on simulated drones (Vishnu starts and supervises every module, Sanjaya last)
python -m sanjeevani --fleet config/presets/3p2.yaml --sim
# open the web UI at 127.0.0.1:8080, press LOAD, click the area boundary on the map, LOAD again, then START
```

Options: `--web-port` (default 8080), `--tiles` (offline XYZ folder or `.mbtiles`, default `data/tiles`;
without tiles the map shows a grid), `--run-dir` (SQLite DB, journal and logs), `--resume`. With real drones
drop `--sim`; Narada then opens the radios from the fleet YAML. The web UI also runs on its own:
`python -m sanjeevani.sanjaya --fleet config/presets/3p2.yaml`.

Every launch starts a fresh mission in a new `data/runs/<yyyymmdd-hhmmss>` folder (`data/runs/LATEST` names the
newest), so an old journal is never replayed by accident. `--resume` continues the latest run (or the one given
with `--run-dir`) after a crash; `--run-dir` on a folder that already holds a mission is refused without
`--resume`. Vishnu's own restarts of a crashed module always replay the current run.

Ctrl+C or closing the console stops the whole stack: Vishnu holds its modules in a Windows job object, so
none of them outlive it. If a bus port (5550-5553) or the web port is already taken, the launch stops at once
and names the PID holding it. A module that keeps crashing is restarted with backoff (1 s up to 30 s); after
8 fast failures the stack stops. To clear a stack left over from an older version or a killed terminal:

```powershell
python -m sanjeevani stop               # kills the stack on the default ports (only sanjeevani processes)
python -m sanjeevani stop --all         # every `python -m sanjeevani...` process on this machine
```

### Against ArduPilot SITL (Windows, no WSL or Docker)

`scripts/sitl.py` runs ArduPilot's prebuilt Windows SITL (the Cygwin ArduCopter build Mission Planner uses).
It downloads once into `tools/sitl/` (gitignored, needs internet the first time) and then works offline.
`--sitl` puts the stack on real MAVLink from SITL, with simulated video and detections.

```powershell
python scripts\sitl.py start -n 2       # 2 copters: SYSID 1,2, stack on tcp:127.0.0.1:5762 / 5772
python -m sanjeevani --fleet config/presets/sitl.yaml --sitl
# web UI at 127.0.0.1:8080: wait ~30 s for GPS/EKF, LOAD a boundary near home (28.5466, 77.1930), then START
python scripts\sitl.py status           # running instances; `env` prints the SANJEEVANI_MAVLINK string
python scripts\sitl.py stop             # stops the copters started by `start`
python -m sanjeevani stop               # stops the stack if its terminal was killed instead of Ctrl+C

# full 5+3 fleet: 8 copters (SYSID 1-8 on tcp 5762..5832), roles and kits as config/presets/5p3.yaml
python scripts\sitl.py start -n 8       # prints the 8-endpoint SANJEEVANI_MAVLINK line; set it, then:
python -m sanjeevani --fleet config/presets/sitl-5p3.yaml --sitl
```

If SITL is not running (or `SANJEEVANI_MAVLINK` points at a closed port, or the preset uses COM ports),
`--sitl` stops once with "SITL not running / SANJEEVANI_MAVLINK not set: run scripts\sitl.py start" instead
of restarting Narada. `config/presets/sitl.yaml` is 1 scout + 1 deliverer (the deliverer drops while the scout
keeps searching). `start --instance-base 20` runs a second SITL set on other ports (5962...) beside the first.

A full mission works: preflight params, mission upload, arm, takeoff, AUTO search, detection, kit drop
(servo 9/10), RTL and landing. Mission Planner or QGroundControl can watch on UDP 14550 / 14560 (each
copter's SERIAL0). The stack uses SERIAL1 because this SITL build exits when a TCP client on SERIAL0
disconnects. Ports 5762/5772 match the Gazebo preset proposed in PR #1. `start` options: `--speedup`, `--home
lat,lon,alt,hdg`, `--wipe` (reset EEPROM). Not configured in SITL yet: FENCE and BATT failsafes.

The coverage planner works today:

```powershell
cd swarm_lab
python -m pip install -r requirements.txt
python server.py                 # 127.0.0.1:8765 (MAT lab), /compare (planner comparison)
```

## Rule gate

`scripts/rulecheck.py` checks the repository against the NIDAR rules and the design decisions. For
example, it fails on any command other than LOAD/START/ABORT/RECALL and on any external URL in
runtime code.

```powershell
python scripts/install_hooks.py          # install the pre-commit hook (once per clone)
python scripts/rulecheck.py              # check the whole tree
python scripts/rulecheck.py --staged     # what the hook runs; any FAIL blocks the commit
```

## Papers

| Paper | PDF | Source |
|---|---|---|
| Coverage theory: *Chord-Bisecting Trajectories and Arrival-Time Sweeps for Nadir-Camera Drone Swarms* | [`docs/papers/coverage_theory.pdf`](docs/papers/coverage_theory.pdf) | [`paper/coverage_theory.tex`](paper/coverage_theory.tex) |
| Technical report: software architecture, fleet management, detection, flight interfaces and safety | [`docs/papers/Asclepius_Technical_Report.pdf`](docs/papers/Asclepius_Technical_Report.pdf) | [`paper/Asclepius_Technical_Report.tex`](paper/Asclepius_Technical_Report.tex) |

The project site with the interactive planner is <https://avinashistoocool.github.io/asclepius/>.

## Status

| Area | State |
|---|---|
| System architecture v0.4 | **Final** (`docs/architecture/`) |
| SANJEEVANI design and DB schema | **Done** as docs; the SQL migration is `sanjeevani/smriti/migrations/0001_init.sql` |
| Bus contract (`sanjeevani/common/`) | **Implemented and tested**: topics, schemas, command API, bus helpers, fleet loader, shm frame ring, network guard |
| Rule gate | **Implemented**, with its own tests |
| Sanjaya native desktop (PySide6) | **Implemented** on branch `avinashistoocool-sanjaya-desktop-app`, runs with `--fake` data; not merged here yet |
| Brahma, Narada, Vishnu, Smriti DAO, Garuda/Kala/Dhanvantari/Vishwakarma workers | **Implemented** and run end to end in --sim (3+2: 6/6 simulated survivors delivered, 0 restarts); unit tests for the pure parts |
| Sanjaya web UI, the `python -m sanjeevani` launcher, wheelhouse script | **Implemented**: web UI with the all-feeds video wall, offline tiles; network-guard tests. Real YOLO on capture cards and real radios are untested |
| Coverage planner (`swarm_lab/`) and ArduPilot mission export | **Working**, with unit tests; tested against fake MAVLink vehicles |
| Legacy scripts (`dhanvantari/fleet_manager.py`, `garuda/nidar_yolo.py`) | Moved into the package, not yet integrated |
| Bench tests: radios, capture cards, frame-to-pose delay calibration, YOLO on real feeds, servo drop | **Pending**: none done on hardware yet |
| ArduPilot SITL (2 copters, Windows) | **Works**: full mission end to end (`scripts/sitl.py`, `--sitl`) |
| Flight tests | **Pending** |

## Citing and license

Citation metadata is in [`CITATION.cff`](CITATION.cff) and [`.zenodo.json`](.zenodo.json).

The code is MIT licensed ([`LICENSE`](LICENSE)). The YOLO-World weights (`weights/yolov8s-worldv2.pt`)
are Ultralytics models under AGPL-3.0. The MIT license does not cover them.
