"""Change log: the audit log of brewing.db made readable, with filters and
export, for the traceability and the documentation of changes (System →
Change log), and the history of one batch (its History box).

Each audit row (brewing._audit_triggers: who, when, table, record, action,
old and new row) becomes: the area (batches, templates & references,
water, inventory, sensory, lab, settings, users), what the record is
("measurement", "lot", "account" …), its name, the batch it belongs to and
the fields that changed (old → new; nested JSON as "data.brix"; plans by
their parts). Password hashes are never in the audit log (brewing.SECRET).
Records from before the accounts have no who ("–").

Endpoints:
  GET /api/changes               admin: newest first; ?who= (a login, also its
                                 tokens; "-": none), ?since= &until= (unix
                                 time), ?area=, ?table= &id= (one record),
                                 ?batch=, ?q= (text in the record or who),
                                 ?before= (id, paging), ?limit= (200, ≤5000)
  GET /api/changes.<csv|xlsx>    the same as a file, one row per changed
                                 field (up to 50 000 changes)
  GET /api/activity.<csv|xlsx>   admin: the activity log (activity.py) as a file,
                                 with the filters of /api/activity
  GET /api/batches/<id>/history  every role: the changes of a batch: the batch,
                                 its entries, imported logs, lab records and
                                 product lots; ?before= ?limit= (50)
CSV: ';' with decimal comma (German Excel); ?point=1: ',' and decimal point.
"""

from __future__ import annotations

import datetime as dt
import json
import time

from flask import Blueprint, Response, jsonify, request

import brewing as BR
import trace_api as TA
from sake import xlsx as XL

bp = Blueprint("changelog", __name__)

AREAS = {"batches": ("batches", "batch_events", "snapshots"),
         "recipes": ("templates", "reference_curves"),
         "water": ("water_sources", "water_profiles"),
         "inventory": ("partners", "inv_items", "inv_lots", "inv_moves"),
         "sensory": ("sakes", "sake_tastings"),
         "lab": ("lab_records",),
         "settings": ("meta",),
         "users": ("users",)}
AREA_LABEL = {"batches": "Batches", "recipes": "Templates & references", "water": "Water", "inventory": "Inventory",
              "sensory": "Sensory", "lab": "Lab", "settings": "Settings", "users": "Users"}
AREA_OF = {t: a for a, ts in AREAS.items() for t in ts}
WHAT = {"batches": "batch", "batch_events": "entry", "snapshots": "imported log", "templates": "template",
        "reference_curves": "reference course", "water_sources": "water source", "water_profiles": "water profile",
        "partners": "partner", "inv_items": "item", "inv_lots": "lot", "inv_moves": "stock movement",
        "sakes": "sake", "sake_tastings": "tasting", "lab_records": "lab record", "meta": "setting",
        "users": "account"}
KIND = {"measurement": "measurement", "note": "note", "rice": "rice / koji lot", "addition": "addition",
        "task": "task done", "press": "pressing", "dilution": "dilution", "step": "step", "analysis": "analysis",
        "tasting": "tasting", "consume": "consumables"}
LAB = {"pasteur": "pasteurisation", "titration": "titration", "naoh_factor": "NaOH factor",
       "ethanol_blank": "ethanol blank"}
ACTION = {"insert": "added", "update": "changed", "delete": "deleted", "restore": "restored", "purge": "removed"}
HIDE = {"id", "uid", "created", "updated", "created_by", "updated_by", "deleted"}
WHOLE = {"frozen"}                                  # compared as a whole: the amounts frozen at the start
TIMES = {"ts", "started", "finished", "received", "last_login"}
IN_BATCH = ("batch_events", "snapshots", "lab_records", "inv_lots", "inv_moves")
HISTORY = ("batch_events", "snapshots", "lab_records", "inv_lots")   # bookings: with their entries
MAX_FILE = 50000
MAX_SHOW = 160                                      # characters of a value
MAX_NEW = 14                                        # fields listed for a new record


# ------------------------------------------------------------------ reading
def _when(ts) -> str:
    try:
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts)) if ts else ""
    except (OverflowError, ValueError, OSError):       # no date
        return str(ts)


def _show(k: str, v) -> str:
    if v is None or v == "":
        return ""
    if k.split(".")[-1] in TIMES and isinstance(v, (int, float)) and v > 1e8:
        return _when(v)
    if isinstance(v, (dict, list)):
        s = json.dumps(v, ensure_ascii=False, separators=(", ", ": "))
    elif isinstance(v, float):
        s = f"{v:.6g}"
    else:
        s = str(v)
    return s if len(s) <= MAX_SHOW else s[:MAX_SHOW - 1] + "…"


