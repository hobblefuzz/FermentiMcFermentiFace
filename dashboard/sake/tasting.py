"""Tastings of a batch: taste profile (0–5 per attribute), aromas from a
grouped list, off-flavours, an overall rating; several over time.

Logged as batch events of kind "tasting":
  {scores: {attribute: 0..5 in 0.5 steps}, aromas: [key], off: [key],
   rating: 0..10, taster?, sample? (genshu / diluted / stored / bottled),
   serve_c?: serving temperature}
The note of the event holds the free tasting note.
"""

from __future__ import annotations

import math

from .finishing import SAMPLES

ATTRS = [  # key, label, what 0 and 5 mean
    ("sweet", "Sweetness", "none", "very sweet"),
    ("acid", "Acidity", "flat", "very sour"),
    ("bitter", "Bitterness", "none", "very bitter"),
    ("umami", "Umami", "none", "very savoury"),
    ("astringent", "Astringency", "none", "very drying"),
    ("body", "Body", "thin, light", "full, heavy"),
    ("alcohol", "Alcohol warmth", "not felt", "hot"),
    ("finish", "Finish", "short, crisp (kire)", "long, lingering"),
    ("aroma", "Aroma intensity", "faint", "very intense"),
]
ATTR_KEYS = [a[0] for a in ATTRS]

AROMAS = [  # group key, label, [(key, label)]
    ("fruit", "Fruity", [("apple", "apple"), ("pear", "pear"), ("banana", "banana"), ("melon", "melon"),
                         ("grape", "grape"), ("citrus", "citrus"), ("peach", "peach"), ("tropical", "tropical fruit")]),
    ("floral", "Floral & green", [("flowers", "flowers"), ("blossom", "white blossom"), ("herbs", "herbs"),
                                  ("grass", "green, grassy")]),
    ("grain", "Rice & grain", [("steamed_rice", "steamed rice"), ("koji", "koji"), ("mochi", "rice cake (mochi)"),
                               ("cereal", "cereal"), ("bread", "bread, dough")]),
    ("lactic", "Lactic", [("yoghurt", "yoghurt"), ("cream", "cream"), ("butter", "butter"), ("cheese", "cheese")]),
    ("sweet", "Sweet", [("honey", "honey"), ("caramel", "caramel"), ("vanilla", "vanilla"), ("candy", "candy")]),
    ("aged", "Nutty & aged", [("nuts", "nuts"), ("dried_fruit", "dried fruit"), ("soy", "soy sauce"),
                              ("mushroom", "mushroom"), ("chocolate", "chocolate")]),
    ("spice", "Spice & wood", [("pepper", "pepper"), ("anise", "anise"), ("cedar", "cedar (sugi)"), ("wood", "wood")]),
    ("earth", "Earthy & mineral", [("earth", "earth"), ("mineral", "mineral, wet stone")]),
]
AROMA_KEYS = {k for _, _, items in AROMAS for k, _ in items}

OFF = [  # key, label
    ("hineka", "Hine-ka: stale, aged by heat"),
    ("mureka", "Mure-ka: stuffy, unpasteurised sake gone off"),
    ("diacetyl", "Diacetyl: butter, tsuwari-ka"),
    ("acetaldehyde", "Acetaldehyde: bruised apple"),
    ("solvent", "Solvent: nail polish (ethyl acetate)"),
    ("sulphur", "Sulphur: rotten egg, rubber"),
    ("oxidised", "Oxidised: sherry, cardboard"),
    ("musty", "Musty, mouldy (cork)"),
    ("sour", "Sour and cloudy: spoilage (hiochi)"),
    ("bran", "Rice bran (nuka)"),
    ("light", "Light-struck"),
    ("metallic", "Metallic"),
]
OFF_KEYS = {k for k, _ in OFF}


def _num(v):
    if v is None or v == "" or isinstance(v, bool):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _keys(v, allowed: set, limit: int) -> list:
    out = []
    for k in v if isinstance(v, list) else []:
        if isinstance(k, str) and k in allowed and k not in out:
            out.append(k)
    return out[:limit]


def clean(data) -> dict:
    d = data if isinstance(data, dict) else {}
    sc = d.get("scores") if isinstance(d.get("scores"), dict) else {}
    scores = {}
    for k in ATTR_KEYS:
        v = _num(sc.get(k))
        if v is not None:
            scores[k] = round(min(5.0, max(0.0, v)) * 2) / 2
    out = {}
    if scores:
        out["scores"] = scores
    for k, allowed, n in (("aromas", AROMA_KEYS, 40), ("off", OFF_KEYS, 20)):
        keys = _keys(d.get(k), allowed, n)
        if keys:
            out[k] = keys
    r = _num(d.get("rating"))
    if r is not None:
        out["rating"] = round(min(10.0, max(0.0, r)) * 2) / 2
    if str(d.get("taster") or "").strip():
        out["taster"] = str(d["taster"]).strip()[:40]
    if d.get("sample") in SAMPLES:
        out["sample"] = d["sample"]
    s = _num(d.get("serve_c"))
    if s is not None:
        out["serve_c"] = min(70.0, max(-5.0, s))
    return out


def check(d: dict, note: str) -> str | None:
    if d.get("scores") or d.get("aromas") or d.get("off") or d.get("rating") is not None or note.strip():
        return None
    return "enter a score, an aroma, a rating or a note"


def summary(events: list[dict]) -> dict:
    """rows (oldest first), the mean taste profile, how often each aroma and
    off-flavour was noted, the mean rating; vocab: attributes, aroma groups,
    off-flavours for the view."""
    rows = [{"id": e.get("id"), "ts": e["ts"], "note": e.get("note") or "", "data": e.get("data") or {}}
            for e in sorted((e for e in events if e.get("kind") == "tasting"), key=lambda e: (e["ts"], e.get("id") or 0))]
    mean = {}
    for k in ATTR_KEYS:
        vals = [r["data"]["scores"][k] for r in rows if k in (r["data"].get("scores") or {})]
        if vals:
            mean[k] = round(sum(vals) / len(vals), 2)
    count = lambda key: sorted(({k: sum(k in (r["data"].get(key) or []) for r in rows)
                                 for r in rows for k in (r["data"].get(key) or [])}).items(),
                               key=lambda kv: (-kv[1], kv[0]))
    ratings = [r["data"]["rating"] for r in rows if r["data"].get("rating") is not None]
    return {"rows": rows, "mean": mean, "aromas": count("aromas"), "off": count("off"),
            "rating": round(sum(ratings) / len(ratings), 2) if ratings else None,
            "vocab": {"attrs": [{"key": k, "label": l, "low": lo, "high": hi} for k, l, lo, hi in ATTRS],
                      "aromas": [{"key": g, "label": gl, "items": [{"key": k, "label": l} for k, l in items]}
                                 for g, gl, items in AROMAS],
                      "off": [{"key": k, "label": l} for k, l in OFF],
                      "samples": SAMPLES}}
