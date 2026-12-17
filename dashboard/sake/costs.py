"""Ingredient costs of a batch and the price per litre.

A price list (global default for new batches; each batch keeps its own copy):
  currency
  rice_kg    price per kg dry rice (koji rice and kakemai)
  water_l    price per litre of brewing water (moromi and dilution)
  items      [{name, price}] per kg (amounts in g) or per L (amounts in ml),
             matched by name to the additions of the plan and the dry yeast
  fixed      [{name, cost}] per batch: disinfectant, filter paper, ...

Defaults: the spreadsheet "Kostenkalkulation".

Where the price of a line comes from (source): what the batch booked from
inventory lots ("lot": a line per item and lot at the lot's price; the
amounts of the other lines are without them), an inventory item of the same
name ("item": its lot or default price, sake/inventory.py price_index), else
the price list ("list": the batch's own copy or the current one); the water
from the planned blend ("blend"); per-batch items from the list. Water of the
dilution booked from a lot counts for the diluted sake only, as the rest.
"""

from __future__ import annotations

import copy
import math

DEFAULT_PRICES = {
    "currency": "€",
    "rice_kg": 4.78,
    "water_l": 0.29,
    "items": [
        {"name": "Lactic acid 88 %", "price": 35.9},
        {"name": "Epsom salt MgSO4·7H2O", "price": 55.0},
        {"name": "Yeast nutrient", "price": 25.0},
    ],
    "fixed": [
        {"name": "Disinfectant", "cost": 1.45},
        {"name": "Filter paper (5×)", "cost": 0.40},
    ],
}


def _num(v):
    if v is None or v == "" or isinstance(v, bool):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) and x >= 0 else None


def _named(rows, key, n=60) -> list:
    out, seen = [], set()
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, dict):
            continue
        name = str(r.get("name") or "").strip()[:n]
        if name and name not in seen:
            seen.add(name)
            out.append({"name": name, key: _num(r.get(key))})
    return out


def clean(d) -> dict:
    """A type-clean price list; missing parts from the defaults."""
    if not isinstance(d, dict):
        return copy.deepcopy(DEFAULT_PRICES)
    out = {"currency": str(d.get("currency") or DEFAULT_PRICES["currency"]).strip()[:5] or "€"}
    for k in ("rice_kg", "water_l"):
        out[k] = _num(d[k]) if k in d else DEFAULT_PRICES[k]
    out["items"] = _named(d["items"], "price") if "items" in d else copy.deepcopy(DEFAULT_PRICES["items"])
    out["fixed"] = _named(d["fixed"], "cost") if "fixed" in d else copy.deepcopy(DEFAULT_PRICES["fixed"])
    return out


def rescale(prices: dict, factor: float | None, currency: str) -> dict:
    """A price list in another currency: every price times factor (None: no
    price), the currency named."""
    p = clean(prices)
    conv = (lambda v: None) if factor is None else (lambda v: None if v is None else round(v * factor, 6))
    return {**p, "currency": currency, "rice_kg": conv(p["rice_kg"]), "water_l": conv(p["water_l"]),
            "items": [{**x, "price": conv(x["price"])} for x in p["items"]],
            "fixed": [{**x, "cost": conv(x["cost"])} for x in p["fixed"]]}


def _per(unit: str) -> float:
    """Amount units per price unit: g → kg, ml → L, anything else as is."""
    return 1000.0 if unit in ("g", "ml") else 1.0


def price_unit(unit: str) -> str:
    return {"g": "kg", "ml": "L"}.get(unit, unit or "unit")


