import numpy as np

from sanjeevani.common import shmring


def test_ring_roundtrip_and_flat_slot_layout():
    w = shmring.RingWriter(250)
    try:
        r = shmring.RingReader(250)
        assert r.latest() is None
        f = np.full((shmring.HEIGHT, shmring.WIDTH, 3), 7, np.uint8)
        slot, seq = w.write(f, t_capture=12.5)
        got = r.latest()
        assert got[0] == seq and got[1] == 12.5 and (got[2] == 7).all()
        # A reader that only knows (slot, width, height) from garuda.frame finds the pixels at slot*size.
        size = shmring.WIDTH * shmring.HEIGHT * 3
        assert bytes(w.shm.buf[slot * size:slot * size + 4]) == b"\x07" * 4
        r.close()
    finally:
        w.close()
