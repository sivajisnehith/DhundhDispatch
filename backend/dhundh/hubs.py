"""Fog-belt freight hubs: the city list for the trip form and labels for route points."""
from __future__ import annotations

from dataclasses import dataclass

from .geo import haversine_km

LABEL_RADIUS_KM = 40.0  # a route point is "near <hub>" only within this distance


@dataclass(frozen=True)
class Hub:
    name: str
    lat: float
    lon: float


HUBS: tuple[Hub, ...] = (
    Hub("Amritsar", 31.634, 74.872),
    Hub("Jalandhar", 31.326, 75.576),
    Hub("Ludhiana", 30.901, 75.857),
    Hub("Chandigarh", 30.733, 76.779),
    Hub("Ambala", 30.378, 76.776),
    Hub("Panipat", 29.391, 76.963),
    Hub("Sonipat", 28.993, 77.016),
    Hub("Delhi", 28.614, 77.209),
    Hub("Noida", 28.535, 77.391),
    Hub("Meerut", 28.984, 77.706),
    Hub("Moradabad", 28.839, 78.773),
    Hub("Bareilly", 28.367, 79.432),
    Hub("Aligarh", 27.897, 78.088),
    Hub("Mathura", 27.492, 77.674),
    Hub("Agra", 27.177, 78.008),
    Hub("Firozabad", 27.159, 78.396),
    Hub("Etawah", 26.785, 79.015),
    Hub("Kannauj", 27.055, 79.919),
    Hub("Kanpur", 26.449, 80.332),
    Hub("Lucknow", 26.847, 80.947),
    Hub("Ayodhya", 26.799, 82.204),
    Hub("Gorakhpur", 26.760, 83.373),
    Hub("Prayagraj", 25.436, 81.846),
    Hub("Varanasi", 25.318, 82.974),
    Hub("Patna", 25.594, 85.138),
    Hub("Jaipur", 26.912, 75.787),
)

_BY_NAME = {hub.name.lower(): hub for hub in HUBS}


def find_hub(name: str) -> Hub | None:
    return _BY_NAME.get(name.strip().lower())


def nearest_hub_label(lat: float, lon: float) -> str | None:
    """Name of the closest hub within LABEL_RADIUS_KM, else None."""
    best = min(HUBS, key=lambda hub: haversine_km(lat, lon, hub.lat, hub.lon))
    return best.name if haversine_km(lat, lon, best.lat, best.lon) <= LABEL_RADIUS_KM else None
