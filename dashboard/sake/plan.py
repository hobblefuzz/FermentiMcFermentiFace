"""Recipe plans as stored in templates and batches (JSON-friendly dicts).

A plan holds shares in percent plus the batch size; `compute()` turns it into
grams and millilitres with the tested functions in recipe.py. Templates and
batches store the same structure; a batch additionally freezes the computed
amounts when it is started.
"""

from __future__ import annotations

import copy
import math

from . import recipe as R
from . import schedule as S
from . import water as W

ADDITION_BASES = ("water_total", "water_stage", "rice_total", "fixed")

# Warning limits of the measurements, factory defaults (0 = off, except the
# Baumé threshold). ΔBé: Hiroshima prefecture guide values (spreadsheet).
# Molality: Hakutsuru, JP2021136898A — the yeast reaches its limit at about
# 4.99 mol/kg; plan to end at 0.9–1.0 × that. A plan carries its own copy
# (plan["process"]); a batch's settings can override them.
WARN_DEFAULTS = {"stall_below": 0.2, "stall_only_above_be": 1.0, "fast_above": 0.7,
                 "molality_warn": 4.5, "molality_limit": 5.0}
WARN_RANGE = {"stall_below": (0.0, 20.0), "stall_only_above_be": (-20.0, 20.0), "fast_above": (0.0, 20.0),
              "molality_warn": (0.0, 20.0), "molality_limit": (0.0, 20.0)}
MDAY_RANGE = (-40.0, 120.0)
# end of the fermentation (plan["process"]), a batch's settings can override it too:
# "target" = Baumé reaches the target (from the target SMV); "done" = the forecast
# drop falls below done_below °Bé/day. end_follows_forecast: the end step (pressing)
# in the schedule moves with the forecast.
END_CRITERIA = ("target", "done")
COURSE_DEFAULTS = {"end_criterion": "target", "done_below": 0.1, "end_follows_forecast": False}
DONE_RANGE = (0.01, 5.0)
OVERRIDES = {**WARN_DEFAULTS, **COURSE_DEFAULTS}       # what a batch may set for itself

# The spreadsheet "Rezept_Vorlage_v5" as a template.
DEFAULT_PLAN = {
    "size": {"mode": "vessel", "vessel_l": 10.5, "rice_pct_of_vessel": 100 / 3, "rice_g": 3500.0},
    "koji_pct": 25.0,
    "water_pct": 130.0,
    "stages": [
        {"name": "Moto", "day": 0, "rice_pct": 9, "koji_pct": 10, "water_pct": 8},
        {"name": "Hatsuzoe", "day": 8, "rice_pct": 15, "koji_pct": 20, "water_pct": 14},
        {"name": "Nakazoe", "day": 10, "rice_pct": 30, "koji_pct": 30, "water_pct": 28},
        {"name": "Tomezoe", "day": 11, "rice_pct": 46, "koji_pct": 40, "water_pct": 50},
    ],
    "tome_stage": "Tomezoe",          # moromi day 1 = the day of this stage
    "additions": [
        {"name": "Lactic acid 88 %", "dose": 0.484, "basis": "water_total", "unit": "g", "stage": "Moto"},
        {"name": "Epsom salt MgSO4·7H2O", "dose": 0.075, "basis": "water_total", "unit": "g", "stage": "Moto"},
        {"name": "Yeast nutrient", "dose": 0.55, "basis": "water_total", "unit": "g", "stage": "Moto"},
    ],
    "yeast": {"factor": 4.0, "cells_per_g": 1e10, "stage": "Moto"},
    "targets": {"smv": 5.0, "abv": 17.0},
    # Planning, not a target: pressing follows the fermentation. Counted from
    # the Tomezoe stage, so a late Tomezoe shifts it (spreadsheet: 22 days).
    "schedule": {"press_after_tome": 22.0},
    # Expected genshu in % of water + koji × 1.2 + kakemai × 1.4 (sake/pressing.py)
    # and the ABV it is diluted to for bottling (spreadsheet "Kostenkalkulation").
    "yield": {"pct": 50.0, "bottling_abv": 16.0},
    "analysis": {"bound_water_pct": 35.0},
    # How the batch runs: the name of its last step (pressing, filtering, …),
    # the moromi day from which the forecast uses the measurements, and the
    # warning limits a batch of this plan starts with.
    "process": {"end_name": "Pressing", "forecast_from_mday": 0.0, **COURSE_DEFAULTS, **WARN_DEFAULTS},
    # Rice handling: guide values and the expected weight gain over the dry
    # input per stage in % (spreadsheet sheet "Reis", Koro sushi rice).
    "rice": {"soak_h": 5.0, "steam_min": 50.0,
             "soaked": 30.0, "steamed": 40.0, "dekoji": 20.0, "dried": 18.0,
             "kin_g_per_kg": 0.0},                # koji-kin per kg koji rice (0: not planned)
    # inventory items the plan takes (uids in inventory_api.py; another
    # dashboard has other items: then only names count)
    "links": {"koji_rice": None, "kakemai": None, "koji_kin": None, "yeast": None},
    # reference course the batch is compared with (id in brewing.db, sake/reference.py)
    "reference": None,
    # brewing-water blend from the water calculator (sake/water.py); its salts are additions
    "water": None,
    "notes": "",
}

