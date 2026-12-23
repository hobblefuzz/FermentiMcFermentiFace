"""Inventory: items, lots and movements.

  item      what is bought or made: category, name, the unit its
            stock is kept in, minimum stock, default price, the
            manufacturer and the usual supplier (partners), the item fields
            of its category
  lot       one delivery of an item: lot code, supplier, received,
            best-before, price, the lot fields of its category;
            blocked = not to be used (e.g. a recall). origin 'purchase', or
            'production' with the batch and event it came from (bottled
            sake from a bottling step, sake kasu from a pressing).
  movement  a change of a lot's stock: receipt (+), use (-, by a batch),
            produce (+), out (-, sold or given away), correct (+/-, after a
            count), discard (-), drink (-, a bottle of the sake cellar
            opened). The stock of a lot is the sum of its movements; changes
            stay in the audit log.

Sake cellar (category cellar): bought sakes in bottles. An item is a sake of
the Sensory view (data.sake_id: its master data stay there), a lot is a
purchase (date, shop as the supplier, price per bottle, bottles, drink by as
the best-before), a bottle opened is a drink movement. Own bottlings are
products, not cellar items.

Categories say which fields an item and its lots have. The built-in ones
carry the fields the dashboard computes with (polish ratio, cfu/g, pitch
factor, pure substance, bottle size, water analysis); each category can get
extra fields and own categories can be added (settings: meta 'inventory').
Field values are stored as JSON (data), so new fields need no migration.

Prices are per price unit: per kg for an item kept in g, per L for one in
ml, else per unit of stock. The costs of a batch (sake/costs.py) come from
the inventory only: what it booked from lots at the lot prices; what is not
booked yet is estimated at the item's price (price_index): the last lot with
a price received up to the batch's start, else the item's default price,
else its first lot after.

Where an amount of a batch comes from: lot rows [{inv_lot | lot_ref, qty}]
(lot_rows), several when one lot does not hold enough: a rice lot's dry
input (data.lots), its koji-kin (data.kin_lots), each extra of an addition
(extra.lots); water (water_from) and packaging (pack) have rows of their
own; consumables (event kind consume: rows in the item's unit). A water row
may name a tap water item instead of a lot (inv_item): which water it was,
without stock, booking nothing.
"""

from __future__ import annotations

import math
import re
import time
import uuid

from . import costs as C
from . import water as W

UNITS = ("g", "kg", "ml", "L", "pcs")
FIELD_TYPES = ("text", "number", "date", "year", "select")          # for extra fields
MOVE_KINDS = ("receipt", "use", "produce", "out", "correct", "discard", "drink")
MANUAL_MOVES = ("out", "correct", "discard", "drink")    # booked by hand (out: to a buyer, drink: a cellar bottle)
CELLAR = "cellar"
ROLES = ("manufacturer", "supplier", "buyer")
CONTACT = ("person", "street", "zip", "city", "country", "email", "phone", "web")
WARN_DAYS = 30
MAX_EXTRA = 30


def _f(key, label, type_="text", unit=None, level="item", options=None, hint=None):
    f = {"key": key, "label": label, "type": type_, "level": level}
    if unit:
        f["unit"] = unit
    if options:
        f["options"] = [list(o) for o in options]
    if hint:
        f["hint"] = hint
    return f


