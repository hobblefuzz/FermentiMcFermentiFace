"""Acidity (san-do) and amino acidity by titration with 0.1 mol/L NaOH, as in
the user's sheet "Titration_Saeuregrad_Aminosaeuregrad" (after NTA 3-5 / 3-6
and the ethanol method of NRIB 3-6 B, Fujita et al. 2015). The amino acidity
either with ethanol (method "ethanol", the default) or by the formol titration
of NTA 3-6-2 (method "formol": neutralise, add neutral formalin, titrate the
acid set free; no blank, the formalin is neutralised before).

Three kinds of lab record (lab_api.py):
  naoh_factor     the NaOH's factor F against potassium hydrogen phthalate
                  (KHP), per NaOH lot: F = mg · purity/100 / (mg KHP per ml · ml)
                  for each weighing; F of the record = their mean, with the
                  spread (max − min) / mean
  ethanol_blank   NaOH [ml] that the ethanol alone takes (10 ml water instead
                  of the sample, otherwise as the amino titration), per
                  ethanol lot; optionally the comparison of one sample with
                  pure ethanol and with the ethanol of the lot
  titration       one sample: b1/b2 (acid, BTB to pH 7), a1/a2 (amino,
                  phenolphthalein + ethanol, or + neutral formalin), sample ml,
                  pre-neutralisation, ethanol ml or formalin ml; F and blank
                  from the records (or entered)

  san-do       = mean(b) · F · V_ref / V + correction
  amino-san-do = (mean(a) − blank) · F · V_ref / V
  titratable acid [mmol/L] = san-do · c · 1000 / V_ref
  as succinic acid [g/L] = mmol · M / 2 / 1000; as lactic acid = mmol · M / 1000
  amino acids as glycine [g/L] = amino · c · 1000 / V_ref · M / 1000;
  α-amino nitrogen [mg/L] = amino · c · 1000 / V_ref · 14.007
  amakara index (1974) = a / (b + SMV) − c · san-do − d
  ethanol at the end [% vol] ≈ (V · ABV + EtOH ml · EtOH %) / (V + pre-neutralisation (else mean b) + EtOH ml)
  formalin stock used [ml] = neutral formalin ml · stock share / 100 per amino titration
"""

from __future__ import annotations

import math

CONST = {
    "v_ref": 10.0, "c_naoh": 0.1, "m_khp": 204.22, "khp_purity": 100.0, "korr_sando": 0.0, "burette_ml": 25.0,
    "etoh_ml": 25.0, "etoh_pct": 96.0, "abv": 15.0, "etoh_min": 65.0, "etoh_max": 75.0, "sample_ml": 10.0,
    "formol_ml": 5.0, "formol_stock_pct": 50.0,
    "tol_ml": 0.10, "f_min": 0.95, "f_max": 1.05, "f_age_days": 30.0, "spread_pct": 0.5,
    "blank_ok": 0.05, "blank_border": 0.10, "compare_tol": 0.05,
    "m_succinic": 118.09, "m_lactic": 90.08, "m_glycine": 75.07, "m_n": 14.007,
    "ak_a": 193593.0, "ak_b": 1443.0, "ak_c": 1.16, "ak_d": 132.57,
}
LIMITS = {"korr_sando": (-1.0, 1.0), "khp_purity": (50.0, 101.0), "etoh_pct": (50.0, 100.0), "abv": (0.0, 60.0),
          "etoh_min": (0.0, 100.0), "etoh_max": (0.0, 100.0), "spread_pct": (0.0, 10.0), "f_min": (0.5, 1.5),
          "f_max": (0.5, 1.5), "formol_stock_pct": (1.0, 100.0), "ak_a": (0.0, 1e7), "ak_b": (0.0, 1e5), "ak_c": (0.0, 100.0), "ak_d": (0.0, 1000.0)}
MAX_ROWS = 10
NO_F = "F = 1 (nominal): no standardisation of this NaOH"
NO_BLANK = "no ethanol blank: 0 used"
METHODS = ("ethanol", "formol")


def method(d) -> str:
    """The amino method of a titration's inputs: "formol" or "ethanol" (also for records before there was a choice)."""
    return "formol" if isinstance(d, dict) and d.get("method") == "formol" else "ethanol"


