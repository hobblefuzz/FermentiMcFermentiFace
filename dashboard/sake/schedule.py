"""Brewing schedule: the tasks of a plan placed on the calendar of a batch.

A task hangs on an anchor: "start" (day 0), a stage of the plan, "press"
(pressing), or "task:<id>": a step after pressing planned as a task (a
milestone, see actions). Its day = the anchor's day + its offset in days.

Anchors shift: a stage that is logged (an addition) or moved by hand takes
that time, and every later stage still to come moves by the same delay.
Pressing follows the pressing stage of the plan (tome_stage +
schedule.press_after_tome) unless it is moved by hand. A milestone takes the
time its step is logged (or moved by hand to), and the tasks on it follow.

Actions: what logging a task means. "addition" (the addition of the stage
the task hangs on), "press", "dilution", "step:<step>" (sake/finishing.py
STEPS). A task with an action is done when its entry is logged: an entry
names its task (data.task), else the entries of an action go to its tasks
in planned order (additions: the first one of the stage, pressing: the
first one). Ticking by hand (a "task" event) stays possible.

Days are counted from the start of the batch (day 0, may be fractional).
The default tasks follow the sheet "Zeitplan" of the recipe spreadsheet.
"""

from __future__ import annotations

import re

DAY = 86400.0
ANCHOR_START, ANCHOR_PRESS = "start", "press"
TASK_ANCHOR = "task:"                 # "task:<id>": a milestone task as the anchor
AMOUNTS = ("", "stage", "yeast")      # what the task lists: nothing, the stage's amounts, the yeast
STEP_LABELS = {"oribiki": "Ori-biki", "filtration": "Filtration", "hiire": "Hiire", "storage": "Storage",
               "bottling": "Bottling", "other": "Other step"}          # as sake/finishing.py STEPS
ACTIONS = {"": "", "addition": "Addition", "press": "Pressing", "dilution": "Dilution",
           **{f"step:{k}": v for k, v in STEP_LABELS.items()}}
EVENT_KINDS = ("addition", "press", "dilution", "step")             # the entries that do tasks


def is_milestone(t: dict) -> bool:
    """Steps after pressing (and dilutions) carry tasks: they can be anchors."""
    a = t.get("action") or ""
    return a == "dilution" or a.startswith("step:")


def event_action(e: dict) -> str:
    """The action an entry does: addition, press, dilution, step:<step>."""
    if e.get("kind") == "step":
        return "step:" + ((e.get("data") or {}).get("step") or "other")
    return e.get("kind") or ""


def milestone_labels(tasks: list[dict]) -> dict:
    """task id -> the name of a milestone: its step, numbered when the plan
    has more than one ("Hiire 1", "Hiire 2")."""
    ms = [t for t in tasks if is_milestone(t)]
    out = {}
    for t in ms:
        same = [x for x in ms if x["action"] == t["action"]]
        lbl = ACTIONS[t["action"]]
        out[t["id"]] = f"{lbl} {same.index(t) + 1}" if len(same) > 1 else lbl
    return out

