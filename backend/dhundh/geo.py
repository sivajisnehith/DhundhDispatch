"""Geometry: distances along a route and sampling it into fixed-length stretches."""
from __future__ import annotations

import bisect
import math
from dataclasses import dataclass
from typing import Sequence

EARTH_RADIUS_KM = 6371.0088


@dataclass(frozen=True)
class RoutePoint:
    """The midpoint of one stretch of road; it stands for the whole stretch."""
    index: int
    lat: float
    lon: float
    km_mid: float      # distance from origin to this point
    stretch_km: float  # length of road this point represents
    km_start: float
    km_end: float


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = phi2 - phi1
    dlmb = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlmb / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))


def sample_route(coords_lonlat: Sequence[Sequence[float]], interval_km: float) -> list[RoutePoint]:
    """Split a polyline ([lon, lat] pairs, GeoJSON order) into stretches of `interval_km`.

    The last stretch may be shorter. Each stretch is represented by its midpoint, so
    stretch_km values sum exactly to the polyline length.
    """
    if interval_km <= 0:
        raise ValueError("interval_km must be positive")
    if len(coords_lonlat) < 2:
        raise ValueError("route needs at least two coordinates")

    cumulative = [0.0]
    for (lon1, lat1), (lon2, lat2) in zip(coords_lonlat, coords_lonlat[1:]):
        cumulative.append(cumulative[-1] + haversine_km(lat1, lon1, lat2, lon2))
    total = cumulative[-1]
    if total <= 0:
        raise ValueError("route has zero length")

    points: list[RoutePoint] = []
    start = 0.0
    while start < total - 1e-9:
        end = min(start + interval_km, total)
        mid = (start + end) / 2
        lat, lon = _position_at(coords_lonlat, cumulative, mid)
        points.append(RoutePoint(len(points), lat, lon, mid, end - start, start, end))
        start = end
    return points


def _position_at(coords: Sequence[Sequence[float]], cumulative: list[float], km: float) -> tuple[float, float]:
    """Linear interpolation of (lat, lon) at `km` along the polyline."""
    i = min(max(bisect.bisect_right(cumulative, km) - 1, 0), len(coords) - 2)
    seg = cumulative[i + 1] - cumulative[i]
    frac = 0.0 if seg == 0 else (km - cumulative[i]) / seg
    (lon1, lat1), (lon2, lat2) = coords[i], coords[i + 1]
    return lat1 + (lat2 - lat1) * frac, lon1 + (lon2 - lon1) * frac