def _flat(v, key: str, depth: int, out: dict):
    """Nested JSON as "data.brix"; deeper than two levels (and lists) as a whole."""
    if isinstance(v, dict) and depth < 2 and key not in WHOLE:
        for k, x in v.items():
            if depth == 0 and k in HIDE:
                continue
            _flat(x, f"{key}.{k}" if key else k, depth + 1, out)
    elif key:
        out[key] = v


def changes(old, new, action: str) -> list[dict]:
    """[{field, old, new}] of a change; a new record: its filled fields."""
    a, b = {}, {}
    _flat(old or {}, "", 0, a)
    _flat(new or {}, "", 0, b)
    if action in ("delete", "restore", "purge"):
        return []
    out = []
    for k in dict.fromkeys([*a, *b]):
        if a.get(k) == b.get(k):
            continue
        if action == "insert" and (b.get(k) in (None, "", 0, [], {}) or k.startswith(("plan.", "frozen"))
                                   or k == "kind" or k.endswith("_id")):     # in what / label / batch already
            continue
        if k in WHOLE:
            out.append({"field": k, "old": "…" if a.get(k) else "", "new": "…" if b.get(k) else ""})
            continue
        o, n = _show(k, a.get(k)), _show(k, b.get(k))
        if o != n:
            out.append({"field": k, "old": o, "new": n})
    if action == "insert" and len(out) > MAX_NEW:
        out = out[:MAX_NEW] + [{"field": "…", "old": "", "new": f"{len(out) - MAX_NEW} more"}]
    return out


def _names(c) -> dict:
    """Names of the records other records point to."""
    q = lambda sql: {r[0]: r[1] for r in c.execute(sql)}
    return {"batches": q("SELECT id, name FROM batches"), "sakes": q("SELECT id, name FROM sakes"),
            "inv_items": q("SELECT id, name FROM inv_items"),
            "inv_lots": q("SELECT l.id, i.name || CASE WHEN l.code <> '' THEN ' · ' || l.code ELSE '' END "
                          "FROM inv_lots l LEFT JOIN inv_items i ON i.id = l.item_id")}


def describe(r, names: dict) -> dict:
    """An audit row for people."""
    t, act = r["tbl"], r["action"]
    old = json.loads(r["old"]) if r["old"] else None
    new = json.loads(r["new"]) if r["new"] else None
    rec = new or old or {}
    what, label = WHAT.get(t, t), rec.get("name") or rec.get("login") or ""
    if t == "batch_events":
        what = KIND.get(rec.get("kind"), rec.get("kind") or "entry")
    elif t == "lab_records":
        what = LAB.get(rec.get("kind"), rec.get("kind") or "lab record")
    elif t == "inv_moves":
        what = f"stock movement ({rec.get('kind') or '?'})"
        label = names["inv_lots"].get(rec.get("lot_id")) or ""
    elif t == "inv_lots":
        label = names["inv_lots"].get(r["row_id"]) or rec.get("code") or ""
    elif t == "sake_tastings":
        label = names["sakes"].get(rec.get("sake_id")) or ""
    elif t == "meta":
        label = rec.get("key") or ""
    elif t == "users":
        label = f"{rec.get('name') or ''} ({rec.get('login') or ''})"
    elif t == "snapshots":                           # logs brought along by an import: named, not listed
        data = rec.get("data") if isinstance(rec.get("data"), dict) else {}
        label = data.get("device") or rec.get("kind") or ""
    bid = r["row_id"] if t == "batches" else rec.get("batch_id") if t in IN_BATCH else None
    if t == "batches":
        label = rec.get("name") or names["batches"].get(bid) or ""
    return {"id": r["id"], "ts": r["ts"], "who": r["who"], "area": AREA_OF.get(t, ""),
            "area_label": AREA_LABEL.get(AREA_OF.get(t), ""), "table": t, "row_id": r["row_id"], "what": what,
            "label": label, "batch_id": bid, "batch": names["batches"].get(bid) if bid else None,
            "action": act, "action_label": ACTION.get(act, act),
            "changes": [] if t == "snapshots" else changes(old, new, act)}


def _batch_scope(bid: int, tables=IN_BATCH) -> tuple[str, list]:
    q = ",".join("?" * len(tables))
    return (f"((tbl='batches' AND row_id=?) OR (tbl IN ({q}) AND "
            "COALESCE(json_extract(new, '$.batch_id'), json_extract(old, '$.batch_id'))=?))", [bid, *tables, bid])


