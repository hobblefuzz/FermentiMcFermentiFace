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
  GET  /api/analysis/variables?ids=…&keys=…
                                       the quantities (sake/catalogue.py: group, unit, core,
                                       search words, help; the families from the data of these
                                       batches, the families with a number) and one value per
                                       batch of each; keys: families with a number to compute
                                       (e.g. at_day:baume:10); the categories that tell the
                                       batches apart (template, rice, yeast, … as text)
  GET  /api/analysis/variables.csv?ids=…  the core quantities, a row per batch; &long=1: every
                                       quantity with a value, a row per batch and quantity
  GET  /api/analysis/correlation?ids=…&x=…&y=…&method=spearman|pearson&control=…
                                       two quantities over the batches (sake/correlation.py)
  GET  /api/analysis/matrix?ids=…&vars=a,b,…&method=…   every pair of up to MAX_VARS quantities
  GET  /api/analysis/ranking?ids=…&y=…&method=…&scope=core|all&keys=…
                                       y against every other quantity, by p, with q over the
                                       tests; pairs linked by construction apart
Quantity keys of a family carry names percent-encoded (sake/catalogue.py): in a URL, encode the key once more.
  GET  /api/analysis/days?ids=…&x=…&y=…&xmode=value|change&ymode=…&lag=0..3&method=…
                                       two day values within the batches (sake/multi.py DAY_VARS,
                                       sake/correlation.py within)
"""

from __future__ import annotations

import json
import time

from flask import Response, jsonify, request

import brewing as BR
import inventory_api
import trace_api
from sake import catalogue as CAT
from sake import correlation as CR
from sake import multi as M
from sake import reference as RF

bp = BR.bp
LIVE = BR.LIVE
MAX_VARS = 15                   # quantities in one matrix
_CACHE = {}                     # batch id -> (signature, entry): the analysis of a batch is not cheap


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


def _analyze(c, row) -> tuple[dict, dict, list, dict]:
    """(batch dict, analysis payload, events, snapshots) as the batch view gets them."""
    batch = BR._batch(row)
    evs, snap = BR._events(c, batch["id"]), BR._snapshots(c, batch["id"])
    a = BR.B.analyze(batch, evs, BR._tracker_temps(batch, snap), now=time.time(), currency=BR._currency(c),
                     reference=BR._ref_for(c, batch["plan"]), inv=BR._inv(c, batch))
    return batch, a, evs, snap


def _common(c) -> dict:
    """What the figures of every batch take from the inventory (sake/multi.py figures ctx): item
    categories, the water items as sources (by uid and by name), the fields of each category."""
    waters = {}
    for w in inventory_api.waters(c):
        waters.setdefault(w["name"], w)
        if w.get("uid"):
            waters[w["uid"]] = w
    return {"items": {r["id"]: r["category"] for r in c.execute("SELECT id, category FROM inv_items")},
            "waters": waters, "fields": {k: x["fields"] for k, x in inventory_api._cats(c).items()}}


def _inv_lots(c, a: dict) -> dict:
    """The inventory lots a batch took rice, koji-kin and extras from: {lot id: {category, kind, item, values}}
    (item: its name; values: the item's fields, the lot's own over them)."""
    ids = set()
    for x in a.get("lots") or []:
        ids |= {r.get("inv_lot") for r in (x.get("lots") or []) + (x.get("kin_lots") or [])}
    for x in a.get("additions") or []:
        ids |= {r.get("inv_lot") for e in x.get("extras") or [] for r in e.get("lots") or []}
    ids = sorted(i for i in ids if isinstance(i, int))
    out = {}
    for r in c.execute(f"SELECT l.id, l.data AS ld, i.category, i.name, i.data AS idata FROM inv_lots l JOIN inv_items i "
                       f"ON i.id=l.item_id WHERE l.id IN ({','.join('?' * len(ids))})", ids) if ids else []:
        idata = json.loads(r["idata"] or "{}")
        out[r["id"]] = {"category": r["category"], "kind": idata.get("kind"), "item": r["name"],
                        "values": {**idata, **json.loads(r["ld"] or "{}")}}
    return out


def _koji_runs(batch, evs, snap) -> dict:
    """The key figures of the koji runs linked to the batch's koji lots (sake/koji.py stats): {lot id: stats}."""
    out, runs = {}, None
    for x in BR.B.lots(batch, evs):
        if x["kind"] != "koji":
            continue
        s = snap["koji"].get(x["id"])
        if s:                                           # brought along from an import
            out[x["id"]] = BR.K.stats(s["series"], s["t0"], s["t1"])
            continue
        lnk = BR.K.link(x.get("run"))
        if not lnk:
            continue
        if lnk["t1"] is None and runs is None:
            runs = BR._runs()
        t0, t1, _ = BR.K.resolve(lnk, runs or [], time.time())
        try:
            series, _ = BR.SERIES(t0, t1) if BR.SERIES else ([], [])
        except Exception as e:
            print("[analysis] fermenter series:", e)
            continue
        out[x["id"]] = BR.K.stats(series, t0, t1)
    return out


