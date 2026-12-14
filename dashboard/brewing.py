"""Recipe templates and sake batches: storage and HTTP API.

Stored in data/brewing.db (SQLite), separate from the high-volume telemetry.

  templates  named plans (shares in %), the starting point of a batch
  batches    a plan that is edited, then started: starting freezes the plan
             and its computed amounts (g / ml); status planned → running →
             finished
  batch_events  timeline of a batch: rice lots (also before the start),
             additions, measurements, notes, tasks done, pressing, dilution
  reference_curves  reference courses: Baumé and ABV per moromi day ± SD
             (sake/reference.py); a plan names one (plan.reference)
  meta       schema version, seeding flag, instrument settings, price list

Endpoints (JSON):
  POST /api/sake/calc                 plan -> amounts (live preview)
  GET  /api/templates                 list
  POST /api/templates                 {name, plan}            create
  GET/PUT/DELETE /api/templates/<id>
  GET  /api/references                list (with the templates / batches using each)
  POST /api/references                {name, note, baume_sd, abv_sd, points}, or
                                      {name, batch_id}: from a batch's measurements
  GET/PUT/DELETE /api/references/<id>
  GET  /api/batches                   list
  POST /api/batches                   {name, template_id?}    create (planned)
  GET/PUT/DELETE /api/batches/<id>
  POST /api/batches/<id>/start        {ts?}  freeze plan, day 0 = ts (default now)
  POST /api/batches/<id>/finish       {ts?}
  POST /api/batches/<id>/reopen       finished -> running
  POST /api/batches/<id>/template     {name}  save the batch plan as a template
  GET/POST /api/batches/<id>/events   {ts, kind, data, note, excluded}
  PUT/DELETE /api/batches/<id>/events/<eid>
  GET  /api/batches/<id>/analysis     rows, forecast, temperatures (sake/batch.py)
  POST /api/batches/<id>/preview      draft measurement -> its analysis row
  GET  /api/batches/<id>/lots         rice lots with net weights and gains
  PUT  /api/batches/<id>/rice         rice guide values + gain targets (any status)
  PUT  /api/batches/<id>/reference    {reference: id | null} (any status)
  GET  /api/batches/<id>/koji         koji lots with their fermenter run (chart,
                                      key figures), detected runs to link
  GET  /api/brewing/links             which batch a tracker / fermenter run feeds
  GET  /api/batches/<id>/schedule     tasks on the calendar (sake/schedule.py)
  PUT  /api/batches/<id>/tasks        the batch's tasks (any status)
  GET  /api/batches/<id>/yield        expected / pressed yield, dilution, costs
  GET  /api/batches/<id>/export.xlsx · export.csv (measurements) · schedule.ics
  POST /api/sake/rice                 draft rice lot -> net weights and gains
  GET/PUT /api/brewing/instruments    calibration defaults, flasks, tares
  GET/PUT /api/brewing/prices         price list for new batches (sake/costs.py)

PUT /api/batches/<id> also takes {settings: {tracker, brix_offset,
abv_offset, warning limits, moves, prices}}, editable in every state; moves =
schedule anchors moved by hand {stage | "press": unix time}; prices = the
batch's own price list (copied from the current one when it is created;
null = follow the current list).
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import time
from contextlib import contextmanager

from flask import Blueprint, Response, jsonify, request

from sake import batch as B
from sake import costs as C
from sake import export as X
from sake import koji as K
from sake import plan as P
from sake import reference as RF

bp = Blueprint("brewing", __name__)
DB = None        # set by init()
TEMPS = None     # (device, t0, t1) -> [(ts, °C)]: tracker temperatures, set by init()
DEVICES = None   # () -> [device ids]: known trackers, set by init()
RUNS = None      # () -> [{t0, t1, ongoing, steps}]: fermenter runs, set by init()
SERIES = None    # (t0, t1) -> ([(ts, core, chamber, rh, heater)], steps): fermenter log

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS templates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    plan TEXT NOT NULL,
    created REAL NOT NULL,
    updated REAL NOT NULL);
CREATE TABLE IF NOT EXISTS batches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    template_id INTEGER,
    status TEXT NOT NULL DEFAULT 'planned',
    plan TEXT NOT NULL,
    frozen TEXT,
    settings TEXT NOT NULL DEFAULT '{}',
    created REAL NOT NULL,
    updated REAL NOT NULL,
    started REAL,
    finished REAL);
CREATE TABLE IF NOT EXISTS batch_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id INTEGER NOT NULL REFERENCES batches(id) ON DELETE CASCADE,
    ts REAL NOT NULL,
    kind TEXT NOT NULL,
    data TEXT NOT NULL DEFAULT '{}',
    note TEXT NOT NULL DEFAULT '',
    excluded INTEGER NOT NULL DEFAULT 0,
    created REAL NOT NULL);
CREATE INDEX IF NOT EXISTS batch_events_batch ON batch_events(batch_id, ts);
CREATE TABLE IF NOT EXISTS reference_curves (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    data TEXT NOT NULL,
    created REAL NOT NULL,
    updated REAL NOT NULL);
"""


