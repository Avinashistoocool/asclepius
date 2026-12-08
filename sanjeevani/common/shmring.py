"""Garuda's per-camera shared-memory frame ring (3 slots), read by Garuda's detector and both Sanjaya front ends.

Name: ``ring_name(sysid)``. Layout (little endian):

* header ``<4sHHIIIQ``: magic ``SJRV``, version, nslots, width, height, channels, write counter
* per slot meta ``<Qd``: frame seq, t_capture (GCS epoch seconds)
* slot pixels: ``height * width * channels`` bytes of BGR, one block per slot

The writer fills slot ``counter % nslots``, then its meta, then bumps the counter. Readers take slot
``(counter - 1) % nslots`` and re-check its seq after copying, so a torn frame is dropped, never shown.
"""
from __future__ import annotations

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
    return f"sanjeevani_{C.PORT_BASE}_cam{sysid}"


def _size(w: int, h: int, c: int, n: int) -> int:
    return _HDR.size + n * _META.size + n * w * h * c


class RingWriter:
    def __init__(self, sysid: int, width: int = WIDTH, height: int = HEIGHT, channels: int = CHANNELS,
                 nslots: int = NSLOTS):
        self.name = ring_name(sysid)
        self.w, self.h, self.c, self.n = width, height, channels, nslots
        size = _size(width, height, channels, nslots)
        try:
            self.shm = shared_memory.SharedMemory(self.name, create=True, size=size)
        except FileExistsError:  # left over by a crashed writer (POSIX); reuse it
            self.shm = shared_memory.SharedMemory(self.name)
        self.counter = 0
        _HDR.pack_into(self.shm.buf, 0, MAGIC, VERSION, nslots, width, height, channels, 0)
        self.seq = 0

    def write(self, frame: np.ndarray, t_capture: float | None = None) -> tuple[int, int]:
        """Store one BGR frame (already sized to the ring). Returns (slot, seq)."""
        if frame.shape != (self.h, self.w, self.c):
            raise ValueError(f"frame shape {frame.shape} != ring {(self.h, self.w, self.c)}")
        self.seq += 1
        slot = self.counter % self.n
        frame_bytes = self.w * self.h * self.c
        off = _HDR.size + self.n * _META.size + slot * frame_bytes
        _META.pack_into(self.shm.buf, _HDR.size + slot * _META.size, 0, 0.0)  # invalidate during write
        self.shm.buf[off:off + frame_bytes] = np.ascontiguousarray(frame, dtype=np.uint8).reshape(-1).data
        _META.pack_into(self.shm.buf, _HDR.size + slot * _META.size, self.seq,
                        time.time() if t_capture is None else t_capture)
        self.counter += 1
        struct.pack_into("<Q", self.shm.buf, _HDR.size - 8, self.counter)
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
        self.shm = shared_memory.SharedMemory(ring_name(sysid))
        magic, ver, self.n, self.w, self.h, self.c, _ = _HDR.unpack_from(self.shm.buf, 0)
        if magic != MAGIC or ver != VERSION:
            self.shm.close()
            raise ValueError("not a SANJEEVANI frame ring")

    def latest(self) -> tuple[int, float, np.ndarray] | None:
        counter = struct.unpack_from("<Q", self.shm.buf, _HDR.size - 8)[0]
        if counter == 0:
            return None
        slot = (counter - 1) % self.n
        seq, t_cap = _META.unpack_from(self.shm.buf, _HDR.size + slot * _META.size)
        if seq == 0:
            return None
        nbytes = self.w * self.h * self.c
        off = _HDR.size + self.n * _META.size + slot * nbytes
        frame = np.frombuffer(self.shm.buf, np.uint8, nbytes, off).reshape(self.h, self.w, self.c).copy()
        if _META.unpack_from(self.shm.buf, _HDR.size + slot * _META.size)[0] != seq:
            return None  # overwritten while copying
        return seq, t_cap, frame

    def close(self) -> None:
        self.shm.close()
