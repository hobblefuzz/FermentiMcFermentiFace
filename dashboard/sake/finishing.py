"""After pressing: the steps the sake goes through, its volume along them,
and analyses of the finished sake (not part of the moromi course).

Logged as batch events:
  kind "step":      {step, volume_l?, temp_c?, hold_min?, method?, vessel?,
                     name? (step "other"), bottles?: [{size_ml, count,
                     inv_item?}], lot?, pack?: [{inv_lot | lot_ref, qty}],
                     pu? (hiire: the run of the pasteurisation module,
                     sake/pasteur.py clean_run: mode, phases | readings,
                     model, result {pu, peak, minutes, target, reached})}
                    volume_l = in the tank after the step; bottling: what
                    went into bottles (the bottles, else volume_l);
                    inv_item: the product item the bottles go into as a lot,
                    pack: packaging taken from inventory lots (inventory_api.py)
  kind "analysis":  {sample?, brix?, sg? | flask_empty_g + flask_water_g +
                     flask_sample_g, abv?, smv?, acidity?, amino? (san-do;
                     titrated: acid_ml / amino_ml + setup, sake/calc.py), ph?,
                     glucose?, temp_c?}  ABV and SMV measured directly, else
                    computed from Brix and SG as for the moromi
Pressing ("press") and dilution ("dilution") are events of their own
(sake/pressing.py); the volume follows them too.
"""

from __future__ import annotations

import math

from . import analysis as A
from . import calc as CALC
from . import inventory as INV
from . import pasteur as PA
from .numeric import xround

# step kinds (keys stored in entries; ori-biki = racking, hiire = pasteurisation, storage = maturation)
STEPS = {"oribiki": "Racking", "filtration": "Filtration", "hiire": "Pasteurisation", "storage": "Maturation",
         "bottling": "Bottling", "other": "Other step"}
SAMPLES = {"genshu": "Genshu (undiluted)", "diluted": "Diluted", "stored": "Stored", "bottled": "Bottled"}
NUMS = ("brix", "sg", "flask_empty_g", "flask_water_g", "flask_sample_g", "baume", "abv", "smv",
        "acidity", "amino", "ph", "glucose", "temp_c")
READINGS = ("brix", "sg", "flask_sample_g", "baume", "abv", "smv", "acidity", "amino", "ph", "glucose")
MAX_BOTTLE_ROWS = 10


def _num(v):
    """float(v), or None for empty, unparsable or non-finite input (as batch.num)."""
    if v is None or v == "" or isinstance(v, bool):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _text(v, n=60) -> str:
    return str(v or "").strip()[:n]


def clean_step(data) -> dict:
    d = data if isinstance(data, dict) else {}
    out = {"step": d["step"] if isinstance(d.get("step"), str) and d["step"] in STEPS else "other"}
    for k in ("volume_l", "temp_c", "hold_min"):
        v = _num(d.get(k))
        if v is not None:
            out[k] = v if k == "temp_c" else max(0.0, v)
    for k in ("method", "vessel", "name", "lot"):
        if _text(d.get(k)):
            out[k] = _text(d.get(k))
    bottles = []
    for b in d["bottles"] if isinstance(d.get("bottles"), list) else []:
        if isinstance(b, dict):
            size, n = _num(b.get("size_ml")), _num(b.get("count"))
            if size and size > 0 and n and n >= 1:
                item = INV.product_ref(b.get("inv_item"))
                bottles.append({"size_ml": size, "count": int(n), **({"inv_item": item} if item else {})})
    if bottles and out["step"] == "bottling":
        out["bottles"] = bottles[:MAX_BOTTLE_ROWS]
    if out["step"] == "bottling" and INV.pack_rows(d.get("pack")):
        out["pack"] = INV.pack_rows(d.get("pack"))
    if out["step"] == "hiire" and isinstance(d.get("pu"), dict):     # the run from the pasteurisation module
        run = PA.clean_run(d["pu"])
        if run["result"]["pu"] is not None:
            out["pu"] = run
    return out


def check_step(d: dict) -> str | None:
    if not d.get("step"):
        return "choose the step"
    if d["step"] == "other" and not d.get("name"):
        return "name the step"
    if d["step"] == "bottling" and not (d.get("bottles") or d.get("volume_l")):
        return "enter the bottles or the volume bottled"
    return None


def clean_analysis(data) -> dict:
    d = data if isinstance(data, dict) else {}
    out = {k: _num(d.get(k)) for k in NUMS}
    out = {k: v for k, v in out.items() if v is not None}
    if isinstance(d.get("sample"), str) and d["sample"] in SAMPLES:
        out["sample"] = d["sample"]
    if _text(d.get("flask")):
        out["flask"] = _text(d.get("flask"))
    return {**CALC.acids(d, out), **A.clean_ways(d)}