def _db():
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys = ON")
    return c


@contextmanager
def _conn():
    """Connection that commits on success, rolls back on error and always closes."""
    c = _db()
    try:
        with c:
            yield c
    finally:
        c.close()


def init(data_dir: str, temps=None, devices=None, runs=None, series=None):
    """Create / migrate the database and seed the default template once.

    temps, devices: access to the tracker log in the telemetry database;
    runs, series: the same for the fermenter log (koji runs).
    """
    global DB, TEMPS, DEVICES, RUNS, SERIES
    DB = os.path.join(data_dir, "brewing.db")
    TEMPS, DEVICES, RUNS, SERIES = temps, devices, runs, series
    with _conn() as c:
        c.executescript(SCHEMA)
        cols = {r["name"] for r in c.execute("PRAGMA table_info(batches)")}
        if "settings" not in cols:                       # schema 1 -> 2
            c.execute("ALTER TABLE batches ADD COLUMN settings TEXT NOT NULL DEFAULT '{}'")
        c.execute("INSERT OR REPLACE INTO meta VALUES ('schema', '3')")   # 3: reference_curves
        if not c.execute("SELECT 1 FROM meta WHERE key='seeded'").fetchone():
            now = time.time()
            c.execute("INSERT INTO templates (name, plan, created, updated) VALUES (?,?,?,?)",
                      ("Sokujo standard", json.dumps(P.normalize(None)), now, now))
            c.execute("INSERT INTO meta VALUES ('seeded', '1')")


def _err(msg, code=400):
    return jsonify({"ok": False, "error": msg}), code


def _body():
    return request.get_json(force=True, silent=True) or {}


def _ts(v, default):
    x = B.num(v)
    return default if x is None else x


# ----------------------------------------------------------- instruments
def _clean_instruments(d) -> dict:
    """Calibration defaults for new batches, pycnometer flasks and the tares
    (cloth, bowl, baskets, ...) used when weighing rice."""
    d = d if isinstance(d, dict) else {}
    flasks = []
    for f in d.get("flasks") or []:
        if not isinstance(f, dict):
            continue
        name = str(f.get("name") or "").strip()[:60]
        if name and name not in [x["name"] for x in flasks]:
            flasks.append({"name": name, "empty_g": B.num(f.get("empty_g")),
                           "water_g": B.num(f.get("water_g"))})
    tares = []
    for t in d.get("tares") or []:
        if not isinstance(t, dict):
            continue
        name = str(t.get("name") or "").strip()[:40]
        if name and name not in [x["name"] for x in tares]:
            tares.append({"name": name, "g": B.num(t.get("g"))})
    return {"brix_offset": B.offset(d.get("brix_offset")),
            "abv_offset": B.offset(d.get("abv_offset")), "flasks": flasks, "tares": tares}


def _instruments(c) -> dict:
    row = c.execute("SELECT value FROM meta WHERE key='instruments'").fetchone()
    return _clean_instruments(json.loads(row["value"]) if row else None)


@bp.route("/api/brewing/instruments", methods=["GET", "PUT"])
def instruments():
    with _conn() as c:
        if request.method == "PUT":
            c.execute("INSERT OR REPLACE INTO meta VALUES ('instruments', ?)",
                      (json.dumps(_clean_instruments(_body())),))
        return jsonify(_instruments(c))


def _prices(c) -> dict:
    row = c.execute("SELECT value FROM meta WHERE key='prices'").fetchone()
    return C.clean(json.loads(row["value"]) if row else None)


@bp.route("/api/brewing/prices", methods=["GET", "PUT"])
def prices():
    with _conn() as c:
        if request.method == "PUT":
            c.execute("INSERT OR REPLACE INTO meta VALUES ('prices', ?)", (json.dumps(C.clean(_body())),))
        return jsonify(_prices(c))


def _default_tracker() -> str:
    """The tracker a new batch takes its temperature from."""
    try:
        devs = list(DEVICES()) if DEVICES else []
    except Exception:
        devs = []
    if "moromi" in devs:
        return "moromi"
    return devs[0] if len(devs) == 1 else ""