DEFAULT_TASKS = [
    {"anchor": "Moto", "offset": 0, "temp": "7 °C", "amounts": "stage", "action": "addition",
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
    {"anchor": "press", "offset": -5, "temp": "10 °C",
     "name": "Optional: add the remaining water (yodan) to lower the alcohol."},
    {"anchor": "press", "offset": -2, "temp": "≤ 4 °C",
     "name": "Cold crash: cool to 4 °C at most.", "note": "Better settling, less oxidation when pressing."},
    {"anchor": "press", "offset": 0, "temp": "4 °C", "action": "press",
     "name": "Joso (pressing): pour off the liquid; fill the mash into cloth bags and let it drip or press it (e.g. 12 h, turn the bags, 12 h more).",
     "note": "A little activity left uses up oxygen: better quality."},
    {"id": "oribiki", "anchor": "press", "offset": 0, "temp": "10 °C", "action": "step:oribiki",
     "name": "Secondary fermentation: fill the sake to the brim into a carboy, keep at 10 °C; 2–7 days after it has finished rack it off the lees.",
     "note": "Optional: 2 g potassium metabisulfite per 20 L."},
    {"id": "hiire1", "anchor": "task:oribiki", "offset": 14, "temp": "60–65 °C", "action": "step:hiire",
     "name": "Pasteurisation 1: rack off the lees, pasteurise, cool.", "note": "Stops the residual fermentation and the enzymes."},
    {"id": "storage", "anchor": "task:hiire1", "offset": 0, "temp": "as cold as possible", "action": "step:storage",
     "name": "Clarify and age: fill the carboy to the top, keep it cold and dark; optional fining (bentonite) or filtering; age at least 6 weeks."},
    {"anchor": "task:storage", "offset": 42, "temp": "60–65 °C", "action": "step:bottling",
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
        a = t.get("anchor")
        anchor = a if a in anchors or (isinstance(a, str) and a.startswith(TASK_ANCHOR)) else None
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
        action = t.get("action") if t.get("action") in ACTIONS else ""
        if action == "addition" and anchor not in stage_names:      # the addition of the stage it hangs on
            action = ""
        out.append({"id": tid, "anchor": anchor[:60], "offset": _f(t.get("offset")),
                    "name": str(t.get("name") or "").strip()[:500] or "Task",
                    "temp": str(t.get("temp") or "").strip()[:40],
                    "amounts": t.get("amounts") if t.get("amounts") in AMOUNTS else "",
                    "note": str(t.get("note") or "").strip()[:500], "action": action})
    # a task anchor must name a milestone, without a loop; else the task hangs on pressing
    by_id = {t["id"]: t for t in out}

    def ok(t, seen):
        if not t["anchor"].startswith(TASK_ANCHOR):
            return True
        m = by_id.get(t["anchor"][len(TASK_ANCHOR):])
        return bool(m) and is_milestone(m) and m["id"] not in seen and ok(m, seen | {m["id"]})
    for t in out:
        if not ok(t, {t["id"]}):
            t["anchor"] = ANCHOR_PRESS
    return out


_PRESS_WORDS = ("joso", "press")
_STEP_WORDS = [("step:bottling", r"bottl|abfüll"), ("step:hiire", r"hiire|pasteur"),
               ("step:oribiki", r"ori-?biki|\brack"), ("step:storage", r"\bage\b|\bageing|\baging|storage|\bstore\b|matur|lager"),
               ("step:filtration", r"filt"), ("dilution", r"dilut|verdünn|warimizu")]


def suggest_actions(tasks: list[dict], stage_names: list[str], end_name: str = "Pressing") -> list[dict]:
    """Actions for tasks written before there were any (schema 10), by their
    wording: a stage's amounts task logs its addition, the end step logs the
    pressing, tasks after it the steps (bottling, hiire, ori-biki, storage,
    filtration, dilution). Tasks after pressing then hang on the step before
    them, at the same planned day: a step logged later moves what follows."""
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
    press = next((t for t in out if t["anchor"] == ANCHOR_PRESS and not t["offset"]
                  and t["name"].lower().startswith((end, *_PRESS_WORDS))), None)
    if press:
        press["action"] = "press"
    for t in out:
        if t["anchor"] == ANCHOR_PRESS and t["offset"] >= 0 and t is not press and not t.get("action"):
            low = t["name"].lower()
            t["action"] = next((a for a, rx in _STEP_WORDS if re.search(rx, low)), "")
    # tasks after pressing on the last milestone up to their day (list order on the same day)
    after = [(i, t) for i, t in enumerate(out) if t["anchor"] == ANCHOR_PRESS and t["offset"] > 0]
    ms = [(i, t, t["offset"]) for i, t in enumerate(out) if t["anchor"] == ANCHOR_PRESS and is_milestone(t)]
    for i, t in after:
        cand = [(o, j, m) for j, m, o in ms if m is not t and (o < t["offset"] or (o == t["offset"] and j < i))]
        if cand:
            o, _, m = max(cand, key=lambda x: (x[0], x[1]))
            t["anchor"], t["offset"] = TASK_ANCHOR + m["id"], t["offset"] - o
    for t in out:
        t.setdefault("action", "")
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


def link_events(tasks: list[dict], plan_days: dict, events: list[dict] | None) -> dict:
    """task id -> the entry that did the task (an event dict): the entry
    naming the task, else the first addition of the stage, the first
    pressing, the dilutions and steps in turn to their tasks by planned day."""
    evs = sorted((e for e in events or [] if e.get("kind") in EVENT_KINDS),
                 key=lambda e: (e["ts"], e.get("id") or 0))
    act = {t["id"]: t.get("action") or "" for t in tasks}
    by_id = {t["id"]: t for t in tasks}
    out, used = {}, set()
    for e in evs:                                   # named by the entry (logged from the task)
        tid = (e.get("data") or {}).get("task")
        if tid in act and tid not in out and act[tid] and act[tid] == event_action(e) and (
                act[tid] != "addition" or by_id[tid]["anchor"] == (e.get("data") or {}).get("stage")):
            out[tid] = e
            used.add(id(e))
    first = {}
    for e in evs:
        key = ("addition", (e.get("data") or {}).get("stage")) if e["kind"] == "addition" else \
              ("press", None) if e["kind"] == "press" else None
        if key:
            first.setdefault(key, e)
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
        if a == "addition":
            e = first.get(("addition", t["anchor"]))
        elif a == "press":
            e = first.get(("press", None))
        else:
            q = queues.get(a) or []
            e = q.pop(0) if q else None
        if e:
            out[t["id"]] = e
    return out


def build(plan: dict, amounts: dict, start_ts: float | None, logged: dict | None = None,
          moves: dict | None = None, done: dict | None = None, forecast: dict | None = None,
          events: list[dict] | None = None) -> dict:
    """The schedule of a batch.

    start_ts: day 0 (None for a batch not started: days only).
    logged / moves / forecast: {anchor: ts}; done: {task id: (event id, ts)}
    ticked by hand; events: the entries that do tasks with an action
    (addition, press, dilution, step). Milestones (steps after pressing)
    are anchors too ("task:<id>"), moved by hand under that name.
    """
    to_day = (lambda ts: (ts - start_ts) / DAY) if start_ts is not None else None
    lg, mv, fc = ({k: to_day(v) for k, v in (d or {}).items()} if to_day else {} for d in (logged, moves, forecast))
    anc = anchors(plan, lg, mv, fc)
    at = {a["name"]: a for a in anc}
    ts = (lambda d: start_ts + d * DAY) if start_ts is not None else (lambda d: None)
    plan_tasks = plan.get("tasks") or []
    by_id = {t["id"]: t for t in plan_tasks}
    labels = milestone_labels(plan_tasks)

    def anchor_of(t):
        a = t["anchor"]
        return by_id.get(a[len(TASK_ANCHOR):]) if a.startswith(TASK_ANCHOR) else None

    pday, memo = {}, {}

    def plan_day(t, depth=0):                       # without anything logged or moved
        if t["id"] not in pday:
            m = anchor_of(t)
            base = (plan_day(m, depth + 1) if m and depth < 50 else None) if t["anchor"].startswith(TASK_ANCHOR) \
                else (at[t["anchor"]]["plan_day"] if t["anchor"] in at else None)
            pday[t["id"]] = None if base is None else base + t["offset"]
        return pday[t["id"]]
    for t in plan_tasks:
        plan_day(t)
    links = link_events(plan_tasks, pday, events) if to_day else {}

    def when(t, depth=0):                           # (day, source) of a task in this batch
        if t["id"] in memo:
            return memo[t["id"]]
        key, e = TASK_ANCHOR + t["id"], links.get(t["id"])
        if is_milestone(t) and e:
            r = (to_day(e["ts"]), "logged")
        elif is_milestone(t) and key in mv:
            r = (mv[key], "moved")
        else:
            if t["anchor"].startswith(TASK_ANCHOR):
                m = anchor_of(t)
                d, src = when(m, depth + 1) if m and depth < 50 else (None, None)
                r = (None if d is None else d + t["offset"], src)
            else:
                a = at.get(t["anchor"])
                r = (None if not a or a["day"] is None else a["day"] + t["offset"], a["source"] if a else None)
            if is_milestone(t) and r[1] in ("logged", "moved"):    # follows them: not logged itself
                r = (r[0], "shifted")
        memo[t["id"]] = r
        return r
    for t in plan_tasks:                            # milestones as anchors (after pressing)
        if is_milestone(t):
            d, src = when(t)
            if d is not None:
                anc.append({"name": TASK_ANCHOR + t["id"], "label": labels[t["id"]], "plan_day": pday[t["id"]],
                            "day": d, "source": src})
    for a in anc:
        a["ts"] = ts(a["day"])
        a.setdefault("label", None)
    tasks = []
    for t in plan_tasks:
        day, src = when(t)
        if day is None:
            continue
        e, ev = links.get(t["id"]), (done or {}).get(t["id"])
        m = anchor_of(t)
        tasks.append({**t, "day": day, "plan_day": pday[t["id"]], "ts": ts(day), "source": src,
                      "amounts_text": amounts_text(plan, amounts, t),
                      "anchor_label": labels.get(m["id"]) if m else None,
                      "label": labels.get(t["id"]),
                      "done_ts": e["ts"] if e else ev[1] if ev else None,
                      "done_event": e.get("id") if e else ev[0] if ev else None,
                      "done_by": "entry" if e else "tick" if ev else None,
                      "done_kind": e["kind"] if e else None})
    tasks.sort(key=lambda t: t["day"])        # stable: same day keeps the plan order
    return {"anchors": anc, "tasks": tasks}