def num(v):
    if v is None or v == "" or isinstance(v, bool):
        return None
    try:
        x = float(str(v).replace(",", ".")) if isinstance(v, str) else float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _rows(d) -> list:
    return d["rows"][:MAX_ROWS] if isinstance(d.get("rows"), list) else []


def pos(v):
    x = num(v)
    return x if x is not None and x > 0 else None


def model(d=None) -> dict:
    """The constants, each within its limits (else > 0); the default where missing."""
    d = d if isinstance(d, dict) else {}
    out = {}
    for k, v0 in CONST.items():
        v = num(d.get(k))
        lo, hi = LIMITS.get(k, (1e-9, 1e9))
        out[k] = v0 if v is None or not lo <= v <= hi else v
    return out


def khp_mg_ml(k: dict) -> float:
    """mg KHP that 1 ml of the nominal NaOH neutralises (20.422 for 0.1 mol/L)."""
    return k["m_khp"] * k["c_naoh"]


def mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


# ───────────────────────────────────────────── NaOH factor
def factor(d, k: dict, item_purity=None) -> dict:
    """{rows: [{mg, ml}], purity?, burette_ml?} -> F per weighing, mean, spread, the KHP weight to aim for."""
    d = d if isinstance(d, dict) else {}
    purity = pos(d.get("purity")) or pos(item_purity) or k["khp_purity"]
    burette = pos(d.get("burette_ml")) or k["burette_ml"]
    rows = []
    for r in _rows(d):
        if not isinstance(r, dict):
            continue
        mg, ml = pos(r.get("mg")), pos(r.get("ml"))
        rows.append({"mg": mg, "ml": ml, "f": mg * purity / 100 / (khp_mg_ml(k) * ml) if mg and ml else None})
    fs = [r["f"] for r in rows if r["f"] is not None]
    f = mean(fs)
    spread = (max(fs) - min(fs)) / f * 100 if len(fs) >= 2 else None
    checks = []
    if f is not None and not k["f_min"] <= f <= k["f_max"]:
        checks.append(f"F {f:.4f} outside {k['f_min']}–{k['f_max']}: implausible, check the weighing and the NaOH")
    if spread is not None and spread > k["spread_pct"]:
        checks.append(f"spread {spread:.2f} % above {k['spread_pct']} %: weigh again")
    if len(fs) == 1:
        checks.append("one weighing only: two or three give a spread")
    for r in rows:
        if r["f"] is not None and f:
            r["dev_pct"] = (r["f"] / f - 1) * 100
    return {"rows": rows, "f": f, "n": len(fs), "spread_pct": spread, "purity": purity, "burette_ml": burette,
            "khp_mg_aim": round(0.85 * burette * khp_mg_ml(k), -1), "naoh_ml": sum(r["ml"] for r in rows if r["ml"]),
            "khp_mg": sum(r["mg"] for r in rows if r["mg"]), "checks": checks}


# ───────────────────────────────────────────── ethanol blank
def rating(blank, k: dict) -> str | None:
    if blank is None:
        return None
    return "ok" if blank <= k["blank_ok"] else "border" if blank <= k["blank_border"] else "high"


RATING_TEXT = {"ok": "uncritical", "border": "borderline: run the comparison test",
               "high": "too high: take another ethanol"}


def blank(d, k: dict, item_pct=None) -> dict:
    """{rows: [ml], etoh_pct?, etoh_ml?, water_ml?, compare?: {pure, lot}} -> mean blank, its rating, the comparison."""
    d = d if isinstance(d, dict) else {}
    rows = [num(x) for x in _rows(d)]
    rows = [max(0.0, x) for x in rows if x is not None]
    b = mean(rows)
    cmp = d.get("compare") if isinstance(d.get("compare"), dict) else {}
    pure, lot = num(cmp.get("pure")), num(cmp.get("lot"))
    diff = lot - pure if pure is not None and lot is not None else None
    out = {"rows": rows, "blank": b, "n": len(rows), "rating": rating(b, k),
           "etoh_pct": pos(d.get("etoh_pct")) or pos(item_pct) or k["etoh_pct"],
           "etoh_ml": pos(d.get("etoh_ml")) or k["etoh_ml"], "water_ml": pos(d.get("water_ml")) or k["sample_ml"],
           "compare": {"pure": pure, "lot": lot, "diff": diff,
                       "ok": None if diff is None else abs(diff) <= k["compare_tol"]}}
    out["etoh_used_ml"] = out["etoh_ml"] * len(rows)
    out["naoh_ml"] = sum(rows)
    return out


