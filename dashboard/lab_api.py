"""Lab: pasteurisation (sake/pasteur.py) and the titration (sake/titration.py)
— records in lab_records (schema 14) and the settings of the methods.

  GET/PUT /api/lab/pasteur/model     the PU model {t_ref, t_ref_c, z, target_pu, lower_c} (meta 'pasteurisation')
  POST    /api/lab/pasteur/calc      {mode, phases | readings, estimate, model?} -> run, estimate, table
  GET/PUT /api/lab/titration/model   the titration's constants (meta 'titration')
  GET     /api/lab/titration         constants, the reagent lots (chemicals), the NaOH factors and ethanol blanks
  POST    /api/lab/titration/calc    {kind, ts, data} -> the result (a titration: with the F and blank it would use)
  GET     /api/lab/records?kind=…&batch=…   records (newest first): id, kind, ts, name, batch, summary
  POST    /api/lab/records           {kind, ts, name?, batch_id?, data, note?}
  GET/PUT/DELETE /api/lab/records/<id>

A pasteurisation run of a batch is kept in its hiire step (batch event kind
"step", data.pu, sake/finishing.py); a run without a batch as a record here.
A titration's result is kept with the record as it was computed when saved
(data.result: with the F and blank of that time); acidity and amino of a
measurement or analysis refer to it (data.lab_id). What a lab record uses
from inventory lots (NaOH ml, ethanol ml, KHP g, formalin stock ml) is booked as movements of
the record (inv_moves.lab_id), not as costs of a batch.
"""

from __future__ import annotations

import json
import time

from flask import jsonify, request

import brewing as BR
import inventory_api as IA
from sake import inventory as I
from sake import pasteur as PA
from sake import titration as TI

bp = BR.bp
LIVE = BR.LIVE
TITR = ("naoh_factor", "ethanol_blank", "titration")
KINDS = ("pasteurisation",) + TITR


def _model(c) -> dict:
    row = c.execute("SELECT value FROM meta WHERE key='pasteurisation'").fetchone()
    return PA.model(json.loads(row["value"]) if row else None)


@bp.route("/api/lab/pasteur/model", methods=["GET", "PUT"])
def lab_pasteur_model():
    with BR._conn() as c:
        if request.method == "PUT":
            body = BR._body()
            BR._meta_set(c, "pasteurisation", json.dumps(PA.model(body if not body.get("reset") else {})))
        return jsonify({**_model(c), "defaults": PA.MODEL})


@bp.route("/api/lab/pasteur/calc", methods=["POST"])
def lab_pasteur_calc():
    body = BR._body()
    with BR._conn() as c:
        m = _model(c)
    if not isinstance(body.get("model"), dict):
        body["model"] = m
    return jsonify(BR.B._finite(PA.calc(body)))


# ───────────────────────────────────────── titration
def _tmodel(c) -> dict:
    row = c.execute("SELECT value FROM meta WHERE key='titration'").fetchone()
    return TI.model(json.loads(row["value"]) if row else None)


def _lot_item(c, lid):
    """The item behind a lot: {name, code, unit, purity, density} or None."""
    if not lid:
        return None
    r = c.execute(f"SELECT l.code, i.name, i.unit, i.data FROM inv_lots l JOIN inv_items i ON i.id=l.item_id "
                  f"WHERE l.id=? AND l.deleted IS NULL AND i.deleted IS NULL", (lid,)).fetchone()
    if not r:
        return None
    d = json.loads(r["data"] or "{}")
    return {"name": r["name"], "code": r["code"], "unit": r["unit"], "purity": TI.pos(d.get("purity_pct")),
            "density": TI.pos(d.get("density"))}


def _latest(c, kind: str, key: str, lot, ts) -> dict | None:
    """The newest record of a kind at or before ts, of that lot (any lot without one)."""
    q, args = f"SELECT * FROM lab_records WHERE kind=? AND {LIVE} AND ts<=?", [kind, ts + 1]
    if lot:
        q += f" AND json_extract(data, '$.{key}')=?"
        args.append(lot)
    r = c.execute(q + " ORDER BY ts DESC, id DESC LIMIT 1", args).fetchone()
    return None if not r else {"id": r["id"], "ts": r["ts"], "data": json.loads(r["data"] or "{}")}


