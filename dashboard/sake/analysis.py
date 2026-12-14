"""Moromi analysis: formulas per measurement and the evaluated series.

Ported from Rezept_Vorlage_v5, sheet "Monitoring Daten". Rounded values feed
the next formula exactly as in the spreadsheet (Baumé 2 decimals, ABV 1,
extract 2, original extract 1, dissolution 3, molality 2).

Differences to the spreadsheet, all switched off by default inputs:
- Times are timestamps, so "day" can be fractional (e.g. 13.75).
- Dissolution can use the water and rice actually added up to the moment of
  the measurement (pass `additions`); the spreadsheet always used the planned
  totals.
- Measurements can be excluded: they are still evaluated and shown, but are
  neither the reference for the next ΔBé nor part of a forecast.
- ΔBé is marked `diluted` when water was added between the two measurements
  (dilution lowers Baumé and looks like fast fermentation).
"""

from __future__ import annotations

import bisect
from dataclasses import dataclass

from .numeric import xround

DAY = 86400.0


# --------------------------------------------------------------------------
# Single formulas (spreadsheet column in brackets)
# --------------------------------------------------------------------------

def sg_pycnometer(flask_empty_g: float, flask_water_g: float, flask_sample_g: float) -> float:
    """Specific gravity from pycnometer weights [I]."""
    water = flask_water_g - flask_empty_g
    if water == 0:
        raise ValueError("flask with water weighs the same as the empty flask")
    return (flask_sample_g - flask_empty_g) / water


def baume(sg: float) -> float:
    """Baumé [J]; equals -SMV/10."""
    return xround(((1 / sg) - 1) * 1443 / -10, 2)


def smv(sg: float) -> float:
    """Sake meter value / Nihonshu-do [K]."""
    return xround(((1 / sg) - 1) * 1443, 1)


def abv_from_brix_sg(brix: float, sg: float) -> float:
    """Alcohol % vol from refractometer Brix and SG [L]."""
    return xround(1.646 * brix - 2.703 * (145 - 145 / sg) - 1.794, 1)


def extract_sg(sg: float, abv: float) -> float:
    """SG of the extract alone, alcohol removed (Tabarié) [W]."""
    return sg + 0.0014397 * abv - 0.00000992 * abv ** 2


def plato(sg_ex: float) -> float:
    """°Plato of an extract SG [X]."""
    return -616.868 + 1111.14 * sg_ex - 630.272 * sg_ex ** 2 + 135.997 * sg_ex ** 3


def alcohol_ww(abv: float, sg: float) -> float:
    """Alcohol % by weight [Y]."""
    return abv * 0.78924 / sg


def extract_g100ml(sg: float, abv: float) -> float:
    """Dissolved non-alcohol solids in g/100 ml [O]."""
    w = extract_sg(sg, abv)
    return xround(plato(w) * w, 2)


def original_extract(sg: float, abv: float) -> float:
    """Original extract in °P: extract plus what has been fermented (Balling) [P]."""
    x = plato(extract_sg(sg, abv))
    y = alcohol_ww(abv, sg)
    return xround((2.0665 * y + x) / (100 + 1.0665 * y) * 100, 1)


def dissolution(orig_extract: float, water_l: float, rice_kg: float,
                bound_water_pct: float = 35.0) -> float:
    """Dissolved rice extract per kg dry rice [Q], in kg/kg.

    Total water = brewing water + water bound in the rice (soaking/steaming,
    `bound_water_pct` of the dry rice). Independent of the water ratio, so it
    is the number to compare recipes with.
    """
    total_water = water_l + rice_kg * bound_water_pct / 100
    return xround(total_water * orig_extract / (100 - orig_extract) / rice_kg, 3)


def molality(extract: float, abv: float) -> float:
    """Estimated particle concentration in mol/kg (JP2021136898A) [R]."""
    return xround(0.1013 * extract + 0.2962 * abv - 1.536, 2)


def bmd(baume_value: float, moromi_day: float) -> float:
    """Baumé × days since Tomezoe (Tomezoe = day 1) [M]."""
    return baume_value * moromi_day


# --------------------------------------------------------------------------
# Series
# --------------------------------------------------------------------------

@dataclass
class Measurement:
    ts: float                          # unix time of the sample
    brix: float | None = None          # refractometer reading
    flask_empty_g: float | None = None
    flask_water_g: float | None = None
    flask_sample_g: float | None = None
    sg: float | None = None            # direct SG (density meter) instead of the pycnometer
    excluded: bool = False
    note: str = ""

    def specific_gravity(self) -> float | None:
        if self.sg is not None:
            return self.sg
        if None in (self.flask_empty_g, self.flask_water_g, self.flask_sample_g):
            return None
        try:
            return sg_pycnometer(self.flask_empty_g, self.flask_water_g, self.flask_sample_g)
        except ValueError:
            return None


