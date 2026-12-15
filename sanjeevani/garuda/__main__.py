"""Garuda process: per-drone capture, detection and geotag (SANJEEVANI.md §2, 02-frame-to-drop, 09).

* One grab thread per camera drone keeps only the latest frame, writes it to that drone's shared-memory
  ring (``common.shmring``, read by both Sanjaya front ends) and publishes ``garuda.frame``.
* One detector thread walks the cameras round-robin on the latest frame only, runs the detector
  (YOLO at 1280 px on the real path; a colour detector on the simulated frames), ray-casts each box to
  the ground at the pose Kala gives for ``t_frame = t_capture - delay`` and publishes ``garuda.det``.
* ``garuda.video`` (1 Hz per drone) carries ok / fps / last-frame age for NO VIDEO tiles and Brahma.

Pose sync uses Kala's buffer and delay (``kala.sync`` in-process, ``kala.delay`` from the Kala process),
so geotags never wait on a bus round trip.
"""
from __future__ import annotations

import logging
import random
import threading
import time
from collections import deque
from pathlib import Path

from ..common import bus, cli, serialports
from ..common import contract as C
from ..common.config import load_fleet
from ..common.shmring import RingWriter
from ..kala.sync import MAX_GAP_MS, PoseBuffer
from . import camera

log = logging.getLogger("garuda")
SIM_FPS = 10.0
DET_HZ_PER_CAM = 4.0
RETAG_BELOW_M = 12.0
MIN_DET_ALT_M = 2.0
DEFAULT_DELAY_MS = 150.0
WEIGHTS = Path(__file__).resolve().parents[2] / "weights" / "yolov8s-worldv2.pt"


class Camera:
    def __init__(self, drone, sim: bool):
        self.sysid = drone.sysid
        self.name = drone.name
        self.video = drone.video
        self.sim = sim
        self.ring: RingWriter | None = None
        self.lock = threading.Lock()
        self.latest = None            # (seq, t_capture, frame)
        self.det_seq = 0              # last seq the detector looked at
        self.stamps: deque[float] = deque(maxlen=30)
        self.last_t: float | None = None


