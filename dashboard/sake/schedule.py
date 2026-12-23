"""Brewing schedule: the tasks of a plan placed on the calendar of a batch.

A task hangs on an anchor: "start" (day 0) or a stage of the plan. Stages are
the fixed points of the process: additions of rice and water (Moto …
Tomezoe) and steps without them (pressing, pasteurisation, bottling, any
name). A task's day = the anchor's day + its offset in days.

Actions: what logging a task means — the addition of its stage, pressing,
dilution or a step after pressing (sake/finishing.py STEPS). A task with an
action sits on its stage at +0 days; one task only logs the pressing, and
its stage is the end step of the plan (its name and planned day).

Additions (acid, salts, yeast, …) are added by the schedule: a task whose
amounts name an addition ("add:<id>", one task per addition) adds it on its
stage, also some days after it (e.g. the yeast at Moto + 2), and logs an
addition. An addition without such a task counts as added at its own stage
(water or rice of a stage) or the first stage.

Anchors shift: a stage takes the time it is logged (the entry of one of its
tasks, or the first addition at it) or is moved to by hand; every later
stage still to come moves by the same delay. The pressing stage can follow
the forecast. A task with an action is done when its entry is logged: an
entry names its task (data.task), else the entries of an action go to its
tasks in planned order (the stage's addition: the first addition entry of
the stage not made for an addition's task; an addition's task: the first
addition entry of its stage that has the addition; pressing: the first
one). An entry of an addition's task some days after its stage does not
log the stage. Ticking by hand (a "task" event) works once the batch runs.

Days are counted from the start of the batch (day 0, may be fractional).
The default tasks follow the sheet "Zeitplan" of the recipe spreadsheet.
"""

from __future__ import annotations

import math
import re

from . import units as UN

DAY = 86400.0
ANCHOR_START = "start"
AMOUNTS = ("", "stage")               # what the task lists: nothing, the stage's amounts, or "add:<id>"
ADD = "add:"                          # amounts of a task that adds an addition: "add:<addition id>"
STAGE_BASES = ("water_stage", "rice_stage")   # additions dosed on a stage's water or rice
STEP_LABELS = {"oribiki": "Racking", "filtration": "Filtration", "hiire": "Pasteurisation", "storage": "Maturation",
               "bottling": "Bottling"}                 # the steps of sake/finishing.py STEPS a task can log
ACTIONS = {"": "", "addition": "Addition", "press": "Pressing", "dilution": "Dilution",
           **{f"step:{k}": v for k, v in STEP_LABELS.items()}}
EVENT_KINDS = ("addition", "press", "dilution", "step")             # the entries that do tasks
SHARES = ("rice_pct", "koji_pct", "water_pct")


def is_step(stage: dict) -> bool:
    """A stage without rice, koji or water: a step (pressing, bottling, …)."""
    return not any(stage.get(k) for k in SHARES)


def press_stage(tasks: list[dict]) -> str | None:
    """The stage of the task that logs the pressing (the end step), else None."""
    return next((t["anchor"] for t in tasks or [] if t.get("action") == "press"), None)


def add_of(t: dict) -> str | None:
    """The id of the addition a task adds (amounts "add:<id>"), else None."""
    a = t.get("amounts")
    return a[len(ADD):] or None if isinstance(a, str) and a.startswith(ADD) else None


def added_at(plan: dict) -> dict:
    """addition id -> {stage, offset, task}: where the schedule adds it (its
    task's stage and offset). Without a task: its own stage (water or rice of
    a stage), else the first stage, at +0 (task None)."""
    stages = plan.get("stages") or []
    names = {s["name"] for s in stages}
    first = min(stages, key=lambda s: s["day"])["name"] if stages else None
    rows = {}
    for t in plan.get("tasks") or []:
        aid = add_of(t)
        if aid and aid not in rows and t["anchor"] in names:
            rows[aid] = {"stage": t["anchor"], "offset": float(t["offset"]), "task": t["id"]}
    return {a["id"]: rows.get(a["id"]) or {
        "stage": a["stage"] if a.get("basis") in STAGE_BASES and a.get("stage") in names else first,
        "offset": 0.0, "task": None} for a in plan.get("additions") or [] if a.get("id")}


