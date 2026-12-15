"""ZeroMQ bus helpers: msgpack PUB/SUB through Vishnu's XPUB/XSUB proxy, plus the worker base class.

Every endpoint is ``tcp://127.0.0.1`` (see contract.py). Nothing here binds to another interface.
"""
from __future__ import annotations

import os
import signal
import sys
import threading
import time
from typing import Any, Callable, Iterable

import msgpack
import zmq

from . import contract as C
from . import proc
from .config import ConfigError

HB_PERIOD_S = 0.2


def _loopback(endpoint: str) -> str:
    if not endpoint.startswith(f"tcp://{C.HOST}:"):
        raise C.ContractError(f"endpoint {endpoint!r} is not on {C.HOST}")
    return endpoint


def pack(msg: dict) -> bytes:
    return msgpack.packb(msg, use_bin_type=True)


def unpack(raw: bytes) -> dict:
    return msgpack.unpackb(raw, raw=False)


class Publisher:
    def __init__(self, ctx: zmq.Context, src: str, endpoint: str = C.PUB_ENDPOINT):
        self.src = src
        self.sock = ctx.socket(zmq.PUB)
        self.sock.setsockopt(zmq.LINGER, 0)
        self.sock.setsockopt(zmq.SNDHWM, 10000)
        self.sock.connect(_loopback(endpoint))
        self._lock = threading.Lock()

    def send(self, topic: str, **body: Any) -> dict:
        msg = C.make(topic, self.src, **body)
        with self._lock:
            self.sock.send_multipart([topic.encode(), pack(msg)])
        return msg

    def close(self) -> None:
        self.sock.close(0)


class Subscriber:
    def __init__(self, ctx: zmq.Context, topics: Iterable[str], endpoint: str = C.SUB_ENDPOINT):
        self.sock = ctx.socket(zmq.SUB)
        self.sock.setsockopt(zmq.LINGER, 0)
        self.sock.connect(_loopback(endpoint))
        for t in topics:
            self.sock.setsockopt(zmq.SUBSCRIBE, t.encode())

    def recv(self, timeout_ms: int = 100) -> dict | None:
        if not self.sock.poll(timeout_ms):
            return None
        _topic, raw = self.sock.recv_multipart()
        return unpack(raw)

    def close(self) -> None:
        self.sock.close(0)


class PortInUse(RuntimeError):
    """A loopback port the stack must bind is already taken (usually by a stack left from an earlier run)."""


def bind_proxy(ctx: zmq.Context, xsub_ep: str = C.PUB_ENDPOINT,
               xpub_ep: str = C.SUB_ENDPOINT) -> tuple[zmq.Socket, zmq.Socket]:
    """Bind both proxy sockets now (in the caller's thread) so a busy port fails loudly, not in a thread."""
    xsub = ctx.socket(zmq.XSUB)
    xpub = ctx.socket(zmq.XPUB)
    for s in (xsub, xpub):
        s.setsockopt(zmq.LINGER, 0)
    try:
        for s, ep in ((xsub, xsub_ep), (xpub, xpub_ep)):
            try:
                s.bind(_loopback(ep))
            except zmq.ZMQError as exc:
                if exc.errno == zmq.EADDRINUSE:
                    raise PortInUse(ep) from exc
                raise
    except BaseException:
        xsub.close(0)
        xpub.close(0)
        raise
    return xsub, xpub


def pump_proxy(xsub: zmq.Socket, xpub: zmq.Socket, stop: threading.Event) -> None:
    """Forward between the bound proxy sockets until ``stop`` is set; closes them on exit."""
    poller = zmq.Poller()
    poller.register(xsub, zmq.POLLIN)
    poller.register(xpub, zmq.POLLIN)
    try:
        while not stop.is_set():
            for sock, _ in poller.poll(100):
                if sock is xsub:
                    xpub.send_multipart(xsub.recv_multipart())
                else:
                    xsub.send_multipart(xpub.recv_multipart())
    finally:
        xsub.close(0)
        xpub.close(0)


