"""Inventory API on the brewing blueprint (logic: sake/inventory.py).

Tables in brewing.db (schema 9): partners, inv_items, inv_lots, inv_moves.
Every change is in the audit log; deleting hides a record.

  GET  /api/inventory                  categories, items with lots and stock, warnings,
                                       shopping list, partners, water salts, currency
  GET/PUT /api/inventory/settings      extra fields per category, own categories, warn_days
  POST /api/inventory/items            new item
  GET/PUT/DELETE /api/inventory/items/<id>   an item with its lots and movements
  POST /api/inventory/items/<id>/lots  receipt: a new lot {code, supplier_id, received,
                                       best_before, qty, price | price_total, data, note}
  PUT/DELETE /api/inventory/lots/<id>  change (qty = the quantity received), block,
                                       delete (only while no batch used it)
  POST /api/inventory/lots/<id>/moves  {kind: correct, qty: ±} · {kind: discard, qty}
                                       · {kind: count, counted}: the difference as a correction
                                       · {kind: drink, qty = 1}: bottles of the sake cellar opened
  DELETE /api/inventory/moves/<id>     a correction or discard
  POST /api/inventory/currency         the currency of all prices: convert, clear or keep
  GET  /api/batches/<id>/stock         what the batch's plan takes against the stock
                                       (items by the plan's links, else by name / water source)
  GET/POST /api/partners · GET/PUT/DELETE /api/partners/<id>

price_index(c, at): item prices by name for the costs of a batch (what is
not booked from lots yet) and the salts of the water calculator
(sake/inventory.py price_index); waters() and salt_items() for the water
calculator.

Bookings of a batch (brewing.py calls these when events are saved or
deleted): sync_event books what an event takes from inventory lots as "use"
movements (sake/inventory.py bookings), converted into the item's unit;
used(c, bid) lists them with the lot prices for the costs; lot_label gives
"item · lot" for an export (another dashboard sees an external lot number).
A blocked lot takes no new booking; a lot may go below zero (a warning: count
it).

Sake cellar (category cellar): an item per sake of the Sensory view
(data.sake_id; saved without one, a sake of the item's name is made). The
Sensory view books purchases and bottles drunk through cellar_buy and
cellar_drink and shows cellar() on the sake's page. Cellar items take no part
in the costs or the stock check of a batch.
"""

from __future__ import annotations

import json
import time

from flask import jsonify, request

import brewing as BR
from sake import inventory as I
from sake import water as W

bp = BR.bp
LIVE = BR.LIVE
ITEM_COLS = ("id", "uid", "category", "name", "unit", "min_stock", "price", "manufacturer_id", "supplier_id",
             "note", "created", "updated")
LOT_COLS = ("id", "uid", "item_id", "code", "supplier_id", "received", "best_before", "price", "blocked", "origin",
            "batch_id", "event_id", "note", "created", "updated")
MOVE_COLS = ("id", "uid", "lot_id", "ts", "kind", "qty", "batch_id", "event_id", "partner_id", "lab_id", "note", "created")


def _config(c) -> dict:
    row = c.execute("SELECT value FROM meta WHERE key='inventory'").fetchone()
    return I.clean_config(json.loads(row["value"]) if row else None)


def _row(row, cols) -> dict:
    out = {k: row[k] for k in cols}
    if "data" in row.keys():
        out["data"] = json.loads(row["data"] or "{}")
    if "blocked" in out:
        out["blocked"] = bool(out["blocked"])
    return out


def _load(c, item_id=None):
    """Live items (one, or all) with their live lots, each lot with its state;
    moves per lot id."""
    q, args = f"SELECT * FROM inv_items WHERE {LIVE}", ()
    if item_id is not None:
        q, args = q + " AND id=?", (item_id,)
    items = [_row(r, ITEM_COLS) for r in c.execute(q + " ORDER BY category, name COLLATE NOCASE", args)]
    ids = {it["id"] for it in items}
    lots = [_row(r, LOT_COLS) for r in c.execute(f"SELECT * FROM inv_lots WHERE {LIVE} ORDER BY received, id")
            if r["item_id"] in ids]
    lot_ids = {l["id"] for l in lots}
    moves = {}
    for r in c.execute(f"SELECT * FROM inv_moves WHERE {LIVE} ORDER BY ts, id"):
        if r["lot_id"] in lot_ids:
            moves.setdefault(r["lot_id"], []).append(_row(r, MOVE_COLS))
    cfg, today = _config(c), time.strftime("%Y-%m-%d")
    by_item = {}
    for l in lots:
        l.update(I.lot_state(l, moves.get(l["id"], []), today, cfg["warn_days"]))
        by_item.setdefault(l["item_id"], []).append(l)
    for it in items:
        it["lots"] = by_item.get(it["id"], [])
        it["state"] = I.item_state(it, it["lots"])
    return items, moves, cfg


def planned_need(c, items) -> dict:
    """item id -> what the planned batches together take (in the item's unit)."""
    tot = {}
    items = [it for it in items if it["category"] != I.CELLAR]
    for r in c.execute(f"SELECT * FROM batches WHERE status='planned' AND {LIVE}"):
        b = BR._batch(r)
        for x in I.check(I.needs(b["plan"], b["amounts"]), items):
            if x["item"] and x["need"]:
                tot[x["item"]["id"]] = tot.get(x["item"]["id"], 0.0) + x["need"]
    return tot


