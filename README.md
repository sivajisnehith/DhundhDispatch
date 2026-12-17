# DhundhDispatch

Fog-aware truck dispatch planner for North India's winter fog belt. Enter a trip; it checks the
hourly fog forecast at every 25 km of the route, at the hour the truck will be there, and recommends
the least foggy departure in the next 24 hours.

**forecast + route + clock = best time to leave.** Fog risk is a forecast, never a guarantee.

## Fog engine (`backend/`)

Python 3.10+, standard library only (no install needed to run).

```bash
cd backend
python -m dhundh plan --from Delhi --to Lucknow --depart "2026-12-18 02:00"
python -m dhundh plan --from Ludhiana --to Delhi --depart "2026-12-18 05:00" --speed 45 --latest-arrival "2026-12-18 16:00"
```

Times are IST. Cities come from the fog-belt hub list in `dhundh/hubs.py`. Add `--via Agra`
(repeatable) to force the route through a hub.

Replay a past night on archived forecasts (default: Delhi → Agra, 16 Dec 2025, the Mathura
Yamuna Expressway pile-up night), as the dispatcher would have seen it at 6 PM the evening before:

```bash
python -m dhundh replay
python -m dhundh replay --from Delhi --to Agra --depart "2025-12-16 02:00"
```

How it works:
1. Driving route from the public OSRM server, split into 25 km stretches (`route.py`, `geo.py`).
2. One batched Open-Meteo call fetches 3 days of hourly visibility, humidity, wind, temperature and
   dew point for every stretch (`weather.py`).
3. Each stretch is scored clear / moderate / dense: the worse of forecast visibility (IMD bands)
   and a radiation-fog rule (`fog.py`).
4. Risk = dense km + 0.3 × moderate km. All 48 half-hour departures in the next 24 h are scored
   with no further API calls; the lowest risk wins, ties go to the planned time (`planner.py`).

Tests (no network):

```bash
cd backend
python -m pytest -q
```

## HTTP API (AWS Lambda)

`dhundh/handler.py` serves an API Gateway HTTP API; `backend/template.yaml` defines the API,
Lambda (Python 3.12) and DynamoDB tables. Errors are RFC 9457 `application/problem+json`.

| Route | Body |
|---|---|
| `GET /hubs` | – |
| `POST /plan` | `{"from": "Delhi", "to": "Lucknow", "via": ["Agra"], "depart": "2026-12-18T02:00", "speedKmh": 40, "latestArrival": null}` |
| `POST /replay` | same body, with a past `depart` (at least 3 days ago) |

Times without an offset are IST.

Deploy (plain AWS CLI, no SAM CLI needed):

```bash
cd backend
aws cloudformation package --template-file template.yaml --s3-bucket <bucket> --output-template-file packaged.yaml --profile dhundh
aws cloudformation deploy --template-file packaged.yaml --stack-name dhundh --capabilities CAPABILITY_IAM --profile dhundh
```
