"""Sanjaya web server: local-only, command allowlist, static files, offline tiles."""
import http.client
import json

import pytest

from sanjeevani.common import contract as C
from sanjeevani.sanjaya.web.server import WebServer


@pytest.fixture
def web(tmp_path):
    sent = []
    tiles = tmp_path / "tiles"
    srv = WebServer(0, lambda: {"phase": "SETUP"}, lambda c, a: sent.append((c, a)) or {"ok": True},
                    tiles, video=False)
    srv.start()
    yield srv, sent, tiles
    srv.close()


def req(srv, method, path, body=None, headers=None):
    conn = http.client.HTTPConnection(C.HOST, srv.port, timeout=3)
    conn.request(method, path, body=body, headers=headers or {})
    r = conn.getresponse()
    data = r.read()
    conn.close()
    return r.status, data, r


def post(srv, obj, hdr=True):
    h = {"Content-Type": "application/json"}
    if hdr:
        h["X-Sanjaya"] = "1"
    return req(srv, "POST", "/api/cmd", json.dumps(obj), h)


def test_index_state_and_vendor(web):
    srv, _, _ = web
    st, body, r = req(srv, "GET", "/")
    assert st == 200 and b"<html" in body.lower()
    assert "default-src 'self'" in r.getheader("Content-Security-Policy")
    assert json.loads(req(srv, "GET", "/api/state")[1]) == {"phase": "SETUP"}
    assert req(srv, "GET", "/vendor/leaflet/leaflet.js")[0] == 200
    assert req(srv, "GET", "/static/sanjaya.js")[0] == 200


def test_path_traversal_and_foreign_host(web):
    srv, _, _ = web
    assert req(srv, "GET", "/static/../server.py")[0] == 404
    assert req(srv, "GET", "/static/%2e%2e/server.py")[0] == 404
    assert req(srv, "GET", "/", headers={"Host": "evil.example"})[0] == 403


def test_commands_allowlisted(web):
    srv, sent, _ = web
    assert post(srv, {"cmd": "START"}, hdr=False)[0] == 403
    assert post(srv, {"cmd": "ARM"})[0] == 400
    assert post(srv, {"cmd": "START", "args": ["x"]})[0] == 400
    st, body, _ = post(srv, {"cmd": "RECALL"})
    assert st == 200 and json.loads(body)["ok"]
    assert sent == [("RECALL", {})]
    assert req(srv, "OPTIONS", "/api/cmd")[0] == 403


def test_offline_tiles_and_video(web):
    srv, _, tiles = web
    assert req(srv, "GET", "/tiles/17/1/2.png")[0] == 204  # missing tile: empty, no console 404 spam
    (tiles / "17" / "1").mkdir(parents=True)
    (tiles / "17" / "1" / "2.png").write_bytes(b"\x89PNGfake")
    st, body, _ = req(srv, "GET", "/tiles/17/1/2.png")
    assert st == 200 and body == b"\x89PNGfake"
    assert req(srv, "GET", "/tiles/satellite/17/1/2")[1] == b"\x89PNGfake"  # bare XYZ root = satellite
    assert req(srv, "GET", "/video/1.jpg")[0] == 204


def test_mbtiles_layers_index_and_mime(tmp_path):
    import sqlite3
    root = tmp_path / "tiles"
    root.mkdir()
    jpg = b"\xff\xd8\xff\xe0fakejpeg"
    db = sqlite3.connect(root / "satellite.mbtiles")
    db.execute("CREATE TABLE metadata (name TEXT, value TEXT)")
    db.execute("CREATE TABLE tiles (zoom_level INT, tile_column INT, tile_row INT, tile_data BLOB)")
    db.executemany("INSERT INTO metadata VALUES (?, ?)",
                   [("format", "jpg"), ("minzoom", "14"), ("maxzoom", "19"), ("bounds", "77.1,28.5,77.2,28.6")])
    db.execute("INSERT INTO tiles VALUES (17, 5, ?, ?)", ((1 << 17) - 1 - 9, jpg))  # TMS row flip
    db.commit()
    db.close()
    srv = WebServer(0, lambda: {}, lambda c, a: {"ok": True}, root, video=False)
    srv.start()
    try:
        idx = json.loads(req(srv, "GET", "/tiles/index.json")[1])
        assert idx["default"] == "satellite"
        lay = idx["layers"][0]
        assert lay["name"] == "satellite" and lay["minzoom"] == lay["maxzoom"] == 17  # real cached range
        assert lay["bounds"] == [77.1, 28.5, 77.2, 28.6] and lay["format"] == "jpg"
        st, body, r = req(srv, "GET", "/tiles/satellite/17/5/9")
        assert st == 200 and body == jpg and r.getheader("Content-Type") == "image/jpeg"
        assert req(srv, "GET", "/tiles/17/5/9.png")[1] == jpg  # legacy route -> default layer
        assert req(srv, "GET", "/tiles/satellite/17/5/10")[0] == 204
        assert req(srv, "GET", "/tiles/streets/17/5/9")[0] == 204
    finally:
        srv.close()
