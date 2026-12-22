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


def figures(batch: dict, a: dict) -> dict:
    """Key figures of one batch from its record (with plan amounts) and its
    analysis payload (sake/batch.py analyze)."""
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
    drops = [_f(r.get("delta_be")) for r in rows]
    drops = [x for x in drops if x is not None]
    out = {
        "rice_kg": rice_g / 1000 if rice_g else None,
        "koji_pct": 100 * koji_g / rice_g if rice_g and koji_g is not None else None,
        "water_ratio": water_ml / rice_g if rice_g and water_ml is not None else None,
        "pitch": pitch / 1e9 if pitch else None,
        "kin": kin or None,
        "moromi_days": (press_ts - tome) / DAY + 1 if press_ts is not None and tome is not None else None,
        "temp_max": max((v for _, v in temps), default=None),
        "temp_mean": _weighted_mean(temps),
        "drop_max": max(drops) if drops else None,
        "baume_end": last("baume"),
        "abv_end": last("abv"),
        **{k: _f((latest.get(k) or {}).get("value")) for k in ("abv", "smv", "acidity", "amino", "ph")},
        "l_per_kg": _f(pressed.get("l_per_kg_rice")),
        "kasu_pct": _f(pressed.get("kasu_pct")),
        "cost_l": _f(((a.get("costs") or {}).get("per_l_genshu"))),
        "rating": _f(T.get("rating")),
        "tastings": len(T.get("rows") or []) or None,
        "ssi": T.get("ssi"),
        **{"t_" + k: _f(v) for k, v in (T.get("mean") or {}).items()},
    }
    return out


def figure_table(per_batch: dict[int, dict], catalogue=None) -> list[dict]:
    """Rows {key, group, label, unit, decimals, values: {id: v}, stats}."""
    return [{"key": k, "group": g, "label": lbl, "unit": u, "decimals": dec,
             "values": {bid: f.get(k) for bid, f in per_batch.items()},
             "stats": stats(f.get(k) for f in per_batch.values())} for k, g, lbl, u, dec in (catalogue or FIGURES)]
