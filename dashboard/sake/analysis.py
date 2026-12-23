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
- ΔBé is marked `diluted` when water was added between the two measurements.
  Water alone (no rice) dilutes by a known amount: SG − 1 shrinks with the
  total water (brewing water + water bound in the rice), so Baumé moves
  towards 0 and ABV falls at once. ΔBé then counts the fermentation only
  (`delta_be`); the measured value is `delta_be_measured`, the part of the
  dilution `dilution_be` (Bé). An addition with rice stays only marked: the
  rice brings new sugar.
- `baume_now` / `abv_now`: a measurement converted to the water in the
  batch now, as if the water added after it had been there already (water
  additions only). The forecast runs on these, so it has no step at an
  addition and speaks of the batch as it is now.

Ways of measuring (chosen per measurement, kept with it): the density by a
pycnometer, an SG reading or a Japanese Baumé / nihonshu-do hydrometer;
the ABV from Brix and SG or measured directly (ebulliometer, distillation,
...). What was read is stored; SG, Baumé, SMV and ABV follow from it. A row
names its ways and, where they differ from the previous valid measurement,
the change (`method_change`): values on either side may not be comparable.
"""

from __future__ import annotations

import bisect
import math
from dataclasses import dataclass, replace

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


# --------------------------------------------------------------------------
# Ways of measuring
# --------------------------------------------------------------------------

# Density: one reading per measurement, turned into SG. The Japanese
# hydrometers read at 15 °C against water at 4 °C (SG 15/4, NTA method); a
# pycnometer or SG hydrometer against water at its own temperature. The two
# groups lie about 0.1 Bé / 1 SMV apart, which a change between them names.
DENSITY_BY = {"flask": "Pycnometer", "sg": "SG", "baume": "Baumé hydrometer (15 °C)",
              "smv": "Nihonshu-do meter (15 °C)"}
JP_15_4 = ("baume", "smv")
_DERIVE = ("sg", "flask", "baume", "smv")     # without a stored way: the first reading there is
# Alcohol: from Brix and SG (the formula, with the batch's offsets) or
# measured directly; a direct reading times its dilution factor.
ABV_FORMULA = "brix_sg"
ABV_METHODS = {"ebulliometer": "Ebulliometer", "distillation": "Distillation", "meter": "Digital meter",
               "lab": "Lab", "other": "Other"}
ABV_BY = {ABV_FORMULA: "Brix + SG", **ABV_METHODS, "measured": "Measured"}   # measured: the way not noted
WAY_KEYS = ("density_by", "abv_by", "abv_method", "abv_name", "abv_factor")
LIMITS = {"baume": (-40.0, 40.0), "smv": (-400.0, 400.0), "abv": (0.0, 100.0), "abv_factor": (1.0, 100.0),
          "sg": (0.7, 1.6), "brix": (-10.0, 100.0), "temp_c": (-30.0, 150.0), "ph": (0.0, 14.0)}      # wide: slips, not judgements


def within(k: str, v) -> bool:
    return v is not None and LIMITS[k][0] <= v < LIMITS[k][1]


def sg_from_baume(be: float) -> float:
    """SG of a Baumé reading (baume() reversed)."""
    return 144.3 / (144.3 - be)


def sg_from_smv(v: float) -> float:
    """SG of a nihonshu-do reading (smv() reversed)."""
    return 1443 / (1443 + v)


def way_label(series: str, key: str | None, name: str = "") -> str:
    """'Pycnometer', 'Ebulliometer', 'Other (Alcolyzer)' ..."""
    if not key:
        return "–"
    label = (DENSITY_BY if series == "density" else ABV_BY).get(key, key)
    return f"{label} ({name})" if key == "other" and name else label


def _num(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def clean_ways(d: dict) -> dict:
    """The way fields of a measurement or analysis; unknown values dropped."""
    out, w = {}, {k: v for k, v in d.items() if isinstance(v, str)}
    if w.get("density_by") in DENSITY_BY:
        out["density_by"] = w["density_by"]
    if w.get("abv_by") in (ABV_FORMULA, "measured"):
        out["abv_by"] = w["abv_by"]
    if w.get("abv_method") in ABV_METHODS:
        out["abv_method"] = w["abv_method"]
        name = w.get("abv_name", "").strip()[:40]
        if name and w["abv_method"] == "other":
            out["abv_name"] = name
    f = _num(d.get("abv_factor"))
    if f is not None and f != 1:
        out["abv_factor"] = f
    return out


def check_ways(d: dict) -> str | None:
    """Why the readings cannot be used, or None."""
    for k, what in (("baume", "Baumé reading"), ("smv", "nihonshu-do reading"), ("abv", "ABV"),
                    ("abv_factor", "dilution factor"), ("sg", "SG"), ("brix", "Brix reading"),
                    ("temp_c", "temperature"), ("ph", "pH")):
        lo, hi = LIMITS[k]
        if d.get(k) is not None and not within(k, d[k]):
            return f"the {what} is out of range ({lo:g} to {hi:g})"
    w = [d.get(k) for k in ("flask_empty_g", "flask_water_g", "flask_sample_g")]
    if None not in w and not (w[1] > w[0] and within("sg", sg_pycnometer(*w))):
        return "the three weighings do not fit together: check the pycnometer empty, with water and with the sample"
    return None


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
                bound_water_pct: float = 35.0, grain_kg: float = 0.0) -> float:
    """Dissolved rice extract per kg dry rice [Q], in kg/kg.

    Total water = brewing water + water bound in the rice (soaking/steaming,
    `bound_water_pct` of the dry rice). Independent of the water ratio, so it
    is the number to compare recipes with. grain_kg: other grain added dry
    (e.g. nuruk): counts per kg like rice, brings no bound water.
    """
    total_water = water_l + rice_kg * bound_water_pct / 100
    return xround(total_water * orig_extract / (100 - orig_extract) / (rice_kg + grain_kg), 3)


def total_water(water_l: float, rice_kg: float, bound_water_pct: float = 35.0) -> float:
    """Brewing water + water bound in the rice, in litres (as for dissolution)."""
    return water_l + rice_kg * bound_water_pct / 100


def diluted_sg(sg: float, f: float) -> float:
    """SG after mixing with water: the liquid keeps f of its volume share.
    SG − 1 scales with f (volumes taken as additive)."""
    return 1 + (sg - 1) * f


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
    sg: float | None = None            # SG read (hydrometer, density meter) instead of the pycnometer
    excluded: bool = False
    note: str = ""
    baume_read: float | None = None    # read on a Baumé hydrometer
    smv_read: float | None = None      # read on a nihonshu-do meter
    density_by: str | None = None      # the way chosen (DENSITY_BY); None: from the readings
    abv_read: float | None = None      # ABV measured directly
    abv_factor: float | None = None    # its dilution factor (1:1 diluted = 2)
    abv_method: str | None = None      # how (ABV_METHODS); None: not noted
    abv_name: str = ""                 # the name of an "other" method
    abv_by: str | None = None          # what counts: "brix_sg" | "measured"; None: measured if read

    @classmethod
    def of(cls, ts: float, d: dict, excluded: bool = False, note: str = "") -> "Measurement":
        """From the data of a measurement or analysis event."""
        g = d.get
        return cls(ts=float(ts), brix=g("brix") if within("brix", g("brix")) else None, flask_empty_g=g("flask_empty_g"), flask_water_g=g("flask_water_g"),
                   flask_sample_g=g("flask_sample_g"), sg=g("sg"), excluded=excluded, note=note,
                   baume_read=g("baume"), smv_read=g("smv"), density_by=g("density_by"), abv_read=g("abv"),
                   abv_factor=g("abv_factor"), abv_method=g("abv_method"), abv_name=g("abv_name") or "",
                   abv_by=g("abv_by"))

    def _has(self, way: str) -> bool:
        return {"flask": None not in (self.flask_empty_g, self.flask_water_g, self.flask_sample_g),
                "sg": self.sg is not None, "baume": self.baume_read is not None,
                "smv": self.smv_read is not None}[way]

    def density_method(self) -> str | None:
        """The way the density was measured: the chosen one, else the first reading there is."""
        if self.density_by in DENSITY_BY and self._has(self.density_by):
            return self.density_by
        return next((w for w in _DERIVE if self._has(w)), None)

    def specific_gravity(self) -> float | None:
        w = self.density_method()
        if w == "sg":
            return self.sg if within("sg", self.sg) else None          # an entry of an older version may be anything
        if w == "baume" and within("baume", self.baume_read):
            return sg_from_baume(self.baume_read)
        if w == "smv" and within("smv", self.smv_read):
            return sg_from_smv(self.smv_read)
        if w == "flask":
            try:
                v = sg_pycnometer(self.flask_empty_g, self.flask_water_g, self.flask_sample_g)
                return v if within("sg", v) else None
            except ValueError:
                return None
        return None

    def abv_reading(self) -> tuple[float | None, str | None]:
        """(ABV measured directly with the dilution counted in, its way)."""
        if self.abv_read is None:
            return None, None
        f = self.abv_factor if self.abv_factor and self.abv_factor > 0 else 1.0
        return xround(self.abv_read * f, 2), self.abv_method if self.abv_method in ABV_METHODS else "measured"


def pick_abv(m: Measurement, calc: float | None) -> tuple:
    """(ABV, its way, the other value, its way): the way chosen counts where it
    has a value, else the other one; the other value is a comparison."""
    read, how = m.abv_reading()
    want = m.abv_by if m.abv_by in (ABV_FORMULA, "measured") else "measured" if read is not None else ABV_FORMULA
    formula = ABV_FORMULA if calc is not None else None
    if read is not None and (want == "measured" or calc is None):
        return read, how, calc, formula
    return calc, formula, read, how


def way_key(series: str, key: str | None, name: str = "") -> str | None:
    """What a change of ways compares: the way, an "other" one with its name."""
    return f"other:{name.strip().lower()}" if series == "abv" and key == "other" else key


@dataclass
class Addition:
    """Something added to the batch: water in litres, rice as dry-rice kg,
    other grain (e.g. nuruk, added dry) in kg."""
    ts: float
    water_l: float = 0.0
    rice_kg: float = 0.0
    grain_kg: float = 0.0


@dataclass
class Settings:
    start_ts: float                    # day 0 of the batch
    tomezoe_ts: float | None           # moromi day 1; None while still in the moto
    water_l: float                     # total brewing water, used without additions
    rice_kg: float                     # total dry rice incl. koji rice, used without additions
    bound_water_pct: float = 35.0
    grain_kg: float = 0.0              # other grain (additions marked as grain), used without additions
    stall_below: float | None = 0.2    # ΔBé/day below this ... (None: off)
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
    delta_be: float | None = None      # Baumé drop per day by fermentation since the previous valid measurement
    delta_be_measured: float | None = None   # the same as measured (differs after a water addition)
    dilution_be: float | None = None   # Baumé drop by water added in between (Bé, not per day)
    baume_now: float | None = None     # converted to the water in the batch now (only if water came later)
    abv_now: float | None = None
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
    grain_kg: float | None = None
    density_by: str | None = None      # how the density was measured (DENSITY_BY)
    abv_by: str | None = None          # where the ABV comes from (ABV_BY)
    abv_name: str = ""                 # the name of an "other" method
    abv_alt: float | None = None       # the other ABV of this measurement, a comparison
    abv_alt_by: str | None = None
    method_change: dict | None = None  # {"density" / "abv": {from, to, labels, basis}} vs the previous valid row


def _amounts_at(ts: float, s: Settings, additions: list[Addition] | None) -> tuple[float, float]:
    if not additions:
        return s.water_l, s.rice_kg
    water = sum(a.water_l for a in additions if a.ts <= ts)
    rice = sum(a.rice_kg for a in additions if a.ts <= ts)
    return water, rice


def _grain_at(ts: float, s: Settings, additions: list[Addition] | None) -> float:
    if not additions:
        return s.grain_kg
    return sum(a.grain_kg for a in additions if a.ts <= ts)


def _water_at(ts: float, s: Settings, additions: list[Addition] | None) -> float:
    return total_water(*_amounts_at(ts, s, additions), s.bound_water_pct)


def water_factor(t0: float, t1: float | None, s: Settings, additions: list[Addition] | None) -> float:
    """How much of the liquid at t0 is left per litre after the water-only
    additions in (t0, t1] (t1 None: all): the product of before / after."""
    f = 1.0
    for a in additions or []:
        if a.ts > t0 and (t1 is None or a.ts <= t1) and a.water_l > 0 and not a.rice_kg and not a.grain_kg:
            after = _water_at(a.ts, s, additions)
            if after > 0:
                f *= max(after - a.water_l, 0.0) / after
    return f


def now_basis(rows: list[Row], s: Settings, additions: list[Addition] | None) -> dict | None:
    """The last valid measurement converted to the water in the batch now,
    and that water: the basis for "what does x ml water do" (dilution preview)."""
    last = next((r for r in reversed(rows) if not r.excluded and r.sg is not None), None)
    if last is None:
        return None
    f = water_factor(last.ts, None, s, additions)
    end = max([last.ts] + [a.ts for a in additions or []])
    sg = diluted_sg(last.sg, f)
    return {"ts": last.ts, "sg": sg, "baume": baume(sg),
            "abv": None if last.abv is None else xround(last.abv * f, 1),
            "water_l": _water_at(end, s, additions)}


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
    ways = {"density": None, "abv": None}   # the ways of the last valid row with a value
    temps = sorted(temps) if temps else None
    for m in sorted(measurements, key=lambda m: m.ts):
        day = (m.ts - s.start_ts) / DAY
        mday = None if s.tomezoe_ts is None else (m.ts - s.tomezoe_ts) / DAY + 1
        r = Row(ts=m.ts, day=day, moromi_day=mday, excluded=m.excluded, note=m.note)
        sg, calc = m.specific_gravity(), None
        if sg is not None:
            r.sg = sg
            r.baume = baume(sg)
            r.smv = smv(sg)
            r.density_by = m.density_method()
            if m.brix is not None:
                calc = xround(abv_from_brix_sg(m.brix + s.brix_offset, sg) + s.abv_offset, 1)
        r.abv, r.abv_by, r.abv_alt, r.abv_alt_by = pick_abv(m, calc)
        if "other" in (r.abv_by, r.abv_alt_by):
            r.abv_name = m.abv_name
        r.method_change = _changes(ways, r) or None
        if r.abv is not None and sg is not None:
            r.extract = extract_g100ml(sg, r.abv)
            r.orig_extract = original_extract(sg, r.abv)
        in_moromi = mday is not None and mday >= 1
        if in_moromi and r.baume is not None:
            r.bmd = bmd(r.baume, mday)
        if in_moromi and r.orig_extract is not None:
            r.water_l, r.rice_kg = _amounts_at(m.ts, s, additions)
            r.grain_kg = _grain_at(m.ts, s, additions)
            if r.rice_kg + r.grain_kg > 0:
                r.dissolution = dissolution(r.orig_extract, r.water_l, r.rice_kg, s.bound_water_pct, r.grain_kg)
        if in_moromi and r.extract is not None:
            r.molality = molality(r.extract, r.abv)

        if r.baume is not None and prev is not None and day > prev.day:
            r.delta_be = r.delta_be_measured = xround((prev.baume - r.baume) / (day - prev.day), 2)
            between = [a for a in additions or [] if prev.ts < a.ts <= m.ts]
            r.diluted = any(a.water_l > 0 for a in between)
            if r.diluted and not any(a.rice_kg or a.grain_kg for a in between):
                # water only: what the previous sample would read right after
                # the water; the rest of the drop is fermentation
                be0 = baume(diluted_sg(prev.sg, water_factor(prev.ts, m.ts, s, additions)))
                r.dilution_be = xround(prev.baume - be0, 2)
                r.delta_be = xround((be0 - r.baume) / (day - prev.day), 2)
            if temps:
                r.temp_mean, r.temp_min, r.temp_max = _temps_between(temps, prev.ts, m.ts)
            if r.method_change and "density" in r.method_change:
                pass                   # measured another way: no stall / fast alarm from the step
            elif s.stall_below is not None and r.delta_be < s.stall_below and r.baume > s.stall_only_above_be:
                r.rate = "stall"
            elif s.fast_above is not None and r.delta_be > s.fast_above:
                r.rate = "fast"
            if not m.excluded:
                r.stall_suspected = r.rate == "stall" and prev_stall
        rows.append(r)
        if not m.excluded and r.baume is not None:
            prev = r
            prev_stall = r.rate == "stall"
        if not m.excluded:
            if r.density_by:
                ways["density"] = (r.density_by, "")
            if r.abv_by:
                ways["abv"] = (r.abv_by, r.abv_name)
    for r in rows:                     # converted to the water now
        f = water_factor(r.ts, None, s, additions) if r.sg is not None or r.abv is not None else 1.0
        if f < 1:
            r.baume_now = None if r.sg is None else baume(diluted_sg(r.sg, f))
            r.abv_now = None if r.abv is None else xround(r.abv * f, 1)
    return rows


def _changes(ways: dict, r: Row) -> dict:
    """The ways of r that differ from those of the previous valid row."""
    out = {}
    for series, now in (("density", (r.density_by, "")), ("abv", (r.abv_by, r.abv_name))):
        was = ways[series]
        if not now[0] or not was or way_key(series, *was) == way_key(series, *now):
            continue
        out[series] = {"from": was[0], "to": now[0], "from_label": way_label(series, *was),
                       "to_label": way_label(series, *now),
                       "basis": series == "density" and (was[0] in JP_15_4) != (now[0] in JP_15_4)}
    return out


def abv_check(pairs: list[tuple[float, float]], offset: float) -> dict | None:
    """Measurements with an ABV measured directly and one from Brix + SG, as
    (measured, formula): the mean difference and the ABV offset that would
    close it (the formula's values carry the offset in use)."""
    if not pairs:
        return None
    diff = sum(a - b for a, b in pairs) / len(pairs)
    return {"n": len(pairs), "diff": xround(diff, 2), "offset": xround(offset + diff, 1), "current": offset}


def as_now(rows: list[Row]) -> list[Row]:
    """The rows with Baumé and ABV converted to the water now (for forecasts)."""
    return [replace(r, baume=r.baume_now if r.baume_now is not None else r.baume,
                    abv=r.abv_now if r.abv_now is not None else r.abv)
            if r.baume_now is not None or r.abv_now is not None else r for r in rows]