CATEGORIES = [
    {"key": "rice", "label": "Rice", "unit": "kg", "perishable": True, "fields": [
        _f("variety", "Variety", hint="e.g. Yamada Nishiki, Omachi, Calrose"),
        _f("polish_pct", "Polish ratio", "number", "%", hint="seimai-buai: what is left of the grain"),
        _f("carbs_g", "Carbohydrates", "number", "g/100 g"),
        _f("fat_g", "Fat", "number", "g/100 g"),
        _f("protein_g", "Protein", "number", "g/100 g"),
        _f("year", "Harvest year", "year", level="lot"),
    ]},
    {"key": "micro", "label": "Cultures", "unit": "g", "perishable": True, "fields": [
        _f("kind", "Type", "select", options=[("koji_kin", "Koji spores (koji-kin)"), ("yeast", "Yeast"),
                                               ("lab", "Lactic acid bacteria"), ("mixed", "Mixed starter (e.g. nuruk)"),
                                               ("other", "Other")]),
        _f("species", "Species", hint="e.g. Aspergillus oryzae, Saccharomyces cerevisiae"),
        _f("strain", "Variety / strain", hint="e.g. Kyokai No. 7"),
        _f("form", "Form", "select", options=[("dry", "Dry"), ("liquid", "Liquid")],
           hint="yeast: dry (cfu/g, weighed in g) or liquid (cells per mL, measured in ml)"),
        _f("cfu_g", "cfu/g", "number", hint="colony-forming units per gram, as specified"),
        _f("cells_ml", "Cells per mL", "number", hint="liquid yeast: as the maker says or counted"),
        _f("pitch_rate", "Pitch rate", "number", "cells per kg rice",
           hint="yeast: cells per kg of the total rice, as the maker says; empty: the Kyokai standard 3e9 "
                "(300 g dry yeast of 1e10 cells/g per t of rice); a plan that takes the item as an addition copies it"),
        _f("dose_g_kg", "Koji-kin dose", "number", "g per kg koji rice",
           hint="koji spores: grams per kg of rice made into koji, as the maker says; a plan that takes the item "
                "from the inventory copies it"),
        _f("cfu_g_lot", "cfu/g (certificate)", "number", level="lot", hint="when the lot's certificate says otherwise"),
        _f("cells_ml_lot", "Cells per mL (count)", "number", level="lot",
           hint="liquid yeast: the lot's own value (certificate or cell count)"),
    ]},
    {"key": "chem", "label": "Chemicals & additives", "unit": "g", "perishable": True, "fields": [
        _f("kind", "Type", "select", options=[("acid", "Acid"), ("salt", "Salt"), ("enzyme", "Enzyme"),
                                               ("sugar", "Sugar"), ("nutrient", "Nutrient"),
                                               ("reagent", "Lab reagent (titration)"), ("other", "Other")],
           hint="lab reagent: NaOH solution, KHP, ethanol, indicators; the titration offers these lots first"),
        _f("purity_pct", "Pure substance", "number", "%",
           hint="share of the pure substance as sold, e.g. lactic acid 80 %; the next field says which substance"),
        _f("purity_of", "Pure substance refers to",
           hint="the substance or ion the share is of, e.g. lactic acid, MgSO4·7H2O, MgSO4 (anhydrous), sulfate (SO4)"),
        _f("formula", "Formula", hint="e.g. MgSO4·7H2O"),
        _f("water_salt", "Salt of the water calculator", "water_salt",
           hint="the water calculator then counts it as a salt on hand"),
        _f("density", "Density", "number", "g/ml",
           hint="to book an amount weighed in g from stock kept in ml or L (and the other way round)"),
    ]},
    {"key": "pack", "label": "Packaging", "unit": "pcs", "perishable": False, "fields": [
        _f("kind", "Type", "select", options=[("bottle", "Bottle"), ("jar", "Jar"), ("closure", "Closure"),
                                               ("label", "Label"), ("box", "Box"), ("other", "Other")]),
        _f("colour", "Colour"),
        _f("size_ml", "Size", "number", "ml"),
        _f("weight_g", "Weight", "number", "g"),
    ]},
    {"key": "cons", "label": "Consumables", "unit": "pcs", "perishable": False, "fields": [
        _f("kind", "Type", "select", options=[("cleaning", "Cleaning, disinfection"), ("filter", "Filter, cloth"),
                                               ("other", "Other")]),
    ]},
    {"key": "water", "label": "Water", "unit": "L", "perishable": True, "fields": [
        _f("kind", "Type", "select", options=[("bottled", "Bottled (bottles, canisters)"), ("tap", "Tap water")]),
        _f("bottle_l", "Bottle / canister", "number", "L", hint="bottled water: its size, for the shopping list "
                                                                 "of the water calculator (empty: 1.5 L)"),
        _f("analysis", "Analysis", hint="date or year and where the values come from, e.g. 2025, water works; "
                                        "an empty value below is unknown, not 0"),
        *[_f(k, label if label == k else f"{label} ({k})", "number", unit) for k, label, unit in W.PARAMS
          if k in W.MEASURED],
        _f("pH", "pH", "number"),
    ]},
    {"key": "product", "label": "Products", "unit": "pcs", "perishable": True, "fields": [
        _f("kind", "Type", "select", options=[("sake", "Sake (bottled)"), ("kasu", "Sake kasu"), ("koji", "Koji"),
                                               ("other", "Other")]),
        _f("size_ml", "Bottle size", "number", "ml", hint="bottled sake: bottlings of this size offer the item"),
        _f("abv", "ABV", "number", "%", level="lot"),
    ]},
    {"key": "cellar", "label": "Sake cellar", "unit": "pcs", "perishable": True, "bb_label": "Drink by", "fields": [
        _f("sake_id", "Sake", "sake", hint="the sake of the Sensory view: its label values and tastings are there; "
                                            "empty: a new sake of the item's name"),
    ]},
]
BUILTIN = {c["key"]: c for c in CATEGORIES}


