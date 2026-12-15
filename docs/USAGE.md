# SANJEEVANI operator guide

A step-by-step guide for whoever runs the ground station: from a fresh laptop to a flown mission and a clean
shutdown. Commands are shown for **PowerShell on Windows** in the `asclepius` folder; on a **Mac** use
Terminal and read the [macOS](#macos) section first (same commands, `/` paths, `source .venv/bin/activate`,
`/dev/cu.*` radio ports). Each section starts from the previous one; skip what you have already done.

| | Section |
|---|---|
| 1 | [Install](#1-install) (online, or offline from a wheelhouse) |
| 2 | [Before you go to the field: fetch map tiles](#2-before-you-go-to-the-field-fetch-map-tiles) |
| 3 | [Practise on SITL](#3-practise-on-sitl-simulated-autopilots) (8 simulated copters) |
| 4 | [Real hardware bring-up](#4-real-hardware-bring-up) (radios, COM ports) |
| 5 | [Launch the stack](#5-launch-the-stack) |
| 6 | [GCS walkthrough](#6-gcs-walkthrough): area → LOAD → READY → START → SEARCH → DELIVER → DONE |
| 7 | [Shutdown](#7-shutdown) |
| 8 | [Troubleshooting](#8-troubleshooting) |
| 9 | [Quick-reference card](#9-quick-reference-card) |
| | [macOS](#macos): install, radio ports, drivers, SITL build, permission prompts |

---

## 1. Install

You need **Python 3.12+** (tick *Add python.exe to PATH* when installing) and **Git with Git LFS**.

### 1a. With internet

```powershell
git lfs pull                                  # detector weights
py -m venv .venv                              # private Python environment
.\.venv\Scripts\Activate.ps1                  # prompt now starts with (.venv)
python -m pip install -r requirements.txt
```

If `Activate.ps1` is blocked, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once.
**Every new PowerShell window** needs `.\.venv\Scripts\Activate.ps1` before anything below.

### 1b. Field laptop with no internet (wheelhouse)

On a connected machine (same Python version and OS; or pass `--target windows|macos-arm64|macos-x86|linux
--python 3.12` to download wheels for a different laptop):

```powershell
python scripts\build_wheelhouse.py            # runtime packages -> wheelhouse\
python scripts\build_wheelhouse.py --ml       # optional: + ultralytics/torch for the live detector
```

Copy the whole `asclepius` folder (including `wheelhouse\`) to the field laptop, then:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install --no-index --find-links wheelhouse -r requirements.txt
python scripts\build_wheelhouse.py --check    # confirms everything installs offline
```

---

## 2. Before you go to the field: fetch map tiles

The GCS map works with **no internet**, but only for tiles downloaded beforehand. Do this **while online**,
for the competition area plus a margin:

```powershell
# see the size first (nothing is downloaded)
python scripts\fetch_tiles.py --center 28.5466,77.1930 --radius 800 --dry-run
# satellite imagery, zoom 14..19 (default)
python scripts\fetch_tiles.py --center 28.5466,77.1930 --radius 800
# or from the search-area KML (+300 m margin), satellite and streets
python scripts\fetch_tiles.py --kml field.kml --layer all
```

- Tiles go into `data\tiles\satellite.mbtiles` (and `streets.mbtiles`). Copy `data\tiles\` with the laptop.
- Re-running the same command **resumes**: cached tiles are skipped, failed ones retried.
- The map **overzooms** past z19 (scaled-up tiles), so you can zoom in further than you downloaded.
- Own survey orthophoto? Put the GeoTIFF in `data\ortho\` and run
  `python scripts\fetch_tiles.py --from-geotiff data\ortho\field.tif` (needs `rasterio`). It appears as an
  extra **Ortho** layer button.

No tiles at all is fine for testing: the map shows a plain grid.

---

## 3. Practise on SITL (simulated autopilots)

SITL runs the real ArduCopter firmware on the laptop, so the GCS speaks real MAVLink. Video and detections
stay simulated. No WSL or Docker needed. For a quick look without any autopilot, use `--sim` instead
(see [section 5](#5-launch-the-stack)).

1. **Download SITL once** (needs internet; goes into `tools\sitl\`):
   ```powershell
   python scripts\sitl.py download
   ```
2. **Start 8 copters** (5 search + 3 delivery, the competition line-up):
   ```powershell
   python scripts\sitl.py start -n 8
   ```
   Copter *i* gets `SYSID_THISMAV = i+1`, a home 5 m north of the previous one, and a link on
   `tcp:127.0.0.1:5762 + 10*i`. Add `--wipe` to reset saved parameters, `--home lat,lon,alt,heading` to
   move the field.
3. **Start the GCS with the matching preset:**
   ```powershell
   python -m sanjeevani --fleet config/presets/sitl-5p3.yaml --sitl
   ```
   `sitl-5p3.yaml` already points radios r1–r8 at those 8 TCP ports.
4. Open <http://127.0.0.1:8080> and **wait about 30 s** for GPS/EKF to settle, then follow
   [section 6](#6-gcs-walkthrough). Draw the area near the SITL home (28.5466, 77.1930).
5. `python scripts\sitl.py status` lists the running copters.

**Different ports, without editing the preset: `SANJEEVANI_MAVLINK`.** It overrides the radio ports:

```powershell
python scripts\sitl.py env                                         # prints the value for the running copters
$env:SANJEEVANI_MAVLINK = "r1=tcp:127.0.0.1:5762,r2=tcp:127.0.0.1:5772"
$env:SANJEEVANI_MAVLINK = "tcp:127.0.0.1:5760"                     # one link for every radio
```

Only loopback or serial endpoints are accepted. Clear it with `Remove-Item Env:SANJEEVANI_MAVLINK`
before flying real hardware.

Optional: Mission Planner / QGroundControl can watch copter *i* on UDP `14550 + 10*i`.

**Gazebo (or any other simulator).** Launch with `config/presets/sitl.yaml` or `sitl-5p3.yaml` and point the
radios at the simulator's MAVLink ports with `SANJEEVANI_MAVLINK` (e.g. `tcp:127.0.0.1:5760` for ArduPilot's
Gazebo plugin + `sim_vehicle.py`). Do **not** use `5p3.yaml` for simulation: it names real USB radios and
capture cards, so with nothing plugged in every radio shows *not found* and every video tile *NO SIGNAL*.

---

## 4. Real hardware bring-up

**One SiK telemetry radio per drone**, all plugged into a **powered USB hub** on the GCS laptop. Each ground
radio is paired (same NetID) with the radio on its drone.

1. **Plug in the radios one at a time** and note which port each gets: Windows **Device Manager → Ports
   (COM & LPT)**; macOS `ls /dev/cu.*`. Label each radio with its drone name (S1…S5, D1…D3).
   `python -m serial.tools.list_ports -v` lists every port with its USB serial number on any OS.
2. **Map ports in the preset.** Edit `config/presets/5p3.yaml` (or `3p2.yaml`). A port can be one name or a
   per-OS map, so the same preset works on Windows and macOS:
   ```text
   gcs:
     radios:
       - {id: r1, port: {windows: COM5, darwin: /dev/cu.usbserial-A10K1, linux: /dev/ttyUSB0}, baud: 57600}  # S1
       - {id: r2, port: COM6, usb_serial: A10K2XYZ, baud: 57600}   # S2: found by USB serial number if plugged in
       ...
   drones:
     - {name: S1, sysid: 1, radio: r1, role: scout, ...}
   ```
   Each drone's `radio:` must name its radio's `id`, and its `sysid` must equal the autopilot's
   `SYSID_THISMAV`. Baud must match the SiK air rate configuration (57600 default).
   **`usb_serial`** (the FTDI/CP210x serial number from `list_ports -v`) is the most robust choice: the radio
   is found on whichever port it lands on, on any OS, and wins over `port` when it is plugged in. Use
   `port: auto` with `usb_serial` to rely on it alone.
3. **Video capture**: each drone's `video.capture` names its USB capture device: Windows
   `"video=USB Video #2"` (DirectShow name), macOS a camera index `0`, `1`, … (AVFoundation order), Linux
   `/dev/video0`. Per-OS maps work here too.
4. **Power-on order:** GCS radios plugged in → launch the stack → power the drones. Drone cards turn from
   grey to live as heartbeats arrive.
5. Check every drone card: link bars, GPS, battery ≥ 80 %. The START checklist names anything missing.

---

## 5. Launch the stack

| Situation | Command |
|---|---|
| Demo, nothing connected | `python -m sanjeevani --fleet config/presets/3p2.yaml --sim` |
| SITL practice | `python -m sanjeevani --fleet config/presets/sitl-5p3.yaml --sitl` |
| Real drones | `python -m sanjeevani --fleet config/presets/5p3.yaml` |
| Continue after a crash | add `--resume` |
| Tiles somewhere else | add `--tiles path\to\file.mbtiles` |
| Second copy next to a live one | `$env:SANJEEVANI_PORT_BASE="6650"` and add `--web-port 8180` |

Wait for `Sanjaya web UI on 127.0.0.1:8080`, then open <http://127.0.0.1:8080>. **Keep this window open:
it is the ground station.** Each launch starts a fresh run in `data\runs\<time>\` (logs, database, journal).

---

## 6. GCS walkthrough

The screen: **full-screen map** in the background, **top bar** (phase pill, mission clock, fleet link/GPS/
battery chips, survivors found / confirmed / served), **drone rail** on the left, **selected-drone HUD** on
the right, and a **bottom dock** with the mission progress bar, event log and the action buttons.
Press `?` any time for the shortcut list.

### 6.1 Draw the search area

- Press **Draw** (`D`), click the corners on the map, drag points to adjust, `Backspace` undoes, `Enter`
  finishes, `Esc` cancels.
- Or **Import KML** (`K`) for a boundary drawn in Google Earth.

### 6.2 Survivor count

- **Survivors expected**: default **10**. The search stops early once this many are confirmed.
- Tick **count uncertain** if you don't trust the number: the search then **always covers the whole area**.

### 6.3 LOAD

Press **LOAD** (`L`). The planner splits the area into sweep lanes per search drone; the lanes appear as
faint lines on the map. Phase goes **SETUP → READY** once uploads finish.

### 6.4 READY and the START checklist

START stays greyed out until everything is green. The checklist says exactly why, per drone:

| Item | Fix |
|---|---|
| no boundary / no mission planned | Draw and LOAD; wait a few seconds |
| telemetry | Drone off or radio unplugged / wrong COM port |
| battery < 80 % | Swap the pack |
| GPS | Wait for 3D fix / EKF (SITL: ~30 s) |
| uploads | Wait; if stuck, check the link and LOAD again |
| params (failsafe) | Wait for the GCS to write them; see `narada.log` if it stays |

### 6.5 START

Press **START** (`S`) and confirm. Drones arm and take off. From now on only **RECALL** and **ABORT** work.

### 6.6 SEARCH → DELIVER

- **SEARCH**: search drones fly their lanes; the covered area fills softly. Each survivor appears as a
  glowing marker coloured by state (detected → confirmed → served) and in the top-bar counters.
- **DELIVER**: delivery drones fly to confirmed survivors and drop kits. Search drones never stop to deliver.
- **DONE**: every drone returns home.

**Why did the search end?** The phase pill and the event log say it:

| Shown | Meaning |
|---|---|
| *search done: survivor count reached* | The expected number of survivors was confirmed (`search_end_reason = target`) |
| *search done: full area covered* | Every lane was flown (`search_end_reason = coverage`); always the case with **count uncertain** |

### 6.7 RECALL and ABORT

| Button | Key | Effect |
|---|---|---|
| **RECALL** | `R` | All drones return to launch; mission ends. Asks to confirm. |
| **ABORT** (red) | `Shift+A` | Emergency: all drones **land where they are**. Asks to confirm. |

### 6.8 Map, 3D and gestures

- **2D / 3D** toggle pill at top-centre (`V`). 3D shows drones at altitude, trails, sectors, coverage,
  survivors and delivery targets on the same satellite imagery.
- **Basemap**: Satellite / Streets / None pill, or press `M` to cycle.
- `F` fits the map to the mission (3D: resets the view). `1`–`9` select a drone (3D: follow it, `0` stops).

| Gesture | 2D map | 3D view |
|---|---|---|
| Mouse wheel | Zoom toward the cursor | Zoom toward the cursor |
| Trackpad pinch (or Ctrl+wheel) | Zoom (page never zooms) | Zoom |
| Two-finger trackpad scroll | Pan | Pan |
| Drag | Pan | Orbit (right-drag pans) |
| Touch: two-finger pinch / drag | Zoom / pan | Zoom / pan |

### 6.9 Event log and theme

- Filter the log by type and search it with `/`.
- **Sunlight** high-contrast theme: `T`. Use it outdoors.

---

## 7. Shutdown

1. Make sure every drone has landed and disarmed (cards show *disarmed*).
2. Press **Ctrl+C** in the ground-station window (or close it).
3. If the window was killed or the ports are still busy:
   ```powershell
   python -m sanjeevani stop                                     # default ports, SANJEEVANI processes only
   python -m sanjeevani stop --port-base 6650 --web-port 8180    # a second copy
   python -m sanjeevani stop --all                               # every SANJEEVANI process
   ```
4. SITL copters: `python scripts\sitl.py stop`.

Logs and the mission database stay in `data\runs\<time>\` (`data\runs\LATEST` names the newest).

---

## 8. Troubleshooting

| Problem | Cause | Fix |
|---|---|---|
| `ports already in use` with PIDs | Old stack still running | `python -m sanjeevani stop`, then relaunch |
| Page won't open | Stack not running / other port | Check the window for `Sanjaya web UI on ...` and use that port |
| START greyed out | Not READY | Read the START checklist ([6.4](#64-ready-and-the-start-checklist)) |
| Drone card grey, no telemetry | Radio unplugged, wrong COM port, drone off; SITL not running or launched without `--sitl` | Check Device Manager and the preset; `sitl.py status`; read `logs\narada.log` |
| Wrong drone shows data | `sysid` or `radio:` mismatch in the preset | Match `sysid` to `SYSID_THISMAV` and each radio to its drone |
| SITL copters connect but real ones don't | `SANJEEVANI_MAVLINK` still set | `Remove-Item Env:SANJEEVANI_MAVLINK` and relaunch |
| GPS never ready in SITL | EKF settling | Wait ~30 s; `sitl.py start -n 8 --wipe` if it persists |
| Battery blocks START | Below 80 % | Swap the pack (deliberate threshold) |
| Map is a plain grid | No cached tiles for this area | Run `fetch_tiles.py` online ([section 2](#2-before-you-go-to-the-field-fetch-map-tiles)), reload |
| Map blurry when zoomed in | Past cached zoom (overzoom) | Normal; fetch with a higher `--zmax` if needed |
| `already holds a mission ... Pass --resume` | `--run-dir` points at an old run | Add `--resume`, or drop `--run-dir` |
| `radio rN not found` in the log, drone card grey | Radio unplugged or wrong port in the preset (normal on a bench with no hardware: the stack keeps running and retries every second) | Plug the radio in; macOS: `ls /dev/cu.*`, or set `usb_serial` in the preset |
| Video tile says NO SIGNAL / *capture card not found* | Capture card unplugged or wrong `capture` index | Plug it in; Garuda retries every 2 s |
| Launch stops at once with `CONFIG ERROR` | The fleet YAML is invalid or missing | Fix the file/line named in the message, then relaunch |
| A module keeps restarting, then the stack stops | Real fault in that module | Send `data\runs\<run>\logs\<module>.log` to the developers |
| `pip install` fails offline | Wheelhouse missing / wrong Python version or OS | Rebuild with `build_wheelhouse.py` on the same Python version, or `--target` the laptop's OS/CPU |
| macOS: `/dev/cu.*` has no radio | Driver not loaded or not approved | See [macOS radios](#radios-and-drivers) |
| macOS: `Resource busy` on a port | Another app (Mission Planner, `screen`) holds it | Close that app; use the `/dev/cu.*` name |
| macOS: `arducopter` "cannot be opened" | Gatekeeper quarantine | `xattr -d com.apple.quarantine path/to/arducopter` |
| macOS: no video, camera prompt never seen | Terminal has no Camera permission | System Settings → Privacy & Security → Camera → enable Terminal, relaunch |

---

## 9. Quick-reference card

```
SETUP      .\.venv\Scripts\Activate.ps1
TILES      python scripts\fetch_tiles.py --center LAT,LON --radius 800      (online, before the field)
SITL       python scripts\sitl.py start -n 8
           python -m sanjeevani --fleet config/presets/sitl-5p3.yaml --sitl
REAL       python -m sanjeevani --fleet config/presets/5p3.yaml
SIM DEMO   python -m sanjeevani --fleet config/presets/3p2.yaml --sim
OPEN       http://127.0.0.1:8080

FLOW       D draw (Enter done) / K import KML  ->  set survivors (10) [+ count uncertain]
           ->  L LOAD  ->  wait READY (checklist green)  ->  S START (confirm)
           ->  SEARCH  ->  DELIVER  ->  DONE

SAFETY     R RECALL (return home)        Shift+A ABORT (land now)     both confirm

VIEW       V 2D/3D   M basemap   F fit/reset   1-9 select/follow   0 unfollow
           T sunlight theme   / search log   ? help   Esc close/cancel
           wheel/pinch zoom to cursor, two-finger pan, drag pan (3D: orbit)

STOP       Ctrl+C   |   python -m sanjeevani stop   |   python scripts\sitl.py stop
START NEEDS telemetry + battery >= 80 % + GPS + uploads + failsafe params, per drone
MACOS      source .venv/bin/activate   |   ls /dev/cu.*   |   export SANJEEVANI_MAVLINK=...
```

---

## macOS

Everything runs on macOS 13+ on Apple silicon (arm64) and Intel (x86_64); CI tests both on every push.
Commands are the same as in the sections above, with three differences: `/` in paths,
`source .venv/bin/activate` instead of `Activate.ps1`, and `export`/`unset` instead of `$env:`.

### Install

```bash
xcode-select --install                         # compilers + git (once)
brew install python@3.12 git-lfs               # Homebrew from https://brew.sh if missing
git lfs install && git lfs pull                # detector weights
python3.12 -m venv .venv
source .venv/bin/activate                      # every new Terminal window
python -m pip install -r requirements.txt
```

Use the Homebrew (or python.org) Python 3.12, not the system `/usr/bin/python3`. For an offline field Mac,
build the wheelhouse on a connected machine with
`python scripts/build_wheelhouse.py --target macos-arm64 --python 3.12` (`macos-x86` for Intel), copy the
folder, then `pip install --no-index --find-links wheelhouse -r requirements.txt`.

### Radios and drivers

- List ports: `ls /dev/cu.*` or `python -m serial.tools.list_ports -v`. Use the **`/dev/cu.*`** name
  (`cu.usbserial-XXXX` for FTDI/CP210x, `cu.usbmodemXXXX` for USB-CDC). The `tty.*` twin waits for a
  modem carrier on open; SANJEEVANI converts a `tty.` name to `cu.` for you.
- **FTDI** (most SiK radios, e.g. Holybro/3DR): driver built into macOS, nothing to install.
- **CP210x** (Silicon Labs): recent macOS includes a driver. If no port appears, install the Silicon Labs
  *CP210x VCP driver for macOS*, approve it in **System Settings → Privacy & Security** (*Allow*), replug.
- **CH340/CH341** clones: install the WCH macOS driver and approve it the same way.
- Port names change with the USB socket. Put each radio's `usb_serial` in the preset
  ([section 4](#4-real-hardware-bring-up)) so it is found wherever it is plugged in.

### SITL on macOS

ArduPilot ships no prebuilt SITL for macOS, so build it once (needs internet):

```bash
git clone --recurse-submodules https://github.com/ArduPilot/ardupilot ~/ardupilot
cd ~/ardupilot && Tools/environment_install/install-prereqs-mac.sh -y && . ~/.profile
./waf configure --board sitl && ./waf copter
```

The build matches your Mac's CPU. `python scripts/sitl.py start -n 8` then finds
`~/ardupilot/build/sitl/bin/arducopter` by itself (or set `export SANJEEVANI_SITL_BIN=/path/to/arducopter`,
or `ARDUPILOT_HOME`). `python scripts/sitl.py env` prints the `export SANJEEVANI_MAVLINK=...` line; clear it
with `unset SANJEEVANI_MAVLINK` before flying real hardware.

### Permission prompts

- **Gatekeeper**: a binary copied from another Mac or downloaded (e.g. `arducopter`) may be refused with
  *"cannot be opened because the developer cannot be verified"*. Run
  `xattr -d com.apple.quarantine path/to/arducopter`, or allow it in **System Settings → Privacy & Security**.
- **Local Network** (macOS 15+): Terminal/Python may ask to *find devices on your local network*. Click
  **Allow**. The GCS itself only uses `127.0.0.1`, but UDP MAVLink links can trigger the prompt.
- **Incoming connections** (firewall on): allow or deny Python; only local connections are needed.
- **Camera**: the first live-video launch asks for Terminal's camera access (USB/HDMI capture cards count as
  cameras). Allow it; if declined, enable it in **System Settings → Privacy & Security → Camera**, relaunch.

### Run and stop

```bash
source .venv/bin/activate
python -m sanjeevani --fleet config/presets/5p3.yaml        # Ctrl+C to stop
open http://127.0.0.1:8080
python -m sanjeevani stop                                    # if the Terminal was closed or ports stay busy
python scripts/sitl.py stop
```
