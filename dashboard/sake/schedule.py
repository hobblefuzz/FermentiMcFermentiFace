"""Brewing schedule: the tasks of a plan placed on the calendar of a batch.

A task hangs on an anchor: "start" (day 0), a stage of the plan, or "press"
(pressing). Its day = the anchor's day + its offset in days.

Anchors shift: a stage that is logged (an addition) or moved by hand takes
that time, and every later stage still to come moves by the same delay.
Pressing follows the pressing stage of the plan (tome_stage +
schedule.press_after_tome) unless it is moved by hand.

Days are counted from the start of the batch (day 0, may be fractional).
The default tasks follow the sheet "Zeitplan" of the recipe spreadsheet.
"""

from __future__ import annotations

DAY = 86400.0
ANCHOR_START, ANCHOR_PRESS = "start", "press"
AMOUNTS = ("", "stage", "yeast")      # what the task lists: nothing, the stage's amounts, the yeast

DEFAULT_TASKS = [
    {"anchor": "Moto", "offset": 0, "temp": "7 °C", "amounts": "stage",
     "name": "Moto: mix water, lactic acid, Epsom salt and yeast nutrient until dissolved; add the koji, stir well, keep cold.",
     "note": "A cool moto matters for the acid formation."},
    {"anchor": "Moto", "offset": 0, "temp": "→ 23 °C",
     "name": "Wash and soak the kakemai, steam it (45–60 min); add it hot to the cold mix, let it cool to about 23 °C, mix well."},
    {"anchor": "Moto", "offset": 0, "temp": "23 °C",
     "name": "Ferment at about 23 °C, stir twice a day.",
     "note": "The rice soaks up the liquid; after about 48 h the koji enzymes liquefy it."},
    {"anchor": "Moto", "offset": 2, "temp": "10–15 °C", "amounts": "yeast",
     "name": "Cool to 10–15 °C. Hydrate the yeast in 40 °C water (1:10, not below 35 °C), add it, leave 12 h."},
    {"anchor": "Moto", "offset": 3, "temp": "20–22 °C",
     "name": "After the 12 h warm to 20–22 °C, stir vigorously; then stir twice a day.",
     "note": "It should ferment actively and smell aromatic."},
    {"anchor": "Moto", "offset": 6, "temp": "20–22 °C",
     "name": "Stir once a day.", "note": "Activity slowly decreases."},
    {"anchor": "Hatsuzoe", "offset": -1, "temp": "10 °C",
     "name": "Moto done: cool to 10 °C (sokujo: no resting days, continue with Hatsuzoe)."},
    {"anchor": "Hatsuzoe", "offset": 0, "temp": "10 °C", "amounts": "stage",
     "name": "Hatsuzoe: stir the koji into the moto; wash, soak and steam the rice; below 40 °C mix it with the cold water, add, mix well.",
     "note": "Koji first, so the enzymes spread in the liquid."},
    {"anchor": "Hatsuzoe", "offset": 1, "temp": "15 °C", "name": "Odori: rest, stir."},
    {"anchor": "Nakazoe", "offset": 0, "temp": "15 °C", "amounts": "stage",
     "name": "Nakazoe: stir in the koji; wash, soak and steam the rice; below 40 °C mix it with the cold water, add, mix well."},
    {"anchor": "Tomezoe", "offset": 0, "temp": "15 °C", "amounts": "stage",
     "name": "Tomezoe: stir in the koji; wash, soak and steam the rice; below 40 °C mix it with the cold water, add, mix well."},
    {"anchor": "Tomezoe", "offset": 1, "temp": "10–15 °C",
     "name": "Cool to 10–15 °C: cold fermentation from now on.", "note": "Prevents off-flavours."},
    {"anchor": "Tomezoe", "offset": 2, "temp": "10 °C", "name": "Stir twice."},
    {"anchor": "press", "offset": -5, "temp": "10 °C",
     "name": "Optional: add the remaining water (yodan) to lower the alcohol."},
    {"anchor": "press", "offset": -2, "temp": "≤ 4 °C",
     "name": "Cold crash: cool to 4 °C at most.", "note": "Better settling, less oxidation when pressing."},
    {"anchor": "press", "offset": 0, "temp": "4 °C",
     "name": "Joso (pressing): pour off the liquid; fill the mash into cloth bags and let it drip or press it (e.g. 12 h, turn the bags, 12 h more).",
     "note": "A little activity left uses up oxygen: better quality."},
    {"anchor": "press", "offset": 0, "temp": "10 °C",
     "name": "Secondary fermentation: fill the sake to the brim into a carboy, keep at 10 °C; 2–7 days after it has finished rack it off the lees.",
     "note": "Optional: 2 g potassium metabisulfite per 20 L."},
    {"anchor": "press", "offset": 14, "temp": "60–65 °C",
     "name": "Pasteurisation 1: rack off the lees, pasteurise, cool.", "note": "Stops the residual fermentation and the enzymes."},
    {"anchor": "press", "offset": 14, "temp": "as cold as possible",
     "name": "Clarify and age: fill the carboy to the top, keep it cold and dark; optional fining (bentonite) or filtering; age at least 6 weeks."},
    {"anchor": "press", "offset": 56, "temp": "60–65 °C",
     "name": "Bottling: fill airtight bottles, pasteurise again (60–65 °C, 30 min), store cool and dark.",
     "note": "Optional: 2 g potassium metabisulfite + 2 g vitamin C per 20 L; drink within 6 months."},
]