# ───────────────────────────────────────────── a sample
def titrate(d, k: dict, f_rec=None, blank_rec=None, ts=None, etoh_pct=None) -> dict:
    """A sample. f_rec / blank_rec: the records used {id, ts, value} (None: none on hand); entered values win.
    -> F and blank used, san-do, amino, the derived values, checks."""
    d = d if isinstance(d, dict) else {}
    v = pos(d.get("sample_ml")) or k["sample_ml"]
    b = [x for x in (num(d.get("b1")), num(d.get("b2"))) if x is not None]
    a = [x for x in (num(d.get("a1")), num(d.get("a2"))) if x is not None]
    pre = num(d.get("pre_ml"))
    formol = method(d) == "formol"
    etoh_ml = pos(d.get("etoh_ml")) or k["etoh_ml"]
    formol_ml = pos(d.get("formol_ml")) or k["formol_ml"]
    smv, abv = num(d.get("smv")), num(d.get("abv"))
    f_man, bl_man = pos(d.get("f")), num(d.get("blank"))
    checks = []
    if f_man is not None:
        f, f_src = f_man, "entered"
    elif f_rec and f_rec.get("value"):
        f, f_src = f_rec["value"], "record"
        if ts is not None and f_rec.get("ts") is not None and (ts - f_rec["ts"]) / 86400 > k["f_age_days"]:
            checks.append(f"F standardised {int((ts - f_rec['ts']) / 86400)} days before: older than {int(k['f_age_days'])} days")
    else:
        f, f_src = 1.0, "nominal"
        if b or a:
            checks.append(NO_F)
    if (b or a) and not k["f_min"] <= f <= k["f_max"]:
        checks.append(f"F {f:.4f} outside {k['f_min']}–{k['f_max']}: implausible")
    if bl_man is not None:
        bl, bl_src = max(0.0, bl_man), "entered"
    elif not formol and blank_rec and blank_rec.get("value") is not None:
        bl, bl_src = blank_rec["value"], "record"
    else:
        bl, bl_src = 0.0, "none"
        if a and not formol:
            checks.append(NO_BLANK)
    if len(b) == 2 and abs(b[0] - b[1]) > k["tol_ml"] + 1e-9:
        checks.append(f"acid: the two titrations differ by {abs(b[0] - b[1]):.2f} ml (more than {k['tol_ml']:.2f})")
    if len(a) == 2 and abs(a[0] - a[1]) > k["tol_ml"] + 1e-9:
        checks.append(f"amino: the two titrations differ by {abs(a[0] - a[1]):.2f} ml (more than {k['tol_ml']:.2f})")
    out = {"method": "formol" if formol else "ethanol", "sample_ml": v, "f": f, "f_source": f_src, "blank": bl, "blank_source": bl_src,
           "f_record": f_rec and f_rec.get("id"), "blank_record": blank_rec and blank_rec.get("id"),
           "san_do": None, "amino": None, "mmol_l": None, "succinic_g_l": None, "lactic_g_l": None,
           "glycine_g_l": None, "alpha_n_mg_l": None, "amakara": None, "etoh_final": None}
    if b:
        sd = mean(b) * f * k["v_ref"] / v + k["korr_sando"]
        mmol = sd * k["c_naoh"] * 1000 / k["v_ref"]
        out.update(san_do=sd, mmol_l=mmol, succinic_g_l=mmol * k["m_succinic"] / 2 / 1000,
                   lactic_g_l=mmol * k["m_lactic"] / 1000)
        if smv is not None and k["ak_b"] + smv != 0:
            out["amakara"] = k["ak_a"] / (k["ak_b"] + smv) - k["ak_c"] * sd - k["ak_d"]
    if a:
        am = (mean(a) - bl) * f * k["v_ref"] / v
        mm = am * k["c_naoh"] * 1000 / k["v_ref"]
        out.update(amino=am, glycine_g_l=mm * k["m_glycine"] / 1000, alpha_n_mg_l=mm * k["m_n"])
        if not formol:
            pct = pos(etoh_pct) or k["etoh_pct"]
            side = pre if pre is not None else (mean(b) if b else 0.0)
            out["etoh_final"] = (v * (abv if abv is not None else k["abv"]) + etoh_ml * pct) / (v + side + etoh_ml)
            out["etoh_pct"] = pct
            if not k["etoh_min"] <= out["etoh_final"] <= k["etoh_max"]:
                checks.append(f"ethanol at the end {out['etoh_final']:.1f} %: outside {k['etoh_min']:.0f}–{k['etoh_max']:.0f} %")
        if out["amino"] < 0:
            checks.append("amino below 0: the blank is larger than the titration")
    out["checks"] = checks
    out["naoh_ml"] = sum(b) + sum(a) + (pre or 0.0) * len(a)
    out["etoh_used_ml"] = 0.0 if formol else etoh_ml * len(a)
    out["formol_ml"] = formol_ml if formol else None
    out["formol_used_ml"] = formol_ml * len(a) if formol else 0.0
    out["formol_stock_ml"] = out["formol_used_ml"] * k["formol_stock_pct"] / 100
    return out


