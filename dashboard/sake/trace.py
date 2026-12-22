"""Traceability (pro mode): what went into a batch, gaps, and balances.

  inputs    one row per input of a batch and lot, from its events: rice
            lots (dry input) and their koji-kin, extras of the additions,
            water from the inventory, packaging of the bottlings,
            consumables; each with the inventory lot (lot_id) or the
            external lot number (ref); the part of an amount no lot row
            names is a row without a lot
  gaps      inputs without a lot: what a trace back cannot follow
  balance   the sake of a batch from pressing to bottles (volumes), and of a
            lot: received or made, used, out, discarded, corrected, stock

EU food law asks for one step back and one step forward (Reg. (EC)
178/2002, Art. 18): suppliers of every input, buyers of every product.
The database queries are in trace_api.py.
"""

from __future__ import annotations

from . import finishing as FN
from . import inventory as INV

KINDS = {"rice": "Rice", "koji-kin": "Koji-kin", "addition": "Addition", "water": "Water",
         "dilution": "Dilution water", "packaging": "Packaging", "consumable": "Consumable"}


def _row(kind, e, what, amount, unit, d, lot_key="inv_lot", ref_key="lot_ref", **extra):
    return {"kind": kind, "event_id": e.get("id"), "ts": e["ts"], "what": what, "amount": amount, "unit": unit,
            "lot_id": d.get(lot_key), "ref": d.get(ref_key) or "",
            **({"item_id": d["inv_item"]} if d.get("inv_item") and not d.get(lot_key) else {}), **extra}


def _split(kind, e, what, total, unit, rows, **extra):
    """A row per lot row, and one without a lot for the rest of the amount."""
    out = [_row(kind, e, what, r["qty"], unit, r, **extra) for r in rows]
    rest = INV.without_lot(total, rows)
    if rest or not rows:
        out.append(_row(kind, e, what, rest or total, unit, {}, **extra))
    return out


def inputs(events: list[dict]) -> list[dict]:
    """The inputs of a batch in time order (unit None: the item's unit)."""
    out = []
    for e in sorted(events, key=lambda e: (e["ts"], e.get("id") or 0)):
        d, k = e.get("data") or {}, e.get("kind")
        if k == "rice":
            name = d.get("name") or ("Koji rice" if d.get("kind") == "koji" else "Kakemai")
            if d.get("input_g"):
                out += _split("rice", e, f"{name} (dry)", d["input_g"], "g", INV.entry_lots(d, d["input_g"]))
            if d.get("kind") == "koji" and d.get("kin_g"):
                out += _split("koji-kin", e, f"Koji-kin for {name}", d["kin_g"], "g",
                              INV.entry_lots(d, d["kin_g"], "kin_lots", "kin_lot", "kin_ref"))
        elif k == "addition":
            stage = d.get("stage") or "addition"
            for x in d.get("extras") or []:
                if x.get("amount"):
                    out += _split("addition", e, x.get("name") or "Addition", x["amount"], x.get("unit") or "g",
                                  INV.entry_lots(x, x["amount"]), stage=stage)
            for r in d.get("water_from") or []:
                out.append(_row("water", e, "Water", r.get("ml"), "ml", r, stage=stage))
        elif k == "dilution":
            for r in d.get("water_from") or []:
                out.append(_row("dilution", e, "Water", r.get("ml"), "ml", r))
        elif k == "step" and d.get("step") == "bottling":
            for r in d.get("pack") or []:
                out.append(_row("packaging", e, "Packaging", r.get("qty"), None, r))
        elif k == "consume":
            for r in d.get("rows") or []:
                out.append(_row("consumable", e, "Consumable", r.get("qty"), None, r))
    return out


