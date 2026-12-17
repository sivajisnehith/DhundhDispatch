"""Trip request -> fog plan, for live forecasts and replays of past nights.

Shared by the CLI and the Lambda handler so both run exactly the same pipeline.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from functools import partial

from .geo import RoutePoint, sample_route
from .http_client import JsonGetter, get_json
from .hubs import Hub
from .planner import IST, Plan, PlanError, plan_trip
from .route import fetch_route
from .weather import RouteForecast, fetch_forecast, fetch_historical

log = logging.getLogger(__name__)

SAMPLE_INTERVAL_KM = 25.0
DEFAULT_SPEED_KMH = 40.0
DISPATCH_DECISION_HOUR = 18  # replays pretend it's 6 PM IST the evening the dispatcher decides
REPLAY_DATA_DAYS = 3         # 24 h of candidates + the longest trip + slack
# The archive can take ~24 s on a cold cache. One long attempt fits inside the 29 s
# API Gateway limit; retries would not.
HISTORICAL_TIMEOUT_S = 25.0


@dataclass(frozen=True)
class TripRequest:
    origin: Hub
    destination: Hub
    departure: datetime
    speed_kmh: float = DEFAULT_SPEED_KMH
    via: tuple[Hub, ...] = ()
    latest_arrival: datetime | None = None

    def __post_init__(self) -> None:
        stops = [self.origin, *self.via, self.destination]
        if any(a == b for a, b in zip(stops, stops[1:])):
            raise PlanError("consecutive stops must be different cities")
        if self.departure.tzinfo is None:
            raise PlanError("departure must be timezone-aware")

    @property
    def waypoints(self) -> list[tuple[float, float]]:
        return [(h.lat, h.lon) for h in (self.origin, *self.via, self.destination)]


@dataclass(frozen=True)
class PlanResult:
    request: TripRequest
    distance_km: float
    route_coords_lonlat: list[list[float]] = field(repr=False)
    points: list[RoutePoint] = field(repr=False)
    plan: Plan
    decision_time: datetime  # "now" used for the 24 h candidate window
    replay: bool
    elapsed_s: float


def plan_live(req: TripRequest, now: datetime, fetch: JsonGetter | None = None) -> PlanResult:
    fetch = fetch or get_json  # resolved per call so tests can substitute it
    return _run(req, now, replay=False, weather=lambda pts: fetch_forecast(pts, fetch), fetch=fetch)


def plan_replay(req: TripRequest, today: date, fetch: JsonGetter | None = None) -> PlanResult:
    """Score a past departure on archived forecasts, as the dispatcher would have seen them."""
    decision = replay_decision_time(req.departure)
    start = decision.astimezone(timezone.utc).date()
    end = start + timedelta(days=REPLAY_DATA_DAYS - 1)
    if end >= today:
        raise PlanError(f"replay needs a date at least {REPLAY_DATA_DAYS} days in the past")
    fetch = fetch or partial(get_json, timeout_s=HISTORICAL_TIMEOUT_S, max_attempts=1)
    return _run(req, decision, replay=True,
                weather=lambda pts: fetch_historical(pts, start, end, fetch), fetch=fetch)


def replay_decision_time(departure: datetime) -> datetime:
    """The latest 6 PM IST at or before the departure."""
    local = departure.astimezone(IST)
    decision = local.replace(hour=DISPATCH_DECISION_HOUR, minute=0, second=0, microsecond=0)
    return decision if decision <= local else decision - timedelta(days=1)


def _run(req: TripRequest, now: datetime, replay: bool, weather, fetch: JsonGetter) -> PlanResult:
    started = time.perf_counter()
    route = fetch_route(req.waypoints, fetch=fetch)
    points = sample_route(route.coords_lonlat, SAMPLE_INTERVAL_KM)
    forecast: RouteForecast = weather(points)
    plan = plan_trip(points, forecast, req.departure, req.speed_kmh, now=now, latest_arrival=req.latest_arrival)
    elapsed = time.perf_counter() - started
    log.info("planned %s -> %s (%d points, replay=%s) in %.2fs",
             req.origin.name, req.destination.name, len(points), replay, elapsed)
    return PlanResult(req, route.distance_km, route.coords_lonlat, points, plan, now, replay, elapsed)
