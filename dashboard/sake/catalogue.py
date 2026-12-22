"""The quantities of the Analysis view, each described once.

  BATCH   one value per batch (sake/multi.py figures): the key figures and the
          correlation over batches
  PARAM   families with a number to set (sake/multi.py param_value): the key
          "<family>:<number>", e.g. "at_day:baume:10" = Baumé on moromi day 10
  stage_q, add_q, field_q   families from the data of the batches (sake/multi.py
          dynamic): per stage, per addition, per inventory field; names in a
          key are percent-encoded (no ":" or "," of their own)
  DAY     a value per moromi day within a batch (sake/multi.py day_values): the
          correlation within batches
  source  what a quantity is computed from where others are computed from it
          too: between two of the same source a relation is by construction
  CATS, catfield_q   categories of a batch (sake/multi.py categories): text, to
          colour the points of the correlation by

A quantity: key, group, label, unit, decimals; core (in the short list and the
key figures table; the others are found by the search and under "all"); words
(other names to search for: Japanese terms, synonyms); help (one line: what it
is). Day values also: level (a level like Baumé: by default its change per
day). A family: param {label, unit, min, max, step, default}; its label has
"…" where the number goes. The values are computed when asked for, nothing is
stored.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from urllib.parse import quote, unquote

from . import tasting as TS
from . import water as W


@dataclass(frozen=True)
class Q:
    key: str
    group: str
    label: str
    unit: str
    decimals: int
    core: bool = True
    words: str = ""
    help: str = ""
    level: bool = False
    param: dict | None = None

    def row(self) -> dict:
        return {k: v for k, v in asdict(self).items() if v not in ("", None)}


GROUPS = ("Plan", "Rice & koji", "Water", "Additions & yeast", "Stages", "Course", "After pressing",
          "Finished sake", "Costs", "Sensory")
COST_CATS = (("rice", "rice"), ("micro", "cultures (koji-kin, yeast)"), ("chem", "chemicals & additives"),
             ("water", "water"), ("pack", "packaging"), ("cons", "consumables"))
RICE_KINDS = (("kake", "kakemai", "Kakemai"), ("koji", "koji", "Koji rice"))
KOJI_RUN = (("hours", "Koji run, length", "h", 1, True, ""),
            ("core_max", "Koji run, core temperature highest", "°C", 1, True, ""),
            ("core_max_h", "Koji run, highest core temperature after", "h", 1, False, "Hours from the start of the run"),
            ("core_mean", "Koji run, core temperature mean", "°C", 1, False, ""),
            ("chamber_mean", "Koji run, chamber temperature mean", "°C", 1, False, ""),
            ("rh_mean", "Koji run, humidity mean", "% RH", 0, False, ""),
            ("heater_pct", "Koji run, heater on", "%", 0, False, "Share of the run the heater was on"))

BATCH = [
    Q("rice_kg", "Plan", "Rice in all", "kg", 2, words="total rice", help="Rice and koji rice of the plan, dry"),
    Q("koji_pct", "Plan", "Koji share", "%", 0, words="koji-buai 麹歩合 koji ratio",
      help="Koji rice in % of all rice"),
    Q("water_ratio", "Plan", "Water ratio", "L/kg", 2, words="kumizu-buai 汲水歩合",
      help="Water of all stages per kg of all rice"),
    Q("pitch", "Plan", "Yeast pitch rate", "10⁹ cells/kg rice", 1, words="yeast cells kobo 酵母",
      help="Yeast cells of the plan per kg of all rice"),
    Q("kin", "Plan", "Koji-kin", "g/kg rice", 2, words="tane-koji 種麹 spores moyashi",
      help="Koji-kin of the plan per kg of koji rice"),
    *[q for pre, kind, name in RICE_KINDS for q in (
        Q(f"{pre}_polish", "Rice & koji", f"Polish ratio, {name.lower()}", "%", 0, words="seimai-buai 精米歩合",
          help=f"Of the {name.lower()} lots used (inventory: Polish ratio), by weight"),
        Q(f"{pre}_soak", "Rice & koji", f"Water uptake after soaking, {name.lower()}", "%", 1,
          words="kyusui 吸水 soak absorption", help="Weight gain over the dry rice (rice lots, by weight)"),
        Q(f"{pre}_steam", "Rice & koji", f"Weight after steaming, {name.lower()}", "%", 1,
          words="mushi 蒸し steamed", help="Weight gain over the dry rice (rice lots, by weight)"),
        Q(f"{pre}_soak_h", "Rice & koji", f"Soaking time, {name.lower()}", "h", 1, core=False, words="soak"),
        Q(f"{pre}_steam_min", "Rice & koji", f"Steaming time, {name.lower()}", "min", 0, core=False, words="steam"))],
    Q("koji_dekoji", "Rice & koji", "Koji at dekoji", "%", 1, words="dekoji 出麹 koji weight",
      help="Weight gain of the koji over the dry rice when taken out"),
    Q("kin_used", "Rice & koji", "Koji-kin used", "g/kg koji rice", 2, core=False, words="tane-koji 種麹 spores",
      help="Koji-kin logged with the koji rice lots per kg of their dry rice"),
    *[Q("kr_" + k, "Rice & koji", label, unit, dec, core=core, words="koji run fermenter seigiku 製麹",
        help=help_ or "From the fermenter log of the run linked to the koji lot") for k, label, unit, dec, core, help_ in KOJI_RUN],
    *[Q("w_" + k, "Water", f"Brewing water: {label}", unit, 1 if k == "hardness" else 0, core=k == "hardness",
        words=f"{k} water mineral ion", help="The plan's water blend with its salts (analyses of the water items)")
      for k, label, unit in W.PARAMS],
    Q("moto_days", "Course", "Days to Hatsuzoe", "d", 1, words="moto length shubo 酒母",
      help="From the start of the batch to the first addition after the Moto"),
    Q("moromi_days", "Course", "Moromi days to pressing", "d", 1, words="length duration jōsō 上槽",
      help="From the Tomezoe (day 1) to the pressing"),
    Q("temp_max", "Course", "Moromi temperature, highest", "°C", 1, words="peak maximum",
      help="Highest moromi temperature from the Tomezoe to the pressing"),
    Q("temp_mean", "Course", "Moromi temperature, mean", "°C", 1, words="average",
      help="Time-weighted mean moromi temperature from the Tomezoe to the pressing"),
    Q("temp_min", "Course", "Moromi temperature, lowest", "°C", 1, core=False, words="minimum",
      help="Lowest moromi temperature from the Tomezoe to the pressing"),
    Q("drop_max", "Course", "Largest ΔBé per day", "°Bé/d", 2, words="baume drop fermentation speed",
      help="The fastest fall of Baumé by fermentation (water taken out)"),
    Q("drop_max_day", "Course", "Moromi day of the largest ΔBé", "d", 1, core=False, words="peak fermentation"),
    Q("bmd_max", "Course", "BMD, highest", "°Bé·d", 1, core=False, words="baume moromi day peak"),
    Q("bmd_max_day", "Course", "Moromi day of the highest BMD", "d", 1, core=False, words="peak"),
    Q("baume_end", "Course", "Baumé at pressing / latest", "°Bé", 1, words="final end",
      help="The last valid Baumé up to the pressing"),
    Q("abv_end", "Course", "ABV at pressing / latest", "% vol", 1, words="alcohol final end",
      help="The last valid ABV up to the pressing"),
    Q("dil_pct", "After pressing", "Dilution water", "% of genshu", 1, words="kasui 加水 water added",
      help="Water added after pressing in % of the pressed genshu"),
    Q("pu", "After pressing", "Pasteurisation units", "PU", 0, words="hiire 火入れ pasteurization",
      help="All pasteurisation runs logged with the pasteurisation module"),
    Q("hiire_temp", "After pressing", "Pasteurisation temperature", "°C", 1, core=False, words="hiire 火入れ"),
    Q("hiire_n", "After pressing", "Pasteurisations", "", 0, core=False, words="hiire 火入れ count"),
    Q("mature_days", "After pressing", "Days from pressing to bottling", "d", 0, words="maturation storage jukusei 熟成"),
    Q("storage_temp", "After pressing", "Maturation temperature", "°C", 1, core=False, words="storage"),
    Q("abv", "Finished sake", "Alcohol", "% vol", 1, words="abv arukōru",
      help="The latest analysis of the finished sake"),
    Q("smv", "Finished sake", "SMV", "", 1, words="nihonshu-do 日本酒度 sake meter value",
      help="The latest analysis of the finished sake"),
    Q("acidity", "Finished sake", "Acidity", "", 2, words="san-do 酸度 acid",
      help="The latest analysis of the finished sake (mL 0.1 N NaOH per 10 mL)"),
    Q("amino", "Finished sake", "Amino acidity", "", 2, words="amino-san-do アミノ酸度",
      help="The latest analysis of the finished sake"),
    Q("ph", "Finished sake", "pH", "", 2, help="The latest analysis of the finished sake"),
    Q("l_per_kg", "Finished sake", "Yield (genshu)", "L/kg rice", 2, words="output volume",
      help="Pressed genshu per kg of all rice"),
    Q("kasu_pct", "Finished sake", "Sake kasu", "% of rice", 0, words="lees sake-kasu 酒粕",
      help="Kasu in % of all rice"),
    Q("cost_l", "Costs", "Costs per litre genshu", "", 2, words="price money",
      help="Costs of the batch per litre of pressed genshu"),
    *[Q("cost_" + k, "Costs", f"Costs per litre genshu: {label}", "", 2, core=False, words="price money",
        help="Booked from inventory lots, else estimated at item prices") for k, label in COST_CATS],
    Q("rating", "Sensory", "Overall (mean)", "/ 10", 1, words="score quality",
      help="The mean overall rating of the tastings"),
    Q("tastings", "Sensory", "Tastings", "", 0, words="count number",
      help="How many tastings the sake has"),
] + [Q("t_" + k, "Sensory", f"{label} (mean)", "0–5", 1, core=False, help=f"The mean of the tastings: 0 {lo}, 5 {hi}")
     for k, label, lo, hi, *_ in TS.SCALES]

DAY_PARAM = {"label": "moromi day", "unit": "", "min": 1, "max": 90, "step": 1, "default": 10}
PARAM = [
    *[Q(f"at_day:{k}", "Course", f"{label} on moromi day …", unit, dec, core=k in ("baume", "temp"), words=words,
        help="Between two measurements on a straight line; the temperature: the mean of that day", param=DAY_PARAM)
      for k, label, unit, dec, words in (("baume", "Baumé", "°Bé", 2, "be"), ("abv", "ABV", "% vol", 2, "alcohol"),
                                         ("smv", "SMV", "", 1, "nihonshu-do 日本酒度"), ("bmd", "BMD", "°Bé·d", 1, ""),
                                         ("temp", "Moromi temperature", "°C", 1, "temp"))],
    Q("reach:baume", "Course", "Moromi day Baumé falls to …", "d", 1, words="be reaches target time",
      help="The first moromi day with Baumé at or below it (on a straight line between measurements)",
      param={"label": "°Bé", "unit": "°Bé", "min": -10, "max": 15, "step": 0.5, "default": 0}),
]

STAGE_WHAT = {  # what, label, unit, decimals, core
    "day": ("day of the addition", "d", 1, False),
    "rice": ("rice", "% of all rice", 1, False),
    "koji": ("koji share", "% of its rice", 0, False),
    "water": ("water", "% of all water", 1, False),
    "temp": ("temperature, first 12 h", "°C", 1, False),
}
FIELD_SCOPES = {"rice": ("Rice & koji", "Rice used"), "koji_kin": ("Rice & koji", "Koji-kin used"),
                "yeast": ("Additions & yeast", "Yeast used")}


def stage_q(name: str, what: str) -> Q:
    label, unit, dec, core = STAGE_WHAT[what]
    return Q(f"stage:{quote(name, safe='')}:{what}", "Stages", f"{name}: {label}", unit, dec, core=core,
             words="addition stage shikomi 仕込み", help="The logged addition(s) of the stage")


def add_q(name: str, unit: str) -> Q:
    """An addition by name; unit: what its amount is per (g/L water, g/kg rice, g)."""
    return Q(f"add:{quote(name, safe='')}:{quote(unit, safe='')}", "Additions & yeast", name, unit, 3, core=False,
             words="addition extra", help="Logged amounts over all stages per litre of all water or per kg of all "
                                          "rice, as the plan doses it (else the amount)")


def field_q(scope: str, f: dict) -> Q:
    group, what = FIELD_SCOPES[scope]
    return Q(f"field:{scope}:{f['key']}", group, f"{what}: {f['label']}", f.get("unit") or "", 2, core=False,
             words="inventory field", help="The inventory field of the lots used, by amount")


SOURCES = {
    "costs": "the costs of the batch",
    "water": "the planned water blend",
    "koji_run": "the log of the koji run",
    "temp": "the moromi temperature log",
    "baume": "the Baumé measurements of the moromi",
    "kake_w": "the weights of the kakemai",
    "koji_w": "the weights of the koji rice",
    "stage_rice": "the rice shares of the stages (they add up to 100 %)",
    "stage_water": "the water shares of the stages (they add up to 100 %)",
}
BAUME = ("baume_end", "abv_end", "drop_max", "drop_max_day", "bmd_max", "bmd_max_day")


def source(key: str) -> str | None:
    """The key of SOURCES a quantity is computed from, or None."""
    k = str(key)
    if k.startswith("cost_"):
        return "costs"
    if k.startswith("w_"):
        return "water"
    if k.startswith("kr_"):
        return "koji_run"
    if k in ("temp_max", "temp_mean", "temp_min") or k.startswith("at_day:temp:"):
        return "temp"
    if k in BAUME or k.startswith(("at_day:baume:", "at_day:abv:", "at_day:smv:", "at_day:bmd:", "reach:baume:")):
        return "baume"
    if k in ("kake_soak", "kake_steam"):
        return "kake_w"
    if k in ("koji_soak", "koji_steam", "koji_dekoji"):
        return "koji_w"
    if k.startswith("stage:") and k.endswith((":rice", ":water")):
        return "stage_" + k.rsplit(":", 1)[1]
    return None


CATS = {"template": "Template", "origin": "Own / imported", "status": "Status", "rice_kake": "Rice (kakemai)",
        "rice_koji": "Rice (koji rice)", "koji_kin": "Koji-kin", "yeast": "Yeast"}


def catfield_q(scope: str, f: dict) -> tuple[str, str]:
    """(key, label) of a text or choice field of the inventory items used, as a category."""
    return f"catfield:{scope}:{f['key']}", f"{FIELD_SCOPES[scope][1]}: {f['label']}"


def parse(key: str) -> list[str]:
    """The parts of a family key, names decoded."""
    return [unquote(p) for p in str(key).split(":")]


def param_of(key: str) -> tuple[Q, float] | None:
    """(family, number) of a key like "at_day:baume:10", or None."""
    base, _, v = str(key).rpartition(":")
    q = PARAM_BY_KEY.get(base)
    try:
        x = float(v)
    except ValueError:
        return None
    if not q or not (q.param["min"] <= x <= q.param["max"]):
        return None
    return q, x


def param_label(q: Q, x: float) -> str:
    return q.label.replace("…", f"{x:g}" + (f" {q.param['unit']}" if q.param.get("unit") else ""))


DAY = [
    Q("baume", "Course", "Baumé", "°Bé", 2, level=True, words="be density"),
    Q("abv", "Course", "ABV", "% vol", 2, level=True, words="alcohol"),
    Q("smv", "Course", "SMV", "", 1, level=True, words="nihonshu-do 日本酒度"),
    Q("bmd", "Course", "BMD", "°Bé·d", 1, level=True, words="baume moromi day"),
    Q("dissolution", "Course", "Dissolution", "%", 1, level=True, words="yōkai 溶解"),
    Q("molality", "Course", "Molality", "mol/kg", 2, level=True),
    Q("acidity", "Course", "Acidity (san-do)", "", 2, level=True, words="san-do 酸度 acid"),
    Q("amino", "Course", "Amino acidity", "", 2, level=True, words="amino-san-do アミノ酸度"),
    Q("delta_be", "Course", "ΔBé per day", "°Bé/d", 2, words="drop fermentation speed",
      help="By fermentation (water taken out)"),
    Q("temp_mean", "Course", "Moromi temp., mean", "°C", 1, help="Since the measurement before"),
    Q("temp_max", "Course", "Moromi temp., highest", "°C", 1, help="Since the measurement before"),
]

BY_KEY = {q.key: q for q in BATCH}
PARAM_BY_KEY = {q.key: q for q in PARAM}
DAY_BY_KEY = {q.key: q for q in DAY}