def _f(v, default=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def normalize_tasks(tasks, stage_names: list[str]) -> list[dict]:
    """Clean tasks with unique ids. Without stored tasks the defaults are used,
    as far as their anchors exist in the plan."""
    default = tasks is None
    src = DEFAULT_TASKS if default else tasks
    anchors = [ANCHOR_START, *stage_names, ANCHOR_PRESS]
    out, ids = [], set()
    for t in src if isinstance(src, list) else []:
        if not isinstance(t, dict):
            continue
        anchor = t.get("anchor") if t.get("anchor") in anchors else None
        if anchor is None:
            if default:
                continue
            anchor = ANCHOR_START
        tid = str(t.get("id") or "").strip()[:20]
        if not tid or tid in ids:
            n = len(out) + 1
            while f"t{n}" in ids:
                n += 1
            tid = f"t{n}"
        ids.add(tid)
        out.append({"id": tid, "anchor": anchor, "offset": _f(t.get("offset")),
                    "name": str(t.get("name") or "").strip()[:500] or "Task",
                    "temp": str(t.get("temp") or "").strip()[:40],
                    "amounts": t.get("amounts") if t.get("amounts") in AMOUNTS else "",
                    "note": str(t.get("note") or "").strip()[:500]})
    return out


def anchors(plan: dict, logged: dict | None = None, moves: dict | None = None,
            forecast: dict | None = None) -> list[dict]:
    """[{name, plan_day, day, source}] for start, the stages and pressing.

    logged / moves / forecast: {anchor: day} — logged stages (first addition)
    and pressing, anchors moved by hand, pressing from the forecast (when the
    plan lets it follow). source: "logged", "moved", "forecast", "shifted"
    (follows an earlier delay) or "plan".
    """
    logged, moves, forecast = logged or {}, moves or {}, forecast or {}
    out = [{"name": ANCHOR_START, "plan_day": 0.0, "day": 0.0, "source": "plan"}]
    delay = 0.0
    for st in sorted(plan["stages"], key=lambda s: s["day"]):
        pd = float(st["day"])
        if st["name"] in logged:
            day, src = logged[st["name"]], "logged"
        elif st["name"] in moves:
            day, src = moves[st["name"]], "moved"
        else:
            day, src = pd + delay, ("shifted" if abs(delay) > 1e-9 else "plan")
        if src != "shifted" and src != "plan":
            delay = day - pd
        out.append({"name": st["name"], "plan_day": pd, "day": day, "source": src})
    tome = next((a for a in out if a["name"] == plan.get("tome_stage")), None)
    after = plan["schedule"]["press_after_tome"]
    pd = (tome["plan_day"] + after) if tome else None
    if ANCHOR_PRESS in logged:
        out.append({"name": ANCHOR_PRESS, "plan_day": pd, "day": logged[ANCHOR_PRESS], "source": "logged"})
    elif ANCHOR_PRESS in moves:
        out.append({"name": ANCHOR_PRESS, "plan_day": pd, "day": moves[ANCHOR_PRESS], "source": "moved"})
    elif ANCHOR_PRESS in forecast:
        out.append({"name": ANCHOR_PRESS, "plan_day": pd, "day": forecast[ANCHOR_PRESS], "source": "forecast"})
    elif tome:
        out.append({"name": ANCHOR_PRESS, "plan_day": pd, "day": tome["day"] + after,
                    "source": "plan" if tome["source"] == "plan" else "shifted"})
    return out


def amounts_text(plan: dict, amounts: dict, task: dict) -> str:
    """The planned amounts a task needs, as short text."""
    what = task.get("amounts")
    if what == "yeast":
        y = (amounts or {}).get("yeast") or {}
        return f"Dry yeast {y.get('dry_g', 0):.1f} g" if y.get("dry_g") else ""
    if what != "stage":
        return ""
    st = next((s for s in (amounts or {}).get("stages", []) if s.get("name") == task["anchor"]), None)
    if not st:
        return ""
    parts = [f"Koji {st['koji_g']:.0f} g", f"Kakemai {st['kakemai_g']:.0f} g", f"Water {st['water_ml']:.0f} ml"]
    for a in (amounts or {}).get("additions", []):
        if a.get("stage") == task["anchor"] and a.get("amount"):
            parts.append(f"{a['name']} {a['amount']:.1f} {a.get('unit') or 'g'}")
    y = (amounts or {}).get("yeast") or {}
    if plan.get("yeast", {}).get("stage") == task["anchor"] and y.get("dry_g"):
        parts.append(f"Dry yeast {y['dry_g']:.1f} g")
    return " · ".join(parts)


def build(plan: dict, amounts: dict, start_ts: float | None, logged: dict | None = None,
          moves: dict | None = None, done: dict | None = None, forecast: dict | None = None) -> dict:
    """The schedule of a batch.

    start_ts: day 0 (None for a batch not started: days only).
    logged / moves / forecast: {anchor: ts}; done: {task id: (event id, ts)}.
    """
    to_day = (lambda ts: (ts - start_ts) / DAY) if start_ts is not None else None
    lg, mv, fc = ({k: to_day(v) for k, v in (d or {}).items()} if to_day else {} for d in (logged, moves, forecast))
    anc = anchors(plan, lg, mv, fc)
    at = {a["name"]: a for a in anc}
    ts = (lambda d: start_ts + d * DAY) if start_ts is not None else (lambda d: None)
    for a in anc:
        a["ts"] = ts(a["day"])
    tasks = []
    for t in plan.get("tasks") or []:
        a = at.get(t["anchor"])
        if not a or a["day"] is None:
            continue
        day = a["day"] + t["offset"]
        ev = (done or {}).get(t["id"])
        tasks.append({**t, "day": day, "plan_day": None if a["plan_day"] is None else a["plan_day"] + t["offset"],
                      "ts": ts(day), "source": a["source"], "amounts_text": amounts_text(plan, amounts, t),
                      "done_ts": ev[1] if ev else None, "done_event": ev[0] if ev else None})
    tasks.sort(key=lambda t: t["day"])        # stable: same day keeps the plan order
    return {"anchors": anc, "tasks": tasks}
