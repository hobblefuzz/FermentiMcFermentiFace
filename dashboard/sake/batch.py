"""A started batch: stored events -> evaluated measurements, forecast, chart data.

Works on plain dicts as brewing.py stores them, so it is testable without the
web server.

  batch  {plan, amounts, settings, started, finished, ...}
  event  {id, ts, kind, data, note, excluded}
         kind "measurement": data holds the readings (MEASUREMENT_FIELDS)
         kind "note": text only

Moromi day 1 is the planned day of the Tomezoe stage (start + its day) until
additions are logged as events.
"""

from __future__ import annotations

import math
from dataclasses import asdict

from . import analysis as A
from . import forecast as F
from .analysis import DAY

EVENT_KINDS = ("measurement", "note")

# Readings of a measurement, all optional. Acidity and amino acidity are
# titration values in ml; they are stored and shown, not calculated with.
MEASUREMENT_FIELDS = ("brix", "flask_empty_g", "flask_water_g", "flask_sample_g", "sg",
                      "temp_c", "acidity", "amino")

# Per batch, editable at any time (not part of the frozen plan).
BATCH_SETTINGS = {"tracker": "", "brix_offset": 0.0, "abv_offset": 0.0}

MAX_OFFSET = 5.0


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


def clean_data(kind: str, data) -> dict:
    """Readings of an event, numbers only; empty fields are dropped."""
    if kind != "measurement" or not isinstance(data, dict):
        return {}
    out = {k: num(data.get(k)) for k in MEASUREMENT_FIELDS}
    out = {k: v for k, v in out.items() if v is not None}
    flask = str(data.get("flask") or "").strip()[:60]
    if flask:
        out["flask"] = flask
    return out


def clean_settings(new, base=None) -> dict:
    out = dict(BATCH_SETTINGS)
    out.update({k: v for k, v in (base or {}).items() if k in BATCH_SETTINGS})
    new = new if isinstance(new, dict) else {}
    if "tracker" in new:
        out["tracker"] = str(new.get("tracker") or "").strip()[:60]
    for k in ("brix_offset", "abv_offset"):
        if k in new:
            out[k] = offset(new.get(k))
    return out


def tome_day(plan: dict) -> float | None:
    for st in plan.get("stages", []):
        if st.get("name") == plan.get("tome_stage"):
            return float(st.get("day") or 0)
    return None


def settings(batch: dict) -> A.Settings:
    plan, amounts = batch["plan"], batch["amounts"]
    an = plan["analysis"]
    bs = clean_settings(batch.get("settings"))
    start = float(batch["started"])
    td = tome_day(plan)
    return A.Settings(
        start_ts=start,
        tomezoe_ts=None if td is None else start + td * DAY,
        water_l=amounts["water_ml"] / 1000,
        rice_kg=amounts["rice_g"] / 1000,
        bound_water_pct=an["bound_water_pct"],
        stall_below=an["stall_below"],
        stall_only_above_be=an["stall_only_above_be"],
        fast_above=an["fast_above"],
        brix_offset=bs["brix_offset"],
        abv_offset=bs["abv_offset"],
    )


def measurement(ev: dict) -> A.Measurement:
    d = ev.get("data") or {}
    return A.Measurement(
        ts=float(ev["ts"]), brix=d.get("brix"),
        flask_empty_g=d.get("flask_empty_g"), flask_water_g=d.get("flask_water_g"),
        flask_sample_g=d.get("flask_sample_g"), sg=d.get("sg"),
        excluded=bool(ev.get("excluded")), note=ev.get("note") or "")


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


def evaluate(batch: dict, events: list[dict], temps=None):
    """(measurement events in time order, analysis rows, temps used, temp source)."""
    meas = _measurements(events)
    temps = sorted(temps or [])
    source = "tracker" if temps else None
    if not temps:
        temps = _manual_temps(meas)
        source = "manual" if temps else None
    rows = A.evaluate([measurement(e) for e in meas], settings(batch), temps=temps or None)
    return meas, rows, temps, source


def _row_dict(ev, row):
    d = asdict(row)
    d["id"] = ev.get("id")
    d["data"] = ev.get("data") or {}
    return d


def analyze(batch: dict, events: list[dict], temps=None, now: float | None = None) -> dict:
    """Everything the batch view shows: rows, forecast, temperatures, warnings.

    temps: moromi temperature as [(ts, °C)] from the linked tracker; without
    it, temperatures entered with the measurements are used.
    """
    plan = batch["plan"]
    s = settings(batch)
    meas, rows, temps, source = evaluate(batch, events, temps)

    target_be = F.target_baume(plan["targets"]["smv"])
    press_day = plan["targets"]["press_day"]
    from_day = plan["analysis"]["regression_from_day"]
    fc = F.forecast(rows, target_be, from_day=from_day, planned_press_day=press_day)

    last_day = max((r.day for r in rows), default=0.0)
    if now is not None and not batch.get("finished"):
        last_day = max(last_day, (now - s.start_ts) / DAY)
    ends = [last_day, press_day]
    for est in (fc.decay.end_day if fc.decay else None, fc.linear.end_day if fc.linear else None):
        if est:
            ends += [v for v in (est.value, est.high) if v is not None]
    x_end = min(max(ends) + 1, last_day + 40)

    warnings = []
    valid = [r for r in rows if not r.excluded and r.baume is not None]
    if valid:
        r = valid[-1]
        if r.stall_suspected:
            warnings.append(f"Possible stall: Baumé dropped less than {s.stall_below:g} per day "
                            f"twice in a row (last {r.delta_be:.2f}).")
        elif r.rate == "fast":
            warnings.append(f"Very fast: Baumé dropped {r.delta_be:.2f} per day "
                            f"(more than {s.fast_above:g}).")
    if fc.decay and fc.decay.end_day is None:
        warnings.append(f"At this pace Baumé levels out at {fc.decay.floor_be:.2f}, "
                        f"above the target {target_be:.2f}.")

    return _finite({
        "settings": {**asdict(s), "tomezoe_planned": True},
        "stages": [{"name": st["name"], "day": st["day"]} for st in plan["stages"]],
        "rows": [_row_dict(e, r) for e, r in zip(meas, rows)],
        "notes": [{"id": e.get("id"), "ts": e["ts"], "note": e.get("note") or ""}
                  for e in events if e.get("kind") == "note"],
        "forecast": {
            "target_be": target_be,
            "target_abv": plan["targets"]["abv"],
            "from_day": from_day,
            "press_day": press_day,
            "linear": asdict(fc.linear) if fc.linear else None,
            "decay": asdict(fc.decay) if fc.decay else None,
            "ab": asdict(fc.ab) if fc.ab else None,
            "deviation_vs_plan": fc.deviation_vs_plan(),
            "curves": _curves(fc, rows, from_day, x_end),
        },
        "x_end": x_end,
        "temps": [[t, round(v, 2)] for t, v in temps],
        "temp_source": source,
        "warnings": warnings,
    })


def preview(batch: dict, events: list[dict], draft: dict) -> dict | None:
    """The analysis row a draft measurement would get, among the stored ones.

    draft: an event dict; with an id it replaces that stored event (editing).
    """
    draft = {**draft, "kind": "measurement", "id": draft.get("id") or -1}
    others = [e for e in events if e.get("id") != draft["id"]]
    meas, rows, _, _ = evaluate(batch, others + [draft])
    for e, r in zip(meas, rows):
        if e is draft:
            return _finite(_row_dict(e, r))
    return None
