"""A started batch: stored events -> evaluated measurements, forecast, chart data.

Works on plain dicts as brewing.py stores them, so it is testable without the
web server.

  batch  {plan, amounts, settings, started, finished, ...}
  event  {id, ts, kind, data, note, excluded}
         kind "measurement": data holds the readings (MEASUREMENT_FIELDS)
         kind "note": text only
         kind "rice": a rice lot (kakemai or koji): dry input and the gross
               weight + tares after each handling stage
         kind "addition": what went into the batch at a stage: water,
               kakemai and koji (as weighed, optionally from a lot), extras
         kind "task": a task of the schedule done (data.task = its id)
         kind "press": sake pressed {volume_l, abv?, kasu_g?} (sake/pressing.py)
         kind "dilution": water added after pressing {water_ml, target_abv?, abv?}
         kind "step": a step after pressing (ori-biki, filtration, hiire,
                  storage, bottling …) (sake/finishing.py)
         kind "analysis": an analysis of the finished sake, not part of the
                  moromi course (sake/finishing.py)
         kind "tasting": taste profile, aromas, off-flavours, rating (sake/tasting.py)
         kind "consume": consumables used for the batch (disinfectant, filter
               paper …) {rows: [{inv_lot | lot_ref, qty}]} in the items' units

Where an amount came from: lot rows [{inv_lot | lot_ref, qty}] (sake/inventory.py
lot_rows): a rice lot's dry input (lots) and koji-kin (kin_lots), each extra
of an addition (lots); several rows when one lot did not hold enough.

Moromi day 1 is the logged addition of the Tomezoe stage, else its planned
day. Once additions are logged, dissolution uses the water and dry rice
actually added up to each measurement, and ΔBé over an addition is marked.

With a reference course (sake/reference.py) the measurements are judged
against it; the "very fast" ΔBé warning is then off (the reference says what
is fast for this recipe), the stall and molality limits stay.
"""

from __future__ import annotations

import math
from dataclasses import asdict

from . import analysis as A
from . import costs as C
from . import finishing as FN
from . import forecast as F
from . import inventory as INV
from . import koji as K
from . import plan as P
from . import pressing as PR
from . import reference as RF
from . import calc as CALC
from . import schedule as S
from . import tasting as TS
from . import recipe as R
from . import rice as RICE
from . import units as UN
from .analysis import DAY

EVENT_KINDS = ("measurement", "note", "rice", "addition", "task", "press", "dilution", "step", "analysis",
               "tasting", "consume")
EVENT_KINDS_BEFORE_START = ("rice", "consume")   # koji is made before day 0

RICE_KINDS = ("kakemai", "koji")
RICE_STAGES = {"kakemai": ("soaked", "steamed"), "koji": RICE.STAGES}

# Readings of a measurement, all optional. Acidity and amino acidity as
# san-do / amino-san-do; titrated, the NaOH used (acid_ml, amino_ml) is kept
# with the setup and gives the san-do (sake/calc.py acids). The density as
# pycnometer weights, SG, or a Baumé / nihonshu-do reading (baume, smv); abv:
# measured directly. The ways (analysis.WAY_KEYS) say which counts.
MEASUREMENT_FIELDS = ("brix", "flask_empty_g", "flask_water_g", "flask_sample_g", "sg", "baume", "smv", "abv",
                      "temp_c", "acidity", "amino")

# Per batch, editable at any time (not part of the frozen plan).
# Warning limits (plan.WARN_DEFAULTS): the plan's process group holds them; a
# limit in the batch settings overrides the plan's (batches before 2026-12-15
# stored all of them).
WARN_DEFAULTS = P.WARN_DEFAULTS
# moves: schedule anchors (stage name / "press") moved by hand -> unix time
# (until schema 9 a batch kept its own price list here, "prices": dropped, the
# costs come from the inventory)
BATCH_SETTINGS = {"tracker": "", "brix_offset": 0.0, "abv_offset": 0.0, "moves": {}, "experiment": None}


def experiment(v) -> dict | None:
    """A batch marked as an experiment: {what: what was varied, var: a quantity of the
    correlation (sake/catalogue.py, a family's key too) or "", vs: ids of the batches to compare with}."""
    if not isinstance(v, dict):
        return None
    what = str(v.get("what") or "").strip()[:120]
    var = str(v.get("var") or "").strip()[:160]
    var = var if var and all(ch.isascii() and (ch.isalnum() or ch in "_:%.-") for ch in var) else ""
    vs = []
    for x in (v.get("vs") if isinstance(v.get("vs"), list) else [])[:10]:
        if str(x).isdigit() and int(x) > 0 and int(x) not in vs:
            vs.append(int(x))
    return {"what": what, "var": var, "vs": vs} if what or var else None

MAX_OFFSET = 5.0


def as_list(v) -> list:
    """v if it is a list, else none."""
    return v if isinstance(v, list) else []


def one_of(v, allowed, default=None):
    """v if it is one of the allowed texts, else the default."""
    return v if isinstance(v, str) and v in allowed else default


def num(v):
    """float(v), or None for empty, unparsable or non-finite input."""
    if v is None or v == "" or isinstance(v, bool):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def offset(v):
    x = num(v)
    return 0.0 if x is None else max(-MAX_OFFSET, min(MAX_OFFSET, x))


def _text(v, n=60):
    return str(v or "").strip()[:n]


def _tares(v) -> list:
    out = []
    for t in v if isinstance(v, list) else []:
        g = num(t.get("g")) if isinstance(t, dict) else None
        if g is not None:
            out.append({"name": _text(t.get("name"), 40), "g": g})
    return out


def clean_data(kind: str, data) -> dict:
    """Payload of an event, type-checked; empty fields are dropped. Entries
    that do a task of the schedule (addition, press, dilution, step) may name
    it: data.task (sake/schedule.py)."""
    if not isinstance(data, dict):
        return {}
    out = _clean_data(kind, data)
    if kind in S.EVENT_KINDS and _text(data.get("task"), 20):
        out["task"] = _text(data.get("task"), 20)
    return out


