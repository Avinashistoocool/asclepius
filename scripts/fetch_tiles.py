"""Pre-download map tiles for the field (run while you still have internet), so the GCS map works offline.

Tiles go into one MBTiles file (a single sqlite file) per layer under ``data/tiles/``; Sanjaya serves them at
``/tiles/{layer}/{z}/{x}/{y}`` and the map overzooms (scales up the deepest cached tiles) past ``--zmax``.

    # satellite (Esri World Imagery) for a KML search area + 300 m margin, zoom 14..19
    python scripts/fetch_tiles.py --kml field.kml
    # a box (south,west,north,east), streets (OpenStreetMap) too
    python scripts/fetch_tiles.py --bbox 28.540,77.185,28.553,77.201 --layer all
    # a circle around a point, see the size first without downloading
    python scripts/fetch_tiles.py --center 28.5466,77.1930 --radius 600 --dry-run
    # our own survey orthophoto (GeoTIFF) -> data/tiles/ortho.mbtiles (needs rasterio + Pillow)
    python scripts/fetch_tiles.py --from-geotiff data/ortho/field.tif

Re-running the same command resumes: tiles already in the file are skipped, failed ones are retried.
Standard library only for downloads. Be polite to the tile servers: keep the default rate and small areas.
"""
from __future__ import annotations

import argparse
import io
import math
import sqlite3
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
USER_AGENT = "SANJEEVANI-GCS-tilecache/1.0 (offline field cache; NIDAR team)"
EARTH = 6378137.0

# Average bytes per tile, used for the size estimate only.
LAYERS = {
    "satellite": {
        "url": "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",  # rulecheck: allow OFFLINE pre-flight cache builder, run online before the field
        "format": "jpg", "avg": 22_000, "max_tiles": 60_000, "rate": 8.0,
        "attribution": "Esri, Maxar, Earthstar Geographics, and the GIS User Community",
    },
    "streets": {
        # OSM tile policy: valid User-Agent, no heavy bulk downloads. Keep the area small.
        "url": "https://tile.openstreetmap.org/{z}/{x}/{y}.png",  # rulecheck: allow OFFLINE pre-flight cache builder
        "format": "png", "avg": 12_000, "max_tiles": 5_000, "rate": 2.0,
        "attribution": "(c) OpenStreetMap contributors",
    },
}


# ------------------------------------------------------------------ tile maths (Web Mercator / XYZ)
def lonlat_to_tile(lon: float, lat: float, z: int) -> tuple[int, int]:
    lat = max(-85.0511, min(85.0511, lat))
    n = 1 << z
    x = int((lon + 180.0) / 360.0 * n)
    y = int((1.0 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2.0 * n)
    return min(n - 1, max(0, x)), min(n - 1, max(0, y))


def tile_range(bbox: tuple[float, float, float, float], z: int) -> tuple[int, int, int, int]:
    s, w, n, e = bbox
    x0, y0 = lonlat_to_tile(w, n, z)
    x1, y1 = lonlat_to_tile(e, s, z)
    return x0, y0, x1, y1


def count_tiles(bbox, zmin: int, zmax: int) -> int:
    total = 0
    for z in range(zmin, zmax + 1):
        x0, y0, x1, y1 = tile_range(bbox, z)
        total += (x1 - x0 + 1) * (y1 - y0 + 1)
    return total


def tile_bounds_merc(z: int, x: int, y: int) -> tuple[float, float, float, float]:
    """(minx, miny, maxx, maxy) in EPSG:3857 metres."""
    size = 2 * math.pi * EARTH / (1 << z)
    minx = -math.pi * EARTH + x * size
    maxy = math.pi * EARTH - y * size
    return minx, maxy - size, minx + size, maxy


def pad_bbox(bbox, margin_m: float):
    s, w, n, e = bbox
    dlat = margin_m / 111_320.0
    dlon = margin_m / (111_320.0 * max(0.01, math.cos(math.radians((s + n) / 2))))
    return s - dlat, w - dlon, n + dlat, e + dlon


def kml_bbox(path: Path):
    pts = []
    for el in ET.parse(path).getroot().iter():
        if el.tag.rsplit("}", 1)[-1] == "coordinates" and el.text:
            for tok in el.text.split():
                parts = tok.split(",")
                if len(parts) >= 2:
                    pts.append((float(parts[1]), float(parts[0])))
    if not pts:
        raise SystemExit(f"no coordinates found in {path}")
    lats, lons = [p[0] for p in pts], [p[1] for p in pts]
    return min(lats), min(lons), max(lats), max(lons)


# ------------------------------------------------------------------ MBTiles
def open_mbtiles(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE IF NOT EXISTS metadata (name TEXT PRIMARY KEY, value TEXT)")
    db.execute("CREATE TABLE IF NOT EXISTS tiles (zoom_level INTEGER, tile_column INTEGER, tile_row INTEGER, "
               "tile_data BLOB)")
    db.execute("CREATE UNIQUE INDEX IF NOT EXISTS tile_index ON tiles (zoom_level, tile_column, tile_row)")
    return db


def write_meta(db: sqlite3.Connection, name: str, fmt: str, attribution: str) -> None:
    lo, hi = db.execute("SELECT min(zoom_level), max(zoom_level) FROM tiles").fetchone()
    meta = {"name": name, "format": fmt, "type": "baselayer", "version": "1", "attribution": attribution,
            "description": "SANJEEVANI offline field cache"}
    if hi is not None:
        meta.update(minzoom=str(lo), maxzoom=str(hi))
        # bounds from the deepest zoom's tile extent (W,S,E,N)
        x0, x1, r0, r1 = db.execute("SELECT min(tile_column), max(tile_column), min(tile_row), max(tile_row) "
                                    "FROM tiles WHERE zoom_level=?", (hi,)).fetchone()
        n = 1 << hi
        y_top, y_bot = n - 1 - r1, n - 1 - r0

        def lat(y):
            return math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y / n))))
        meta["bounds"] = f"{x0 / n * 360 - 180:.6f},{lat(y_bot + 1):.6f},{(x1 + 1) / n * 360 - 180:.6f},{lat(y_top):.6f}"
    db.executemany("INSERT OR REPLACE INTO metadata (name, value) VALUES (?, ?)", meta.items())
    db.commit()


