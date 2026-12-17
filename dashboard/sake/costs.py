"""Ingredient costs of a batch and the price per litre, from the inventory.

Each line says where its price comes from (source):
  lot    booked from an inventory lot: the lot's price (else the item's
         default price); a line per item and lot
  item   not booked (yet): estimated at the price of the inventory item
         the plan links, else of the item of the same name (its last lot
         received up to the start of the batch, else its default price,
         sake/inventory.py price_index)
  blend  water not booked: the price per litre of the planned water blend
         (water calculator, the prices of its water items)
  none   no price: no lot, no item, no blend; the line counts as missing
Consumables (disinfectant, filter paper …) are booked from lots as the
rest. Water of the dilution counts for the diluted sake only.

Until schema 9 there was a price list (global, a copy per batch); its
entries became inventory items (brewing.py _m9, list_items).
"""

from __future__ import annotations

import math

ESTIMATE = ("item", "blend")


def _num(v):
    if v is None or v == "" or isinstance(v, bool):
        return None
    try:
        x = float(v.strip().replace(",", ".") if isinstance(v, str) else v)     # decimal comma
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) and x >= 0 else None


def list_items(d) -> dict:
    """The entries of a stored price list (before schema 9): {currency,
    rice_kg, water_l, items: [{name, price}], fixed: [{name, cost}]}."""
    d = d if isinstance(d, dict) else {}

    def named(rows, key):
        out, seen = [], set()
        for r in rows if isinstance(rows, list) else []:
            name = str(r.get("name") or "").strip()[:60] if isinstance(r, dict) else ""
            if name and name.lower() not in seen and _num(r.get(key)) is not None:
                seen.add(name.lower())
                out.append({"name": name, key: _num(r.get(key))})
        return out
    return {"currency": str(d.get("currency") or "€").strip()[:5] or "€", "rice_kg": _num(d.get("rice_kg")),
            "water_l": _num(d.get("water_l")), "items": named(d.get("items"), "price"),
            "fixed": named(d.get("fixed"), "cost")}


def _per(unit: str) -> float:
    """Amount units per price unit: g → kg, ml → L, anything else as is."""
    return 1000.0 if unit in ("g", "ml") else 1.0


def price_unit(unit: str) -> str:
    return {"g": "kg", "ml": "L"}.get(unit, unit or "unit")


def summary(rice_g: float, water_ml: float, extras: list[dict], dilution_l: float | None = None,
            genshu_l: float | None = None, final_l: float | None = None, water_price: float | None = None,
            inv=None, currency: str = "€") -> dict:
    """Cost lines, total and price per litre.

    rice_g, water_ml, extras [{name, amount, unit, item?}], dilution_l: the
    parts not booked from lots (estimated); water_price: per L of the
    planned water blend. inv: {items: name -> inventory price (price_index),
    used: what the batch booked from lots (inventory_api.used), rice:
    [{amount, item}] rice of the item the plan links (part of rice_g)}.
    """
    from . import inventory as I
    inv = inv or {}
    used = {}
    for u in inv.get("used") or []:
        k = (u["item_id"], u["lot_id"], u["event_kind"] == "dilution")
        if k not in used:
            used[k] = {**u, "qty": 0.0}
        used[k]["qty"] += u["qty"]
    booked = [{"name": f"{u['name']} · lot {u['code']}" if u.get("code") else u["name"], "amount": u["qty"],
               "unit": u["unit"], "price": u["price"], "price_unit": price_unit(u["unit"]), "key": "lot",
               "source": "lot", "item_id": u["item_id"], "lot": u.get("code") or "", "price_from": u["price_from"],
               "consumable": u["event_kind"] == "consume", "dilution": k[2]} for k, u in used.items()]
    lines = []
    rice_items = {}
    for r in inv.get("rice") or []:
        hit = I.lookup(inv.get("items"), "", "g", r.get("item"), r.get("item_id"))
        if hit and not hit.get("convert") and r["amount"] <= rice_g + 1e-6:
            rice_g -= r["amount"]
            ln = rice_items.setdefault(hit["id"], {
                "name": hit["name"], "amount": 0.0, "unit": "g", "price": hit["price"], "price_unit": "kg",
                "key": "rice", "source": "item", "item_id": hit["id"], "lot": hit.get("lot"),
                "price_from": hit["source"]})
            ln["amount"] += r["amount"]
    lines += rice_items.values()
    if rice_g > 1e-6:
        lines.append({"name": "Rice (dry)", "amount": rice_g, "unit": "g", "price": None, "price_unit": "kg",
                      "key": "rice", "source": "none"})
    if water_ml > 1e-6:
        lines.append({"name": "Water (planned blend)" if water_price is not None else "Water", "amount": water_ml,
                      "unit": "ml", "price": water_price, "price_unit": "L", "key": "water",
                      "source": "blend" if water_price is not None else "none"})
    summed, linked, took = {}, {}, {}
    for x in extras:
        if x.get("amount") is None:
            continue
        k = (x["name"], x.get("unit") or "g")
        summed[k] = summed.get(k, 0.0) + x["amount"]
        if x.get("item"):
            linked.setdefault(k, x["item"])
        if x.get("item_id"):
            took[k] = x["item_id"]
    for (name, unit), amount in summed.items():
        hit = I.lookup(inv.get("items"), name, unit, linked.get((name, unit)), took.get((name, unit)))
        ln = {"name": name, "amount": amount, "unit": unit, "price": None, "price_unit": price_unit(unit),
              "key": "item", "source": "none"}
        if hit:
            ln.update(price=hit["price"], source="item", item_id=hit["id"], lot=hit.get("lot"),
                      price_from=hit["source"])
            if hit.get("convert"):                         # g <-> ml by the item's density
                ln.update(amount=I.convert(amount, unit, hit["convert"], hit["density"]), unit=hit["convert"],
                          price_unit=hit["price_unit"])
        lines.append(ln)
    lines = [b for b in booked if not b["dilution"]] + lines          # booked first, then the estimates
    dil_lines = [b for b in booked if b["dilution"]]
    if dilution_l and dilution_l > 1e-9:
        dil_lines.append({"name": "Water (dilution)", "amount": dilution_l * 1000, "unit": "ml", "price": water_price,
                          "price_unit": "L", "key": "water", "source": "blend" if water_price is not None else "none",
                          "dilution": True})
    for ln in lines + dil_lines:
        ln["estimate"] = ln["source"] in ESTIMATE
        ln.setdefault("consumable", False)
        ln.setdefault("dilution", False)
        ln["cost"] = None if ln["price"] is None else ln["amount"] / _per(ln["unit"]) * ln["price"]
    total = sum(ln["cost"] for ln in lines if ln["cost"] is not None)
    for ln in lines:
        ln["share_pct"] = None if ln["cost"] is None or not total else 100 * ln["cost"] / total
    dil_cost = sum(b["cost"] or 0 for b in dil_lines)
    return {
        "currency": currency, "lines": lines, "total": total,
        "missing": [ln["name"] for ln in lines + dil_lines if ln["price"] is None],
        "estimated": sum(ln["cost"] for ln in lines if ln["cost"] is not None and ln["estimate"]),
        "dilution_cost": dil_cost, "dilution_lots": dil_lines,
        "per_l_genshu": total / genshu_l if genshu_l else None,
        "per_l_bottled": (total + dil_cost) / final_l if final_l else None,
    }
