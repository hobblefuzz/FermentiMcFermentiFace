"""Pasteurisation (hiire) in pasteurisation units (PU), z-value model.

  minutes for 1 PU at T   t(T) = t_ref · 10^(−(T − T_ref) / z)
  rate at T               r(T) = 1 / t(T)  [PU/min]
  hold at T for h min     PU = r(T) · h
  ramp T0 → T1 at v °C/min (linear)
                          PU = | z / (ln 10 · v) · (r(T1) − r(T0)) |

Defaults t_ref 0.9911 min, T_ref 60 °C, z 6.9412 °C: fitted to the PU table
of brewsake.org (the user's sheet "Sake_Pasteurisierung"); every value can be
set (System of the module, kept in meta 'pasteurisation'). Target 25 PU and
the lower bound of 50 °C (below it the PU are negligible) come from there too.

Three ways in:
  phases    planned steps {name, t_start, t_end, rate (°C/min) | hold (min)}
  readings  measured core temperatures [[minutes, °C]], linear in between
  estimate  target PU, peak, heating and cooling rate (from the lower bound
            to the peak and back): PU of the ramps, hold needed at the peak

The PU always hold for the temperature measured, in the bottle: the core of
a bottle without good convection lags the water bath.
"""

from __future__ import annotations

import math

MODEL = {"t_ref": 0.9911, "t_ref_c": 60.0, "z": 6.9412, "target_pu": 25.0, "lower_c": 50.0}
LIMITS = {"t_ref": (0.001, 1000.0), "t_ref_c": (30.0, 100.0), "z": (1.0, 30.0), "target_pu": (0.0, 10000.0),
          "lower_c": (0.0, 100.0)}
LN10 = math.log(10)
MAX_ROWS = 200
RANGE_C = (-50, 200)       # a temperature outside is a slip of the keyboard
TABLE_C = range(50, 71)


def num(v):
    if v is None or v == "" or isinstance(v, bool):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def model(d=None) -> dict:
    """The model values, each within its limits; the default where missing."""
    d = d if isinstance(d, dict) else {}
    out = {}
    for k, v0 in MODEL.items():
        v = num(d.get(k))
        lo, hi = LIMITS[k]
        out[k] = v0 if v is None or not lo <= v <= hi else v
    return out


def rate(t_c: float, m: dict) -> float:
    """PU per minute at t_c."""
    return 10 ** ((t_c - m["t_ref_c"]) / m["z"]) / m["t_ref"]


def ramp_pu(t0: float, t1: float, minutes: float, m: dict) -> float:
    """PU of a linear change from t0 to t1 within minutes (a hold when t0 == t1)."""
    if minutes <= 0:
        return 0.0
    if abs(t1 - t0) < 1e-9:
        return rate(t0, m) * minutes
    v = abs(t1 - t0) / minutes
    return abs(m["z"] / (LN10 * v) * (rate(t1, m) - rate(t0, m)))


def _curve(t0, t1, minutes, start_min, start_pu, m, steps=24):
    """[[minute, °C, PU so far]] along a phase (for the chart)."""
    out = []
    for i in range(1, steps + 1):
        f = i / steps
        out.append([start_min + f * minutes, t0 + (t1 - t0) * f, start_pu + ramp_pu(t0, t0 + (t1 - t0) * f, f * minutes, m)])
    return out


def phases(rows, m: dict) -> dict:
    """Planned phases -> {rows: [{name, t_start, t_end, rate, hold, minutes, pu, problem}], pu, minutes, peak, curve}."""
    out, t, pu, curve, peak = [], 0.0, 0.0, [], None
    for r in (rows if isinstance(rows, list) else [])[:MAX_ROWS]:
        if not isinstance(r, dict):
            continue
        a, b, v, h = num(r.get("t_start")), num(r.get("t_end")), num(r.get("rate")), num(r.get("hold"))
        row = {"name": str(r.get("name") or "").strip()[:40], "t_start": a, "t_end": b, "rate": v, "hold": h,
               "minutes": None, "pu": None, "problem": None}
        if a is None:
            row["problem"] = "start temperature missing"
        elif any(x is not None and not RANGE_C[0] <= x <= RANGE_C[1] for x in (a, b)):
            row["problem"] = f"temperature between {RANGE_C[0]} and {RANGE_C[1]} °C"
        elif h is not None and h > 0:                                    # a hold: at the start temperature
            row["t_end"] = b = a if b is None else b
            if abs(b - a) > 1e-9:
                row["problem"] = "a hold keeps one temperature: end = start"
                b = row["t_end"] = a
            row["minutes"], row["pu"] = h, ramp_pu(a, a, h, m)
        elif b is None:
            row["problem"] = "end temperature missing"
        elif abs(b - a) < 1e-9:
            row["problem"] = "same start and end: enter the hold time"
        elif v is None or v <= 0:
            row["problem"] = "rate missing (°C per minute)"
        else:
            row["minutes"] = abs(b - a) / v
            row["pu"] = ramp_pu(a, b, row["minutes"], m)
        if row["pu"] is not None:
            if not curve:
                curve.append([t, a, pu])
            curve += _curve(a, b, row["minutes"], t, pu, m)
            t += row["minutes"]
            pu += row["pu"]
            peak = max(x for x in (peak, a, b) if x is not None)
        out.append(row)
    if not curve:
        return {"rows": out, "pu": None, "minutes": None, "peak": None, "curve": []}
    return {"rows": out, "pu": pu, "minutes": t, "peak": peak, "curve": curve}


