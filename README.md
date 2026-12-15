# Team Asclepius: SANJEEVANI ground station

**What it is.** Team Asclepius's entry for **NIDAR 2026-27 Problem Statement 1 (RescueSwarm)**: a drone
swarm for search and rescue. Search drones sweep a field, the ground station's camera AI finds survivors
and marks them on the map, and delivery drones drop survival kits on them.

**SANJEEVANI** is the ground station software. It runs **on one Windows or macOS laptop, fully offline**: there is no
internet, no cloud and no companion computer at runtime. You use it through a web page, **Sanjaya**, at
<http://127.0.0.1:8080>, and you have four buttons: **LOAD, START, RECALL, ABORT**. Everything else is automatic.

> **Operators: the step-by-step guide (install, map tiles, SITL practice, real radios, GCS walkthrough,
> shutdown, troubleshooting, quick-reference card) is [docs/USAGE.md](docs/USAGE.md).**
>
> Developers: architecture, module internals, all launcher options, tests and project status are in
> [docs/DEVELOPER.md](docs/DEVELOPER.md). The full design is in
> [docs/architecture/ARCHITECTURE.md](docs/architecture/ARCHITECTURE.md).

---

## 1. Install (Windows, once)

You need **Python 3.12 or newer** (<https://www.python.org/downloads/>; tick *Add python.exe to PATH*) and
**Git with Git LFS**. Open **PowerShell** in the `asclepius` folder and run:

```powershell
git lfs pull                                  # fetches the detector weights
py -m venv .venv                              # creates a private Python environment in .venv
.\.venv\Scripts\Activate.ps1                  # turns it on: the prompt now starts with (.venv)
python -m pip install -r requirements.txt     # installs the packages (needs internet)
```

- If `Activate.ps1` is blocked ("running scripts is disabled"), run
  `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, then try again.
- **No internet on the field laptop?** Build a wheelhouse on a connected machine and install from it.
  See [Offline install](docs/DEVELOPER.md#fully-offline-on-one-gcs-laptop).
- Every new PowerShell window needs `.\.venv\Scripts\Activate.ps1` again before running anything below.

### macOS

Install [Homebrew](https://brew.sh), then in Terminal, in the `asclepius` folder:

```bash
brew install python@3.12 git-lfs
git lfs install && git lfs pull
python3.12 -m venv .venv
source .venv/bin/activate                     # every new Terminal window needs this again
python -m pip install -r requirements.txt
```

Use `python -m sanjeevani ...` exactly as below, and `open http://127.0.0.1:8080` instead of `start`. Radios
show up as `/dev/cu.usbserial-*` or `/dev/cu.usbmodem*` (`ls /dev/cu.*`). For drivers, SITL on macOS and the
Gatekeeper / Local Network prompts, see [docs/USAGE.md#macos](docs/USAGE.md#macos).

## 2. Quickstart: a simulated mission in 3 commands

No drones, radios or cameras needed. Everything is simulated.

```powershell
.\.venv\Scripts\Activate.ps1
python -m sanjeevani --fleet config/presets/3p2.yaml --sim
start http://127.0.0.1:8080
```

Run the third command in a **second** PowerShell window, or just open the address in your browser. The
first window has to stay open: it **is** the ground station. It prints
`Sanjaya web UI on 127.0.0.1:8080 (Ctrl+C stops everything)` when it is ready.

Next, follow [Using the GCS](#4-using-the-gcs) below. The fleet file picks the drone line-up:
`3p2.yaml` (3 search + 2 delivery) or `5p3.yaml` (5 search + 3 delivery).

## 3. Against ArduPilot SITL (simulated autopilots), step by step

SITL runs the real ArduCopter flight software on your laptop, so the GCS talks real MAVLink, just like
with real drones. Video and detections stay simulated. You don't need WSL or Docker.

1. **Download SITL once** (needs internet). The download goes into `tools\sitl\`:
   ```powershell
   python scripts\sitl.py download
   ```
2. **Start two simulated copters:**
   ```powershell
   python scripts\sitl.py start -n 2
   ```
3. **Start the ground station in SITL mode:**
   ```powershell
   python -m sanjeevani --fleet config/presets/sitl.yaml --sitl
   ```
4. **Open <http://127.0.0.1:8080> and wait about 30 s** for the copters' GPS and EKF to settle.
5. **LOAD** a boundary near the simulated home (28.5466, 77.1930), then press **START** once it shows READY.
6. **Check or stop the copters:**
   ```powershell
   python scripts\sitl.py status    # lists the copters this script started
   python scripts\sitl.py stop      # stops them
   ```

Optional: Mission Planner or QGroundControl can watch the copters on UDP 14550 and 14560.

## 4. Using the GCS

| Button | What it does | When |
|---|---|---|
| **LOAD** | Sends the search area and the survivor count. First press **Draw** (`D`), click the corners of the area on the map and press `Enter`, or use **Import KML** for a boundary drawn in Google Earth. Set the survivor count (default 10, tick **count uncertain** if unsure), then press **LOAD** (`L`). The planner splits the area into search lanes for each drone. | Before the mission |
| **START** | Takes off and starts the search. It unlocks when the phase pill says **READY** and the START checklist is all green (see [section 5](#5-why-does-it-say-not-ready)). Asks for confirmation. Key `S`. | Once, after LOAD |
| **RECALL** | Brings every drone home (return to launch) and ends the mission. Asks for confirmation. Key `R`. | Any time after START |
| **ABORT** (red) | Emergency: the fleet lands now. Asks for confirmation. Key `Shift+A`. | Any time |

After START, every other control is locked. Only **RECALL** and **ABORT** stay active.

**Mission flow**

1. **Search.** The search drones fly their lanes. Each survivor the camera AI finds appears as a pin on
   the map and a row in the survivor table.
2. **Stop condition.** The search ends when **N survivors are confirmed** (default **10**) **or** the
   whole area has been covered, whichever comes first.
   - Tick **count uncertain** when you don't trust N. The search then always covers the whole area,
     whatever N is.
3. **Delivery.** Search drones **never** stop to deliver during the search. **Delivery drones** take
   confirmed survivors from the queue, fly out and drop the kits.
4. **Done.** Every drone returns home. The top bar shows survivors found, kits delivered and kits left.

The phase pill at the top shows why the search ended ("survivor count reached" or "full area covered").
The screen also has a drone rail on the left (live video, battery, mode, link per drone), a drone HUD on the
right, a 2D/3D map toggle, a sunlight (high-contrast) theme, and a filterable event log at the bottom. The
full guide and keyboard shortcuts are in [the Sanjaya README](sanjeevani/sanjaya/README.md#using-the-ui).

## 5. Why does it say NOT READY?

**START** is greyed out until the mission is **READY**. The **START checklist** in the Setup tab on the right
turns each item green or red and lists, per drone, every reason that is still blocking (exactly what the
GCS reports as `not_ready`). Fix them top to bottom:

| Reason shown | What it means | What to do |
|---|---|---|
| no boundary / no mission planned | No search area yet, or the planner hasn't finished | Press LOAD, draw the area, press LOAD again, and wait a few seconds |
| **telemetry** | No MAVLink heartbeat from that drone | Power the drone and check its radio. In SITL, check that `sitl.py status` lists it. |
| **battery** below 80 % | Battery too low to start a mission | Swap or charge the pack. START needs at least 80 %. |
| **GPS** no fix | The drone has no 3D GPS fix or its EKF hasn't settled | Wait outdoors with a clear sky. In SITL, wait about 30 s after start. |
| **uploads** pending | The mission or parameters haven't reached the drone yet | Wait. If it doesn't clear, check that drone's link, then LOAD again. |
| **failsafe params** | The drone's failsafe settings don't match what the GCS expects | Wait for the GCS to write them. If it stays, see that drone's `narada`/`vishnu-safety` log. |

## 6. Stopping cleanly

- **Normal stop:** press **Ctrl+C** in the ground-station window, or close that window. All modules stop
  with it.
- **The window was killed, or the next launch says the ports are busy:**
  ```powershell
  python -m sanjeevani stop          # stops the stack on the default ports (SANJEEVANI processes only)
  python -m sanjeevani stop --all    # stops every SANJEEVANI process on this laptop
  ```
- **SITL copters:** `python scripts\sitl.py stop`.

## 7. Where the logs live

Every launch starts a **fresh mission** in its own folder:

```
data\runs\<yyyymmdd-hhmmss>\
    logs\brahma.log, narada.log, garuda.log, sanjaya.log, ...   one log per module
    sanjeevani.db                                               mission database (detections, drops, telemetry)
    journal.jsonl                                               mission state journal (used by --resume)
data\runs\LATEST                                                names the newest run folder
```

If the ground station crashed mid-mission, add **`--resume`** to the launch command to continue the latest
run instead of starting fresh, for example
`python -m sanjeevani --fleet config/presets/3p2.yaml --sim --resume`.

## 8. Troubleshooting

| Problem | Cause | Fix |
|---|---|---|
| `SANJEEVANI ports already in use (another stack still running?)` and a list of PIDs | An older ground station is still running | Run `python -m sanjeevani stop`, then launch again. To run a second copy alongside it instead, see below. |
| **START is greyed out** | The mission isn't READY | Read the NOT READY reasons ([section 5](#5-why-does-it-say-not-ready)). Most often LOAD wasn't finished (press LOAD a second time to close the boundary). |
| **No telemetry**: drone cards grey, link down | Radio or drone off. In SITL, the copters aren't running or the stack started without `--sitl`. | Check radios and power. Run `python scripts\sitl.py status`, then restart with `--sitl`. See `data\runs\LATEST` → `logs\narada.log`. |
| **Low battery** (below 80 %) blocks START | Pack not charged | Swap the battery. The threshold is deliberate. |
| Map is an empty grid | No offline map tiles | That's fine for testing. For the field, download them while online: `python scripts/fetch_tiles.py --center LAT,LON --radius 800` ([details](sanjeevani/sanjaya/README.md#offline-map-tiles)), then reload the page. |
| Browser can't open `127.0.0.1:8080` | The ground station isn't running, or it's on another port | Check the first window for `Sanjaya web UI on ...` and use the port it prints. |
| `...already holds a mission ... Pass --resume` | `--run-dir` points at an old run | Add `--resume` to continue it, or drop `--run-dir` for a fresh run |
| A module keeps restarting, then the stack stops | A real fault in that module | The message names its log in `data\runs\<run>\logs\`. Send that file to the developers. |

**Running a second copy (testing next to a live stack).** Move the internal ports with
`SANJEEVANI_PORT_BASE` and the web page with `--web-port`:

```powershell
$env:SANJEEVANI_PORT_BASE = "6650"
python -m sanjeevani --fleet config/presets/3p2.yaml --sim --web-port 8180     # open http://127.0.0.1:8180
python -m sanjeevani stop --port-base 6650 --web-port 8180                     # stops only this copy
```

---

## The modules, in one line each

| Name | Job |
|---|---|
| **Vishnu** | Launcher and supervisor: starts everything, restarts crashed parts, runs the drone failsafes |
| **Brahma** | Mission brain: phases SETUP → READY → SEARCH → DELIVER → RECALL → DONE |
| **Narada** | Talks to the drones (MAVLink radios or SITL) |
| **Garuda** | Camera feeds and the survivor detector |
| **Kala** | Lines up each video frame with where the drone was at that moment |
| **Vishwakarma** | Plans the search lanes (sweep planner sized for the 147° camera at 30-33 m) |
| **Dhanvantari** | Assigns survivors to delivery drones and runs the kit drop |
| **Sanjaya** | The web control screen on port 8080 |
| **Smriti** | Records everything to the mission database |

More: [operator guide](docs/USAGE.md) · [developer guide](docs/DEVELOPER.md) · [architecture](docs/architecture/ARCHITECTURE.md) ·
[software design](docs/software/SANJEEVANI.md) · [Sanjaya web UI](sanjeevani/sanjaya/README.md) ·
[papers and status](docs/DEVELOPER.md#papers) · [license](LICENSE) (MIT; the YOLO-World weights are AGPL-3.0).
