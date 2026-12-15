# Sanjaya

**Operator UI.** Two front ends on the same bus contract (`sanjeevani/common/`):

- **Web** (this package): stdlib `http.server` on `127.0.0.1`, any browser on the GCS laptop.
- **Native desktop** (PySide6): `sanjeevani/sanjaya/desktop/`, built in a separate branch.

| Inputs | Outputs |
|---|---|
| `state.*`, `garuda.video`, `garuda.det`, `kala.delay`, `plan.missions`, `sys.*`, `vishnu.alert`, frames (shm ring) | commands to Brahma (LOAD / START / ABORT / RECALL only) |

## Web front end

Started by Vishnu as the last process (`python -m sanjeevani --fleet ... [--web-port 8080] [--tiles data/tiles]`),
or alone with `python -m sanjeevani.sanjaya --fleet config/presets/3p2.yaml`.

| Route | What |
|---|---|
| `GET /` | the UI (`web/static/`) |
| `GET /vendor/leaflet/*` | vendored Leaflet (no CDN) |
| `GET /vendor/three/*` | vendored three.js r158 for the 3D tab (no CDN, MIT) |
| `GET /tiles/index.json` | cached layers with zoom range, format and bounds |
| `GET /tiles/{layer}/{z}/{x}/{y}` | offline tile from `data/tiles/{layer}.mbtiles` (or an XYZ folder); a missing tile is an empty `204`, so the drawn grid shows through. The legacy `/tiles/{z}/{x}/{y}.png` serves the default layer |
| `GET /api/state` | cached bus state + fleet |
| `GET /video/{sysid}.jpg` | newest frame from Garuda's shm ring (204 when none) |
| `POST /api/cmd` | `{"cmd": "LOAD", "args": {"boundary": [[lat, lon], ...], "survivors_expected": 10, "count_uncertain": false}}`; needs header `X-Sanjaya: 1` |

### Using the UI

The map fills the screen, with dark glass panels floating over it:

- **Top bar**: preset, phase pill, mission clock, fleet chips (drones with link, drones with a GPS position,
  lowest battery, airborne) and survivor counters (found / expected, confirmed, served, kits).
- **Left rail**: one card per drone, with its live camera thumbnail (every feed is visible at once), role,
  status dot, mode, armed, altitude, speed, battery bar, link bars and kits. Click a card (or press `1` to `9`)
  to select that drone. Click a thumbnail to enlarge it.
- **Right panel**: **Setup** (the guided steps below), **Drone** (the selected drone's HUD: artificial horizon,
  heading tape, speed and altitude tapes, a larger camera view with detection boxes, and centre / follow-in-3D /
  enlarge-video buttons) and **Survivors**. Speed, bank and link bars are estimated in the browser from the
  telemetry the GCS receives, which carries no attitude or RSSI.
- **Bottom dock**: phase timeline with coverage and served progress bars, the event log, and the action buttons
  (LOAD and START large, RECALL and the red ABORT guarded by confirmations).

Steps for the operator:

1. **Area**: press **Draw** (`D`) and click the corners on the map, then press `Enter` to close it. Or press
   **Import KML** (`K`).
2. **Load**: enter the number of survivors you expect (default 10). Tick **count uncertain** if you are not sure
   of it. Then press **LOAD** (`L`). Brahma plans the sectors and uploads them, and the lanes appear on the map.
3. **Ready**: the checklist shows each item that is still blocking START, per drone. These are no telemetry,
   battery under 80%, no 3D GPS fix, mission not uploaded, and failsafe params not confirmed. It reads
   `mission.not_ready` when Brahma sends it, otherwise `mission.warnings`.
4. **Start**: the large **START** button (`S`) unlocks once the checklist is clear, and asks for confirmation.
   During the mission, **RECALL** (`R`, brings every drone home) and **ABORT** (`Shift+A`) are always
   visible, and both ask for confirmation.

