"""Parsing and failure handling for the two external APIs, with no real network."""
import io
import urllib.error

import pytest

from dhundh import http_client
from dhundh.geo import RoutePoint
from dhundh.http_client import UpstreamError, get_json
from dhundh.route import RouteNotFound, fetch_route
from dhundh.weather import fetch_forecast, parse_open_meteo

POINT = RoutePoint(0, 27.0, 78.0, 12.5, 25, 0, 25)


def om_location(times, vis):
    n = len(times)
    return {"hourly": {"time": times, "visibility": vis, "relative_humidity_2m": [90] * n,
                       "wind_speed_10m": [5] * n, "temperature_2m": [10] * n, "dew_point_2m": [9] * n}}


def test_parse_open_meteo_handles_single_location_dict():
    fc = parse_open_meteo(om_location([3600], [150.0]), expected_points=1)
    assert len(fc) == 1


def test_parse_open_meteo_keeps_missing_values_as_none():
    fc = parse_open_meteo([om_location([0, 3600], [None, 300.0])], expected_points=1)
    from datetime import datetime, timezone
    assert fc.at(0, datetime(1970, 1, 1, 0, 0, tzinfo=timezone.utc)).visibility_m is None
    assert fc.at(0, datetime(1970, 1, 1, 1, 10, tzinfo=timezone.utc)).visibility_m == 300.0


@pytest.mark.parametrize("payload", [
    {"error": True, "reason": "bad"},
    [om_location([0], [1.0])] * 2,               # wrong location count
    [{"hourly": {"time": [0, 1], "visibility": [1.0]}}],  # mismatched lengths
    [{"nope": 1}],
])
def test_parse_open_meteo_rejects_bad_payloads(payload):
    with pytest.raises(UpstreamError):
        parse_open_meteo(payload, expected_points=1)


def test_fetch_forecast_makes_one_batched_call():
    urls = []

    def fake_fetch(url):
        urls.append(url)
        return [om_location([0], [1.0])] * 3

    fetch_forecast([POINT, POINT, POINT], fetch=fake_fetch)
    assert len(urls) == 1
    assert "latitude=27.0000%2C27.0000%2C27.0000" in urls[0]


def test_fetch_route_parses_osrm():
    data = {"code": "Ok", "routes": [{"distance": 493000, "geometry": {"coordinates": [[77, 28], [80, 26]]}}]}
    route = fetch_route([(28, 77), (26, 80)], fetch=lambda url: data)
    assert route.distance_km == 493
    assert route.coords_lonlat == [[77, 28], [80, 26]]


def test_fetch_route_no_route():
    with pytest.raises(RouteNotFound):
        fetch_route([(28, 77), (26, 80)], fetch=lambda url: {"code": "NoRoute", "routes": []})


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_get_json_retries_503_then_succeeds(monkeypatch):
    calls = []

    def fake_urlopen(request, timeout):
        calls.append(timeout)
        if len(calls) < 3:
            raise urllib.error.HTTPError(request.full_url, 503, "busy", {}, None)
        return FakeResponse(b'{"ok": 1}')

    monkeypatch.setattr(http_client.urllib.request, "urlopen", fake_urlopen)
    assert get_json("https://example.test/x", sleep=lambda s: None) == {"ok": 1}
    assert len(calls) == 3


def test_get_json_does_not_retry_400(monkeypatch):
    calls = []

    def fake_urlopen(request, timeout):
        calls.append(1)
        raise urllib.error.HTTPError(request.full_url, 400, "bad", {}, None)

    monkeypatch.setattr(http_client.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(UpstreamError, match="HTTP 400"):
        get_json("https://example.test/x", sleep=lambda s: None)
    assert len(calls) == 1


def test_get_json_gives_up_after_max_attempts(monkeypatch):
    def fake_urlopen(request, timeout):
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr(http_client.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(UpstreamError, match="after 3 attempts"):
        get_json("https://example.test/x", sleep=lambda s: None)