def price_index(c, at) -> dict:
    """name (lower case) -> price of the item for a batch started at `at`; a
    chemicals item linked to a salt of the water calculator also answers to
    the salt's addition name (e.g. "Epsom salt MgSO4·7H2O")."""
    items = [_row(r, ITEM_COLS) for r in c.execute(f"SELECT * FROM inv_items WHERE category<>? AND {LIVE} ORDER BY id",
                                                   (I.CELLAR,))]
    by_item = {}
    for r in c.execute(f"SELECT * FROM inv_lots WHERE {LIVE} ORDER BY received, id"):
        by_item.setdefault(r["item_id"], []).append(_row(r, LOT_COLS))
    for it in items:
        it["lots"] = by_item.get(it["id"], [])
    index = I.price_index(items, at)
    for it in items:
        k = (it.get("data") or {}).get("water_salt")
        if k in W.SALTS and f"@{it['id']}" in index:
            index.setdefault(W.SALTS[k].addition.lower(), index[f"@{it['id']}"])
    return index


class BookingError(Exception):
    def __init__(self, msg, code=400):
        super().__init__(msg)
        self.code = code


def _lot_item(c, lid):
    return c.execute(f"SELECT l.id, l.code, l.blocked, l.price, i.id AS item_id, i.name, i.unit, i.data, i.price AS "
                     f"item_price FROM inv_lots l JOIN inv_items i ON i.id=l.item_id WHERE l.id=? "
                     f"AND l.deleted IS NULL AND i.deleted IS NULL", (lid,)).fetchone()


def sync_event(c, bid: int, eid: int, ts: float, kind: str, data: dict | None) -> list[dict]:
    """Book what the event takes from inventory lots and the lots it makes
    (data None: deleted, its bookings go). Unchanged bookings stay; returns
    lots now below zero."""
    for r in (data or {}).get("water_from") or [] if kind in ("addition", "dilution") else []:
        if r.get("inv_item") and not r.get("inv_lot") and not c.execute(
                f"SELECT 1 FROM inv_items WHERE id=? AND category='water' AND {LIVE}", (r["inv_item"],)).fetchone():
            raise BookingError("water: no such item", 404)
    want = {}
    for b in I.bookings(kind, data) if data is not None else []:
        row = _lot_item(c, b["lot_id"])
        if not row:
            raise BookingError(f"{b['what'] or 'inventory'}: no such lot", 404)
        dens = I.num(json.loads(row["data"] or "{}").get("density"), 0)
        q = b["amount"] if b["unit"] is None else I.convert(b["amount"], b["unit"], row["unit"], dens)
        if q is None:
            raise BookingError(f"{row['name']} is kept in {row['unit']}, the amount is in {b['unit']}: give the item "
                               f"a density (g/ml) to convert")
        want[row["id"]] = want.get(row["id"], 0.0) + q
    have = {r["lot_id"]: r for r in c.execute(
        f"SELECT * FROM inv_moves WHERE event_id=? AND kind='use' AND {LIVE}", (eid,))}
    for lid, r in have.items():
        if lid not in want or abs(-r["qty"] - want[lid]) > 1e-9 or r["ts"] != ts:
            BR._delete(c, "inv_moves", r["id"])
    for lid, q in want.items():
        r = have.get(lid)
        if r and abs(-r["qty"] - q) <= 1e-9 and r["ts"] == ts:
            continue
        row = _lot_item(c, lid)
        if row["blocked"] and not (r and abs(-r["qty"] - q) <= 1e-9):
            raise BookingError(f"{row['name']}, lot {row['code'] or '–'} is blocked", 409)
        BR._insert(c, "inv_moves", lot_id=lid, ts=ts, kind="use", qty=-round(q, 6), batch_id=bid, event_id=eid)
    _sync_made(c, bid, eid, ts, kind, data)               # after the packaging: it is part of the costs
    low = []
    for lid in want:
        stock = c.execute(f"SELECT COALESCE(SUM(qty), 0) FROM inv_moves WHERE lot_id=? AND {LIVE}", (lid,)).fetchone()[0]
        if stock < -1e-9:
            row = _lot_item(c, lid)
            low.append({"item_id": row["item_id"], "name": row["name"], "lot": row["code"], "stock": round(stock, 6),
                        "unit": row["unit"]})
    return low


def _drop_made(c, lot):
    """A lot a batch made goes with its event, unless it moved on since."""
    n = c.execute(f"SELECT COUNT(*) FROM inv_moves WHERE lot_id=? AND kind!='produce' AND {LIVE}", (lot["id"],)).fetchone()[0]
    if n:
        it = c.execute("SELECT name FROM inv_items WHERE id=?", (lot["item_id"],)).fetchone()
        raise BookingError(f"{it['name']}, lot {lot['code'] or '–'}: {n} movement{'s' if n > 1 else ''} since it was "
                           f"made (deliveries, counts); delete {'them' if n > 1 else 'it'} in the inventory first", 409)
    for (mid,) in c.execute(f"SELECT id FROM inv_moves WHERE lot_id=? AND {LIVE}", (lot["id"],)).fetchall():
        BR._delete(c, "inv_moves", mid)
    BR._delete(c, "inv_lots", lot["id"])


def _unit_cost(c, bid) -> float | None:
    """The batch's costs per litre of bottled sake (at the bottling ABV)."""
    row = BR._get_batch(c, bid)
    batch = BR._batch(row)
    try:
        p = BR.B.production(batch, BR._events(c, bid), BR._currency(c), inv=BR._inv(c, batch))
    except Exception:                                    # a cost is a nicety: the bottling is still booked
        return None
    return p["costs"].get("per_l_bottled")


