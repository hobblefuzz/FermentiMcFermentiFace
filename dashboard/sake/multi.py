"""Several batches side by side (the Analysis view, analysis_api.py).

Courses: the valid measurements of each batch over the moromi day (Tomezoe =
day 1) or the day since the start, interpolated linearly onto whole days
within the batch's own measured span (nothing beyond it); per day the
spread over the batches: n, mean, SD (n - 1), min, max.

Figures: per batch the plan, course, finished-sake and tasting key figures
from its analysis (sake/batch.py analyze), and per figure the spread over
the batches.

A reference course from the spread: per moromi day where at least two
batches have a value, the mean with the observed SD (not below a floor, so
a reference from very similar batches is not stricter than a measurement).

Day values (the correlation within batches, sake/correlation.py within):
per batch the valid measurements on their whole moromi day (several on one
day: their mean; no values made up between measurements), as they are or
as the change per day since the previous day with a value (at most MAX_GAP
days before), and pairs of x on a day with y LAG days later.
"""

from __future__ import annotations

import math

from . import analysis as A
from . import catalogue as CAT
from . import water as W

DAY = 86400.0
COURSES = {  # key: (label, unit, row field)
    "baume": ("Baumé", "°Bé", "baume"),
    "abv": ("ABV", "% vol", "abv"),
    "smv": ("SMV", "", "smv"),
    "bmd": ("BMD", "°Bé·d", "bmd"),
    "delta_be": ("ΔBé per day", "°Bé/d", "delta_be"),
    "temp": ("Moromi temperature", "°C", "temp_mean"),
}
AXES = ("mday", "day")
SD_FLOOR = {"baume": 0.2, "abv": 0.3}
MIN_N = 2                       # batches a day needs for the band and for a reference point

DAY_VARS = [(q.key, q.label, q.unit, q.decimals, q.level) for q in CAT.DAY]   # key, label, unit, decimals, level
DAY_MODES = ("value", "change")
MAX_GAP = 2                     # days: a change per day only from a value at most this far back
MAX_LAG = 3

# key, group, label, unit, decimals (sake/catalogue.py): the key figures table shows the core ones,
# the correlation knows all
FIGURES = [(q.key, q.group, q.label, q.unit, q.decimals) for q in CAT.BATCH if q.core]
VARIABLES = [(q.key, q.group, q.label, q.unit, q.decimals) for q in CAT.BATCH]