# ------------------------------------------------------------------ calc
@bp.route("/api/sake/calc", methods=["POST"])
def calc():
    plan = P.normalize(_body().get("plan"))
    return jsonify({"plan": plan, "amounts": P.compute(plan)})


@bp.route("/api/sake/rice", methods=["POST"])
def rice_preview():
    b = _body()
    data = B.clean_data("rice", b.get("data"))
    return jsonify(B.lot({"ts": 0, "data": data}, B.rice_targets(P.normalize(b.get("plan")))))


# ------------------------------------------------------------- templates
def _template(row, full=True):
    t = {"id": row["id"], "name": row["name"], "created": row["created"], "updated": row["updated"]}
    if full:
        t["plan"] = P.normalize(json.loads(row["plan"]))
        t["amounts"] = P.compute(t["plan"])
    return t


@bp.route("/api/templates", methods=["GET", "POST"])
def templates():
    with _conn() as c:
        if request.method == "POST":
            b = _body()
            name = str(b.get("name") or "").strip()
            if not name:
                return _err("name missing")
            now = time.time()
            try:
                cur = c.execute("INSERT INTO templates (name, plan, created, updated) VALUES (?,?,?,?)",
                                (name, json.dumps(P.normalize(b.get("plan"))), now, now))
            except sqlite3.IntegrityError:
                return _err(f'a template named "{name}" already exists', 409)
            return jsonify(_template(c.execute("SELECT * FROM templates WHERE id=?",
                                               (cur.lastrowid,)).fetchone()))
        rows = c.execute("SELECT * FROM templates ORDER BY name COLLATE NOCASE").fetchall()
        return jsonify([_template(r, full=False) for r in rows])


@bp.route("/api/templates/<int:tid>", methods=["GET", "PUT", "DELETE"])
def template_item(tid):
    with _conn() as c:
        row = c.execute("SELECT * FROM templates WHERE id=?", (tid,)).fetchone()
        if not row:
            return _err("no such template", 404)
        if request.method == "DELETE":
            c.execute("DELETE FROM templates WHERE id=?", (tid,))
            return jsonify({"ok": True})
        if request.method == "PUT":
            b = _body()
            name = str(b.get("name") or row["name"]).strip()
            plan = P.normalize(b["plan"]) if "plan" in b else json.loads(row["plan"])
            try:
                c.execute("UPDATE templates SET name=?, plan=?, updated=? WHERE id=?",
                          (name, json.dumps(plan), time.time(), tid))
            except sqlite3.IntegrityError:
                return _err(f'a template named "{name}" already exists', 409)
            row = c.execute("SELECT * FROM templates WHERE id=?", (tid,)).fetchone()
        return jsonify(_template(row))


# ------------------------------------------------------------ references
def _ref_users(c) -> dict:
    """reference id -> {templates: [{id, name}], batches: [{id, name, status}]}"""
    out = {}
    for kind, sql in (("templates", "SELECT id, name, plan FROM templates"),
                      ("batches", "SELECT id, name, status, plan FROM batches")):
        for r in c.execute(sql):
            rid = P.ref_id(json.loads(r["plan"] or "{}").get("reference"))
            if rid:
                item = {"id": r["id"], "name": r["name"]}
                if kind == "batches":
                    item["status"] = r["status"]
                out.setdefault(rid, {"templates": [], "batches": []})[kind].append(item)
    return out


def _reference(row, users=None, full=True) -> dict:
    d = RF.clean(json.loads(row["data"] or "{}"))
    out = {"id": row["id"], "name": row["name"], "created": row["created"], "updated": row["updated"],
           "n": len(d["points"]), "span": RF.span(d),
           "used_by": (users or {}).get(row["id"], {"templates": [], "batches": []})}
    if full:
        out.update(note=d["note"], baume_sd=d["baume_sd"], abv_sd=d["abv_sd"], points=d["points"])
    return out


def _ref_for(c, plan) -> dict | None:
    """The reference course a plan names (sake/reference.py dict with id), or None."""
    rid = P.ref_id((plan or {}).get("reference"))
    row = c.execute("SELECT * FROM reference_curves WHERE id=?", (rid,)).fetchone() if rid else None
    if not row:
        return None
    return {**RF.clean({**json.loads(row["data"] or "{}"), "name": row["name"]}), "id": row["id"]}