def _new_product(c, spec) -> int:
    """The product item of the default name (found, else made)."""
    row = c.execute(f"SELECT id FROM inv_items WHERE category='product' AND name=? AND {LIVE}", (spec["name"],)).fetchone()
    if row:
        return row["id"]
    return BR._insert(c, "inv_items", category="product", name=spec["name"], unit=spec["unit"],
                      data=json.dumps(spec["data"]))


def _sync_made(c, bid, eid, ts, kind, data):
    """The lots an event makes (bottled sake, sake kasu): one per item, origin
    'production'; "new" items are made and named in the event data."""
    made = I.products(kind, data) if data is not None else []
    if any(p["item"] == "new" for p in made):
        for p in made:
            if p["item"] == "new":
                p["item"] = _new_product(c, p["new"])
                if p["key"] == "kasu_item":
                    data["kasu_item"] = p["item"]
                else:
                    data["bottles"][int(p["key"].split(".")[1])]["inv_item"] = p["item"]
        BR._update(c, "batch_events", eid, data=json.dumps(data))
    want = {}
    for p in made:
        it = _get_item(c, p["item"])
        if not it:
            raise BookingError("the product item no longer exists", 404)
        q = I.made_qty(p, it["unit"])
        if q is None:
            raise BookingError(f"{it['name']} is kept in {it['unit']}: bottles go into pieces, ml or L; kasu into g or kg")
        w = want.setdefault(it["id"], {"qty": 0.0, "item": it, "ml": 0.0, "pcs": 0})
        w["qty"] += q
        w["ml"] += p["amount"] if p["unit"] == "ml" else 0
        w["pcs"] += p.get("count") or 0
    have = {r["item_id"]: r for r in c.execute(
        f"SELECT * FROM inv_lots WHERE event_id=? AND origin='production' AND {LIVE}", (eid,))}
    for iid, lot in have.items():
        if iid not in want:
            _drop_made(c, lot)
    if not want:
        return
    bname = BR._get_batch(c, bid)["name"]
    code = I.text((data or {}).get("lot"), 60) or bname
    cost = None
    for iid, w in want.items():
        lot = have.get(iid)
        if lot:
            BR._update(c, "inv_lots", lot["id"], code=code, received=ts)
            mv = c.execute(f"SELECT * FROM inv_moves WHERE lot_id=? AND kind='produce' AND {LIVE}", (lot["id"],)).fetchone()
            if mv and (abs(mv["qty"] - w["qty"]) > 1e-9 or mv["ts"] != ts):
                BR._update(c, "inv_moves", mv["id"], qty=round(w["qty"], 6), ts=ts)
            elif not mv:
                BR._insert(c, "inv_moves", lot_id=lot["id"], ts=ts, kind="produce", qty=round(w["qty"], 6),
                           batch_id=bid, event_id=eid)
            continue
        price = None                                   # bottled sake: the batch's costs per bottle (per L)
        if w["ml"] and w["item"]["unit"] in ("pcs", "ml", "L"):
            cost = _unit_cost(c, bid) if cost is None else cost
            if cost is not None:
                price = cost * w["ml"] / 1000 / w["pcs"] if w["item"]["unit"] == "pcs" else cost
        lid = BR._insert(c, "inv_lots", item_id=iid, code=code, received=ts, origin="production", batch_id=bid,
                         event_id=eid, price=None if price is None else round(price, 4))
        BR._insert(c, "inv_moves", lot_id=lid, ts=ts, kind="produce", qty=round(w["qty"], 6), batch_id=bid, event_id=eid)


def drop_batch(c, bid: int):
    """A batch deleted: its bookings go (the stock comes back), the lots it
    made too unless they moved on (BookingError)."""
    for lot in c.execute(f"SELECT * FROM inv_lots WHERE batch_id=? AND origin='production' AND {LIVE}", (bid,)).fetchall():
        _drop_made(c, lot)
    for r in c.execute(f"SELECT id FROM inv_moves WHERE batch_id=? AND kind='use' AND {LIVE}", (bid,)).fetchall():
        BR._delete(c, "inv_moves", r["id"])


def used(c, bid: int) -> list[dict]:
    """What a batch booked from inventory lots, in the items' units, with the
    lot price (else the item's default price) per price unit."""
    out = []
    for r in c.execute(f"SELECT m.lot_id, m.qty, m.event_id, e.kind AS event_kind, l.code, l.price, i.id AS item_id, "
                       f"i.name, i.unit, i.price AS item_price FROM inv_moves m JOIN inv_lots l ON l.id=m.lot_id "
                       f"JOIN inv_items i ON i.id=l.item_id LEFT JOIN batch_events e ON e.id=m.event_id "
                       f"WHERE m.batch_id=? AND m.kind='use' AND m.deleted IS NULL ORDER BY m.ts, m.id", (bid,)):
        price, src = (r["price"], "lot") if r["price"] is not None else (r["item_price"], "item")
        out.append({"lot_id": r["lot_id"], "code": r["code"] or "", "item_id": r["item_id"], "name": r["name"],
                    "unit": r["unit"], "qty": -r["qty"], "price": price, "price_from": src,
                    "event_id": r["event_id"], "event_kind": r["event_kind"] or ""})
    return out


