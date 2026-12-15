"""Sanjaya web front end: stdlib ``http.server`` on 127.0.0.1 serving the operator UI.

Routes (all local, no external URL is ever referenced):

* ``GET /``                      the single-page UI (``static/index.html``)
* ``GET /static/*``, ``/vendor/*`` UI script/CSS and vendored Leaflet
* ``GET /tiles/index.json``      offline tile layers found under ``--tiles`` (name, format, zoom range, bounds)
* ``GET /tiles/{layer}/{z}/{x}/{y}`` one tile of ``{layer}.mbtiles`` (or an XYZ folder); missing -> 204, UI overzooms
* ``GET /tiles/{z}/{x}/{y}.png`` legacy route: the default layer
* ``GET /api/state``             cached bus state (mission, drones, survivors, tasks, video, plan, events, fleet)
* ``GET /video/{sysid}.jpg``     latest frame from Garuda's shm ring (204 when there is none yet)
* ``POST /api/cmd``              LOAD / START / ABORT / RECALL only, forwarded to Brahma's command endpoint

POSTs need the ``X-Sanjaya: 1`` header (a cross-site page cannot set it without a CORS preflight, which is refused).
"""
from __future__ import annotations

import json
import logging
import mimetypes
import re
import socketserver
import sqlite3
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable

from ...common import contract as C

log = logging.getLogger("sanjaya")

WEB_DIR = Path(__file__).resolve().parent
STATIC_ROOTS = {"static": WEB_DIR / "static", "vendor": WEB_DIR / "vendor"}
_TILE_RE = re.compile(r"^/tiles/(\d{1,2})/(\d{1,7})/(\d{1,7})\.png$")
_LAYER_TILE_RE = re.compile(r"^/tiles/([a-z][a-z0-9_-]{0,31})/(\d{1,2})/(\d{1,7})/(\d{1,7})(?:\.(?:png|jpe?g|webp))?$")
LAYER_ORDER = ("satellite", "streets", "ortho")
_VIDEO_RE = re.compile(r"^/video/(\d{1,3})\.jpg$")
MAX_BODY = 256 * 1024
VIDEO_W, VIDEO_H = 640, 360
JPEG_QUALITY = 70


def tile_mime(data: bytes) -> str:
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return "image/png"


