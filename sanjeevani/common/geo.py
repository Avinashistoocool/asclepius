"""Small local-tangent-plane helpers (equirectangular; fine for a < 2 km arena)."""
from __future__ import annotations

import math

R_EARTH = 6378137.0


def to_en(lat: float, lon: float, lat0: float, lon0: float) -> tuple[float, float]:
    """(lat, lon) -> (east, north) metres from (lat0, lon0)."""
    e = math.radians(lon - lon0) * R_EARTH * math.cos(math.radians(lat0))
    n = math.radians(lat - lat0) * R_EARTH
    return e, n


def from_en(e: float, n: float, lat0: float, lon0: float) -> tuple[float, float]:
    lat = lat0 + math.degrees(n / R_EARTH)
    lon = lon0 + math.degrees(e / (R_EARTH * math.cos(math.radians(lat0))))
    return lat, lon


def dist_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    e, n = to_en(lat2, lon2, lat1, lon1)
    return math.hypot(e, n)


def centroid(poly: list[list[float]]) -> tuple[float, float]:
    return sum(p[0] for p in poly) / len(poly), sum(p[1] for p in poly) / len(poly)


def inside(lat: float, lon: float, poly: list[list[float]]) -> bool:
    """Ray-casting point-in-polygon on [[lat, lon], ...]."""
    hit = False
    j = len(poly) - 1
    for i in range(len(poly)):
        yi, xi = poly[i]
        yj, xj = poly[j]
        if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / (yj - yi) + xi:
            hit = not hit
        j = i
    return hit


def polygon_ok(poly: list) -> str | None:
    """None if ``poly`` is a usable [[lat, lon], ...] boundary, else the reason."""
    try:
        pts = [(float(p[0]), float(p[1])) for p in poly]
    except (TypeError, ValueError, IndexError):
        return "boundary points must be [lat, lon] numbers"
    if len(pts) < 3:
        return "boundary needs at least 3 points"
    if any(not (-90 <= a <= 90 and -180 <= b <= 180) for a, b in pts):
        return "boundary point out of range"
    lat0, lon0 = pts[0]
    en = [to_en(a, b, lat0, lon0) for a, b in pts]
    area = 0.5 * sum(en[i][0] * en[i - 1][1] - en[i - 1][0] * en[i][1] for i in range(len(en)))
    if abs(area) < 100.0:
        return "boundary area is under 100 m2"
    return None
