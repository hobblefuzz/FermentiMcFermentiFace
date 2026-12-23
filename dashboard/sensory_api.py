"""Sensory view API on the brewing blueprint (sake/sensory.py, sake/tasting.py).

Tables in brewing.db (schema 13): sakes, sake_tastings. Every change is in
the audit log; deleting hides a record.

  GET  /api/sensory                    every sake with tastings: own batches (their
                                       tasting events) and sakes not brewed here,
                                       each with its tasting summary; vocab, currency
  POST /api/sensory/sakes              a new sake {name, data, note}
  GET/PUT/DELETE /api/sensory/sakes/<id>          a sake with its tastings
  POST /api/sensory/sakes/<id>/tastings           a tasting {ts, data, note}
  PUT/DELETE /api/sensory/sakes/<id>/tastings/<tid>
  GET  /api/sensory/batches/<id>       an own batch: its tastings and the latest
                                       analysis of the finished sake (its tastings
                                       are batch events: /api/batches/<id>/events)
  GET  /api/sensory/compare?ids=s1,b4  up to MAX_COMPARE sakes side by side (s = a sake,
                                       b = an own batch): values, figures (label or
                                       latest analysis), tasting summary with the rows
  POST /api/sensory/sakes/<id>/cellar  bottles bought {received, shop | supplier_id, price
                                       (per bottle) | price_total, qty, best_before (drink by),
                                       code, note}: a lot of the sake's cellar item
  POST /api/sensory/sakes/<id>/drink   bottles opened {qty = 1, ts, lot_id?, note}: from the
                                       lot with the earliest drink-by unless given
  DELETE /api/sensory/sakes/<id>/drink/<move id>   undo it (read & document: its own)

The sake cellar (inventory category cellar, inventory_api.py): a sake's page
carries its bottles in stock, purchases and bottles drunk (cellar), the list
the bottles in stock per sake.
"""

from __future__ import annotations

import json
import time

from flask import jsonify, request

import brewing as BR
import inventory_api as IA
from sake import sensory as SN
from sake import tasting as TS

bp = BR.bp
LIVE = BR.LIVE
MAX_COMPARE = 3     # the charts tell at most three colours apart safely (also with a colour vision deficiency)


def _summary(events: list[dict], full: bool = True) -> dict:
    s = TS.summary(events)
    if not full:
        s = {k: s[k] for k in ("mean", "aromas", "faults", "rating", "ssi")} | {
            "n": len(s["rows"]), "last": s["rows"][-1]["ts"] if s["rows"] else None}
    return s


def _tastings(c, sid) -> list[dict]:
    return [{"id": r["id"], "ts": r["ts"], "kind": "tasting", "data": json.loads(r["data"] or "{}"), "note": r["note"],
             "created_by": r["created_by"], "updated": r["updated"]}
            for r in c.execute(f"SELECT * FROM sake_tastings WHERE sake_id=? AND {LIVE} ORDER BY ts, id", (sid,))]


def _sake_row(r) -> dict:
    return {"id": r["id"], "uid": r["uid"], "name": r["name"], "data": json.loads(r["data"] or "{}"),
            "note": r["note"], "created": r["created"], "updated": r["updated"], "created_by": r["created_by"]}


def _get(c, sid):
    return c.execute(f"SELECT * FROM sakes WHERE id=? AND {LIVE}", (sid,)).fetchone()


def _detail(c, sid) -> dict:
    ts = _tastings(c, sid)
    return {"sake": _sake_row(_get(c, sid)), "tastings": BR._stamp(_summary(ts), ts), "vocab": SN.vocab(),
            "currency": BR._currency(c), "cellar": IA.cellar(c, sid),
            "shops": [p["name"] for p in IA._partners(c) if "supplier" in p["roles"]]}


