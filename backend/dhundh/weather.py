"""Hourly weather for every route point, fetched in a single batched Open-Meteo call.

After this one call, scoring any number of candidate departures is pure arithmetic.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any, Sequence
from urllib.parse import urlencode

from .fog import HourlyWeather
from .geo import RoutePoint
from .http_client import JsonGetter, UpstreamError, get_json

OPEN_METEO_FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
OPEN_METEO_HISTORICAL_URL = "https://historical-forecast-api.open-meteo.com/v1/forecast"
HOURLY_VARS = ("visibility", "relative_humidity_2m", "wind_speed_10m", "temperature_2m", "dew_point_2m")
# 24 h of candidate departures + up to ~15 h of driving, plus slack: 3 days.
FORECAST_DAYS = 3
MAX_POINTS_PER_CALL = 100  # keeps the URL well under common length limits


@dataclass(frozen=True)
class PointForecast:
    by_hour: dict[int, HourlyWeather]  # key: unix seconds at the top of the UTC hour


class RouteForecast:
    """Weather lookups by route point and time."""

    def __init__(self, per_point: Sequence[PointForecast]):
        self._per_point = list(per_point)

    def __len__(self) -> int:
        return len(self._per_point)

    def at(self, point_index: int, when: datetime) -> HourlyWeather | None:
        """Weather at the nearest whole hour to `when` (tz-aware), or None outside the data."""
        hour_key = _nearest_hour_unix(when)
        return self._per_point[point_index].by_hour.get(hour_key)


def fetch_forecast(points: Sequence[RoutePoint], fetch: JsonGetter = get_json) -> RouteForecast:
    """Live forecast: the next FORECAST_DAYS days, hourly."""
    query = _base_query(points) | {"forecast_days": FORECAST_DAYS}
    return parse_open_meteo(fetch(f"{OPEN_METEO_FORECAST_URL}?{urlencode(query)}"), expected_points=len(points))


def fetch_historical(points: Sequence[RoutePoint], start: date, end: date,
                     fetch: JsonGetter = get_json) -> RouteForecast:
    """Archived model forecasts for past UTC dates [start, end], for replaying a past night.

    Uses the historical *forecast* archive, not ERA5 reanalysis, because ERA5 has no visibility.
    """
    if end < start:
        raise ValueError("end date is before start date")
    query = _base_query(points) | {"start_date": start.isoformat(), "end_date": end.isoformat()}
    return parse_open_meteo(fetch(f"{OPEN_METEO_HISTORICAL_URL}?{urlencode(query)}"), expected_points=len(points))


def _base_query(points: Sequence[RoutePoint]) -> dict[str, str]:
    if not points:
        raise ValueError("no route points to forecast")
    if len(points) > MAX_POINTS_PER_CALL:
        raise ValueError(f"route too long: {len(points)} points (max {MAX_POINTS_PER_CALL})")
    return {
        "latitude": ",".join(f"{p.lat:.4f}" for p in points),
        "longitude": ",".join(f"{p.lon:.4f}" for p in points),
        "hourly": ",".join(HOURLY_VARS),
        "timezone": "GMT",
        "timeformat": "unixtime",
        "wind_speed_unit": "kmh",
    }


def parse_open_meteo(payload: Any, expected_points: int) -> RouteForecast:
    """Parse an Open-Meteo hourly response (single-location dict or multi-location list)."""
    if isinstance(payload, dict) and payload.get("error"):
        raise UpstreamError(f"Open-Meteo error: {payload.get('reason', 'unknown')}")
    locations = payload if isinstance(payload, list) else [payload]
    if len(locations) != expected_points:
        raise UpstreamError(f"Open-Meteo returned {len(locations)} locations, expected {expected_points}")
    return RouteForecast([_parse_location(loc) for loc in locations])


def _parse_location(location: Any) -> PointForecast:
    try:
        hourly = location["hourly"]
        times = hourly["time"]
        columns = [hourly.get(var) or [None] * len(times) for var in HOURLY_VARS]
    except (KeyError, TypeError) as exc:
        raise UpstreamError("unexpected Open-Meteo response shape") from exc
    if any(len(col) != len(times) for col in columns):
        raise UpstreamError("Open-Meteo hourly arrays have mismatched lengths")

    by_hour = {
        int(ts): HourlyWeather(visibility_m=vis, humidity_pct=rh, wind_kmh=wind, temp_c=temp, dew_point_c=dew)
        for ts, vis, rh, wind, temp, dew in zip(times, *columns)
    }
    return PointForecast(by_hour)


def _nearest_hour_unix(when: datetime) -> int:
    if when.tzinfo is None:
        raise ValueError("datetime must be timezone-aware")
    utc = when.astimezone(timezone.utc)
    floored = utc.replace(minute=0, second=0, microsecond=0)
    if utc - floored >= timedelta(minutes=30):
        floored += timedelta(hours=1)
    return int(floored.timestamp())
