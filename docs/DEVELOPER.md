# SANJEEVANI developer guide

This is the developer and architecture companion to the operator [README](../README.md). The README
covers installing, running and operating the stack. This page covers how the stack is built.

## Architecture (v0.4)

The full design is in [`architecture/ARCHITECTURE.md`](architecture/ARCHITECTURE.md). It has a one-page
poster, 14 diagrams, the key decisions, and the weight and time budgets.

![SANJEEVANI architecture v0.4, one-page overview](architecture/png/00-one-page.png)

Summary:
- The drones fly plain ArduCopter, and each has its own video link. Walksnail HD feeds come in through
  HDMI capture and analog feeds through analog capture. Both are peripherals of the GCS laptop.
- MAVLink telemetry and commands use the radios on the same laptop.
- Every module is a Python process on that laptop. They talk over a **ZeroMQ bus bound to
  `127.0.0.1` only**.
- The operator has exactly four commands: **LOAD, START, ABORT, RECALL**. Everything else is autonomous.

## SANJEEVANI modules

The software design is in [`software/SANJEEVANI.md`](software/SANJEEVANI.md). There is more detail in
[modules](software/01-modules.md), [frame-to-drop](software/02-frame-to-drop.md),
[data model](software/03-data-model.md) and [DB schema](software/04-db-schema.md).

| Module | Role | Package |
|---|---|---|
| **Brahma** | Mission orchestrator and the single state store. It owns the phase machine (SETUP, READY, SEARCH, DELIVER, RECALL, DONE). | [`sanjeevani/brahma/`](../sanjeevani/brahma/) |
| **Garuda** | Video capture, YOLO detection and geotagging on the capture-card feeds | [`sanjeevani/garuda/`](../sanjeevani/garuda/) |
| **Kala** | Time sync between frames and poses (calibrated delay, with OSD OCR as a backup) | [`sanjeevani/kala/`](../sanjeevani/kala/) |
| **Dhanvantari** | Task allocation (Hungarian) and the delivery/drop controller | [`sanjeevani/dhanvantari/`](../sanjeevani/dhanvantari/) |
| **Sanjaya** | Operator UI: a web front end and a native desktop front end | [`sanjeevani/sanjaya/`](../sanjeevani/sanjaya/) |
| **Narada** | MAVLink link layer, and the only module that touches the radios | [`sanjeevani/narada/`](../sanjeevani/narada/) |
| **Vishnu** | Supervisor. It launches and auto-restarts the processes, and runs the drone failsafes. | [`sanjeevani/vishnu/`](../sanjeevani/vishnu/) |
| **Smriti** | Logger and replay. It is the single writer of the SQLite mission database. | [`sanjeevani/smriti/`](../sanjeevani/smriti/) |
| **Vishwakarma** | Planner: sectors, search lanes and missions. The live default is the swarm_lab sweep planner, which takes altitude and swath from the 147° camera. | [`sanjeevani/vishwakarma/`](../sanjeevani/vishwakarma/) |

The bus topics, message schemas and the command API live in
[`sanjeevani/common/`](../sanjeevani/common/) ([`CONTRACT.md`](../sanjeevani/common/CONTRACT.md)).
Both Sanjaya front ends and all workers use this contract.

## Fleet presets

The fleet is defined in an editable YAML file. The layout, the video wall and the allocation all follow it.

| Preset | File | Drones | Kits |
|---|---|---|---|
| **5+3** | [`config/presets/5p3.yaml`](../config/presets/5p3.yaml) | 5 scouts (Walksnail HD) + 3 deliverers (analog), 8 video tiles | 10 |
| **3+2** | [`config/presets/3p2.yaml`](../config/presets/3p2.yaml) | 3 hunter-droppers + 2 deliverers, all Walksnail HD, 5 video tiles | 10 |
| **SITL** | [`config/presets/sitl.yaml`](../config/presets/sitl.yaml) | 2 SITL copters for `--sitl` | |