# Starting points for a new template or batch ("Start from"): copied when
# created, never stored as such. "empty" has no stages, additions or tasks.
MAKGEOLLI_TASKS = [
    {"anchor": "Start", "offset": 0, "temp": "≤ 25 °C",
     "name": "Wash and soak the rice, steam it, let it cool to 25 °C at most."},
    {"anchor": "Start", "offset": 0, "temp": "22–25 °C", "amounts": "stage", "action": "addition",
     "name": "Mix the cooled rice with the nuruk and the water well; cover with a cloth.",
     "note": "The nuruk brings the enzymes and the yeast."},
    {"anchor": "Start", "offset": 1, "temp": "22–25 °C", "name": "Days 1–3: stir twice a day."},
    {"anchor": "Start", "offset": 3, "temp": "20–24 °C", "name": "Stop stirring; let it ferment, covered."},
    {"anchor": "press", "offset": -1, "temp": "",
     "name": "Taste: the sweetness should be gone and the bubbling almost over."},
    {"anchor": "press", "offset": 0, "temp": "", "action": "press",
     "name": "Filtering: pour the mash through a fine cloth and squeeze it out."},
    {"anchor": "press", "offset": 0, "temp": "≤ 4 °C", "action": "step:bottling",
     "name": "Dilute to the bottling ABV, bottle, keep cold.",
     "note": "Unpasteurised makgeolli keeps fermenting: leave headspace, drink within a few weeks."},
]
EXAMPLES = {
    "empty": {"name": "", "label": "Empty",
              "plan": {"stages": [], "additions": [], "tasks": [], "yeast": {"factor": 0.0}}},
    "sokujo": {"name": "Sake – Sokujo", "label": "Example: Sake – Sokujo",
               "plan": {}},                               # DEFAULT_PLAN with DEFAULT_TASKS
    "makgeolli": {"name": "Makgeolli – single stage", "label": "Example: Makgeolli – single stage", "plan": {
        "size": {"mode": "rice", "vessel_l": 5.0, "rice_pct_of_vessel": 20.0, "rice_g": 1000.0},
        "koji_pct": 0.0, "water_pct": 150.0,
        "stages": [{"name": "Start", "day": 0, "rice_pct": 100, "koji_pct": 100, "water_pct": 100}],
        "tome_stage": "Start",
        "additions": [{"name": "Nuruk", "dose": 100, "basis": "rice_total", "unit": "g", "stage": "Start",
                       "grain": True}],
        "yeast": {"factor": 0.0, "stage": "Start"},
        "targets": {"smv": 0.0, "abv": 14.0},
        "schedule": {"press_after_tome": 10.0},
        "yield": {"pct": 60.0, "bottling_abv": 6.0},
        "process": {"end_name": "Filtering", "forecast_from_mday": 1.0, "end_criterion": "done",
                    "done_below": 0.1, "end_follows_forecast": True, "fast_above": 0.0},
        "tasks": MAKGEOLLI_TASKS,
        "notes": "Example: single-stage makgeolli with nuruk (no koji rice, no dry yeast). "
                 "Ends when the fermentation is done; filtering follows the forecast.",
    }},
}


def example(key: str) -> dict | None:
    """A normalized copy of a starting point (EXAMPLES), None for an unknown key."""
    e = EXAMPLES.get(key)
    return None if e is None else normalize(copy.deepcopy(e["plan"]))


_STAGE_KEYS = ("rice_pct", "koji_pct", "water_pct")


def _f(v, default):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def flag(v) -> bool:
    """A switch from JSON or a form: true, 1, "1", "true", "on", "yes"."""
    return v is True or (not isinstance(v, bool) and str(v).strip().lower() in ("1", "1.0", "true", "on", "yes"))


def end_criterion(v, default: str = "target") -> str:
    return v if v in END_CRITERIA else default


def done_below(v, default: float = COURSE_DEFAULTS["done_below"]) -> float:
    v = _f(v, default)
    return min(max(v if math.isfinite(v) else default, DONE_RANGE[0]), DONE_RANGE[1])