# ---------------------------------------------------------------- helpers
def num(v, lo=None, hi=None):
    if v is None or v == "" or isinstance(v, bool):
        return None
    try:
        x = float(str(v).replace(",", ".")) if isinstance(v, str) else float(v)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(x):
        return None
    if lo is not None:
        x = max(lo, x)
    if hi is not None:
        x = min(hi, x)
    return x


def text(v, n=120) -> str:
    return str(v or "").strip()[:n]


def ref(v):
    """An id (e.g. a partner) or None."""
    x = num(v)
    return int(x) if x is not None and x >= 1 and x == int(x) else None


def date(v):
    """'YYYY-MM-DD' or None."""
    s = text(v, 10)
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        return None
    try:
        time.strptime(s, "%Y-%m-%d")
    except ValueError:
        return None
    return s


def _key(prefix: str) -> str:
    return prefix + uuid.uuid4().hex[:8]


# ---------------------------------------------------------------- categories
def _clean_field(f, keys: set) -> dict | None:
    if not isinstance(f, dict):
        return None
    label = text(f.get("label"), 40)
    if not label:
        return None
    key = f.get("key") if isinstance(f.get("key"), str) and re.fullmatch(r"x_[0-9a-f]{8}", f["key"]) else None
    while key is None or key in keys:
        key = _key("x_")
    keys.add(key)
    out = {"key": key, "label": label, "type": f.get("type") if f.get("type") in FIELD_TYPES else "text",
           "level": "lot" if f.get("level") == "lot" else "item", "extra": True}
    if text(f.get("unit"), 12):
        out["unit"] = text(f.get("unit"), 12)
    if out["type"] == "select":
        opts = f.get("options")
        if isinstance(opts, str):
            opts = opts.split(",")
        vals = []
        for o in opts if isinstance(opts, list) else []:
            o = text(o[0] if isinstance(o, list) and o else o, 40)
            if o and o not in vals:
                vals.append(o)
        if not vals:
            out["type"] = "text"
        else:
            out["options"] = [[o, o] for o in vals[:30]]
    return out


def clean_config(d) -> dict:
    """Settings: extra fields per built-in category, own categories, days
    before a best-before date that count as soon."""
    d = d if isinstance(d, dict) else {}
    extra, keys = {}, set()
    for k, fields in (d.get("extra") or {}).items() if isinstance(d.get("extra"), dict) else ():
        if k in BUILTIN and isinstance(fields, list):
            out = [x for x in (_clean_field(f, keys) for f in fields[:MAX_EXTRA]) if x]
            if out:
                extra[k] = out
    own, ckeys = [], set(BUILTIN)
    for c in d["own"] if isinstance(d.get("own"), list) else []:
        if not isinstance(c, dict) or not text(c.get("label"), 40):
            continue
        key = c.get("key") if isinstance(c.get("key"), str) and re.fullmatch(r"c_[0-9a-f]{8}", c["key"]) else None
        while key is None or key in ckeys:
            key = _key("c_")
        ckeys.add(key)
        own.append({"key": key, "label": text(c.get("label"), 40),
                    "unit": c.get("unit") if c.get("unit") in UNITS else "pcs",
                    "perishable": bool(c.get("perishable", True)),
                    "fields": [x for x in (_clean_field(f, keys) for f in (c["fields"] if isinstance(c.get("fields"), list) else [])[:MAX_EXTRA]) if x]})
    warn = num(d.get("warn_days"), 0, 365)
    return {"extra": extra, "own": own[:30], "warn_days": int(warn) if warn is not None else WARN_DAYS,
            "plan_need": bool(d.get("plan_need"))}


def categories(config: dict) -> list[dict]:
    """Built-in categories with their extra fields, then the own ones."""
    out = []
    for c in CATEGORIES:
        out.append({**c, "builtin": True, "fields": c["fields"] + config["extra"].get(c["key"], [])})
    for c in config["own"]:
        out.append({**c, "builtin": False})
    return out


def _field_value(f, v):
    t = f["type"]
    if t == "number":
        return num(v)
    if t == "year":
        x = num(v)
        return int(x) if x is not None and 1900 <= x <= 2200 else None
    if t == "date":
        return date(v)
    if t == "select":
        return v if v in [o[0] for o in f.get("options", [])] else None
    if t == "water_salt":
        return v if v in W.SALTS else None
    if t == "sake":
        return ref(v)
    return text(v) or None


