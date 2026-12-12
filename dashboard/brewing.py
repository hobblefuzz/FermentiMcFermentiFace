"""Recipe templates and sake batches: storage and HTTP API.

Stored in data/brewing.db (SQLite), separate from the high-volume telemetry.

  templates  named plans (shares in %), the starting point of a batch
  batches    a plan that is edited, then started: starting freezes the plan
             and its computed amounts (g / ml); status planned → running →
             finished
  batch_events  timeline of a batch (additions, measurements, notes);
             used from the next steps on

Endpoints (JSON):
  POST /api/sake/calc                 plan -> amounts (live preview)
  GET  /api/templates                 list
  POST /api/templates                 {name, plan}            create
  GET/PUT/DELETE /api/templates/<id>
  GET  /api/batches                   list
  POST /api/batches                   {name, template_id?}    create (planned)
  GET/PUT/DELETE /api/batches/<id>
  POST /api/batches/<id>/start        {ts?}  freeze plan, day 0 = ts (default now)
  POST /api/batches/<id>/finish       {ts?}
  POST /api/batches/<id>/reopen       finished -> running
  POST /api/batches/<id>/template     {name}  save the batch plan as a template
"""

from __future__ import annotations

import json
import os
import sqlite3
import time
from contextlib import contextmanager

from flask import Blueprint, jsonify, request

from sake import plan as P

bp = Blueprint("brewing", __name__)
DB = None   # set by init()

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


def init(data_dir: str):
    """Create the database and seed the default template once."""
    global DB
    DB = os.path.join(data_dir, "brewing.db")
    with _conn() as c:
        c.executescript(SCHEMA)
        if not c.execute("SELECT 1 FROM meta WHERE key='seeded'").fetchone():
            now = time.time()
            c.execute("INSERT INTO templates (name, plan, created, updated) VALUES (?,?,?,?)",
                      ("Sokujo standard", json.dumps(P.normalize(None)), now, now))
            c.execute("INSERT INTO meta VALUES ('seeded', '1')")
            c.execute("INSERT OR REPLACE INTO meta VALUES ('schema', '1')")


def _err(msg, code=400):
    return jsonify({"ok": False, "error": msg}), code


def _body():
    return request.get_json(force=True, silent=True) or {}


def _ts(v, default):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


# ------------------------------------------------------------------ calc
@bp.route("/api/sake/calc", methods=["POST"])
def calc():
    plan = P.normalize(_body().get("plan"))
    return jsonify({"plan": plan, "amounts": P.compute(plan)})


# ------------------------------------------------------------- templates
def _template(row, full=True):
    t = {"id": row["id"], "name": row["name"], "created": row["created"], "updated": row["updated"]}
    if full:
        t["plan"] = json.loads(row["plan"])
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


# --------------------------------------------------------------- batches
def _batch(row, full=True):
    b = {k: row[k] for k in ("id", "name", "template_id", "status", "created", "updated",
                             "started", "finished")}
    if full:
        b["plan"] = json.loads(row["plan"])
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
            now = time.time()
            cur = c.execute("INSERT INTO batches (name, template_id, plan, created, updated) "
                            "VALUES (?,?,?,?,?)",
                            (name, b.get("template_id"), json.dumps(P.normalize(plan)), now, now))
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
                plan = json.dumps(P.normalize(b["plan"]))
            c.execute("UPDATE batches SET name=?, plan=?, updated=? WHERE id=?",
                      (name, plan, time.time(), bid))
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
