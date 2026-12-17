"""Driving route from the public OSRM server."""
from __future__ import annotations

from dataclasses import dataclass

from .http_client import JsonGetter, UpstreamError, get_json

OSRM_BASE_URL = "https://router.project-osrm.org/route/v1/driving"


class RouteNotFound(UpstreamError):
    """OSRM answered but found no drivable route."""


@dataclass(frozen=True)
class Route:
    distance_km: float
    coords_lonlat: list[list[float]]  # GeoJSON order: [lon, lat]


def fetch_route(origin: tuple[float, float], destination: tuple[float, float],
                fetch: JsonGetter = get_json) -> Route:
    """Route between two (lat, lon) pairs."""
    (olat, olon), (dlat, dlon) = origin, destination
    url = (f"{OSRM_BASE_URL}/{olon:.5f},{olat:.5f};{dlon:.5f},{dlat:.5f}"
           "?overview=full&geometries=geojson&alternatives=false&steps=false")
    data = fetch(url)

    if not isinstance(data, dict) or data.get("code") != "Ok" or not data.get("routes"):
        code = data.get("code") if isinstance(data, dict) else "malformed"
        raise RouteNotFound(f"no route found (OSRM code: {code})")

    route = data["routes"][0]
    try:
        coords = route["geometry"]["coordinates"]
        distance_km = float(route["distance"]) / 1000.0
    except (KeyError, TypeError, ValueError) as exc:
        raise UpstreamError("unexpected OSRM response shape") from exc
    if len(coords) < 2:
        raise RouteNotFound("route geometry is empty")
    return Route(distance_km, coords)
