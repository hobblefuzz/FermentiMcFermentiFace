"""Brewing water: blend two waters, add salts, check against target bands.

Ported from the "Brauwasser-Rezeptrechner" spreadsheet (sheets Rezept,
Wasserdaten, Salze, Zielprofil). New: `optimize()` suggests a blend share and
salt doses that bring every value into its band.

Bands are the range observed in 11 Japanese brewing waters (Okuda et al.,
J. Brew. Soc. Japan 117(8), 2022): what is usual, not a legal limit.
Salt mass fractions refer to the hydrate form as sold.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

IONS = ("Ca", "Mg", "Na", "K", "Cl", "SO4", "HCO3")
ROWS = IONS + ("hardness",)          # hardness in °dH
DH_TO_CACO3 = 17.848                 # °dH -> mg/l CaCO3


def hardness_dh(ca: float, mg: float) -> float:
    return (ca / 40.078 + mg / 24.305) * 5.6


# --------------------------------------------------------------------------
# Data
# --------------------------------------------------------------------------

@dataclass
class Salt:
    name: str
    formula: str
    fractions: dict[str, float]      # ion mass per salt mass (hydrate form)
    price_per_kg: float | None = None
    note: str = ""


SALTS = {
    "epsom": Salt("Epsom salt", "MgSO4·7H2O", {"Mg": 0.09861, "SO4": 0.38975},
                  note="Sold as the heptahydrate."),
    "gypsum": Salt("Gypsum", "CaSO4·2H2O", {"Ca": 0.23278, "SO4": 0.55796},
                   note="Brewing gypsum is the dihydrate. Dissolves up to ~2 g/l."),
    "k2so4": Salt("Potassium sulfate", "K2SO4", {"K": 0.44873, "SO4": 0.55124},
                  note="Anhydrous; no hydrate form."),
    "cacl2": Salt("Calcium chloride", "CaCl2·2H2O", {"Ca": 0.27262, "Cl": 0.48232},
                  note="Also sold anhydrous, as hexahydrate or as 77-80 % flakes: check the pack."),
    "nacl": Salt("Table salt", "NaCl", {"Na": 0.39339, "Cl": 0.60666},
                 note="No iodine, no anti-caking agent."),
    "kcl": Salt("Potassium chloride", "KCl", {"K": 0.52446, "Cl": 0.47555}),
}


@dataclass
class Water:
    name: str
    ions: dict[str, float]           # mg/l, keys from IONS
    fe: float | None = None          # mg/l
    mn: float | None = None
    si: float | None = None
    ph: float | None = None
    price_per_l: float | None = None
    tap: bool = False                # tap water: no bottles on the shopping list
    source: str = ""


WATERS = {
    "volvic": Water("Volvic", {"Ca": 11.5, "Mg": 8, "Na": 11.6, "K": 6.2, "Cl": 13.5,
                               "SO4": 8.1, "HCO3": 71}, si=14.8, ph=7.0,
                    source="Manufacturer's mineral analysis; Fe and Mn not declared."),
    "saskia_loeningen": Water("Saskia (spring Löningen)",
                              {"Ca": 29.2, "Mg": 3.1, "Na": 14.9, "K": 1.5, "Cl": 34.7,
                               "SO4": 46.5, "HCO3": 32.1},
                              fe=0.01, mn=0.01, si=8.6, ph=6.5,
                              source="Full analysis 2021; Fe/Mn = detection limit."),
    "distilled": Water("Distilled / RO water", {ion: 0.0 for ion in IONS}),
}


@dataclass
class Band:
    low: float
    target: float
    high: float
    direction: str                   # high | low | mid | neutral
    weight: float = 1.0              # priority of the target in optimize()


# Okuda 2022 bands; targets aim at lower amino acids for low-polished rice.
DEFAULT_PROFILE = {
    "Ca": Band(0.9, 20, 24.1, "mid"),
    "Mg": Band(0.3, 8, 16.3, "mid"),
    "Na": Band(2.9, 67.5, 67.5, "neutral"),
    "K": Band(0.8, 5.2, 5.2, "neutral"),
    "Cl": Band(1.9, 24, 27.5, "mid"),
    "SO4": Band(1.8, 90, 94.2, "high"),
    "HCO3": Band(22, 40, 181.3, "low"),
    "hardness": Band(0.22, 4.5, 5.83, "low"),
}
MID_TOLERANCE = 0.25                 # "mid": target hit within ±25 %


# --------------------------------------------------------------------------
# Calculation
# --------------------------------------------------------------------------

def blend(water_a: Water, water_b: Water | None = None, share_a: float = 1.0) -> dict[str, float]:
    b = water_b or water_a
    return {i: water_a.ions.get(i, 0.0) * share_a + b.ions.get(i, 0.0) * (1 - share_a)
            for i in IONS}


def salt_ions(doses_g_per_l: dict[str, float]) -> dict[str, float]:
    """mg/l of each ion added by salt doses in g per litre."""
    out = {i: 0.0 for i in IONS}
    for key, dose in doses_g_per_l.items():
        for ion, frac in SALTS[key].fractions.items():
            out[ion] += dose * frac * 1000
    return out


def profile(base: dict[str, float], doses_g_per_l: dict[str, float]) -> dict[str, float]:
    """Final ion values plus hardness (°dH)."""
    add = salt_ions(doses_g_per_l)
    v = {i: base[i] + add[i] for i in IONS}
    v["hardness"] = hardness_dh(v["Ca"], v["Mg"])
    return v


def doses_for_volume(salts_total_g: dict[str, float], volume_l: float) -> dict[str, float]:
    """g/l when a fixed amount of salt ends up in `volume_l` (e.g. more water than planned)."""
    return {k: g / volume_l for k, g in salts_total_g.items()}


@dataclass
class RowEval:
    row: str
    value: float
    band: Band
    position: float | None           # 0 = low end, 1 = high end of the band
    status: str                      # below | in | above
    target: str                      # reached | below_target | above_target | off_target | no_target


def _target_status(x: float, b: Band) -> str:
    if b.direction == "neutral":
        return "no_target"
    if b.direction == "high":
        return "reached" if x >= b.target else "below_target"
    if b.direction == "low":
        return "reached" if x <= b.target else "above_target"
    return "reached" if abs(x - b.target) <= MID_TOLERANCE * b.target else "off_target"


def evaluate(values: dict[str, float], prof: dict[str, Band] | None = None) -> list[RowEval]:
    prof = prof or DEFAULT_PROFILE
    out = []
    for r in ROWS:
        b = prof[r]
        x = values[r]
        span = b.high - b.low
        status = "below" if x < b.low else "above" if x > b.high else "in"
        out.append(RowEval(r, x, b, (x - b.low) / span if span else None, status,
                           _target_status(x, b)))
    return out


def quality(water: Water) -> dict[str, str]:
    """Hard requirements of the base water (NRIB): iron and manganese ≤ 0.02 mg/l."""
    def check(v):
        return "unknown" if v is None else "ok" if v <= 0.02 else "exceeded"
    return {"fe": check(water.fe), "mn": check(water.mn)}


def shopping_list(volume_l: float, water_a: Water, water_b: Water | None, share_a: float,
                  doses_g_per_l: dict[str, float], bottle_l: float = 1.5) -> dict:
    """Litres, bottles, grams and costs for one batch (prices where known)."""
    items = []
    for w, share in ((water_a, share_a), (water_b, 1 - share_a)):
        if w is None or share <= 0:
            continue
        litres = volume_l * share
        items.append({
            "name": w.name, "amount": litres, "unit": "l",
            "bottles": None if w.tap else math.ceil(litres / bottle_l - 1e-9),
            "cost": litres * w.price_per_l if w.price_per_l is not None else None,
        })
    for key, dose in doses_g_per_l.items():
        if dose <= 0:
            continue
        s = SALTS[key]
        grams = dose * volume_l
        items.append({"name": s.name, "amount": grams, "unit": "g", "bottles": None,
                      "cost": grams / 1000 * s.price_per_kg if s.price_per_kg is not None else None})
    known = [i["cost"] for i in items if i["cost"] is not None]
    total = sum(known) if known else None
    return {"items": items, "total": total,
            "per_l": total / volume_l if total is not None and volume_l else None}


# --------------------------------------------------------------------------
# Optimizer
# --------------------------------------------------------------------------

@dataclass
class Suggestion:
    share_a: float                   # share of water A (1.0 = no blend)
    doses: dict[str, float]          # g per litre
    values: dict[str, float]
    evaluation: list[RowEval]
    notes: dict[str, str] = field(default_factory=dict)   # row -> why it is out of band


def _row_vec(ions: dict[str, float]) -> list[float]:
    v = [ions.get(i, 0.0) for i in IONS]
    return v + [hardness_dh(v[0], v[1])]


def optimize(water_a: Water, salts: list[str], water_b: Water | None = None,
             share_a: float | None = None, prof: dict[str, Band] | None = None,
             margin: float = 0.03, max_dose: float = 1.0) -> Suggestion:
    """Suggest a blend share and salt doses (g/l) for the target profile.

    Salts only add ions: a value the base water already exceeds can only come
    down by blending with a softer water (water_b, e.g. distilled). Leave
    share_a None to let the optimizer choose the blend, or fix it.

    Minimises, in this order of weight: leaving a band (kept `margin` = 3 %
    inside each limit), missing a target in its direction (Band.weight), and
    the total amount of salt. Convex problem, solved by accelerated projected
    gradient descent.
    """
    prof = prof or DEFAULT_PROFILE
    A = _row_vec(water_a.ions)
    B = _row_vec(water_b.ions) if water_b else A
    free_blend = water_b is not None and share_a is None
    fixed = 1.0 if share_a is None else share_a

    # x = c + M v ; v = [blend share?] + salt doses
    cols, lb, ub = [], [], []
    if free_blend:
        c = B[:]
        cols.append([a - b for a, b in zip(A, B)])
        lb.append(0.0); ub.append(1.0)
    else:
        c = [a * fixed + b * (1 - fixed) for a, b in zip(A, B)]
    for key in salts:
        col = _row_vec({ion: f * 1000 for ion, f in SALTS[key].fractions.items()})
        cols.append(col); lb.append(0.0); ub.append(max_dose)
    nv, nr = len(cols), len(ROWS)

    W_BAND, LAMBDA = 1000.0, 0.01
    lo_m, hi_m, span, tgt, cur_max = [], [], [], [], []
    for r in ROWS:
        b = prof[r]
        s = (b.high - b.low) or 1.0
        lo, hi = b.low * (1 + margin), b.high * (1 - margin)
        if lo > hi:
            lo = hi = (b.low + b.high) / 2
        lo_m.append(lo); hi_m.append(hi); span.append(s)
        tgt.append((b.target, b.direction, b.weight))
        cur_max.append(2 * W_BAND / s ** 2 + (2 * b.weight / b.target ** 2 if b.target else 0.0))

    def grad_obj(v):
        x = [c[i] + sum(cols[j][i] * v[j] for j in range(nv)) for i in range(nr)]
        g_x, f = [0.0] * nr, 0.0
        for i in range(nr):
            xi = x[i]
            viol = (lo_m[i] - xi) if xi < lo_m[i] else (xi - hi_m[i]) if xi > hi_m[i] else 0.0
            if viol:
                f += W_BAND * (viol / span[i]) ** 2
                g_x[i] += 2 * W_BAND * viol / span[i] ** 2 * (-1 if xi < lo_m[i] else 1)
            t, d, wt = tgt[i]
            if t and d != "neutral":
                dev = xi - t
                if (d == "mid") or (d == "high" and dev < 0) or (d == "low" and dev > 0):
                    f += wt * (dev / t) ** 2
                    g_x[i] += 2 * wt * dev / t ** 2
        g = [sum(g_x[i] * cols[j][i] for i in range(nr)) for j in range(nv)]
        for j in range(1 if free_blend else 0, nv):
            f += LAMBDA * v[j]
            g[j] += LAMBDA
        return f, g

    # Jacobi preconditioning and a step size from the largest curvature
    diag = [sum(cur_max[i] * cols[j][i] ** 2 for i in range(nr)) or 1.0 for j in range(nv)]
    p = [1 / math.sqrt(d) for d in diag]
    H = [[sum(cur_max[i] * cols[a][i] * cols[b][i] for i in range(nr)) * p[a] * p[b]
          for b in range(nv)] for a in range(nv)]
    vec = [1.0] * nv
    lam = 1.0
    for _ in range(50):
        w = [sum(H[a][b] * vec[b] for b in range(nv)) for a in range(nv)]
        lam = math.sqrt(sum(x * x for x in w)) or 1.0
        vec = [x / lam for x in w]
    step = 1 / lam

    def clip(u):
        return [min(max(u[j], lb[j] / p[j]), ub[j] / p[j]) for j in range(nv)]

    u = clip([(1.0 if (free_blend and j == 0) else 0.0) / p[j] for j in range(nv)])
    y, t_k, f_prev = u[:], 1.0, None
    for _ in range(20000):
        f, g = grad_obj([y[j] * p[j] for j in range(nv)])
        u_new = clip([y[j] - step * g[j] * p[j] for j in range(nv)])
        f_new, _ = grad_obj([u_new[j] * p[j] for j in range(nv)])
        if f_prev is not None and f_new > f_prev:          # adaptive restart
            t_k, y = 1.0, u[:]
            continue
        t_next = (1 + math.sqrt(1 + 4 * t_k * t_k)) / 2
        y = [u_new[j] + (t_k - 1) / t_next * (u_new[j] - u[j]) for j in range(nv)]
        if f_prev is not None and abs(f_prev - f_new) < 1e-13 and \
                max(abs(a - b) for a, b in zip(u_new, u)) < 1e-10:
            u = u_new
            break
        u, t_k, f_prev = u_new, t_next, f_new
    v = [u[j] * p[j] for j in range(nv)]

    share = round(v[0], 2) if free_blend else fixed
    doses = {}
    for k, key in enumerate(salts):
        d = round(v[k + (1 if free_blend else 0)], 3)
        if d > 0:
            doses[key] = d
    base = blend(water_a, water_b, share)
    values = profile(base, doses)
    ev = evaluate(values, prof)
    added = salt_ions(doses)
    added["hardness"] = hardness_dh(added["Ca"], added["Mg"])
    notes = {}
    for e in ev:
        if e.status == "above" and added[e.row] < 0.01 * e.value:
            notes[e.row] = "base water above the band; only blending with a softer water lowers it"
        elif e.status == "below" and not any(
                _row_vec({i: f for i, f in SALTS[k].fractions.items()})[ROWS.index(e.row)] > 0
                for k in salts):
            notes[e.row] = "none of the allowed salts adds this"
        elif e.status != "in":
            notes[e.row] = "conflicts with another band (e.g. sulfate vs. hardness)"
    return Suggestion(share, doses, values, ev, notes)
