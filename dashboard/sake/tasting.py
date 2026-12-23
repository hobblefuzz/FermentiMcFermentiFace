"""Tastings of a sake in the steps of a systematic tasting: context,
appearance, nose, palate, conclusion (own wording; comparable to the WSET
Level 3 sake sheet). Scales 0–5 in half steps, shown with a level in words.
Aroma terms in 8 nose groups ordered after the NRIB sake flavour wheel (own
fine terms, Japanese names for later); any noted term can be flagged as a
fault, typical faults are flagged when noted. The SSI type (kunshu, sōshu,
junshu, jukushu) follows from nose intensity and body.

Logged as batch events of kind "tasting" (the note holds the free tasting note):
  {taster?, sample? (genshu / diluted / stored / bottled), serve_c?, open_days?,
   look?: clear | cloudy, clarity?, colour_int?, colour?, marks: [key],
   condition?: clean | unclean,
   scores: {scale: 0..5}          nose intensity, the palate, saltiness …
   aromas: [term], flavours: [term] (palate, only when not as on the nose),
   texture: [key], faults: [term or texture key, noted above],
   mousse?, finish_style?: kire | yoin, quality?, rating?: 0..10, food?}
Older tastings ({scores incl. aroma, aromas, off}) are read the new way (upgrade).
"""

from __future__ import annotations

import math

from .finishing import SAMPLES

L5 = ["low", "medium(−)", "medium", "medium(+)", "high"]
SCALES = [  # key, label, what 0 and 5 mean, levels in words (0–5 split evenly), on the palate radar
    ("nose", "Nose intensity", "faint", "pronounced", ["light", "medium(−)", "medium", "medium(+)", "pronounced"], False),
    ("sweet", "Sweetness", "dry", "luscious", ["dry", "off-dry", "medium-dry", "medium-sweet", "sweet", "luscious"], True),
    ("acid", "Acidity", "flat", "sharp", L5, True),
    ("umami", "Umami", "none", "very savoury", L5, True),
    ("bitter", "Bitterness", "none", "very bitter", L5, True),
    ("astringent", "Astringency", "none", "very drying", L5, True),
    ("body", "Body", "thin, light", "full, heavy", ["light", "medium(−)", "medium", "medium(+)", "full"], True),
    ("alcohol", "Alcohol", "not felt", "hot", ["low", "medium", "high"], True),
    ("intensity", "Flavour intensity", "faint", "pronounced", ["light", "medium(−)", "medium", "medium(+)", "pronounced"], True),
    ("finish", "Finish length", "short", "long", ["short", "medium(−)", "medium", "medium(+)", "long"], True),
    ("salty", "Saltiness", "none", "salty", L5, False),
    ("kime", "Fineness (kime)", "coarse", "very fine", L5, False),
    ("shigeki", "Prickle (shigeki)", "none", "sharp, pungent", L5, False),
]
SCALE_KEYS = [s[0] for s in SCALES]
SHORT = {"intensity": "Intensity", "finish": "Finish"}      # on the radar
RADAR = [s[0] for s in SCALES if s[5]]