def lot_label(c, lid) -> str | None:
    row = c.execute("SELECT l.code, i.name FROM inv_lots l JOIN inv_items i ON i.id=l.item_id WHERE l.id=?",
                    (lid,)).fetchone()
    return f"{row['name']} · {row['code'] or 'no lot code'}"[:60] if row else None


def _partners(c) -> list[dict]:
    out = []
    for r in c.execute(f"SELECT * FROM partners WHERE {LIVE} ORDER BY name COLLATE NOCASE"):
        d = json.loads(r["data"] or "{}")
        out.append({"id": r["id"], "uid": r["uid"], "name": r["name"], "roles": d.get("roles", []),
                    "contact": d.get("contact", {}), "note": d.get("note", ""), "updated": r["updated"]})
    return out


def _partner_ok(c, pid) -> bool:
    return pid is None or bool(c.execute(f"SELECT 1 FROM partners WHERE id=? AND {LIVE}", (pid,)).fetchone())


def _cats(c) -> dict:
    return {x["key"]: x for x in I.categories(_config(c))}


def _get_item(c, iid):
    return c.execute(f"SELECT * FROM inv_items WHERE id=? AND {LIVE}", (iid,)).fetchone()


def _get_lot(c, lid):
    return c.execute(f"SELECT l.* FROM inv_lots l JOIN inv_items i ON i.id=l.item_id "
                     f"WHERE l.id=? AND l.deleted IS NULL AND i.deleted IS NULL", (lid,)).fetchone()


# ---------------------------------------------------------------- water calculator
def waters(c) -> list[dict]:
    """The water items (category water) as sources of the water calculator
    (sake/water.py): analysis, price per L (the last lot price, else the
    default price), stock."""
    items, _, _ = _load(c)
    out = []
    for it in items:
        if it["category"] == "water":
            p = I.price_at(it, it["lots"], None)
            s = W.source_from_item(it, p["price"] if p else None, I.price_unit(it["unit"]))
            out.append({**s, "stock": it["state"]["stock"], "unit": it["unit"], "updated": it["updated"]})
    return sorted(out, key=lambda s: s["name"].lower())


def salt_items(c) -> dict:
    """salt key -> the chemicals item linked to it ("Salt of the water
    calculator"), kept in g or kg: {id, name, price per kg (the last lot
    price, else the default price), stock, unit}."""
    out = {}
    for it in _load(c)[0]:
        k = (it.get("data") or {}).get("water_salt")
        if k in W.SALTS and I.price_unit(it["unit"]) == "kg" and k not in out:
            p = I.price_at(it, it["lots"], None)
            out[k] = {"id": it["id"], "uid": it["uid"], "name": it["name"], "price": p["price"] if p else None,
                      "stock": it["state"]["stock"], "unit": it["unit"]}
    return out


# ---------------------------------------------------------------- currency
CURRENCIES = ("€", "$", "£", "CHF", "¥")


@bp.route("/api/inventory/currency", methods=["POST"])
def inv_currency():
    """{currency, mode: convert | clear | keep, factor (convert: new per old)}:
    the currency of all prices: the inventory (default and lot prices) and
    the waters of the plans; converted (times factor), cleared (no price) or
    kept as they are."""
    b = BR._body()
    cur = str(b.get("currency") or "").strip()[:5]
    mode = b.get("mode")
    if not cur:
        return BR._err("choose a currency")
    if mode not in ("convert", "clear", "keep"):
        return BR._err("mode: convert, clear or keep")
    f = I.num(b.get("factor"))
    if mode == "convert" and not (f and f > 0):
        return BR._err("enter the factor: how much of the new currency one unit of the old one is")
    conv = {"convert": lambda v: None if v is None else round(v * f, 6), "clear": lambda v: None,
            "keep": lambda v: v}[mode]
    factor = {"convert": f, "clear": None, "keep": 1.0}[mode]
    n = {"items": 0, "lots": 0, "plans": 0}
    with BR._conn() as c:
        if mode != "keep":
            for t, k in (("inv_items", "items"), ("inv_lots", "lots")):
                for r in c.execute(f"SELECT id, price FROM {t} WHERE price IS NOT NULL AND {LIVE}").fetchall():
                    BR._update(c, t, r["id"], price=conv(r["price"]))
                    n[k] += 1
        BR._meta_set(c, "currency", cur)
        if mode != "keep":
            for t in ("templates", "batches"):
                for r in c.execute(f"SELECT id, plan FROM {t} WHERE {LIVE}").fetchall():
                    plan = json.loads(r["plan"] or "{}")
                    w = plan.get("water") if isinstance(plan, dict) else None
                    if isinstance(w, dict) and isinstance(w.get("sources"), list):
                        w["sources"] = [{**s, "price_l": conv(s.get("price_l"))} if isinstance(s, dict) else s
                                        for s in w["sources"]]
                        w["price_l"] = conv(w.get("price_l"))
                        BR._update(c, t, r["id"], plan=json.dumps(plan))
                        n["plans"] += 1
    return jsonify({"currency": cur, "mode": mode, "factor": factor, "changed": n})


# ---------------------------------------------------------------- overview
@bp.route("/api/inventory")
def inventory():
    with BR._conn() as c:
        items, _, cfg = _load(c)
        partners, currency, sakes = _partners(c), BR._currency(c), _sakes(c)
        planned = planned_need(c, items) if cfg["plan_need"] else {}
    return jsonify(BR.B._finite({
        "categories": I.categories(cfg), "units": I.UNITS, "warn_days": cfg["warn_days"],
        "currency": currency, "items": items, "warnings": I.warnings(items),
        "shopping": I.shopping(items, planned), "plan_need": cfg["plan_need"], "partners": partners,
        "roles": I.ROLES, "contact_fields": I.CONTACT, "sakes": sakes,
        "water_salts": [{"key": k, "name": s.addition, "formula": s.formula} for k, s in W.SALTS.items()]}))