def _clean_data(kind: str, data: dict) -> dict:
    if kind == "measurement":
        out = {k: num(data.get(k)) for k in MEASUREMENT_FIELDS}
        out = {k: v for k, v in out.items() if v is not None}
        if _text(data.get("flask")):
            out["flask"] = _text(data.get("flask"))
        return {**CALC.acids(data, out), **A.clean_ways(data)}
    if kind == "rice":
        k = data.get("kind") if data.get("kind") in RICE_KINDS else "kakemai"
        weights = data.get("weights") if isinstance(data.get("weights"), dict) else {}
        w = {}
        for st in RICE_STAGES[k]:
            x = weights.get(st)
            if isinstance(x, dict) and num(x.get("gross_g")) is not None:
                w[st] = {"gross_g": num(x["gross_g"]), "tares": _tares(x.get("tares"))}
                if num(x.get("ts")) is not None:                 # when it was weighed
                    w[st]["ts"] = num(x["ts"])
        out = {"kind": k, "name": _text(data.get("name")), "input_g": num(data.get("input_g")), "weights": w}
        for t in ("soak_h", "steam_min"):                  # how long it was actually soaked / steamed
            if num(data.get(t)) is not None:
                out[t] = max(0.0, num(data[t]))
        if k == "koji" and K.link(data.get("run")):         # its stretch of the fermenter log
            out["run"] = K.link(data["run"])
        rows = INV.entry_lots(data, out["input_g"])           # the rice from inventory lots
        if rows:
            out["lots"] = rows
        if k == "koji":                                       # the koji-kin used
            if num(data.get("kin_g")) is not None:
                out["kin_g"] = max(0.0, num(data["kin_g"]))
            rows = INV.entry_lots(data, out.get("kin_g"), "kin_lots", "kin_lot", "kin_ref")
            if rows:
                out["kin_lots"] = rows
        return out
    if kind == "task":
        return {"task": _text(data.get("task"), 20)}
    if kind == "consume":
        return {"rows": INV.lot_rows(data.get("rows"))}
    if kind == "step":
        return FN.clean_step(data)
    if kind == "analysis":
        return FN.clean_analysis(data)
    if kind == "tasting":
        return TS.clean(data)
    if kind in ("press", "dilution"):
        keys = ("volume_l", "abv", "kasu_g") if kind == "press" else ("water_ml", "target_abv", "abv")
        out = {k: max(0.0, num(data.get(k))) for k in keys if num(data.get(k)) is not None}
        out = {k: v for k, v in out.items() if k not in ("abv", "target_abv") or 0 < v < 100}
        if kind == "dilution" and INV.water_rows(data.get("water_from")):
            out["water_from"] = INV.water_rows(data.get("water_from"))
        if kind == "press" and INV.product_ref(data.get("kasu_item")) and out.get("kasu_g"):
            out["kasu_item"] = INV.product_ref(data.get("kasu_item"))      # the kasu as a lot (inventory_api.py)
        return out
    if kind == "addition":
        out = {"stage": _text(data.get("stage"))}
        for k in ("water_ml", "kakemai_g", "koji_g"):
            v = num(data.get(k))
            if v is not None:
                out[k] = max(0.0, v)
        for k in ("kakemai_lot", "koji_lot"):
            v = num(data.get(k))
            if v is not None:
                out[k] = int(v)
        extras = []
        for x in as_list(data.get("extras")):
            if isinstance(x, dict) and _text(x.get("name")) and num(x.get("amount")) is not None:
                rows = INV.entry_lots(x, num(x.get("amount")))          # the lots it came from
                extras.append({"name": _text(x.get("name")), "amount": num(x.get("amount")),
                               "unit": _text(x.get("unit"), 10) or "g", **({"lots": rows} if rows else {}),
                               **({"item": P.link(x.get("item"))} if P.link(x.get("item")) else {})})
        out["extras"] = extras
        if INV.water_rows(data.get("water_from")):            # water from inventory lots (not tap water)
            out["water_from"] = INV.water_rows(data.get("water_from"))
        return out
    return {}


def check_event(kind: str, data: dict, note: str) -> str | None:
    """Why an event cannot be stored, or None."""
    if kind == "measurement":
        if not any(k not in A.WAY_KEYS and k != "flask" for k in data):
            return "enter at least one reading"
        return A.check_ways(data)
    if kind == "note" and not note.strip():
        return "the note is empty"
    if kind == "rice":
        if not data.get("name"):
            return "give the lot a name"
        if not data.get("input_g"):
            return "enter the dry input weight"
    if kind == "task" and not data.get("task"):
        return "which task?"
    if kind == "consume" and not data.get("rows"):
        return "choose a lot and the amount used"
    if kind == "press" and not data.get("volume_l"):
        return "enter the volume pressed"
    if kind == "dilution" and not data.get("water_ml"):
        return "enter the water added"
    if kind == "step":
        return FN.check_step(data)
    if kind == "analysis":
        return FN.check_analysis(data)
    if kind == "tasting":
        return TS.check(data, note)
    if kind == "addition" and not (data.get("water_ml") or data.get("kakemai_g")
                                   or data.get("koji_g") or data.get("extras")):
        return "enter at least one amount"
    return None


def clean_settings(new, base=None) -> dict:
    out = dict(BATCH_SETTINGS)
    out.update({k: v for k, v in (base or {}).items() if k in BATCH_SETTINGS or k in P.OVERRIDES})
    new = new if isinstance(new, dict) else {}
    if "tracker" in new:
        out["tracker"] = str(new.get("tracker") or "").strip()[:60]
    for k in ("brix_offset", "abv_offset"):
        if k in new:
            out[k] = offset(new.get(k))
    for k, (lo, hi) in P.WARN_RANGE.items():
        v = num(new.get(k)) if k in new else None
        if v is not None:
            out[k] = min(max(v, lo), hi)
    if new.get("end_criterion") in P.END_CRITERIA:
        out["end_criterion"] = new["end_criterion"]
    if num(new.get("done_below")) is not None:
        out["done_below"] = P.done_below(new["done_below"])
    if new.get("end_follows_forecast") is not None:
        out["end_follows_forecast"] = P.flag(new["end_follows_forecast"])
    if "experiment" in new:
        out["experiment"] = experiment(new.get("experiment"))
    if "moves" in new:                       # replaces the whole set
        mv = new.get("moves") if isinstance(new.get("moves"), dict) else {}
        out["moves"] = {str(k)[:60]: num(v) for k, v in mv.items() if num(v) is not None}
    out["moves"] = dict(out.get("moves") or {})
    org = new.get("origin") if "origin" in new else (base or {}).get("origin")
    if isinstance(org, dict):                # where an imported batch came from (set by the import)
        out["origin"] = {"app": str(org.get("app") or "")[:60], "exported": num(org.get("exported")),
                         "imported": num(org.get("imported"))}
    return out