def gaps(events: list[dict], rows: list[dict]) -> list[dict]:
    """What a trace back cannot follow: inputs without a lot, and rice added
    to the moromi with no rice lot of its kind logged. Tap water (water
    not from the inventory) is no gap."""
    out = [{"event_id": r["event_id"], "ts": r["ts"], "kind": r["kind"],
            "text": f"{r['what']}: no lot" + (f" ({r['stage']})" if r.get("stage") else "")}
           for r in rows if not r["lot_id"] and not r["ref"] and not r.get("item_id")]
    kinds = {(e.get("data") or {}).get("kind") for e in events if e.get("kind") == "rice"}
    for k, label in (("kakemai", "Kakemai"), ("koji", "Koji rice")):
        g = sum((e.get("data") or {}).get(k + "_g") or 0 for e in events if e.get("kind") == "addition")
        if g > 0 and k not in kinds:
            out.append({"event_id": None, "ts": None, "kind": "rice",
                        "text": f"{label}: {g / 1000:.2f} kg added, no rice lot of it logged"})
    return out


def batch_balance(events: list[dict]) -> dict:
    """The sake from pressing to bottles: pressed, kasu, dilution water,
    bottled, left in the tank, and the rest (ori, filtration and other
    losses, or not yet logged)."""
    pressed = sum((e.get("data") or {}).get("volume_l") or 0 for e in events if e.get("kind") == "press")
    kasu = sum((e.get("data") or {}).get("kasu_g") or 0 for e in events if e.get("kind") == "press")
    dil = sum((e.get("data") or {}).get("water_ml") or 0 for e in events if e.get("kind") == "dilution") / 1000
    f = FN.summary(events)
    tank = f["tank_l"]
    total = pressed + dil
    rest = None if not pressed else total - f["bottled_l"] - (tank or 0.0)
    return {"pressed_l": pressed, "kasu_g": kasu, "dilution_l": dil, "total_l": total,
            "bottled_l": f["bottled_l"], "bottles": f["bottles"], "tank_l": tank,
            "rest_l": None if rest is None else round(rest, 6)}


def lot_balance(moves: list[dict]) -> dict:
    """Where a lot went: sums of its movements by kind (used, out, discarded
    as positive amounts) and the stock."""
    s = {k: 0.0 for k in ("receipt", "produce", "use", "out", "correct", "discard")}
    for m in moves:
        s[m["kind"]] = s.get(m["kind"], 0.0) + m["qty"]
    return {"in": round(s["receipt"] + s["produce"], 6), "used": round(-s["use"], 6), "out": round(-s["out"], 6),
            "discarded": round(-s["discard"], 6), "corrected": round(s["correct"], 6),
            "stock": round(sum(s.values()), 6)}


# ---------------------------------------------------------------- reports
def _dt(ts):
    import datetime as dt
    return None if ts is None else dt.datetime.fromtimestamp(ts)


def _lot_text(x: dict) -> str:
    if x.get("lot"):
        return f"{x['lot']['item']} · {x['lot']['code'] or 'no lot code'}"
    return x.get("ref") or ""