def addition_id(plan: dict, x: dict) -> str | None:
    """The id of a computed addition (also amounts frozen before ids: by name)."""
    return x.get("id") or next((a["id"] for a in plan.get("additions") or [] if a["name"] == x.get("name")), None)


def unscheduled(plan: dict) -> list[str]:
    """Names of the additions without a task in the schedule."""
    at = added_at(plan)
    return [a["name"] for a in plan.get("additions") or [] if at.get(a.get("id"), {}).get("task") is None]


def add_row(tasks: list[dict], stages: list[dict], add_id: str, name: str, stage: str) -> dict:
    """A task adding an addition at a stage (+0 days), inserted in place: after
    the stage's own task (the one listing its amounts or logging its
    addition) and the addition tasks right after it; without one before the
    first task planned later."""
    ids = {str(t.get("id")) for t in tasks}
    n = len(tasks) + 1
    while f"t{n}" in ids:
        n += 1
    row = {"id": f"t{n}", "anchor": stage, "offset": 0.0, "name": name, "temp": "", "amounts": ADD + add_id,
           "note": "", "action": "addition"}
    own = lambda t: t.get("anchor") == stage and not add_of(t) and (t.get("amounts") == "stage"
                                                                     or t.get("action") == "addition")
    i = next((k for k, t in enumerate(tasks) if own(t)), None)
    if i is not None:
        i += 1
        while i < len(tasks) and tasks[i].get("anchor") == stage and add_of(tasks[i]) and not _f(tasks[i].get("offset")):
            i += 1
    else:
        day = {s.get("name"): _f(s.get("day")) for s in stages}
        d0 = day.get(stage, 0.0)
        pd = lambda t: (0.0 if t.get("anchor") == ANCHOR_START else day.get(t.get("anchor"), 1e9)) + _f(t.get("offset"))
        i = next((k for k, t in enumerate(tasks) if pd(t) > d0), len(tasks))
    tasks.insert(i, row)
    return row


def event_action(e: dict) -> str:
    """The action an entry does: addition, press, dilution, step:<step>."""
    if e.get("kind") == "step":
        return "step:" + ((e.get("data") or {}).get("step") or "other")
    return e.get("kind") or ""