# --------------------------------------------------------------------------
# Rice lots and additions
# --------------------------------------------------------------------------

def rice_targets(plan: dict) -> dict:
    r = plan.get("rice") or {}
    return {st: r.get(st, RICE.DEFAULT_TARGETS[st]) for st in RICE.STAGES}


def lot(ev: dict, targets: dict | None = None) -> dict:
    """A rice lot with net weights, gain per stage and its dry-rice factor."""
    d = ev.get("data") or {}
    inp = d.get("input_g")
    weights = {st: {**w, "net_g": RICE.net(w["gross_g"], [t["g"] for t in w["tares"]])}
               for st, w in (d.get("weights") or {}).items()}
    nets = {st: w["net_g"] for st, w in weights.items()}
    latest = next((st for st in reversed(RICE.STAGES) if nets.get(st)), None)
    latest_g = nets[latest] if latest else inp
    return {
        "id": ev.get("id"), "ts": ev["ts"], "kind": d.get("kind"), "name": d.get("name"),
        "input_g": inp, "weights": weights, "note": ev.get("note") or "",
        "soak_h": d.get("soak_h"), "steam_min": d.get("steam_min"), "run": d.get("run"),
        "report": RICE.stage_report(inp, nets, targets) if inp else {},
        "latest_stage": latest, "latest_g": latest_g,
        # dry rice per gram of the lot as last weighed (rice.dry_equivalent)
        "dry_per_g": RICE.dry_equivalent(1.0, inp, nets) if inp else 1.0,
        # from the inventory: the lots of the rice and of the koji-kin (or external lot numbers)
        "lots": INV.entry_lots(d, inp), "kin_g": d.get("kin_g"),
        "kin_lots": INV.entry_lots(d, d.get("kin_g"), "kin_lots", "kin_lot", "kin_ref"),
    }


def lots(batch: dict, events: list[dict]) -> list[dict]:
    targets = rice_targets(batch["plan"])
    out = [lot(e, targets) for e in sorted((e for e in events if e.get("kind") == "rice"),
                                          key=lambda e: (e["ts"], e.get("id") or 0))]
    used = {}
    for e in events:
        if e.get("kind") == "addition":
            d = e.get("data") or {}
            for k in ("kakemai", "koji"):
                if d.get(k + "_lot") is not None and d.get(k + "_g"):
                    used[d[k + "_lot"]] = used.get(d[k + "_lot"], 0.0) + d[k + "_g"]
    for x in out:
        x["used_g"] = used.get(x["id"], 0.0)
    return out


def additions(events: list[dict], lots_: list[dict], start_ts: float | None, plan: dict | None = None) -> list[dict]:
    """Logged additions with kakemai and koji as dry rice; grain_g: extras the
    plan marks as grain (e.g. nuruk)."""
    by_id = {x["id"]: x for x in lots_}
    out = []
    for e in sorted((e for e in events if e.get("kind") == "addition"),
                    key=lambda e: (e["ts"], e.get("id") or 0)):
        d = e.get("data") or {}
        a = {"id": e.get("id"), "ts": e["ts"], "note": e.get("note") or "",
             "day": None if start_ts is None else (e["ts"] - start_ts) / DAY,
             "stage": d.get("stage") or "", "water_ml": d.get("water_ml"),
             "extras": d.get("extras") or [], "water_from": d.get("water_from") or []}
        for k in ("kakemai", "koji"):
            g, lt = d.get(k + "_g"), by_id.get(d.get(k + "_lot"))
            a[k + "_g"], a[k + "_lot"] = g, d.get(k + "_lot")
            a[k + "_dry_g"] = None if g is None else g * (lt["dry_per_g"] if lt else 1.0)
        a["grain_g"] = P.grain_total_g(plan, a["extras"]) if plan else 0.0
        out.append(a)
    return out


def _sum(items, key):
    vals = [x[key] for x in items if x.get(key) is not None]
    return sum(vals) if vals else None


def _diff(actual, planned):
    return None if actual is None or planned is None else actual - planned


def plan_vs_actual(batch: dict, adds: list[dict]) -> dict:
    """Per stage of the plan: planned amounts, logged amounts and the
    difference. Steps (stages without rice and water) only with additions
    planned or logged at them."""
    plan, am = batch["plan"], batch["amounts"]
    names = [st["name"] for st in plan["stages"]]
    at = S.added_at(plan)                       # where the schedule adds each addition
    first = min(plan["stages"], key=lambda s: s["day"])["name"] if plan["stages"] else None
    where = lambda x: at.get(S.addition_id(plan, x)) or {"stage": x.get("stage") or first, "offset": 0.0, "task": None}
    rows = []
    for st in plan["stages"]:
        sa = P.stage_amounts(am, st["name"])
        # extras: id, the task adding it and its offset (days after the stage)
        planned = {"kakemai_g": sa["kakemai_g"], "koji_g": sa["koji_g"], "water_ml": sa["water_ml"],
                   "extras": [{"name": x["name"], "amount": x["amount"], "unit": x["unit"],
                               "id": S.addition_id(plan, x), "task": w["task"], "offset": w["offset"],
                               **({"item": x["item"]} if x.get("item") else {})}
                              for x in am["additions"] for w in [where(x)] if w["stage"] == st["name"] and x["amount"]]}
        acts = [a for a in adds if a["stage"] == st["name"]]
        if S.is_step(st) and not planned["extras"] and not acts:
            continue
        actual = None
        if acts:
            actual = {"ts": acts[0]["ts"], "day": acts[0]["day"], "ids": [a["id"] for a in acts],
                      "kakemai_g": _sum(acts, "kakemai_dry_g"), "koji_g": _sum(acts, "koji_dry_g"),
                      "water_ml": _sum(acts, "water_ml"),
                      "extras": [x for a in acts for x in a["extras"]]}
        rows.append({"name": st["name"], "day": st["day"], "planned": planned, "actual": actual,
                     "diff": None if not actual else {k: _diff(actual[k], planned[k])
                                                      for k in ("kakemai_g", "koji_g", "water_ml")}})
    other = [a for a in adds if a["stage"] not in names]
    tot_p = {"kakemai_g": am["kakemai_g"], "koji_g": am["koji_g"], "water_ml": am["water_ml"]}
    tot_a = {k: _sum(adds, k2) for k, k2 in (("kakemai_g", "kakemai_dry_g"), ("koji_g", "koji_dry_g"),
                                             ("water_ml", "water_ml"))}
    return {"stages": rows, "other": other, "planned": tot_p, "actual": tot_a,
            "done": all(r["actual"] for r in rows)}


