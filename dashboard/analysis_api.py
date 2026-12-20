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
  GET  /api/analysis/variables?ids=…   one value per batch for every quantity of the
                                       correlation (sake/multi.py VARIABLES)
  GET  /api/analysis/variables.csv?ids=…  the same as CSV (a row per batch)
  GET  /api/analysis/correlation?ids=…&x=…&y=…&method=spearman|pearson&control=…
                                       two quantities over the batches (sake/correlation.py)
  GET  /api/analysis/matrix?ids=…&vars=a,b,…&method=…   every pair of up to MAX_VARS quantities
  GET  /api/analysis/days?ids=…&x=…&y=…&xmode=value|change&ymode=…&lag=0..3&method=…
                                       two day values within the batches (sake/multi.py DAY_VARS,
                                       sake/correlation.py within)
"""

from __future__ import annotations

import json
import time

from flask import Response, jsonify, request

import brewing as BR
import trace_api
from sake import correlation as CR
from sake import multi as M
from sake import reference as RF

bp = BR.bp
LIVE = BR.LIVE
MAX_VARS = 15                   # quantities in one matrix
_FIGS = {}                      # batch id -> (signature, figures): the analysis of a batch is not cheap
_ROWS = {}                      # batch id -> (signature, analysis rows): for the day values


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
                        "moromi_days": max(mdays) if mdays else None, "origin": _origin(batch),
                        "experiment": (batch.get("settings") or {}).get("experiment")})
        return jsonify(BR.B._finite(out))


def _figures(c, row) -> dict:
    """The key figures of a started batch, from a cache while nothing changed
    (a running batch: at most ten minutes old, its tracker logs on)."""
    ev = c.execute("SELECT COUNT(*), MAX(updated), MAX(deleted) FROM batch_events WHERE batch_id=?", (row["id"],)).fetchone()
    sig = (BR.DB, row["updated"], tuple(ev), int(time.time() // 600) if row["status"] == "running" else None)
    hit = _FIGS.get(row["id"])
    if hit and hit[0] == sig:
        return hit[1]
    batch, a = _analyze(c, row)
    f = M.figures(batch, a)
    _FIGS[row["id"]] = (sig, f)
    return f


def _table(c, ids):
    """(batches [{id, name, started, origin}], {variable: {id: value}})."""
    batches, figs = [], {}
    for row in _started_rows(c, ids):
        settings = BR.B.clean_settings(json.loads(row["settings"] or "{}"))
        batches.append({"id": row["id"], "name": row["name"], "started": row["started"], "status": row["status"],
                        "origin": settings.get("origin"), "experiment": settings.get("experiment")})
        figs[row["id"]] = _figures(c, row)
    return batches, {k: {b["id"]: figs[b["id"]].get(k) for b in batches} for k, *_ in M.VARIABLES}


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
        "batches": [{**{k: b[k] for k in ("id", "name", "status", "started", "tomezoe_ts", "origin")},
                     "ways": M.ways(b["rows"])} for b in batches],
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


def _catalogue():
    return [{"key": k, "group": g, "label": lbl, "unit": u, "decimals": d} for k, g, lbl, u, d in M.VARIABLES]


@bp.route("/api/analysis/variables")
def analysis_variables():
    with BR._conn() as c:
        batches, table = _table(c, _ids(request.args.get("ids")))
    return jsonify(BR.B._finite({"variables": _catalogue(), "batches": batches, "values": table,
                                 "min_n": CR.MIN_N, "few_n": CR.FEW_N, "max_vars": MAX_VARS,
                                 "day_variables": [{"key": k, "label": lbl, "unit": u, "decimals": d, "level": lv}
                                                   for k, lbl, u, d, lv in M.DAY_VARS], "max_lag": M.MAX_LAG}))


@bp.route("/api/analysis/variables.csv")
def analysis_variables_csv():
    point = request.args.get("point") in ("1", "true")
    with BR._conn() as c:
        batches, table = _table(c, _ids(request.args.get("ids")))
    head = ["batch", "started", "origin"] + [f"{lbl} [{u}]" if u else lbl for _, _, lbl, u, _ in M.VARIABLES]
    rnd = lambda v, d: round(v, d) if isinstance(v, (int, float)) else v
    rows = [head] + [[b["name"], trace_api._day(b["started"]), "imported" if b["origin"] else "own",
                      *[rnd(table[k][b["id"]], d) for k, _, _, _, d in M.VARIABLES]] for b in batches]
    return Response(trace_api._csv(rows, point), mimetype="text/csv; charset=utf-8",
                    headers={"Content-Disposition": "attachment; filename=batch_variables.csv"})


def _var(k):
    return k if any(k == v[0] for v in M.VARIABLES) else None


@bp.route("/api/analysis/correlation")
def analysis_correlation():
    a = request.args
    x, y, z = _var(a.get("x")), _var(a.get("y")), _var(a.get("control")) if a.get("control") else None
    if not x or not y:
        return BR._err("pick two quantities (x, y)")
    if x == y:
        return BR._err("pick two different quantities")
    with BR._conn() as c:
        batches, table = _table(c, _ids(a.get("ids")))
    res = CR.pair(table[x], table[y], a.get("method") or "spearman", table[z] if z and z not in (x, y) else None)
    pts = [{"id": b["id"], "name": b["name"], "imported": bool(b["origin"]), "experiment": b.get("experiment"), "x": table[x][b["id"]],
            "y": table[y][b["id"]], **({"z": table[z][b["id"]]} if z else {})} for b in batches]
    return jsonify(BR.B._finite({**res, "x": x, "y": y, "control": z if z not in (x, y) else None, "points": pts,
                                 "min_n": CR.MIN_N, "few_n": CR.FEW_N}))


def _day_rows(c, ids) -> list[dict]:
    """[{id, name, origin, rows}] of the started batches (rows of the analysis, from a cache while nothing changed)."""
    out = []
    for row in _started_rows(c, ids):
        ev = c.execute("SELECT COUNT(*), MAX(updated), MAX(deleted) FROM batch_events WHERE batch_id=?", (row["id"],)).fetchone()
        sig = (BR.DB, row["updated"], tuple(ev), int(time.time() // 600) if row["status"] == "running" else None)
        hit = _ROWS.get(row["id"])
        if not hit or hit[0] != sig:
            batch, a = _analyze(c, row)
            hit = _ROWS[row["id"]] = (sig, a.get("rows") or [])
        out.append({"id": row["id"], "name": row["name"], "origin": _origin(BR._batch(row)), "rows": hit[1]})
    return out


@bp.route("/api/analysis/days")
def analysis_days():
    a = request.args
    keys = [v[0] for v in M.DAY_VARS]
    x, y = a.get("x"), a.get("y")
    if x not in keys or y not in keys:
        return BR._err("pick two day values (x, y)")
    xmode = a.get("xmode") if a.get("xmode") in M.DAY_MODES else "value"
    ymode = a.get("ymode") if a.get("ymode") in M.DAY_MODES else "value"
    lag = int(a.get("lag")) if str(a.get("lag") or "").isdigit() and int(a.get("lag")) <= M.MAX_LAG else 0
    if x == y and xmode == ymode and lag == 0:
        return BR._err("the same day value on both axes: pick another one, its change or a lag")
    with BR._conn() as c:
        batches = _day_rows(c, _ids(a.get("ids")))
    groups = {b["id"]: M.day_pairs(b["rows"], x, y, xmode, ymode, lag) for b in batches}
    res = CR.within(groups, a.get("method") or "spearman")
    names = {b["id"]: b for b in batches}
    for p in res["points"]:
        p.update(name=names[p["id"]]["name"], imported=bool(names[p["id"]]["origin"]))
    return jsonify(BR.B._finite({**res, "x": x, "y": y, "xmode": xmode, "ymode": ymode, "lag": lag,
                                 "per_batch": [{"id": b["id"], "name": b["name"], "n": len(groups[b["id"]])} for b in batches],
                                 "min_n": CR.MIN_N, "few_n": CR.FEW_N}))


@bp.route("/api/analysis/matrix")
def analysis_matrix():
    keys = [k for k in dict.fromkeys(str(request.args.get("vars") or "").split(",")) if _var(k)]
    if len(keys) < 2:
        return BR._err("pick at least two quantities")
    if len(keys) > MAX_VARS:
        return BR._err(f"at most {MAX_VARS} quantities in one matrix")
    with BR._conn() as c:
        _, table = _table(c, _ids(request.args.get("ids")))
    return jsonify(BR.B._finite({**CR.matrix(table, keys, request.args.get("method") or "spearman"),
                                 "min_n": CR.MIN_N}))
