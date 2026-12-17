from datetime import datetime, timedelta, timezone

import pytest

from dhundh.explain import explain
from dhundh.fog import FogLevel, HourlyWeather
from dhundh.geo import RoutePoint
from dhundh.planner import IST, PlanError, candidate_departures, plan_trip, score_departure
from dhundh.weather import PointForecast, RouteForecast

CLEAR = HourlyWeather(8000, 60, 12, 15, 5)
DENSE = HourlyWeather(100, 99, 3, 7, 6.8)
MODERATE = HourlyWeather(600, 85, 12, 12, 7)
NOW = datetime(2026, 12, 17, 18, 0, tzinfo=IST)


def straight_route(n_points: int, stretch_km: float = 25.0) -> list[RoutePoint]:
    return [RoutePoint(i, 27.0, 78.0 + i * 0.25, (i + 0.5) * stretch_km, stretch_km, i * stretch_km,
                       (i + 1) * stretch_km) for i in range(n_points)]


def forecast(n_points: int, weather_fn, hours: int = 72) -> RouteForecast:
    """weather_fn(point_index, local_ist_hour) -> HourlyWeather, for every hour from NOW."""
    start = NOW.astimezone(timezone.utc).replace(minute=0)
    per_point = []
    for i in range(n_points):
        by_hour = {}
        for h in range(hours):
            t = start + timedelta(hours=h)
            by_hour[int(t.timestamp())] = weather_fn(i, t.astimezone(IST).hour)
        per_point.append(PointForecast(by_hour))
    return RouteForecast(per_point)


def fog_between(first_hour: int, last_hour: int, points: range | None = None):
    def fn(i, hour):
        in_points = points is None or i in points
        return DENSE if in_points and first_hour <= hour <= last_hour else CLEAR
    return fn


def test_score_counts_dense_and_moderate_km():
    pts = straight_route(4)
    fc = forecast(4, lambda i, h: [CLEAR, DENSE, DENSE, MODERATE][i])
    s = score_departure(pts, fc, NOW, speed_kmh=50)
    assert s.dense_km == 50
    assert s.moderate_km == 25
    assert s.risk == pytest.approx(57.5)
    assert s.arrival == NOW + timedelta(hours=2)
    assert [r.level for r in s.readings] == [FogLevel.CLEAR, FogLevel.DENSE, FogLevel.DENSE, FogLevel.MODERATE]


def test_worst_stretch_is_longest_contiguous_dense_run():
    pts = straight_route(6)
    pattern = [DENSE, CLEAR, DENSE, DENSE, DENSE, CLEAR]
    s = score_departure(pts, forecast(6, lambda i, h: pattern[i]), NOW, speed_kmh=50)
    assert (s.worst_stretch.km_start, s.worst_stretch.km_end) == (50, 125)
    assert (s.worst_stretch.first_index, s.worst_stretch.last_index) == (2, 4)


def test_score_returns_none_when_trip_runs_past_forecast():
    pts = straight_route(4)
    fc = forecast(4, lambda i, h: CLEAR, hours=2)
    assert score_departure(pts, fc, NOW, speed_kmh=10) is None


def test_eta_uses_nearest_hour():
    pts = straight_route(1)
    # Point 0 at km 12.5, 50 km/h -> ETA 18:15 -> rounds to 18:00 data.
    fc = forecast(1, lambda i, h: DENSE if h == 18 else CLEAR)
    assert score_departure(pts, fc, NOW, speed_kmh=50).dense_km == 25


def test_candidates_are_48_half_hour_slots_from_next_mark():
    slots = candidate_departures(datetime(2026, 12, 17, 11, 20, 36, tzinfo=IST))
    assert len(slots) == 48
    assert slots[0] == datetime(2026, 12, 17, 11, 30, tzinfo=IST)
    assert slots[-1] - slots[0] == timedelta(hours=23, minutes=30)
    assert candidate_departures(datetime(2026, 12, 17, 12, 0, tzinfo=IST))[0].hour == 12


def test_recommends_departure_that_avoids_dawn_fog():
    pts = straight_route(8)  # 200 km, 5 h at 40 km/h
    fc = forecast(8, fog_between(2, 8))
    planned = datetime(2026, 12, 18, 2, 0, tzinfo=IST)

    plan = plan_trip(pts, fc, planned, speed_kmh=40, now=NOW)

    assert plan.planned.dense_km == 200
    assert plan.recommended.dense_km == 0
    assert plan.recommended.departure != planned
    assert "leave at" in explain(plan)


def test_explain_mentions_moderate_fog_when_no_dense_fog():
    pts = straight_route(8)
    fc = forecast(8, lambda i, h: MODERATE if 0 <= h <= 8 else CLEAR)
    plan = plan_trip(pts, fc, datetime(2026, 12, 18, 2, 0, tzinfo=IST), speed_kmh=40, now=NOW)

    assert plan.planned.dense_km == 0 and plan.planned.moderate_km > 0
    assert "moderate fog drops from 200 km to 0 km" in explain(plan)


def test_tie_breaks_toward_planned_time():
    pts = straight_route(2)
    planned = datetime(2026, 12, 18, 3, 0, tzinfo=IST)
    plan = plan_trip(pts, forecast(2, lambda i, h: CLEAR), planned, speed_kmh=40, now=NOW)
    assert plan.recommended is plan.planned


def test_latest_arrival_filters_candidates():
    pts = straight_route(8)
    fc = forecast(8, fog_between(0, 10))  # only daytime departures avoid fog
    planned = datetime(2026, 12, 17, 23, 0, tzinfo=IST)
    latest = datetime(2026, 12, 18, 9, 0, tzinfo=IST)

    plan = plan_trip(pts, fc, planned, speed_kmh=40, now=NOW, latest_arrival=latest)

    assert plan.recommended is not None
    assert plan.recommended.arrival <= latest


def test_no_recommendation_when_nothing_meets_latest_arrival():
    pts = straight_route(8)
    planned = datetime(2026, 12, 18, 2, 0, tzinfo=IST)
    latest = NOW + timedelta(hours=1)  # trip takes 5 h
    with pytest.raises(PlanError):  # latest arrival before planned departure is rejected outright
        plan_trip(pts, forecast(8, lambda i, h: CLEAR), planned, 40, now=NOW, latest_arrival=latest)

    planned = NOW
    plan = plan_trip(pts, forecast(8, lambda i, h: CLEAR), planned, 40, now=NOW, latest_arrival=NOW + timedelta(hours=2))
    assert plan.recommended is None
    assert "No departure" in explain(plan)


@pytest.mark.parametrize("kwargs, message", [
    ({"planned_departure": NOW - timedelta(hours=3)}, "past"),
    ({"planned_departure": NOW + timedelta(days=5)}, "forecast window"),
    ({"speed_kmh": 0}, "speed"),
    ({"planned_departure": datetime(2026, 12, 18, 2, 0)}, "timezone"),
])
def test_plan_rejects_bad_input(kwargs, message):
    args = {"points": straight_route(2), "forecast": forecast(2, lambda i, h: CLEAR),
            "planned_departure": NOW + timedelta(hours=1), "speed_kmh": 40, "now": NOW}
    args.update(kwargs)
    with pytest.raises(PlanError, match=message):
        plan_trip(**args)
