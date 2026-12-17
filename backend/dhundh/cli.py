"""Terminal front end for the fog engine. Times are entered and shown in IST.

    python -m dhundh plan --from Delhi --to Lucknow --via Agra --depart "2026-12-18 02:00"
    python -m dhundh replay            # Delhi -> Agra on the 16 Dec 2025 Mathura pile-up night
"""
from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime, timezone
from typing import Sequence

from .explain import explain, fmt_time, stretch_label
from .fog import FogLevel
from .http_client import UpstreamError
from .hubs import HUBS, Hub, find_hub, nearest_hub_label
from .planner import IST, PlanError, TripScore
from .service import DEFAULT_SPEED_KMH, PlanResult, TripRequest, plan_live, plan_replay

TIME_FORMAT = "%Y-%m-%d %H:%M"
REPLAY_DEFAULTS = {"origin": "Delhi", "destination": "Agra", "depart": "2025-12-16 00:00"}
LEVEL_MARK = {FogLevel.CLEAR: "clear   ", FogLevel.MODERATE: "MODERATE", FogLevel.DENSE: "DENSE   "}
LEVEL_BAR = {FogLevel.CLEAR: ".", FogLevel.MODERATE: "o", FogLevel.DENSE: "#"}


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.WARNING,
                        format="%(levelname)s %(name)s: %(message)s")
    try:
        req = TripRequest(
            origin=_hub_arg(args.origin),
            destination=_hub_arg(args.destination),
            via=tuple(_hub_arg(v) for v in args.via),
            departure=_ist_arg(args.depart, "--depart"),
            speed_kmh=args.speed,
            latest_arrival=_ist_arg(args.latest_arrival, "--latest-arrival") if args.latest_arrival else None,
        )
        if args.command == "replay":
            result = plan_replay(req, today=datetime.now(timezone.utc).date())
        else:
            result = plan_live(req, now=datetime.now(IST))
    except PlanError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except UpstreamError as exc:
        print(f"error: a data service failed: {exc}", file=sys.stderr)
        return 1

    _print_result(result)
    return 0


def _print_result(result: PlanResult) -> None:
    req, plan = result.request, result.plan
    planned, best = plan.planned, plan.recommended
    stops = " -> ".join(h.name for h in (req.origin, *req.via, req.destination))
    print(f"\n{stops}  ({result.distance_km:.0f} km by road, {len(planned.readings)} points)")
    if result.replay:
        print(f"REPLAY on archived forecasts, as seen at {_day_time(result.decision_time)}")
    print("Fog risk is a forecast, not a guarantee.\n")

    _print_card("YOUR PLAN", planned)
    if best is None:
        print("RECOMMENDED  none: no departure in the next 24 h meets the latest arrival time\n")
    elif best is planned:
        print("RECOMMENDED  keep your planned departure: it is already the least foggy option\n")
    else:
        _print_card("RECOMMENDED", best)

    print(">> " + explain(plan) + "\n")

    print("Route timeline (your plan)   . clear  o moderate  # dense")
    print("  " + "".join(LEVEL_BAR[r.level] for r in planned.readings))
    print(f"  {'km':>5}  {'near':<10} {'ETA':>8}  {'fog':<8}  {'vis m':>6} {'RH%':>4} {'T-Td':>5} {'wind':>5}")
    for r in planned.readings:
        w = r.weather
        spread = f"{w.temp_c - w.dew_point_c:.1f}" if w.temp_c is not None and w.dew_point_c is not None else "-"
        print(f"  {r.point.km_mid:>5.0f}  {(nearest_hub_label(r.point.lat, r.point.lon) or ''):<10} "
              f"{fmt_time(r.eta):>8}  {LEVEL_MARK[r.level]}  {_num(w.visibility_m, 0):>6} "
              f"{_num(w.humidity_pct, 0):>4} {spread:>5} {_num(w.wind_kmh, 1):>5}")

    print("\nCompare departures (dense km / moderate km)")
    for c in plan.candidates:
        mark = " <- recommended" if best is not None and c.departure == best.departure else ""
        print(f"  {fmt_time(c.departure):>8}  {c.dense_km:>4.0f} / {c.moderate_km:>4.0f} km  "
              f"{'#' * round(c.dense_km / 25)}{'o' * round(c.moderate_km / 25)}{mark}")
    if plan.skipped_outside_forecast:
        print(f"  ({plan.skipped_outside_forecast} later departures skipped: trip runs past the forecast)")
    print(f"\nComputed in {result.elapsed_s:.1f}s")


def _print_card(title: str, s: TripScore) -> None:
    print(f"{title:<12} depart {_day_time(s.departure)}  ->  arrive {_day_time(s.arrival)}")
    print(f"{'':<12} dense fog {s.dense_km:.0f} km, moderate {s.moderate_km:.0f} km, risk score {s.risk:g}")
    if s.worst_stretch:
        w = s.worst_stretch
        print(f"{'':<12} worst stretch: {stretch_label(s, w)} ({w.km:.0f} km), "
              f"{fmt_time(w.first_eta)}–{fmt_time(w.last_eta)}")
    print()


def _day_time(t: datetime) -> str:
    return f"{t.astimezone(IST).strftime('%a %d %b')} {fmt_time(t)}"


def _num(value: float | None, digits: int) -> str:
    return "-" if value is None else f"{value:.{digits}f}"


def _hub_arg(name: str) -> Hub:
    hub = find_hub(name)
    if hub is None:
        raise PlanError(f"unknown city {name!r}; choose from: {', '.join(h.name for h in HUBS)}")
    return hub


def _ist_arg(value: str, flag: str) -> datetime:
    try:
        return datetime.strptime(value, TIME_FORMAT).replace(tzinfo=IST)
    except ValueError:
        raise PlanError(f"{flag} must look like 2026-12-18 02:00 (IST)") from None


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="dhundh", description="Fog-aware truck departure planner")
    sub = parser.add_subparsers(dest="command", required=True)

    plan = sub.add_parser("plan", help="score a trip on the live forecast and recommend a departure")
    _trip_args(plan, required=True)

    replay = sub.add_parser("replay", help="score a past night on archived forecasts")
    _trip_args(replay, required=False)
    replay.set_defaults(**REPLAY_DEFAULTS)
    return parser


def _trip_args(p: argparse.ArgumentParser, required: bool) -> None:
    p.add_argument("--from", dest="origin", required=required, help="origin hub, e.g. Delhi")
    p.add_argument("--to", dest="destination", required=required, help="destination hub, e.g. Lucknow")
    p.add_argument("--via", action="append", default=[], help="hub to route through; repeatable")
    p.add_argument("--depart", required=required, help='departure in IST, "YYYY-MM-DD HH:MM"')
    p.add_argument("--speed", type=float, default=DEFAULT_SPEED_KMH, help="average speed km/h (default 40)")
    p.add_argument("--latest-arrival", help='optional latest arrival in IST, "YYYY-MM-DD HH:MM"')
    p.add_argument("-v", "--verbose", action="store_true")
