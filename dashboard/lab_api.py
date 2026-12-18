"""Lab: pasteurisation (sake/pasteur.py) and, later, the titration — records
in lab_records (schema 14) and the settings of the methods.

  GET/PUT /api/lab/pasteur/model     the PU model {t_ref, t_ref_c, z, target_pu, lower_c} (meta 'pasteurisation')
  POST    /api/lab/pasteur/calc      {mode, phases | readings, estimate, model?} -> run, estimate, table
  GET     /api/lab/records?kind=…&batch=…   records (newest first): id, kind, ts, name, batch, summary
  POST    /api/lab/records           {kind, ts, name?, batch_id?, data, note?}
  GET/PUT/DELETE /api/lab/records/<id>

A pasteurisation run of a batch is kept in its hiire step (batch event kind
"step", data.pu, sake/finishing.py); a run without a batch as a record here.
"""

from __future__ import annotations

import json
import time

from flask import jsonify, request

import brewing as BR
from sake import pasteur as PA

bp = BR.bp
LIVE = BR.LIVE
KINDS = ("pasteurisation",)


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


def _clean(kind: str, data) -> tuple[dict | None, str | None]:
    if kind == "pasteurisation":
        run = PA.clean_run(data)
        if run["result"]["pu"] is None:
            return None, "nothing to save: no phase or reading gives PU yet"
        return run, None
    return None, "unknown kind"


def _summary(kind: str, d: dict) -> dict:
    if kind == "pasteurisation":
        r = d.get("result") or {}
        return {"mode": d.get("mode"), "pu": r.get("pu"), "peak": r.get("peak"), "minutes": r.get("minutes"),
                "target": r.get("target"), "reached": r.get("reached")}
    return {}


def _row(r, names: dict, full: bool = False) -> dict:
    d = json.loads(r["data"] or "{}")
    out = {"id": r["id"], "uid": r["uid"], "kind": r["kind"], "ts": r["ts"], "name": r["name"], "note": r["note"],
           "batch_id": r["batch_id"], "batch": names.get(r["batch_id"]), "summary": _summary(r["kind"], d)}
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
    data, err = _clean(kind, body.get("data") if "data" in body or not old else json.loads(old["data"]))
    if err:
        return None, err
    ts = BR.B.num(body.get("ts")) if "ts" in body else (old["ts"] if old else None)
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
            return jsonify(_row(_get(c, rid), _names(c), True))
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
        if request.method == "DELETE":
            BR._delete(c, "lab_records", rid)
            return jsonify({"ok": True})
        if request.method == "PUT":
            cols, err = _body_in(c, BR._body(), old)
            if err:
                return BR._err(err)
            cols.pop("kind")
            BR._update(c, "lab_records", rid, **cols)
        return jsonify(BR.B._finite(_row(_get(c, rid), _names(c), True)))
