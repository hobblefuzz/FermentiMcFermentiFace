"""Calculators: acidity by titration as san-do, a quick analysis of a sample
without a batch, blending sake (and water) to targets.

San-do (acidity) and amino-san-do: ml of 0.1 N NaOH that neutralise 10 ml
of sake (amino acidity: after adding formaldehyde, formol titration). With
another sample volume or NaOH strength the ml are scaled to that standard:
  san-do = ml × (N / 0.1) × (10 / sample ml)

Blending mixes by volume (the small volume contraction of alcohol and water
is left out): ABV, acidity and amino acidity as volume-weighted means, the
SMV through the specific gravity (SG = 1443 / (1443 + SMV), mixed by
volume). Up to two amounts can be left open; they are solved so that the
mix meets as many targets (ABV, SMV, acidity, amino acidity, total volume).
"""

from __future__ import annotations

import math

from . import analysis as A
from .numeric import xround

STD_SAMPLE_ML, STD_NAOH_N = 10.0, 0.1
PROPS = ("abv", "smv", "acidity", "amino")
MAX_COMPONENTS = 12


def num(v):
    if v is None or v == "" or isinstance(v, bool):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def titration(d) -> dict:
    """The titration setup {sample_ml, naoh_n}; the standard where missing."""
    d = d if isinstance(d, dict) else {}
    s, n = num(d.get("sample_ml")), num(d.get("naoh_n"))
    return {"sample_ml": s if s and s > 0 else STD_SAMPLE_ML, "naoh_n": n if n and n > 0 else STD_NAOH_N}


def san_do(ml, sample_ml=STD_SAMPLE_ML, naoh_n=STD_NAOH_N):
    """NaOH used [ml] -> san-do (or amino-san-do) for that setup."""
    if ml is None:
        return None
    return round(ml * (naoh_n / STD_NAOH_N) * (STD_SAMPLE_ML / sample_ml), 3)


def acids(d: dict, out: dict) -> dict:
    """Event data: acid_ml / amino_ml (NaOH used, with titr_sample_ml and
    titr_naoh_n) -> acidity / amino as san-do, kept next to the raw values.
    Without ml the acidity / amino entered stays (san-do)."""
    t = titration({"sample_ml": d.get("titr_sample_ml"), "naoh_n": d.get("titr_naoh_n")})
    raw = False
    for ml_key, key in (("acid_ml", "acidity"), ("amino_ml", "amino")):
        ml = num(d.get(ml_key))
        if ml is not None:
            out[ml_key] = max(0.0, ml)
            out[key] = san_do(out[ml_key], t["sample_ml"], t["naoh_n"])
            raw = True
    if raw:
        out["titr_sample_ml"], out["titr_naoh_n"] = t["sample_ml"], t["naoh_n"]
    lab = num(d.get("lab_id"))                      # the titration record it came from (lab_api.py)
    if lab and lab > 0 and ("acidity" in out or "amino" in out):
        out["lab_id"] = int(lab)
    return out


def sg_of_smv(smv):
    return None if smv is None or smv <= -1443 else 1443 / (1443 + smv)


def smv_of_sg(sg):
    return None if not sg else xround(1443 / sg - 1443, 1)


def quick(d) -> dict:
    """A sample without a batch: SG (pycnometer, direct, or from an SMV),
    Baumé, SMV, ABV (measured, else from Brix and SG with the offsets),
    extract, original extract, acidity / amino acidity as san-do."""
    d = d if isinstance(d, dict) else {}
    g = lambda k: num(d.get(k))
    m = A.Measurement(ts=0.0, brix=g("brix"), flask_empty_g=g("flask_empty_g"), flask_water_g=g("flask_water_g"),
                      flask_sample_g=g("flask_sample_g"), sg=g("sg"))
    sg, src = m.specific_gravity(), "measured"
    if sg is not None and m.sg is None:
        src = "pycnometer"
    if sg is None and g("smv") is not None:
        sg, src = sg_of_smv(g("smv")), "from the SMV"
    out = {"sg": sg, "sg_source": src if sg else None, "baume": None, "smv": None, "abv": g("abv"),
           "abv_source": "measured" if g("abv") is not None else None, "extract": None, "orig_extract": None,
           "alcohol_ww": None, "acidity": g("acidity"), "amino": g("amino"), "hints": []}
    if sg:
        out["baume"], out["smv"] = A.baume(sg), A.smv(sg)
        if out["abv"] is None and m.brix is not None:
            out["abv"] = xround(A.abv_from_brix_sg(m.brix + (g("brix_offset") or 0.0), sg) + (g("abv_offset") or 0.0), 1)
            out["abv_source"] = "from Brix and SG"
        if out["abv"] is not None:
            out["extract"] = A.extract_g100ml(sg, out["abv"])
            out["orig_extract"] = A.original_extract(sg, out["abv"])
            out["alcohol_ww"] = xround(A.alcohol_ww(out["abv"], sg), 1)
    acids(d, out)
    if sg is None:
        out["hints"].append("Enter the SG, the flask weights or an SMV.")
    elif out["abv"] is None:
        out["hints"].append("Enter the Brix as well for the ABV (or the ABV as measured).")
    return out