def have_tile(db, z, x, y) -> bool:
    return db.execute("SELECT 1 FROM tiles WHERE zoom_level=? AND tile_column=? AND tile_row=?",
                      (z, x, (1 << z) - 1 - y)).fetchone() is not None


def put_tile(db, z, x, y, data: bytes) -> None:
    db.execute("INSERT OR REPLACE INTO tiles (zoom_level, tile_column, tile_row, tile_data) VALUES (?, ?, ?, ?)",
               (z, x, (1 << z) - 1 - y, sqlite3.Binary(data)))


# ------------------------------------------------------------------ download
def fetch(url: str, timeout: float = 20.0, tries: int = 3) -> bytes | None:
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "image/*"})
            with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 - fixed https tile hosts
                data = r.read()
                return data if data else None
        except urllib.error.HTTPError as exc:
            if exc.code in (404, 410):
                return None
            if exc.code == 429 or exc.code >= 500:
                time.sleep(2.0 * (i + 1))
                continue
            raise
        except (urllib.error.URLError, TimeoutError, OSError):
            time.sleep(1.5 * (i + 1))
    raise RuntimeError(f"failed after {tries} tries: {url}")


def human(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"


def download_layer(name: str, bbox, zmin: int, zmax: int, out: Path, rate: float | None, yes: bool,
                   dry_run: bool, force: bool) -> int:
    spec = LAYERS[name]
    total = count_tiles(bbox, zmin, zmax)
    path = out / f"{name}.mbtiles"
    have = 0
    db = open_mbtiles(path) if not dry_run or path.exists() else None
    if db is not None:
        for z in range(zmin, zmax + 1):
            x0, y0, x1, y1 = tile_range(bbox, z)
            have += db.execute("SELECT count(*) FROM tiles WHERE zoom_level=? AND tile_column BETWEEN ? AND ? "
                               "AND tile_row BETWEEN ? AND ?",
                               (z, x0, x1, (1 << z) - 1 - y1, (1 << z) - 1 - y0)).fetchone()[0]
    todo = total - have
    rate = rate or spec["rate"]
    print(f"[{name}] z{zmin}-{zmax}: {total} tiles in area, {have} already cached, {todo} to download")
    for z in range(zmin, zmax + 1):
        x0, y0, x1, y1 = tile_range(bbox, z)
        print(f"    z{z}: {(x1 - x0 + 1) * (y1 - y0 + 1):>6} tiles")
    print(f"[{name}] estimated download ~{human(todo * spec['avg'])} (file ~{human(total * spec['avg'])}), "
          f"~{todo / rate / 60:.1f} min at {rate:g} tiles/s -> {path}")
    if dry_run or todo == 0:
        if db is not None:
            db.close()
        return 0
    if todo > spec["max_tiles"] and not force:
        print(f"[{name}] refusing {todo} tiles (> {spec['max_tiles']}): shrink the area / --zmax, or pass --force. "
              "Tile servers ban bulk scrapers.", file=sys.stderr)
        db.close()
        return 2
    if not yes:
        if not sys.stdin.isatty():
            print("pass --yes to download without the prompt", file=sys.stderr)
            db.close()
            return 2
        if input(f"Download {todo} {name} tiles? [y/N] ").strip().lower() not in ("y", "yes"):
            db.close()
            return 1
    done = missing = failed = 0
    got_bytes = 0
    gap = 1.0 / rate
    t_start = last = time.monotonic()
    try:
        for z in range(zmin, zmax + 1):
            x0, y0, x1, y1 = tile_range(bbox, z)
            for x in range(x0, x1 + 1):
                for y in range(y0, y1 + 1):
                    if have_tile(db, z, x, y):
                        continue
                    wait = last + gap - time.monotonic()
                    if wait > 0:
                        time.sleep(wait)
                    last = time.monotonic()
                    try:
                        data = fetch(spec["url"].format(z=z, x=x, y=y))
                    except Exception as exc:  # noqa: BLE001 - keep going, a rerun retries it
                        failed += 1
                        print(f"  ! z{z}/{x}/{y}: {exc}", file=sys.stderr)
                        continue
                    if data is None:
                        missing += 1
                        continue
                    put_tile(db, z, x, y, data)
                    done += 1
                    got_bytes += len(data)
                    if done % 50 == 0:
                        db.commit()
                        el = time.monotonic() - t_start
                        print(f"  {done}/{todo} ({human(got_bytes)}, {done / el:.1f}/s)", flush=True)
    except KeyboardInterrupt:
        print("\ninterrupted; progress is saved, rerun the same command to resume")
    finally:
        db.commit()
        write_meta(db, name, spec["format"], spec["attribution"])
        db.close()
    print(f"[{name}] downloaded {done} ({human(got_bytes)}), {missing} not available, {failed} failed"
          + (" - rerun to retry" if failed else ""))
    return 1 if failed else 0


# ------------------------------------------------------------------ GeoTIFF / orthophoto -> tiles
def from_geotiff(src: Path, out: Path, name: str, zmin: int | None, zmax: int | None, dry_run: bool) -> int:
    try:
        import numpy as np
        import rasterio
        from PIL import Image
        from rasterio.enums import Resampling
        from rasterio.transform import from_bounds
        from rasterio.warp import calculate_default_transform, reproject, transform_bounds
    except ImportError as exc:
        print(f"--from-geotiff needs rasterio, numpy and Pillow ({exc}); skipping", file=sys.stderr)
        return 2
    dst_crs = "EPSG:3857"
    with rasterio.open(src) as ds:
        if ds.crs is None:
            print(f"{src} has no CRS (not georeferenced); skipping", file=sys.stderr)
            return 2
        w, s, e, n = transform_bounds(ds.crs, "EPSG:4326", *ds.bounds)
        tr, _, _ = calculate_default_transform(ds.crs, dst_crs, ds.width, ds.height, *ds.bounds)
        res = abs(tr.a)
        native = max(1, min(22, math.ceil(math.log2(2 * math.pi * EARTH / 256 / res))))
        zmax = zmax if zmax is not None else native
        zmin = zmin if zmin is not None else max(1, zmax - 5)
        bbox = (s, w, n, e)
        total = count_tiles(bbox, zmin, zmax)
        print(f"[{name}] {src.name}: {ds.width}x{ds.height}px, {res:.2f} m/px -> native z{native}; "
              f"z{zmin}-{zmax}: {total} tiles -> {out / (name + '.mbtiles')}")
        if dry_run:
            return 0
        bands = [1, 2, 3] if ds.count >= 3 else [1]
        db = open_mbtiles(out / f"{name}.mbtiles")
        written = 0
        for z in range(zmin, zmax + 1):
            x0, y0, x1, y1 = tile_range(bbox, z)
            for x in range(x0, x1 + 1):
                for y in range(y0, y1 + 1):
                    dst_tr = from_bounds(*tile_bounds_merc(z, x, y), 256, 256)
                    rgb = np.zeros((len(bands), 256, 256), dtype=np.uint8)
                    for i, b in enumerate(bands):
                        reproject(rasterio.band(ds, b), rgb[i], dst_transform=dst_tr, dst_crs=dst_crs,
                                  resampling=Resampling.bilinear, dst_nodata=0)
                    mask = np.zeros((256, 256), dtype=np.uint8)
                    reproject(ds.dataset_mask(), mask, src_transform=ds.transform, src_crs=ds.crs,
                              dst_transform=dst_tr, dst_crs=dst_crs, resampling=Resampling.nearest, dst_nodata=0)
                    if not mask.any():
                        continue
                    if len(bands) == 1:
                        rgb = np.repeat(rgb, 3, axis=0)
                    img = Image.fromarray(np.dstack([rgb[0], rgb[1], rgb[2], mask]), "RGBA")
                    buf = io.BytesIO()
                    img.save(buf, "PNG", optimize=True)
                    put_tile(db, z, x, y, buf.getvalue())
                    written += 1
            db.commit()
            print(f"  z{z} done ({written} tiles so far)", flush=True)
        write_meta(db, name, "png", f"own survey: {src.name}")
        db.close()
    print(f"[{name}] wrote {written} tiles")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    area = ap.add_mutually_exclusive_group()
    area.add_argument("--bbox", help="south,west,north,east in degrees")
    area.add_argument("--kml", type=Path, help="search-area KML (the same file you import in the GCS)")
    area.add_argument("--center", help="lat,lon (use with --radius)")
    area.add_argument("--from-geotiff", type=Path, metavar="TIF",
                      help="convert a georeferenced GeoTIFF/orthophoto (e.g. data/ortho/*.tif) into a tile layer")
    ap.add_argument("--radius", type=float, default=500.0, help="metres around --center (default 500)")
    ap.add_argument("--margin", type=float, default=300.0, help="metres added around --kml / --bbox (default 300)")
    ap.add_argument("--layer", choices=[*LAYERS, "all"], default="satellite", help="default: satellite")
    ap.add_argument("--zmin", type=int, default=None, help="default 14")
    ap.add_argument("--zmax", type=int, default=None, help="default 19 (the map overzooms beyond it)")
    ap.add_argument("--out", type=Path, default=ROOT / "data" / "tiles", help="default data/tiles")
    ap.add_argument("--name", default="ortho", help="layer name for --from-geotiff (default ortho)")
    ap.add_argument("--rate", type=float, default=None, help="tiles per second (default 8 satellite, 2 streets)")
    ap.add_argument("--dry-run", action="store_true", help="print the tile count and size estimate only")
    ap.add_argument("--yes", "-y", action="store_true", help="do not ask before downloading")
    ap.add_argument("--force", action="store_true", help="allow more than the per-layer tile cap")
    a = ap.parse_args(argv)

    if a.from_geotiff:
        return from_geotiff(a.from_geotiff, a.out, a.name, a.zmin, a.zmax, a.dry_run)

    zmin = 14 if a.zmin is None else a.zmin
    zmax = 19 if a.zmax is None else a.zmax
    if not 0 <= zmin <= zmax <= 22:
        ap.error("need 0 <= zmin <= zmax <= 22")
    if a.bbox:
        s, w, n, e = (float(v) for v in a.bbox.split(","))
        bbox = pad_bbox((min(s, n), min(w, e), max(s, n), max(w, e)), a.margin)
    elif a.kml:
        bbox = pad_bbox(kml_bbox(a.kml), a.margin)
    elif a.center:
        lat, lon = (float(v) for v in a.center.split(","))
        bbox = pad_bbox((lat, lon, lat, lon), a.radius)
    else:
        ap.error("give an area: --bbox, --kml, --center (or --from-geotiff)")
    print(f"area S,W,N,E = {bbox[0]:.5f},{bbox[1]:.5f},{bbox[2]:.5f},{bbox[3]:.5f}")
    rc = 0
    for name in (LAYERS if a.layer == "all" else [a.layer]):
        rc = max(rc, download_layer(name, bbox, zmin, zmax, a.out, a.rate, a.yes, a.dry_run, a.force))
    if not a.dry_run:
        print("restart the stack (or just reload the GCS page) to see the tiles; pick the layer with M")
    return rc


if __name__ == "__main__":
    sys.exit(main())
