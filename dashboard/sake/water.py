"""Brewing water: water sources, salts, target profiles and blends.

Ported from the "Brauwasser-Rezeptrechner" spreadsheet (sheets Rezept,
Wasserdaten, Salze, Zielprofil) and extended:

- any number of water sources, blended in shares: the water items of the
  inventory (category water, their analysis in the item fields; before
  schema 8 a table of their own)
- salts add ions; their mass fractions refer to the form as sold (hydrates)
- a target profile gives every value a lower and an upper side, each with a
  priority:
    must    the limit has to hold
    should  the limit should hold; it may be missed by up to `tol` % (no
            tol: by any amount)
    ignore  not considered (still shown)
- an order of the values (the calculator's priority, top first) ranks the
  should limits against each other, with a strength (STRENGTHS): each value
  counts `factor` times the one below it, or strictly one after the other
- suggest(): blend shares and salt doses as linear programs in stages
  (sake/lp.py), each stage keeping what the stages before reached:
    1. the must limits and the tolerance caps; if that is impossible, as
       close as possible (mix() then marks what is out)
    2. as little water as possible whose analysis lacks a value that has a
       limit: an unknown value is not taken as 0
    3. "best": the misses of the should limits in % of the limit, weighted
       by the order (strict: value by value, each may give up RELAX for
       the ones after it)
    4. the lowest price, as little salt as possible
    then a water below MIN_SHARE of the blend is left out if the stages
    still hold without it
  "cheapest": stages 1 and 2, then the lowest price
  Limits are aimed at with a small margin inside, so rounding the amounts
  for the scale does not push a value over.

The built-in profile uses the range observed in 11 Japanese brewing waters
(Okuda et al., J. Brew. Soc. Japan 117(8), 2022): what is usual, not a legal
limit. Iron and manganese: NRIB requirement <= 0.02 mg/L.
"""

from __future__ import annotations

import copy
import itertools
import math
from dataclasses import dataclass

from . import lp
from . import schedule as S

# key, label, unit — values a profile can limit; all blend linearly
PARAMS = [
    ("Ca", "Calcium", "mg/L"), ("Mg", "Magnesium", "mg/L"), ("Na", "Sodium", "mg/L"),
    ("K", "Potassium", "mg/L"), ("Cl", "Chloride", "mg/L"), ("SO4", "Sulfate", "mg/L"),
    ("HCO3", "Hydrogen carbonate", "mg/L"), ("NO3", "Nitrate", "mg/L"), ("Fe", "Iron", "mg/L"),
    ("Mn", "Manganese", "mg/L"), ("Si", "Silicon", "mg/L"), ("hardness", "Total hardness", "°dH"),
]
KEYS = [k for k, _, _ in PARAMS]
MEASURED = KEYS[:-1]                 # entered in an analysis; hardness comes from Ca and Mg
ANALYSIS = MEASURED + ["pH"]         # pH is stored and shown, it does not blend linearly
PRIOS = ("must", "should", "ignore")
DH_TO_CACO3 = 17.848                 # °dH -> mg/L CaCO3
MARGIN = 0.01                        # aim 1 % inside each limit
ROUND_L = 0.01                       # litres per water source
ROUND_G = 0.01                       # grams of salt
SALT_EFFORT = 1e-4                   # per g/L of salt: prefer fewer salts when prices tie
STRENGTHS = {"balanced": 1.5, "strong": 3.0, "strict": None}   # weight of a value / the one below it
RELAX = 0.005                        # strict: a value may miss 0.5 % (of its limit) more for the values after it ...
RELAX_REL = 0.02                     # ... and 2 % of its own miss
MIN_SHARE = 0.02                     # a water below 2 % of the blend is left out if the stages allow it
# the calculator's priority of the values, top first (settings; the user reorders it)
DEFAULT_ORDER = ["hardness", "SO4", "Mg", "K", "Ca", "Cl", "HCO3", "Na", "NO3", "Si", "Fe", "Mn"]


def hardness_dh(ca: float, mg: float) -> float:
    return (ca / 40.078 + mg / 24.305) * 5.6


def _num(v):
    if v is None or v == "" or isinstance(v, bool):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) and x >= 0 else None


# --------------------------------------------------------------------------
# Salts
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class Salt:
    name: str
    formula: str
    fractions: dict                  # ion mass per salt mass (form as sold)
    note: str = ""
    max_g_l: float = 1.0

    @property
    def addition(self) -> str:
        """Its name in a plan's additions (and the costs: an item linked to the salt answers to it)."""
        return f"{self.name} {self.formula}"