def clean_components(v) -> list[dict]:
    out = []
    for c in (v if isinstance(v, list) else [])[:MAX_COMPONENTS]:
        if not isinstance(c, dict):
            continue
        water = bool(c.get("water"))
        x = {"name": str(c.get("name") or ("Water" if water else f"Sake {len(out) + 1}")).strip()[:60],
             "water": water, "volume_l": num(c.get("volume_l"))}
        if x["volume_l"] is not None:
            x["volume_l"] = max(0.0, x["volume_l"])
        for k in PROPS:
            x[k] = 0.0 if water else num(c.get(k))
        if c.get("batch_id") is not None and num(c.get("batch_id")) is not None:
            x["batch_id"] = int(num(c["batch_id"]))
        out.append(x)
    return out


def _value(c, k):
    """The property as it mixes linearly by volume (SMV as SG)."""
    return sg_of_smv(c["smv"]) if k == "smv" else c[k]


def mix(components: list[dict]) -> dict:
    """Volume and properties of the mix of components with known volumes."""
    used = [c for c in components if c["volume_l"]]
    vol = sum(c["volume_l"] for c in used)
    out = {"volume_l": vol}
    for k in PROPS:
        vals = [_value(c, k) for c in used]
        if not used or any(v is None for v in vals):
            out[k] = None
            continue
        m = sum(c["volume_l"] * v for c, v in zip(used, vals)) / vol
        out[k] = smv_of_sg(m) if k == "smv" else round(m, 3)
    return out


def blend(components, targets=None) -> dict:
    """Mix the components; volumes left open (None, at most two) are solved
    for as many targets {abv, smv, acidity, amino, volume_l}."""
    comps = clean_components(components)
    t = {k: num(v) for k, v in (targets if isinstance(targets, dict) else {}).items() if k in PROPS + ("volume_l",) and num(v) is not None}
    out = {"components": comps, "targets": t, "problems": [], "solved": []}
    open_ = [i for i, c in enumerate(comps) if c["volume_l"] is None]
    if not comps:
        out["problems"].append("Add the sake (and water) to blend.")
    elif len(open_) > 2:
        out["problems"].append("Leave at most two amounts open.")
    elif open_ and len(t) != len(open_):
        out["problems"].append(f"{len(open_)} amount{'s' if len(open_) > 1 else ''} open: "
                               f"set {len(open_)} target{'s' if len(open_) > 1 else ''} (ABV, SMV, acidity, amino or total volume).")
    elif open_:
        rows = []                                    # Σ v_i a_i = rhs per target
        for k, goal in t.items():
            if k == "volume_l":
                coef, rhs = {i: 1.0 for i in range(len(comps))}, goal
            else:
                g = sg_of_smv(goal) if k == "smv" else goal
                vals = {i: _value(c, k) for i, c in enumerate(comps) if c["volume_l"] != 0}
                missing = [comps[i]["name"] for i, v in vals.items() if v is None]
                if missing:
                    out["problems"].append(f"{k.upper() if k in ('abv', 'smv') else k.capitalize()} missing for "
                                           + ", ".join(missing) + ".")
                    continue
                coef, rhs = {i: v - g for i, v in vals.items()}, 0.0
            known = sum(coef.get(i, 0.0) * c["volume_l"] for i, c in enumerate(comps) if c["volume_l"] is not None)
            rows.append(([coef.get(i, 0.0) for i in open_], rhs - known))
        if not out["problems"]:
            sol = _solve(rows)
            if sol is None:
                out["problems"].append("These targets cannot be met by changing these amounts.")
            elif any(v < -1e-9 for v in sol):
                bad = [comps[i]["name"] for i, v in zip(open_, sol) if v < -1e-9]
                out["problems"].append(f"Not reachable: {', '.join(bad)} would need a negative amount.")
            else:
                for i, v in zip(open_, sol):
                    comps[i]["volume_l"] = round(max(0.0, v), 4)
                out["solved"] = open_
    out["mix"] = mix([c for c in comps if c["volume_l"] is not None])
    return out


def _solve(rows):
    """Solve 1×1 or 2×2: rows [([a, b], rhs)]; None when singular."""
    if len(rows) == 1:
        (a,), r = rows[0]
        return None if abs(a) < 1e-12 else [r / a]
    (a, b), r1 = rows[0]
    (c, d), r2 = rows[1]
    det = a * d - b * c
    if abs(det) < 1e-12:
        return None
    return [(r1 * d - b * r2) / det, (a * r2 - r1 * c) / det]