GROUPS = [  # key, label, Japanese, [(term, label, Japanese, a fault when noted)]
    ("ginjo", "Ginjō, fruit & flower", "吟醸香・果実・花", [
        ("melon", "melon", "メロン", False), ("banana", "banana", "バナナ", False), ("apple", "apple", "リンゴ", False),
        ("pear", "pear", "洋ナシ", False), ("lychee", "lychee", "ライチ", False), ("peach", "peach", "桃", False),
        ("grape", "grape", "ブドウ", False), ("citrus", "citrus", "柑橘", False),
        ("tropical", "tropical fruit", "トロピカルフルーツ", False), ("bubblegum", "bubblegum, candy", "風船ガム", False),
        ("blossom", "white blossom", "白い花", False), ("flowers", "flowers", "花", False),
        ("solvent", "solvent, nail polish", "セメダイン様", True)]),
    ("wood", "Wood, herbs & nuts", "木香・草・ナッツ", [
        ("cedar", "cedar (sugi)", "杉", False), ("wood", "wood", "木", False), ("herbs", "herbs", "ハーブ", False),
        ("grass", "green, grassy", "青草", False), ("anise", "anise, fennel", "アニス", False),
        ("pepper", "pepper, spice", "スパイス", False), ("nuts", "nuts", "ナッツ", False), ("earth", "earth", "土", False),
        ("mineral", "mineral, wet stone", "ミネラル", False)]),
    ("grain", "Grain & koji", "穀物・麹", [
        ("steamed_rice", "steamed rice", "蒸米", False), ("koji", "koji", "麹", False),
        ("mochi", "rice cake (mochi)", "餅", False), ("cereal", "cereal", "穀物", False),
        ("bread", "bread, dough", "パン生地", False), ("mushroom", "mushroom", "キノコ", False),
        ("bran", "rice bran (nuka)", "糠", True)]),
    ("sweet", "Sweet & caramel", "甘い香り・カラメル", [
        ("honey", "honey", "蜂蜜", False), ("caramel", "caramel", "カラメル", False), ("vanilla", "vanilla", "バニラ", False),
        ("candy", "candy, sweets", "菓子", False), ("roasted", "roasted, toast", "焦げ・ロースト", False),
        ("chocolate", "chocolate", "チョコレート", False)]),
    ("aged", "Oxidation & ageing", "酸化・熟成", [
        ("aged", "aged aroma (hine-ka)", "老香", False), ("nama_hine", "nama-hine (mure-ka)", "生老香", True),
        ("sherry", "sherry", "シェリー", False), ("soy", "soy sauce", "醤油", False),
        ("dried_fruit", "dried fruit", "ドライフルーツ", False),
        ("acetaldehyde", "bruised apple (acetaldehyde)", "アセトアルデヒド", True),
        ("oxidised", "oxidised, stale", "酸化臭", True), ("light", "light-struck", "日光臭", True)]),
    ("sulphur", "Sulphur & yeast", "硫黄・酵母", [
        ("yeast", "yeast", "酵母", False), ("lees", "lees (sake kasu)", "酒粕", False),
        ("sulphur", "sulphur, rotten egg", "硫黄臭", True)]),
    ("taint", "Taints", "移り香", [
        ("rubber", "rubber", "ゴム臭", True), ("musty", "musty, mouldy, cork", "カビ臭", True),
        ("paper", "paper, cardboard", "紙臭", True), ("metallic", "metallic", "金属臭", True),
        ("plastic", "plastic", "プラスチック臭", True)]),
    ("lactic", "Lactic, fatty & sour", "乳・脂肪酸・酸臭", [
        ("yoghurt", "yoghurt", "ヨーグルト", False), ("cream", "cream", "クリーム", False),
        ("butter", "butter", "バター", False), ("cheese", "cheese", "チーズ", False),
        ("diacetyl", "diacetyl (tsuwari-ka)", "つわり香", True), ("fatty_acid", "sweaty, rancid", "脂肪酸臭", True),
        ("vinegar", "vinegar (volatile acidity)", "酢酸臭", True), ("spoiled", "sour, spoiled (hiochi)", "火落ち臭", True)]),
]
TERMS = {t[0]: t for _, _, _, terms in GROUPS for t in terms}

TEXTURE = [  # key, label, Japanese, a fault when noted
    ("silky", "silky", "なめらか", False), ("soft", "soft, round", "まるい", False),
    ("creamy", "creamy", "クリーミー", False), ("dense", "dense, viscous", "とろみ", False),
    ("watery", "watery", "水っぽい", False), ("rough", "rough, harsh", "荒い", True),
    ("unbalanced", "unbalanced", "バランスが悪い", True)]
TEXTURE_KEYS = {t[0] for t in TEXTURE}

LOOK = [("clear", "clear"), ("cloudy", "cloudy (nigori)")]
CLARITY = {"clear": [("bright", "bright"), ("clear", "clear"), ("hazy", "hazy, dull")],
           "cloudy": [("light", "lightly cloudy"), ("medium", "cloudy"), ("thick", "thick, creamy")]}
COLOUR_INT = [("water", "water-white"), ("pale", "pale"), ("medium", "medium"), ("deep", "deep")]
COLOUR = [("none", "colourless"), ("green", "greenish"), ("yellow", "pale yellow"), ("gold", "gold"),
          ("amber", "amber"), ("brown", "brown"), ("white", "white"), ("ivory", "ivory, cream")]
