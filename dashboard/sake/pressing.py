"""Pressing, yield and dilution to the bottling strength.

As the spreadsheet "Kostenkalkulation":
  expected genshu [L] = yield % × (water [L] + koji [kg] × 1.2 + kakemai [kg] × 1.4)
  Other grain added dry (additions marked as grain, e.g. nuruk) counts like koji.
  dilution (wari-mizu) = water that brings the genshu to the bottling ABV

Logged as batch events:
  kind "press":    {volume_l, abv?, kasu_g?}  pressed sake; several add up
  kind "dilution": {water_ml, target_abv?, abv?}  water added after pressing;
                   abv = measured afterwards (optional)
"""

from __future__ import annotations

from . import recipe as R

KOJI_FACTOR, KAKEMAI_FACTOR = 1.2, 1.4


def base_l(water_ml: float, koji_g: float, kakemai_g: float, grain_g: float = 0.0) -> float:
    """Reference volume the yield % refers to (spreadsheet B22 without the %)."""
    return R.expected_yield_l(100, (water_ml or 0) / 1000, ((koji_g or 0) + (grain_g or 0)) / 1000,
                              (kakemai_g or 0) / 1000, KOJI_FACTOR, KAKEMAI_FACTOR)


def water_to(volume_l, abv, target):
    """Water [L] that brings volume_l at abv down to target; 0 when already at
    or below it, None when something is missing."""
    if not volume_l or abv is None or not target:
        return None
    return max(0.0, R.water_for_abv(volume_l, abv, target))


def _sum(evs, key):
    vals = [(e.get("data") or {}).get(key) for e in evs]
    vals = [v for v in vals if v is not None]
    return sum(vals) if vals else None


def summary(plan: dict, totals: dict, abv_expected=None, abv_source=None, presses=(), dilutions=(),
            abv_last=None) -> dict:
    """Expected and actual yield, and the water to the bottling ABV.

    totals: {water_ml, koji_g, kakemai_g (dry rice), rice_g, grain_g (other grain), source}
    abv_expected: genshu ABV expected at pressing (forecast, else the plan target)
    presses / dilutions: events in time order; abv_last: the last measured ABV
    """
    y = plan["yield"]
    base = base_l(totals["water_ml"], totals["koji_g"], totals["kakemai_g"], totals.get("grain_g") or 0.0)
    if abv_expected is None:
        abv_expected, abv_source = plan["targets"]["abv"], "plan"
    bottling = y["bottling_abv"]
    exp_l = base * y["pct"] / 100
    exp_water = water_to(exp_l, abv_expected, bottling)
    out = {
        "base_l": base, "basis": totals.get("source"), "rice_g": totals.get("rice_g"),
        "grain_g": totals.get("grain_g") or 0.0,
        "yield_pct_plan": y["pct"], "bottling_abv": bottling,
        "expected": {"volume_l": exp_l, "abv": abv_expected, "abv_source": abv_source,
                     "water_l": exp_water, "final_l": None if exp_water is None else exp_l + exp_water},
        "pressed": None, "dilution": None,
    }
    presses, dilutions = list(presses), list(dilutions)
    out["events"] = sorted(({k: e.get(k) for k in ("id", "ts", "kind", "data", "note")} for e in presses + dilutions),
                           key=lambda e: (e["ts"], e["id"] or 0))
    vol = _sum(presses, "volume_l")
    if not presses or not vol:
        return out
    # ABV of the pressed sake: volume-weighted over the entries that have one
    with_abv = [e["data"] for e in presses if (e.get("data") or {}).get("abv") is not None
                and e["data"].get("volume_l")]
    if with_abv:
        abv = sum(d["abv"] * d["volume_l"] for d in with_abv) / sum(d["volume_l"] for d in with_abv)
        abv_src = "measured"
    else:
        abv, abv_src = abv_last, ("last measurement" if abv_last is not None else None)
    kasu = _sum(presses, "kasu_g")
    rice = (totals.get("rice_g") or 0) + (totals.get("grain_g") or 0)      # all grain, dry
    out["pressed"] = {
        "ts": presses[0]["ts"], "volume_l": vol, "abv": abv, "abv_source": abv_src, "kasu_g": kasu,
        "yield_pct": 100 * vol / base if base else None,
        "l_per_kg_rice": vol / (rice / 1000) if rice else None,
        "kasu_pct": 100 * kasu / rice if kasu is not None and rice else None,
        "ids": [e.get("id") for e in presses],
    }
    target = next((e["data"]["target_abv"] for e in reversed(dilutions)
                   if (e.get("data") or {}).get("target_abv")), bottling)
    added = (_sum(dilutions, "water_ml") or 0) / 1000
    need = water_to(vol, abv, target)
    measured = next((e["data"]["abv"] for e in reversed(dilutions)
                     if (e.get("data") or {}).get("abv") is not None), None)
    final_l = vol + added
    out["dilution"] = {
        "target_abv": target, "water_l": need, "added_l": added,
        "open_l": None if need is None else max(0.0, need - added),
        "final_l": final_l,
        "final_abv": measured if measured is not None else (None if abv is None else abv * vol / final_l),
        "final_abv_source": "measured" if measured is not None else "calculated",
        "ids": [e.get("id") for e in dilutions],
    }
    return out