Each drone sets its `sysid`, `role`, `kits`, `bays` and video source: `walksnail-hd`, `analog` or `none`.

## Fully offline on one GCS laptop

- **Network:** the ZMQ bus, the web UI and SQLite are on localhost only. A network guard
  (`sanjeevani/common/netguard.py`) refuses any connection to a non-loopback host.
- **UI assets and maps:** Leaflet and every JS/CSS asset are vendored. Map tiles come from a
  pre-downloaded cache of the arena (`scripts/fetch_tiles.py` -> `data/tiles/*.mbtiles`). Without the cache, the map shows a blank grid.
- **Model weights** load from the local `weights/` folder (Git LFS).
- **Python packages** install from a local wheelhouse built ahead of time:

```powershell
python scripts/build_wheelhouse.py      # with internet, ahead of time: wheels -> wheelhouse/ (--ml adds ultralytics)
python -m pip install --no-index --find-links wheelhouse -r requirements.txt   # offline install on the GCS
```

## Sanjaya: two front ends, one contract

| Front end | Where | Notes |
|---|---|---|
| **Web UI** | `sanjeevani/sanjaya/web/` ([README](../sanjeevani/sanjaya/README.md)) | stdlib `http.server` on `127.0.0.1`, so any browser on the laptop can open it. Every drone video feed shows at once in a grid (5 tiles for 3+2, 8 for 5+3), with no paging. |
| **Native desktop** | `sanjeevani/sanjaya/desktop/` on branch `avinashistoocool-sanjaya-desktop-app` | PySide6. Reads frames directly from Garuda's shared-memory ring. |

To run the desktop app with fake data (on its branch):

```powershell
python -m sanjeevani.sanjaya.desktop --fake --fleet config/presets/3p2.yaml
```

![Sanjaya native desktop app with fake data, 3+2 preset](software/png/sanjaya-desktop.png)

The web UI also runs on its own: `python -m sanjeevani.sanjaya --fleet config/presets/3p2.yaml`.

## Launcher reference

`python -m sanjeevani` (the same as `python -m sanjeevani.vishnu`) starts the bus proxy and every module in
dependency order, with Sanjaya last.

| Option | Meaning |
|---|---|
| `--fleet FILE` | Fleet YAML (required) |
| `--sim` | Simulated drones and video: no radios, no capture cards |
| `--sitl` | ArduPilot SITL. Narada uses real MAVLink (`SANJEEVANI_MAVLINK`); video and detection stay simulated. |
| `--run-dir DIR` | Journal, database and logs for this run. Default: a new `data/runs/<yyyymmdd-hhmmss>` per launch. |
| `--resume` | Continue the latest run (or the one given with `--run-dir`) and replay its journal |
| `--web-port N` | Sanjaya web port (default 8080) |
| `--tiles PATH` | Offline tile folder (default `data/tiles`): `{layer}.mbtiles` files from `scripts/fetch_tiles.py` or XYZ sub-folders; a single `.mbtiles` or bare XYZ folder is used as `satellite`. Without tiles the map shows a grid. |
| `--accept-no-video` | Allow drones with `video.type: none` (Rule 8.14 compliance warning) |
| `--only a,b` | Run only these modules, e.g. `brahma,narada` |

| Environment variable | Meaning |
|---|---|
| `SANJEEVANI_PORT_BASE` | First of the four bus ports (default 5550, so 5550-5553). Use it to run a test stack next to a live one. |
| `SANJEEVANI_MAVLINK` | MAVLink endpoints for `--sitl` or real drones, e.g. `r1=tcp:127.0.0.1:5762,r2=tcp:127.0.0.1:5772` |

With real drones, drop `--sim`. Narada then opens the radios listed in the fleet YAML.

Supervision behaviour:
- **Fresh runs.** Every launch starts a fresh mission in a new `data/runs/<yyyymmdd-hhmmss>` folder, and
  `data/runs/LATEST` names the newest. An old journal is never replayed by accident.