def normalize(plan: dict | None) -> dict:
    """A complete, type-clean copy of a plan; missing parts come from DEFAULT_PLAN."""
    p = copy.deepcopy(plan or {})
    d = DEFAULT_PLAN
    out = {}

    size = {**d["size"], **(p.get("size") or {})}
    out["size"] = {
        "mode": "rice" if size.get("mode") == "rice" else "vessel",
        "vessel_l": max(0.0, _f(size.get("vessel_l"), d["size"]["vessel_l"])),
        "rice_pct_of_vessel": max(0.0, _f(size.get("rice_pct_of_vessel"), d["size"]["rice_pct_of_vessel"])),
        "rice_g": max(0.0, _f(size.get("rice_g"), d["size"]["rice_g"])),
    }
    out["koji_pct"] = _f(p.get("koji_pct"), d["koji_pct"])
    out["water_pct"] = _f(p.get("water_pct"), d["water_pct"])

    stages, seen = [], set()
    for i, s in enumerate(p.get("stages") if p.get("stages") is not None else d["stages"]):
        name = str(s.get("name") or "").strip() or f"Stage {i + 1}"
        base, n = name, 2
        while name in seen:                       # names must be unique
            name, n = f"{base} ({n})", n + 1
        seen.add(name)
        st = {"name": name, "day": _f(s.get("day"), 0.0)}
        for k in _STAGE_KEYS:
            st[k] = _f(s.get(k), 0.0)
        stages.append(st)
    out["stages"] = stages
    names = [s["name"] for s in stages]

    tome = p.get("tome_stage", d["tome_stage"])
    out["tome_stage"] = tome if tome in names else (names[-1] if names else None)

    adds = []
    for a in p.get("additions") if p.get("additions") is not None else d["additions"]:
        basis = a.get("basis") if a.get("basis") in ADDITION_BASES else "water_total"
        stage = a.get("stage") if a.get("stage") in names else (names[0] if names else None)
        adds.append({"name": str(a.get("name") or "").strip() or "Addition",
                     "dose": _f(a.get("dose"), 0.0), "basis": basis,
                     "unit": str(a.get("unit") or "g"), "stage": stage,
                     "grain": flag(a.get("grain")),        # counts as grain (dry mass), e.g. nuruk
                     "item": link(a.get("item"))})          # the inventory item it is taken from
    out["additions"] = adds

    sched = dict(p.get("schedule") or {})
    old = (p.get("targets") or {}).get("press_day")      # plans before 2026-12: press day as a target
    if "press_after_tome" not in sched and old is not None:
        tome_day = next((s["day"] for s in stages if s["name"] == out["tome_stage"]), 0.0)
        sched["press_after_tome"] = max(0.0, _f(old, 0.0) - tome_day)
    p["schedule"] = sched
    out["process"] = _process(p, stages, out["tome_stage"])
    for group in ("yeast", "targets", "analysis", "rice", "schedule", "yield"):
        g = {**d[group], **(p.get(group) or {})}
        out[group] = {k: (g[k] if k == "stage" else _f(g[k], d[group][k])) for k in d[group]}
    if out["yeast"]["stage"] not in names:
        out["yeast"]["stage"] = names[0] if names else None
    links = p.get("links") if isinstance(p.get("links"), dict) else {}
    out["links"] = {k: link(links.get(k)) for k in d["links"]}
    out["notes"] = str(p.get("notes") or "")
    out["reference"] = ref_id(p.get("reference"))
    out["water"] = W.clean_plan_water(p.get("water"))
    # brewing schedule: tasks hung on start / a stage / pressing (sake/schedule.py)
    out["tasks"] = S.normalize_tasks(p.get("tasks"), names)
    return out


def _process(p: dict, stages: list[dict], tome: str | None) -> dict:
    d = DEFAULT_PLAN["process"]
    g = dict(p.get("process") or {})
    old = (p.get("analysis") or {}).get("regression_from_day")   # plans before 2026-12-15: days after the start
    if "forecast_from_mday" not in g and old is not None:
        tome_day = next((s["day"] for s in stages if s["name"] == tome), 0.0)
        g["forecast_from_mday"] = _f(old, 0.0) - tome_day + 1
    out = {"end_name": str(g.get("end_name") or "").strip()[:30] or d["end_name"],
           "forecast_from_mday": d["forecast_from_mday"]}
    v = _f(g.get("forecast_from_mday"), d["forecast_from_mday"])
    if math.isfinite(v):
        out["forecast_from_mday"] = min(max(v, MDAY_RANGE[0]), MDAY_RANGE[1])
    out["end_criterion"] = end_criterion(g.get("end_criterion"))
    out["done_below"] = done_below(g.get("done_below"))
    out["end_follows_forecast"] = flag(g.get("end_follows_forecast"))
    for k, (lo, hi) in WARN_RANGE.items():
        v = _f(g.get(k), d[k])
        out[k] = min(max(v if math.isfinite(v) else d[k], lo), hi)
    return out