SALTS = {
    "epsom": Salt("Epsom salt", "MgSO4·7H2O", {"Mg": 0.09861, "SO4": 0.38975},
                  "Sold as the heptahydrate."),
    "gypsum": Salt("Gypsum", "CaSO4·2H2O", {"Ca": 0.23278, "SO4": 0.55796},
                   "Brewing gypsum is the dihydrate. Dissolves up to ~2 g/L."),
    "k2so4": Salt("Potassium sulfate", "K2SO4", {"K": 0.44873, "SO4": 0.55124},
                  "Anhydrous; no hydrate form."),
    "cacl2": Salt("Calcium chloride", "CaCl2·2H2O", {"Ca": 0.27262, "Cl": 0.48232},
                  "Also sold anhydrous, as hexahydrate or as 77-80 % flakes: check the pack."),
    "mgcl2": Salt("Magnesium chloride", "MgCl2·6H2O", {"Mg": 0.11955, "Cl": 0.34877},
                  "Sold as the hexahydrate (nigari is mostly this)."),
    "nacl": Salt("Table salt", "NaCl", {"Na": 0.39339, "Cl": 0.60666},
                 "No iodine, no anti-caking agent."),
    "kcl": Salt("Potassium chloride", "KCl", {"K": 0.52446, "Cl": 0.47555}),
    "nahco3": Salt("Baking soda", "NaHCO3", {"Na": 0.27367, "HCO3": 0.72633},
                   "Raises hydrogen carbonate (alkalinity) and sodium."),
}
SALT_NAMES = {s.addition: k for k, s in SALTS.items()}


def salt_value(key: str, param: str) -> float:
    """mg/L (°dH for hardness) added by 1 g/L of the salt."""
    f = SALTS[key].fractions
    if param == "hardness":
        return hardness_dh(f.get("Ca", 0.0) * 1000, f.get("Mg", 0.0) * 1000)
    return f.get(param, 0.0) * 1000


# --------------------------------------------------------------------------
# Water sources and profiles (JSON-friendly dicts)
# --------------------------------------------------------------------------

def clean_source(d) -> dict:
    """An analysis: values in mg/L (None = not known, which is not 0)."""
    d = d if isinstance(d, dict) else {}
    vals = d.get("values") if isinstance(d.get("values"), dict) else {}
    tap = bool(d.get("tap"))
    return {"name": str(d.get("name") or "").strip()[:60],
            "values": {k: _num(vals.get(k)) for k in ANALYSIS},
            "price_l": _num(d.get("price_l")), "tap": tap,
            "bottle_l": None if tap else (_num(d.get("bottle_l")) or 1.5),
            "date": str(d.get("date") or "").strip()[:20],
            "note": str(d.get("note") or "")[:2000]}


def source_from_item(item: dict, price, price_unit) -> dict:
    """A water item of the inventory as a source: its analysis (item fields),
    tap or bottled, the price per L (an item kept in bottles: per bottle /
    bottle size)."""
    d = item.get("data") or {}
    tap = d.get("kind") == "tap"
    bottle = None if tap else (_num(d.get("bottle_l")) or 1.5)
    price = _num(price)
    price_l = None
    if price is not None:
        if price_unit == "L":
            price_l = price
        elif price_unit == "pcs" and bottle:
            price_l = price / bottle
    src = clean_source({"name": item.get("name"), "values": {k: d.get(k) for k in ANALYSIS}, "price_l": price_l,
                        "tap": tap, "bottle_l": bottle, "date": d.get("analysis"), "note": item.get("note")})
    return {**src, "id": item.get("id"), "uid": item.get("uid"), "name": item.get("name") or ""}


def clean_order(v) -> list[str]:
    """The priority of the values: the keys given (known, once), the rest in the default order."""
    out = list(dict.fromkeys(k for k in (v if isinstance(v, list) else []) if k in KEYS))
    return out + [k for k in DEFAULT_ORDER if k not in out]


def has_limit(lim: dict) -> bool:
    return lim["low"]["prio"] != "ignore" or lim["high"]["prio"] != "ignore"


def source_value(src: dict, param: str):
    v = src["values"]
    if param == "hardness":
        ca, mg = v.get("Ca"), v.get("Mg")
        return None if ca is None or mg is None else hardness_dh(ca, mg)
    return v.get(param)


