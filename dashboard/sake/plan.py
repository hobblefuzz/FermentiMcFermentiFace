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

# what an addition's target refers to: per L of all water / of a stage's
# water, per kg of all rice / of a stage's rice, cells per kg of all rice
# (yeast: the pitch rate, with the yeast's cells per g or ml), a fixed amount
ADDITION_BASES = ("water_total", "water_stage", "rice_total", "rice_stage", "cells_rice", "fixed")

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
# drop falls below done_below °Bé/day. end_follows_forecast: the stage of the
# pressing (the end step) in the schedule moves with the forecast.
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
        # steps: stages without rice and water; the task that logs the pressing
        # makes its stage the end step (spreadsheet: 22 days after Tomezoe)
        {"name": "Pressing", "day": 33, "rice_pct": 0, "koji_pct": 0, "water_pct": 0},
        {"name": "Pasteurisation", "day": 47, "rice_pct": 0, "koji_pct": 0, "water_pct": 0},
        {"name": "Maturation", "day": 47, "rice_pct": 0, "koji_pct": 0, "water_pct": 0},
        {"name": "Bottling", "day": 89, "rice_pct": 0, "koji_pct": 0, "water_pct": 0},
    ],
    "tome_stage": "Tomezoe",          # moromi day 1 = the day of this stage
    # added by tasks of the schedule (sake/schedule.py DEFAULT_TASKS: "add:<id>")
    "additions": [
        {"id": "lactic", "name": "Lactic acid 88 %", "dose": 0.484, "basis": "water_total", "unit": "g"},
        {"id": "epsom", "name": "Epsom salt MgSO4·7H2O", "dose": 0.075, "basis": "water_total", "unit": "g"},
        {"id": "nutrient", "name": "Yeast nutrient", "dose": 0.55, "basis": "water_total", "unit": "g"},
        # the spreadsheet: pitch factor 4 × the Kyokai standard (sake/recipe.py PITCH_STANDARD)
        {"id": "yeast", "name": "Dry yeast", "dose": 4 * R.PITCH_STANDARD, "basis": "cells_rice", "unit": "g",
         "cells_per_unit": 1e10},
    ],
    "targets": {"smv": 5.0, "abv": 17.0},
    # Expected genshu in % of water + koji × 1.2 + kakemai × 1.4 (sake/pressing.py)
    # and the ABV it is diluted to for bottling (spreadsheet "Kostenkalkulation").
    "yield": {"pct": 50.0, "bottling_abv": 16.0},
    "analysis": {"bound_water_pct": 35.0},
    # How the batch runs: the moromi day from which the forecast uses the
    # measurements, the end of the fermentation and the warning limits a batch
    # of this plan starts with. (The end step: the stage of the pressing task.)
    "process": {"forecast_from_mday": 0.0, **COURSE_DEFAULTS, **WARN_DEFAULTS},
    # Rice handling: guide values and the expected weight gain over the dry
    # input per stage in % (spreadsheet sheet "Reis", Koro sushi rice).
    "rice": {"soak_h": 5.0, "steam_min": 50.0,
             "soaked": 30.0, "steamed": 40.0, "dekoji": 20.0, "dried": 18.0,
             "kin_g_per_kg": 0.0},                # koji-kin per kg koji rice (0: not planned)
    # inventory items the plan takes (uids in inventory_api.py; another
    # dashboard has other items: then only names count)
    "links": {"koji_rice": None, "kakemai": None, "koji_kin": None},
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
    {"anchor": "Start", "offset": 0, "temp": "", "amounts": "add:nuruk", "action": "addition", "name": "Nuruk"},
    {"anchor": "Start", "offset": 1, "temp": "22–25 °C", "name": "Days 1–3: stir twice a day."},
    {"anchor": "Start", "offset": 3, "temp": "20–24 °C", "name": "Stop stirring; let it ferment, covered."},
    {"anchor": "Filtering", "offset": -1, "temp": "",
     "name": "Taste: the sweetness should be gone and the bubbling almost over."},
    {"anchor": "Filtering", "offset": 0, "temp": "", "action": "press",
     "name": "Filtering: pour the mash through a fine cloth and squeeze it out."},
    {"anchor": "Bottling", "offset": 0, "temp": "≤ 4 °C", "action": "step:bottling",
     "name": "Dilute to the bottling ABV, bottle, keep cold.",
     "note": "Unpasteurised makgeolli keeps fermenting: leave headspace, drink within a few weeks."},
]
EXAMPLES = {
    "empty": {"name": "", "label": "Empty",
              "plan": {"stages": [], "additions": [], "tasks": []}},
    "sokujo": {"name": "Sake – Sokujo", "label": "Example: Sake – Sokujo",
               "plan": {}},                               # DEFAULT_PLAN with DEFAULT_TASKS
    "makgeolli": {"name": "Makgeolli – single stage", "label": "Example: Makgeolli – single stage", "plan": {
        "size": {"mode": "rice", "vessel_l": 5.0, "rice_pct_of_vessel": 20.0, "rice_g": 1000.0},
        "koji_pct": 0.0, "water_pct": 150.0,
        "stages": [{"name": "Start", "day": 0, "rice_pct": 100, "koji_pct": 100, "water_pct": 100},
                   {"name": "Filtering", "day": 10, "rice_pct": 0, "koji_pct": 0, "water_pct": 0},
                   {"name": "Bottling", "day": 10, "rice_pct": 0, "koji_pct": 0, "water_pct": 0}],
        "tome_stage": "Start",
        "additions": [{"id": "nuruk", "name": "Nuruk", "dose": 100, "basis": "rice_total", "unit": "g", "grain": True}],
        "targets": {"smv": 0.0, "abv": 14.0},
        "yield": {"pct": 60.0, "bottling_abv": 6.0},
        "process": {"forecast_from_mday": 1.0, "end_criterion": "done",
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
        x = float(v)
    except (TypeError, ValueError):
        return default
    return x if math.isfinite(x) else default


def flag(v) -> bool:
    """A switch from JSON or a form: true, 1, "1", "true", "on", "yes"."""
    return v is True or (not isinstance(v, bool) and str(v).strip().lower() in ("1", "1.0", "true", "on", "yes"))


def end_criterion(v, default: str = "target") -> str:
    return v if v in END_CRITERIA else default


def done_below(v, default: float = COURSE_DEFAULTS["done_below"]) -> float:
    v = _f(v, default)
    return min(max(v if math.isfinite(v) else default, DONE_RANGE[0]), DONE_RANGE[1])


_OBJECTS = ("size", "process", "targets", "analysis", "rice", "yield", "links", "schedule", "water")
_LISTS = ("stages", "additions", "tasks")


def problem(plan) -> str | None:
    """Why something from outside is no plan (a part of the wrong kind), or None.
    Missing parts are fine: normalize() completes them."""
    if plan is None:
        return None
    if not isinstance(plan, dict):
        return "plan: an object is expected"
    for k in _OBJECTS:
        if plan.get(k) is not None and not isinstance(plan[k], dict):
            return f"plan.{k}: an object with its values is expected"
    for k in _LISTS:
        if plan.get(k) is not None and not (isinstance(plan[k], list) and all(isinstance(x, dict) for x in plan[k])):
            return f"plan.{k}: a list of objects is expected"
    return None


def _shaped(plan) -> dict:
    """A copy without the parts of the wrong kind."""
    p = copy.deepcopy(plan) if isinstance(plan, dict) else {}
    for k in _OBJECTS:
        if not isinstance(p.get(k), dict):
            p.pop(k, None)
    for k in _LISTS:
        if isinstance(p.get(k), list):
            p[k] = [x for x in p[k] if isinstance(x, dict)]
        else:
            p.pop(k, None)
    return p


def normalize(plan: dict | None) -> dict:
    """A complete, type-clean copy of a plan; missing parts come from DEFAULT_PLAN."""
    p = _shaped(plan)
    upgrade(p)                                    # stored before schema 11: pressing and steps as stages
    upgrade_additions(p)                          # before schema 12: yeast block, additions at a stage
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
    src = [a for a in (p.get("additions") if p.get("additions") is not None else d["additions"]) if isinstance(a, dict)]
    given, aids = {_aid(a.get("id")) for a in src} - {None}, set()
    for a in src:
        aid = _aid(a.get("id"))
        if aid is None or aid in aids:            # ids: the schedule's tasks name them
            n = 1
            while f"a{n}" in given or f"a{n}" in aids:
                n += 1
            aid = f"a{n}"
        aids.add(aid)
        basis = a.get("basis") if a.get("basis") in ADDITION_BASES else "water_total"
        stage = None                              # only the stage whose water / rice it is dosed on
        if basis in S.STAGE_BASES:
            stage = a.get("stage") if a.get("stage") in names else (names[0] if names else None)
        cells = _f(a.get("cells_per_unit"), 0.0)
        adds.append({"id": aid, "name": str(a.get("name") or "").strip() or "Addition",
                     "dose": _f(a.get("dose"), 0.0), "basis": basis,
                     "unit": str(a.get("unit") or "g"), "stage": stage,
                     "cells_per_unit": cells if math.isfinite(cells) and cells > 0 else 0.0,
                     "grain": flag(a.get("grain")),        # counts as grain (dry mass), e.g. nuruk
                     "item": link(a.get("item"))})          # the inventory item it is taken from
    out["additions"] = adds

    out["process"] = _process(p, stages, out["tome_stage"])
    for group in ("targets", "analysis", "rice", "yield"):
        g = {**d[group], **(p.get(group) or {})}
        out[group] = {k: _f(g[k], d[group][k]) for k in d[group]}
    links = p.get("links") if isinstance(p.get("links"), dict) else {}
    out["links"] = {k: link(links.get(k)) for k in d["links"]}
    out["notes"] = str(p.get("notes") or "")
    out["reference"] = ref_id(p.get("reference"))
    out["water"] = W.clean_plan_water(p.get("water"))
    # brewing schedule: tasks hung on start or a stage, adding the additions (sake/schedule.py)
    out["tasks"] = S.normalize_tasks(p.get("tasks"), names, [a["id"] for a in adds])
    return out


def _aid(v) -> str | None:
    """An addition id (short text), else None."""
    v = str(v).strip()[:20] if isinstance(v, (str, int)) and not isinstance(v, bool) else ""
    return v or None


def _process(p: dict, stages: list[dict], tome: str | None) -> dict:
    d = DEFAULT_PLAN["process"]
    g = dict(p.get("process") or {})
    old = (p.get("analysis") or {}).get("regression_from_day")   # plans before 2026-12-15: days after the start
    if "forecast_from_mday" not in g and old is not None:
        tome_day = next((s["day"] for s in stages if s["name"] == tome), 0.0)
        g["forecast_from_mday"] = _f(old, 0.0) - tome_day + 1
    out = {"forecast_from_mday": d["forecast_from_mday"]}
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


def press_stage(plan: dict) -> dict | None:
    """The stage of the task that logs the pressing: the end step, else None."""
    name = S.press_stage(plan.get("tasks"))
    return next((s for s in plan["stages"] if s["name"] == name), None)


def end_name(plan: dict) -> str:
    """The name of the end step (pressing, filtering, …): its stage's name."""
    st = press_stage(plan)
    return st["name"] if st else "Pressing"


def press_day(plan: dict, tome_day: float | None = None) -> float | None:
    """Planned pressing day (days after the start): the day of the pressing
    stage; tome_day (Tomezoe as logged) shifts it by Tomezoe's delay."""
    st = press_stage(plan)
    if st is None:
        return None
    tome = next((s for s in plan["stages"] if s["name"] == plan["tome_stage"]), None)
    shift = tome_day - tome["day"] if tome_day is not None and tome and tome["day"] <= st["day"] else 0.0
    return st["day"] + shift


def press_mday(plan: dict) -> float | None:
    """The planned pressing day as moromi day (the tome stage = moromi day 1)."""
    d = press_day(plan)
    tome = next((s for s in plan["stages"] if s["name"] == plan["tome_stage"]), None)
    return None if d is None or tome is None else d - tome["day"] + 1


def stage_amounts(amounts: dict, name: str) -> dict:
    """The computed amounts of a stage by its name (zero for a stage the
    amounts do not have, e.g. a step added after a batch froze them)."""
    return next((s for s in (amounts or {}).get("stages", []) if s.get("name") == name),
                {"name": name, "rice_g": 0.0, "koji_g": 0.0, "kakemai_g": 0.0, "water_ml": 0.0,
                 "kakemai_pct": 0.0, "koji_buai": None, "kumimizu": None})


def upgrade(p: dict) -> dict:
    """A plan stored before schema 11, in place: pressing was an anchor of its
    own (tome_stage + schedule.press_after_tome, named process.end_name), the
    steps after it tasks ("task:<id>" anchors, actions dilution / step:*).
    Now each is a stage without rice and water at its planned day, and the
    tasks hang on them at the same planned days; a plan without a pressing
    task gets one. Returns {old anchor: stage} (for anchors a batch moved by
    hand); {} for a plan of the new kind."""
    sched = p.get("schedule") if isinstance(p.get("schedule"), dict) else {}
    tg = p.get("targets") if isinstance(p.get("targets"), dict) else {}
    tasks = p.get("tasks") if isinstance(p.get("tasks"), list) else None
    old_anchor = lambda a: a == S.OLD_PRESS or (isinstance(a, str) and a.startswith(S.OLD_TASK))
    if not ("press_after_tome" in sched or tg.get("press_day") is not None
            or any(isinstance(t, dict) and old_anchor(t.get("anchor")) for t in tasks or [])):
        return {}
    if not isinstance(p.get("stages"), list):
        p["stages"] = [s for s in copy.deepcopy(DEFAULT_PLAN["stages"]) if not S.is_step(s)]
    stages = p["stages"] = [s for s in p["stages"] if isinstance(s, dict)]
    day = {str(s.get("name") or ""): _f(s.get("day"), 0.0) for s in stages}
    tome = p.get("tome_stage") if p.get("tome_stage") in day else (stages[-1].get("name") if stages else None)
    tome_day = day.get(tome)
    if "press_after_tome" in sched:
        after = _f(sched["press_after_tome"], 22.0)
    elif tg.get("press_day") is not None and tome_day is not None:       # before 2026-12: a target
        after = max(0.0, _f(tg["press_day"], 0.0) - tome_day)
    else:
        after = 22.0
    press_day_ = None if tome_day is None else tome_day + after
    process = p.get("process") if isinstance(p.get("process"), dict) else {}
    end = str(process.pop("end_name", "") or "").strip()[:30] or "Pressing"
    p.pop("schedule", None)
    tg.pop("press_day", None)

    used = set(day)

    def uniq(n):
        base, k = n, 2
        while n in used:
            n, k = f"{base} ({k})", k + 1
        used.add(n)
        return n

    def add_stage(name, d):
        stages.append({"name": name, "day": d, "rice_pct": 0.0, "koji_pct": 0.0, "water_pct": 0.0})
        return name

    ren = {}
    press = add_stage(uniq(end), press_day_) if press_day_ is not None else None
    if press:
        ren[S.OLD_PRESS] = press
    if tasks is None:
        return ren
    tasks = p["tasks"] = [t for t in tasks if isinstance(t, dict)]
    by_id = {str(t.get("id")): t for t in tasks if t.get("id")}

    def pday(t, depth=0):                       # planned day in the old model
        a = t.get("anchor")
        if a == S.ANCHOR_START:
            base = 0.0
        elif a == S.OLD_PRESS:
            base = press_day_
        elif isinstance(a, str) and a.startswith(S.OLD_TASK):
            m = by_id.get(a[len(S.OLD_TASK):])
            base = pday(m, depth + 1) if m is not None and depth < 50 else None
        else:
            base = day.get(a)
        return None if base is None else base + _f(t.get("offset"), 0.0)

    ms = sorted(((pday(t), i, t) for i, t in enumerate(tasks) if S.old_milestone(t) and t.get("id")),
                key=lambda x: (x[0] is None, x[0] or 0.0, x[1]))
    count = {}
    for _d, _i, t in ms:
        count[t["action"]] = count.get(t["action"], 0) + 1
    seen, own = {}, {}
    for d, _i, t in ms:
        if d is None:
            continue
        a = t["action"]
        lbl = S.OLD_STEP_LABELS.get(a[5:], "Step") if a.startswith("step:") else "Dilution"
        seen[a] = seen.get(a, 0) + 1
        name = add_stage(uniq(f"{lbl} {seen[a]}" if count[a] > 1 else lbl), d)
        ren[S.OLD_TASK + str(t["id"])] = own[id(t)] = name
    pressed = False
    for t in tasks:
        a, act = t.get("anchor"), t.get("action") or ""
        if id(t) in own:                        # a step: on its own stage
            t["anchor"], t["offset"] = own[id(t)], 0.0
            if act == "step:other":
                t["action"] = ""
            continue
        if a == S.OLD_PRESS or (isinstance(a, str) and a.startswith(S.OLD_TASK)):
            d = pday(t)
            t["anchor"] = ren.get(a) or press or S.ANCHOR_START
            if t["anchor"] == S.ANCHOR_START and d is not None:
                t["offset"] = d
        if act == "press":
            if pressed or not press:
                t["action"] = ""
            else:
                t["anchor"], t["offset"], pressed = press, 0.0, True
    if press and not pressed:
        n = 1
        while f"t{n}" in by_id:
            n += 1
        tasks.append({"id": f"t{n}", "anchor": press, "offset": 0.0, "name": press, "temp": "",
                      "amounts": "", "note": "", "action": "press"})
    return ren


OLD_YEAST = {"factor": 4.0, "cells_per_g": 1e10, "stage": "Moto"}    # plan.yeast before schema 12


def upgrade_additions(p: dict) -> dict:
    """A plan stored before schema 12, in place: additions had no ids and were
    added at a stage ("Added at"); the dry yeast was a block of its own
    (plan.yeast: pitch factor × the Kyokai standard, cells per g, stage;
    links.yeast) a task could list (amounts "yeast"). Now each addition has
    an id and a task adding it at that stage (+0, after the stage's own
    task); the yeast is the addition "Dry yeast" (cells per kg rice), added
    by the task that listed it. Returns {"ids": the additions' ids in their
    order, "yeast": the yeast addition or None} (for amounts frozen before,
    upgrade_frozen); {} for a plan of the new kind."""
    y = p.get("yeast")
    tasks = p.get("tasks") if isinstance(p.get("tasks"), list) else None
    if not isinstance(y, dict) and not any(isinstance(t, dict) and t.get("amounts") == S.OLD_YEAST for t in tasks or []):
        return {}
    p.pop("yeast", None)
    y = {**OLD_YEAST, **(y if isinstance(y, dict) else {})}
    links = p.get("links") if isinstance(p.get("links"), dict) else {}
    item = links.pop("yeast", None)
    if not isinstance(p.get("additions"), list):
        p["additions"] = [a for a in copy.deepcopy(DEFAULT_PLAN["additions"]) if a["basis"] != "cells_rice"]
    adds = p["additions"] = [a for a in p["additions"] if isinstance(a, dict)]
    given, ids = {_aid(a.get("id")) for a in adds} - {None}, []
    for a in adds:
        if _aid(a.get("id")) is None:
            n = 1
            while f"a{n}" in given:
                n += 1
            a["id"] = f"a{n}"
            given.add(a["id"])
        ids.append(_aid(a["id"]))
    factor, yadd = _f(y.get("factor"), 0.0), None
    if factor > 0:
        yid, k = "yeast", 2
        while yid in given:
            yid, k = f"yeast{k}", k + 1
        cells = _f(y.get("cells_per_g"), 1e10)
        yadd = {"id": yid, "name": "Dry yeast", "dose": factor * R.PITCH_STANDARD, "basis": "cells_rice", "unit": "g",
                "stage": None, "cells_per_unit": cells if cells > 0 else 1e10, "grain": False, "item": link(item)}
        adds.append(yadd)
    if tasks is not None:
        tasks = p["tasks"] = [t for t in tasks if isinstance(t, dict)]
        stages = [s for s in (p["stages"] if isinstance(p.get("stages"), list) else DEFAULT_PLAN["stages"])
                  if isinstance(s, dict)]
        names = [s.get("name") for s in stages]
        first = min(stages, key=lambda s: _f(s.get("day"), 0.0)).get("name") if stages else None
        ytask = None
        for t in tasks:
            if t.get("amounts") == S.OLD_YEAST:
                if yadd and ytask is None and t.get("anchor") in names:
                    t["amounts"], t["action"], ytask = S.ADD + yadd["id"], "addition", t
                else:
                    t["amounts"] = ""
        for a in adds:
            if a is yadd and ytask:
                continue
            st = y["stage"] if a is yadd else a.get("stage")
            st = st if st in names else first
            if st:
                S.add_row(tasks, stages, a["id"], str(a.get("name") or "Addition"), st)
    return {"ids": ids, "yeast": yadd}


def upgrade_frozen(f: dict, info: dict) -> dict:
    """Amounts frozen before schema 12 (compute), in place: the additions get
    the ids upgrade_additions gave them, the dry yeast (amounts.yeast) is
    one of them. info: what upgrade_additions returned for its plan."""
    if not info or not isinstance(f, dict):
        return f
    adds = f["additions"] = [a for a in f.get("additions") or [] if isinstance(a, dict)]
    for a, i in zip(adds, info.get("ids") or []):
        a.setdefault("id", i)
    y = f.pop("yeast", None)
    if info.get("yeast"):
        adds.append({**info["yeast"], "amount": y.get("dry_g") if isinstance(y, dict) else None})
    return f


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
        spec = R.AdditionSpec(a["name"], a["dose"], a["basis"], a["unit"], a["stage"] or "", a["cells_per_unit"])
        try:
            amount = R.addition_amount(spec, pa)
        except ValueError as e:
            problems.append(f"{a['name']}: {e}")
            amount = None
        if a["grain"] and amount is not None and grain_g(amount, a["unit"]) is None:
            problems.append(f"{a['name']}: counts as grain only in g or kg")
        adds.append({**a, "amount": amount})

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
        "koji_kin_g": pa.koji_kg * p["rice"]["kin_g_per_kg"],
        "target_baume": -p["targets"]["smv"] / 10,
        "press_day": press_day(p),
        "press_mday": press_mday(p),
        "end_name": end_name(p),
        "problems": problems,
        "warnings": warnings(p),
    }


def warnings(p: dict) -> list[str]:
    """Not in the way of a start, but worth a question first."""
    if not p["stages"]:
        return []
    out = [] if press_stage(p) else ["no task logs the pressing (Schedule → Logs): no pressing day for the forecast, "
                                     "and the steps after it do not follow the pressing"]
    un = S.unscheduled(p)
    if un:
        out.append(f"not in the schedule: {', '.join(un)} — counted as added at its stage or the first one "
                   "(Schedule → Take over stages & additions)")
    return out