def _eval(c, kind: str, d: dict, ts: float, k: dict | None = None) -> dict:
    """The result of a titration record's inputs (d: cleaned)."""
    k = k or _tmodel(c)
    if kind == "naoh_factor":
        khp = _lot_item(c, d.get("khp_lot"))
        return TI.factor(d, k, khp and khp["purity"])
    if kind == "ethanol_blank":
        et = _lot_item(c, d.get("etoh_lot"))
        return TI.blank(d, k, et and et["purity"])
    fr = _latest(c, "naoh_factor", "naoh_lot", d.get("naoh_lot"), ts)
    br = None if TI.method(d) == "formol" else _latest(c, "ethanol_blank", "etoh_lot", d.get("etoh_lot"), ts)
    f_rec = fr and {"id": fr["id"], "ts": fr["ts"], "value": (fr["data"].get("result") or {}).get("f")}
    b_rec = br and {"id": br["id"], "ts": br["ts"], "value": (br["data"].get("result") or {}).get("blank")}
    et = _lot_item(c, d.get("etoh_lot"))
    pct = (br and (br["data"].get("result") or {}).get("etoh_pct")) or (et and et["purity"])
    out = TI.titrate(d, k, f_rec, b_rec, ts, pct)
    say = {TI.NO_F: "F = 1: this NaOH lot has no factor up to this time" if d.get("naoh_lot") else None,
           TI.NO_BLANK: "blank 0: this ethanol lot has no blank up to this time" if d.get("etoh_lot") else None}
    out["checks"] = [say.get(x) or x for x in out["checks"]]
    return out


def _wants(kind: str, d: dict, res: dict) -> list[tuple]:
    """(lot, amount, unit, what) the record takes from inventory lots."""
    if kind == "naoh_factor":
        return [(d.get("naoh_lot"), res["naoh_ml"], "ml", "NaOH"), (d.get("khp_lot"), res["khp_mg"] / 1000, "g", "KHP")]
    if kind == "ethanol_blank":
        return [(d.get("etoh_lot"), res["etoh_used_ml"], "ml", "ethanol"), (d.get("naoh_lot"), res["naoh_ml"], "ml", "NaOH")]
    if kind == "titration":
        return [(d.get("naoh_lot"), res["naoh_ml"], "ml", "NaOH"), (d.get("etoh_lot"), res["etoh_used_ml"], "ml", "ethanol"),
                (d.get("formol_lot"), res.get("formol_stock_ml") or 0.0, "ml", "formalin")]
    return []


def _book(c, rid: int, ts: float, wants: list[tuple]) -> list[dict]:
    """Book what a lab record takes from lots (none: its movements go); returns lots now below zero."""
    want = {}
    for lid, amount, unit, what in wants:
        if not lid or not amount or amount <= 0:
            continue
        row = _lot_item(c, lid)
        if not row:
            raise IA.BookingError(f"{what}: no such lot", 404)
        q = I.convert(amount, unit, row["unit"], row["density"])
        if q is None:
            raise IA.BookingError(f"{row['name']} is kept in {row['unit']}, the {what} used is in {unit}: give the item "
                                  f"a density (g/ml) to convert")
        want[lid] = want.get(lid, 0.0) + q
    have = {r["lot_id"]: r for r in c.execute(f"SELECT * FROM inv_moves WHERE lab_id=? AND {LIVE}", (rid,))}
    for lid, r in have.items():
        if lid not in want or abs(-r["qty"] - want[lid]) > 1e-9 or r["ts"] != ts:
            BR._delete(c, "inv_moves", r["id"])
    for lid, q in want.items():
        r = have.get(lid)
        if r and abs(-r["qty"] - q) <= 1e-9 and r["ts"] == ts:
            continue
        blocked = c.execute("SELECT blocked FROM inv_lots WHERE id=?", (lid,)).fetchone()[0]
        if blocked:
            row = _lot_item(c, lid)
            raise IA.BookingError(f"{row['name']}, lot {row['code'] or '–'} is blocked", 409)
        BR._insert(c, "inv_moves", lot_id=lid, ts=ts, kind="use", qty=-round(q, 6), lab_id=rid)
    low = []
    for lid in want:
        stock = c.execute(f"SELECT COALESCE(SUM(qty), 0) FROM inv_moves WHERE lot_id=? AND {LIVE}", (lid,)).fetchone()[0]
        if stock < -1e-9:
            row = _lot_item(c, lid)
            low.append({"name": row["name"], "lot": row["code"], "stock": round(stock, 6), "unit": row["unit"]})
    return low