def minerals(batch: dict, adds: list[dict]) -> list[dict]:
    """Extras dosed per litre of total water: planned vs actual concentration.
    Only once every stage of the plan is logged (the water is complete)."""
    water_ml = _sum(adds, "water_ml")
    if not water_ml or not plan_vs_actual(batch, adds)["done"]:
        return []
    out = []
    for x in batch["amounts"]["additions"]:
        if x["basis"] != "water_total":
            continue
        got = [e["amount"] for a in adds for e in a["extras"] if e["name"] == x["name"]]
        amount = sum(got) if got else None
        out.append({"name": x["name"], "unit": x["unit"], "planned_per_l": x["dose"],
                    "planned": x["amount"], "actual": amount,
                    "actual_per_l": None if amount is None else amount / (water_ml / 1000)})
    return out


def totals(batch: dict, adds: list[dict], lots_: list[dict]) -> dict:
    """What went (or goes) into the moromi: per stage the logged amounts, else
    the plan, plus additions outside the plan. Koji and kakemai as dry rice.
    rice_bought_g: the dry input of the rice lots per kind (else as above),
    the rice the costs count."""
    pva = plan_vs_actual(batch, adds)
    t = {"water_ml": 0.0, "koji_g": 0.0, "kakemai_g": 0.0}
    extras, logged, planned = [], False, False
    for r in pva["stages"]:
        src = r["actual"] or r["planned"]
        logged, planned = logged or bool(r["actual"]), planned or not r["actual"]
        for k in t:
            t[k] += src[k] or 0
        extras += src["extras"]
    for a in pva["other"]:
        logged = True
        t["water_ml"] += a["water_ml"] or 0
        t["koji_g"] += a["koji_dry_g"] or 0
        t["kakemai_g"] += a["kakemai_dry_g"] or 0
        extras += a["extras"]
    bought, from_lots = 0.0, []
    for kind in ("koji", "kakemai"):
        got = [x["input_g"] for x in lots_ if x["kind"] == kind and x["input_g"]]
        bought += sum(got) if got else t[kind + "_g"]
        if got:
            from_lots.append(kind)
    return {**t, "rice_g": t["koji_g"] + t["kakemai_g"], "grain_g": P.grain_total_g(batch["plan"], extras),
            "rice_bought_g": bought, "rice_lots": from_lots,
            "extras": extras, "source": "logged + plan" if logged and planned else "logged" if logged else "plan"}


def _took(rows_: list[list[dict]], lot_item: dict | None) -> int | None:
    """The item of the last inventory lot among lot rows (lot id -> item id)."""
    for r in reversed([r for rows in rows_ for r in rows if r.get("inv_lot")]):
        if (lot_item or {}).get(r["inv_lot"]):
            return lot_item[r["inv_lot"]]
    return None


def linked_rice(batch: dict, lots_: list[dict], t: dict, lot_item: dict | None = None) -> list[dict]:
    """Rice not booked from a lot, of a kind the plan links to an inventory
    item, else of a kind the batch booked lots of: [{kind, amount (g), item
    (uid) | item_id}], priced at that item."""
    out = []
    for kind in ("koji", "kakemai"):
        uid = batch["plan"]["links"]["koji_rice" if kind == "koji" else "kakemai"]
        got = [x for x in lots_ if x["kind"] == kind and x["input_g"]]
        g = sum(x["input_g"] - INV.from_lots(x["lots"]) for x in got) if got else t[kind + "_g"]
        took = None if uid else (_took([x["lots"] for x in lots_ if x["kind"] == kind], lot_item)
                                 or _took([x["lots"] for x in lots_], lot_item))
        if (uid or took) and g > 0:
            out.append({"kind": kind, "amount": g, **({"item": uid} if uid else {"item_id": took})})
    return out


def koji_kin(batch: dict, lots_: list[dict], lot_item: dict | None = None) -> dict | None:
    """The koji-kin of a batch for the costs, not booked from a lot: as logged
    with the koji lots, else as planned (g per kg koji rice)."""
    logged = [x for x in lots_ if x["kind"] == "koji" and x.get("kin_g")]
    if logged:
        g = sum(x["kin_g"] - INV.from_lots(x["kin_lots"]) for x in logged)
    else:
        g = batch["amounts"].get("koji_kin_g") or 0.0
    if g <= 1e-9:
        return None
    item = batch["plan"]["links"]["koji_kin"]
    took = None if item else _took([x["kin_lots"] for x in lots_ if x["kind"] == "koji"], lot_item)
    return {"name": "Koji-kin", "amount": g, "unit": "g", **({"item": item} if item else {}),
            **({"item_id": took} if took else {})}


