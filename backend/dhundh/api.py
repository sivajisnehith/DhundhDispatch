"""HTTP API shape: parse request bodies into TripRequests and plans into JSON-ready dicts.

Kept separate from the Lambda handler so it is testable without AWS.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from .explain import explain, stretch_label
from .fog import FogLevel
from .hubs import HUBS, Hub, find_hub, nearest_hub_label
from .planner import IST, PlanError, TripScore
from .route import MAX_WAYPOINTS
from .service import DEFAULT_SPEED_KMH, PlanResult, TripRequest

MAX_ROUTE_VERTICES = 400  # map polyline is thinned to this many points for the response
DISCLAIMER = "Fog risk is a forecast, not a guarantee."


class RequestError(PlanError):
    """The request body is malformed (maps to HTTP 400)."""


def parse_trip_request(body: Any) -> TripRequest:
    if not isinstance(body, dict):
        raise RequestError("request body must be a JSON object")
    via_raw = body.get("via") or []
    if not isinstance(via_raw, list) or not all(isinstance(v, str) for v in via_raw):
        raise RequestError("'via' must be a list of city names")
    if len(via_raw) > MAX_WAYPOINTS - 2:
        raise RequestError(f"at most {MAX_WAYPOINTS - 2} via cities")

    speed = body.get("speedKmh", DEFAULT_SPEED_KMH)
    if isinstance(speed, bool) or not isinstance(speed, (int, float)):
        raise RequestError("'speedKmh' must be a number")

    latest = body.get("latestArrival")
    return TripRequest(
        origin=_hub(body.get("from"), "from"),
        destination=_hub(body.get("to"), "to"),
        via=tuple(_hub(v, "via") for v in via_raw),
        departure=_time(body.get("depart"), "depart"),
        speed_kmh=float(speed),
        latest_arrival=_time(latest, "latestArrival") if latest is not None else None,
    )


def hubs_response() -> dict[str, Any]:
    return {"hubs": [{"name": h.name, "lat": h.lat, "lon": h.lon} for h in HUBS]}


def plan_response(result: PlanResult) -> dict[str, Any]:
    plan, req = result.plan, result.request
    return {
        "mode": "replay" if result.replay else "live",
        "decisionTime": _iso(result.decision_time),
        "stops": [h.name for h in (req.origin, *req.via, req.destination)],
        "distanceKm": round(result.distance_km, 1),
        "speedKmh": req.speed_kmh,
        "route": _thin_route(result.route_coords_lonlat),
        "planned": _score(plan.planned),
        "recommended": _score(plan.recommended) if plan.recommended else None,
        "recommendedIsPlanned": plan.recommended is plan.planned,
        "explanation": explain(plan),
        "candidates": [
            {"departure": _iso(c.departure), "arrival": _iso(c.arrival), "denseKm": round(c.dense_km, 1),
             "moderateKm": round(c.moderate_km, 1), "risk": c.risk}
            for c in plan.candidates
        ],
        "skippedOutsideForecast": plan.skipped_outside_forecast,
        "computeSeconds": round(result.elapsed_s, 2),
        "disclaimer": DISCLAIMER,
    }


def _score(s: TripScore) -> dict[str, Any]:
    worst = s.worst_stretch
    return {
        "departure": _iso(s.departure),
        "arrival": _iso(s.arrival),
        "denseKm": round(s.dense_km, 1),
        "moderateKm": round(s.moderate_km, 1),
        "risk": s.risk,
        "worstStretch": None if worst is None else {
            "label": stretch_label(s, worst), "kmStart": round(worst.km_start, 1),
            "kmEnd": round(worst.km_end, 1), "from": _iso(worst.first_eta), "to": _iso(worst.last_eta),
        },
        "points": [
            {
                "kmStart": round(r.point.km_start, 1), "kmEnd": round(r.point.km_end, 1),
                "lat": round(r.point.lat, 5), "lon": round(r.point.lon, 5),
                "near": nearest_hub_label(r.point.lat, r.point.lon),
                "eta": _iso(r.eta), "level": _LEVEL_NAME[r.level],
                "visibilityM": r.weather.visibility_m, "humidityPct": r.weather.humidity_pct,
                "windKmh": r.weather.wind_kmh, "tempC": r.weather.temp_c, "dewPointC": r.weather.dew_point_c,
            }
            for r in s.readings
        ],
    }


_LEVEL_NAME = {FogLevel.CLEAR: "clear", FogLevel.MODERATE: "moderate", FogLevel.DENSE: "dense"}


def _hub(value: Any, field: str) -> Hub:
    if not isinstance(value, str) or not value.strip():
        raise RequestError(f"'{field}' must be a city name")
    hub = find_hub(value)
    if hub is None:
        raise RequestError(f"unknown city '{value[:40]}' in '{field}'")
    return hub


def _time(value: Any, field: str) -> datetime:
    """ISO 8601; a time without an offset is taken as IST."""
    if not isinstance(value, str):
        raise RequestError(f"'{field}' must be an ISO 8601 time, e.g. 2026-12-18T02:00")
    try:
        t = datetime.fromisoformat(value.strip())
    except ValueError:
        raise RequestError(f"'{field}' must be an ISO 8601 time, e.g. 2026-12-18T02:00") from None
    return t.replace(tzinfo=IST) if t.tzinfo is None else t


def _iso(t: datetime) -> str:
    return t.astimezone(IST).isoformat(timespec="minutes")


def _thin_route(coords_lonlat: list[list[float]]) -> list[list[float]]:
    """[lat, lon] pairs for Leaflet, keeping both ends and at most MAX_ROUTE_VERTICES points."""
    step = max(1, -(-len(coords_lonlat) // MAX_ROUTE_VERTICES))
    kept = coords_lonlat[::step]
    if kept[-1] is not coords_lonlat[-1]:
        kept.append(coords_lonlat[-1])
    return [[round(lat, 5), round(lon, 5)] for lon, lat in kept]

