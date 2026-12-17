"""Lambda handler + API layer, with OSRM and Open-Meteo faked out."""
import json
from datetime import datetime, timedelta, timezone

import pytest

from dhundh import handler, service
from dhundh.api import RequestError, parse_trip_request
from dhundh.http_client import UpstreamError
from dhundh.planner import IST
from dhundh.service import TripRequest, plan_replay, replay_decision_time
from dhundh.hubs import find_hub

ROUTE = {"code": "Ok", "routes": [{"distance": 100000, "geometry": {
    "coordinates": [[77.209, 28.614], [77.6, 28.2], [78.008, 27.177]]}}]}


def fake_fetch(url):
    if "project-osrm" in url:
        return ROUTE
    n = len(url.split("latitude=")[1].split("&")[0].split("%2C"))
    start = int(datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0).timestamp()) - 3 * 86400
    times = [start + 3600 * h for h in range(24 * 8)]
    hourly = {"time": times, "visibility": [8000.0] * len(times), "relative_humidity_2m": [60] * len(times),
              "wind_speed_10m": [12] * len(times), "temperature_2m": [15] * len(times),
              "dew_point_2m": [5] * len(times)}
    return [{"hourly": hourly}] * n


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    monkeypatch.setattr(service, "get_json", fake_fetch)


def call(route_key, body=None, raw=None):
    event = {"routeKey": route_key, "body": raw if raw is not None else json.dumps(body)}
    resp = handler.lambda_handler(event, None)
    return resp["statusCode"], resp["headers"]["Content-Type"], json.loads(resp["body"])


def tomorrow_2am() -> str:
    t = (datetime.now(IST) + timedelta(days=1)).replace(hour=2, minute=0, second=0, microsecond=0)
    return t.strftime("%Y-%m-%dT%H:%M")


def test_get_hubs():
    status, _, body = call("GET /hubs")
    assert status == 200
    assert any(h["name"] == "Lucknow" for h in body["hubs"])


def test_post_plan_returns_plan_json():
    status, ctype, body = call("POST /plan", {"from": "Delhi", "to": "Agra", "depart": tomorrow_2am()})
    assert status == 200 and ctype == "application/json"
    assert body["mode"] == "live"
    assert body["stops"] == ["Delhi", "Agra"]
    assert body["planned"]["denseKm"] == 0
    assert body["recommendedIsPlanned"] is True
    assert body["route"][0] == [28.614, 77.209]
    assert body["planned"]["points"][0]["level"] == "clear"
    assert len(body["candidates"]) == 48
    assert body["disclaimer"]


@pytest.mark.parametrize("body, detail", [
    ({"from": "Delhi", "to": "Gotham", "depart": "2026-12-18T02:00"}, "unknown city"),
    ({"from": "Delhi", "to": "Agra"}, "depart"),
    ({"from": "Delhi", "to": "Agra", "depart": "tonight"}, "ISO 8601"),
    ({"from": "Delhi", "to": "Agra", "depart": "2026-12-18T02:00", "speedKmh": "fast"}, "speedKmh"),
    ({"from": "Delhi", "to": "Delhi", "depart": "2026-12-18T02:00"}, "different"),
    ([1, 2], "JSON object"),
])
def test_post_plan_bad_input_is_400_problem_json(body, detail):
    status, ctype, problem = call("POST /plan", body)
    assert status == 400
    assert ctype == "application/problem+json"
    assert detail in problem["detail"]


def test_malformed_json_is_400():
    status, _, problem = call("POST /plan", raw="{not json")
    assert status == 400 and "valid JSON" in problem["detail"]


def test_unknown_route_is_404():
    assert call("DELETE /plan")[0] == 404


def test_upstream_failure_is_502_without_internal_detail(monkeypatch):
    def broken(url):
        raise UpstreamError("router.project-osrm.org unreachable: secret internals")
    monkeypatch.setattr(service, "get_json", broken)
    status, _, problem = call("POST /plan", {"from": "Delhi", "to": "Agra", "depart": tomorrow_2am()})
    assert status == 502
    assert "secret" not in problem["detail"]


def test_unexpected_error_is_generic_500(monkeypatch):
    def boom(*a, **k):
        raise KeyError("bug")
    monkeypatch.setattr(handler, "plan_live", boom)
    status, _, problem = call("POST /plan", {"from": "Delhi", "to": "Agra", "depart": tomorrow_2am()})
    assert status == 500 and problem["detail"] == "Something went wrong on our side."


def test_parse_trip_request_defaults_to_ist_and_accepts_offsets():
    req = parse_trip_request({"from": "delhi", "to": "AGRA", "depart": "2026-12-18T02:00", "via": ["Noida"]})
    assert req.departure.utcoffset() == timedelta(hours=5, minutes=30)
    assert [h.name for h in req.via] == ["Noida"]
    req = parse_trip_request({"from": "Delhi", "to": "Agra", "depart": "2026-12-17T20:30+00:00"})
    assert req.departure.astimezone(IST).hour == 2


def test_parse_trip_request_rejects_too_many_via():
    with pytest.raises(RequestError):
        parse_trip_request({"from": "Delhi", "to": "Agra", "depart": "2026-12-18T02:00",
                            "via": ["Noida"] * 5})


@pytest.mark.parametrize("departure, decision", [
    (datetime(2025, 12, 16, 0, 0, tzinfo=IST), datetime(2025, 12, 15, 18, 0, tzinfo=IST)),
    (datetime(2025, 12, 15, 22, 0, tzinfo=IST), datetime(2025, 12, 15, 18, 0, tzinfo=IST)),
    (datetime(2025, 12, 15, 18, 0, tzinfo=IST), datetime(2025, 12, 15, 18, 0, tzinfo=IST)),
])
def test_replay_decision_time_is_6pm_evening_before(departure, decision):
    assert replay_decision_time(departure) == decision


def test_replay_rejects_recent_dates():
    req = TripRequest(find_hub("Delhi"), find_hub("Agra"), datetime.now(IST))
    with pytest.raises(service.PlanError, match="days in the past"):
        plan_replay(req, today=datetime.now(timezone.utc).date(), fetch=fake_fetch)
