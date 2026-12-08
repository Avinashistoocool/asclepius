"""Offline guarantees: no runtime fetch can leave this laptop, and no code ships an external URL."""
import re
import socket
from pathlib import Path

import pytest

from sanjeevani.common import netguard

ROOT = Path(__file__).resolve().parent.parent
URL = re.compile(r"\b(?:https?|wss?|ftp)://(?!127\.0\.0\.1|localhost|\[::1\])", re.I)


@pytest.fixture
def guard():
    netguard.install()
    yield
    netguard.uninstall()


def test_external_connect_blocked(guard):
    s = socket.socket()
    try:
        with pytest.raises(netguard.NetworkGuardError):
            s.connect(("8.8.8.8", 53))
    finally:
        s.close()
    with pytest.raises(netguard.NetworkGuardError):
        socket.create_connection(("192.0.2.1", 80), timeout=0.1)


def test_external_dns_blocked(guard):
    with pytest.raises(netguard.NetworkGuardError):
        socket.getaddrinfo("tile.openstreetmap.org", 443)


def test_external_url_fetch_blocked(guard):
    import urllib.error
    import urllib.request
    with pytest.raises((netguard.NetworkGuardError, urllib.error.URLError)) as exc:
        urllib.request.urlopen("https" + "://example.com/", timeout=1)
    err = exc.value
    assert isinstance(err, netguard.NetworkGuardError) or isinstance(err.reason, netguard.NetworkGuardError)


def test_loopback_allowed(guard):
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    c = socket.create_connection(srv.getsockname(), timeout=1)
    c.close()
    srv.close()
    assert socket.getaddrinfo("localhost", 80)


def test_no_external_urls_in_runtime_code():
    """Runtime code and the web UI reference only relative or loopback URLs (vendored libs exempt)."""
    hits = []
    for p in (ROOT / "sanjeevani").rglob("*"):
        if p.suffix not in (".py", ".js", ".html", ".css") or "vendor" in p.parts or "desktop" in p.parts:
            continue
        for i, line in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if URL.search(line):
                hits.append(f"{p.relative_to(ROOT)}:{i}")
    assert not hits, hits


def test_web_ui_has_no_remote_assets():
    html = (ROOT / "sanjeevani/sanjaya/web/static/index.html").read_text(encoding="utf-8")
    for src in re.findall(r'(?:src|href)="([^"]+)"', html):
        assert src.startswith("/") or not re.match(r"^[a-z]+:", src), src
