"""Simulated camera for ``--sim`` runs: hidden survivors and a synthetic nadir frame per drone.

The frame is drawn from the drone's pose ``SIM_DELAY_S`` ago (the video-chain delay Kala corrects for),
using the same camera model the geotagger inverts, so the whole Garuda -> Kala -> Brahma -> Dhanvantari
chain runs on real pixels. Survivors are red figures; the detector in sim mode finds them by colour.
"""
from __future__ import annotations

import math
import os
import random

import cv2
import numpy as np

from ..common import geo
from . import camera

SIM_DELAY_S = 0.150      # 09b: ~150 ms video chain
N_SURVIVORS = int(os.environ.get("SANJEEVANI_SIM_SURVIVORS", "6"))
MIN_SPACING_M = 15.0
EDGE_M = 6.0
BG = (60, 110, 70)                      # BGR grass
GRID = (70, 125, 82)
SURVIVOR = (0, 0, 230)                  # pure-ish red: what the sim detector looks for
FENCE = (0, 220, 255)


def hidden_survivors(boundary: list[list[float]], n: int = N_SURVIVORS) -> list[tuple[float, float]]:
    """Deterministic for a given boundary, so every capture worker sees the same field."""
    if not boundary or n <= 0:
        return []
    lat0, lon0 = boundary[0]
    rng = random.Random(f"{lat0:.6f},{lon0:.6f},{len(boundary)}")
    en = [geo.to_en(p[0], p[1], lat0, lon0) for p in boundary]
    e_lo, e_hi = min(e for e, _ in en), max(e for e, _ in en)
    n_lo, n_hi = min(v for _, v in en), max(v for _, v in en)

    def edge_dist(e: float, nn: float) -> float:
        best = math.inf
        for i in range(len(en)):
            (x1, y1), (x2, y2) = en[i - 1], en[i]
            dx, dy = x2 - x1, y2 - y1
            t = max(0.0, min(1.0, ((e - x1) * dx + (nn - y1) * dy) / max(dx * dx + dy * dy, 1e-9)))
            best = min(best, math.hypot(e - x1 - t * dx, nn - y1 - t * dy))
        return best

    out: list[tuple[float, float]] = []
    for _ in range(4000):
        if len(out) >= n:
            break
        e, nn = rng.uniform(e_lo, e_hi), rng.uniform(n_lo, n_hi)
        lat, lon = geo.from_en(e, nn, lat0, lon0)
        if not geo.inside(lat, lon, boundary) or edge_dist(e, nn) < EDGE_M:
            continue
        if any(geo.dist_m(lat, lon, a, b) < MIN_SPACING_M for a, b in out):
            continue
        out.append((lat, lon))
    return out


def render(pose: camera.Pose | None, name: str, t: float, boundary: list[list[float]] | None,
           survivors: list[tuple[float, float]], w: int = camera.WIDTH, h: int = camera.HEIGHT) -> np.ndarray:
    img = np.empty((h, w, 3), np.uint8)
    img[:] = BG
    if pose is None or pose.alt_rel_m < 0.3:
        cv2.putText(img, f"{name}  ON GROUND", (20, h - 24), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)
        return img
    # 10 m ground grid
    half = camera.ground_width_m(pose.alt_rel_m)
    step = 10.0
    lat0, lon0 = pose.lat, pose.lon
    k = int(half / step) + 2
    e0, n0 = geo.to_en(lat0, lon0, 28.0, 77.0)
    be, bn = math.floor(e0 / step) * step, math.floor(n0 / step) * step

    def px(e: float, nn: float):
        lat, lon = geo.from_en(e, nn, 28.0, 77.0)
        p = camera.ground_to_pixel(pose, lat, lon, w, h)
        return None if p is None else (int(p[0]), int(p[1]))

    for i in range(-k, k + 1):
        for a, b in (((be + i * step, bn - k * step), (be + i * step, bn + k * step)),
                     ((be - k * step, bn + i * step), (be + k * step, bn + i * step))):
            pa, pb = px(*a), px(*b)
            if pa and pb:
                cv2.line(img, pa, pb, GRID, 1)
    if boundary:
        pts = [camera.ground_to_pixel(pose, p[0], p[1], w, h) for p in boundary]
        if all(pts):
            arr = np.array([[int(x), int(y)] for x, y in pts], np.int32)
            cv2.polylines(img, [arr], True, FENCE, 2)
    f = (w / 2) / math.tan(math.radians(camera.HFOV_DEG / 2))
    r_px = max(2, int(f * 0.45 / max(pose.alt_rel_m, 0.5)))     # ~0.9 m figure
    for lat, lon in survivors:
        p = camera.ground_to_pixel(pose, lat, lon, w, h)
        if p and -50 < p[0] < w + 50 and -50 < p[1] < h + 50:
            c = (int(p[0]), int(p[1]))
            cv2.ellipse(img, c, (r_px, max(2, r_px // 2)), math.degrees(pose.yaw) % 180, 0, 360, SURVIVOR, -1)
    osd = f"{name}  {pose.lat:.6f} {pose.lon:.6f}  {pose.alt_rel_m:5.1f}m  {math.degrees(pose.yaw) % 360:5.1f}deg"
    cv2.putText(img, osd, (20, h - 24), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)
    cv2.putText(img, f"SIM {t:.2f}", (20, 36), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)
    return img


def detect_red(frame: np.ndarray) -> list[tuple[list[float], float]]:
    """Sim detector: red blobs -> [(bbox x1,y1,x2,y2), conf]."""
    b, g, r = frame[:, :, 0].astype(np.int16), frame[:, :, 1].astype(np.int16), frame[:, :, 2].astype(np.int16)
    mask = ((r > 180) & (g < 60) & (b < 60)).astype(np.uint8)
    n, _, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
    out = []
    for i in range(1, n):
        x, y, bw, bh, area = stats[i]
        if area < 6:
            continue
        conf = round(min(0.95, 0.55 + 0.02 * math.sqrt(area)), 3)
        out.append(([float(x), float(y), float(x + bw), float(y + bh)], conf))
    return out
