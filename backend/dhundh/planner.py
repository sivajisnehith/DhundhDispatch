"""Score a departure time and search every 30-minute departure for the least fog.

Pure functions: all inputs (route points, forecast, clock) are passed in.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Sequence

from .fog import DEFAULT_THRESHOLDS, FogLevel, FogThresholds, HourlyWeather, classify
from .geo import RoutePoint
from .weather import RouteForecast

IST = timezone(timedelta(hours=5, minutes=30), name="IST")
MODERATE_WEIGHT = 0.3
CANDIDATE_STEP = timedelta(minutes=30)
CANDIDATE_WINDOW = timedelta(hours=24)
PAST_DEPARTURE_GRACE = timedelta(hours=1)  # a truck that "just left" can still be scored
MIN_SPEED_KMH = 5.0
MAX_SPEED_KMH = 120.0


class PlanError(ValueError):
    """The request can't be planned (bad input or outside the forecast window)."""


@dataclass(frozen=True)
class Reading:
    point: RoutePoint
    eta: datetime
    weather: HourlyWeather
    level: FogLevel


@dataclass(frozen=True)
class Stretch:
    """A contiguous run of dense-fog points."""
    km_start: float
    km_end: float
    first_eta: datetime
    last_eta: datetime
    first_index: int
    last_index: int

    @property
    def km(self) -> float:
        return self.km_end - self.km_start


@dataclass(frozen=True)
class TripScore:
    departure: datetime
    arrival: datetime
    readings: tuple[Reading, ...]
    dense_km: float
    moderate_km: float
    worst_stretch: Stretch | None

    @property
    def risk(self) -> float:
        return round(self.dense_km + MODERATE_WEIGHT * self.moderate_km, 3)


@dataclass(frozen=True)
class Plan:
    planned: TripScore
    recommended: TripScore | None   # None when no candidate meets the latest arrival
    candidates: tuple[TripScore, ...]
    skipped_outside_forecast: int


def score_departure(points: Sequence[RoutePoint], forecast: RouteForecast, departure: datetime,
                    speed_kmh: float, thresholds: FogThresholds = DEFAULT_THRESHOLDS) -> TripScore | None:
    """Fog along the route for one departure, or None if the forecast doesn't cover the whole trip."""
    _check_speed(speed_kmh)
    if not points:
        raise PlanError("route has no points")

    readings: list[Reading] = []
    for p in points:
        eta = departure + timedelta(hours=p.km_mid / speed_kmh)
        weather = forecast.at(p.index, eta)
        if weather is None:
            return None
        readings.append(Reading(p, eta, weather, classify(weather, eta.astimezone(IST).hour, thresholds)))

    total_km = points[-1].km_end
    return TripScore(
        departure=departure,
        arrival=departure + timedelta(hours=total_km / speed_kmh),
        readings=tuple(readings),
        dense_km=sum(r.point.stretch_km for r in readings if r.level is FogLevel.DENSE),
        moderate_km=sum(r.point.stretch_km for r in readings if r.level is FogLevel.MODERATE),
        worst_stretch=_longest_dense_stretch(readings),
    )


def plan_trip(points: Sequence[RoutePoint], forecast: RouteForecast, planned_departure: datetime,
              speed_kmh: float, now: datetime, latest_arrival: datetime | None = None,
              thresholds: FogThresholds = DEFAULT_THRESHOLDS) -> Plan:
    """Score the planned departure and every 30-minute departure in the next 24 hours."""
    for name, value in (("planned_departure", planned_departure), ("now", now), ("latest_arrival", latest_arrival)):
        if value is not None and value.tzinfo is None:
            raise PlanError(f"{name} must be timezone-aware")
    if planned_departure < now - PAST_DEPARTURE_GRACE:
        raise PlanError("planned departure is in the past")
    if latest_arrival is not None and latest_arrival <= planned_departure:
        raise PlanError("latest arrival must be after the planned departure")

    planned =score_departure(points, forecast, planned_departure, speed_kmh, thresholds)
    if planned is None:
        raise PlanError("planned departure is outside the forecast window (about the next 2 days)")

    candidates: list[TripScore] = []
    skipped = 0
    for departure in candidate_departures(now):
        score = score_departure(points, forecast, departure, speed_kmh, thresholds)
        if score is None:
            skipped += 1
        else:
            candidates.append(score)

    eligible = [c for c in candidates if latest_arrival is None or c.arrival <= latest_arrival]
    recommended = min(
        eligible,
        key=lambda c: (c.risk, abs((c.departure - planned_departure).total_seconds())),
        default=None,
    )
    # Never recommend something worse than what the dispatcher already planned.
    if recommended is not None and planned.risk <= recommended.risk and (
            latest_arrival is None or planned.arrival <= latest_arrival):
        recommended = planned
    return Plan(planned, recommended, tuple(candidates), skipped)


def candidate_departures(now: datetime) -> list[datetime]:
    """Every 30 minutes for 24 hours, starting at the next half-hour mark."""
    start = now.replace(second=0, microsecond=0)
    remainder = start.minute % 30
    if remainder or now.second or now.microsecond:
        start += timedelta(minutes=30 - remainder)
    count = int(CANDIDATE_WINDOW / CANDIDATE_STEP)
    return [start + i * CANDIDATE_STEP for i in range(count)]


def _longest_dense_stretch(readings: Sequence[Reading]) -> Stretch | None:
    best: Stretch | None = None
    run_start: int | None = None
    for i in range(len(readings) + 1):
        dense = i < len(readings) and readings[i].level is FogLevel.DENSE
        if dense and run_start is None:
            run_start = i
        elif not dense and run_start is not None:
            first, last = readings[run_start], readings[i - 1]
            stretch = Stretch(first.point.km_start, last.point.km_end, first.eta, last.eta, run_start, i - 1)
            if best is None or stretch.km > best.km:
                best = stretch
            run_start = None
    return best


def _check_speed(speed_kmh: float) -> None:
    if not MIN_SPEED_KMH <= speed_kmh <= MAX_SPEED_KMH:
        raise PlanError(f"average speed must be between {MIN_SPEED_KMH:g} and {MAX_SPEED_KMH:g} km/h")