def _reagents(c) -> list[dict]:
    """Lots of the chemicals (lab reagents first), with stock and state."""
    items, _, _ = IA._load(c)
    out = []
    for it in items:
        if it["category"] != "chem":
            continue
        d = it.get("data") or {}
        for l in it["lots"]:
            out.append({"lot": l["id"], "item_id": it["id"], "item": it["name"], "code": l["code"], "unit": it["unit"],
                        "purity": TI.pos(d.get("purity_pct")), "reagent": d.get("kind") == "reagent",
                        "stock": l["stock"], "status": l["status"], "best_before": l["best_before"],
                        "days_left": l["days_left"], "blocked": l["blocked"], "low": "low" in it["state"].get("flags", [])})
    return sorted(out, key=lambda x: (not x["reagent"], x["item"].lower(), x["best_before"] or "", x["lot"]))


@bp.route("/api/lab/titration/model", methods=["GET", "PUT"])
def lab_titration_model():
    with BR._conn() as c:
        if request.method == "PUT":
            body = BR._body()
            BR._meta_set(c, "titration", json.dumps(TI.model(body if not body.get("reset") else {})))
        return jsonify({**_tmodel(c), "defaults": TI.CONST})


@bp.route("/api/lab/titration")
def lab_titration():
    with BR._conn() as c:
        k = _tmodel(c)
        names = _names(c)
        lots = _reagents(c)
        recs = {kind: [_row(r, names, lots=lots) for r in c.execute(
            f"SELECT * FROM lab_records WHERE kind=? AND {LIVE} ORDER BY ts DESC, id DESC", (kind,))] for kind in TITR}
        return jsonify(BR.B._finite({"model": {**k, "defaults": TI.CONST}, "khp_mg_ml": TI.khp_mg_ml(k), "lots": lots,
                                     "factors": recs["naoh_factor"], "blanks": recs["ethanol_blank"],
                                     "titrations": recs["titration"]}))


@bp.route("/api/lab/titration/calc", methods=["POST"])
def lab_titration_calc():
    body = BR._body()
    kind = body.get("kind")
    if kind not in TITR:
        return BR._err("unknown kind")
    ts = BR.B.num(body.get("ts")) or time.time()
    with BR._conn() as c:
        return jsonify(BR.B._finite(_eval(c, kind, TI.clean(kind, body.get("data")), ts)))


def _clean(c, kind: str, data, ts: float) -> tuple[dict | None, str | None]:
    if kind == "pasteurisation":
        run = PA.clean_run(data)
        if run["result"]["pu"] is None:
            return None, "nothing to save: no phase or reading gives PU yet"
        return run, None
    if kind in TITR:
        d = TI.clean(kind, data)
        err = TI.empty(kind, d)
        if err:
            return None, err
        for key in ("naoh_lot", "khp_lot", "etoh_lot", "formol_lot"):
            if d.get(key) and not _lot_item(c, d[key]):
                return None, f"no such lot ({key.split('_')[0]})"
        d["result"] = _eval(c, kind, d, ts)
        return d, None
    return None, "unknown kind"


def _lotname(lots: list | None, lid) -> str | None:
    x = next((l for l in lots or [] if l["lot"] == lid), None)
    return x and f"{x['item']}{' · ' + x['code'] if x['code'] else ''}"


def _summary(kind: str, d: dict, lots=None) -> dict:
    r = d.get("result") or {}
    if kind == "pasteurisation":
        return {"mode": d.get("mode"), "pu": r.get("pu"), "peak": r.get("peak"), "minutes": r.get("minutes"),
                "target": r.get("target"), "reached": r.get("reached")}
    if kind == "naoh_factor":
        return {"f": r.get("f"), "n": r.get("n"), "spread_pct": r.get("spread_pct"), "checks": r.get("checks") or [],
                "naoh_lot": d.get("naoh_lot"), "lot": _lotname(lots, d.get("naoh_lot")) or d.get("label") or None}
    if kind == "ethanol_blank":
        return {"blank": r.get("blank"), "n": r.get("n"), "rating": r.get("rating"), "etoh_pct": r.get("etoh_pct"),
                "compare": r.get("compare"), "etoh_lot": d.get("etoh_lot"),
                "lot": _lotname(lots, d.get("etoh_lot")) or d.get("label") or None}
    if kind == "titration":
        return {k: r.get(k) for k in ("san_do", "amino", "f", "f_source", "blank", "blank_source", "amakara",
                                      "etoh_final")} | {"checks": r.get("checks") or [], "sample": d.get("sample"),
                                                        "smv": d.get("smv"), "event_id": d.get("event_id"),
                                                        "naoh_lot": d.get("naoh_lot"), "etoh_lot": d.get("etoh_lot"),
                                                        "formol_lot": d.get("formol_lot"), "method": TI.method(d)}
    return {}