def _ref_data(d: dict) -> str:
    x = RF.clean(d)
    return json.dumps({k: x[k] for k in ("note", "baume_sd", "abv_sd", "points")})


@bp.route("/api/references", methods=["GET", "POST"])
def references():
    with _conn() as c:
        if request.method == "POST":
            b = _body()
            name = str(b.get("name") or "").strip()[:60]
            if not name:
                return _err("name missing")
            if b.get("batch_id") is not None:              # from the measurements of a batch
                row = _get_batch(c, b["batch_id"])
                if not row:
                    return _err("no such batch", 404)
                if row["status"] == "planned":
                    return _err("the batch has no measurements yet", 409)
                rows = B.evaluate(_batch(row), _events(c, row["id"]))[1]
                ref = RF.from_rows(rows, name, f"From batch {row['name']}.")
                if not ref["points"]:
                    return _err("the batch has no valid measurements with a moromi day yet", 409)
            else:
                ref = RF.clean({**b, "name": name})
            now = time.time()
            try:
                cur = c.execute("INSERT INTO reference_curves (name, data, created, updated) VALUES (?,?,?,?)",
                                (name, _ref_data(ref), now, now))
            except sqlite3.IntegrityError:
                return _err(f'a reference named "{name}" already exists', 409)
            return jsonify(_reference(c.execute("SELECT * FROM reference_curves WHERE id=?",
                                                (cur.lastrowid,)).fetchone(), _ref_users(c)))
        users = _ref_users(c)
        rows = c.execute("SELECT * FROM reference_curves ORDER BY name COLLATE NOCASE").fetchall()
        return jsonify([_reference(r, users, full=False) for r in rows])


@bp.route("/api/references/<int:rid>", methods=["GET", "PUT", "DELETE"])
def reference_item(rid):
    with _conn() as c:
        row = c.execute("SELECT * FROM reference_curves WHERE id=?", (rid,)).fetchone()
        if not row:
            return _err("no such reference", 404)
        if request.method == "DELETE":                     # plans naming it fall back to none
            for table in ("templates", "batches"):
                for r in c.execute(f"SELECT id, plan FROM {table}").fetchall():
                    plan = json.loads(r["plan"] or "{}")
                    if P.ref_id(plan.get("reference")) == rid:
                        plan["reference"] = None
                        c.execute(f"UPDATE {table} SET plan=? WHERE id=?", (json.dumps(plan), r["id"]))
            c.execute("DELETE FROM reference_curves WHERE id=?", (rid,))
            return jsonify({"ok": True})
        if request.method == "PUT":
            b = _body()
            name = str(b.get("name") or row["name"]).strip()[:60]
            old = json.loads(row["data"] or "{}")
            data = _ref_data({**old, **{k: b[k] for k in ("note", "baume_sd", "abv_sd", "points") if k in b}})
            try:
                c.execute("UPDATE reference_curves SET name=?, data=?, updated=? WHERE id=?",
                          (name, data, time.time(), rid))
            except sqlite3.IntegrityError:
                return _err(f'a reference named "{name}" already exists', 409)
            row = c.execute("SELECT * FROM reference_curves WHERE id=?", (rid,)).fetchone()
        return jsonify(_reference(row, _ref_users(c)))


# --------------------------------------------------------------- batches
def _batch(row, full=True):
    b = {k: row[k] for k in ("id", "name", "template_id", "status", "created", "updated",
                             "started", "finished")}
    b["settings"] = B.clean_settings(json.loads(row["settings"] or "{}"))
    if full:
        b["plan"] = P.normalize(json.loads(row["plan"]))     # fills keys added later
        # A started batch shows the amounts frozen at its start.
        b["amounts"] = json.loads(row["frozen"]) if row["frozen"] else P.compute(b["plan"])
    return b


@bp.route("/api/batches", methods=["GET", "POST"])
def batches():
    with _conn() as c:
        if request.method == "POST":
            b = _body()
            plan = None
            if b.get("template_id") is not None:
                t = c.execute("SELECT * FROM templates WHERE id=?", (b["template_id"],)).fetchone()
                if not t:
                    return _err("no such template", 404)
                plan = json.loads(t["plan"])
            elif b.get("plan") is not None:
                plan = b["plan"]
            name = str(b.get("name") or "").strip() or time.strftime("%y%m%d")
            ins = _instruments(c)
            settings = B.clean_settings({"tracker": _default_tracker(),
                                         "brix_offset": ins["brix_offset"],
                                         "abv_offset": ins["abv_offset"],
                                         "prices": _prices(c)})
            now = time.time()
            cur = c.execute("INSERT INTO batches (name, template_id, plan, settings, created, updated) "
                            "VALUES (?,?,?,?,?,?)",
                            (name, b.get("template_id"), json.dumps(P.normalize(plan)),
                             json.dumps(settings), now, now))
            return jsonify(_batch(c.execute("SELECT * FROM batches WHERE id=?",
                                            (cur.lastrowid,)).fetchone()))
        rows = c.execute("SELECT * FROM batches ORDER BY "
                         "CASE status WHEN 'running' THEN 0 WHEN 'planned' THEN 1 ELSE 2 END, "
                         "COALESCE(started, created) DESC").fetchall()
        return jsonify([_batch(r, full=False) for r in rows])