def _side(s) -> dict:
    s = s if isinstance(s, dict) else {}
    value = _num(s.get("value"))
    prio = s.get("prio") if s.get("prio") in PRIOS and value is not None else "ignore"
    return {"prio": prio, "value": value, "tol": _num(s.get("tol")) if prio == "should" else None}


def clean_profile(d) -> dict:
    d = d if isinstance(d, dict) else {}
    src = d.get("limits") if isinstance(d.get("limits"), dict) else {}
    limits = {}
    for k in KEYS:
        x = src.get(k) if isinstance(src.get(k), dict) else {}
        w = _num(x.get("weight"))
        limits[k] = {"low": _side(x.get("low")), "high": _side(x.get("high")),
                     "weight": 1.0 if w is None else w}
    return {"name": str(d.get("name") or "").strip()[:60], "note": str(d.get("note") or "")[:2000],
            "limits": limits}


def _lim(low=None, high=None, weight=1.0):
    def side(x):
        if x is None:
            return None
        prio, value, *tol = x
        return {"prio": prio, "value": value, "tol": tol[0] if tol else None}
    return {"low": side(low), "high": side(high), "weight": weight}


OKUDA_NOTE = ("Range observed in 11 Japanese brewing waters (Okuda et al., J. Brew. Soc. Japan 117(8), 2022): "
              "what is usual, not a legal limit. Should values: targets for low-polished, protein-rich rice "
              "(more sulfate lowers the amino acids). Iron and manganese: NRIB requirement <= 0.02 mg/L.")

BUILTIN_PROFILES = {
    "okuda2022": clean_profile({
        "name": "Okuda 2022 · Japanese brewing waters", "note": OKUDA_NOTE,
        "limits": {
            "Ca": _lim(("should", 15.0), ("must", 24.1)),
            "Mg": _lim(("should", 6.0), ("should", 10.0, 60.0)),
            "Na": _lim(("should", 2.9), ("must", 67.5)),
            "K": _lim(("should", 0.8), ("must", 5.2)),
            "Cl": _lim(("should", 18.0), ("must", 27.5)),
            "SO4": _lim(("should", 90.0), ("must", 94.2)),
            "HCO3": _lim(("must", 22.0), ("should", 40.0)),
            "Fe": _lim(None, ("must", 0.02)),
            "Mn": _lim(None, ("must", 0.02)),
            "hardness": _lim(None, ("should", 4.5, 30.0)),
        }}),
}


def hard_limit(side: str, s: dict):
    """The limit that must hold on a side (must value, or should ± tolerance), else None."""
    if s["prio"] == "must":
        return s["value"]
    if s["prio"] == "should" and s["tol"] is not None:
        f = s["tol"] / 100
        return s["value"] * (1 - f) if side == "low" else s["value"] * (1 + f)
    return None


def judge(v, lim: dict) -> dict:
    """status: ok | tol (should missed, within the tolerance) | bad | none (no limits) | unknown."""
    active = [sd for sd in ("low", "high") if lim[sd]["prio"] != "ignore"]
    if not active:
        return {"status": "none", "side": None, "dev_pct": None}
    if v is None:
        return {"status": "unknown", "side": None, "dev_pct": None}
    for sd in active:
        s = lim[sd]
        lo = sd == "low"
        miss = (s["value"] - v) if lo else (v - s["value"])
        if miss <= 1e-9 * max(1.0, s["value"]):
            continue
        dev = 100 * miss / s["value"] if s["value"] else None
        cap = hard_limit(sd, s)
        out = cap is not None and ((v < cap - 1e-9) if lo else (v > cap + 1e-9))
        return {"status": "bad" if s["prio"] == "must" or out else "tol", "side": sd, "dev_pct": dev}
    return {"status": "ok", "side": None, "dev_pct": None}


# --------------------------------------------------------------------------
# Blends
# --------------------------------------------------------------------------