def _row(r, names: dict, full: bool = False, lots=None) -> dict:
    d = json.loads(r["data"] or "{}")
    out = {"id": r["id"], "uid": r["uid"], "kind": r["kind"], "ts": r["ts"], "name": r["name"], "note": r["note"],
           "batch_id": r["batch_id"], "batch": names.get(r["batch_id"]), "summary": _summary(r["kind"], d, lots),
           "created_by": r["created_by"], "updated": r["updated"]}
    if full:
        out["data"] = d
    return out


def _names(c) -> dict:
    return {r["id"]: r["name"] for r in c.execute(f"SELECT id, name FROM batches WHERE {LIVE}")}


def _get(c, rid):
    return c.execute(f"SELECT * FROM lab_records WHERE id=? AND {LIVE}", (rid,)).fetchone()


def _body_in(c, body: dict, old=None):
    kind = old["kind"] if old else body.get("kind")
    if kind not in KINDS:
        return None, "unknown kind"
    ts = BR.B.num(body.get("ts")) if "ts" in body else (old["ts"] if old else None)
    data, err = _clean(c, kind, body.get("data") if "data" in body or not old else json.loads(old["data"]),
                       ts if ts is not None else time.time())
    if err:
        return None, err
    bid = body.get("batch_id") if "batch_id" in body else (old["batch_id"] if old else None)
    if bid not in (None, ""):
        try:
            bid = int(bid)
        except (TypeError, ValueError):
            return None, "no such batch"
        if not BR._get_batch(c, bid):
            return None, "no such batch"
    else:
        bid = None
    return {"kind": kind, "ts": ts if ts is not None else time.time(), "batch_id": bid,
            "name": str(body.get("name") if "name" in body else (old["name"] if old else "") or "").strip()[:80],
            "note": str(body.get("note") if "note" in body else (old["note"] if old else "") or "")[:4000],
            "data": json.dumps(data)}, None


@bp.route("/api/lab/records", methods=["GET", "POST"])
def lab_records():
    with BR._conn() as c:
        if request.method == "POST":
            cols, err = _body_in(c, BR._body())
            if err:
                return BR._err(err)
            rid = BR._insert(c, "lab_records", **cols)
            try:
                low = _book(c, rid, cols["ts"], _wants(cols["kind"], json.loads(cols["data"]),
                                                       json.loads(cols["data"]).get("result") or {}))
            except IA.BookingError as e:
                c.rollback()
                return BR._err(str(e), e.code)
            return jsonify(BR.B._finite({**_row(_get(c, rid), _names(c), True), "low": low}))
        q, args = f"SELECT * FROM lab_records WHERE {LIVE}", []
        if request.args.get("kind"):
            q += " AND kind=?"
            args.append(request.args["kind"])
        if request.args.get("batch"):
            q += " AND batch_id=?"
            args.append(BR.B.num(request.args["batch"]))
        names = _names(c)
        return jsonify(BR.B._finite([_row(r, names) for r in c.execute(q + " ORDER BY ts DESC, id DESC", args)]))


@bp.route("/api/lab/records/<int:rid>", methods=["GET", "PUT", "DELETE"])
def lab_record(rid):
    with BR._conn() as c:
        old = _get(c, rid)
        if not old:
            return BR._err("no such record", 404)
        mine = request.method != "GET" and BR._not_own(old)
        if mine:
            return mine
        if request.method == "DELETE":
            _book(c, rid, old["ts"], [])
            BR._delete(c, "lab_records", rid)
            return jsonify({"ok": True})
        low = []
        if request.method == "PUT":
            stale = BR._stale(old)
            if stale:
                return stale
            cols, err = _body_in(c, BR._body(), old)
            if err:
                return BR._err(err)
            kind = cols.pop("kind")
            BR._update(c, "lab_records", rid, **cols)
            try:
                low = _book(c, rid, cols["ts"], _wants(kind, json.loads(cols["data"]), json.loads(cols["data"]).get("result") or {}))
            except IA.BookingError as e:
                c.rollback()
                return BR._err(str(e), e.code)
        return jsonify(BR.B._finite({**_row(_get(c, rid), _names(c), True), "low": low}))