DEFAULT_TASKS = [
    {"anchor": "Moto", "offset": 0, "temp": "7 °C", "amounts": "stage", "action": "addition",
     "name": "Moto: mix water, lactic acid, Epsom salt and yeast nutrient until dissolved; add the koji, stir well, keep cold.",
     "note": "A cool moto matters for the acid formation."},
    {"anchor": "Moto", "offset": 0, "temp": "", "amounts": "add:lactic", "action": "addition", "name": "Lactic acid 88 %"},
    {"anchor": "Moto", "offset": 0, "temp": "", "amounts": "add:epsom", "action": "addition", "name": "Epsom salt MgSO4·7H2O"},
    {"anchor": "Moto", "offset": 0, "temp": "", "amounts": "add:nutrient", "action": "addition", "name": "Yeast nutrient"},
    {"anchor": "Moto", "offset": 0, "temp": "→ 23 °C",
     "name": "Wash and soak the kakemai, steam it (45–60 min); add it hot to the cold mix, let it cool to about 23 °C, mix well."},
    {"anchor": "Moto", "offset": 0, "temp": "23 °C",
     "name": "Ferment at about 23 °C, stir twice a day.",
     "note": "The rice soaks up the liquid; after about 48 h the koji enzymes liquefy it."},
    {"anchor": "Moto", "offset": 2, "temp": "10–15 °C", "amounts": "add:yeast", "action": "addition",
     "name": "Cool to 10–15 °C. Hydrate the yeast in 40 °C water (1:10, not below 35 °C), add it, leave 12 h."},
    {"anchor": "Moto", "offset": 3, "temp": "20–22 °C",
     "name": "After the 12 h warm to 20–22 °C, stir vigorously; then stir twice a day.",
     "note": "It should ferment actively and smell aromatic."},
    {"anchor": "Moto", "offset": 6, "temp": "20–22 °C",
     "name": "Stir once a day.", "note": "Activity slowly decreases."},
    {"anchor": "Hatsuzoe", "offset": -1, "temp": "10 °C",
     "name": "Moto done: cool to 10 °C (sokujo: no resting days, continue with Hatsuzoe)."},
    {"anchor": "Hatsuzoe", "offset": 0, "temp": "10 °C", "amounts": "stage", "action": "addition",
     "name": "Hatsuzoe: stir the koji into the moto; wash, soak and steam the rice; below 40 °C mix it with the cold water, add, mix well.",
     "note": "Koji first, so the enzymes spread in the liquid."},
    {"anchor": "Hatsuzoe", "offset": 1, "temp": "15 °C", "name": "Odori: rest, stir."},
    {"anchor": "Nakazoe", "offset": 0, "temp": "15 °C", "amounts": "stage", "action": "addition",
     "name": "Nakazoe: stir in the koji; wash, soak and steam the rice; below 40 °C mix it with the cold water, add, mix well."},
    {"anchor": "Tomezoe", "offset": 0, "temp": "15 °C", "amounts": "stage", "action": "addition",
     "name": "Tomezoe: stir in the koji; wash, soak and steam the rice; below 40 °C mix it with the cold water, add, mix well."},
    {"anchor": "Tomezoe", "offset": 1, "temp": "10–15 °C",
     "name": "Cool to 10–15 °C: cold fermentation from now on.", "note": "Prevents off-flavours."},
    {"anchor": "Tomezoe", "offset": 2, "temp": "10 °C", "name": "Stir twice."},
    {"anchor": "Pressing", "offset": -5, "temp": "10 °C",
     "name": "Optional: add the remaining water (yodan) to lower the alcohol."},
    {"anchor": "Pressing", "offset": -2, "temp": "≤ 4 °C",
     "name": "Cold crash: cool to 4 °C at most.", "note": "Better settling, less oxidation when pressing."},
    {"anchor": "Pressing", "offset": 0, "temp": "4 °C", "action": "press",
     "name": "Joso (pressing): pour off the liquid; fill the mash into cloth bags and let it drip or press it (e.g. 12 h, turn the bags, 12 h more).",
     "note": "A little activity left uses up oxygen: better quality."},
    {"anchor": "Pressing", "offset": 0, "temp": "10 °C",
     "name": "Secondary fermentation: fill the sake to the brim into a carboy, keep at 10 °C; 2–7 days after it has finished rack it off the lees.",
     "note": "Optional: 2 g potassium metabisulfite per 20 L."},
    {"anchor": "Pasteurisation", "offset": 0, "temp": "60–65 °C", "action": "step:hiire",
     "name": "Pasteurisation 1: rack off the lees, pasteurise, cool.", "note": "Stops the residual fermentation and the enzymes."},
    {"anchor": "Maturation", "offset": 0, "temp": "as cold as possible", "action": "step:storage",
     "name": "Clarify and age: fill the carboy to the top, keep it cold and dark; optional fining (bentonite) or filtering; age at least 6 weeks."},
    {"anchor": "Bottling", "offset": 0, "temp": "60–65 °C", "action": "step:bottling",
     "name": "Bottling: fill airtight bottles, pasteurise again (60–65 °C, 30 min), store cool and dark.",
     "note": "Optional: 2 g potassium metabisulfite + 2 g vitamin C per 20 L; drink within 6 months."},
]


def _f(v, default=0.0):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return default
    return x if math.isfinite(x) else default


def normalize_tasks(tasks, stage_names: list[str], add_ids=()) -> list[dict]:
    """Clean tasks with unique ids. Without stored tasks the defaults are used,
    as far as their stages and additions exist in the plan. An action needs a
    stage (the task then sits on it at +0 days); only the first pressing task
    counts. A task adding an addition (add_ids: the plan's) is on a stage,
    logs an addition and keeps its offset; one task per addition."""
    default = tasks is None
    src = DEFAULT_TASKS if default else tasks
    anchors = [ANCHOR_START, *stage_names]
    out, ids, pressed, added = [], set(), False, set()
    for t in src if isinstance(src, list) else []:
        if not isinstance(t, dict):
            continue
        anchor = t.get("anchor") if t.get("anchor") in anchors else None
        aid = add_of(t)
        if anchor is None or (default and aid and aid not in add_ids):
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
        action = t.get("action") if t.get("action") in ACTIONS else ""
        amounts = t.get("amounts") if t.get("amounts") in AMOUNTS else ""
        if aid:                                     # adds an addition: on a stage, once
            if aid in add_ids and aid not in added and anchor in stage_names:
                amounts, action = ADD + aid, "addition"
                added.add(aid)
            else:
                aid, action = None, ""
        if action and anchor not in stage_names:
            action = ""
        if action == "press":
            action, pressed = ("" if pressed else "press"), True
        out.append({"id": tid, "anchor": anchor[:60], "offset": 0.0 if action and not aid else _f(t.get("offset")),
                    "name": str(t.get("name") or "").strip()[:500] or "Task",
                    "temp": str(t.get("temp") or "").strip()[:40], "amounts": amounts,
                    "note": str(t.get("note") or "").strip()[:500], "action": action})
    return out