def mix(sources: list[dict], litres: list[float], grams: dict, profile: dict,
        salt_prices: dict | None = None) -> dict:
    """Values, evaluation, costs and shopping list of an actual blend.

    sources: clean sources (with "id"); litres: per source; grams: salt key -> g.
    """
    salt_prices = salt_prices or {}
    vol = sum(litres)
    shares = [x / vol if vol else 0.0 for x in litres]
    doses = {k: g / vol if vol else 0.0 for k, g in grams.items() if g > 0}
    values, unknown, base = {}, [], {}
    for p in KEYS:
        known = [source_value(s, p) for s in sources]
        b = sum(sh * (v or 0.0) for sh, v in zip(shares, known))
        base[p] = b
        values[p] = b + sum(d * salt_value(k, p) for k, d in doses.items())
        if any(sh > 1e-9 and v is None for sh, v in zip(shares, known)):
            unknown.append(p)
    ev = {p: judge(None if p in unknown else values[p], profile["limits"][p]) for p in KEYS}

    items, missing = [], []
    for s, x in zip(sources, litres):
        if x <= 0:
            continue
        cost = None if s["price_l"] is None else x * s["price_l"]
        if cost is None:
            missing.append(s["name"])
        items.append({"kind": "water", "id": s.get("id"), "name": s["name"], "amount": x, "unit": "L",
                      "share": x / vol if vol else None,
                      "bottles": None if s["tap"] else math.ceil(x / (s["bottle_l"] or 1.5) - 1e-9),
                      "cost": cost})
    for k, g in grams.items():
        if g <= 0:
            continue
        pr = salt_prices.get(k)
        if pr is None:
            missing.append(SALTS[k].addition)
        items.append({"kind": "salt", "key": k, "name": SALTS[k].addition, "amount": g, "unit": "g",
                      "dose": g / vol if vol else None, "bottles": None,
                      "cost": None if pr is None else g / 1000 * pr})
    total = sum(i["cost"] for i in items if i["cost"] is not None)

    notes = {}
    for p, e in ev.items():
        if e["status"] != "bad":
            continue
        lim = profile["limits"][p][e["side"]]
        if e["side"] == "high":
            notes[p] = ("the waters alone are above it; salts only add, a softer water lowers it"
                        if base[p] > lim["value"] else "the salts push it up: conflicts with another limit")
        else:
            adds = any(salt_value(k, p) > 0 for k in grams) or any((source_value(s, p) or 0) > lim["value"]
                                                                  for s in sources)
            notes[p] = ("conflicts with another limit (e.g. sulfate against hardness)" if adds
                        else "none of the selected waters and salts brings it up")
    used = [(sh, s) for sh, s in zip(shares, sources) if sh > 0]
    count = {st: sum(1 for e in ev.values() if e["status"] == st) for st in ("ok", "tol", "bad", "unknown")}
    return {"volume_l": vol, "litres": litres, "grams": {k: g for k, g in grams.items() if g > 0},
            "values": values, "unknown": unknown, "eval": ev, "notes": notes, "count": count, "items": items,
            "cost": {"total": total, "per_l": total / vol if vol else None, "missing": missing},
            "water_price_l": (sum(sh * s["price_l"] for sh, s in used)
                              if used and all(s["price_l"] is not None for _, s in used) else None)}


def realize(shares: list[float], doses: dict, volume_l: float) -> tuple[list[float], dict]:
    """Litres per source and grams per salt, rounded for measuring; the
    largest share takes the rounding so the litres add up to the volume."""
    litres = [round(sh * volume_l / ROUND_L) * ROUND_L if sh > 1e-6 else 0.0 for sh in shares]
    if any(litres):
        i = max(range(len(shares)), key=lambda j: shares[j])
        litres[i] = max(0.0, litres[i] + volume_l - sum(litres))
    litres = [round(x, 6) for x in litres]
    grams = {}
    for k, d in doses.items():
        g = round(d * volume_l / ROUND_G) * ROUND_G
        if g > 0:
            grams[k] = round(g, 6)
    return litres, grams


def realize_checked(shares: list[float], doses: dict, volume_l: float, sources: list[dict], profile: dict,
                    salt_prices: dict | None = None) -> tuple[list[float], dict]:
    """realize(); if the rounded salts break a limit (a must, a tolerance),
    each salt rounded down or up instead, whichever breaks the fewest."""
    litres, grams = realize(shares, doses, volume_l)
    if not mix(sources, litres, grams, profile, salt_prices)["count"]["bad"]:
        return litres, grams
    keys = [k for k, d in doses.items() if d * volume_l > ROUND_G / 100]
    if not keys or len(keys) > 8:
        return litres, grams
    best = None
    for ways in itertools.product((math.floor, math.ceil), repeat=len(keys)):
        g = {}
        for f, k in zip(ways, keys):
            x = round(f(doses[k] * volume_l / ROUND_G) * ROUND_G, 6)
            if x > 0:
                g[k] = x
        cnt = mix(sources, litres, g, profile, salt_prices)["count"]
        score = (cnt["bad"], cnt["tol"], sum(abs(g.get(k, 0.0) - doses[k] * volume_l) for k in keys))
        if best is None or score < best[0]:
            best = (score, g)
    return litres, best[1]