The Survivors tab lists each survivor as detected, confirmed, kit en route or served; click a row to zoom to it.
On the map, survivors are glowing markers coloured by status. Each camera thumbnail shows fps and Garuda boxes; a
NO VIDEO tile says why a feed is missing. You can filter the event log by level or text.

**3D tab** (`V` switches between Map and 3D): this tab reads the same live state as the map. It shows every drone
at its real altitude with a stalk to the ground and a trail, the search area and its walls, the planned sweep
lanes, the area already covered, survivors coloured by status, and delivery targets with a line from the assigned
drone. The cached satellite tiles are draped on the ground. Drag to orbit, right-drag or Shift-drag to pan, and scroll to zoom. Use **Follow** or press `1` to `9` to
follow a drone, and `0` to stop. **Reset** (`F`) brings back the default view. Everything is local, so it works
without internet. If WebGL is unavailable, the tab says so and the map still works.

**Basemap** (`M`, or the Map pill at the top right): Satellite, Streets or None. Layers come from the offline
cache in `data/tiles/` (see [Offline map tiles](#offline-map-tiles)); a layer that isn't cached is greyed out.
Past the cached maximum zoom the map scales up the deepest tiles, so you can still zoom in to z22.

**Zoom and pan** work the same in Map and 3D, always toward the cursor and smoothly:

| Input | Map | 3D |
|---|---|---|
| Mouse wheel | zoom | zoom |
| Trackpad pinch (arrives as Ctrl+wheel) | zoom; the browser page never zooms | zoom |
| Trackpad two-finger scroll | pan | pan |
| Touch: two-finger pinch / move | zoom / pan | zoom / pan |
| Drag | pan | orbit (right-drag or Shift-drag pans) |

### Offline map tiles

The field laptop has no internet, so download the arena's map tiles beforehand, while online:

```powershell
python scripts/fetch_tiles.py --center 28.5466,77.1930 --radius 800        # satellite z14-19 around a point
python scripts/fetch_tiles.py --kml arena.kml --margin 300 --layer all       # a KML area + 300 m, satellite and streets
python scripts/fetch_tiles.py --bbox 28.54,77.18,28.55,77.20 --dry-run      # only print the tile count and size estimate
```

- Sources: Esri World Imagery (`satellite`, default) and OpenStreetMap (`streets`, max z18 by OSM policy).
- Output: `data/tiles/satellite.mbtiles` and `data/tiles/streets.mbtiles` (SQLite). `data/tiles/` is not committed.
- It prints the per-zoom tile count and a size and time estimate, then asks before downloading (`--yes` skips the
  question). Downloads are rate-limited and send a User-Agent. Re-running resumes: tiles already in the file are
  skipped (`--force` re-downloads them).
- Options: `--zmin` / `--zmax` (default 14 / 19), `--margin` metres, `--out` folder, `--rate` tiles per second.
- **Own orthophoto**: `python scripts/fetch_tiles.py --from-geotiff data/ortho/survey.tif --name ortho` tiles a
  GeoTIFF from a survey flight into `data/tiles/ortho.mbtiles`, which shows up as an extra button in the Map pill.
  It needs `rasterio` (GDAL itself isn't required).
- Restart isn't needed: the UI picks up new layers when the page is reloaded.

| Key | Action |
|---|---|
| `D` / `K` / `L` / `S` / `R` | draw area / import KML / load / start / recall |
| `V` | switch Map / 3D |
| `M` | next basemap (Satellite / Streets / None) |
| `F` | fit mission (map) or reset view (3D) |
| `1`–`9`, `0` | focus or follow drone N, stop following |
| `T` | switch between the dark and sunlight (high-contrast light) themes |
| `/` | search the event log |
| `Enter` / `Esc` | confirm / cancel a dialog |
| `?` | help |

Design: [12-gcs-ui.md](../../docs/architecture/12-gcs-ui.md), [SANJEEVANI.md](../../docs/software/SANJEEVANI.md).
