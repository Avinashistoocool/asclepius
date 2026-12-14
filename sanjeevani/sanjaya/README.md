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
| `GET /tiles/{z}/{x}/{y}.png` | offline tiles from an XYZ folder or `.mbtiles`; 404 falls back to a drawn grid |
| `GET /api/state` | cached bus state + fleet |
| `GET /video/{sysid}.jpg` | newest frame from Garuda's shm ring (204 when none) |
| `POST /api/cmd` | `{"cmd": "LOAD", "args": {"boundary": [[lat, lon], ...]}}`; needs header `X-Sanjaya: 1` |

UI: top bar (clock, phase, progress, process health, the four buttons; after START only RECALL and ABORT),
offline map (boundary, planned lanes, drone tracks, survivor pins with σ circles), the **video wall** with every
feed at once (one tile per drone in the fleet YAML, at least 5, searchers left and deliverers right, fps and
latency, Garuda boxes, red NO VIDEO state), drone cards, survivor table and event log.
LOAD: press LOAD, click the boundary on the map (or import a KML), press LOAD again.

Design: [12-gcs-ui.md](../../docs/architecture/12-gcs-ui.md), [SANJEEVANI.md](../../docs/software/SANJEEVANI.md).