def _get_batch(c, bid):
    return c.execute("SELECT * FROM batches WHERE id=?", (bid,)).fetchone()


@bp.route("/api/batches/<int:bid>", methods=["GET", "PUT", "DELETE"])
def batch_item(bid):
    with _conn() as c:
        row = _get_batch(c, bid)
        if not row:
            return _err("no such batch", 404)
        if request.method == "DELETE":
            c.execute("DELETE FROM batches WHERE id=?", (bid,))
            return jsonify({"ok": True})
        if request.method == "PUT":
            b = _body()
            name = str(b.get("name") or row["name"]).strip()
            plan = row["plan"]
            if "plan" in b:
                if row["status"] != "planned":
                    return _err("the plan of a started batch is frozen; log deviations instead", 409)
                new, old = P.normalize(b["plan"]), P.normalize(json.loads(row["plan"]))
                new["rice"] = old["rice"]                    # set via /rice
                # tasks are set via /tasks; follow renamed stages (same position)
                ren = {o["name"]: n["name"] for o, n in zip(old["stages"], new["stages"]) if o["name"] != n["name"]}
                new["tasks"] = P.normalize({**new, "tasks": [{**t, "anchor": ren.get(t["anchor"], t["anchor"])}
                                                             for t in old["tasks"]]})["tasks"]
                plan = json.dumps(new)
            settings = json.loads(row["settings"] or "{}")
            if "settings" in b:
                settings = B.clean_settings(b["settings"], base=settings)
            c.execute("UPDATE batches SET name=?, plan=?, settings=?, updated=? WHERE id=?",
                      (name, plan, json.dumps(settings), time.time(), bid))
            row = _get_batch(c, bid)
        return jsonify(_batch(row))


@bp.route("/api/batches/<int:bid>/<action>", methods=["POST"])
def batch_action(bid, action):
    with _conn() as c:
        row = _get_batch(c, bid)
        if not row:
            return _err("no such batch", 404)
        b, now = _body(), time.time()
        if action == "start":
            if row["status"] != "planned":
                return _err("batch already started", 409)
            plan = P.normalize(json.loads(row["plan"]))
            amounts = P.compute(plan)
            if amounts["problems"]:
                return _err("fix the plan first: " + "; ".join(amounts["problems"]))
            c.execute("UPDATE batches SET status='running', plan=?, frozen=?, started=?, updated=? "
                      "WHERE id=?", (json.dumps(plan), json.dumps(amounts), _ts(b.get("ts"), now),
                                     now, bid))
        elif action == "finish":
            if row["status"] != "running":
                return _err("only a running batch can be finished", 409)
            c.execute("UPDATE batches SET status='finished', finished=?, updated=? WHERE id=?",
                      (_ts(b.get("ts"), now), now, bid))
        elif action == "reopen":
            if row["status"] != "finished":
                return _err("only a finished batch can be reopened", 409)
            c.execute("UPDATE batches SET status='running', finished=NULL, updated=? WHERE id=?",
                      (now, bid))
        elif action == "template":
            name = str(b.get("name") or "").strip()
            if not name:
                return _err("name missing")
            try:
                cur = c.execute("INSERT INTO templates (name, plan, created, updated) "
                                "VALUES (?,?,?,?)", (name, row["plan"], now, now))
            except sqlite3.IntegrityError:
                return _err(f'a template named "{name}" already exists', 409)
            return jsonify(_template(c.execute("SELECT * FROM templates WHERE id=?",
                                               (cur.lastrowid,)).fetchone()))
        else:
            return _err("unknown action", 404)
        return jsonify(_batch(_get_batch(c, bid)))


# ---------------------------------------------------------------- events
def _event(row) -> dict:
    return {"id": row["id"], "ts": row["ts"], "kind": row["kind"],
            "data": json.loads(row["data"] or "{}"), "note": row["note"],
            "excluded": bool(row["excluded"]), "created": row["created"]}


