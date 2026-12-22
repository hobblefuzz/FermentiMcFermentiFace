"""Traceability (pro mode): routes on brewing.bp (sake/trace.py has the logic).

  GET  /api/batches/<id>/trace          back: the batch's inputs with their lots, gaps;
                                        forward: its product lots and their buyers; balance
  GET  /api/batches/<id>/trace.xlsx     the same as a report
  GET  /api/inventory/lots/<id>/trace   a lot: its balance, the batches that used it, their
                                        product lots and buyers (a product lot: also the
                                        inputs of its batch)
  GET  /api/inventory/lots/<id>/trace.xlsx   recall report
  POST /api/inventory/lots/<id>/recall  block the lot and every product lot made from it
  GET  /api/trace/search?q=             lots (code, item), external lot numbers in batch
                                        events, batches (name)
  GET  /api/inventory/moves.csv         all movements (?from=YYYY-MM-DD&to=…), for an ERP
  GET  /api/inventory/stock.csv         stock per lot
  CSV: ';' with decimal comma (German Excel); ?point=1: decimal point.
"""

from __future__ import annotations

import csv
import io
import json
import re
import time

from flask import Response, jsonify, request

import brewing as BR
import inventory_api as IA
from sake import inventory as I
from sake import trace as T
from sake import xlsx as XL

bp = BR.bp
LIVE = BR.LIVE
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _contact(data: dict) -> str:
    ct = (data or {}).get("contact") or {}
    place = " ".join(x for x in (ct.get("zip"), ct.get("city")) if x)
    return ", ".join(x for x in (ct.get("person"), ct.get("street"), place, ct.get("country"),
                                 ct.get("email"), ct.get("phone")) if x)


def _partners(c) -> dict:
    return {r["id"]: {"name": r["name"], "contact": _contact(json.loads(r["data"] or "{}"))}
            for r in c.execute("SELECT id, name, data FROM partners")}


def _lots_info(c, ids, partners=None) -> dict:
    """lot id -> {id, item_id, item, unit, category, code, origin, batch_id, batch, supplier, manufacturer,
    received, best_before, blocked}"""
    ids = [i for i in set(ids) if i]
    if not ids:
        return {}
    partners = partners if partners is not None else _partners(c)
    q = ",".join("?" * len(ids))
    out = {}
    for r in c.execute(f"SELECT l.*, i.name AS item, i.unit, i.category, i.manufacturer_id, b.name AS batch "
                       f"FROM inv_lots l JOIN inv_items i ON i.id=l.item_id LEFT JOIN batches b ON b.id=l.batch_id "
                       f"WHERE l.id IN ({q})", ids):
        out[r["id"]] = {"id": r["id"], "item_id": r["item_id"], "item": r["item"], "unit": r["unit"],
                        "category": r["category"], "code": r["code"], "origin": r["origin"], "batch_id": r["batch_id"],
                        "batch": r["batch"], "supplier": (partners.get(r["supplier_id"]) or {}).get("name"),
                        "manufacturer": (partners.get(r["manufacturer_id"]) or {}).get("name"),
                        "received": r["received"], "best_before": r["best_before"], "blocked": bool(r["blocked"]),
                        "deleted": r["deleted"] is not None}
    return out


def _moves(c, lid) -> list[dict]:
    return [dict(r) for r in c.execute(f"SELECT * FROM inv_moves WHERE lot_id=? AND {LIVE} ORDER BY ts, id", (lid,))]


def _outs(moves, partners) -> list[dict]:
    return [{"id": m["id"], "partner_id": m["partner_id"], "partner": (partners.get(m["partner_id"]) or {}).get("name"),
             "contact": (partners.get(m["partner_id"]) or {}).get("contact", ""), "qty": -m["qty"], "ts": m["ts"],
             "note": m["note"]} for m in moves if m["kind"] == "out"]


