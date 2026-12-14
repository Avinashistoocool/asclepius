"""Offline guard: every SANJEEVANI process refuses network connections that leave this laptop.

Installed by :func:`sanjeevani.common.cli.parse` at process start, so a library that tries to phone home
(update checks, model downloads, map tiles) fails loudly instead of silently needing the internet.
Only loopback addresses are allowed; name lookups other than ``localhost`` are refused too.
ZeroMQ sockets are native and are kept on 127.0.0.1 by ``bus._loopback``.
"""
from __future__ import annotations

import ipaddress
import os
import socket

_installed = False
_orig: dict[str, object] = {}


class NetworkGuardError(ConnectionRefusedError):
    """Raised when code tries to reach a host other than this laptop."""


def is_local(host: object) -> bool:
    if not isinstance(host, str):
        return True  # AF_UNIX path or similar
    if host.lower() in ("localhost", "localhost."):
        return True
    try:
        return ipaddress.ip_address(host.split("%")[0]).is_loopback
    except ValueError:
        return False


def _check(address: object) -> None:
    host = address[0] if isinstance(address, tuple) and address else address
    if not is_local(host):
        raise NetworkGuardError(f"SANJEEVANI is offline-only: blocked network access to {host!r}")


def install() -> None:
    """Patch socket so non-loopback connects, sends and DNS lookups raise NetworkGuardError. Idempotent."""
    global _installed
    if _installed:
        return
    _installed = True
    for key in ("YOLO_OFFLINE", "HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE"):
        os.environ.setdefault(key, "1")
    os.environ.setdefault("YOLO_SETTINGS_SYNC", "False")
    sock = socket.socket
    _orig.update(connect=sock.connect, connect_ex=sock.connect_ex, sendto=sock.sendto,
                 getaddrinfo=socket.getaddrinfo, create_connection=socket.create_connection)

    def connect(self, address):
        _check(address)
        return _orig["connect"](self, address)

    def connect_ex(self, address):
        _check(address)
        return _orig["connect_ex"](self, address)

    def sendto(self, data, *rest):
        _check(rest[-1])
        return _orig["sendto"](self, data, *rest)

    def getaddrinfo(host, *a, **kw):
        if host is not None:
            _check((host.decode() if isinstance(host, bytes) else host,))
        return _orig["getaddrinfo"](host, *a, **kw)

    def create_connection(address, *a, **kw):
        _check(address)
        return _orig["create_connection"](address, *a, **kw)

    sock.connect, sock.connect_ex, sock.sendto = connect, connect_ex, sendto
    socket.getaddrinfo, socket.create_connection = getaddrinfo, create_connection


def uninstall() -> None:
    """Undo :func:`install` (tests only)."""
    global _installed
    if not _installed:
        return
    sock = socket.socket
    sock.connect, sock.connect_ex, sock.sendto = _orig["connect"], _orig["connect_ex"], _orig["sendto"]
    socket.getaddrinfo, socket.create_connection = _orig["getaddrinfo"], _orig["create_connection"]
    _installed = False