- **`--run-dir`.** It is refused on a folder that already holds a mission unless you also pass `--resume`.
- **Restarts.** Vishnu's own restarts of a crashed module always replay the current run.
- **Shutdown.** On Windows, Vishnu holds its modules in a job object. On macOS and Linux, each module runs
  in its own process group, and checks once a second that Vishnu is still its parent (it exits if not).
  Ctrl+C, Ctrl+Break, closing the console or terminal (SIGHUP) or `python -m sanjeevani stop` kills the
  whole tree.
- **Platforms.** Windows, macOS (Apple Silicon and Intel) and Linux. CI
  (`.github/workflows/ci.yml`) runs pytest and `scripts/smoke_sim.py` on all four. The smoke test starts
  the `--sim` stack, checks the API and web UI, loads the GCS in headless Chromium, stops the stack and fails
  if any process or port is left behind.
- **Busy ports.** If a bus port or the web port is already taken, the launch stops at once and names the
  PID holding it.
- **Crash backoff.** A module that exits, or whose heartbeat stops, is restarted at once. If it keeps
  dying within 10 s of starting, it backs off (1 s up to 30 s). After 8 such failures in a row the
  stack stops and names the module's log.

## SITL internals

`scripts/sitl.py` runs ArduCopter SITL on Windows, macOS and Linux.
- **Windows.** It uses ArduPilot's prebuilt Cygwin SITL (the build Mission Planner uses). It downloads once
  into `tools/sitl/` (gitignored). The first run needs internet (`python scripts\sitl.py download`); after
  that it works offline.