def _events(c, bid) -> list[dict]:
    return [_event(r) for r in c.execute(
        "SELECT * FROM batch_events WHERE batch_id=? ORDER BY ts, id", (bid,))]


def _event_in(b: dict, old: dict | None = None):
    """Validated (ts, kind, data, note, excluded) from a request body, or an error text."""
    old = old or {}
    kind = str(b.get("kind") or old.get("kind") or "measurement")
    if kind not in B.EVENT_KINDS:
        return f"unknown kind {kind!r}"
    ts = _ts(b.get("ts"), old.get("ts") or time.time())
    data = B.clean_data(kind, b["data"] if "data" in b else old.get("data"))
    note = str(b["note"] if "note" in b else old.get("note") or "")[:2000]
    excluded = bool(b["excluded"] if "excluded" in b else old.get("excluded"))
    problem = B.check_event(kind, data, note)
    return problem or (ts, kind, data, note, excluded)


def _started(c, bid):
    """(batch dict, None) for a started batch, else (None, error response)."""
    row = _get_batch(c, bid)
    if not row:
        return None, _err("no such batch", 404)
    if row["status"] == "planned":
        return None, _err("start the batch first", 409)
    return _batch(row), None


@bp.route("/api/batches/<int:bid>/events", methods=["GET", "POST"])
def events(bid):
    with _conn() as c:
        if request.method == "GET":
            if not _get_batch(c, bid):
                return _err("no such batch", 404)
            return jsonify(_events(c, bid))
        row = _get_batch(c, bid)
        if not row:
            return _err("no such batch", 404)
        e = _event_in(_body())
        if isinstance(e, str):
            return _err(e)
        ts, kind, data, note, excluded = e
        if row["status"] == "planned" and kind not in B.EVENT_KINDS_BEFORE_START:
            return _err("start the batch first", 409)
        cur = c.execute("INSERT INTO batch_events (batch_id, ts, kind, data, note, excluded, created) "
                        "VALUES (?,?,?,?,?,?,?)",
                        (bid, ts, kind, json.dumps(data), note, int(excluded), time.time()))
        return jsonify(_event(c.execute("SELECT * FROM batch_events WHERE id=?",
                                        (cur.lastrowid,)).fetchone()))


@bp.route("/api/batches/<int:bid>/events/<int:eid>", methods=["PUT", "DELETE"])
def event_item(bid, eid):
    with _conn() as c:
        row = c.execute("SELECT * FROM batch_events WHERE id=? AND batch_id=?", (eid, bid)).fetchone()
        if not row:
            return _err("no such event", 404)
        if request.method == "DELETE":
            c.execute("DELETE FROM batch_events WHERE id=?", (eid,))
            return jsonify({"ok": True})
        e = _event_in(_body(), _event(row))
        if isinstance(e, str):
            return _err(e)
        ts, kind, data, note, excluded = e
        c.execute("UPDATE batch_events SET ts=?, kind=?, data=?, note=?, excluded=? WHERE id=?",
                  (ts, kind, json.dumps(data), note, int(excluded), eid))
        return jsonify(_event(c.execute("SELECT * FROM batch_events WHERE id=?", (eid,)).fetchone()))


def _tracker_temps(batch) -> list:
    dev = batch["settings"]["tracker"]
    if not (TEMPS and dev and batch["started"]):
        return []
    try:
        return list(TEMPS(dev, batch["started"], batch["finished"] or time.time()))
    except Exception as e:             # the batch view must not fail on the tracker log
        print("[brewing] tracker temps:", e)
        return []


@bp.route("/api/batches/<int:bid>/analysis")
def analysis(bid):
    with _conn() as c:
        batch, err = _started(c, bid)
        if err:
            return err
        evs, prices, ref = _events(c, bid), _prices(c), _ref_for(c, batch["plan"])
    return jsonify(B.analyze(batch, evs, _tracker_temps(batch), now=time.time(), prices=prices, reference=ref))


@bp.route("/api/batches/<int:bid>/yield")
def batch_yield(bid):
    with _conn() as c:
        row = _get_batch(c, bid)
        if not row:
            return _err("no such batch", 404)
        batch, evs, prices = _batch(row), _events(c, bid), _prices(c)
        ref = _ref_for(c, batch["plan"])
    if batch["started"]:                 # with the forecast's ABV
        an = B.analyze(batch, evs, _tracker_temps(batch), now=time.time(), prices=prices, reference=ref)
        return jsonify({"yield": an["yield"], "costs": an["costs"]})
    return jsonify(B._finite(B.production(batch, evs, prices)))