def _products(c, bid, partners) -> list[dict]:
    """The lots a batch made, each with its balance and deliveries."""
    rows = c.execute(f"SELECT l.id FROM inv_lots l WHERE l.batch_id=? AND l.origin='production' AND l.{LIVE} "
                     f"ORDER BY l.received, l.id", (bid,)).fetchall()
    info = _lots_info(c, [r["id"] for r in rows], partners)
    out = []
    for r in rows:
        x, mv = info[r["id"]], _moves(c, r["id"])
        out.append({"lot_id": x["id"], "item_id": x["item_id"], "item": x["item"], "code": x["code"], "unit": x["unit"],
                    "batch_id": bid, "batch": x["batch"], "blocked": x["blocked"], "balance": T.lot_balance(mv),
                    "out": _outs(mv, partners)})
    return out


def batch_trace(c, bid) -> dict | None:
    row = BR._get_batch(c, bid)
    if not row:
        return None
    b, evs, partners = BR._batch(row, full=False), BR._events(c, bid), _partners(c)
    rows = T.inputs(evs)
    info = _lots_info(c, [r["lot_id"] for r in rows], partners)
    for r in rows:
        r["lot"] = info.get(r["lot_id"])
        if r["kind"] == "consumable" and r["lot"]:          # consumables: named by their item
            r.update(what=r["lot"]["item"], unit=r["lot"]["unit"])
        if r.get("item_id"):                                # tap water: the item, no lot
            it = c.execute("SELECT name FROM inv_items WHERE id=?", (r["item_id"],)).fetchone()
            r["item"] = it["name"] if it else None
    return {"batch": {k: b[k] for k in ("id", "name", "status", "started", "finished")}, "inputs": rows,
            "gaps": T.gaps(evs, rows), "products": _products(c, bid, partners), "balance": T.batch_balance(evs),
            "generated": time.time()}


def lot_trace(c, lid) -> dict | None:
    partners = _partners(c)
    lot = _lots_info(c, [lid], partners).get(lid)
    if not lot or lot["deleted"]:
        return None
    mv = _moves(c, lid)
    used = {}
    for m in mv:
        if m["kind"] == "use" and m["batch_id"]:
            used[m["batch_id"]] = used.get(m["batch_id"], 0.0) - m["qty"]
    batches, products = [], []
    for bid, qty in used.items():
        r = BR._get_batch(c, bid)
        if not r:
            continue
        batches.append({"id": bid, "name": r["name"], "status": r["status"], "started": r["started"], "qty": round(qty, 6)})
        products += _products(c, bid, partners)
    back = None
    if lot["origin"] == "production" and lot["batch_id"]:
        own = next((p for p in _products(c, lot["batch_id"], partners) if p["lot_id"] == lid), None)
        products = ([own] if own else []) + products
        bt = batch_trace(c, lot["batch_id"])
        back = bt["inputs"] if bt else []
    elif any(m["kind"] == "out" for m in mv):                   # a bought lot sold on as it is
        products = [{"lot_id": lid, "item_id": lot["item_id"], "item": lot["item"], "code": lot["code"],
                     "unit": lot["unit"], "batch_id": None, "batch": None, "blocked": lot["blocked"],
                     "balance": T.lot_balance(mv), "out": _outs(mv, partners)}] + products
    buyers = {}
    for p in products:
        for o in p["out"]:
            by = buyers.setdefault(o["partner_id"], {"id": o["partner_id"], "name": o["partner"] or "(no buyer named)",
                                                     "contact": o["contact"], "deliveries": []})
            by["deliveries"].append({"ts": o["ts"], "item": p["item"], "code": p["code"], "qty": o["qty"],
                                     "unit": p["unit"], "note": o["note"], "lot_id": p["lot_id"]})
    for by in buyers.values():
        by["deliveries"].sort(key=lambda d: d["ts"])
    return {"lot": lot, "balance": T.lot_balance(mv), "batches": batches, "products": products,
            "buyers": sorted(buyers.values(), key=lambda b: b["name"].lower()), "back": back,
            "generated": time.time()}


def _fname(s: str, ext: str) -> str:
    """ASCII only, as the batch exports (brewing._fname)."""
    return (re.sub(r"[^A-Za-z0-9._-]+", "_", s).strip("_")[:60] or "trace") + ext