# ---------------------------------------------------------------- before schema 11
# Pressing was an anchor of its own ("press", tome_stage + press_after_tome),
# steps after it were tasks ("task:<id>" anchors). sake/plan.py upgrade()
# turns them into stages; suggest_actions() gives files from before schema 10
# their actions first. Before schema 12 a task could list the dry yeast
# (amounts "yeast", sake/plan.py upgrade_additions).
OLD_PRESS, OLD_TASK, OLD_YEAST = "press", "task:", "yeast"
OLD_STEP_LABELS = {**STEP_LABELS, "other": "Other step"}


def old_milestone(t: dict) -> bool:
    """Before schema 11: steps after pressing (and dilutions) carried tasks."""
    a = t.get("action") or ""
    return a == "dilution" or a.startswith("step:")


_PRESS_WORDS = ("joso", "press")
_STEP_WORDS = [("step:bottling", r"bottl|abfüll"), ("step:hiire", r"hiire|pasteur"),
               ("step:oribiki", r"ori-?biki|\brack"), ("step:storage", r"\bage\b|\bageing|\baging|storage|\bstore\b|matur|lager"),
               ("step:filtration", r"filt"), ("dilution", r"dilut|verdünn|warimizu")]


def suggest_actions(tasks: list[dict], stage_names: list[str], end_name: str = "Pressing") -> list[dict]:
    """Actions for tasks of the old model written before there were any
    (schema 10), by their wording: a stage's amounts task logs its addition,
    the end step logs the pressing, tasks after it the steps (bottling,
    hiire, ori-biki, storage, filtration, dilution). Tasks after pressing
    then hang on the step before them, at the same planned day."""
    out = [dict(t) for t in tasks]
    if any(t.get("action") for t in out):
        return out
    added = set()
    for t in out:                                   # the stage's amounts (else its name first): its addition
        st = t["anchor"]
        if st in stage_names and st not in added and not t["offset"] and (
                t.get("amounts") == "stage" or t["name"].lower().startswith(st.lower())):
            t["action"] = "addition"
            added.add(st)
    end = (end_name or "Pressing").lower()
    press = next((t for t in out if t["anchor"] == OLD_PRESS and not t["offset"]
                  and t["name"].lower().startswith((end, *_PRESS_WORDS))), None)
    if press:
        press["action"] = "press"
    for t in out:
        if t["anchor"] == OLD_PRESS and t["offset"] >= 0 and t is not press and not t.get("action"):
            low = t["name"].lower()
            t["action"] = next((a for a, rx in _STEP_WORDS if re.search(rx, low)), "")
    # tasks after pressing on the last milestone up to their day (list order on the same day)
    after = [(i, t) for i, t in enumerate(out) if t["anchor"] == OLD_PRESS and t["offset"] > 0]
    ms = [(i, t, t["offset"]) for i, t in enumerate(out) if t["anchor"] == OLD_PRESS and old_milestone(t)]
    for i, t in after:
        cand = [(o, j, m) for j, m, o in ms if m is not t and (o < t["offset"] or (o == t["offset"] and j < i))]
        if cand:
            o, _, m = max(cand, key=lambda x: (x[0], x[1]))
            t["anchor"], t["offset"] = OLD_TASK + m["id"], t["offset"] - o
    for t in out:
        t.setdefault("action", "")
    return out


