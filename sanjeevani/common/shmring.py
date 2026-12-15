"""Garuda's per-camera shared-memory frame ring (3 slots), read by Garuda's detector and both Sanjaya front ends.

Name: ``ring_name(sysid)``. Layout (little endian):

* slot pixels first: slot ``i`` is ``height * width * 3`` bytes of BGR at offset ``i * height * width * 3``
  (so a reader that only knows ``slot``, ``width`` and ``height`` from ``garuda.frame`` can copy it)
* then per slot meta ``<Qd``: frame seq, t_capture (GCS epoch seconds)
* then the header ``<4sHHIIIQ``: magic ``SJRV``, version, nslots, width, height, channels, write counter

The writer fills slot ``counter % nslots``, then its meta, then bumps the counter. Readers take slot
``(counter - 1) % nslots`` and re-check its seq after copying, so a torn frame is dropped, never shown.
"""
from __future__ import annotations

import os
import struct
import time
from multiprocessing import shared_memory

import numpy as np

from . import contract as C

MAGIC = b"SJRV"
VERSION = 1
NSLOTS = 3
WIDTH, HEIGHT, CHANNELS = 1280, 720, 3
_HDR = struct.Struct("<4sHHIIIQ")
_META = struct.Struct("<Qd")


def ring_name(sysid: int) -> str:
    # Short: macOS caps POSIX shared memory names at 31 characters (PSHMNAMLEN), "/" included.
    return f"sjv{C.PORT_BASE}c{sysid}"


def _attach(name: str) -> shared_memory.SharedMemory:
    """Attach to an existing segment without letting this process's resource tracker unlink it at exit.

    On macOS / Linux before Python 3.13, every SharedMemory (attachers too) is registered with the resource
    tracker, which unlinks it when the attaching process exits, pulling the ring from under Garuda.
    """
    try:
        return shared_memory.SharedMemory(name, track=False)  # Python 3.13+
    except TypeError:
        shm = shared_memory.SharedMemory(name)
        if os.name != "nt":
            try:
                from multiprocessing import resource_tracker
                resource_tracker.unregister(shm._name, "shared_memory")  # noqa: SLF001
            except Exception:  # noqa: BLE001
                pass
        return shm


def _size(w: int, h: int, c: int, n: int) -> int:
    return n * w * h * c + n * _META.size + _HDR.size


def _meta_off(w: int, h: int, c: int, n: int, slot: int) -> int:
    return n * w * h * c + slot * _META.size


def _hdr_off(w: int, h: int, c: int, n: int) -> int:
    return n * w * h * c + n * _META.size


class RingWriter:
    def __init__(self, sysid: int, width: int = WIDTH, height: int = HEIGHT, channels: int = CHANNELS,
                 nslots: int = NSLOTS):
        self.name = ring_name(sysid)
        self.w, self.h, self.c, self.n = width, height, channels, nslots
        size = _size(width, height, channels, nslots)
        try:
            self.shm = shared_memory.SharedMemory(self.name, create=True, size=size)
        except FileExistsError:  # left over by a crashed writer (POSIX); reuse it (close() unlinks it)
            self.shm = shared_memory.SharedMemory(self.name)  # tracked: this process owns it now
            if self.shm.size < size:
                self.shm.close()
                self.shm.unlink()
                self.shm = shared_memory.SharedMemory(self.name, create=True, size=size)
        self.counter = 0
        self._hdr = _hdr_off(width, height, channels, nslots)
        _HDR.pack_into(self.shm.buf, self._hdr, MAGIC, VERSION, nslots, width, height, channels, 0)
        self.seq = 0

    def write(self, frame: np.ndarray, t_capture: float | None = None) -> tuple[int, int]:
        """Store one BGR frame (already sized to the ring). Returns (slot, seq)."""
        if frame.shape != (self.h, self.w, self.c):
            raise ValueError(f"frame shape {frame.shape} != ring {(self.h, self.w, self.c)}")
        self.seq += 1
        slot = self.counter % self.n
        frame_bytes = self.w * self.h * self.c
        off = slot * frame_bytes
        moff = _meta_off(self.w, self.h, self.c, self.n, slot)
        _META.pack_into(self.shm.buf, moff, 0, 0.0)  # invalidate during write
        self.shm.buf[off:off + frame_bytes] = np.ascontiguousarray(frame, dtype=np.uint8).reshape(-1).data
        _META.pack_into(self.shm.buf, moff, self.seq, time.time() if t_capture is None else t_capture)
        self.counter += 1
        struct.pack_into("<Q", self.shm.buf, self._hdr + _HDR.size - 8, self.counter)
        return slot, self.seq

    def close(self) -> None:
        self.shm.close()
        try:
            self.shm.unlink()
        except FileNotFoundError:
            pass


class RingReader:
    """Attach to a camera ring; ``latest()`` returns (seq, t_capture, frame copy) or None."""

    def __init__(self, sysid: int):
        self.shm = _attach(ring_name(sysid))
        # The header sits at the end; for the default geometry its offset is fixed.
        self._hdr = _hdr_off(WIDTH, HEIGHT, CHANNELS, NSLOTS)
        if self._hdr + _HDR.size > self.shm.size:
            self.shm.close()
            raise ValueError("not a SANJEEVANI frame ring")
        magic, ver, self.n, self.w, self.h, self.c, _ = _HDR.unpack_from(self.shm.buf, self._hdr)
        if magic != MAGIC or ver != VERSION:
            self.shm.close()
            raise ValueError("not a SANJEEVANI frame ring")

    def latest(self) -> tuple[int, float, np.ndarray] | None:
        counter = struct.unpack_from("<Q", self.shm.buf, self._hdr + _HDR.size - 8)[0]
        if counter == 0:
            return None
        slot = (counter - 1) % self.n
        moff = _meta_off(self.w, self.h, self.c, self.n, slot)
        seq, t_cap = _META.unpack_from(self.shm.buf, moff)
        if seq == 0:
            return None
        nbytes = self.w * self.h * self.c
        frame = np.frombuffer(self.shm.buf, np.uint8, nbytes, slot * nbytes).reshape(self.h, self.w, self.c).copy()
        if _META.unpack_from(self.shm.buf, moff)[0] != seq:
            return None  # overwritten while copying
        return seq, t_cap, frame

    def close(self) -> None:
        self.shm.close()
