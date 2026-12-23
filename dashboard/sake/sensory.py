"""Sakes for the Sensory view: sakes not brewed here (bought, given, tasted
out) with their master data; their tastings use the format of
sake/tasting.py. Own batches appear in the Sensory view through their
tastings (batch events), with the latest analysis of the finished sake.

Table sakes (schema 13): name, data, note
  data: {brewery?, region?, country?, grade?, traits: [key], rice?, polish?
         (polishing ratio, % of the grain left), yeast?, abv?, smv?, acidity?,
         amino?, bottled? (YYYY-MM or YYYY-MM-DD), price?, size_ml?, source?
         (where it came from)}
Table sake_tastings: sake_id, ts, data (sake/tasting.py), note
"""

from __future__ import annotations

import math
import re

from . import finishing

GRADES = [  # key, label
    ("futsushu", "Futsūshu (table sake)"), ("honjozo", "Honjōzō"), ("tokubetsu_honjozo", "Tokubetsu honjōzō"),
    ("ginjo", "Ginjō"), ("daiginjo", "Daiginjō"), ("junmai", "Junmai"), ("tokubetsu_junmai", "Tokubetsu junmai"),
    ("junmai_ginjo", "Junmai ginjō"), ("junmai_daiginjo", "Junmai daiginjō"), ("other", "other")]
TRAITS = [  # key, label
    ("nama", "nama (unpasteurised)"), ("namazume", "nama-zume (pasteurised once, before storage)"),
    ("namachozo", "nama-chozo (pasteurised once, at bottling)"), ("genshu", "genshu (undiluted)"),
    ("muroka", "muroka (not charcoal-filtered)"), ("nigori", "nigori (cloudy)"), ("koshu", "koshu (aged)"),
    ("sparkling", "sparkling"), ("kimoto", "kimoto"), ("yamahai", "yamahai"), ("taru", "taru (cedar cask)")]
TEXT = {"brewery": 80, "region": 60, "country": 40, "rice": 60, "yeast": 60, "source": 80}
NUMS = {  # key: (min, max)
    "polish": (1, 100), "abv": (0, 60), "smv": (-100, 100), "acidity": (0, 10), "amino": (0, 10),
    "price": (0, 1e7), "size_ml": (0, 1e5)}
ANALYSIS = ("abv", "smv", "acidity", "amino", "ph")        # shown for an own batch, from its latest analyses


def _num(v):
    if v is None or v == "" or isinstance(v, bool):
        return None
    try:
        x = float(str(v).replace(",", "."))
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def clean(body) -> tuple[dict | None, str | None]:
    """{name, data, note} of a sake from a request, or an error text."""
    b = body if isinstance(body, dict) else {}
    name = str(b.get("name") or "").strip()[:120]
    if not name:
        return None, "enter a name"
    d = b.get("data") if isinstance(b.get("data"), dict) else {}
    out = {}
    for k, n in TEXT.items():
        if str(d.get(k) or "").strip():
            out[k] = str(d[k]).strip()[:n]
    if d.get("grade") in dict(GRADES):
        out["grade"] = d["grade"]
    traits = [k for k in dict(TRAITS) if k in (d.get("traits") if isinstance(d.get("traits"), list) else [])]
    if traits:
        out["traits"] = traits
    for k, (lo, hi) in NUMS.items():
        x = _num(d.get(k))
        if x is not None:
            out[k] = min(hi, max(lo, x))
    s = str(d.get("bottled") or "").strip()
    if re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])(-(0[1-9]|[12]\d|3[01]))?", s):
        out["bottled"] = s
    return {"name": name, "data": out, "note": str(b.get("note") or "").strip()[:2000]}, None


def latest_analysis(events: list[dict], settings: dict | None = None) -> dict:
    """Per value the latest of a batch's analyses of the finished sake (kind
    "analysis", sake/finishing.py), with when it was measured. As in the batch:
    the SMV from any reading of the density, the ABV also from Brix and SG
    (settings: the batch's, for its calibration offsets)."""
    st = settings or {}
    latest = finishing.summary(events, st.get("brix_offset") or 0.0, st.get("abv_offset") or 0.0)["latest"]
    out = {k: round(latest[k]["value"], 2) for k in ANALYSIS if k in latest}
    if out:
        out["ts"] = max(latest[k]["ts"] for k in out)
    return out


def vocab() -> dict:
    return {"grades": [{"key": k, "label": l} for k, l in GRADES],
            "traits": [{"key": k, "label": l} for k, l in TRAITS]}