- **macOS / Linux.** ArduPilot publishes no prebuilt SITL, so build `arducopter` once from an ArduPilot
  checkout (`./waf configure --board sitl && ./waf copter`; native arm64 or x86_64). `sitl.py` uses the
  first of `$SANJEEVANI_SITL_BIN`, `tools/sitl/bin/arducopter`, `$ARDUPILOT_HOME/build/sitl/bin/arducopter`
  and `~/ardupilot/build/sitl/bin/arducopter`. See [USAGE.md, macOS](USAGE.md#macos).
- **Instances.** Instance `i` gets `SYSID_THISMAV = i+1` and a home 5 m north of the previous one.
- **Stack link.** The stack connects to SERIAL1 on `tcp:127.0.0.1:5762+10*i`. These ports match the
  Gazebo preset proposed in PR #1.
- **Ground stations.** SERIAL0 streams to UDP 14550+10*i for Mission Planner or QGroundControl.
- **Why SERIAL1.** The stack does not use SERIAL0 because this SITL build exits when a TCP client on
  SERIAL0 disconnects.

`start` options: `-n N`, `--speedup`, `--home lat,lon,alt,hdg`, and `--wipe` (resets EEPROM).
`download --channel` picks `CopterStable` (the default), `Beta` or the latest build. FENCE and BATT
failsafes are not configured in SITL yet.

A full mission works in SITL: preflight params, mission upload, arm, takeoff, AUTO search, detection, kit
drop (servo 9/10), RTL and landing.

## Coverage planner (swarm_lab)

```powershell
cd swarm_lab
python -m pip install -r requirements.txt
python server.py                 # 127.0.0.1:8765 (MAT lab), /compare (planner comparison)
```

`python scripts/compare_planners.py <field.kml>` plots the planners side by side.

## Tests and rule gate

```powershell
python -m pytest -q tests
```

`scripts/rulecheck.py` checks the repository against the NIDAR rules and the design decisions. For
example, it fails on any command other than LOAD/START/ABORT/RECALL and on any external URL in
runtime code.

```powershell
python scripts/install_hooks.py          # install the pre-commit hook (once per clone)
python scripts/rulecheck.py              # check the whole tree
python scripts/rulecheck.py --staged     # what the hook runs; any FAIL blocks the commit
```

## Repository layout

```
asclepius/
├── sanjeevani/          SANJEEVANI GCS package
│   ├── common/          bus contract, bus helpers, fleet loader, shm ring, net guard, geo
│   ├── brahma/ garuda/ kala/ dhanvantari/ narada/ vishnu/ smriti/ vishwakarma/
│   └── sanjaya/         operator UI (web/; desktop/ on its own branch)
├── config/presets/      fleet YAML presets (5p3.yaml, 3p2.yaml, sitl.yaml)
├── weights/             model weights (Git LFS)
├── scripts/             sitl.py, rulecheck.py, install_hooks.py, build_wheelhouse.py, compare_planners.py, fetch_tiles.py
├── tests/               pytest suite
├── docs/
│   ├── architecture/    system architecture v0.4 (Markdown + SVG/PNG)
│   ├── software/        SANJEEVANI design, DB schema (+ db/0001_init.sql), diagrams
│   ├── papers/          published PDFs
│   └── planner/         browser coverage planner (GitHub Pages)
├── swarm_lab/           coverage planner, ArduPilot mission export, telemetry dashboard
└── paper/               LaTeX/Markdown sources for the papers
```

## Papers

| Paper | PDF | Source |
|---|---|---|
| Coverage theory: *Chord-Bisecting Trajectories and Arrival-Time Sweeps for Nadir-Camera Drone Swarms* | [`papers/coverage_theory.pdf`](papers/coverage_theory.pdf) | [`paper/coverage_theory.tex`](../paper/coverage_theory.tex) |
| Technical report: software architecture, fleet management, detection, flight interfaces and safety | [`papers/Asclepius_Technical_Report.pdf`](papers/Asclepius_Technical_Report.pdf) | [`paper/Asclepius_Technical_Report.tex`](../paper/Asclepius_Technical_Report.tex) |

The project site with the interactive planner is <https://avinashistoocool.github.io/asclepius/>.

## Status

| Area | State |
|---|---|
| System architecture v0.4 | **Final** (`docs/architecture/`) |
| SANJEEVANI design and DB schema | **Done** as docs. The SQL migration is `sanjeevani/smriti/migrations/0001_init.sql`. |
| Bus contract (`sanjeevani/common/`) | **Implemented and tested**: topics, schemas, command API, bus helpers, fleet loader, shm frame ring, network guard |
| Rule gate | **Implemented**, with its own tests |
| Sanjaya native desktop (PySide6) | **Implemented** on branch `avinashistoocool-sanjaya-desktop-app` and runs with `--fake` data. Not merged here yet. |
| Brahma, Narada, Vishnu, Smriti DAO, Garuda/Kala/Dhanvantari/Vishwakarma workers | **Implemented**, and run end to end in `--sim` (3+2: 6/6 simulated survivors delivered, 0 restarts). The pure parts have unit tests. |
| Sanjaya web UI, the `python -m sanjeevani` launcher, wheelhouse script | **Implemented**: web UI with the all-feeds video wall, offline tiles, network-guard tests. Real YOLO on capture cards and real radios are untested. |
| Coverage planner (`swarm_lab/`) and ArduPilot mission export | **Working**, with unit tests. Tested against fake MAVLink vehicles. |
| Legacy scripts (`dhanvantari/fleet_manager.py`, `garuda/nidar_yolo.py`) | Moved into the package, not yet integrated |
| Bench tests: radios, capture cards, frame-to-pose delay calibration, YOLO on real feeds, servo drop | **Pending**: none done on hardware yet |
| ArduPilot SITL (2 copters, Windows; macOS/Linux with a local build) | **Works**: full mission end to end (`scripts/sitl.py`, `--sitl`) |
| Flight tests | **Pending** |

## Citing and license

Citation metadata is in [`CITATION.cff`](../CITATION.cff) and [`.zenodo.json`](../.zenodo.json).

The code is MIT licensed ([`LICENSE`](../LICENSE)). The YOLO-World weights (`weights/yolov8s-worldv2.pt`)
are Ultralytics models under AGPL-3.0. The MIT license does not cover them.
