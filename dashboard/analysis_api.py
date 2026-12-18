"""Analysis view API on the brewing blueprint (sake/multi.py): several
batches side by side.

  GET  /api/analysis/batches           every started batch to pick from: template, start,
                                       status, moromi days, measurements, origin (import)
  GET  /api/analysis?ids=1,4,7&axis=mday|day
                                       the courses of the batches with the spread per day
                                       (sake/multi.py COURSES) and their key figures
  GET  /api/analysis/figures.csv?ids=…  the key figures as CSV (German Excel: ; and decimal
                                       comma; ?point=1 for a decimal point)
  POST /api/analysis/reference         {ids, name}: a new reference course from the
                                       Baumé and ABV spread over the moromi day
"""

from __future__ import annotations

import json
import time

from flask import Response, jsonify, request

import brewing as BR
import trace_api
from sake import multi as M
from sake import reference as RF

bp = BR.bp
LIVE = BR.LIVE


def _ids(v) -> list[int]:
    out = []
    for x in (v if isinstance(v, list) else str(v or "").split(",")):
        s = str(x).strip()
        if s.isdigit() and int(s) not in out:
            out.append(int(s))
    return out


def _started_rows(c, ids: list[int]) -> list:
    if not ids:
        return []
    rows = {r["id"]: r for r in c.execute(
        f"SELECT * FROM batches WHERE id IN ({','.join('?' * len(ids))}) AND status != 'planned' AND {LIVE}", ids)}
    return [rows[i] for i in ids if i in rows]


def _analyze(c, row) -> tuple[dict, dict]:
    """(batch dict, analysis payload) as the batch view gets them."""
    batch = BR._batch(row)
    evs, snap = BR._events(c, batch["id"]), BR._snapshots(c, batch["id"])
    a = BR.B.analyze(batch, evs, BR._tracker_temps(batch, snap), now=time.time(), currency=BR._currency(c),
                     reference=BR._ref_for(c, batch["plan"]), inv=BR._inv(c, batch))
    return batch, a


def _origin(batch) -> dict | None:
    return (batch.get("settings") or {}).get("origin")


@bp.route("/api/analysis/batches")
def analysis_batches():
    with BR._conn() as c:
        out = []
        for row in c.execute(f"SELECT b.*, t.name AS template FROM batches b LEFT JOIN templates t ON t.id=b.template_id "
                             f"WHERE b.deleted IS NULL AND b.status != 'planned' ORDER BY b.started DESC, b.id DESC").fetchall():
            batch = BR._batch(row)
            rows = BR.B.evaluate(batch, BR._events(c, row["id"]))[1]
            valid = [r for r in rows if not r.excluded]
            mdays = [r.moromi_day for r in valid if r.moromi_day is not None]
            out.append({"id": row["id"], "name": row["name"], "template": row["template"], "status": row["status"],
                        "started": row["started"], "finished": row["finished"], "measurements": len(valid),
                        "moromi_days": max(mdays) if mdays else None, "origin": _origin(batch)})
        return jsonify(BR.B._finite(out))


def _load(c, ids):
    batches, figs = [], {}
    for row in _started_rows(c, ids):
        batch, a = _analyze(c, row)
        batches.append({"id": batch["id"], "name": batch["name"], "status": batch["status"], "started": batch["started"],
                        "tomezoe_ts": (a.get("settings") or {}).get("tomezoe_ts"), "origin": _origin(batch),
                        "rows": a.get("rows") or []})
        figs[batch["id"]] = M.figures(batch, a)
    return batches, figs


@bp.route("/api/analysis")
def analysis_view():
    axis = request.args.get("axis") if request.args.get("axis") in M.AXES else "mday"
    with BR._conn() as c:
        batches, figs = _load(c, _ids(request.args.get("ids")))
        refs = [{"id": r["id"], "name": r["name"]} for r in
                c.execute(f"SELECT id, name FROM reference_curves WHERE {LIVE} ORDER BY name COLLATE NOCASE")]
        currency = BR._currency(c)
    return jsonify(BR.B._finite({
        "axis": axis, "currency": currency, "min_n": M.MIN_N, "sd_floor": M.SD_FLOOR, "references": refs,
        "batches": [{k: b[k] for k in ("id", "name", "status", "started", "tomezoe_ts", "origin")} for b in batches],
        "courses": {k: {"label": M.COURSES[k][0], "unit": M.COURSES[k][1], **v} for k, v in M.courses(batches, axis).items()},
        "figures": M.figure_table(figs), "ssi": {bid: f.get("ssi") for bid, f in figs.items()}}))


@bp.route("/api/analysis/figures.csv")
def analysis_csv():
    point = request.args.get("point") in ("1", "true")
    with BR._conn() as c:
        batches, figs = _load(c, _ids(request.args.get("ids")))
    table = M.figure_table(figs)
    rows = [["group", "figure", "unit", *[b["name"] for b in batches], "n", "mean", "sd", "min", "max"]]
    for r in table:
        s = r["stats"]
        rows.append([r["group"], r["label"], r["unit"], *[r["values"].get(b["id"]) for b in batches],
                     s["n"], s["mean"], s["sd"], s["min"], s["max"]])
    return Response(trace_api._csv(rows, point), mimetype="text/csv; charset=utf-8",
                    headers={"Content-Disposition": "attachment; filename=batch_figures.csv"})


@bp.route("/api/analysis/reference", methods=["POST"])
def analysis_reference():
    b = BR._body()
    name = str(b.get("name") or "").strip()[:60]
    if not name:
        return BR._err("name missing")
    with BR._conn() as c:
        batches, _ = _load(c, _ids(b.get("ids")))
        if len(batches) < M.MIN_N:
            return BR._err(f"pick at least {M.MIN_N} started batches")
        ref = M.reference(batches, name)
        if not ref["points"]:
            return BR._err(f"no moromi day with values of at least {M.MIN_N} of these batches", 409)
        names = ", ".join(x["name"] for x in batches)
        ref = RF.clean({**ref, "note": f"From {len(batches)} batches ({names}): per moromi day the mean and its SD "
                                       f"(at least {M.SD_FLOOR['baume']} °Bé / {M.SD_FLOOR['abv']} % vol), "
                                       f"days with values of at least {M.MIN_N} batches."[:2000]})
        try:
            rid = BR._insert(c, "reference_curves", name=name, data=BR._ref_data(ref))
        except BR.sqlite3.IntegrityError:
            return BR._err(f'a reference named "{name}" already exists', 409)
        return jsonify({"id": rid, "name": name, "points": len(ref["points"])})