MARKS = [("bubbles", "bubbles"), ("sediment", "sediment (ori)"), ("legs", "legs")]
CONDITION = [("clean", "clean"), ("unclean", "unclean")]
MOUSSE = [("delicate", "delicate"), ("creamy", "creamy"), ("coarse", "coarse")]
FINISH_STYLE = [("kire", "kire: ends cleanly"), ("yoin", "yoin: lingers pleasantly")]
QUALITY = [("faulty", "faulty"), ("poor", "poor"), ("acceptable", "acceptable"), ("good", "good"),
           ("very_good", "very good"), ("outstanding", "outstanding")]
SSI = [  # key, label, what it is, Japanese; nose intensity (high / low) × body (light / rich)
    ("kunshu", "Kunshu", "aromatic", "薫酒"), ("jukushu", "Jukushu", "aged, rich and aromatic", "熟酒"),
    ("soshu", "Sōshu", "light and smooth", "爽酒"), ("junshu", "Junshu", "rich, full", "醇酒")]

OLD_OFF = {"hineka": "aged", "mureka": "nama_hine", "sour": "spoiled"}     # earlier off-flavour keys


def _num(v):
    if v is None or v == "" or isinstance(v, bool):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _keys(v, allowed, limit: int) -> list:
    out = []
    for k in v if isinstance(v, list) else []:
        if isinstance(k, str) and k in allowed and k not in out:
            out.append(k)
    return out[:limit]


def _pick(v, options) -> str | None:
    return v if isinstance(v, str) and v in {k for k, _ in options} else None


def upgrade(data) -> dict:
    """An older tasting read the new way: "aroma" intensity is the nose,
    off-flavours are aroma terms flagged as faults. Idempotent."""
    d = dict(data) if isinstance(data, dict) else {}
    sc = d.get("scores")
    if isinstance(sc, dict) and "aroma" in sc:
        sc = dict(sc)
        sc.setdefault("nose", sc["aroma"])
        sc.pop("aroma")
        d["scores"] = sc
    if "off" in d:
        off = d.pop("off")
        off = [OLD_OFF.get(k, k) for k in (off if isinstance(off, list) else []) if isinstance(k, str)]
        had = {k: d[k] if isinstance(d.get(k), list) else [] for k in ("aromas", "faults")}
        d["aromas"] = had["aromas"] + [k for k in off if k not in had["aromas"]]
        d["faults"] = had["faults"] + off
    return d


def clean(data) -> dict:
    d = upgrade(data)
    out = {}
    if str(d.get("taster") or "").strip():
        out["taster"] = str(d["taster"]).strip()[:40]
    if d.get("sample") in SAMPLES:
        out["sample"] = d["sample"]
    s = _num(d.get("serve_c"))
    if s is not None:
        out["serve_c"] = min(70.0, max(-5.0, s))
    o = _num(d.get("open_days"))
    if o is not None:
        out["open_days"] = round(min(3650.0, max(0.0, o)))
    look = _pick(d.get("look"), LOOK)
    for k, opts in (("look", LOOK), ("clarity", CLARITY.get(look, [])), ("colour_int", COLOUR_INT),
                    ("colour", COLOUR), ("condition", CONDITION), ("mousse", MOUSSE),
                    ("finish_style", FINISH_STYLE), ("quality", QUALITY)):
        v = _pick(d.get(k), opts)
        if v:
            out[k] = v
    marks = _keys(d.get("marks"), {k for k, _ in MARKS}, 5)
    if marks:
        out["marks"] = marks
    sc = d.get("scores") if isinstance(d.get("scores"), dict) else {}
    scores = {}
    for k in SCALE_KEYS:
        v = _num(sc.get(k))
        if v is not None:
            scores[k] = round(min(5.0, max(0.0, v)) * 2) / 2
    if scores:
        out["scores"] = scores
    for k, allowed in (("aromas", TERMS), ("flavours", TERMS), ("texture", TEXTURE_KEYS)):
        keys = _keys(d.get(k), allowed, 60)
        if keys:
            out[k] = keys
    noted = set(out.get("aromas", [])) | set(out.get("flavours", [])) | set(out.get("texture", []))
    faults = _keys(d.get("faults"), noted, 60)
    if faults:
        out["faults"] = faults
    r = _num(d.get("rating"))
    if r is not None:
        out["rating"] = round(min(10.0, max(0.0, r)) * 2) / 2
    if str(d.get("food") or "").strip():
        out["food"] = str(d["food"]).strip()[:200]
    return out