def limits(plan: dict) -> dict:
    """The warning limits of a plan."""
    return {k: plan["process"][k] for k in WARN_DEFAULTS}


GRAIN_UNITS = {"g": 1.0, "kg": 1000.0}


def grain_g(amount, unit) -> float | None:
    """An amount in g or kg as grams; None for other units."""
    f = GRAIN_UNITS.get(str(unit or "").strip().lower())
    return None if f is None or amount is None else float(amount) * f


def grain_total_g(plan: dict, items) -> float:
    """Grams of grain among additions [{name, amount, unit}]: those the plan
    marks as grain (by name, case and spaces ignored), in g or kg."""
    names = {a["name"].strip().lower() for a in plan["additions"] if a.get("grain")}
    return sum(grain_g(x.get("amount"), x.get("unit")) or 0.0 for x in items or []
               if str(x.get("name") or "").strip().lower() in names)


def course(plan: dict) -> dict:
    """The end of the fermentation of a plan: criterion, done_below, end_follows_forecast."""
    return {k: plan["process"][k] for k in COURSE_DEFAULTS}


def link(v) -> str | None:
    """An inventory item uid, else None."""
    return str(v).strip()[:40] or None if isinstance(v, str) else None


def ref_id(v) -> int | None:
    """A reference id (positive integer), else None."""
    if isinstance(v, bool):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return int(x) if x.is_integer() and x > 0 else None


def press_day(plan: dict, tome_day: float | None = None) -> float | None:
    """Planned pressing day (days after the start): Tomezoe + the planned
    moromi duration; tome_day overrides the planned day of the Tomezoe stage."""
    if tome_day is None:
        tome_day = next((s["day"] for s in plan["stages"] if s["name"] == plan["tome_stage"]), None)
    return None if tome_day is None else tome_day + plan["schedule"]["press_after_tome"]


def rice_g(plan: dict) -> float:
    s = plan["size"]
    if s["mode"] == "rice":
        return s["rice_g"]
    return s["vessel_l"] * s["rice_pct_of_vessel"] / 100 * 1000


def compute(plan: dict) -> dict:
    """Amounts in g / ml for a normalized plan."""
    p = normalize(plan)
    rp = R.Plan(rice_g(p) / 1000, p["koji_pct"], p["water_pct"],
                [R.Stage(s["name"], s["rice_pct"], s["koji_pct"], s["water_pct"]) for s in p["stages"]])
    pa = R.amounts(rp)
    problems = list(pa.problems)
    if pa.rice_kg <= 0:
        problems.append("no rice: set the vessel size or the rice amount")
    if not p["stages"]:
        problems.append("no stages")

    adds = []
    for a in p["additions"]:
        spec = R.AdditionSpec(a["name"], a["dose"], a["basis"], a["unit"], a["stage"] or "")
        try:
            amount = R.addition_amount(spec, pa)
        except ValueError as e:
            problems.append(f"{a['name']}: {e}")
            amount = None
        if a["grain"] and amount is not None and grain_g(amount, a["unit"]) is None:
            problems.append(f"{a['name']}: counts as grain only in g or kg")
        adds.append({**a, "amount": amount})

    cells = R.yeast_cells(pa.rice_kg, p["yeast"]["factor"])
    stages = []
    for s, st in zip(p["stages"], pa.stages):
        stages.append({
            "name": s["name"], "day": s["day"],
            "rice_g": st.rice_kg * 1000, "koji_g": st.koji_kg * 1000,
            "kakemai_g": st.kakemai_kg * 1000, "kakemai_pct": st.kakemai_pct,
            "water_ml": st.water_l * 1000,
            "koji_buai": st.koji_buai, "kumimizu": st.kumimizu,
        })
    return {
        "rice_g": pa.rice_kg * 1000, "koji_g": pa.koji_kg * 1000,
        "kakemai_g": pa.kakemai_kg * 1000, "water_ml": pa.water_l * 1000,
        "stages": stages,
        "sums": {
            "rice_pct": sum(s["rice_pct"] for s in p["stages"]),
            "koji_pct": sum(s["koji_pct"] for s in p["stages"]),
            "kakemai_pct": sum(st.kakemai_pct for st in pa.stages),
            "water_pct": sum(s["water_pct"] for s in p["stages"]),
        },
        "additions": adds,
        "grain_g": grain_total_g(p, adds),            # additions that count as grain (dry)
        "yeast": {"cells": cells, "dry_g": R.yeast_grams(cells, p["yeast"]["cells_per_g"])},
        "koji_kin_g": pa.koji_kg * p["rice"]["kin_g_per_kg"],
        "target_baume": -p["targets"]["smv"] / 10,
        "press_day": press_day(p),
        "problems": problems,
    }