@bp.route("/api/batches/<int:bid>/trace")
def batch_trace_route(bid):
    with BR._conn() as c:
        t = batch_trace(c, bid)
    return jsonify(BR.B._finite(t)) if t else BR._err("no such batch", 404)


@bp.route("/api/batches/<int:bid>/trace.xlsx")
def batch_trace_xlsx(bid):
    with BR._conn() as c:
        t = batch_trace(c, bid)
    if not t:
        return BR._err("no such batch", 404)
    return Response(XL.write(T.batch_sheets(t)), mimetype=XLSX,
                    headers={"Content-Disposition": f"attachment; filename={_fname(t['batch']['name'], '_trace.xlsx')}"})


@bp.route("/api/inventory/lots/<int:lid>/trace")
def lot_trace_route(lid):
    with BR._conn() as c:
        t = lot_trace(c, lid)
    return jsonify(BR.B._finite(t)) if t else BR._err("no such lot", 404)


@bp.route("/api/inventory/lots/<int:lid>/trace.xlsx")
def lot_trace_xlsx(lid):
    with BR._conn() as c:
        t = lot_trace(c, lid)
    if not t:
        return BR._err("no such lot", 404)
    name = f"{t['lot']['item']}_{t['lot']['code'] or 'lot'}"
    return Response(XL.write(T.lot_sheets(t)), mimetype=XLSX,
                    headers={"Content-Disposition": f"attachment; filename={_fname(name, '_recall.xlsx')}"})


@bp.route("/api/inventory/lots/<int:lid>/recall", methods=["POST"])
def lot_recall(lid):
    """A real recall: the lot and every product lot made from it are blocked."""
    with BR._conn() as c:
        t = lot_trace(c, lid)
        if not t:
            return BR._err("no such lot", 404)
        ids = [lid] + [p["lot_id"] for p in t["products"]]
        done = []
        for i in dict.fromkeys(ids):
            r = c.execute(f"SELECT blocked FROM inv_lots WHERE id=? AND {LIVE}", (i,)).fetchone()
            if r and not r["blocked"]:
                BR._update(c, "inv_lots", i, blocked=1)
                done.append(IA.lot_label(c, i))
        return jsonify({"blocked": done})


@bp.route("/api/trace/search")
def trace_search():
    q = (request.args.get("q") or "").strip()
    if len(q) < 2:
        return jsonify({"lots": [], "refs": [], "batches": []})
    like = f"%{q}%"
    ql = q.lower()
    with BR._conn() as c:
        lots = [{"id": r["id"], "item_id": r["item_id"], "item": r["item"], "code": r["code"], "origin": r["origin"],
                 "batch": r["batch"], "received": r["received"], "blocked": bool(r["blocked"])}
                for r in c.execute(f"SELECT l.id, l.item_id, l.code, l.origin, l.received, l.blocked, i.name AS item, "
                                   f"b.name AS batch FROM inv_lots l JOIN inv_items i ON i.id=l.item_id "
                                   f"LEFT JOIN batches b ON b.id=l.batch_id WHERE l.deleted IS NULL AND i.deleted IS NULL "
                                   f"AND (l.code LIKE ? OR i.name LIKE ?) ORDER BY l.received DESC LIMIT 50", (like, like))]
        refs = {}
        for r in c.execute(f"SELECT e.id, e.batch_id, e.kind, e.data, b.name FROM batch_events e JOIN batches b "
                           f"ON b.id=e.batch_id WHERE e.deleted IS NULL AND b.deleted IS NULL AND e.data LIKE ?", (like,)):
            for x in T.inputs([{"id": r["id"], "ts": 0, "kind": r["kind"], "data": json.loads(r["data"] or "{}")}]):
                if x["ref"] and ql in x["ref"].lower():
                    ref = refs.setdefault(x["ref"], {"ref": x["ref"], "batches": {}})
                    ref["batches"][r["batch_id"]] = {"id": r["batch_id"], "name": r["name"], "what": x["what"]}
        batches = [{"id": r["id"], "name": r["name"], "status": r["status"]} for r in c.execute(
            f"SELECT id, name, status FROM batches WHERE {LIVE} AND name LIKE ? ORDER BY created DESC LIMIT 20", (like,))]
    return jsonify({"lots": lots, "refs": [{**v, "batches": list(v["batches"].values())} for v in refs.values()],
                    "batches": batches})