def clean_fields(vals, cat: dict, level: str) -> dict:
    vals = vals if isinstance(vals, dict) else {}
    out = {}
    for f in cat["fields"]:
        if f["level"] == level:
            v = _field_value(f, vals.get(f["key"]))
            if v is not None:
                out[f["key"]] = v
    return out


# ---------------------------------------------------------------- records
def clean_item(d, cats: dict) -> dict:
    """Columns of an item from a request body; cats: key -> category."""
    d = d if isinstance(d, dict) else {}
    cat = cats.get(d.get("category")) or cats["rice"]
    d = {**d, "data": upgrade_item_data(d.get("data"))}
    return {"category": cat["key"], "name": text(d.get("name"), 80),
            "unit": d.get("unit") if d.get("unit") in UNITS else cat["unit"],
            "min_stock": num(d.get("min_stock"), 0), "price": num(d.get("price"), 0),
            "manufacturer_id": ref(d.get("manufacturer_id")), "supplier_id": ref(d.get("supplier_id")),
            "data": clean_fields(d.get("data"), cat, "item"), "note": text(d.get("note"), 2000)}


PITCH_STANDARD = 3e9     # cells per kg rice (sake/recipe.py)


def upgrade_item_data(data):
    """Item fields stored before schema 12: a yeast's pitch factor (× the Kyokai
    standard) is its pitch rate in cells per kg rice."""
    if not isinstance(data, dict) or "pitch" not in data:
        return data
    data = dict(data)
    f = num(data.pop("pitch"))
    if f and f > 0 and num(data.get("pitch_rate")) is None:
        data["pitch_rate"] = f * PITCH_STANDARD
    return data


def clean_lot(d, cat: dict, now: float) -> dict:
    """Columns of a lot; qty / price_total are handled by the caller."""
    d = d if isinstance(d, dict) else {}
    received = num(d.get("received"))
    return {"code": text(d.get("code"), 60), "supplier_id": ref(d.get("supplier_id")),
            "received": received if received is not None else now,
            "best_before": date(d.get("best_before")) if cat.get("perishable", True) else None,
            "price": num(d.get("price"), 0), "blocked": 1 if d.get("blocked") else 0,
            "data": clean_fields(d.get("data"), cat, "lot"), "note": text(d.get("note"), 2000)}


def clean_partner(d) -> dict:
    d = d if isinstance(d, dict) else {}
    roles = [r for r in ROLES if isinstance(d.get("roles"), list) and r in d["roles"]]
    c = d.get("contact") if isinstance(d.get("contact"), dict) else {}
    return {"name": text(d.get("name"), 80),
            "data": {"roles": roles, "contact": {k: text(c.get(k), 120) for k in CONTACT if text(c.get(k), 120)},
                     "note": text(d.get("note"), 2000)}}


# ---------------------------------------------------------------- stock
def lot_state(lot: dict, moves: list[dict], today: str, warn_days: int) -> dict:
    """Received, used, stock and status of a lot (moves: its live movements)."""
    received = sum(m["qty"] for m in moves if m["kind"] in ("receipt", "produce"))
    stock = round(sum(m["qty"] for m in moves), 6)
    bb = lot.get("best_before")
    days = None
    if bb:
        days = round((time.mktime(time.strptime(bb, "%Y-%m-%d")) - time.mktime(time.strptime(today, "%Y-%m-%d"))) / 86400)
    status = ("blocked" if lot.get("blocked") else "negative" if stock < -1e-9 else "empty" if stock <= 1e-9
              else "expired" if days is not None and days < 0
              else "soon" if days is not None and days <= warn_days else "ok")
    return {"received_qty": round(received, 6), "stock": 0.0 if abs(stock) < 1e-9 else stock,
            "days_left": days, "status": status}


def per(unit: str) -> float:
    """Units of stock per price unit: g per kg, ml per L, else 1."""
    return C._per(unit)


def price_unit(unit: str) -> str:
    return C.price_unit(unit)