@bp.route("/api/batches/<int:bid>/stock")
def batch_stock(bid):
    with BR._conn() as c:
        row = BR._get_batch(c, bid)
        if not row:
            return BR._err("no such batch", 404)
        b = BR._batch(row)
        items, _, _ = _load(c)
        items = [it for it in items if it["category"] != I.CELLAR]
    return jsonify(BR.B._finite({"status": b["status"], "rows": I.check(I.needs(b["plan"], b["amounts"]), items)}))


@bp.route("/api/inventory/settings", methods=["GET", "PUT"])
def inv_settings():
    with BR._conn() as c:
        if request.method == "PUT":
            stale = BR._stale(BR._meta_row(c, "inventory"))
            if stale:
                return stale
            new = I.clean_config(BR._body())
            gone = {x["key"] for x in _config(c)["own"]} - {x["key"] for x in new["own"]}
            for k in gone:
                n = c.execute(f"SELECT COUNT(*) FROM inv_items WHERE category=? AND {LIVE}", (k,)).fetchone()[0]
                if n:
                    return BR._err(f"a category with {n} item{'s' if n > 1 else ''} cannot be removed", 409)
            BR._meta_set(c, "inventory", json.dumps(new))
        cfg = _config(c)
        row = BR._meta_row(c, "inventory")
        return jsonify({**cfg, "categories": I.categories(cfg), "updated": row["updated"] if row else 0})


# ---------------------------------------------------------------- items
def _item_in(c, body, old=None):
    """Validated item columns, or an error response."""
    cats = _cats(c)
    d = {**(old or {}), **(body if isinstance(body, dict) else {})}
    if old and "data" in body and isinstance(body["data"], dict):        # keep fields of other levels / categories
        d["data"] = {**(old.get("data") or {}), **body["data"]}
    if not isinstance(d.get("category"), str) or d["category"] not in cats:
        return None, BR._err("unknown category")
    x = I.clean_item(d, cats)
    if not x["name"]:
        return None, BR._err("give the item a name")
    for k in ("manufacturer_id", "supplier_id"):
        if not _partner_ok(c, x[k]):
            return None, BR._err("no such partner", 404)
    dup = c.execute(f"SELECT id FROM inv_items WHERE category=? AND name=? AND {LIVE}", (x["category"], x["name"])).fetchone()
    if dup and (not old or dup["id"] != old["id"]):
        return None, BR._err(f"an item {x['name']!r} exists already in this category", 409)
    if x["category"] == I.CELLAR:
        sid = x["data"].get("sake_id")
        if sid and not _sake_row(c, sid):
            return None, BR._err("no such sake", 404)
        other = sid and _cellar_item(c, sid)
        if other and (not old or other["id"] != old["id"]):
            return None, BR._err(f"this sake is in the cellar already: {other['name']!r}", 409)
        if not sid:                                     # a sake of the item's name for the Sensory view
            x["data"]["sake_id"] = BR._insert(c, "sakes", name=x["name"], data="{}", note="")
    else:
        x["data"].pop("sake_id", None)
    x["data"] = json.dumps(x["data"])
    return x, None


def _item_out(c, iid):
    items, moves, _ = _load(c, iid)
    if not items:
        return None
    it = items[0]
    names = {r["id"]: r["name"] for r in c.execute("SELECT id, name FROM batches")}
    pnames = {r["id"]: r["name"] for r in c.execute("SELECT id, name FROM partners")}
    labs = {r["id"]: r["kind"] for r in c.execute("SELECT id, kind FROM lab_records")}
    for l in it["lots"]:
        l["batch"] = names.get(l["batch_id"])
    sid = (it.get("data") or {}).get("sake_id")
    if it["category"] == I.CELLAR and sid:
        sk = _sake_row(c, sid)
        it["sake"] = {"id": sid, "name": sk["name"] if sk else None}
    it["moves"] = sorted(({**m, "lot": l["code"], "batch": names.get(m["batch_id"]), "partner": pnames.get(m["partner_id"]),
                           "lab": labs.get(m["lab_id"])}
                          for l in it["lots"] for m in moves.get(l["id"], [])),
                         key=lambda m: (m["ts"], m["id"]), reverse=True)
    return it


@bp.route("/api/inventory/items", methods=["POST"])
def inv_item_new():
    with BR._conn() as c:
        x, err = _item_in(c, BR._body())
        if err:
            return err
        iid = BR._insert(c, "inv_items", **x)
        return jsonify(BR.B._finite(_item_out(c, iid)))


@bp.route("/api/inventory/items/<int:iid>", methods=["GET", "PUT", "DELETE"])
def inv_item(iid):
    with BR._conn() as c:
        row = _get_item(c, iid)
        if not row:
            return BR._err("no such item", 404)
        if request.method == "DELETE":
            if c.execute(f"SELECT 1 FROM inv_moves m JOIN inv_lots l ON l.id=m.lot_id WHERE l.item_id=? AND "
                         f"m.kind IN ('use', 'produce', 'out') AND m.deleted IS NULL AND l.deleted IS NULL",
                         (iid,)).fetchone():
                return BR._err("batches used or made this item, or it went out: it stays for the costs and the trace", 409)
            BR._delete(c, "inv_items", iid)
            return jsonify({"ok": True})
        if request.method == "PUT":
            stale = BR._stale(row)
            if stale:
                return stale
            old = _row(row, ITEM_COLS)
            x, err = _item_in(c, BR._body(), old)
            if err:
                return err
            BR._update(c, "inv_items", iid, **x)
        return jsonify(BR.B._finite(_item_out(c, iid)))