# ---------------------------------------------------------------- CSV for an ERP
def _csv(rows: list[list], point: bool) -> str:
    def cell(v):
        if v is None or v is False:
            return ""
        if v is True:
            return "yes"
        if isinstance(v, float):
            s = f"{v:.6f}".rstrip("0").rstrip(".")
            return s if point else s.replace(".", ",")
        return str(v)
    buf = io.StringIO()
    if not point:
        buf.write("sep=;\r\n")
    w = csv.writer(buf, delimiter="," if point else ";")
    for r in rows:
        w.writerow([cell(v) for v in r])
    return buf.getvalue()


def _day(ts) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts)) if ts else ""


def _day_ts(s, end=False):
    try:
        t = time.mktime(time.strptime(s, "%Y-%m-%d"))
    except (TypeError, ValueError):
        return None
    return t + 86400 if end else t


@bp.route("/api/inventory/moves.csv")
def moves_csv():
    point = request.args.get("point") in ("1", "true")
    lo, hi = _day_ts(request.args.get("from")), _day_ts(request.args.get("to"), end=True)
    rows = [["date", "movement", "item", "category", "unit", "quantity", "lot", "lot_origin", "batch", "partner",
             "note", "item_uid", "lot_uid", "movement_uid"]]
    with BR._conn() as c:
        partners = _partners(c)
        for r in c.execute(f"SELECT m.*, l.code, l.origin, l.uid AS lot_uid, i.name, i.category, i.unit, "
                           f"i.uid AS item_uid, b.name AS batch FROM inv_moves m JOIN inv_lots l ON l.id=m.lot_id "
                           f"JOIN inv_items i ON i.id=l.item_id LEFT JOIN batches b ON b.id=m.batch_id "
                           f"WHERE m.deleted IS NULL AND l.deleted IS NULL ORDER BY m.ts, m.id"):
            if (lo is not None and r["ts"] < lo) or (hi is not None and r["ts"] >= hi):
                continue
            rows.append([_day(r["ts"]), r["kind"], r["name"], r["category"], r["unit"], float(r["qty"]), r["code"],
                         r["origin"], r["batch"], (partners.get(r["partner_id"]) or {}).get("name"), r["note"],
                         r["item_uid"], r["lot_uid"], r["uid"]])
    return Response(_csv(rows, point), mimetype="text/csv; charset=utf-8",
                    headers={"Content-Disposition": "attachment; filename=inventory_movements.csv"})


@bp.route("/api/inventory/stock.csv")
def stock_csv():
    point = request.args.get("point") in ("1", "true")
    rows = [["item", "category", "unit", "lot", "origin", "received", "best_before", "stock", "price", "price_unit",
             "value", "status", "supplier", "item_uid", "lot_uid"]]
    with BR._conn() as c:
        items, _, _ = IA._load(c)
        partners = _partners(c)
    for it in items:
        for l in it["lots"]:
            value = None if l["price"] is None else round(max(l["stock"], 0) / I.per(it["unit"]) * l["price"], 2)
            rows.append([it["name"], it["category"], it["unit"], l["code"], l["origin"], _day(l["received"]),
                         l["best_before"], float(l["stock"]), None if l["price"] is None else float(l["price"]),
                         I.price_unit(it["unit"]), value, l["status"],
                         (partners.get(l["supplier_id"]) or {}).get("name"), it["uid"], l["uid"]])
    return Response(_csv(rows, point), mimetype="text/csv; charset=utf-8",
                    headers={"Content-Disposition": "attachment; filename=inventory_stock.csv"})
