"""The quantities of the Analysis view, each described once.

  BATCH  one value per batch (sake/multi.py figures): the key figures and the
         correlation over batches
  DAY    a value per moromi day within a batch (sake/multi.py day_values): the
         correlation within batches

A quantity: key, group, label, unit, decimals; core (in the short list and
the key figures table; the others are found by the search and under "all");
words (other names to search for: Japanese terms, synonyms); help (one line:
what it is). Day values also: level (a level like Baumé: by default its
change per day). The values are computed when asked for, nothing is stored.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

from . import tasting as TS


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

    def row(self) -> dict:
        return {k: v for k, v in asdict(self).items() if v not in ("", None)}


GROUPS = ("Plan", "Course", "Finished sake", "Sensory")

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
    Q("moromi_days", "Course", "Moromi days to pressing", "d", 1, words="length duration jōsō 上槽",
      help="From the Tomezoe (day 1) to the pressing"),
    Q("temp_max", "Course", "Moromi temperature, highest", "°C", 1, words="peak maximum",
      help="Highest moromi temperature from the Tomezoe to the pressing"),
    Q("temp_mean", "Course", "Moromi temperature, mean", "°C", 1, words="average",
      help="Time-weighted mean moromi temperature from the Tomezoe to the pressing"),
    Q("drop_max", "Course", "Largest ΔBé per day", "°Bé/d", 2, words="baume drop fermentation speed",
      help="The fastest fall of Baumé by fermentation (water taken out)"),
    Q("baume_end", "Course", "Baumé at pressing / latest", "°Bé", 1, words="final end",
      help="The last valid Baumé up to the pressing"),
    Q("abv_end", "Course", "ABV at pressing / latest", "% vol", 1, words="alcohol final end",
      help="The last valid ABV up to the pressing"),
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
    Q("cost_l", "Finished sake", "Costs per litre genshu", "", 2, words="price money",
      help="Costs of the batch per litre of pressed genshu"),
    Q("rating", "Sensory", "Overall (mean)", "/ 10", 1, words="score quality",
      help="The mean overall rating of the tastings"),
    Q("tastings", "Sensory", "Tastings", "", 0, words="count number",
      help="How many tastings the sake has"),
] + [Q("t_" + k, "Sensory", f"{label} (mean)", "0–5", 1, core=False, help=f"The mean of the tastings: 0 {lo}, 5 {hi}")
     for k, label, lo, hi, *_ in TS.SCALES]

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
DAY_BY_KEY = {q.key: q for q in DAY}