def check_analysis(d: dict) -> str | None:
    return A.check_ways(d) if any(k in d for k in READINGS) else "enter at least one value"


def bottled_l(d: dict) -> float:
    """Litres a bottling step filled: from its bottles, else volume_l."""
    if d.get("bottles"):
        return sum(b["size_ml"] * b["count"] for b in d["bottles"]) / 1000
    return d.get("volume_l") or 0.0


def analysis_row(ev: dict, brix_offset=0.0, abv_offset=0.0) -> dict:
    """An analysis with SG, Baumé, SMV and ABV by the ways of its readings
    (sake/analysis.py): the density by a pycnometer, SG or a hydrometer, the
    ABV measured or from Brix and SG (with the batch's calibration offsets).
    *_source: "measured" where read, "calculated" where computed."""
    d = ev.get("data") or {}
    m = A.Measurement.of(ev["ts"], d)
    sg, calc = m.specific_gravity(), None
    row = {"id": ev.get("id"), "ts": ev["ts"], "sample": d.get("sample"), "note": ev.get("note") or "", "data": d,
           "sg": sg, "baume": None, "smv": None, "density_by": None}
    for k in ("acidity", "amino", "ph", "glucose", "temp_c", "brix"):
        row[k] = d.get(k)
    if sg is not None:
        row.update(baume=A.baume(sg), smv=A.smv(sg), density_by=m.density_method())
        if d.get("brix") is not None:
            calc = xround(A.abv_from_brix_sg(d["brix"] + brix_offset, sg) + abv_offset, 1)
    row["abv"], row["abv_by"], row["abv_alt"], row["abv_alt_by"] = A.pick_abv(m, calc)
    row["abv_name"] = m.abv_name if "other" in (row["abv_by"], row["abv_alt_by"]) else ""
    row["smv_source"] = None if row["smv"] is None else "measured" if row["density_by"] == "smv" else "calculated"
    row["abv_source"] = None if row["abv"] is None else "calculated" if row["abv_by"] == A.ABV_FORMULA else "measured"
    return row


def summary(events: list[dict], brix_offset=0.0, abv_offset=0.0) -> dict:
    """The way of the sake after pressing.

    steps: pressing, dilutions and steps in time order, each with the volume
    in the tank after it and the change; bottled: litres and bottles; tank_l:
    what is left in the tank; analyses: rows (newest last); latest: the last
    value of each reading over all analyses."""
    order = lambda e: (e["ts"], e.get("id") or 0)
    evs = sorted((e for e in events if e.get("kind") in ("press", "dilution", "step")), key=order)
    tank, bottled, bottles, out = None, 0.0, {}, []
    for e in evs:
        d, before = e.get("data") or {}, tank
        if e["kind"] == "press":
            tank = (tank or 0.0) + (d.get("volume_l") or 0.0)
        elif e["kind"] == "dilution":
            tank = None if tank is None else tank + (d.get("water_ml") or 0.0) / 1000
        elif d.get("step") == "bottling":
            filled = bottled_l(d)
            bottled += filled
            for b in d["bottles"] if isinstance(d.get("bottles"), list) else []:
                bottles[b["size_ml"]] = bottles.get(b["size_ml"], 0) + b["count"]
            tank = None if tank is None else max(0.0, tank - filled)
        elif d.get("volume_l") is not None:
            tank = d["volume_l"]
        out.append({"id": e.get("id"), "ts": e["ts"], "kind": e["kind"], "data": d, "note": e.get("note") or "",
                    "label": (d.get("name") or STEPS["other"]) if d.get("step") == "other"
                    else STEPS.get(d.get("step"), e["kind"].capitalize()),
                    "tank_l": tank, "change_l": None if tank is None or before is None else tank - before})
    rows = [analysis_row(e, brix_offset, abv_offset)
            for e in sorted((e for e in events if e.get("kind") == "analysis"), key=order)]
    latest = {}
    for k in ("abv", "smv", "baume", "sg", "acidity", "amino", "ph", "glucose", "brix"):
        r = next((r for r in reversed(rows) if r.get(k) is not None), None)
        if r:
            latest[k] = {"value": r[k], "ts": r["ts"], "id": r["id"]}
    pressed = [e for e in evs if e["kind"] == "press"]
    return {"steps": out, "tank_l": tank, "bottled_l": bottled,
            "bottles": [{"size_ml": k, "count": v} for k, v in sorted(bottles.items())],
            "pressed_ts": pressed[0]["ts"] if pressed else None,
            "analyses": rows, "latest": latest}
