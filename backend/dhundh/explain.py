"""One plain-English sentence describing a fog plan (template version of the should-have)."""
from __future__ import annotations

from datetime import datetime

from .hubs import nearest_hub_label
from .planner import IST, Plan, Stretch, TripScore


def fmt_time(t: datetime) -> str:
    return t.astimezone(IST).strftime("%I:%M %p").lstrip("0")


def stretch_label(score: TripScore, stretch: Stretch) -> str:
    """'Agra–Etawah' style label from the hubs nearest the stretch ends."""
    names: list[str] = []
    for idx in (stretch.first_index, stretch.last_index):
        p = score.readings[idx].point
        name = nearest_hub_label(p.lat, p.lon)
        if name and name not in names:
            names.append(name)
    if names:
        return "–".join(names)
    return f"km {stretch.km_start:.0f}–{stretch.km_end:.0f}"


def explain(plan: Plan) -> str:
    planned, best = plan.planned, plan.recommended
    if best is None:
        return "No departure in the next 24 hours meets the latest arrival time."
    if planned.risk == 0:
        return f"No fog expected on this route if you leave at {fmt_time(planned.departure)}."

    worst = planned.worst_stretch
    where = ""
    if worst is not None:
        where = (f"Fog is thickest near {stretch_label(planned, worst)} "
                 f"between {fmt_time(worst.first_eta)} and {fmt_time(worst.last_eta)}, so ")
    if best is planned or best.departure == planned.departure:
        action = f"your planned {fmt_time(planned.departure)} departure is already the least foggy option."
    elif planned.dense_km > best.dense_km:
        action = (f"leave at {fmt_time(best.departure)}: dense fog drops from "
                  f"{planned.dense_km:.0f} km to {best.dense_km:.0f} km.")
    else:
        action = (f"leave at {fmt_time(best.departure)}: moderate fog drops from "
                  f"{planned.moderate_km:.0f} km to {best.moderate_km:.0f} km.")
    return (where + action) if where else action[0].upper() + action[1:]