def batch_sheets(t: dict) -> list[tuple[str, list[list]]]:
    """The trace of a batch as sheets for sake/xlsx.py."""
    b, bal = t["batch"], t["balance"]
    head = [["Trace of batch", b["name"]], ["Status", b["status"]], ["Started", _dt(b["started"])],
            ["Finished", _dt(b["finished"])], ["Generated", _dt(t["generated"])],
            ["Inputs", len(t["inputs"])], ["Gaps (inputs without a lot)", len(t["gaps"])],
            ["Product lots", len(t["products"])], [],
            ["Sake", "litres"], ["Pressed", bal["pressed_l"]], ["Dilution water", bal["dilution_l"]],
            ["Bottled", bal["bottled_l"]], ["In the tank", bal["tank_l"]],
            ["Rest (losses or not logged)", bal["rest_l"]], ["Sake kasu [kg]", bal["kasu_g"] / 1000]]
    inp = [["Time", "Input", "What", "Amount", "Unit", "Lot (inventory)", "Lot number (external)", "Supplier",
            "Manufacturer", "Received", "Best-before", "Blocked"]]
    for x in t["inputs"]:
        lot = x.get("lot") or {}
        inp.append([_dt(x["ts"]), KINDS.get(x["kind"], x["kind"]), x["what"], x["amount"], x["unit"] or lot.get("unit"),
                    _lot_text(x) if lot else None, x["ref"] or None, lot.get("supplier"), lot.get("manufacturer"),
                    _dt(lot.get("received")), lot.get("best_before"), lot.get("blocked")])
    gaps = [["Time", "Input", "Gap"]] + [[_dt(g["ts"]), KINDS.get(g["kind"], g["kind"]), g["text"]] for g in t["gaps"]]
    prod = [["Product", "Lot", "Made", "Out", "Discarded", "Stock", "Unit", "Blocked"]]
    dl = [["Date", "Buyer", "Product", "Lot", "Quantity", "Unit", "Note", "Contact"]]
    for p in t["products"]:
        pb = p["balance"]
        prod.append([p["item"], p["code"], pb["in"], pb["out"], pb["discarded"], pb["stock"], p["unit"], p["blocked"]])
        for o in p["out"]:
            dl.append([_dt(o["ts"]), o["partner"], p["item"], p["code"], o["qty"], p["unit"], o["note"], o["contact"]])
    return [("Batch", head), ("Inputs", inp), ("Gaps", gaps), ("Products", prod), ("Deliveries", dl)]


def lot_sheets(t: dict) -> list[tuple[str, list[list]]]:
    """The trace of a lot (recall report) as sheets for sake/xlsx.py."""
    lot, bal = t["lot"], t["balance"]
    head = [["Recall report", f"{lot['item']} · {lot['code'] or 'no lot code'}"], ["Generated", _dt(t["generated"])],
            ["Origin", "made by batch " + (lot.get("batch") or "") if lot["origin"] == "production" else "purchase"],
            ["Supplier", lot.get("supplier")], ["Manufacturer", lot.get("manufacturer")],
            ["Received / made", _dt(lot["received"])], ["Best-before", lot.get("best_before")],
            ["Blocked", lot["blocked"]], [], ["Balance", lot["unit"]], ["Received / made", bal["in"]],
            ["Used by batches", bal["used"]], ["Out to buyers", bal["out"]], ["Discarded", bal["discarded"]],
            ["Corrected (counts)", bal["corrected"]], ["Stock", bal["stock"]], [],
            ["Batches", len(t["batches"])], ["Product lots", len(t["products"])], ["Buyers", len(t["buyers"])]]
    bt = [["Batch", "Status", "Started", "Used", "Unit"]] + [
        [b["name"], b["status"], _dt(b["started"]), b["qty"], lot["unit"]] for b in t["batches"]]
    prod = [["Batch", "Product", "Lot", "Made", "Out", "Stock", "Unit", "Blocked"]] + [
        [p["batch"], p["item"], p["code"], p["balance"]["in"], p["balance"]["out"], p["balance"]["stock"], p["unit"],
         p["blocked"]] for p in t["products"]]
    dl = [["Date", "Buyer", "Contact", "Product", "Lot", "Quantity", "Unit", "Note"]]
    for by in t["buyers"]:
        for o in by["deliveries"]:
            dl.append([_dt(o["ts"]), by["name"], by["contact"], o["item"], o["code"], o["qty"], o["unit"], o["note"]])
    back = [["Time", "Input", "What", "Amount", "Unit", "Lot", "Supplier"]] + [
        [_dt(x["ts"]), KINDS.get(x["kind"], x["kind"]), x["what"], x["amount"], x["unit"] or (x.get("lot") or {}).get("unit"),
         _lot_text(x), (x.get("lot") or {}).get("supplier")] for x in t.get("back") or []]
    sheets = [("Lot", head), ("Batches", bt), ("Products", prod), ("Buyers", dl)]
    if t.get("back") is not None:
        sheets.insert(1, ("Inputs of its batch", back))
    return sheets