def production(batch: dict, events: list[dict], currency: str = "€", lots_=None, adds=None,
               abv=None, abv_source=None, abv_last=None, inv=None) -> dict:
    """Yield (expected / pressed, dilution) and costs of a batch.

    abv: genshu ABV expected at pressing (forecast); abv_last: last measured.
    inv: {items: inventory prices by name (sake/inventory.py price_index),
    used: what the batch booked from lots (inventory_api.used)}.
    """
    if lots_ is None:
        lots_ = lots(batch, events)
    if adds is None:
        adds = additions(events, lots_, batch.get("started"), batch["plan"])
    t = totals(batch, adds, lots_)

    def of(kind):
        return sorted((e for e in events if e.get("kind") == kind), key=lambda e: (e["ts"], e.get("id") or 0))
    y = PR.summary(batch["plan"], t, abv, abv_source, of("press"), of("dilution"), abv_last)
    pr, dl = y["pressed"], y["dilution"]
    if pr:
        vol = pr["volume_l"]
        dil = dl["added_l"] if dl["added_l"] else (dl["water_l"] or 0.0)
        basis = "pressed"
    else:
        vol, dil, basis = y["expected"]["volume_l"], y["expected"]["water_l"] or 0.0, "expected"
    blend = (batch["plan"].get("water") or {}).get("price_l")
    bk = INV.booked_amounts(events)                       # from inventory lots: costed at the lot prices
    lot_item = {u["lot_id"]: u["item_id"] for u in (inv or {}).get("used") or []}
    extras = []                                           # the parts not booked from lots
    for x in t["extras"]:
        rows = INV.entry_lots(x, x["amount"])
        rest = (x["amount"] or 0) - INV.from_lots(rows)
        if rest > 1e-9:
            took = _took([rows], lot_item)
            extras.append({**x, "amount": rest, **({"item_id": took} if took else {})})
    kin = koji_kin(batch, lots_, lot_item)
    if kin:
        extras.append(kin)
    if inv is not None:
        inv = {**inv, "rice": linked_rice(batch, lots_, t, lot_item)}
    costs = C.summary(max(0.0, t["rice_bought_g"] - bk["rice_g"]), max(0.0, t["water_ml"] - bk["water_ml"]),
                      extras, max(0.0, dil - bk["dilution_ml"] / 1000), vol, vol + dil, blend, inv, currency)
    booked = {(u["event_id"], u["lot_id"]): u for u in (inv or {}).get("used") or []}

    def label(e, r):                   # the item and lot a consumable row booked
        u = booked.get((e.get("id"), r.get("inv_lot")))
        return {**r, **({"name": u["name"], "code": u["code"], "unit": u["unit"], "item_id": u["item_id"],
                         "cost": None if u["price"] is None else r["qty"] * u["price"] / C._per(u["unit"])}
                        if u else {})}
    costs.update(volume_basis=basis, genshu_l=vol, final_l=vol + dil, dilution_l=dil,
                 rice_lots=t["rice_lots"], amounts_source=t["source"],
                 consumables=[{"id": e.get("id"), "ts": e["ts"], "note": e.get("note") or "",
                               "rows": [label(e, r) for r in (e.get("data") or {}).get("rows") or []]}
                              for e in sorted((e for e in events if e.get("kind") == "consume"),
                                              key=lambda e: (e["ts"], e.get("id") or 0))])
    return {"yield": y, "costs": costs}


def moromi_marks(plan: dict, adds: list[dict], start_ts: float) -> dict:
    """When the moromi stages happened: the first stage after the Moto
    (Hatsuzoe) and the Tomezoe stage — logged addition, else the plan."""
    def mark(stage):
        if not stage:
            return None
        got = [a["ts"] for a in adds if a["stage"] == stage["name"]]
        return {"name": stage["name"], "ts": min(got) if got else start_ts + stage["day"] * DAY,
                "planned": not got}
    st = [x for x in plan["stages"] if not S.is_step(x)]
    tome = next((x for x in plan["stages"] if x["name"] == plan["tome_stage"]), None)
    return {"hatsu": mark(st[1] if len(st) > 1 else None), "tome": mark(tome)}


def tome_day(plan: dict) -> float | None:
    for st in plan.get("stages", []):
        if st.get("name") == plan.get("tome_stage"):
            return float(st.get("day") or 0)
    return None


def limits(batch: dict) -> dict:
    """The warning limits that apply: the batch's own, else its plan's."""
    bs = clean_settings(batch.get("settings"))
    pl = P.limits(batch["plan"])
    return {k: bs.get(k, pl[k]) for k in WARN_DEFAULTS}


def course(batch: dict) -> dict:
    """The end of the fermentation that applies: the batch's own setting, else its plan's."""
    bs = clean_settings(batch.get("settings"))
    pl = P.course(batch["plan"])
    return {k: bs.get(k, pl[k]) for k in P.COURSE_DEFAULTS}


def settings(batch: dict, adds: list[dict] | None = None, reference: dict | None = None) -> A.Settings:
    plan, amounts = batch["plan"], batch["amounts"]
    an = plan["analysis"]
    bs, lim = clean_settings(batch.get("settings")), limits(batch)
    start = float(batch["started"])
    tome = [a["ts"] for a in adds or [] if a["stage"] == plan["tome_stage"]]
    td = tome_day(plan)
    return A.Settings(
        start_ts=start,
        tomezoe_ts=min(tome) if tome else None if td is None else start + td * DAY,
        water_l=amounts["water_ml"] / 1000,
        rice_kg=amounts["rice_g"] / 1000,
        grain_kg=P.grain_total_g(plan, amounts.get("additions")) / 1000,
        bound_water_pct=an["bound_water_pct"],
        stall_below=lim["stall_below"] or None,              # 0 = off
        stall_only_above_be=lim["stall_only_above_be"],
        fast_above=None if reference else lim["fast_above"] or None,
        brix_offset=bs["brix_offset"],
        abv_offset=bs["abv_offset"],
    )


def measurement(ev: dict) -> A.Measurement:
    return A.Measurement.of(ev["ts"], ev.get("data") or {}, bool(ev.get("excluded")), ev.get("note") or "")


def _measurements(events):
    return sorted((e for e in events if e.get("kind") == "measurement"),
                  key=lambda e: (e["ts"], e.get("id") or 0))


