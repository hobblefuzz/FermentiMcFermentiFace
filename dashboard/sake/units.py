"""Units of the amounts that grow with the batch: rice, koji, kakemai and
water, the rice weights and tares, dilution water and kasu. They are stored
in g and ml (database, exchange files, CSV, API) and shown in g/ml or kg/L
(System → Settings → Amounts, prefs.json "units"):

  auto   kg and L for a batch with at least AUTO_KG of dry rice in its plan
  small  g and ml for every batch
  large  kg and L for every batch

Doses (per L, per kg), lab values, bottle sizes, koji-kin, yeast and extras
with their own unit keep their units. The browser has the same rule
(static/brewing_base.js unitsOf).
"""

from __future__ import annotations

PREFS = ("auto", "small", "large")
AUTO_KG = 10.0


def big(pref: str | None, rice_g: float | None) -> bool:
    """kg and L for a batch with this much dry rice (g) in its plan."""
    if pref == "large":
        return True
    if pref == "small":
        return False
    try:
        return float(rice_g or 0) >= AUTO_KG * 1000
    except (TypeError, ValueError):
        return False


def num(v: float, large: bool) -> str:
    """g or ml in the unit, without it: kg / L with 2 decimals (1 from 100)."""
    if large:
        x = v / 1000
        return f"{x:.1f}" if abs(x) >= 100 else f"{x:.2f}"
    return f"{v:.0f}"


def mass(g: float, large: bool) -> str:
    return f"{num(g, large)} {'kg' if large else 'g'}"


def volume(ml: float, large: bool) -> str:
    return f"{num(ml, large)} {'L' if large else 'ml'}"


def label(base: str, large: bool) -> str:
    """The unit for a column header: "g" -> "kg", "ml" -> "L" when large."""
    return {"g": "kg", "ml": "L"}[base] if large else base


def scale(v: float | None, large: bool, digits: int = 0) -> float | None:
    """g or ml as a number in the unit (for a spreadsheet cell)."""
    if v is None:
        return None
    return round(v / 1000, 3) if large else round(v, digits)