def anchors(plan: dict, logged: dict | None = None, moves: dict | None = None,
            forecast: dict | None = None) -> list[dict]:
    """[{name, plan_day, day, source, step}] for start and the stages.

    logged / moves / forecast: {stage: day} — logged stages, stages moved by
    hand, the pressing stage from the forecast (when the plan lets it
    follow). source: "logged", "moved", "forecast", "shifted" (follows an
    earlier delay) or "plan". step: a stage without rice and water.
    """
    logged, moves, forecast = logged or {}, moves or {}, forecast or {}
    out = [{"name": ANCHOR_START, "plan_day": 0.0, "day": 0.0, "source": "plan", "step": False}]
    delay = 0.0
    for st in sorted(plan["stages"], key=lambda s: s["day"]):
        pd, n = float(st["day"]), st["name"]
        if n in logged:
            day, src = logged[n], "logged"
        elif n in moves:
            day, src = moves[n], "moved"
        elif n in forecast:
            day, src = forecast[n], "forecast"
        else:
            day, src = pd + delay, ("shifted" if abs(delay) > 1e-9 else "plan")
        if src not in ("shifted", "plan"):
            delay = day - pd
        out.append({"name": n, "plan_day": pd, "day": day, "source": src, "step": is_step(st)})
    return out


def amount_text(v: float) -> str:
    """An amount, with the decimals it needs."""
    return f"{v:.2f}" if abs(v) < 1 else f"{v:.1f}" if abs(v) < 100 else f"{v:.0f}"


def amounts_text(plan: dict, amounts: dict, task: dict, big: bool = False) -> str:
    """The planned amounts a task needs, as short text: an addition's, or the
    stage's rice, koji and water with the additions that have no task of
    their own and count at this stage. big: koji, kakemai and water in kg
    and L (sake/units.py)."""
    adds = (amounts or {}).get("additions", [])
    aid = add_of(task)
    if aid:
        x = next((x for x in adds if addition_id(plan, x) == aid), None)
        return f"{x['name']} {amount_text(x['amount'])} {x.get('unit') or 'g'}" if x and x.get("amount") else ""
    if task.get("amounts") != "stage":
        return ""
    st = next((s for s in (amounts or {}).get("stages", []) if s.get("name") == task["anchor"]), None)
    if not st:
        return ""
    parts = [f"Koji {UN.mass(st['koji_g'], big)}", f"Kakemai {UN.mass(st['kakemai_g'], big)}",
             f"Water {UN.volume(st['water_ml'], big)}"]
    at = added_at(plan)
    for x in adds:
        w = at.get(addition_id(plan, x)) or {}
        if w.get("task") is None and w.get("stage") == task["anchor"] and x.get("amount"):
            parts.append(f"{x['name']} {amount_text(x['amount'])} {x.get('unit') or 'g'}")
    return " · ".join(parts)


def link_events(tasks: list[dict], plan_days: dict, events: list[dict] | None,
                add_names: dict | None = None) -> dict:
    """task id -> the entry that did the task (an event dict): the entry
    naming the task, else for the stage's addition the first addition entry
    of the stage not made for an addition's task, for an addition's task
    (add_names: addition id -> name) the first addition entry of its stage
    with that addition, the first pressing, the dilutions and steps in turn
    to their tasks by planned day."""
    evs = sorted((e for e in events or [] if e.get("kind") in EVENT_KINDS),
                 key=lambda e: (e["ts"], e.get("id") or 0))
    act = {t["id"]: t.get("action") or "" for t in tasks}
    by_id = {t["id"]: t for t in tasks}
    adds = {t["id"]: add_of(t) for t in tasks if add_of(t)}
    norm = lambda n: str(n or "").strip().lower()
    out, used = {}, set()
    for e in evs:                                   # named by the entry (logged from the task)
        tid = (e.get("data") or {}).get("task")
        if tid in act and tid not in out and act[tid] and act[tid] == event_action(e) and (
                act[tid] != "addition" or by_id[tid]["anchor"] == (e.get("data") or {}).get("stage")):
            out[tid] = e
            used.add(id(e))
    first = {}
    for e in evs:
        d = e.get("data") or {}
        key = ("addition", d.get("stage")) if e["kind"] == "addition" and d.get("task") not in adds else \
              ("press", None) if e["kind"] == "press" else None
        if key:
            first.setdefault(key, e)

    def with_addition(stage, name):
        n = norm(name)
        return next((e for e in evs if e["kind"] == "addition" and (e.get("data") or {}).get("stage") == stage and n
                     and any(norm(x.get("name")) == n for x in (e.get("data") or {}).get("extras") or [])), None)
    order = sorted(enumerate(tasks), key=lambda x: (plan_days.get(x[1]["id"]) is None,
                                                    plan_days.get(x[1]["id"]) or 0.0, x[0]))
    queues = {}
    for e in evs:
        if id(e) not in used and e["kind"] in ("dilution", "step"):
            queues.setdefault(event_action(e), []).append(e)
    for _, t in order:
        a = act[t["id"]]
        if not a or t["id"] in out:
            continue
        if a == "addition" and t["id"] in adds:
            e = with_addition(t["anchor"], (add_names or {}).get(adds[t["id"]]))
        elif a == "addition":
            e = first.get(("addition", t["anchor"]))
        elif a == "press":
            e = first.get(("press", None))
        else:
            q = queues.get(a) or []
            e = q.pop(0) if q else None
        if e:
            out[t["id"]] = e
    return out