@bp.route("/api/sensory")
def sensory():
    with BR._conn() as c:
        rows, stock = [], IA.cellar_stock(c)
        for r in c.execute(f"SELECT * FROM sakes WHERE {LIVE} ORDER BY name COLLATE NOCASE"):
            s = _sake_row(r)
            rows.append({"kind": "sake", "id": s["id"], "name": s["name"], "data": s["data"], "cellar": stock.get(s["id"]),
                         **_summary(_tastings(c, s["id"]), full=False)})
        events = {}
        for e in c.execute(f"SELECT * FROM batch_events WHERE kind='tasting' AND {LIVE} ORDER BY ts, id"):
            events.setdefault(e["batch_id"], []).append(BR._event(e))
        for b in c.execute(f"SELECT b.*, t.name AS template FROM batches b LEFT JOIN templates t ON t.id=b.template_id "
                           f"WHERE b.deleted IS NULL ORDER BY b.started DESC, b.id DESC"):
            if b["id"] in events:
                rows.append({"kind": "batch", "id": b["id"], "name": b["name"], "status": b["status"],
                             "started": b["started"], "template": b["template"],
                             **_summary(events[b["id"]], full=False)})
        return jsonify(BR.B._finite({"rows": rows, "vocab": SN.vocab() | {"tasting": TS.vocab()},
                                     "currency": BR._currency(c)}))


@bp.route("/api/sensory/sakes", methods=["POST"])
def sake_new():
    x, err = SN.clean(BR._body())
    if err:
        return BR._err(err)
    with BR._conn() as c:
        sid = BR._insert(c, "sakes", name=x["name"], data=json.dumps(x["data"]), note=x["note"])
        return jsonify(_detail(c, sid))


@bp.route("/api/sensory/sakes/<int:sid>", methods=["GET", "PUT", "DELETE"])
def sake_item(sid):
    with BR._conn() as c:
        row = _get(c, sid)
        if not row:
            return BR._err("no such sake", 404)
        mine = request.method != "GET" and BR._not_own(row)
        if mine:
            return mine
        if request.method == "DELETE":
            item = IA._cellar_item(c, sid)
            if item:
                return BR._err(f"the sake is in the cellar ({item['name']!r} in the inventory): delete it there first", 409)
            BR._delete(c, "sakes", sid)                 # its tastings stay with it, hidden too
            return jsonify({"ok": True})
        if request.method == "PUT":
            stale = BR._stale(row)
            if stale:
                return stale
            x, err = SN.clean(BR._body())
            if err:
                return BR._err(err)
            BR._update(c, "sakes", sid, name=x["name"], data=json.dumps(x["data"]), note=x["note"])
            IA.cellar_rename(c, sid, x["name"])
        return jsonify(BR.B._finite(_detail(c, sid)))


def _tasting_in():
    b = BR._body()
    ts = BR.B.num(b.get("ts"))
    data = TS.clean(b.get("data"))
    note = str(b.get("note") or "").strip()[:4000]
    err = TS.check(data, note)
    return (ts if ts is not None else time.time(), data, note), err


@bp.route("/api/sensory/sakes/<int:sid>/tastings", methods=["POST"])
def sake_tasting_new(sid):
    (ts, data, note), err = _tasting_in()
    if err:
        return BR._err(err)
    with BR._conn() as c:
        if not _get(c, sid):
            return BR._err("no such sake", 404)
        BR._insert(c, "sake_tastings", sake_id=sid, ts=ts, data=json.dumps(data), note=note)
        return jsonify(BR.B._finite(_detail(c, sid)))


@bp.route("/api/sensory/sakes/<int:sid>/tastings/<int:tid>", methods=["PUT", "DELETE"])
def sake_tasting(sid, tid):
    with BR._conn() as c:
        row = _get(c, sid) and c.execute(f"SELECT * FROM sake_tastings WHERE id=? AND sake_id=? AND {LIVE}",
                                         (tid, sid)).fetchone()
        if not row:
            return BR._err("no such tasting", 404)
        mine = BR._not_own(row)
        if mine:
            return mine
        if request.method == "DELETE":
            BR._delete(c, "sake_tastings", tid)
        else:
            stale = BR._stale(row)
            if stale:
                return stale
            (ts, data, note), err = _tasting_in()
            if err:
                return BR._err(err)
            BR._update(c, "sake_tastings", tid, ts=ts, data=json.dumps(data), note=note)
        return jsonify(BR.B._finite(_detail(c, sid)))