def suggest(sources: list[dict], salts: list[str], profile: dict, salt_prices: dict | None = None,
            order: list | None = None, strength: str = "balanced", margin: float = MARGIN) -> dict:
    """{"best": (shares, doses), "cheapest": (shares, doses)}: shares per
    source (adding up to 1), doses in g/L per salt key; order: the priority
    of the values (clean_order), strength: a key of STRENGTHS."""
    if not sources:
        raise ValueError("no water source selected")
    salt_prices = salt_prices or {}
    salts = [k for k in salts if k in SALTS]
    order = clean_order(order)
    ns = len(sources)
    n0 = ns + len(salts)
    coef = {p: [source_value(s, p) or 0.0 for s in sources] + [salt_value(k, p) for k in salts] for p in KEYS}

    cons = []                      # (kind, param, side, limit, norm)
    for p in KEYS:
        lim = profile["limits"][p]
        for sd in ("low", "high"):
            s = lim[sd]
            if s["prio"] == "ignore":
                continue
            inside = (1 + margin) if sd == "low" else (1 - margin)
            norm = s["value"] if s["value"] > 0 else 1.0
            cons.append(("hard" if s["prio"] == "must" else "soft", p, sd, s["value"] * inside, norm))
            cap = hard_limit(sd, s) if s["prio"] == "should" else None
            if cap is not None:
                cons.append(("hard", p, sd, cap * inside, norm))
    n = n0 + len(cons)
    A, b = [], []
    for i, (_, p, sd, limit, _) in enumerate(cons):
        sign = -1.0 if sd == "low" else 1.0            # sign·value - slack <= sign·limit
        row = [sign * c for c in coef[p]] + [0.0] * len(cons)
        row[n0 + i] = -1.0
        A.append(row)
        b.append(sign * limit)
    eq = [[1.0] * ns + [0.0] * (n - ns)]
    upper0 = [None] * ns + [SALTS[k].max_g_l for k in salts] + [None] * len(cons)

    def slack(kind, param=None):   # the misses of a kind (and value) in parts of their limits
        c = [0.0] * n
        for i, (k, p, _, _, norm) in enumerate(cons):
            if k == kind and (param is None or p == param):
                c[n0 + i] = 1.0 / norm
        return c
    # a water whose analysis lacks a value with a limit: its share, once per such value
    limited = [p for p in KEYS if has_limit(profile["limits"][p])]
    unknown = [float(sum(1 for p in limited if source_value(s, p) is None)) for s in sources] + [0.0] * (n - ns)
    # without a price a water or salt counts as the dearest of its kind: never cheap by omission
    known = [s["price_l"] for s in sources if s["price_l"] is not None]
    dear_w = max(known) if known else 1.0
    known = [salt_prices.get(k) for k in salts if salt_prices.get(k) is not None]
    dear_s = max(known) if known else 0.0
    cost = ([dear_w if s["price_l"] is None else s["price_l"] for s in sources]
            + [(dear_s if salt_prices.get(k) is None else salt_prices[k]) / 1000 + SALT_EFFORT for k in salts]
            + [0.0] * len(cons))

    def run(c, keep, upper=upper0):
        return lp.solve(c, A + [r for r, _ in keep], b + [v for _, v in keep], eq, [1.0], upper)

    def stage(c, keep, relax=False):
        """Optimise c under keep; keep then also holds c at (about) its optimum."""
        if not any(c):
            return keep
        _, f = run(c, keep)
        bound = f + 1e-7 + 1e-6 * abs(f)
        if relax:
            bound += RELAX + RELAX_REL * f
        return keep + [(c, bound)]

    def finish(keep):
        """The cheapest under keep; then small waters left out where keep still holds."""
        x, _ = run(cost, keep)
        upper = list(upper0)
        for j in sorted(range(ns), key=lambda j: x[j]):
            if 1e-9 < x[j] < MIN_SHARE:
                up = upper[:j] + [0.0] + upper[j + 1:]
                try:
                    x, _ = run(cost, keep, up)
                    upper = up
                except lp.Infeasible:
                    pass
        return x

    base = stage(unknown, stage(slack("hard"), []))
    factor = STRENGTHS.get(strength, STRENGTHS["balanced"])
    ranked = [p for p in order if any(slack("soft", p))]
    if factor is None:             # strictly one value after the other
        keep = base
        for p in ranked:
            keep = stage(slack("soft", p), keep, relax=True)
    else:
        c = [0.0] * n
        for i, p in enumerate(ranked):
            w = factor ** (len(ranked) - 1 - i)
            c = [a + w * x for a, x in zip(c, slack("soft", p))]
        keep = stage(c, base)

    def split(x):
        return [max(0.0, v) for v in x[:ns]], {k: x[ns + j] for j, k in enumerate(salts) if x[ns + j] > 1e-9}
    return {"best": split(finish(keep)), "cheapest": split(finish(base))}