def _entry(c, row, common) -> dict:
    """A started batch for the analysis, from a cache while nothing changed (a running batch: at most ten
    minutes old, its tracker logs on): batch, analysis payload, key figures, families from its data."""
    ev = c.execute("SELECT COUNT(*), MAX(updated), MAX(deleted) FROM batch_events WHERE batch_id=?", (row["id"],)).fetchone()
    inv = c.execute("SELECT (SELECT MAX(updated) FROM inv_items), (SELECT MAX(updated) FROM inv_lots), "
                    "(SELECT COUNT(*) FROM inv_lots)").fetchone()
    sig = (BR.DB, row["updated"], tuple(ev), tuple(inv), int(time.time() // 600) if row["status"] == "running" else None)
    hit = _CACHE.get(row["id"])
    if hit and hit[0] == sig:
        return hit[1]
    batch, a, evs, snap = _analyze(c, row)
    ctx = {**common(), "inv": _inv_lots(c, a), "koji": _koji_runs(batch, evs, snap)}
    e = {"batch": batch, "a": a, "figs": M.figures(batch, a, ctx), "dyn": M.dynamic(batch, a, ctx),
         "cats": M.categories(a, ctx)}
    _CACHE[row["id"]] = (sig, e)
    return e


def _commons(c):
    memo = {}
    return lambda: memo.setdefault("x", _common(c))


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


def _table(c, ids, extra=()):
    """(batches [{id, name, started, origin}], {quantity: {id: value}}, families from the data [Q],
    categories {key: {label, values: {id: text}}}): every quantity of the catalogue, the families from the data
    of these batches, and the families with a number asked for (extra keys)."""
    batches, ent, common = [], {}, _commons(c)
    rows = _started_rows(c, ids)
    tpl = {r["id"]: r["name"] for r in c.execute("SELECT id, name FROM templates")}
    for row in rows:
        settings = BR.B.clean_settings(json.loads(row["settings"] or "{}"))
        batches.append({"id": row["id"], "name": row["name"], "started": row["started"], "status": row["status"],
                        "origin": settings.get("origin"), "experiment": settings.get("experiment"),
                        "template": tpl.get(row["template_id"])})
        ent[row["id"]] = _entry(c, row, common)
    table = {k: {b["id"]: ent[b["id"]]["figs"].get(k) for b in batches} for k, *_ in M.VARIABLES}
    dyn = {}
    for b in batches:
        for q in ent[b["id"]]["dyn"][1]:
            dyn.setdefault(q.key, q)
    for k in dyn:
        table[k] = {b["id"]: ent[b["id"]]["dyn"][0].get(k) for b in batches}
    for k in extra:
        if CAT.param_of(k):
            table[k] = {b["id"]: M.param_value(k, ent[b["id"]]["a"]) for b in batches}
    cats = {"template": {"label": CAT.CATS["template"], "values": {b["id"]: b["template"] for b in batches}},
            "origin": {"label": CAT.CATS["origin"], "values": {b["id"]: "imported" if b["origin"] else "own" for b in batches}},
            "status": {"label": CAT.CATS["status"], "values": {b["id"]: b["status"] for b in batches}}}
    for b in batches:
        for k, (label, v) in ent[b["id"]]["cats"].items():
            cats.setdefault(k, {"label": label, "values": {x["id"]: None for x in batches}})["values"][b["id"]] = v
    return batches, table, list(dyn.values()), cats


def _load(c, ids):
    batches, figs, common = [], {}, _commons(c)
    for row in _started_rows(c, ids):
        e = _entry(c, row, common)
        batch, a = e["batch"], e["a"]
        batches.append({"id": batch["id"], "name": batch["name"], "status": batch["status"], "started": batch["started"],
                        "tomezoe_ts": (a.get("settings") or {}).get("tomezoe_ts"), "origin": _origin(batch),
                        "rows": a.get("rows") or []})
        figs[batch["id"]] = e["figs"]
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


def _catalogue(dyn=()) -> list[dict]:
    """The quantities: the catalogue's, its families with a number, those from the data of the batches."""
    return [q.row() for q in CAT.BATCH] + [q.row() for q in CAT.PARAM] + [q.row() for q in dyn]


def _keys(v) -> list[str]:
    return [k for k in dict.fromkeys(str(v or "").split(",")) if k][:MAX_VARS * 2]


@bp.route("/api/analysis/variables")
def analysis_variables():
    """?ids=…&keys=…: keys: families with a number to compute too (e.g. at_day:baume:10)."""
    with BR._conn() as c:
        batches, table, dyn, cats = _table(c, _ids(request.args.get("ids")), _keys(request.args.get("keys")))
    cats = [{"key": k, **x} for k, x in cats.items()            # those that tell the batches apart
            if len({v for v in x["values"].values() if v is not None}) >= 2]
    return jsonify(BR.B._finite({"variables": _catalogue(dyn), "groups": CAT.GROUPS, "batches": batches, "values": table,
                                 "categories": cats,
                                 "min_n": CR.MIN_N, "few_n": CR.FEW_N, "max_vars": MAX_VARS,
                                 "day_variables": [q.row() for q in CAT.DAY], "max_lag": M.MAX_LAG}))


@bp.route("/api/analysis/variables.csv")
def analysis_variables_csv():
    """A row per batch with the core quantities; ?long=1: a row per batch and quantity with a value, every
    quantity (the families from the data too)."""
    a = request.args
    point, long_ = a.get("point") in ("1", "true"), a.get("long") in ("1", "true")
    with BR._conn() as c:
        batches, table, dyn, _ = _table(c, _ids(a.get("ids")))
    rnd = lambda v, d: round(v, d) if isinstance(v, (int, float)) else v
    origin = lambda b: "imported" if b["origin"] else "own"
    if long_:
        rows = [["batch", "started", "origin", "group", "quantity", "unit", "key", "value"]]
        for q in list(CAT.BATCH) + list(dyn):
            for b in batches:
                v = table[q.key].get(b["id"])
                if v is not None:
                    rows.append([b["name"], trace_api._day(b["started"]), origin(b), q.group, q.label, q.unit, q.key,
                                 rnd(v, q.decimals)])
        name = "batch_variables_long.csv"
    else:
        qs = [q for q in CAT.BATCH if q.core]
        rows = [["batch", "started", "origin"] + [f"{q.label} [{q.unit}]" if q.unit else q.label for q in qs]]
        rows += [[b["name"], trace_api._day(b["started"]), origin(b), *[rnd(table[q.key][b["id"]], q.decimals) for q in qs]]
                 for b in batches]
        name = "batch_variables.csv"
    return Response(trace_api._csv(rows, point), mimetype="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f"attachment; filename={name}"})


@bp.route("/api/analysis/correlation")
def analysis_correlation():
    a = request.args
    x, y, z = a.get("x"), a.get("y"), a.get("control") or None
    if not x or not y:
        return BR._err("pick two quantities (x, y)")
    if x == y:
        return BR._err("pick two different quantities")
    with BR._conn() as c:
        batches, table, _, _ = _table(c, _ids(a.get("ids")), [k for k in (x, y, z) if k])
    if x not in table or y not in table or (z and z not in table):
        return BR._err("no such quantity")
    z = z if z not in (x, y) else None
    res = CR.pair(table[x], table[y], a.get("method") or "spearman", table[z] if z else None)
    pts = [{"id": b["id"], "name": b["name"], "imported": bool(b["origin"]), "experiment": b.get("experiment"), "x": table[x][b["id"]],
            "y": table[y][b["id"]], **({"z": table[z][b["id"]]} if z else {})} for b in batches]
    return jsonify(BR.B._finite({**res, "x": x, "y": y, "control": z, "points": pts,
                                 "min_n": CR.MIN_N, "few_n": CR.FEW_N}))


@bp.route("/api/analysis/ranking")
def analysis_ranking():
    """?ids=…&y=…&method=…&scope=core|all&keys=…: y against every other quantity (sake/correlation.py rank);
    core: the core quantities and the keys given, all: every quantity."""
    a = request.args
    y, extra = a.get("y"), _keys(a.get("keys"))
    if not y:
        return BR._err("pick the quantity (y)")
    scope = "all" if a.get("scope") == "all" else "core"
    with BR._conn() as c:
        batches, table, _, _ = _table(c, _ids(a.get("ids")), [*extra, y])
    if y not in table:
        return BR._err("no such quantity")
    core = {q.key for q in CAT.BATCH if q.core} | set(extra)
    keys = [k for k in table if scope == "all" or k in core]
    src = CAT.source(y)
    res = CR.rank(table, y, keys, a.get("method") or "spearman", lambda k: src if src and CAT.source(k) == src else None)
    return jsonify(BR.B._finite({**res, "scope": scope, "batches": len(batches),
                                 "sources": {k: CAT.SOURCES[k] for k in {r["linked"] for r in res["rows"]} if k in CAT.SOURCES}}))


def _day_rows(c, ids) -> list[dict]:
    """[{id, name, origin, rows}] of the started batches (rows of the analysis, from the cache)."""
    common = _commons(c)
    out = []
    for row in _started_rows(c, ids):
        e = _entry(c, row, common)
        out.append({"id": row["id"], "name": row["name"], "origin": _origin(e["batch"]), "rows": e["a"].get("rows") or []})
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
    keys = _keys(request.args.get("vars"))
    if len(keys) < 2:
        return BR._err("pick at least two quantities")
    if len(keys) > MAX_VARS:
        return BR._err(f"at most {MAX_VARS} quantities in one matrix")
    with BR._conn() as c:
        _, table, _, _ = _table(c, _ids(request.args.get("ids")), keys)
    keys = [k for k in keys if k in table]
    if len(keys) < 2:
        return BR._err("pick at least two quantities")
    return jsonify(BR.B._finite({**CR.matrix(table, keys, request.args.get("method") or "spearman"),
                                 "min_n": CR.MIN_N}))
