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

Times are IST. Cities come from the fog-belt hub list in `dhundh/hubs.py`.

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

## AWS

Use the `dhundh` AWS CLI profile (region `ap-south-1`) for all deploys: `--profile dhundh`.