def _manual_temps(meas):
    return sorted((e["ts"], e["data"]["temp_c"]) for e in meas
                  if (e.get("data") or {}).get("temp_c") is not None)


def _finite(o):
    """JSON-safe copy: NaN / infinity become None."""
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    if isinstance(o, dict):
        return {k: _finite(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_finite(v) for v in o]
    return o


def _span(a, b, n):
    if n < 2 or b <= a:
        return [a]
    return [a + (b - a) * i / (n - 1) for i in range(n)]


def _curves(fc: F.Forecast, rows, from_day, x_end):
    """Points of the fitted lines, for the charts."""
    use = [r for r in rows if not r.excluded and r.baume is not None and r.day >= from_day]
    out = {"decay": None, "linear": None, "ab": None}
    if fc.decay:
        d = fc.decay
        out["decay"] = [[x, d.baume_at(x)] for x in _span(d.first_day, max(d.first_day, x_end), 80)]
    if fc.linear and use:
        lin, e = fc.linear, fc.linear.end_day
        stop = min(x_end, e.value + 1) if e else x_end
        stop = max(stop, use[-1].day)
        out["linear"] = [[x, lin.intercept + lin.slope * x] for x in (use[0].day, stop)]
    if fc.ab:
        ab = fc.ab
        abvs = [r.abv for r in use if r.abv is not None]
        if abvs:
            hi = max(abvs)
            if ab.abv_at_target:
                hi = max(hi, ab.abv_at_target.value)
            hi = min(hi + 0.5, max(abvs) + 10)
            out["ab"] = [[x, ab.intercept + ab.slope * x] for x in (min(abvs), hi)]
    return out


def added_(adds: list[dict]) -> list[A.Addition] | None:
    """Logged additions for the analysis: water in L, rice as dry kg."""
    return [A.Addition(a["ts"], (a["water_ml"] or 0) / 1000,
                       ((a["kakemai_dry_g"] or 0) + (a["koji_dry_g"] or 0)) / 1000,
                       (a.get("grain_g") or 0) / 1000) for a in adds] or None


def evaluate(batch: dict, events: list[dict], temps=None, reference: dict | None = None):
    """(measurement events in time order, analysis rows, temps used, temp source,
    settings, lots, additions)."""
    meas = _measurements(events)
    temps = sorted(temps or [])
    source = "tracker" if temps else None
    if not temps:
        temps = _manual_temps(meas)
        source = "manual" if temps else None
    lots_ = lots(batch, events)
    adds = additions(events, lots_, batch.get("started"), batch["plan"])
    s = settings(batch, adds, reference)
    added = added_(adds)
    rows = A.evaluate([measurement(e) for e in meas], s, additions=added, temps=temps or None)
    return meas, rows, temps, source, s, lots_, adds


def _row_dict(ev, row, reference=None):
    d = asdict(row)
    d["id"] = ev.get("id")
    d["data"] = ev.get("data") or {}
    d["ref"] = RF.compare(reference, row.moromi_day, row.baume, row.abv) if reference else None
    return d


def _ref_derived(p: dict, s: A.Settings, additions) -> dict:
    """What the analysis charts show, for a reference point: BMD (± SD), and
    from its Baumé and ABV extract, molality and dissolution - the latter with
    this batch's rice and water on that day."""
    out = {"bmd": None, "bmd_sd": None, "molality": None, "dissolution": None}
    b, a, m = p["baume"], p["abv"], p["mday"]
    if b is not None and m >= 1:
        out["bmd"] = A.bmd(b, m)
        out["bmd_sd"] = p["baume_sd"] * m
    if b is None or a is None or b >= 144.3:
        return out
    sg = 1 / (1 - b / 144.3)                              # Baumé -> SG (analysis.baume reversed)
    if m >= 1:
        out["molality"] = A.molality(A.extract_g100ml(sg, a), a)
    if s.tomezoe_ts is not None:
        at = s.tomezoe_ts + (m - 1) * DAY
        water, rice = A._amounts_at(at, s, additions)
        grain = A._grain_at(at, s, additions)
        if rice + grain > 0:
            out["dissolution"] = A.dissolution(A.original_extract(sg, a), water, rice, s.bound_water_pct, grain)
    return out


def reference_summary(reference: dict | None, rows, s: A.Settings, additions=None) -> dict | None:
    """The batch's reference course for the view: its points also on the
    batch's day axis (day 0 = start) with the SD that applies, the values of
    the analysis charts, and where the last valid measurement stands against it."""
    if not reference:
        return None
    tome = None if s.tomezoe_ts is None else (s.tomezoe_ts - s.start_ts) / DAY
    pts = [{**p, "day": None if tome is None else tome + p["mday"] - 1,
            "baume_sd": None if p["baume"] is None else p["baume_sd"] or reference["baume_sd"],
            "abv_sd": None if p["abv"] is None else p["abv_sd"] or reference["abv_sd"]}
           for p in reference["points"]]
    for p in pts:
        p.update(_ref_derived(p, s, additions))
    last = next((r for r in reversed(rows) if not r.excluded and r.baume is not None
                 and r.moromi_day is not None), None)
    return {"id": reference.get("id"), "name": reference["name"], "note": reference["note"],
            "baume_sd": reference["baume_sd"], "abv_sd": reference["abv_sd"], "points": pts,
            "span": RF.span(reference),
            "last": None if not last else {"ts": last.ts, "mday": last.moromi_day, "baume": last.baume,
                                           "abv": last.abv,
                                           "cmp": RF.compare(reference, last.moromi_day, last.baume, last.abv)}}


def _ref_warnings(ref: dict | None) -> list[tuple[str, str]]:
    """The last measurement more than 2 SD off the reference: [(code, text)]."""
    last = ref and ref["last"]
    cmp_ = last and last["cmp"]
    out = []
    for key, label, unit, d in (("baume", "Baumé", "", 2), ("abv", "ABV", " %", 1)):
        j = cmp_ and cmp_[key]
        if j and j["level"] == "out":
            out.append((f"ref_{key}", f"{label} {last[key]:.{d}f}{unit} lies {abs(j['z']):.1f} SD "
                       f"{'below' if j['z'] < 0 else 'above'} the reference \"{ref['name']}\" "
                       f"({j['ref']:.{d}f} ± {j['sd']:.{d}f}{unit} on moromi day {last['mday']:.1f})."))
    return out


def _forecast(batch: dict, rows, s: A.Settings):
    """(forecast, from_day, from_mday, end) on the evaluated rows.

    end: what the plan / batch calls the end of the fermentation (course()),
    with its forecast day (decay model, Estimate or None), Baumé and ABV then."""
    plan = batch["plan"]
    target_be = F.target_baume(plan["targets"]["smv"])
    # forecast from a moromi day (Tomezoe = 1, logged else planned); without
    # a Tomezoe the start is moromi day 1
    from_mday = plan["process"]["forecast_from_mday"]
    tome = None if s.tomezoe_ts is None else (s.tomezoe_ts - s.start_ts) / DAY
    from_day = (tome or 0.0) + from_mday - 1
    crs = course(batch)
    done = crs["end_criterion"] == "done"
    # forecast on the measurements converted to the water in the batch now
    # (a water addition is no step in the curve; analysis.as_now)
    fc = F.forecast(A.as_now(rows), target_be, from_day=from_day, planned_press_day=P.press_day(plan, tome),
                    done_below=crs["done_below"] if done else None)
    dc, ab = fc.decay, fc.ab
    end = {"criterion": crs["end_criterion"], "done_below": crs["done_below"],
           "follows": crs["end_follows_forecast"],
           "day": (dc.done_day if done else dc.end_day) if dc else None,
           "be": (dc.done_be if dc else None) if done else target_be,
           "abv": (ab.abv_at_done if done else ab.abv_at_target) if ab else None}
    return fc, from_day, from_mday, end


def end_forecast(batch: dict, events: list[dict]) -> float | None:
    """Day (since the start) the forecast expects the end of the fermentation, else None."""
    if not batch.get("started"):
        return None
    _meas, rows, _temps, _source, s, *_ = evaluate(batch, events)
    end = _forecast(batch, rows, s)[3]
    return end["day"].value if end["day"] else None


def analyze(batch: dict, events: list[dict], temps=None, now: float | None = None, currency: str = "€",
            reference: dict | None = None, inv=None) -> dict:
    """Everything the batch view shows: rows, forecast, temperatures, warnings,
    yield and costs.

    temps: moromi temperature as [(ts, °C)] from the linked tracker; without
    it, temperatures entered with the measurements are used. currency: of
    the inventory prices; inv: inventory prices by name (price_index) and
    what the batch booked from lots (production). reference: the
    reference course of the plan (sake/reference.py, with its id).
    """
    plan = batch["plan"]
    meas, rows, temps, source, s, lots_, adds = evaluate(batch, events, temps, reference)
    ref = reference_summary(reference, rows, s, added_(adds))

    target_be = F.target_baume(plan["targets"]["smv"])
    fc, from_day, from_mday, end = _forecast(batch, rows, s)
    fc_rows = A.as_now(rows)
    # pressing: planned from the (logged, else planned) Tomezoe; once the decay
    # model predicts the end (target reached / fermentation done), that date takes over
    press_day = fc.planned_press_day
    press = {"plan_day": press_day, "day": press_day, "source": "plan"}
    pressed = [e["ts"] for e in events if e.get("kind") == "press"]
    if pressed:
        press.update(day=(min(pressed) - s.start_ts) / DAY, source="logged")
    elif end["day"]:
        press.update(day=end["day"].value, source="forecast")

    last_day = max((r.day for r in rows), default=0.0)
    if now is not None and not batch.get("finished"):
        last_day = max(last_day, (now - s.start_ts) / DAY)
    ends = [last_day] + [d for d in (press_day, press["day"]) if d is not None]
    if ref and ref["points"] and ref["points"][-1]["day"] is not None:
        ends.append(ref["points"][-1]["day"])
    for est in (end["day"], fc.decay.end_day if fc.decay else None, fc.linear.end_day if fc.linear else None):
        if est:
            ends += [v for v in (est.value, est.high) if v is not None]
    x_end = min(max(ends) + 1, last_day + 40)

    warnings = []                                # (code, text); the codes for notifications (notify.py)
    valid = [r for r in rows if not r.excluded and r.baume is not None]
    if valid and not pressed:                    # fermentation warnings end with pressing
        r = valid[-1]
        if r.stall_suspected:
            warnings.append(("stall", f"Possible stall: Baumé dropped less than {s.stall_below:g} per day "
                                      f"twice in a row (last {r.delta_be:.2f})."))
        elif r.rate == "fast":
            warnings.append(("fast", f"Very fast: Baumé dropped {r.delta_be:.2f} per day "
                                     f"(more than {s.fast_above:g})."))
    lim = limits(batch)
    mol = next((r for r in reversed(valid) if r.molality is not None), None)
    if pressed:
        pass
    elif mol and lim["molality_limit"] and mol.molality >= lim["molality_limit"]:      # 0 = off
        warnings.append(("molality_limit", f"Molality {mol.molality:.2f} mol/kg is at the yeast's limit "
                         f"({lim['molality_limit']:g}): fermentation may stop — consider adding water."))
    elif mol and lim["molality_warn"] and mol.molality >= lim["molality_warn"]:
        warnings.append(("molality_warn", f"Molality {mol.molality:.2f} mol/kg is close to the yeast's limit "
                         f"(caution above {lim['molality_warn']:g})."))
    if not pressed:
        warnings += _ref_warnings(ref)
    if end["criterion"] == "target" and fc.decay and fc.decay.end_day is None and not pressed:
        warnings.append(("floor_above_target", f"At this pace Baumé levels out at {fc.decay.floor_be:.2f}, "
                                               f"above the target {target_be:.2f}."))

    warnings += method_warnings(rows)
    tome_logged = any(a["stage"] == plan["tome_stage"] for a in adds)
    finishing = FN.summary(events, s.brix_offset, s.abv_offset)
    if adds and not tome_logged and not pressed and valid and valid[-1].moromi_day and valid[-1].moromi_day >= 1:
        warnings.append(("tome_not_logged",
                         f"{plan['tome_stage']} is not logged yet: moromi days count from its planned day."))

    return _finite({
        "settings": {**asdict(s), "tomezoe_planned": not tome_logged},
        "moromi": moromi_marks(plan, adds, s.start_ts),
        "limits": lim,
        "limit_defaults": P.limits(plan),           # the plan's (from its template)
        "course_defaults": P.course(plan),
        "stages": [{"name": st["name"], "day": st["day"], "step": S.is_step(st)} for st in plan["stages"]],
        "lots": lots_,
        "additions": adds,
        "plan_vs_actual": plan_vs_actual(batch, adds),
        "minerals": minerals(batch, adds),
        **production(batch, events, currency, lots_, adds, inv=inv,
                     abv=end["abv"].value if end["abv"] else None,
                     abv_source="forecast",
                     abv_last=next((r.abv for r in reversed(rows) if not r.excluded and r.abv is not None), None)),
        "rows": [_row_dict(e, r, reference) for e, r in zip(meas, rows)],
        "reference": ref,
        "notes": [{"id": e.get("id"), "ts": e["ts"], "note": e.get("note") or ""}
                  for e in events if e.get("kind") == "note"],
        "finishing": finishing,
        "abv_check": A.abv_check(_abv_pairs(rows, finishing["analyses"]), s.abv_offset),
        "tastings": TS.summary(events),
        "forecast": {
            "target_be": target_be,
            "target_abv": plan["targets"]["abv"],
            "from_day": from_day,
            "from_mday": from_mday,
            "end": {**end, "day": asdict(end["day"]) if end["day"] else None,
                    "abv": asdict(end["abv"]) if end["abv"] else None},
            "press": press,
            "linear": asdict(fc.linear) if fc.linear else None,
            "decay": asdict(fc.decay) if fc.decay else None,
            "ab": asdict(fc.ab) if fc.ab else None,
            "deviation_vs_plan": fc.deviation_vs_plan(),
            "curves": _curves(fc, fc_rows, from_day, x_end),
            "converted": any(r.baume_now is not None for r in rows),
        },
        "x_end": x_end,
        "now": A.now_basis(rows, s, added_(adds)),
        "temps": [[t, round(v, 2)] for t, v in temps],
        "temp_source": source,
        "warnings": [t for _, t in warnings],
        "warning_codes": [c for c, _ in warnings],
    })


def method_warnings(rows) -> list[tuple[str, str]]:
    """A warning per series measured another way than before (the last change)."""
    out = []
    for series, what in (("density", "Density (Baumé, SMV)"), ("abv", "ABV")):
        ch = [r for r in rows if not r.excluded and (r.method_change or {}).get(series)]
        if not ch:
            continue
        last, c = ch[-1], ch[-1].method_change[series]
        when = (f"moromi day {int(last.moromi_day)}" if last.moromi_day is not None and last.moromi_day >= 1
                else f"day {int(last.day)}")
        more = f", {len(ch)} changes" if len(ch) > 1 else ""
        text = (f"{what}: measured another way since {when} ({c['from_label']} → {c['to_label']}{more}); "
                "values before and after may not be comparable.")
        if c["basis"]:
            text += " Different reference (15/4 °C vs. room temperature): about 0.1 Bé / 1 SMV apart."
        out.append((f"method_{series}", text))
    return out


def _abv_pairs(rows, analyses) -> list[tuple[float, float]]:
    """(measured, from Brix + SG) of the valid measurements and the analyses that have both."""
    out = []
    for r in [{"abv": r.abv, "abv_by": r.abv_by, "abv_alt": r.abv_alt, "abv_alt_by": r.abv_alt_by}
              for r in rows if not r.excluded] + list(analyses):
        if r["abv"] is None or r["abv_alt"] is None or A.ABV_FORMULA not in (r["abv_by"], r["abv_alt_by"]):
            continue
        calc, read = (r["abv"], r["abv_alt"]) if r["abv_by"] == A.ABV_FORMULA else (r["abv_alt"], r["abv"])
        out.append((read, calc))
    return out


def preview(batch: dict, events: list[dict], draft: dict, reference: dict | None = None) -> dict | None:
    """The analysis row a draft measurement would get, among the stored ones.

    draft: an event dict; with an id it replaces that stored event (editing).
    """
    draft = {**draft, "kind": "measurement", "id": draft.get("id") or -1}
    others = [e for e in events if e.get("id") != draft["id"]]
    meas, rows = evaluate(batch, others + [draft], reference=reference)[:2]
    for e, r in zip(meas, rows):
        if e is draft:
            return _finite(_row_dict(e, r, reference))
    return None


# --------------------------------------------------------------------------
# Schedule
# --------------------------------------------------------------------------

def schedule(batch: dict, events: list[dict], units: str = "auto") -> dict:
    """The tasks of the plan on the batch's calendar (sake/schedule.py): stages
    logged (their tasks' entries, additions) or moved by hand shift what
    follows; the pressing stage can follow the forecast. Before the start:
    days only, nothing done. units: the setting of the amounts (sake/units.py)."""
    plan, start = batch["plan"], batch.get("started")
    big = UN.big(units, (batch.get("amounts") or {}).get("rice_g"))
    if not start:
        return S.build(plan, batch["amounts"], None, big=big)
    done = {}
    for e in sorted((e for e in events if e.get("kind") == "task"), key=lambda e: e["ts"]):
        done.setdefault((e.get("data") or {}).get("task"), (e.get("id"), e["ts"]))
    moves = clean_settings(batch.get("settings"))["moves"]
    # the end step follows the forecast (if so set), unless logged or moved by hand
    press, fc = S.press_stage(plan["tasks"]), None
    if press and press not in moves and not any(e.get("kind") == "press" for e in events) \
            and course(batch)["end_follows_forecast"]:
        d = end_forecast(batch, events)
        fc = {press: start + d * DAY} if d is not None else None
    return S.build(plan, batch["amounts"], start, moves, done, fc, events, big)
