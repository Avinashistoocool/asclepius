"""Nadir camera model shared by Garuda's geotagger and its simulator (one projection, both directions).

Camera is fixed to the body and looks straight down; image up = drone nose. Flat ground at the home
altitude (the arena is flat). Pose angles are radians (MAVLink ATTITUDE); yaw is clockwise from north.

* ``pixel_to_ground`` ray-casts a pixel to (lat, lon): the geotag (SANJEEVANI.md §2 Garuda).
* ``ground_to_pixel`` is its exact inverse, used by the simulator to draw survivors where the
  geotagger will look for them.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from ..common import geo

HFOV_DEG, VFOV_DEG = 147.0, 62.22   # Walksnail Avatar Ascent Lite, full 147 deg wide view (same as swarm_lab planner)
WIDTH, HEIGHT = 1280, 720


@dataclass(frozen=True)
class Pose:
    lat: float
    lon: float
    alt_rel_m: float
    roll: float = 0.0
    pitch: float = 0.0
    yaw: float = 0.0


def _f(width: int = WIDTH, height: int = HEIGHT) -> tuple[float, float]:
    return (width / 2) / math.tan(math.radians(HFOV_DEG / 2)), (height / 2) / math.tan(math.radians(VFOV_DEG / 2))


def ground_width_m(alt: float) -> float:
    return 2 * alt * math.tan(math.radians(HFOV_DEG / 2))


def pixel_to_ground(pose: Pose, u: float, v: float, width: int = WIDTH, height: int = HEIGHT) -> tuple[float, float]:
    fx, fy = _f(width, height)
    alt = max(pose.alt_rel_m, 0.1)
    ax = math.atan((u - width / 2) / fx) - pose.roll      # right of the nose
    ay = math.atan(-(v - height / 2) / fy) + pose.pitch   # ahead of the nose
    right, fwd = alt * math.tan(ax), alt * math.tan(ay)
    north = fwd * math.cos(pose.yaw) - right * math.sin(pose.yaw)
    east = fwd * math.sin(pose.yaw) + right * math.cos(pose.yaw)
    return geo.from_en(east, north, pose.lat, pose.lon)


def ground_to_pixel(pose: Pose, lat: float, lon: float, width: int = WIDTH,
                    height: int = HEIGHT) -> tuple[float, float] | None:
    """Pixel of a ground point, or None if it is behind the camera's horizon."""
    fx, fy = _f(width, height)
    alt = max(pose.alt_rel_m, 0.1)
    east, north = geo.to_en(lat, lon, pose.lat, pose.lon)
    fwd = north * math.cos(pose.yaw) + east * math.sin(pose.yaw)
    right = -north * math.sin(pose.yaw) + east * math.cos(pose.yaw)
    ax, ay = math.atan(right / alt) + pose.roll, math.atan(fwd / alt) - pose.pitch
    if abs(ax) >= math.pi / 2 or abs(ay) >= math.pi / 2:
        return None
    return width / 2 + fx * math.tan(ax), height / 2 - fy * math.tan(ay)


def sigma_m(alt: float, pose_src: str = "MAVLINK", gap_ms: float = 0.0) -> float:
    """1-sigma geotag error estimate (09: 1.0-1.4 m oblique search pass; OSD tags 2.5-3.5 m)."""
    s = 0.6 + 0.025 * max(alt, 0.0)
    if pose_src == "OSD":
        s = max(s, 2.5) + 0.04 * max(alt, 0.0)
    if gap_ms > 200:
        s += min(gap_ms / 1000.0, 3.0)
    return round(s, 2)