def item_state(item: dict, lots: list[dict]) -> dict:
    """Stock, value and warnings of an item over its lots (each with lot_state)."""
    usable = [l for l in lots if not l["blocked"]]
    stock = round(sum(l["stock"] for l in usable), 6)
    pu = per(item.get("unit"))
    value = sum(l["stock"] / pu * l["price"] for l in usable if l["price"] is not None and l["stock"] > 0)
    priced = all(l["price"] is not None for l in usable if l["stock"] > 0)
    open_ = [l for l in usable if l["stock"] > 1e-9]
    bbs = sorted(l["best_before"] for l in open_ if l.get("best_before"))
    flags = []
    if item.get("min_stock") and stock < item["min_stock"]:
        flags.append("low")
    if any(l["status"] == "expired" for l in open_):
        flags.append("expired")
    if any(l["status"] == "soon" for l in open_):
        flags.append("soon")
    if any(l["blocked"] and l["stock"] > 1e-9 for l in lots):
        flags.append("blocked")
    if any(l["stock"] < -1e-9 for l in lots):
        flags.append("negative")
    last = max(lots, key=lambda l: (l["received"], l["id"])) if lots else None
    return {"stock": stock, "value": round(value, 2) if open_ else 0.0, "value_complete": priced,
            "lots_open": len(open_), "next_best_before": bbs[0] if bbs else None, "flags": flags,
            "last_price": last["price"] if last else None, "last_supplier_id": last["supplier_id"] if last else None}


def shopping(items: list[dict], planned: dict | None = None) -> list[dict]:
    """Items below their minimum stock (plus what planned batches need,
    planned: item id -> amount, if counted): what to buy (items with state),
    with the last price and supplier."""
    out = []
    planned = planned or {}
    for it in items:
        st = it["state"]
        want = (it.get("min_stock") or 0) + planned.get(it["id"], 0)
        if want and st["stock"] < want - 1e-9:
            need = want - st["stock"]
            price = st["last_price"] if st["last_price"] is not None else it.get("price")
            out.append({"item_id": it["id"], "name": it["name"], "category": it["category"], "unit": it["unit"],
                        "stock": st["stock"], "min_stock": it["min_stock"], "need": round(need, 6),
                        "supplier_id": st["last_supplier_id"] or it.get("supplier_id"),
                        "planned": round(planned.get(it["id"], 0), 6),
                        "price": price, "price_unit": price_unit(it["unit"]),
                        "cost": round(need / per(it["unit"]) * price, 2) if price is not None else None})
    return out


# ---------------------------------------------------------------- bookings
MASS, VOLUME = {"g": 1.0, "kg": 1000.0}, {"ml": 1.0, "L": 1000.0}
MAX_WATER_ROWS = 6
MAX_PACK_ROWS = 10
MAX_LOT_ROWS = 8


def convert(amount: float, unit: str, to: str, density: float | None = None) -> float | None:
    """amount in `unit` as an amount in `to` (g, kg, ml, L, pcs); between mass
    and volume only with a density (g/ml); None if not possible."""
    if unit == to:
        return amount
    if unit in MASS and to in MASS:
        return amount * MASS[unit] / MASS[to]
    if unit in VOLUME and to in VOLUME:
        return amount * VOLUME[unit] / VOLUME[to]
    if density and density > 0:
        if unit in MASS and to in VOLUME:
            return amount * MASS[unit] / density / VOLUME[to]
        if unit in VOLUME and to in MASS:
            return amount * VOLUME[unit] * density / MASS[to]
    return None


def lot_link(d: dict, lot_key: str = "inv_lot", ref_key: str = "lot_ref") -> dict:
    """The inventory lot (id) or an external lot number (text, no booking) of
    an entry; empty if neither."""
    out = {}
    lot = ref(d.get(lot_key)) if isinstance(d, dict) else None
    if lot:
        out[lot_key] = lot
    r = text(d.get(ref_key), 60) if isinstance(d, dict) else ""
    if r:
        out[ref_key] = r
    return out


def lot_rows(rows) -> list[dict]:
    """Where an amount comes from: [{inv_lot | lot_ref, qty}] (qty in the
    entry's unit; an inventory lot is booked, an external lot number not)."""
    out = []
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, dict):
            continue
        q = num(r.get("qty"), 0)
        link = lot_link(r)
        if q and link:
            out.append({**link, "qty": q})
    return out[:MAX_LOT_ROWS]


def entry_lots(d: dict, total, key: str = "lots", lot_key: str = "inv_lot", ref_key: str = "lot_ref") -> list[dict]:
    """The lot rows of an entry (rice lot, koji-kin, extra): its list, else
    (before schema 9, exchange files of older dashboards) the one lot it
    named for all of the amount."""
    if not isinstance(d, dict):
        return []
    if isinstance(d.get(key), list):
        return lot_rows(d[key])
    link = lot_link(d, lot_key, ref_key)
    q = num(total, 0)
    if not link or not q:
        return []
    return [{**{"inv_lot" if k == lot_key else "lot_ref": v for k, v in link.items()}, "qty": q}]


