"""Reference courses ("master reference"): the Baumé and ABV a batch should
have on each moromi day, with a spread (standard deviation, SD).

A batch is compared against the reference its plan names:
- each measurement gets the reference value on its moromi day and how many
  SD it lies off (within 1 SD: in, 1–2 SD: near, beyond 2 SD: out);
- "days ahead": the moromi day on which the reference has the batch's
  Baumé, minus the batch's moromi day (positive = faster than the reference).

Moromi day as in the measurement table: the Tomezoe stage is day 1, days
before it are below 1. Between two points the reference is a straight line;
half a day beyond its first and last point it holds the end value, further
out nothing is compared.

  reference {name, note, baume_sd, abv_sd,
             points: [{mday, baume, abv, baume_sd, abv_sd}]}
  A point may lack Baumé or ABV; its own SD (else None) overrides the
  reference's default SD.
"""

from __future__ import annotations

import math

KEYS = ("baume", "abv")
DEFAULT_SD = {"baume": 0.5, "abv": 1.0}
SD_MAX = {"baume": 10.0, "abv": 20.0}
VALUE_RANGE = {"baume": (-30.0, 40.0), "abv": (0.0, 40.0)}
MDAY_RANGE = (-40.0, 120.0)
EDGE = 0.5            # days the end values hold beyond the first / last point


def _num(v):
    if v is None or v == "" or isinstance(v, bool):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _sd(v, key):
    x = _num(v)
    return x if x is not None and 0 < x <= SD_MAX[key] else None


def clean(d) -> dict:
    """A type-clean reference; points sorted by moromi day. A point without
    Baumé and ABV is dropped; the same moromi day twice keeps the later row."""
    d = d if isinstance(d, dict) else {}
    out = {"name": str(d.get("name") or "").strip()[:60], "note": str(d.get("note") or "")[:2000]}
    for k in KEYS:
        out[k + "_sd"] = _sd(d.get(k + "_sd"), k) or DEFAULT_SD[k]
    pts = {}
    for p in d["points"] if isinstance(d.get("points"), list) else []:
        if not isinstance(p, dict):
            continue
        m = _num(p.get("mday"))
        if m is None or not MDAY_RANGE[0] <= m <= MDAY_RANGE[1]:
            continue
        q = {"mday": round(m, 3)}
        for k in KEYS:
            v = _num(p.get(k))
            lo, hi = VALUE_RANGE[k]
            q[k] = v if v is not None and lo <= v <= hi else None
            q[k + "_sd"] = _sd(p.get(k + "_sd"), k) if q[k] is not None else None
        if q["baume"] is None and q["abv"] is None:
            continue
        pts[q["mday"]] = q
    out["points"] = [pts[m] for m in sorted(pts)]
    return out


def series(ref: dict, key: str) -> list[tuple[float, float, float]]:
    """(moromi day, value, SD) of the points that have this value."""
    return [(p["mday"], p[key], p.get(key + "_sd") or ref[key + "_sd"])
            for p in ref["points"] if p.get(key) is not None]


def at(ref: dict, key: str, mday: float | None) -> tuple[float, float] | None:
    """(value, SD) of the reference on a moromi day, or None outside it."""
    s = series(ref, key)
    if not s or mday is None or not s[0][0] - EDGE <= mday <= s[-1][0] + EDGE:
        return None
    if mday <= s[0][0]:
        return s[0][1], s[0][2]
    if mday >= s[-1][0]:
        return s[-1][1], s[-1][2]
    for (m0, v0, d0), (m1, v1, d1) in zip(s, s[1:]):
        if m0 <= mday <= m1:
            f = (mday - m0) / (m1 - m0)
            return v0 + f * (v1 - v0), d0 + f * (d1 - d0)
    return None


def judge(value: float | None, ref_sd: tuple[float, float] | None) -> dict | None:
    """How far a value lies off the reference: {ref, sd, z, level}."""
    if value is None or ref_sd is None:
        return None
    ref, sd = ref_sd
    z = (value - ref) / sd
    return {"ref": ref, "sd": sd, "z": z, "level": "in" if abs(z) <= 1 else "near" if abs(z) <= 2 else "out"}


def ahead_days(ref: dict, mday: float | None, baume: float | None) -> float | None:
    """Days ahead (+) or behind (−) the reference: the moromi day on which the
    reference has this Baumé, minus mday. Baumé can rise for a while after the
    Tomezoe, so of several such days the one closest to mday counts. None if
    the reference never has this Baumé."""
    s = series(ref, "baume")
    if mday is None or baume is None or len(s) < 2:
        return None
    best = None
    for (m0, v0, _), (m1, v1, _) in zip(s, s[1:]):
        if not min(v0, v1) <= baume <= max(v0, v1):
            continue
        x = min(max(mday, m0), m1) if v0 == v1 else m0 + (baume - v0) / (v1 - v0) * (m1 - m0)
        if best is None or abs(x - mday) < abs(best - mday):
            best = x
    return None if best is None else best - mday


def compare(ref: dict, mday: float | None, baume: float | None, abv: float | None) -> dict | None:
    """A measurement against the reference, or None when it lies outside."""
    if mday is None:
        return None
    b = judge(baume, at(ref, "baume", mday))
    a = judge(abv, at(ref, "abv", mday))
    ahead = ahead_days(ref, mday, baume)
    if b is None and a is None and ahead is None:
        return None
    return {"baume": b, "abv": a, "ahead_days": ahead}


def from_rows(rows, name: str, note: str = "") -> dict:
    """A reference from the valid measurements of a batch (analysis rows with
    moromi_day, baume, abv, excluded), with the default spread; moromi days
    to a tenth."""
    pts = [{"mday": round(r.moromi_day, 1), "baume": r.baume, "abv": r.abv} for r in rows
           if not r.excluded and r.moromi_day is not None and (r.baume is not None or r.abv is not None)]
    return clean({"name": name, "note": note, "points": pts})


def span(ref: dict) -> tuple[float, float] | None:
    """First and last moromi day of the reference."""
    if not ref["points"]:
        return None
    return ref["points"][0]["mday"], ref["points"][-1]["mday"]
