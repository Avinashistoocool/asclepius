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
    assert req(srv, "GET", "/tiles/17/1/2.png")[0] == 404
    (tiles / "17" / "1").mkdir(parents=True)
    (tiles / "17" / "1" / "2.png").write_bytes(b"\x89PNGfake")
    st, body, _ = req(srv, "GET", "/tiles/17/1/2.png")
    assert st == 200 and body == b"\x89PNGfake"
    assert req(srv, "GET", "/video/1.jpg")[0] == 204