class Garuda(bus.Worker):
    name = "garuda"
    topics = (C.MAV_RX, C.KALA_DELAY, C.STATE_MISSION)
    tick_hz = 10.0

    def setup(self) -> None:
        args = self.opts["args"]
        self.fleet = load_fleet(args.fleet)
        self.sim = bool(args.sim)
        self.poses = {d.sysid: PoseBuffer() for d in self.fleet.drones}
        self.delay_ms = {d.sysid: float(d.video.delay_ms or DEFAULT_DELAY_MS) for d in self.fleet.drones}
        self.boundary: list | None = None
        self.survivors: list[tuple[float, float]] = []
        self.cams = [Camera(d, self.sim) for d in self.fleet.drones if d.video.type != "none"]
        self.no_video = [d.sysid for d in self.fleet.drones if d.video.type == "none"]
        self.rng = random.Random(7)
        self.model = None
        self.threads = []
        for cam in self.cams:
            target = self._sim_grab if self.sim else self._real_grab
            self.threads.append(threading.Thread(target=target, args=(cam,), name=f"grab-{cam.name}", daemon=True))
        self.threads.append(threading.Thread(target=self._detect_loop, name="detect", daemon=True))
        for t in self.threads:
            t.start()
        self._t_video = 0.0
        log.info("garuda up (%s): %d cameras, %d without video", "sim" if self.sim else "capture",
                 len(self.cams), len(self.no_video))

    # ------------------------------------------------------------------ bus input
    def on_message(self, msg: dict) -> None:
        topic = msg["topic"]
        if topic.startswith(C.MAV_RX):
            buf = self.poses.get(msg["sysid"])
            if buf is not None:
                buf.feed(msg["msg"], msg["data"], msg["t"])
        elif topic == C.KALA_DELAY:
            self.delay_ms[msg["sysid"]] = float(msg["delay_ms"])
        elif topic == C.STATE_MISSION:
            b = msg.get("boundary")
            if b and b != self.boundary:
                self.boundary = b
                if self.sim:
                    from .sim import hidden_survivors
                    self.survivors = hidden_survivors(b)
                    log.info("sim field: %d hidden survivors", len(self.survivors))

    # ------------------------------------------------------------------ grab threads
    def _store(self, cam: Camera, frame, t_capture: float) -> None:
        if cam.ring is None:
            cam.ring = RingWriter(cam.sysid)
        slot, seq = cam.ring.write(frame, t_capture)
        with cam.lock:
            cam.latest = (seq, t_capture, frame)
            cam.stamps.append(time.monotonic())
            cam.last_t = time.time()
        self.pub.send(C.GARUDA_FRAME, sysid=cam.sysid, cam=cam.name, slot=slot, seq=seq, t_capture=t_capture,
                      shm=cam.ring.name, width=cam.ring.w, height=cam.ring.h)

    def _sim_grab(self, cam: Camera) -> None:
        from .sim import SIM_DELAY_S, render
        period = 1.0 / SIM_FPS
        nxt = time.monotonic()
        while not self.stop.is_set():
            t_cap = time.time()
            s = self.poses[cam.sysid].at(t_cap - SIM_DELAY_S)
            pose = None
            if s is not None and s[1] < MAX_GAP_MS:
                p = s[0]
                pose = camera.Pose(p.lat, p.lon, p.alt_rel_m, p.roll, p.pitch, p.yaw)
            try:
                self._store(cam, render(pose, cam.name, t_cap, self.boundary, self.survivors), t_cap)
            except Exception:  # never let one camera kill the process
                log.exception("sim render %s", cam.name)
            nxt += period
            self.stop.wait(max(0.0, nxt - time.monotonic()))
            if nxt < time.monotonic():
                nxt = time.monotonic()

    def _real_grab(self, cam: Camera) -> None:
        import os
        os.environ.setdefault("OPENCV_AVFOUNDATION_SKIP_AUTH", "1")  # macOS: no camera-permission prompt per retry
        import cv2
        src = serialports.per_os(cam.video.capture)
        if src is None:
            log.warning("%s: video.capture has no entry for %s; no video", cam.name, serialports.os_key())
            return
        backend = {"windows": cv2.CAP_DSHOW, "darwin": cv2.CAP_AVFOUNDATION}.get(serialports.os_key(), cv2.CAP_ANY)
        warned = False
        while not self.stop.is_set():
            dev = int(src) if isinstance(src, int) or str(src).isdigit() else str(src)
            cap = cv2.VideoCapture(dev, backend) if isinstance(dev, int) else cv2.VideoCapture(dev)
            if not cap.isOpened():
                if not warned:  # a missing capture card is normal on a bench: say it once, keep retrying
                    log.warning("%s: no signal, capture %r not found (plug in the capture card); "
                                "retrying every 2 s", cam.name, src)
                    warned = True
                self.stop.wait(2.0)
                continue
            if warned:
                log.info("%s: capture %r found", cam.name, src)
                warned = False
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, camera.WIDTH)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, camera.HEIGHT)
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            while not self.stop.is_set():
                ok, frame = cap.read()
                t_cap = time.time()
                if not ok:
                    break
                if frame.shape[:2] != (camera.HEIGHT, camera.WIDTH):
                    frame = cv2.resize(frame, (camera.WIDTH, camera.HEIGHT))
                self._store(cam, frame, t_cap)
            cap.release()

    # ------------------------------------------------------------------ detector
    def _detector(self):
        if self.sim:
            from .sim import detect_red
            return detect_red
        from ultralytics import YOLO  # local weights only (offline); imported lazily
        model = YOLO(str(WEIGHTS))
        if hasattr(model, "set_classes"):
            model.set_classes(["person"])

        def yolo(frame):
            out = []
            for r in model.predict(frame, imgsz=1280, conf=0.25, verbose=False):
                for box, conf in zip(r.boxes.xyxy.tolist(), r.boxes.conf.tolist()):
                    out.append(([float(v) for v in box], round(float(conf), 3)))
            return out
        return yolo

    def _detect_loop(self) -> None:
        try:
            detect = self._detector()
        except Exception:
            log.exception("detector unavailable; frames still flow, no detections")
            return
        period = 1.0 / (DET_HZ_PER_CAM * max(len(self.cams), 1))
        i = 0
        while not self.stop.is_set():
            if not self.cams:
                self.stop.wait(1.0)
                continue
            cam = self.cams[i % len(self.cams)]
            i += 1
            with cam.lock:
                latest = cam.latest
            if latest is None or latest[0] == cam.det_seq:
                self.stop.wait(period)
                continue
            cam.det_seq = latest[0]
            try:
                self._detect_one(cam, latest, detect)
            except Exception:
                log.exception("detect %s", cam.name)
            self.stop.wait(period)

    def _detect_one(self, cam: Camera, latest, detect) -> None:
        seq, t_cap, frame = latest
        t_frame = t_cap - self.delay_ms[cam.sysid] / 1000.0
        s = self.poses[cam.sysid].at(t_frame)
        if s is None:
            return
        p, gap = s
        if p.alt_rel_m < MIN_DET_ALT_M:
            return
        pose = camera.Pose(p.lat, p.lon, p.alt_rel_m, p.roll, p.pitch, p.yaw)
        pose_src = "MAVLINK"   # OSD OCR backup: Kala (09b), not implemented yet
        purpose = "NADIR_RETAG" if p.alt_rel_m < RETAG_BELOW_M else "SEARCH"
        sigma = camera.sigma_m(p.alt_rel_m, pose_src, gap)
        for bbox, conf in detect(frame):
            u, v = (bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2
            lat, lon = camera.pixel_to_ground(pose, u, v)
            if self.sim:  # residual geotag error (timing jitter, attitude noise)
                lat, lon = _jitter(lat, lon, 0.4 * sigma, self.rng)
            self.pub.send(C.GARUDA_DET, sysid=cam.sysid, cam_seq=seq, t_capture=t_cap, t_frame=t_frame,
                          bbox=bbox, conf=conf, cls="person", pose_src=pose_src, lat=lat, lon=lon,
                          sigma_m=sigma, purpose=purpose)

    # ------------------------------------------------------------------ health
    def tick(self) -> None:
        now = time.monotonic()
        if now - self._t_video < 1.0:
            return
        self._t_video = now
        wall = time.time()
        for cam in self.cams:
            with cam.lock:
                st = list(cam.stamps)
                last = cam.last_t
            recent = [x for x in st if now - x <= 2.0]
            fps = round((len(recent) - 1) / (recent[-1] - recent[0]), 1) if len(recent) > 1 and recent[-1] > recent[0] else 0.0
            age = None if last is None else round(wall - last, 3)
            self.pub.send(C.GARUDA_VIDEO, sysid=cam.sysid, ok=age is not None and age < 1.0, fps=fps,
                          last_frame_age_s=age)
        for sysid in self.no_video:
            self.pub.send(C.GARUDA_VIDEO, sysid=sysid, ok=False, fps=0.0, last_frame_age_s=None)

    def teardown(self) -> None:
        self.stop.set()
        for t in self.threads:
            t.join(timeout=2.0)
        for cam in self.cams:
            if cam.ring is not None:
                cam.ring.close()


def _jitter(lat: float, lon: float, s: float, rng: random.Random) -> tuple[float, float]:
    from ..common import geo
    return geo.from_en(rng.gauss(0, s), rng.gauss(0, s), lat, lon)


def main(argv: list[str] | None = None) -> None:
    Garuda(args=cli.parse("garuda", argv)).run()


if __name__ == "__main__":
    main()