def _f(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


def series(rows: list[dict], key: str, axis: str = "mday", start_ts: float | None = None) -> list[tuple[float, float]]:
    """(x, value) of the valid measurements (analysis rows), in time order."""
    field = COURSES[key][2]
    out = []
    for r in rows:
        if r.get("excluded"):
            continue
        x = r.get("moromi_day") if axis == "mday" else r.get("day")
        y = _f(r.get(field))
        if _f(x) is not None and y is not None:
            out.append((float(x), y))
    out.sort()
    return out


def on_days(pts: list[tuple[float, float]]) -> dict[int, float]:
    """The series on whole days inside its span (linear between neighbours);
    a measurement on a whole day is taken as it is."""
    if not pts:
        return {}
    out = {}
    for d in range(math.ceil(pts[0][0] - 1e-9), math.floor(pts[-1][0] + 1e-9) + 1):
        for (x0, y0), (x1, y1) in zip(pts, pts[1:] + [pts[-1]]):
            if abs(x0 - d) < 1e-9:
                out[d] = y0
                break
            if x0 < d < x1:
                out[d] = y0 + (y1 - y0) * (d - x0) / (x1 - x0)
                break
    return out


def day_values(rows: list[dict], key: str) -> dict[int, float]:
    """{whole moromi day: value} of the valid measurements (rows of the
    analysis); acidity and amino from the measurement's own data."""
    per = {}
    for r in rows:
        if r.get("excluded") or _f(r.get("moromi_day")) is None:
            continue
        v = _f((r.get("data") or {}).get(key)) if key in ("acidity", "amino") else _f(r.get(key))
        if v is not None:
            per.setdefault(round(r["moromi_day"]), []).append(v)
    return {d: sum(v) / len(v) for d, v in sorted(per.items())}


def changes(vals: dict[int, float]) -> dict[int, float]:
    """The change per day on each day since the day with a value before (at most MAX_GAP back)."""
    days, out = sorted(vals), {}
    for a, b in zip(days, days[1:]):
        if b - a <= MAX_GAP:
            out[b] = (vals[b] - vals[a]) / (b - a)
    return out


def day_pairs(rows: list[dict], x: str, y: str, xmode="value", ymode="value", lag: int = 0) -> list[tuple]:
    """[(day, x on the day, y LAG days later)] of one batch."""
    xv, yv = day_values(rows, x), day_values(rows, y)
    if xmode == "change":
        xv = changes(xv)
    if ymode == "change":
        yv = changes(yv)
    return [(d, xv[d], yv[d + lag]) for d in sorted(xv) if d + lag in yv]


def stats(values) -> dict:
    v = [x for x in (_f(x) for x in values) if x is not None]
    n = len(v)
    if not n:
        return {"n": 0, "mean": None, "sd": None, "min": None, "max": None}
    m = sum(v) / n
    sd = math.sqrt(sum((x - m) ** 2 for x in v) / (n - 1)) if n > 1 else None
    return {"n": n, "mean": m, "sd": sd, "min": min(v), "max": max(v)}


def band(per_batch: dict[int, dict[int, float]]) -> list[dict]:
    """Per whole day the spread over the batches: {x, n, mean, sd, min, max}."""
    days = sorted({d for g in per_batch.values() for d in g})
    return [{"x": d, **stats([g[d] for g in per_batch.values() if d in g])} for d in days]


def ways(rows: list[dict]) -> dict:
    """How the valid measurements of a batch were measured: {"density": [labels], "abv": [labels]},
    in the order of first use (sake/analysis.py ways)."""
    out = {"density": [], "abv": []}
    for r in rows:
        if r.get("excluded"):
            continue
        for series, key, name in (("density", r.get("density_by"), ""), ("abv", r.get("abv_by"), r.get("abv_name") or "")):
            label = A.way_label(series, key, name) if key else None
            if label and label not in out[series]:
                out[series].append(label)
    return out


def courses(batches: list[dict], axis: str = "mday") -> dict:
    """batches: [{id, rows, start_ts}] -> per course key {series: {id: [[x, y]]}, band}."""
    out = {}
    for key in COURSES:
        ser = {b["id"]: series(b["rows"], key, axis) for b in batches}
        out[key] = {"series": {bid: [list(p) for p in s] for bid, s in ser.items()},
                    "band": band({bid: on_days(s) for bid, s in ser.items()})}
    return out


def reference(batches: list[dict], name: str, floor: dict | None = None) -> dict:
    """A reference course (sake/reference.py) from the Baumé and ABV spread
    over the moromi day: days with at least MIN_N batches."""
    floor = {**SD_FLOOR, **(floor or {})}
    bands = {k: {p["x"]: p for p in band({b["id"]: on_days(series(b["rows"], k, "mday")) for b in batches})}
             for k in ("baume", "abv")}
    pts = []
    for d in sorted(set(bands["baume"]) | set(bands["abv"])):
        p = {"mday": d}
        for k in ("baume", "abv"):
            s = bands[k].get(d)
            if s and s["n"] >= MIN_N:
                p[k] = round(s["mean"], 2)
                p[k + "_sd"] = round(max(s["sd"] or 0.0, floor[k]), 2)
            else:
                p[k] = None
        if p["baume"] is not None or p["abv"] is not None:
            pts.append(p)
    return {"name": name, "points": pts}


def _weighted_mean(temps: list[list[float]]) -> float | None:
    """Time-weighted mean of [ts, value] (trapezoids); one point: its value."""
    if not temps:
        return None
    if len(temps) == 1:
        return temps[0][1]
    area = sum((t1 - t0) * (v0 + v1) / 2 for (t0, v0), (t1, v1) in zip(temps, temps[1:]))
    span = temps[-1][0] - temps[0][0]
    return area / span if span > 0 else sum(v for _, v in temps) / len(temps)


def _wmean(pairs) -> float | None:
    """Mean of (value, weight) pairs with a value and a weight."""
    pairs = [(v, w) for v, w in pairs if _f(v) is not None and _f(w)]
    tot = sum(w for _, w in pairs)
    return sum(v * w for v, w in pairs) / tot if tot else None


def _between(temps, t0, t1) -> list[float]:
    return [v for t, v in temps if t0 <= t < t1 and _f(v) is not None]


def _rice(a: dict, ctx: dict) -> dict:
    """Rice and koji: the rice lots of the batch by kind, weighted by their dry input."""
    out, inv, runs = {}, ctx.get("inv") or {}, ctx.get("koji") or {}
    lots = [x for x in a.get("lots") or [] if _f(x.get("input_g"))]
    gain = lambda x, st: ((x.get("report") or {}).get(st) or {}).get("gain_pct")
    for pre, kind, _ in CAT.RICE_KINDS:
        mine = [x for x in lots if x.get("kind") == kind]
        out[pre + "_soak"] = _wmean((gain(x, "soaked"), x["input_g"]) for x in mine)
        out[pre + "_steam"] = _wmean((gain(x, "steamed"), x["input_g"]) for x in mine)
        out[pre + "_soak_h"] = _wmean((x.get("soak_h"), x["input_g"]) for x in mine)
        out[pre + "_steam_min"] = _wmean((x.get("steam_min"), x["input_g"]) for x in mine)
        out[pre + "_polish"] = _wmean((((inv.get(r.get("inv_lot")) or {}).get("values") or {}).get("polish_pct"), r.get("qty"))
                                      for x in mine for r in x.get("lots") or [])
    koji = [x for x in lots if x.get("kind") == "koji"]
    out["koji_dekoji"] = _wmean((gain(x, "dekoji"), x["input_g"]) for x in koji)
    kin = [x for x in koji if _f(x.get("kin_g"))]
    out["kin_used"] = 1000 * sum(x["kin_g"] for x in kin) / sum(x["input_g"] for x in kin) if kin else None
    for k, *_ in CAT.KOJI_RUN:
        out["kr_" + k] = _wmean(((runs.get(x["id"]) or {}).get(k), x["input_g"]) for x in koji)
    return out


def _water(plan: dict, ctx: dict) -> dict:
    """The ions of the plan's water blend with its salts, from the analyses of the water items."""
    w, by = plan.get("water") or {}, ctx.get("waters") or {}
    out = {"w_" + k: None for k in W.KEYS}
    src = [(s.get("share") or 0.0, by.get(s.get("uid")) or by.get(s.get("name"))) for s in w.get("sources") or []]
    if not src or any(x is None for _, x in src):
        return out
    for k in W.KEYS:
        vals = [W.source_value(x, k) for sh, x in src if sh > 1e-9]
        if all(v is not None for v in vals):
            out["w_" + k] = (sum(sh * (W.source_value(x, k) or 0.0) for sh, x in src)
                             + sum(d * W.salt_value(s, k) for s, d in (w.get("salts") or {}).items() if s in W.SALTS))
    return out


def _after(a: dict) -> dict:
    """After pressing: dilution, pasteurisation, maturation."""
    fin = a.get("finishing") or {}
    steps = fin.get("steps") or []
    pressed = ((a.get("yield") or {}).get("pressed")) or {}
    vol = _f(pressed.get("volume_l"))
    dil = sum((s.get("data") or {}).get("water_ml") or 0.0 for s in steps if s.get("kind") == "dilution") / 1000
    step = lambda name: [s for s in steps if s.get("kind") == "step" and (s.get("data") or {}).get("step") == name]
    hiire, store, bottling = step("hiire"), step("storage"), step("bottling")
    pus = [_f((((s["data"].get("pu") or {}).get("result")) or {}).get("pu")) for s in hiire]
    pus = [p for p in pus if p is not None]
    temps = lambda ss: [s["data"]["temp_c"] for s in ss if _f(s["data"].get("temp_c")) is not None]
    t_press = _f(fin.get("pressed_ts"))
    return {
        "dil_pct": 100 * dil / vol if vol else None,
        "pu": sum(pus) if pus else None,
        "hiire_temp": sum(temps(hiire)) / len(temps(hiire)) if temps(hiire) else None,
        "hiire_n": len(hiire) or None,
        "mature_days": (min(s["ts"] for s in bottling) - t_press) / DAY if bottling and t_press is not None else None,
        "storage_temp": sum(temps(store)) / len(temps(store)) if temps(store) else None,
    }


def _costs(a: dict, ctx: dict) -> dict:
    """Costs per litre genshu by inventory category (an item's category, else what the line is): the
    lines of the costs per litre genshu (cost_l), without the dilution."""
    c = a.get("costs") or {}
    gl, cats = _f(c.get("genshu_l")), ctx.get("items") or {}
    out = {"cost_" + k: None for k, _ in CAT.COST_CATS}
    if not gl:
        return out
    tot = {}
    for ln in c.get("lines") or []:
        cost = _f(ln.get("cost"))
        cat = cats.get(ln.get("item_id")) or ("cons" if ln.get("consumable") else ln.get("key"))
        if cost is not None and cat in dict(CAT.COST_CATS):
            tot[cat] = tot.get(cat, 0.0) + cost
    return {**out, **{"cost_" + k: v / gl for k, v in tot.items()}}


def figures(batch: dict, a: dict, ctx: dict | None = None) -> dict:
    """Key figures of one batch from its record (with plan amounts) and its
    analysis payload (sake/batch.py analyze); ctx (analysis_api.py): the
    inventory lots it used with their fields {inv: {lot id: {values}}}, item
    categories {items: {id: category}}, water items {waters: {uid | name:
    source}}, koji runs {koji: {rice lot id: stats}}."""
    ctx = ctx or {}
    am = batch.get("amounts") or {}
    plan = batch.get("plan") or {}
    pitch = next((_f(x.get("dose")) for x in plan.get("additions") or [] if x.get("basis") == "cells_rice"), None)
    kin = _f((plan.get("rice") or {}).get("kin_g_per_kg"))
    rice_g, koji_g, water_ml = _f(am.get("rice_g")), _f(am.get("koji_g")), _f(am.get("water_ml"))
    s = a.get("settings") or {}
    tome = _f(s.get("tomezoe_ts"))
    pressed = ((a.get("yield") or {}).get("pressed")) or {}
    press_ts = _f(pressed.get("ts"))
    rows = [r for r in a.get("rows") or [] if not r.get("excluded")]
    before = [r for r in rows if press_ts is None or r["ts"] <= press_ts]
    last = lambda k: next((r[k] for r in reversed(before) if _f(r.get(k)) is not None), None)
    t_end = press_ts or (rows[-1]["ts"] if rows else None)
    temps = [t for t in a.get("temps") or [] if tome is not None and t_end is not None and tome <= t[0] <= t_end]
    latest = ((a.get("finishing") or {}).get("latest")) or {}
    T = a.get("tastings") or {}
    drop = max((r for r in rows if _f(r.get("delta_be")) is not None), key=lambda r: r["delta_be"], default=None)
    bmd = max((r for r in before if _f(r.get("bmd")) is not None), key=lambda r: r["bmd"], default=None)
    hatsu = ((a.get("moromi") or {}).get("hatsu")) or {}
    start = _f(s.get("start_ts"))
    out = {
        "rice_kg": rice_g / 1000 if rice_g else None,
        "koji_pct": 100 * koji_g / rice_g if rice_g and koji_g is not None else None,
        "water_ratio": water_ml / rice_g if rice_g and water_ml is not None else None,
        "pitch": pitch / 1e9 if pitch else None,
        "kin": kin or None,
        **_rice(a, ctx),
        **_water(plan, ctx),
        "moto_days": (hatsu["ts"] - start) / DAY if hatsu.get("ts") and not hatsu.get("planned") and start is not None else None,
        "moromi_days": (press_ts - tome) / DAY + 1 if press_ts is not None and tome is not None else None,
        "temp_max": max((v for _, v in temps), default=None),
        "temp_mean": _weighted_mean(temps),
        "temp_min": min((v for _, v in temps), default=None),
        "drop_max": drop["delta_be"] if drop else None,
        "drop_max_day": _f(drop.get("moromi_day")) if drop else None,
        "bmd_max": bmd["bmd"] if bmd else None,
        "bmd_max_day": _f(bmd.get("moromi_day")) if bmd else None,
        "baume_end": last("baume"),
        "abv_end": last("abv"),
        **_after(a),
        **{k: _f((latest.get(k) or {}).get("value")) for k in ("abv", "smv", "acidity", "amino", "ph")},
        "l_per_kg": _f(pressed.get("l_per_kg_rice")),
        "kasu_pct": _f(pressed.get("kasu_pct")),
        "cost_l": _f(((a.get("costs") or {}).get("per_l_genshu"))),
        **_costs(a, ctx),
        "rating": _f(T.get("rating")),
        "tastings": len(T.get("rows") or []) or None,
        "ssi": T.get("ssi"),
        **{"t_" + k: _f(v) for k, v in (T.get("mean") or {}).items()},
    }
    return out


def dynamic(batch: dict, a: dict, ctx: dict | None = None) -> tuple[dict, list]:
    """The families from the data of a batch (sake/catalogue.py): per stage,
    per addition, per inventory field. (values, quantities)."""
    ctx = ctx or {}
    vals, qs = {}, []

    def put(q, v):
        if _f(v) is not None:
            vals[q.key] = v
            qs.append(q)
    adds = a.get("additions") or []
    dry = lambda x: (x.get("koji_dry_g") or 0.0) + (x.get("kakemai_dry_g") or 0.0)
    rice_all, water_all = sum(dry(x) for x in adds), sum(x.get("water_ml") or 0.0 for x in adds)
    temps = a.get("temps") or []
    for name in dict.fromkeys(x["stage"] for x in adds if x.get("stage")):
        mine = [x for x in adds if x["stage"] == name]
        r, k, w = sum(dry(x) for x in mine), sum(x.get("koji_dry_g") or 0.0 for x in mine), sum(x.get("water_ml") or 0.0 for x in mine)
        t0 = min(x["ts"] for x in mine)
        tt = _between(temps, t0, t0 + 12 * 3600)
        put(CAT.stage_q(name, "day"), min((x["day"] for x in mine if _f(x.get("day")) is not None), default=None))
        put(CAT.stage_q(name, "rice"), 100 * r / rice_all if rice_all and r else None)
        put(CAT.stage_q(name, "koji"), 100 * k / r if r else None)
        put(CAT.stage_q(name, "water"), 100 * w / water_all if water_all and w else None)
        put(CAT.stage_q(name, "temp"), sum(tt) / len(tt) if tt else None)
    basis = {x.get("name"): x.get("basis") for x in (batch.get("plan") or {}).get("additions") or []}
    amounts = {}
    for x in adds:
        for e in x.get("extras") or []:
            if e.get("name") and _f(e.get("amount")):
                key = (e["name"], e.get("unit") or "g")
                amounts[key] = amounts.get(key, 0.0) + e["amount"]
    for (name, unit), amt in amounts.items():
        b = basis.get(name) or ""
        if b.startswith("water") and water_all:
            put(CAT.add_q(name, f"{unit}/L water"), amt / (water_all / 1000))
        elif (b.startswith("rice") or b == "cells_rice") and rice_all:
            put(CAT.add_q(name, f"{unit}/kg rice"), amt / (rice_all / 1000))
        else:
            put(CAT.add_q(name, unit), amt)
    inv, fields = ctx.get("inv") or {}, ctx.get("fields") or {}
    used = {}                                          # scope -> [(lot values, weight)]
    for x in a.get("lots") or []:
        for r in x.get("lots") or []:
            used.setdefault("rice", []).append((r.get("inv_lot"), r.get("qty")))
        for r in x.get("kin_lots") or []:
            used.setdefault("micro", []).append((r.get("inv_lot"), r.get("qty")))
    for x in adds:
        for e in x.get("extras") or []:
            for r in e.get("lots") or []:
                used.setdefault("micro", []).append((r.get("inv_lot"), r.get("qty")))
    for cat, rows in used.items():
        for scope in (("rice",) if cat == "rice" else ("koji_kin", "yeast")):
            mine = [(inv[lid], qty) for lid, qty in rows if lid in inv and inv[lid].get("category") == cat
                    and (cat == "rice" or inv[lid].get("kind") == scope)]
            for f in fields.get(cat) or []:
                if f.get("type") in ("number", "year") and f["key"] != "polish_pct":
                    put(CAT.field_q(scope, f), _wmean(((l.get("values") or {}).get(f["key"]), q) for l, q in mine))
    return vals, qs


def categories(a: dict, ctx: dict) -> dict:
    """Categories of a batch from the inventory items it used: {key: (label, text)} (sake/catalogue.py CATS,
    catfield_q); per category the item, or the field's value, of the largest amount."""
    inv, fields = ctx.get("inv") or {}, ctx.get("fields") or {}
    used = {"rice_kake": [], "rice_koji": [], "koji_kin": [], "yeast": []}
    for x in a.get("lots") or []:
        for r in x.get("lots") or []:
            used["rice_koji" if x.get("kind") == "koji" else "rice_kake"].append((inv.get(r.get("inv_lot")), r.get("qty")))
        for r in x.get("kin_lots") or []:
            used["koji_kin"].append((inv.get(r.get("inv_lot")), r.get("qty")))
    for x in a.get("additions") or []:
        for e in x.get("extras") or []:
            for r in e.get("lots") or []:
                used["yeast"].append((inv.get(r.get("inv_lot")), r.get("qty")))
    used["koji_kin"] = [(l, q) for l, q in used["koji_kin"] if l and l.get("kind") != "yeast"]
    used["yeast"] = [(l, q) for l, q in used["yeast"] if l and l.get("category") == "micro" and l.get("kind") == "yeast"]

    def most(rows, of):
        tot = {}
        for l, q in rows:
            v = of(l) if l else None
            if v not in (None, ""):
                tot[str(v)] = tot.get(str(v), 0.0) + (_f(q) or 0.0)
        return max(sorted(tot), key=lambda k: tot[k]) if tot else None

    out = {k: (CAT.CATS[k], most(rows, lambda l: l.get("item"))) for k, rows in used.items()}
    for scope, cat, rows in (("rice", "rice", used["rice_kake"] + used["rice_koji"]), ("koji_kin", "micro", used["koji_kin"]),
                             ("yeast", "micro", used["yeast"])):
        for f in fields.get(cat) or []:
            if f.get("type") in ("text", "select"):
                key, label = CAT.catfield_q(scope, f)
                out[key] = (label, most(rows, lambda l, k=f["key"]: (l.get("values") or {}).get(k)))
    return out


def param_value(key: str, a: dict) -> float | None:
    """The value of a family with a number (sake/catalogue.py PARAM) for one batch."""
    hit = CAT.param_of(key)
    if not hit:
        return None
    q, x = hit
    fam, what = q.key.split(":")
    rows = [r for r in a.get("rows") or [] if not r.get("excluded")]
    if fam == "at_day" and what == "temp":
        tome = _f((a.get("settings") or {}).get("tomezoe_ts"))
        if tome is None:
            return None
        t = tome + (x - 1) * DAY
        vals = _between(a.get("temps") or [], t - DAY / 2, t + DAY / 2)
        return sum(vals) / len(vals) if vals else None
    if fam == "at_day":
        return on_days(series(rows, what)).get(int(x))
    if fam == "reach":                                 # from the Tomezoe on (the moto has a course of its own)
        pts = [p for p in series(rows, what) if p[0] >= 1]
        for (d0, b0), (d1, b1) in zip([(None, None)] + pts, pts):
            if b1 <= x:
                return d1 if d0 is None or b0 <= x else d0 + (d1 - d0) * (b0 - x) / (b0 - b1)
    return None


def figure_table(per_batch: dict[int, dict], catalogue=None) -> list[dict]:
    """Rows {key, group, label, unit, decimals, values: {id: v}, stats}."""
    return [{"key": k, "group": g, "label": lbl, "unit": u, "decimals": dec,
             "values": {bid: f.get(k) for bid, f in per_batch.items()},
             "stats": stats(f.get(k) for f in per_batch.values())} for k, g, lbl, u, dec in (catalogue or FIGURES)]