def summary(prices: dict, rice_g: float, water_ml: float, extras: list[dict],
            dilution_l: float | None = None, genshu_l: float | None = None,
            final_l: float | None = None, water_price: float | None = None, inv=None) -> dict:
    """Cost lines, total and price per litre.

    extras: [{name, amount, unit}] (summed by name here); dilution_l: water
    added (or to add) after pressing, counted for the diluted sake only;
    water_price: price per L of the planned water blend (water calculator),
    else the price list's water. inv: {items: name -> inventory price
    (price_index), used: what the batch booked from lots (inventory_api.used),
    rice: [{amount, item}] rice not from a lot but of an item the plan links
    (part of rice_g)}.
    """
    from . import inventory as I
    p, inv = prices, inv or {}
    blend = water_price is not None
    used = {}
    for u in inv.get("used") or []:
        k = (u["item_id"], u["lot_id"], u["event_kind"] == "dilution")
        if k not in used:
            used[k] = {**u, "qty": 0.0}
        used[k]["qty"] += u["qty"]
    booked = [{"name": f"{u['name']} · lot {u['code']}" if u.get("code") else u["name"], "amount": u["qty"],
               "unit": u["unit"], "price": u["price"], "price_unit": price_unit(u["unit"]), "key": "lot",
               "source": "lot", "item_id": u["item_id"], "lot": u.get("code") or "", "price_from": u["price_from"],
               "dilution": k[2]} for k, u in used.items()]
    rice_items = {}
    for r in inv.get("rice") or []:
        hit = I.lookup(inv.get("items"), "", "g", r["item"])
        if hit and not hit.get("convert") and r["amount"] <= rice_g + 1e-6:
            rice_g -= r["amount"]
            ln = rice_items.setdefault(hit["id"], {
                "name": hit["name"], "amount": 0.0, "unit": "g", "price": hit["price"], "price_unit": "kg",
                "key": "inv", "source": "item", "item_id": hit["id"], "lot": hit.get("lot"), "price_from": hit["source"]})
            ln["amount"] += r["amount"]
    lines = [{"name": "Rice (dry)", "amount": rice_g, "unit": "g", "price": p["rice_kg"], "price_unit": "kg",
              "key": "rice_kg", "source": "list"},
             {"name": "Water (planned blend)" if blend else "Water", "amount": water_ml, "unit": "ml",
              "price": water_price if blend else p["water_l"], "price_unit": "L",
              "key": "water_blend" if blend else "water_l", "source": "blend" if blend else "list"}]
    if booked or rice_items:                      # all of the rice / water from lots: no line of its own
        lines = [ln for ln in lines if ln["amount"] > 1e-6]
    lines[:0] = rice_items.values()
    summed, linked = {}, {}
    for x in extras:
        if x.get("amount") is None:
            continue
        k = (x["name"], x.get("unit") or "g")
        summed[k] = summed.get(k, 0.0) + x["amount"]
        if x.get("item"):
            linked.setdefault(k, x["item"])
    items = {i["name"]: i["price"] for i in p["items"]}
    for (name, unit), amount in summed.items():
        hit = I.lookup(inv.get("items"), name, unit, linked.get((name, unit)))
        ln = {"name": name, "amount": amount, "unit": unit, "price": items.get(name),
              "price_unit": price_unit(unit), "key": "item", "source": "list"}
        if hit:
            ln.update(price=hit["price"], source="item", item_id=hit["id"], lot=hit.get("lot"),
                      price_from=hit["source"])
            if hit.get("convert"):                         # g <-> ml by the item's density
                ln.update(amount=I.convert(amount, unit, hit["convert"], hit["density"]), unit=hit["convert"],
                          price_unit=hit["price_unit"])
        lines.append(ln)
    lines += [b for b in booked if not b["dilution"]]
    for f in p["fixed"]:
        lines.append({"name": f["name"], "amount": None, "unit": "", "price": f["cost"], "price_unit": "batch",
                      "key": "fixed", "source": "list"})
    dil_lines = [b for b in booked if b["dilution"]]
    for ln in lines + dil_lines:
        if ln["price"] is None:
            ln["cost"] = None
        elif ln["amount"] is None:
            ln["cost"] = ln["price"]
        else:
            ln["cost"] = ln["amount"] / _per(ln["unit"]) * ln["price"]
    total = sum(ln["cost"] for ln in lines if ln["cost"] is not None)
    for ln in lines:
        ln["share_pct"] = None if ln["cost"] is None or not total else 100 * ln["cost"] / total
    dil_cost = (dilution_l or 0) * (p["water_l"] or 0) + sum(b["cost"] or 0 for b in dil_lines)
    return {
        "currency": p["currency"], "lines": lines, "total": total,
        "missing": [ln["name"] for ln in lines + dil_lines if ln["price"] is None],
        "dilution_cost": dil_cost, "dilution_lots": dil_lines,
        "per_l_genshu": total / genshu_l if genshu_l else None,
        "per_l_bottled": (total + dil_cost) / final_l if final_l else None,
    }