def from_lots(rows: list[dict]) -> float:
    """The part of an amount booked from inventory lots (its costs come from the lots)."""
    return sum(r["qty"] for r in rows or [] if r.get("inv_lot"))


def without_lot(total, rows: list[dict]) -> float:
    """The part of an amount no row names (no lot, no external number)."""
    rest = (num(total, 0) or 0.0) - sum(r["qty"] for r in rows or [])
    return rest if rest > max(1e-6, 0.001 * (num(total, 0) or 0)) else 0.0


def water_rows(rows) -> list[dict]:
    """Water taken from the inventory: [{inv_lot | lot_ref | inv_item, ml}]
    (inv_item: a tap water item, no lot, books nothing)."""
    out = []
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, dict):
            continue
        ml = num(r.get("ml"), 0)
        link = lot_link(r) or ({"inv_item": ref(r.get("inv_item"))} if ref(r.get("inv_item")) else {})
        if ml and link:
            out.append({**link, "ml": ml})
    return out[:MAX_WATER_ROWS]


def pack_rows(rows) -> list[dict]:
    """Packaging taken at a bottling: [{inv_lot | lot_ref, qty}] (qty in the item's unit)."""
    out = []
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, dict):
            continue
        q = num(r.get("qty"), 0)
        link = lot_link(r)
        if q and link:
            out.append({**link, "qty": q})
    return out[:MAX_PACK_ROWS]


def product_ref(v):
    """An inventory item a batch makes something into: its id, "new" (an item
    of the default name is found or made), else None."""
    return "new" if v == "new" else ref(v)


def size_name(ml: float) -> str:
    return f"{ml / 1000:g} L" if ml >= 1000 else f"{ml:g} ml"


def products(kind: str, data: dict) -> list[dict]:
    """What an event of a batch makes into inventory lots: [{key, item (id |
    "new"), amount, unit, new: the item made for "new"}]. key: where the item
    is named in the event data ("bottles.<i>", "kasu_item")."""
    d, out = data or {}, []
    if kind == "step" and d.get("step") == "bottling":
        for i, b in enumerate(d.get("bottles") or []):
            if b.get("inv_item") and b.get("count"):
                out.append({"key": f"bottles.{i}", "item": b["inv_item"], "amount": b["count"] * b["size_ml"],
                            "unit": "ml", "count": b["count"], "size_ml": b["size_ml"],
                            "new": {"name": f"Sake {size_name(b['size_ml'])}", "unit": "pcs",
                                    "data": {"kind": "sake", "size_ml": b["size_ml"]}}})
    if kind == "press" and d.get("kasu_item") and d.get("kasu_g"):
        out.append({"key": "kasu_item", "item": d["kasu_item"], "amount": d["kasu_g"], "unit": "g",
                    "new": {"name": "Sake kasu", "unit": "kg", "data": {"kind": "kasu"}}})
    return out


def made_qty(p: dict, unit: str) -> float | None:
    """The quantity of a product entry in the unit its item is kept in:
    bottles as pieces, else converted (ml / L, g / kg)."""
    if unit == "pcs":
        return float(p["count"]) if p.get("count") else None
    return convert(p["amount"], p["unit"], unit)


def bookings(kind: str, data: dict) -> list[dict]:
    """What an event of a batch takes from inventory lots:
    [{lot_id, amount, unit, what}] (entries with an external lot number book
    nothing; unit None: in the item's unit)."""
    out = []
    d = data or {}

    def rows(entry, total, unit, what, key="lots", lot_key="inv_lot", ref_key="lot_ref"):
        for r in entry_lots(entry, total, key, lot_key, ref_key):
            if r.get("inv_lot"):
                out.append({"lot_id": r["inv_lot"], "amount": r["qty"], "unit": unit, "what": what})
    if kind == "rice":
        rows(d, d.get("input_g"), "g", "rice")
        rows(d, d.get("kin_g"), "g", "koji-kin", "kin_lots", "kin_lot", "kin_ref")
    if kind == "addition":
        for x in d.get("extras") or []:
            rows(x, x.get("amount"), x.get("unit") or "g", x.get("name") or "")
    if kind == "consume":
        for r in d.get("rows") or []:
            if r.get("inv_lot") and r.get("qty"):
                out.append({"lot_id": r["inv_lot"], "amount": r["qty"], "unit": None, "what": "consumable"})
    if kind in ("addition", "dilution"):
        for r in d.get("water_from") or []:
            if r.get("inv_lot") and r.get("ml"):
                out.append({"lot_id": r["inv_lot"], "amount": r["ml"], "unit": "ml", "what": "water"})
    if kind == "step":
        for r in d.get("pack") or []:
            if r.get("inv_lot") and r.get("qty"):
                out.append({"lot_id": r["inv_lot"], "amount": r["qty"], "unit": None, "what": "packaging"})
    return out