def run_proxy(ctx: zmq.Context, stop: threading.Event,
              xsub_ep: str = C.PUB_ENDPOINT, xpub_ep: str = C.SUB_ENDPOINT) -> None:
    """XSUB(bind pub side) <-> XPUB(bind sub side). Runs until ``stop`` is set."""
    pump_proxy(*bind_proxy(ctx, xsub_ep, xpub_ep), stop)


def request(ctx: zmq.Context, endpoint: str, payload: dict, timeout_ms: int = 1000) -> dict | None:
    """One REQ round trip; returns None on timeout."""
    sock = ctx.socket(zmq.REQ)
    sock.setsockopt(zmq.LINGER, 0)
    sock.connect(_loopback(endpoint))
    try:
        sock.send(pack(payload))
        if not sock.poll(timeout_ms):
            return None
        return unpack(sock.recv())
    finally:
        sock.close(0)


class Router:
    """ROUTER server for request/reply endpoints (commands, mav.cmd)."""

    def __init__(self, ctx: zmq.Context, endpoint: str):
        self.sock = ctx.socket(zmq.ROUTER)
        self.sock.setsockopt(zmq.LINGER, 0)
        self.sock.bind(_loopback(endpoint))

    def poll(self, handler: Callable[[dict], dict], timeout_ms: int = 0) -> bool:
        if not self.sock.poll(timeout_ms):
            return False
        frames = self.sock.recv_multipart()
        ident, body = frames[0], frames[-1]
        try:
            resp = handler(unpack(body))
        except C.ContractError as exc:
            resp = C.reply("", False, str(exc))
        self.sock.send_multipart([ident, b"", pack(resp)])
        return True

    def close(self) -> None:
        self.sock.close(0)


class Worker:
    """Base for every SANJEEVANI process: owns the context, a publisher and the heartbeat.

    Subclasses set ``name`` and ``topics`` and override :meth:`on_message` / :meth:`tick`.
    """

    name = "worker"
    topics: tuple[str, ...] = ()
    tick_hz = 10.0

    def __init__(self, **opts: Any):
        self.opts = opts
        self.ctx = zmq.Context.instance()
        self.pub = Publisher(self.ctx, self.name)
        self.sub = Subscriber(self.ctx, self.topics) if self.topics else None
        self.stop = threading.Event()
        self._last_hb = 0.0

    def setup(self) -> None: ...

    def on_message(self, msg: dict) -> None: ...

    def tick(self) -> None: ...

    def teardown(self) -> None: ...

    def heartbeat(self) -> None:
        now = time.monotonic()
        if now - self._last_hb >= HB_PERIOD_S:
            self._last_hb = now
            self.pub.send(C.SYS_HB, proc=self.name, pid=os.getpid())

    def run(self) -> None:
        for sig in ("SIGTERM", "SIGBREAK", "SIGHUP"):  # SIGBREAK: Vishnu's CTRL_BREAK_EVENT on Windows
            try:
                signal.signal(getattr(signal, sig), lambda *_: self.stop.set())
            except (AttributeError, ValueError):
                pass  # not on this OS, or not on the main thread (tests)
        try:
            self.setup()
        except ConfigError as exc:
            print(f"CONFIG ERROR: {exc}", file=sys.stderr, flush=True)
            self.pub.close()
            if self.sub:
                self.sub.close()
            raise SystemExit(C.EXIT_CONFIG) from None   # Vishnu stops the stack: a restart would only fail again
        period = 1.0 / self.tick_hz
        next_tick = time.monotonic()
        next_orphan_check = 0.0
        try:
            while not self.stop.is_set():
                wait = max(0.0, next_tick - time.monotonic())
                if self.sub:
                    msg = self.sub.recv(int(wait * 1000))
                    while msg is not None:
                        self.on_message(msg)
                        msg = self.sub.recv(0)
                else:
                    self.stop.wait(wait)
                if time.monotonic() >= next_tick:
                    next_tick += period
                    if next_tick < time.monotonic():
                        next_tick = time.monotonic() + period
                    self.tick()
                self.heartbeat()
                if time.monotonic() >= next_orphan_check:
                    next_orphan_check = time.monotonic() + 1.0
                    if proc.parent_gone():  # macOS / Linux: Vishnu died without stopping us
                        self.stop.set()
        finally:
            self.teardown()
            self.pub.close()
            if self.sub:
                self.sub.close()