def readings(pts, m: dict) -> dict:
    """Measured [[minutes, °C]] (sorted by time; linear in between) -> {points, pu, minutes, peak,
    above_lower (minutes at or above the lower bound), curve, problem}."""
    clean = []
    for p in (pts if isinstance(pts, list) else [])[:5000]:
        if isinstance(p, (list, tuple)) and len(p) >= 2:
            t, c = num(p[0]), num(p[1])
            if t is not None and c is not None and RANGE_C[0] <= c <= RANGE_C[1]:
                clean.append((t, c))
    clean.sort(key=lambda p: p[0])                                     # stable: two readings at one time keep their order
    if len(clean) < 2:
        return {"points": len(clean), "pu": None, "minutes": None, "peak": None, "above_lower": None, "curve": [],
                "problem": "at least two readings"}
    pu, above, curve = 0.0, 0.0, [[clean[0][0], clean[0][1], 0.0]]
    for (t0, c0), (t1, c1) in zip(clean, clean[1:]):
        dt = t1 - t0
        if dt <= 0:
            continue
        pu += ramp_pu(c0, c1, dt, m)
        lo = m["lower_c"]
        if c0 >= lo and c1 >= lo:
            above += dt
        elif c0 >= lo or c1 >= lo:                                       # crosses the bound
            above += dt * (max(c0, c1) - lo) / abs(c1 - c0)
        curve.append([t1, c1, pu])
    return {"points": len(clean), "pu": pu, "minutes": clean[-1][0] - clean[0][0], "peak": max(c for _, c in clean),
            "above_lower": above, "curve": curve, "problem": None}


def estimate(d, m: dict) -> dict:
    """{target, lower, peak, heat_rate, cool_rate} -> PU heating, cooling, both, hold needed at the peak."""
    d = d if isinstance(d, dict) else {}
    target = num(d.get("target"))
    target = m["target_pu"] if target is None else target
    lower = num(d.get("lower"))
    lower = m["lower_c"] if lower is None else lower
    peak, up, down = num(d.get("peak")), num(d.get("heat_rate")), num(d.get("cool_rate"))
    out = {"target": target, "lower": lower, "peak": peak, "heat_rate": up, "cool_rate": down,
           "pu_heat": None, "pu_cool": None, "pu_ramps": None, "hold": None, "problem": None}
    if peak is None or up is None or down is None or up <= 0 or down <= 0:
        out["problem"] = "enter the peak and both rates"
        return out
    if not (RANGE_C[0] <= lower <= RANGE_C[1] and RANGE_C[0] <= peak <= RANGE_C[1]):
        out["problem"] = f"temperature between {RANGE_C[0]} and {RANGE_C[1]} °C"
        return out
    if peak <= lower:
        out["problem"] = "the peak must lie above the lower bound"
        return out
    out["pu_heat"] = ramp_pu(lower, peak, (peak - lower) / up, m)
    out["pu_cool"] = ramp_pu(peak, lower, (peak - lower) / down, m)
    out["pu_ramps"] = out["pu_heat"] + out["pu_cool"]
    out["hold"] = max(0.0, (target - out["pu_ramps"]) / rate(peak, m))
    out["minutes"] = (peak - lower) / up + out["hold"] + (peak - lower) / down
    return out


def table(m: dict) -> list[dict]:
    """Per whole degree 50–70 °C: minutes per PU and PU per minute."""
    return [{"t": t, "min_per_pu": 1 / rate(t, m), "pu_per_min": rate(t, m)} for t in TABLE_C]


def clean_run(d) -> dict:
    """A run as stored (lab record or hiire step): {mode, phases | readings, model, result}."""
    d = d if isinstance(d, dict) else {}
    m = model(d.get("model"))
    mode = d.get("mode") if d.get("mode") in ("phases", "readings") else "phases"
    out = {"mode": mode, "model": m}
    if mode == "phases":
        res = phases(d.get("phases"), m)
        out["phases"] = [{k: r[k] for k in ("name", "t_start", "t_end", "rate", "hold")} for r in res["rows"]]
    else:
        res = readings(d.get("readings"), m)
        out["readings"] = [[t, c] for t, c, _ in res["curve"]]
        src = d.get("source") if isinstance(d.get("source"), dict) else None
        if src and src.get("kind") in ("tracker", "fermenter"):
            out["source"] = {"kind": src["kind"], "device": str(src.get("device") or "")[:40],
                             "t0": num(src.get("t0")), "t1": num(src.get("t1"))}
    out["result"] = {"pu": res["pu"], "peak": res["peak"], "minutes": res["minutes"],
                     "target": m["target_pu"], "reached": res["pu"] is not None and res["pu"] >= m["target_pu"]}
    return out


def calc(d) -> dict:
    """Everything the module shows for one input: the run, the estimate, the table."""
    d = d if isinstance(d, dict) else {}
    m = model(d.get("model"))
    run = {**d, "model": m}
    mode = d.get("mode") if d.get("mode") in ("phases", "readings") else "phases"
    res = phases(d.get("phases"), m) if mode == "phases" else readings(d.get("readings"), m)
    return {"model": m, "mode": mode, "run": res, "estimate": estimate(d.get("estimate"), m), "table": table(m),
            "reached": res["pu"] is not None and res["pu"] >= m["target_pu"], "clean": clean_run(run)}