# --------------------------------------------------------------------------
# Plans
# --------------------------------------------------------------------------

def clean_plan_water(d) -> dict | None:
    """plan["water"]: the blend a recipe was planned with (its salts are additions)."""
    if not isinstance(d, dict) or not isinstance(d.get("sources"), list):
        return None
    sources = []
    for s in d["sources"]:
        if isinstance(s, dict) and _num(s.get("share")):
            sid = s.get("id")
            sources.append({"id": sid if isinstance(sid, int) and not isinstance(sid, bool) else None,
                            "uid": str(s.get("uid") or "")[:40] or None,
                            "name": str(s.get("name") or "").strip()[:60] or "Water",
                            "share": _num(s.get("share")), "price_l": _num(s.get("price_l"))})
    if not sources:
        return None
    prof = d.get("profile") if isinstance(d.get("profile"), dict) else {}
    ref = prof.get("ref")
    salts = d.get("salts") if isinstance(d.get("salts"), dict) else {}
    return {"sources": sources,
            "price_l": (sum(s["share"] * s["price_l"] for s in sources)
                        if all(s["price_l"] is not None for s in sources) else None),
            "profile": {"ref": ref if isinstance(ref, (int, str)) and not isinstance(ref, bool) else None,
                        "name": str(prof.get("name") or "")[:60]},
            "salts": {k: _num(v) for k, v in salts.items() if k in SALTS and _num(v)},
            "volume_l": _num(d.get("volume_l"))}


def apply_to_plan(plan: dict, sources: list[dict], litres: list[float], grams: dict,
                  profile_ref, profile_name: str, items: dict | None = None) -> dict:
    """The plan with this blend: plan["water"] set, the salts as additions
    (g per L of total water). Salt additions not in the blend are removed
    (their task in the schedule too, when it is named like them); a salt
    keeps the task that adds it, a new one gets a task at the first stage.
    items: salt key -> uid of its inventory item, linked to the addition."""
    items = items or {}
    p = copy.deepcopy(plan)
    vol = sum(litres)
    doses = {k: g / vol for k, g in grams.items() if g > 0 and vol and k in SALTS}
    stages = p.get("stages") or []
    first = min(stages, key=lambda s: s["day"])["name"] if stages else None
    tasks = p["tasks"] = list(p.get("tasks") or [])
    adds, done, gone = [], set(), set()
    for a in p.get("additions", []):
        key = SALT_NAMES.get(a.get("name"))
        if key is None:
            adds.append(a)
        elif key in doses and key not in done:
            adds.append({**a, "dose": round(doses[key], 6), "basis": "water_total", "unit": "g",
                         **({"item": items[key]} if items.get(key) else {})})
            done.add(key)
        else:
            gone.add((a.get("id"), a.get("name")))
    p["tasks"] = tasks = [t for t in tasks if (S.add_of(t), t.get("name")) not in gone]
    ids = {a.get("id") for a in adds}
    for k, d in doses.items():
        if k not in done:
            n = 1
            while f"a{n}" in ids:
                n += 1
            ids.add(f"a{n}")
            adds.append({"id": f"a{n}", "name": SALTS[k].addition, "dose": round(d, 6), "basis": "water_total",
                         "unit": "g", **({"item": items[k]} if items.get(k) else {})})
            if first:
                S.add_row(tasks, stages, f"a{n}", SALTS[k].addition, first)
    p["additions"] = adds
    p["water"] = clean_plan_water({
        "sources": [{"id": s.get("id"), "uid": s.get("uid"), "name": s["name"], "share": x / vol,
                     "price_l": s["price_l"]} for s, x in zip(sources, litres) if x > 0 and vol],
        "profile": {"ref": profile_ref, "name": profile_name},
        "salts": doses, "volume_l": round(vol, 3)})
    return p