@bp.route("/api/batches/<int:bid>/preview", methods=["POST"])
def preview(bid):
    with _conn() as c:
        batch, err = _started(c, bid)
        if err:
            return err
        evs, ref = _events(c, bid), _ref_for(c, batch["plan"])
    b = _body()
    draft = {"id": B.num(b.get("id")), "ts": _ts(b.get("ts"), time.time()),
             "data": B.clean_data("measurement", b.get("data")), "note": "",
             "excluded": bool(b.get("excluded"))}
    return jsonify(B.preview(batch, evs, draft, ref))


@bp.route("/api/batches/<int:bid>/lots")
def batch_lots(bid):
    with _conn() as c:
        row = _get_batch(c, bid)
        if not row:
            return _err("no such batch", 404)
        evs = _events(c, bid)
    return jsonify(B.lots(_batch(row), evs))


@bp.route("/api/batches/<int:bid>/rice", methods=["PUT"])
def batch_rice(bid):
    """Rice targets are reference values, not amounts: they stay editable
    after the start, while the rest of the plan is frozen."""
    with _conn() as c:
        row = _get_batch(c, bid)
        if not row:
            return _err("no such batch", 404)
        plan = P.normalize(json.loads(row["plan"]))
        plan = P.normalize({**plan, "rice": {**plan["rice"], **(_body().get("rice") or {})}})
        c.execute("UPDATE batches SET plan=?, updated=? WHERE id=?", (json.dumps(plan), time.time(), bid))
        return jsonify(_batch(_get_batch(c, bid)))


@bp.route("/api/batches/<int:bid>/reference", methods=["PUT"])
def batch_reference(bid):
    """The reference course is a yardstick, not an amount: it can be changed
    after the start, while the rest of the plan is frozen."""
    with _conn() as c:
        row = _get_batch(c, bid)
        if not row:
            return _err("no such batch", 404)
        rid = P.ref_id(_body().get("reference"))
        if rid and not c.execute("SELECT 1 FROM reference_curves WHERE id=?", (rid,)).fetchone():
            return _err("no such reference", 404)
        plan = P.normalize({**json.loads(row["plan"]), "reference": rid})
        c.execute("UPDATE batches SET plan=?, updated=? WHERE id=?", (json.dumps(plan), time.time(), bid))
        return jsonify(_batch(_get_batch(c, bid)))


# ------------------------------------------------------------------ links
def _runs() -> list:
    try:
        return list(RUNS()) if RUNS else []
    except Exception as e:             # the batch view must not fail on the fermenter log
        print("[brewing] fermenter runs:", e)
        return []


def _koji_links(c) -> list[dict]:
    """Every koji lot linked to a fermenter run: [{batch_id, batch, lot_id, lot, link}]."""
    out = []
    for r in c.execute("SELECT e.id, e.data, b.id AS bid, b.name FROM batch_events e "
                       "JOIN batches b ON b.id = e.batch_id WHERE e.kind='rice'"):
        d = json.loads(r["data"] or "{}")
        lnk = K.link(d.get("run")) if d.get("kind") == "koji" else None
        if lnk:
            out.append({"batch_id": r["bid"], "batch": r["name"], "lot_id": r["id"],
                        "lot": d.get("name") or "", "link": lnk})
    return out


@bp.route("/api/batches/<int:bid>/koji")
def batch_koji(bid):
    """The koji lots of a batch with their run: key figures, chart data, and a
    suggestion for lots not linked yet."""
    with _conn() as c:
        row = _get_batch(c, bid)
        if not row:
            return _err("no such batch", 404)
        return jsonify(_koji(c, _batch(row), _events(c, bid)))


def _koji(c, batch, evs) -> dict:
    now = time.time()
    lots = [x for x in B.lots(batch, evs) if x["kind"] == "koji"]
    links = _koji_links(c)
    runs = _runs()
    for r in runs:                                      # who already uses a run
        r["lots"] = [{"batch_id": l["batch_id"], "batch": l["batch"], "lot_id": l["lot_id"], "lot": l["lot"]}
                     for l in links if r["t0"] - 60 <= l["link"]["t0"] <= r["t1"]]
    taken = {r["t0"] for r in runs if r["lots"]}
    out = []
    for x in lots:
        item = {"id": x["id"], "name": x["name"], "ts": x["ts"], "link": None, "run": None, "suggest": None}
        lnk = K.link(x.get("run"))
        if lnk:
            t0, t1, ongoing = K.resolve(lnk, runs, now)
            try:
                series, steps = SERIES(t0, t1) if SERIES else ([], [])
            except Exception as e:
                print("[brewing] fermenter series:", e)
                series, steps = [], []
            item["link"] = lnk
            item["run"] = {"t0": t0, "t1": t1, "ongoing": ongoing, "steps": steps,
                           "stats": K.stats(series, t0, t1),
                           "series": [[round(v, 3) if v is not None else None for v in p] for p in series]}
        else:
            s = K.suggest(x["ts"], runs, taken)
            item["suggest"] = s["t0"] if s else None
        out.append(item)
    return {"lots": out, "runs": runs}