def lot_gaps(kind: str, data: dict) -> list[str]:
    """Pro mode with lots required: inputs of an entry without a lot (from
    the inventory or its number). Tap water needs none."""
    d, out = data or {}, []

    def gap(entry, total, key="lots", lot_key="inv_lot", ref_key="lot_ref"):
        return bool(total) and without_lot(total, entry_lots(entry, total, key, lot_key, ref_key)) > 0
    if kind == "rice":
        if gap(d, d.get("input_g")):
            out.append("the rice")
        if d.get("kind") == "koji" and gap(d, d.get("kin_g"), "kin_lots", "kin_lot", "kin_ref"):
            out.append("the koji-kin")
    if kind == "addition":
        out += [x.get("name") or "an addition" for x in d.get("extras") or [] if gap(x, x.get("amount"))]
    if kind == "step" and d.get("step") == "bottling" and d.get("bottles") and not d.get("lot") \
            and not all(b.get("inv_item") for b in d["bottles"]):
        out.append("the bottles (a lot code or a product item)")
    return out


def booked_amounts(events: list[dict]) -> dict:
    """Amounts of a batch's events taken from inventory lots (their costs come
    from the lots): rice_g (dry input of rice lots), water_ml (moromi),
    dilution_ml."""
    out = {"rice_g": 0.0, "water_ml": 0.0, "dilution_ml": 0.0}
    for e in events:
        d = e.get("data") or {}
        if e.get("kind") == "rice":
            out["rice_g"] += from_lots(entry_lots(d, d.get("input_g")))
        for r in d.get("water_from") or [] if e.get("kind") in ("addition", "dilution") else []:
            if r.get("inv_lot"):
                out["dilution_ml" if e["kind"] == "dilution" else "water_ml"] += r.get("ml") or 0
    return out


# ---------------------------------------------------------------- what a plan needs
def needs(plan: dict, amounts: dict) -> list[dict]:
    """What a batch of this plan takes: [{what, amount, unit, uid, name}]
    (uid: the item the plan links; name: matched by name without a link)."""
    L = plan.get("links") or {}
    out = [{"what": "Koji rice (dry)", "amount": amounts.get("koji_g") or 0, "unit": "g", "uid": L.get("koji_rice")},
           {"what": "Kakemai (dry)", "amount": amounts.get("kakemai_g") or 0, "unit": "g", "uid": L.get("kakemai")}]
    if amounts.get("koji_kin_g"):
        out.append({"what": "Koji-kin", "amount": amounts["koji_kin_g"], "unit": "g", "uid": L.get("koji_kin")})
    for a in amounts.get("additions") or []:
        if a.get("amount"):
            out.append({"what": a["name"], "amount": a["amount"], "unit": a.get("unit") or "g", "uid": a.get("item"),
                        "name": a["name"]})
    w = plan.get("water")
    for s in (w or {}).get("sources") or []:
        out.append({"what": f"Water: {s['name']}", "amount": s["share"] * (amounts.get("water_ml") or 0), "unit": "ml",
                    "uid": s.get("uid"), "name": s["name"]})
    return [x for x in out if x["amount"]]


def check(rows: list[dict], items: list[dict]) -> list[dict]:
    """Need against stock: each row with its item (by link or name), the
    need in the item's unit, the item's stock and whether all rows on that
    item together fit. items: with lots and state."""
    by_uid = {it.get("uid"): it for it in items if it.get("uid")}
    by_name = {}
    for it in items:
        by_name.setdefault(it["name"].strip().lower(), it)
    out, total = [], {}
    for r in rows:
        it = (by_uid.get(r.get("uid")) if r.get("uid") else None) \
            or (by_name.get(r["name"].strip().lower()) if r.get("name") else None)
        q = None
        if it:
            q = convert(r["amount"], r["unit"], it["unit"], num((it.get("data") or {}).get("density"), 0))
            if q is not None:
                total[it["id"]] = total.get(it["id"], 0.0) + q
        out.append({"what": r["what"], "amount": r["amount"], "unit": r["unit"],
                    "item": {"id": it["id"], "name": it["name"], "unit": it["unit"]} if it else None,
                    "need": q, "stock": it["state"]["stock"] if it else None})
    for r in out:
        if r["item"] and r["need"] is not None:
            short = total[r["item"]["id"]] - r["stock"]
            r["short"] = round(short, 6) if short > 1e-9 else 0.0
    return out