@bp.route("/api/sensory/batches/<int:bid>")
def sensory_batch(bid):
    with BR._conn() as c:
        row = BR._get_batch(c, bid)
        if not row:
            return BR._err("no such batch", 404)
        b = BR._batch(row, full=False)
        events = BR._events(c, bid)
        return jsonify(BR.B._finite({"batch": b, "analysis": SN.latest_analysis(events, b["settings"]),
                                     "tastings": BR._stamp(_summary(events), events)}))


def _compare_item(c, key: str) -> dict | None:
    kind, num = key[:1], key[1:]
    if kind not in ("s", "b") or not num.isdigit():
        return None
    if kind == "s":
        row = _get(c, int(num))
        if not row:
            return None
        s = _sake_row(row)
        d = s["data"]
        return {"key": key, "kind": "sake", "id": s["id"], "name": s["name"], "data": d,
                "figures": {k: d[k] for k in SN.ANALYSIS if d.get(k) is not None}, "figures_from": "label",
                "tastings": {k: v for k, v in _summary(_tastings(c, s["id"])).items() if k != "vocab"}}
    row = BR._get_batch(c, int(num))
    if not row:
        return None
    b = BR._batch(row, full=False)
    events = BR._events(c, b["id"])
    return {"key": key, "kind": "batch", "id": b["id"], "name": b["name"], "data": {}, "status": b["status"],
            "started": b["started"], "figures": SN.latest_analysis(events, b["settings"]), "figures_from": "analysis",
            "tastings": {k: v for k, v in _summary(events).items() if k != "vocab"}}


@bp.route("/api/sensory/compare")
def sensory_compare():
    keys = [k.strip() for k in str(request.args.get("ids") or "").split(",") if k.strip()]
    keys = list(dict.fromkeys(keys))[:MAX_COMPARE]
    with BR._conn() as c:
        items = [x for x in (_compare_item(c, k) for k in keys) if x]
        return jsonify(BR.B._finite({"items": items, "max": MAX_COMPARE,
                                     "vocab": SN.vocab() | {"tasting": TS.vocab()}, "currency": BR._currency(c)}))


@bp.route("/api/sensory/sakes/<int:sid>/cellar", methods=["POST"])
def sake_cellar(sid):
    """Bottles of the sake bought: a purchase (lot) of its cellar item."""
    with BR._conn() as c:
        try:
            IA.cellar_buy(c, sid, BR._body())
        except IA.BookingError as e:
            return BR._err(str(e), e.code)
        return jsonify(BR.B._finite(_detail(c, sid)))


@bp.route("/api/sensory/sakes/<int:sid>/drink", methods=["POST"])
def sake_drink(sid):
    """Bottles of the sake opened (a drink movement); the response names it (drunk)."""
    with BR._conn() as c:
        if not _get(c, sid):
            return BR._err("no such sake", 404)
        try:
            mid = IA.cellar_drink(c, sid, BR._body())
        except IA.BookingError as e:
            return BR._err(str(e), e.code)
        return jsonify(BR.B._finite({**_detail(c, sid), "drunk": mid}))


@bp.route("/api/sensory/sakes/<int:sid>/drink/<int:mid>", methods=["DELETE"])
def sake_drink_undo(sid, mid):
    """A bottle booked as drunk by mistake: its movement goes, the bottle is back."""
    with BR._conn() as c:
        item = IA._cellar_item(c, sid)
        row = item and c.execute(f"SELECT m.* FROM inv_moves m JOIN inv_lots l ON l.id = m.lot_id WHERE m.id=? "
                                 f"AND m.kind='drink' AND l.item_id=? AND m.{LIVE}", (mid, item["id"])).fetchone()
        if not row:
            return BR._err("no such bottle drunk of this sake", 404)
        refused = BR._not_own(row)
        if refused:
            return refused
        BR._delete(c, "inv_moves", mid)
        return jsonify(BR.B._finite({**_detail(c, sid), "drunk": None}))