@dataclass
class Addition:
    """Something added to the batch: water in litres, rice as dry-rice kg."""
    ts: float
    water_l: float = 0.0
    rice_kg: float = 0.0


@dataclass
class Settings:
    start_ts: float                    # day 0 of the batch
    tomezoe_ts: float | None           # moromi day 1; None while still in the moto
    water_l: float                     # total brewing water, used without additions
    rice_kg: float                     # total dry rice incl. koji rice, used without additions
    bound_water_pct: float = 35.0
    stall_below: float = 0.2           # ΔBé/day below this ...
    stall_only_above_be: float = 1.0   # ... while Baumé is above this = stall warning
    fast_above: float | None = 0.7     # ΔBé/day above this = very fast (None: off)
    brix_offset: float = 0.0           # calibration, added to every Brix reading
    abv_offset: float = 0.0            # calibration, added to the calculated ABV


@dataclass
class Row:
    ts: float
    day: float
    moromi_day: float | None
    excluded: bool
    note: str
    sg: float | None = None
    baume: float | None = None
    smv: float | None = None
    abv: float | None = None
    bmd: float | None = None
    delta_be: float | None = None      # Baumé drop per day since the previous valid measurement
    extract: float | None = None
    orig_extract: float | None = None
    dissolution: float | None = None
    molality: float | None = None
    rate: str | None = None            # "stall" | "fast" | None
    stall_suspected: bool = False      # two stall rates in a row
    diluted: bool = False              # water added since the previous valid measurement
    temp_mean: float | None = None     # moromi temperature since the previous valid measurement
    temp_min: float | None = None
    temp_max: float | None = None
    water_l: float | None = None       # water used for dissolution
    rice_kg: float | None = None


def _amounts_at(ts: float, s: Settings, additions: list[Addition] | None) -> tuple[float, float]:
    if not additions:
        return s.water_l, s.rice_kg
    water = sum(a.water_l for a in additions if a.ts <= ts)
    rice = sum(a.rice_kg for a in additions if a.ts <= ts)
    return water, rice


def _temps_between(temps: list[tuple[float, float]], t0: float, t1: float):
    keys = [t for t, _ in temps]
    lo = bisect.bisect_right(keys, t0)
    hi = bisect.bisect_right(keys, t1)
    vals = [v for _, v in temps[lo:hi]]
    if not vals:
        return None, None, None
    return sum(vals) / len(vals), min(vals), max(vals)


def evaluate(measurements: list[Measurement], s: Settings,
             additions: list[Addition] | None = None,
             temps: list[tuple[float, float]] | None = None) -> list[Row]:
    """Evaluate all measurements in time order.

    temps: moromi temperature log as (ts, °C), sorted by time (tracker data).
    """
    rows: list[Row] = []
    prev: Row | None = None            # last valid row with a Baumé value
    prev_stall = False
    temps = sorted(temps) if temps else None
    for m in sorted(measurements, key=lambda m: m.ts):
        day = (m.ts - s.start_ts) / DAY
        mday = None if s.tomezoe_ts is None else (m.ts - s.tomezoe_ts) / DAY + 1
        r = Row(ts=m.ts, day=day, moromi_day=mday, excluded=m.excluded, note=m.note)
        sg = m.specific_gravity()
        if sg is not None:
            r.sg = sg
            r.baume = baume(sg)
            r.smv = smv(sg)
            if m.brix is not None:
                r.abv = xround(abv_from_brix_sg(m.brix + s.brix_offset, sg) + s.abv_offset, 1)
        if r.abv is not None:
            r.extract = extract_g100ml(sg, r.abv)
            r.orig_extract = original_extract(sg, r.abv)
        in_moromi = mday is not None and mday >= 1
        if in_moromi and r.baume is not None:
            r.bmd = bmd(r.baume, mday)
        if in_moromi and r.orig_extract is not None:
            r.water_l, r.rice_kg = _amounts_at(m.ts, s, additions)
            if r.rice_kg > 0:
                r.dissolution = dissolution(r.orig_extract, r.water_l, r.rice_kg, s.bound_water_pct)
        if in_moromi and r.extract is not None:
            r.molality = molality(r.extract, r.abv)

        if r.baume is not None and prev is not None and day > prev.day:
            r.delta_be = xround((prev.baume - r.baume) / (day - prev.day), 2)
            r.diluted = any(prev.ts < a.ts <= m.ts and a.water_l > 0 for a in additions or [])
            if temps:
                r.temp_mean, r.temp_min, r.temp_max = _temps_between(temps, prev.ts, m.ts)
            if r.delta_be < s.stall_below and r.baume > s.stall_only_above_be:
                r.rate = "stall"
            elif s.fast_above is not None and r.delta_be > s.fast_above:
                r.rate = "fast"
            if not m.excluded:
                r.stall_suspected = r.rate == "stall" and prev_stall
        rows.append(r)
        if not m.excluded and r.baume is not None:
            prev = r
            prev_stall = r.rate == "stall"
    return rows