# ---------------------------------------------------------------- lots
def _receipt(c, lid):
    return c.execute(f"SELECT * FROM inv_moves WHERE lot_id=? AND kind='receipt' AND {LIVE} ORDER BY id LIMIT 1",
                     (lid,)).fetchone()


@bp.route("/api/inventory/items/<int:iid>/lots", methods=["POST"])
def inv_lot_new(iid):
    b = BR._body()
    with BR._conn() as c:
        row = _get_item(c, iid)
        if not row:
            return BR._err("no such item", 404)
        cat = _cats(c).get(row["category"])
        if not cat:
            return BR._err("the item's category no longer exists", 409)
        x = I.clean_lot(b, cat, time.time())
        qty = I.num(b.get("qty"))
        if not qty or qty <= 0:
            return BR._err("enter the quantity received")
        total = I.num(b.get("price_total"), 0)
        if x["price"] is None and total is not None:
            x["price"] = total / qty * I.per(row["unit"])
        if not _partner_ok(c, x["supplier_id"]):
            return BR._err("no such partner", 404)
        x["data"] = json.dumps(x["data"])
        lid = BR._insert(c, "inv_lots", item_id=iid, origin="purchase", **x)
        BR._insert(c, "inv_moves", lot_id=lid, ts=x["received"], kind="receipt", qty=qty)
        return jsonify(BR.B._finite(_item_out(c, iid)))


@bp.route("/api/inventory/lots/<int:lid>", methods=["PUT", "DELETE"])
def inv_lot(lid):
    b = BR._body()
    with BR._conn() as c:
        row = _get_lot(c, lid)
        if not row:
            return BR._err("no such lot", 404)
        iid = row["item_id"]
        if request.method == "DELETE":
            if row["origin"] == "production":
                return BR._err("a batch made this lot: change or delete the batch's bottling or pressing", 409)
            used = c.execute(f"SELECT COUNT(*) FROM inv_moves WHERE lot_id=? AND kind NOT IN "
                             f"('receipt', 'correct', 'discard') AND {LIVE}", (lid,)).fetchone()[0]
            if used:
                return BR._err("batches used this lot: block it instead of deleting it", 409)
            for (mid,) in c.execute(f"SELECT id FROM inv_moves WHERE lot_id=? AND {LIVE}", (lid,)).fetchall():
                BR._delete(c, "inv_moves", mid)
            BR._delete(c, "inv_lots", lid)
            return jsonify(BR.B._finite(_item_out(c, iid)))
        stale = BR._stale(row)
        if stale:
            return stale
        cat = _cats(c).get(_get_item(c, iid)["category"])
        old = _row(row, LOT_COLS)
        d = {**old, **b}
        if isinstance(b.get("data"), dict):
            d["data"] = {**old["data"], **b["data"]}
        x = I.clean_lot(d, cat or {"fields": [], "perishable": True}, old["received"])
        if not _partner_ok(c, x["supplier_id"]):
            return BR._err("no such partner", 404)
        rc = _receipt(c, lid)
        if "qty" in b and rc:
            qty = I.num(b.get("qty"))
            if not qty or qty <= 0:
                return BR._err("enter the quantity received")
            if qty != rc["qty"] or x["received"] != rc["ts"]:
                BR._update(c, "inv_moves", rc["id"], qty=qty, ts=x["received"])
        elif rc and x["received"] != rc["ts"]:
            BR._update(c, "inv_moves", rc["id"], ts=x["received"])
        x["data"] = json.dumps(x["data"])
        BR._update(c, "inv_lots", lid, **x)
        return jsonify(BR.B._finite(_item_out(c, iid)))


@bp.route("/api/inventory/lots/<int:lid>/moves", methods=["POST"])
def inv_move_new(lid):
    b = BR._body()
    with BR._conn() as c:
        row = _get_lot(c, lid)
        if not row:
            return BR._err("no such lot", 404)
        kind, ts, note = b.get("kind"), BR._ts(b.get("ts"), time.time()), I.text(b.get("note"), 2000)
        if kind == "count":
            counted = I.num(b.get("counted"))
            if counted is None or counted < 0:
                return BR._err("enter the quantity counted")
            stock = c.execute(f"SELECT COALESCE(SUM(qty), 0) FROM inv_moves WHERE lot_id=? AND {LIVE}", (lid,)).fetchone()[0]
            qty, kind = round(counted - stock, 6), "correct"
            if abs(qty) < 1e-9:
                return BR._err("the stock matches the count already")
            note = note or f"count: {I.num(counted):g}"
        elif kind in I.MANUAL_MOVES:
            qty = I.num(b.get("qty"))
            if kind == "drink" and qty is None:
                qty = 1
            if not qty:
                return BR._err("enter a quantity")
            if kind in ("discard", "out", "drink"):
                qty = -abs(qty)
        else:
            return BR._err("kind: out, correct, discard, drink or count")
        partner = I.ref(b.get("partner_id")) if kind == "out" else None
        if not _partner_ok(c, partner):
            return BR._err("no such partner", 404)
        BR._insert(c, "inv_moves", lot_id=lid, ts=ts, kind=kind, qty=qty, note=note, partner_id=partner)
        return jsonify(BR.B._finite(_item_out(c, row["item_id"])))