def price_at(item: dict, lots: list[dict], at: float | None) -> dict | None:
    """The price of an item for a batch started at `at` (None: now), per
    price unit, and where it comes from (lot or item)."""
    priced = sorted((l for l in lots if l.get("price") is not None), key=lambda l: (l["received"], l["id"]))
    before = [l for l in priced if at is None or l["received"] <= at]
    if before:
        l = before[-1]
        return {"price": l["price"], "source": "lot", "lot": l.get("code") or "", "received": l["received"]}
    if item.get("price") is not None:
        return {"price": item["price"], "source": "item"}
    if priced:
        l = priced[0]
        return {"price": l["price"], "source": "lot", "lot": l.get("code") or "", "received": l["received"]}
    return None


def price_index(items: list[dict], at: float | None) -> dict:
    """name (lower case) -> the item's price for a batch started at `at`:
    {id, name, unit, price_unit, price, source, lot?}; items with lots."""
    out = {}
    for it in items:
        p = price_at(it, it.get("lots") or [], at)
        key = it["name"].strip().lower()
        if p:
            x = {"id": it["id"], "name": it["name"], "unit": it["unit"], "price_unit": price_unit(it["unit"]),
                 "category": it.get("category"), "data": it.get("data") or {}, **p}
            out.setdefault(key, x)
            if it.get("uid"):
                out["#" + it["uid"]] = x                   # linked by a plan (uid)
            out[f"@{it['id']}"] = x                        # the item of a lot the batch booked
    return out


def lookup(index: dict | None, name: str, unit: str, uid: str | None = None,
           item_id: int | None = None) -> dict | None:
    """The inventory price of an addition (name, unit g | ml | ...): the item
    the plan links (uid), else the item of a lot the batch booked for it
    (item_id), else the item of that name, if kept in a matching unit (g / kg
    for g, ml / L for ml), or with a density to convert g and ml: then
    "convert" names the unit (g | ml) the amount is to be taken in."""
    index = index or {}
    hit = index.get("#" + uid) if uid else None
    hit = hit or (index.get(f"@{item_id}") if item_id else None)
    hit = hit or index.get((name or "").strip().lower())
    if not hit:
        return None
    if hit["price_unit"] == price_unit(unit):
        return hit
    base = {"kg": "g", "L": "ml"}.get(hit["price_unit"])
    dens = num((hit.get("data") or {}).get("density"), 0)
    if base and convert(1, unit, base, dens) is not None:
        return {**hit, "convert": base, "density": dens}
    return None


def warnings(items: list[dict]) -> list[dict]:
    """Lots expired or expiring soon (with stock), blocked lots with stock,
    items below their minimum; worst first."""
    out = []
    for it in items:
        for l in it["lots"]:
            if l["stock"] < -1e-9:
                out.append({"code": "negative", "item_id": it["id"], "lot_id": l["id"], "name": it["name"],
                            "lot": l["code"], "stock": l["stock"], "unit": it["unit"]})
                continue
            if l["stock"] <= 1e-9:
                continue
            if l["blocked"]:
                out.append({"code": "blocked", "item_id": it["id"], "lot_id": l["id"], "name": it["name"], "lot": l["code"]})
            elif l["status"] in ("expired", "soon"):
                out.append({"code": l["status"], "item_id": it["id"], "lot_id": l["id"], "name": it["name"],
                            "lot": l["code"], "best_before": l["best_before"], "days_left": l["days_left"],
                            "category": it["category"]})
        if "low" in it["state"]["flags"]:
            out.append({"code": "low", "item_id": it["id"], "name": it["name"], "stock": it["state"]["stock"],
                        "min_stock": it["min_stock"], "unit": it["unit"]})
    order = {"expired": 0, "blocked": 1, "negative": 2, "soon": 3, "low": 4}
    return sorted(out, key=lambda w: (order[w["code"]], w.get("days_left") or 0, w["name"]))


def drink_lot(lots: list[dict]):
    """The lot a bottle of the cellar is taken from: in stock and not blocked,
    the earliest drink-by first (none last), then the oldest purchase."""
    usable = [l for l in lots if not l["blocked"] and l["stock"] > 1e-9]
    return min(usable, key=lambda l: (l.get("best_before") or "9999-99-99", l["received"], l["id"]), default=None)
