"""Fog level for one place at one hour: the worse of forecast visibility and a radiation-fog rule.

Weather models under-predict radiation fog, so the rule catches the classic
"humid, saturated, calm night" signature even when model visibility looks fine.
Thresholds live in FogThresholds because replay testing will tune them.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum


class FogLevel(IntEnum):
    CLEAR = 0
    MODERATE = 1
    DENSE = 2


@dataclass(frozen=True)
class HourlyWeather:
    """Any field may be None when the model has no value for that hour."""
    visibility_m: float | None
    humidity_pct: float | None
    wind_kmh: float | None
    temp_c: float | None
    dew_point_c: float | None


@dataclass(frozen=True)
class FogThresholds:
    # Check 1: visibility bands, following IMD fog categories.
    dense_visibility_m: float = 200.0
    moderate_visibility_m: float = 1000.0
    # Check 2: radiation-fog rule.
    dense_humidity_pct: float = 95.0
    dense_spread_c: float = 1.0
    dense_wind_kmh: float = 10.0
    dense_night_start_hour: int = 22  # local (IST) hour, inclusive
    dense_night_end_hour: int = 10    # local (IST) hour, exclusive
    moderate_humidity_pct: float = 90.0
    moderate_spread_c: float = 2.0
    moderate_wind_kmh: float = 15.0


DEFAULT_THRESHOLDS = FogThresholds()


def level_from_visibility(weather: HourlyWeather, t: FogThresholds = DEFAULT_THRESHOLDS) -> FogLevel:
    vis = weather.visibility_m
    if vis is None:
        return FogLevel.CLEAR
    if vis < t.dense_visibility_m:
        return FogLevel.DENSE
    if vis <= t.moderate_visibility_m:
        return FogLevel.MODERATE
    return FogLevel.CLEAR


def level_from_radiation_rule(weather: HourlyWeather, local_hour: int,
                              t: FogThresholds = DEFAULT_THRESHOLDS) -> FogLevel:
    rh, wind, temp, dew = weather.humidity_pct, weather.wind_kmh, weather.temp_c, weather.dew_point_c
    if rh is None or wind is None or temp is None or dew is None:
        return FogLevel.CLEAR
    spread = temp - dew
    if (rh >= t.dense_humidity_pct and spread <= t.dense_spread_c and wind <= t.dense_wind_kmh
            and _in_night_window(local_hour, t.dense_night_start_hour, t.dense_night_end_hour)):
        return FogLevel.DENSE
    if rh >= t.moderate_humidity_pct and spread <= t.moderate_spread_c and wind <= t.moderate_wind_kmh:
        return FogLevel.MODERATE
    return FogLevel.CLEAR


def classify(weather: HourlyWeather, local_hour: int, t: FogThresholds = DEFAULT_THRESHOLDS) -> FogLevel:
    return max(level_from_visibility(weather, t), level_from_radiation_rule(weather, local_hour, t))


def _in_night_window(hour: int, start: int, end: int) -> bool:
    """True if hour is in [start, end), where the window may wrap past midnight."""
    if start <= end:
        return start <= hour < end
    return hour >= start or hour < end