@bp.route("/api/inventory/moves/<int:mid>", methods=["DELETE"])
def inv_move(mid):
    with BR._conn() as c:
        row = c.execute(f"SELECT * FROM inv_moves WHERE id=? AND {LIVE}", (mid,)).fetchone()
        lot = row and _get_lot(c, row["lot_id"])
        if not lot:
            return BR._err("no such movement", 404)
        if row["kind"] not in I.MANUAL_MOVES:
            return BR._err("only deliveries, corrections and discards can be deleted here", 409)
        BR._delete(c, "inv_moves", mid)
        return jsonify(BR.B._finite(_item_out(c, lot["item_id"])))


# ---------------------------------------------------------------- sake cellar
def _sakes(c) -> list[dict]:
    return [{"id": r["id"], "name": r["name"]}
            for r in c.execute(f"SELECT id, name FROM sakes WHERE {LIVE} ORDER BY name COLLATE NOCASE")]


def _sake_row(c, sid):
    return c.execute(f"SELECT * FROM sakes WHERE id=? AND {LIVE}", (sid,)).fetchone()


def _cellar_item(c, sid):
    """The live cellar item of a sake, or None."""
    return c.execute(f"SELECT * FROM inv_items WHERE category=? AND json_extract(data, '$.sake_id')=? AND {LIVE} "
                     f"ORDER BY id LIMIT 1", (I.CELLAR, sid)).fetchone()


def cellar(c, sid) -> dict | None:
    """A sake's bottles: stock, the purchases (lots) and the bottles drunk; None
    if it never was in the cellar."""
    row = _cellar_item(c, sid)
    if not row:
        return None
    items, moves, _ = _load(c, row["id"])
    it = items[0]
    pn = {p["id"]: p["name"] for p in _partners(c)}
    lots = [{"id": l["id"], "code": l["code"], "received": l["received"], "shop": pn.get(l["supplier_id"]),
             "price": l["price"], "bottles": l["received_qty"], "left": l["stock"], "drink_by": l["best_before"],
             "status": l["status"], "note": l["note"]} for l in it["lots"]]
    drunk = sorted(({"id": m["id"], "ts": m["ts"], "bottles": -m["qty"], "lot_id": l["id"], "note": m["note"]}
                    for l in it["lots"] for m in moves.get(l["id"], []) if m["kind"] == "drink"),
                   key=lambda m: (m["ts"], m["id"]), reverse=True)
    st = it["state"]
    spent = sum((l["price"] or 0) * l["bottles"] for l in lots)
    return {"item_id": it["id"], "name": it["name"], "stock": st["stock"], "value": st["value"],
            "drink_by": st["next_best_before"], "flags": st["flags"], "lots": lots[::-1], "drunk": drunk,
            "bought": sum(l["bottles"] for l in lots), "spent": round(spent, 2),
            "priced": all(l["price"] is not None for l in lots)}


def cellar_stock(c) -> dict:
    """sake id -> bottles in the cellar, for every sake with a cellar item."""
    out = {}
    for r in c.execute(f"SELECT i.data AS data, COALESCE(SUM(CASE WHEN l.blocked=0 THEN m.qty END), 0) AS stock "
                       f"FROM inv_items i LEFT JOIN inv_lots l ON l.item_id=i.id AND l.deleted IS NULL "
                       f"LEFT JOIN inv_moves m ON m.lot_id=l.id AND m.deleted IS NULL "
                       f"WHERE i.category=? AND i.deleted IS NULL GROUP BY i.id", (I.CELLAR,)):
        sid = json.loads(r["data"] or "{}").get("sake_id")
        if sid:
            out[sid] = round(r["stock"], 6)
    return out


def _shop(c, name: str):
    """The partner of a shop's name (any case); a new supplier if there is none."""
    name = I.text(name, 80)
    if not name:
        return None
    row = c.execute(f"SELECT id FROM partners WHERE name=? COLLATE NOCASE AND {LIVE}", (name,)).fetchone()
    if row:
        return row["id"]
    return BR._insert(c, "partners", name=name, data=json.dumps({"roles": ["supplier"], "contact": {}, "note": ""}))


def cellar_buy(c, sid: int, body: dict) -> int:
    """Bottles of a sake bought: {received, shop | supplier_id, price (per
    bottle) | price_total, qty, best_before (drink by), code, note}. The sake's
    cellar item is made if there is none. The new lot's id."""
    sk = _sake_row(c, sid)
    if not sk:
        raise BookingError("no such sake", 404)
    qty = I.num(body.get("qty"))
    if not qty or qty <= 0:
        raise BookingError("enter the number of bottles")
    row = _cellar_item(c, sid)
    if row:
        iid = row["id"]
    else:
        name, n = I.text(sk["name"], 80), 1
        while c.execute(f"SELECT 1 FROM inv_items WHERE category=? AND name=? AND {LIVE}", (I.CELLAR, name)).fetchone():
            n += 1
            name = f"{I.text(sk['name'], 74)} ({n})"
        iid = BR._insert(c, "inv_items", category=I.CELLAR, name=name, unit="pcs",
                         data=json.dumps({"sake_id": sid}), note="")
    x = I.clean_lot(body, _cats(c)[I.CELLAR], time.time())
    sup = I.ref(body.get("supplier_id"))
    if sup and not _partner_ok(c, sup):
        raise BookingError("no such partner", 404)
    x["supplier_id"] = sup or _shop(c, body.get("shop"))
    total = I.num(body.get("price_total"), 0)
    if x["price"] is None and total is not None:
        x["price"] = total / qty
    x["data"] = json.dumps(x["data"])
    lid = BR._insert(c, "inv_lots", item_id=iid, origin="purchase", **x)
    BR._insert(c, "inv_moves", lot_id=lid, ts=x["received"], kind="receipt", qty=qty)
    return lid