def clean(kind: str, d) -> dict:
    """The inputs of a record as stored (numbers, lots, labels); results are computed anew when read."""
    d = d if isinstance(d, dict) else {}
    lot = lambda key: int(num(d.get(key))) if num(d.get(key)) and num(d.get(key)) > 0 else None   # noqa: E731
    text = lambda key, n=60: str(d.get(key) or "").strip()[:n]                                  # noqa: E731
    if kind == "naoh_factor":
        rows = [{"mg": pos(r.get("mg")), "ml": pos(r.get("ml"))} for r in _rows(d)
                if isinstance(r, dict) and (pos(r.get("mg")) or pos(r.get("ml")))]
        return {"naoh_lot": lot("naoh_lot"), "khp_lot": lot("khp_lot"), "label": text("label"),
                "purity": pos(d.get("purity")), "burette_ml": pos(d.get("burette_ml")), "rows": rows}
    if kind == "ethanol_blank":
        cmp = d.get("compare") if isinstance(d.get("compare"), dict) else {}
        rows = [max(0.0, num(x)) for x in _rows(d) if num(x) is not None]
        return {"etoh_lot": lot("etoh_lot"), "naoh_lot": lot("naoh_lot"), "label": text("label"),
                "etoh_pct": pos(d.get("etoh_pct")), "etoh_ml": pos(d.get("etoh_ml")), "water_ml": pos(d.get("water_ml")),
                "rows": rows, "compare": {"pure": num(cmp.get("pure")), "lot": num(cmp.get("lot"))}}
    if kind == "titration":
        m = method(d)
        out = {k: num(d.get(k)) for k in ("b1", "b2", "a1", "a2", "pre_ml", "smv", "abv", "blank")}
        out.update({k: pos(d.get(k)) for k in ("sample_ml", "f")})
        out.update(naoh_lot=lot("naoh_lot"), sample=text("sample", 80), event_id=lot("event_id"), method=m)
        if m == "formol":        # the reagent of the other method is not used (nor booked)
            out.update(formol_ml=pos(d.get("formol_ml")), formol_lot=lot("formol_lot"))
        else:
            out.update(etoh_ml=pos(d.get("etoh_ml")), etoh_lot=lot("etoh_lot"))
        return {k: v for k, v in out.items() if v is not None and v != ""}
    return {}


def empty(kind: str, d: dict) -> str | None:
    """Why a record cannot be saved, or None."""
    if kind == "naoh_factor" and not any(r["mg"] and r["ml"] for r in d["rows"]):
        return "enter at least one weighing: mg KHP and ml NaOH"
    if kind == "ethanol_blank" and not d["rows"]:
        return "enter at least one blank titration (ml NaOH)"
    if kind == "titration" and not any(k in d for k in ("b1", "b2", "a1", "a2")):
        return "enter at least one titration (b or a)"
    return None