@bp.route("/api/brewing/links")
def links():
    """Reverse links for the device views: batches fed by a tracker (time
    window = start .. finish or now) and koji lots linked to fermenter runs."""
    now = time.time()
    with _conn() as c:
        trackers = {}
        for r in c.execute("SELECT * FROM batches WHERE started IS NOT NULL ORDER BY started"):
            dev = B.clean_settings(json.loads(r["settings"] or "{}"))["tracker"]
            if dev:
                trackers.setdefault(dev, []).append({"batch_id": r["id"], "batch": r["name"], "status": r["status"],
                                                     "t0": r["started"], "t1": r["finished"] or now})
        koji = _koji_links(c)
    runs = _runs() if any(l["link"]["t1"] is None for l in koji) else []
    for l in koji:
        l["t0"], l["t1"], l["ongoing"] = K.resolve(l.pop("link"), runs, now)
    return jsonify({"trackers": trackers, "koji": koji})


# ------------------------------------------------------------------ schedule + export
@bp.route("/api/batches/<int:bid>/schedule")
def batch_schedule(bid):
    with _conn() as c:
        row = _get_batch(c, bid)
        if not row:
            return _err("no such batch", 404)
        return jsonify(B.schedule(_batch(row), _events(c, bid)))


@bp.route("/api/batches/<int:bid>/tasks", methods=["PUT"])
def batch_tasks(bid):
    """Tasks are guidance, not amounts: editable in every state."""
    with _conn() as c:
        row = _get_batch(c, bid)
        if not row:
            return _err("no such batch", 404)
        plan = P.normalize({**json.loads(row["plan"]), "tasks": _body().get("tasks") or []})
        c.execute("UPDATE batches SET plan=?, updated=? WHERE id=?", (json.dumps(plan), time.time(), bid))
        return jsonify(_batch(_get_batch(c, bid)))


def _export_parts(bid):
    with _conn() as c:
        row = _get_batch(c, bid)
        if not row:
            return None
        batch, evs, prices = _batch(row), _events(c, bid), _prices(c)
        koji, ref = _koji(c, batch, evs)["lots"], _ref_for(c, batch["plan"])
    an = (B.analyze(batch, evs, _tracker_temps(batch), now=time.time(), prices=prices, reference=ref)
          if batch["started"] else None)
    prod = an if an else B._finite(B.production(batch, evs, prices))
    return batch, an, B.lots(batch, evs), B.schedule(batch, evs), koji, prod


def _fname(batch, ext):
    return (re.sub(r"[^A-Za-z0-9._-]+", "_", batch["name"]).strip("_") or f"batch{batch['id']}") + ext


@bp.route("/api/batches/<int:bid>/export.<fmt>")
def batch_export(bid, fmt):
    if fmt not in ("xlsx", "csv"):
        return _err("unknown format", 404)
    parts = _export_parts(bid)
    if not parts:
        return _err("no such batch", 404)
    batch, an, lots, sched, koji, prod = parts
    if fmt == "csv":
        return Response(X.measurements_csv(an), mimetype="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f"attachment; filename={_fname(batch, '_measurements.csv')}"})
    return Response(X.workbook(batch, an, lots, sched, koji, prod),
                    mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f"attachment; filename={_fname(batch, '.xlsx')}"})


@bp.route("/api/batches/<int:bid>/schedule.ics")
def batch_ics(bid):
    with _conn() as c:
        row = _get_batch(c, bid)
        if not row:
            return _err("no such batch", 404)
        batch, evs = _batch(row), _events(c, bid)
    if not batch["started"]:
        return _err("start the batch first: the calendar needs day 0", 409)
    return Response(X.ics(batch, B.schedule(batch, evs), time.time()), mimetype="text/calendar; charset=utf-8",
                    headers={"Content-Disposition": f"attachment; filename={_fname(batch, '_schedule.ics')}"})