def _query(a, limit_max: int):
    """(sql, args) of the audit rows for the filters in a (request.args)."""
    where, args = [], []
    who = (a.get("who") or "").strip()
    if who == "-":
        where.append("who IS NULL")
    elif who:
        where.append("(who=? OR who LIKE ?)")
        args += [who, who + " (token %"]
    for k, op in (("since", ">="), ("until", "<"), ("before", "<")):
        if a.get(k):
            where.append(f"{'id' if k == 'before' else 'ts'} {op} ?")
            args.append(float(a[k]))
    if a.get("area"):
        tables = AREAS.get(a["area"], ())
        where.append(f"tbl IN ({','.join('?' * len(tables))})" if tables else "0")
        args += tables
    if a.get("table"):
        where.append("tbl=?")
        args.append(a["table"])
    if a.get("id"):
        where.append("row_id=?")
        args.append(int(a["id"]))
    if a.get("batch"):
        s, x = _batch_scope(int(a["batch"]))
        where.append(s)
        args += x
    if a.get("q"):
        where.append("(old LIKE ? OR new LIKE ? OR who LIKE ?)")
        args += [f"%{a['q']}%"] * 3
    limit = max(1, min(int(a.get("limit") or 200), limit_max))
    sql = "SELECT * FROM audit" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY id DESC LIMIT ?"
    return sql, (*args, limit)


def _rows(limit_max: int):
    sql, args = _query(request.args, limit_max)
    with BR._conn() as c:
        names = _names(c)
        return [describe(r, names) for r in c.execute(sql, args).fetchall()]


def _bad():
    return jsonify({"error": "since, until, before, id, batch and limit are numbers"}), 400


@bp.route("/api/changes")
def changes_list():
    try:
        return jsonify(_rows(5000))
    except ValueError:
        return _bad()


@BR.bp.route("/api/batches/<int:bid>/history")
def batch_history(bid):
    """The changes of a batch, newest first (every role: the batch page)."""
    try:
        before = float(request.args.get("before") or 0)
        limit = max(1, min(int(request.args.get("limit") or 50), 500))
    except ValueError:
        return _bad()
    s, args = _batch_scope(bid, HISTORY)
    sql = f"SELECT * FROM audit WHERE {s}" + (" AND id < ?" if before else "") + " ORDER BY id DESC LIMIT ?"
    with BR._conn() as c:
        if not c.execute("SELECT 1 FROM batches WHERE id=?", (bid,)).fetchone():
            return BR._err("no such batch", 404)
        names = _names(c)
        rows = [describe(r, names) for r in c.execute(sql, (*args, *([before] if before else []), limit))]
    return jsonify(rows)


# ------------------------------------------------------------------ files
def _file(fmt: str, name: str, header: list, rows: list[list], sheet: str):
    if fmt == "xlsx":
        out = [[dt.datetime.fromtimestamp(v) if i == 0 and isinstance(v, (int, float)) else v
                for i, v in enumerate(r)] for r in rows]
        return Response(XL.write([(sheet, [header, *out])]), mimetype=TA.XLSX,
                        headers={"Content-Disposition": f"attachment; filename={name}.xlsx"})
    point = request.args.get("point") in ("1", "true")
    out = [[time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(v)) if i == 0 and isinstance(v, (int, float)) else v
            for i, v in enumerate(r)] for r in rows]
    return Response(TA._csv([header, *out], point), mimetype="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f"attachment; filename={name}.csv"})


def _stamp() -> str:
    return time.strftime("%Y%m%d-%H%M")


@bp.route("/api/changes.<fmt>")
def changes_file(fmt):
    if fmt not in ("csv", "xlsx"):
        return BR._err("unknown format", 404)
    try:
        rows = _rows(MAX_FILE)
    except ValueError:
        return _bad()
    out = []
    for x in rows:
        base = [x["ts"], x["who"] or "–", x["area_label"], x["what"], x["label"], x["batch"] or "",
                x["action_label"]]
        tail = [x["table"], x["row_id"], x["id"]]
        for ch in x["changes"] or [{"field": "", "old": "", "new": ""}]:
            out.append([*base, ch["field"], ch["old"], ch["new"], *tail])
    header = ["Time", "Who", "Area", "Record type", "Record", "Batch", "Action", "Field", "Old value", "New value",
              "Table", "Record id", "Change id"]
    return _file(fmt, f"changes-{_stamp()}", header, out, "Changes")


@bp.route("/api/activity.<fmt>")
def activity_file(fmt):
    if fmt not in ("csv", "xlsx"):
        return BR._err("unknown format", 404)
    import activity
    try:
        sql, args = activity.query(request.args, MAX_FILE)
    except ValueError:
        return _bad()
    with BR._conn() as c:
        rows = c.execute(sql, args).fetchall()
    out = [[r["ts"], r["who"] or "–", r["via"], r["ip"], r["method"], r["path"], r["status"], r["action"],
            r["detail"]] for r in rows]
    header = ["Time", "Who", "Via", "Address", "Method", "Path", "Status", "Action", "Request"]
    return _file(fmt, f"activity-{_stamp()}", header, out, "Activity")