def build(plan: dict, amounts: dict, start_ts: float | None, moves: dict | None = None,
          done: dict | None = None, forecast: dict | None = None, events: list[dict] | None = None,
          big: bool = False) -> dict:
    """The schedule of a batch.

    start_ts: day 0 (None for a batch not started: days only, nothing done).
    moves / forecast: {stage: ts}; done: {task id: (event id, ts)} ticked by
    hand; events: the entries that do tasks (addition, press, dilution,
    step). A stage is logged by the entry of one of its tasks or the first
    addition at it (the earliest counts) — not by the entry of an addition's
    task some days after it. big: the amounts texts in kg and L (sake/units.py).
    """
    to_day = (lambda ts: (ts - start_ts) / DAY) if start_ts is not None else None
    mv, fc = ({k: to_day(v) for k, v in (d or {}).items()} if to_day else {} for d in (moves, forecast))
    plan_tasks = plan.get("tasks") or []
    stage_day = {s["name"]: float(s["day"]) for s in plan["stages"]}
    pday = {}
    for t in plan_tasks:
        base = 0.0 if t["anchor"] == ANCHOR_START else stage_day.get(t["anchor"])
        pday[t["id"]] = None if base is None else base + t["offset"]
    names = {a["id"]: a["name"] for a in plan.get("additions") or [] if a.get("id")}
    links = link_events(plan_tasks, pday, events, names) if to_day else {}
    later = {t["id"] for t in plan_tasks if add_of(t) and t["offset"]}      # added days after their stage
    logged = {}
    if to_day:
        for e in events or []:
            d = e.get("data") or {}
            st = d.get("stage") if e.get("kind") == "addition" and d.get("task") not in later else None
            if st in stage_day:
                logged[st] = min(logged.get(st, e["ts"]), e["ts"])
        for t in plan_tasks:
            e = links.get(t["id"])
            if e and t["anchor"] in stage_day and t["id"] not in later:
                logged[t["anchor"]] = min(logged.get(t["anchor"], e["ts"]), e["ts"])
    anc = anchors(plan, {k: to_day(v) for k, v in logged.items()}, mv, fc)
    at = {a["name"]: a for a in anc}
    ts = (lambda d: start_ts + d * DAY) if start_ts is not None else (lambda d: None)
    press = press_stage(plan_tasks)
    for a in anc:
        a["ts"] = ts(a["day"])
        a["logs"] = "press" if a["name"] == press else next(
            (t["action"] for t in plan_tasks if t["anchor"] == a["name"] and t["action"] and not add_of(t)), "")
    tasks = []
    for t in plan_tasks:
        a = at.get(t["anchor"])
        if not a:
            continue
        day = a["day"] + t["offset"]
        e, ev = links.get(t["id"]), (done or {}).get(t["id"]) if to_day else None
        tasks.append({**t, "day": day, "plan_day": pday[t["id"]], "ts": ts(day), "source": a["source"],
                      "amounts_text": amounts_text(plan, amounts, t, big),
                      "done_ts": e["ts"] if e else ev[1] if ev else None,
                      "done_event": e.get("id") if e else ev[0] if ev else None,
                      "done_by": "entry" if e else "tick" if ev else None,
                      "done_kind": e["kind"] if e else None})
    tasks.sort(key=lambda t: t["day"])        # stable: same day keeps the plan order
    return {"anchors": anc, "tasks": tasks, "press": press}