def cellar_drink(c, sid: int, body: dict) -> int:
    """Bottles of a sake opened {qty = 1, ts, lot_id?}: from the given lot, else
    the one with the earliest drink-by. The movement's id."""
    row = _cellar_item(c, sid)
    if not row:
        raise BookingError("this sake is not in the cellar", 404)
    items, _, _ = _load(c, row["id"])
    lots = items[0]["lots"]
    lid = I.ref(body.get("lot_id"))
    lot = next((l for l in lots if l["id"] == lid), None) if lid else I.drink_lot(lots)
    if lid and not lot:
        raise BookingError("no such lot of this sake", 404)
    if not lot:
        raise BookingError("no bottle of this sake left in the cellar", 409)
    if lot["blocked"]:
        raise BookingError("this lot is blocked", 409)
    qty = I.num(body.get("qty"), 0) or 1
    return BR._insert(c, "inv_moves", lot_id=lot["id"], ts=BR._ts(body.get("ts"), time.time()), kind="drink",
                      qty=-abs(qty), note=I.text(body.get("note"), 2000))


def cellar_rename(c, sid: int, name: str):
    """A sake renamed in the Sensory view: its cellar item follows (unless the name is taken)."""
    row = _cellar_item(c, sid)
    name = I.text(name, 80)
    if row and name and row["name"] != name and not c.execute(
            f"SELECT 1 FROM inv_items WHERE category=? AND name=? AND {LIVE}", (I.CELLAR, name)).fetchone():
        BR._update(c, "inv_items", row["id"], name=name)


# ---------------------------------------------------------------- partners
def _partner_in(c, body, pid=None):
    x = I.clean_partner(body)
    if not x["name"]:
        return None, BR._err("give the partner a name")
    dup = c.execute(f"SELECT id FROM partners WHERE name=? AND {LIVE}", (x["name"],)).fetchone()
    if dup and dup["id"] != pid:
        return None, BR._err(f"a partner {x['name']!r} exists already", 409)
    return {"name": x["name"], "data": json.dumps(x["data"])}, None


def _partner_out(c, pid):
    return next((p for p in _partners(c) if p["id"] == pid), None)


@bp.route("/api/partners", methods=["GET", "POST"])
def partners():
    with BR._conn() as c:
        if request.method == "POST":
            x, err = _partner_in(c, BR._body())
            if err:
                return err
            return jsonify(_partner_out(c, BR._insert(c, "partners", **x)))
        return jsonify(_partners(c))


@bp.route("/api/partners/<int:pid>", methods=["GET", "PUT", "DELETE"])
def partner(pid):
    with BR._conn() as c:
        if not _partner_ok(c, pid):
            return BR._err("no such partner", 404)
        if request.method == "DELETE":
            used = sum(c.execute(q, (pid, pid) if q.count("?") == 2 else (pid,)).fetchone()[0] for q in (
                f"SELECT COUNT(*) FROM inv_items WHERE (manufacturer_id=? OR supplier_id=?) AND {LIVE}",
                f"SELECT COUNT(*) FROM inv_lots WHERE supplier_id=? AND {LIVE}",
                f"SELECT COUNT(*) FROM inv_moves WHERE partner_id=? AND {LIVE}"))
            if used:
                return BR._err(f"items, lots or movements name this partner ({used}): it stays", 409)
            BR._delete(c, "partners", pid)
            return jsonify({"ok": True})
        if request.method == "PUT":
            stale = BR._stale(c.execute("SELECT * FROM partners WHERE id=?", (pid,)).fetchone())
            if stale:
                return stale
            x, err = _partner_in(c, BR._body(), pid)
            if err:
                return err
            BR._update(c, "partners", pid, **x)
        return jsonify({**_partner_out(c, pid), "deliveries": deliveries(c, pid)})


def deliveries(c, pid) -> list[dict]:
    """What went out to a partner: per movement the item, lot and the batch that made it."""
    return [{"id": r["id"], "ts": r["ts"], "qty": -r["qty"], "note": r["note"], "item_id": r["item_id"],
             "item": r["name"], "unit": r["unit"], "lot_id": r["lot_id"], "lot": r["code"], "batch_id": r["batch_id"],
             "batch": r["batch"]} for r in c.execute(
        f"SELECT m.id, m.ts, m.qty, m.note, m.lot_id, l.code, l.batch_id, i.id AS item_id, i.name, i.unit, "
        f"b.name AS batch FROM inv_moves m JOIN inv_lots l ON l.id=m.lot_id JOIN inv_items i ON i.id=l.item_id "
        f"LEFT JOIN batches b ON b.id=l.batch_id WHERE m.partner_id=? AND m.kind='out' AND m.deleted IS NULL "
        f"AND l.deleted IS NULL ORDER BY m.ts DESC, m.id DESC", (pid,))]