class TileSource:
    """One offline tile layer: ``root/z/x/y.(png|jpg)`` folder or an MBTiles file (TMS row order)."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self._local = threading.local()
        self._meta: dict | None = None

    @property
    def is_mbtiles(self) -> bool:
        return self.path.suffix.lower() == ".mbtiles"

    def _db(self) -> sqlite3.Connection | None:
        if not self.path.is_file():
            return None
        db = getattr(self._local, "db", None)
        if db is None:
            db = sqlite3.connect(f"file:{self.path.as_posix()}?mode=ro", uri=True, check_same_thread=False)
            self._local.db = db
        return db

    def get(self, z: int, x: int, y: int) -> bytes | None:
        if self.is_mbtiles:
            db = self._db()
            if db is None:
                return None
            try:
                row = db.execute("SELECT tile_data FROM tiles WHERE zoom_level=? AND tile_column=? AND tile_row=?",
                                 (z, x, (1 << z) - 1 - y)).fetchone()
            except sqlite3.Error:
                return None
            return bytes(row[0]) if row else None
        for ext in ("png", "jpg", "jpeg", "webp"):
            f = self.path / str(z) / str(x) / f"{y}.{ext}"
            if f.is_file():
                return f.read_bytes()
        return None

    def meta(self) -> dict:
        """Zoom range / bounds so the UI can overzoom past the cached max zoom (cached after first read)."""
        if self._meta is not None:
            return self._meta
        m: dict[str, Any] = {}
        if self.is_mbtiles:
            db = self._db()
            if db is None:
                return {}
            try:
                m = {k: v for k, v in db.execute("SELECT name, value FROM metadata")}
                lo, hi = db.execute("SELECT min(zoom_level), max(zoom_level) FROM tiles").fetchone()
            except sqlite3.Error:
                return {}
            if hi is None:
                return {}
        else:
            zs = [int(d.name) for d in self.path.iterdir() if d.is_dir() and d.name.isdigit()] if self.path.is_dir() else []
            if not zs:
                return {}
            lo, hi = min(zs), max(zs)
        out: dict[str, Any] = {"minzoom": int(lo), "maxzoom": int(hi), "format": m.get("format", "png"),
                               "attribution": m.get("attribution", "")}
        try:
            out["bounds"] = [float(v) for v in m["bounds"].split(",")]  # W,S,E,N
        except (KeyError, ValueError, AttributeError):
            pass
        self._meta = out
        return out


class TileLibrary:
    """Every offline layer under ``--tiles``: ``{name}.mbtiles`` files and XYZ sub-folders.

    ``--tiles`` may also be a single ``.mbtiles`` file or a bare XYZ folder (older setups); that becomes ``satellite``.
    """

    def __init__(self, root: str | Path):
        self.root = Path(root)
        self._cache: dict[str, TileSource] = {}

    def _bare_xyz(self) -> bool:
        return self.root.is_dir() and any(d.is_dir() and d.name.isdigit() for d in self.root.iterdir())

    def layers(self) -> dict[str, TileSource]:
        out: dict[str, TileSource] = {}
        if self.root.suffix.lower() == ".mbtiles":
            out["satellite"] = TileSource(self.root)
        elif self._bare_xyz():
            out["satellite"] = TileSource(self.root)
        elif self.root.is_dir():
            for f in sorted(self.root.iterdir()):
                name = f.stem.lower()
                if not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", name):
                    continue
                if f.is_file() and f.suffix.lower() == ".mbtiles":
                    out[name] = TileSource(f)
                elif f.is_dir() and any(d.is_dir() and d.name.isdigit() for d in f.iterdir()):
                    out.setdefault(name, TileSource(f))
        return out

    def source(self, layer: str) -> TileSource | None:
        cache = self._cache
        src = cache.get(layer)
        if src is None or not src.path.exists():
            src = self.layers().get(layer)
            if src is None:
                return None
            cache[layer] = src
        return src

    def default(self) -> str | None:
        names = list(self.layers())
        for n in LAYER_ORDER:
            if n in names:
                return n
        return names[0] if names else None

    def index(self) -> dict:
        lays = self.layers()
        order = sorted(lays, key=lambda n: (LAYER_ORDER.index(n) if n in LAYER_ORDER else 99, n))
        out = []
        for n in order:
            meta = (self.source(n) or lays[n]).meta()
            if meta:
                out.append({"name": n, **meta})
        return {"layers": out, "default": out[0]["name"] if out else None}

    def get(self, layer: str | None, z: int, x: int, y: int) -> bytes | None:
        layer = layer or self.default()
        src = self.source(layer) if layer else None
        return src.get(z, x, y) if src else None


class VideoSource:
    """Reads the newest frame of each drone's shm ring and encodes a small JPEG (cached per frame seq)."""

    def __init__(self):
        self._readers: dict[int, Any] = {}
        self._cache: dict[int, tuple[int, float, bytes]] = {}
        self._lock = threading.Lock()

    def jpeg(self, sysid: int) -> tuple[int, float, bytes] | None:
        import cv2  # local import: only needed once a video tile asks

        from ...common import shmring
        with self._lock:
            rd = self._readers.get(sysid)
            if rd is None:
                try:
                    rd = shmring.RingReader(sysid)
                except (FileNotFoundError, ValueError):
                    return None
                self._readers[sysid] = rd
            got = rd.latest()
            if got is None:
                return None
            seq, t_cap, frame = got
            hit = self._cache.get(sysid)
            if hit and hit[0] == seq:
                return hit
            small = cv2.resize(frame, (VIDEO_W, VIDEO_H), interpolation=cv2.INTER_AREA)
            ok, buf = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
            if not ok:
                return None
            self._cache[sysid] = (seq, t_cap, buf.tobytes())
            return self._cache[sysid]

    def close(self) -> None:
        with self._lock:
            for rd in self._readers.values():
                try:
                    rd.close()
                except Exception:  # noqa: BLE001 - best effort on shutdown
                    pass
            self._readers.clear()