def check(d: dict, note: str) -> str | None:
    if (d.get("scores") or d.get("aromas") or d.get("flavours") or d.get("texture") or d.get("look")
            or d.get("condition") or d.get("quality") or d.get("rating") is not None or note.strip()):
        return None
    return "enter a score, an aroma, a rating or a note"


def level(key: str, v) -> str:
    """The level in words of a 0–5 score, e.g. 3.5 → "medium(+)"."""
    sc = next((s for s in SCALES if s[0] == key), None)
    if sc is None or v is None:
        return ""
    n = len(sc[4])
    return sc[4][min(n - 1, math.floor(v * (n - 1) / 5 + 0.5))]


def ssi_type(scores: dict) -> str | None:
    """SSI's four types from nose intensity (above 2.5 = aromatic) and body
    (above 2.5 = rich); None without both."""
    n, b = (scores or {}).get("nose"), (scores or {}).get("body")
    if n is None or b is None:
        return None
    hi, rich = n > 2.5, b > 2.5
    return "jukushu" if hi and rich else "kunshu" if hi else "junshu" if rich else "soshu"


def appearance_text(d: dict) -> str:
    lbl = lambda opts, k: dict(opts).get(k, "")
    parts = [lbl(CLARITY.get(d.get("look"), []), d.get("clarity")) or lbl(LOOK, d.get("look")),     # the clarity tells the look
             lbl(COLOUR_INT, d.get("colour_int")), lbl(COLOUR, d.get("colour"))]
    parts += [lbl(MARKS, k) for k in d.get("marks") or []]
    return " · ".join(p for p in parts if p)


def vocab() -> dict:
    opts = lambda lst: [{"key": k, "label": l} for k, l in lst]
    return {"scales": [{"key": k, "label": l, "short": SHORT.get(k, l), "low": lo, "high": hi, "levels": lv, "radar": r}
                       for k, l, lo, hi, lv, r in SCALES],
            "groups": [{"key": g, "label": gl, "ja": gj,
                        "terms": [{"key": k, "label": l, "ja": j, "fault": f} for k, l, j, f in terms]}
                       for g, gl, gj, terms in GROUPS],
            "texture": [{"key": k, "label": l, "ja": j, "fault": f} for k, l, j, f in TEXTURE],
            "look": opts(LOOK), "clarity": {k: opts(v) for k, v in CLARITY.items()},
            "colour_int": opts(COLOUR_INT), "colour": opts(COLOUR), "marks": opts(MARKS),
            "condition": opts(CONDITION), "mousse": opts(MOUSSE), "finish_style": opts(FINISH_STYLE),
            "quality": opts(QUALITY),
            "ssi": [{"key": k, "label": l, "what": w, "ja": j} for k, l, w, j in SSI],
            "samples": SAMPLES}


def summary(events: list[dict]) -> dict:
    """rows (oldest first, each with its SSI type), the mean of every scale,
    how often each aroma and fault was noted, the mean rating, the SSI type
    of the mean; vocab for the view."""
    rows = []
    for e in sorted((e for e in events if e.get("kind") == "tasting"), key=lambda e: (e["ts"], e.get("id") or 0)):
        d = upgrade(e.get("data") or {})
        rows.append({"id": e.get("id"), "ts": e["ts"], "note": e.get("note") or "", "data": d,
                     "ssi": ssi_type(d.get("scores")), "created_by": e.get("created_by")})
    mean = {}
    for k in SCALE_KEYS:
        vals = [r["data"]["scores"][k] for r in rows if k in (r["data"].get("scores") or {})]
        if vals:
            mean[k] = round(sum(vals) / len(vals), 2)
    count = lambda key: sorted(({k: sum(k in (r["data"].get(key) or []) for r in rows)
                                 for r in rows for k in (r["data"].get(key) or [])}).items(),
                               key=lambda kv: (-kv[1], kv[0]))
    ratings = [r["data"]["rating"] for r in rows if r["data"].get("rating") is not None]
    return {"rows": rows, "mean": mean, "aromas": count("aromas"), "faults": count("faults"),
            "rating": round(sum(ratings) / len(ratings), 2) if ratings else None,
            "ssi": ssi_type(mean), "vocab": vocab()}