def make_handler(state: Callable[[], dict], command: Callable[[str, dict], dict], tiles: TileLibrary,
                 video: VideoSource | None) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        server_version = "Sanjaya/1"
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt: str, *a: Any) -> None:  # keep the log for errors only
            return

        def _send(self, code: int, body: bytes = b"", ctype: str = "application/octet-stream",
                  headers: dict[str, str] | None = None) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            if "Cache-Control" not in (headers or {}):
                self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; "
                             "connect-src 'self'; object-src 'none'; frame-ancestors 'none'")
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _json(self, code: int, obj: Any) -> None:
            self._send(code, json.dumps(obj, separators=(",", ":"), default=str).encode(), "application/json")

        def _local_host(self) -> bool:
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]").lower()
            return host in ("127.0.0.1", "localhost", "::1")

        def do_HEAD(self) -> None:
            self.do_GET()

        def do_GET(self) -> None:
            if not self._local_host():
                return self._send(403, b"local only", "text/plain")
            path = self.path.split("?", 1)[0]
            if path in ("/", "/index.html"):
                return self._file(STATIC_ROOTS["static"] / "index.html")
            if path == "/api/state":
                return self._json(200, state())
            if path == "/tiles/index.json":
                return self._json(200, tiles.index())
            m = _TILE_RE.match(path)
            layer = None
            if not m:
                m2 = _LAYER_TILE_RE.match(path)
                if m2:
                    layer, m = m2.group(1), m2
            if m:
                zxy = [int(g) for g in m.groups()[-3:]]
                data = tiles.get(layer, *zxy)
                if not data:  # empty answer: the UI shows the scaled parent tile / grid, no 404 console noise
                    return self._send(204, b"", "image/png", {"Cache-Control": "no-cache"})
                return self._send(200, data, tile_mime(data), {"Cache-Control": "max-age=86400"})
            m = _VIDEO_RE.match(path)
            if m:
                got = video.jpeg(int(m.group(1))) if video else None
                if got is None:
                    return self._send(204, b"", "image/jpeg")
                seq, t_cap, jpg = got
                return self._send(200, jpg, "image/jpeg",
                                  {"X-Frame-Seq": str(seq), "X-Frame-Age-Ms": f"{(time.time() - t_cap) * 1000:.0f}"})
            root, _, rest = path.lstrip("/").partition("/")
            if root in STATIC_ROOTS and rest:
                return self._file(STATIC_ROOTS[root] / rest, STATIC_ROOTS[root])
            self._send(404, b"not found", "text/plain")

        def _file(self, f: Path, root: Path | None = None) -> None:
            try:
                f = f.resolve()
                if root is not None and root.resolve() not in f.parents:
                    return self._send(404, b"not found", "text/plain")
                data = f.read_bytes()
            except OSError:
                return self._send(404, b"not found", "text/plain")
            ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype.endswith("javascript"):
                ctype += "; charset=utf-8"
            self._send(200, data, ctype)

        def do_POST(self) -> None:
            if not self._local_host() or self.headers.get("X-Sanjaya") != "1":
                return self._send(403, b"forbidden", "text/plain")
            if self.path != "/api/cmd":
                return self._send(404, b"not found", "text/plain")
            try:
                n = int(self.headers.get("Content-Length") or 0)
                if n <= 0 or n > MAX_BODY:
                    raise ValueError("bad body length")
                req = json.loads(self.rfile.read(n))
                cmd, args = req.get("cmd"), req.get("args") or {}
                if cmd not in C.COMMANDS or not isinstance(args, dict):
                    return self._json(400, {"ok": False, "detail": f"command must be one of {list(C.COMMANDS)}"})
            except (ValueError, AttributeError) as exc:
                return self._json(400, {"ok": False, "detail": f"bad request: {exc}"})
            self._json(200, command(cmd, args))

        def do_OPTIONS(self) -> None:
            self._send(403, b"forbidden", "text/plain")

    return Handler


class LocalHTTPServer(ThreadingHTTPServer):
    """ThreadingHTTPServer without HTTPServer.server_bind's socket.getfqdn(): that reverse-DNS lookup can stall
    for ~30 s on macOS before the server answers its first request."""
    daemon_threads = True

    def server_bind(self):
        socketserver.TCPServer.server_bind(self)
        host, port = self.server_address[:2]
        self.server_name, self.server_port = str(host), port


class WebServer:
    def __init__(self, port: int, state: Callable[[], dict], command: Callable[[str, dict], dict],
                 tiles: str | Path, video: bool = True, host: str = C.HOST):
        self.video = VideoSource() if video else None
        self.tiles = TileLibrary(tiles)
        handler = make_handler(state, command, self.tiles, self.video)
        self.httpd = LocalHTTPServer((host, port), handler)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, name="sanjaya-http", daemon=True)

    def start(self) -> None:
        self.thread.start()

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        if self.video:
            self.video.close()


def new_req_id() -> str:
    return "ui-" + uuid.uuid4().hex[:12]
