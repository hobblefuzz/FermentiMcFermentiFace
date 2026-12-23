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
  meta       schema version, seeding flag, instrument settings, currency
  water_sources, water_profiles  brewing-water library (sake/water.py, schema 5):
             analyses of waters, target profiles with must / should limits;
             since schema 8 the waters are inventory items (category water),
             water_sources is kept as it was, no longer used
  snapshots  log data an imported batch brought along (schema 6): its tracker
             temperatures, the fermenter runs of its koji lots
  users      user accounts (schema 16, auth.py): login, name, role, password hash
  audit      append-only change log of all tables above (schema 4)
  activity   append-only log of every action through the API (schema 16,
             activity.py): who, when, what, also what lies outside this
             database (settings, device commands, logins)

Schema 4: every record has a uid (UUID, stable across databases), created_by /
updated_by (the login of the account, auth.py; NULL before accounts) and deleted (soft delete:
deleting hides a record). Triggers log each insert, update and delete into
audit with the old and new row. init() migrates older databases in numbered
steps after a backup copy (brewing.db.schemaN-<time>.bak); a database newer
than this code is opened read-only.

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
  GET  /api/batches/<id>/export.json  the batch to import elsewhere (exchange file, below)
  GET  /api/templates/<id>/export.json · /api/templates/export.json (all)
  POST /api/import                    exchange file -> new templates / batches; ?dry=1 only reports
  GET  /api/schedule.ics       open tasks of all running batches as one calendar
  POST /api/sake/rice                 draft rice lot -> net weights and gains
  GET/PUT /api/brewing/instruments    calibration defaults, flasks, tares, titration setup
  POST /api/calc/quick                a sample without a batch: SG, Baumé, SMV, ABV, extract, san-do
  POST /api/calc/blend                {components, targets}: blend sake and water, open volumes solved
  GET  /api/calc/sources              pressed / analysed batches: tank volume, latest sake analysis
  GET  /api/brewing/status            schema version, read-only state
  GET  /api/brewing/audit             raw change log: ?table=&id=, ?batch=, ?limit= (accounts: admin only;
                                      readable: changelog.py)
  GET  /api/water                     values, sources (the inventory's water items), profiles
                                      (built-in + own), salts (with their inventory items), settings
  POST /api/water/profiles            create ({name, from: key | id} copies a profile)
  GET/PUT/DELETE /api/water/profiles/<id>
  PUT  /api/water/settings            {salts selected, profile, order (priority), strength}
  POST /api/water/calc                best and cheapest blend, or a manual blend evaluated
  POST /api/water/apply               blend -> plan.water + salt additions of a template / planned batch

PUT /api/batches/<id> also takes {settings: {tracker, brix_offset,
abv_offset, warning limits, moves}}, editable in every state; moves =
stages of the schedule moved by hand {stage: unix time}. The costs of a
batch come from the inventory (sake/costs.py).
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import pathlib
import re
import sqlite3
import time
import uuid
from contextlib import contextmanager

from flask import Blueprint, Response, g, has_request_context, jsonify, request

import prefs
import version

from sake import batch as B
from sake import calc as CALC
from sake import costs as C
from sake import export as X
from sake import inventory as INV
from sake import koji as K
from sake import plan as P
from sake import reference as RF
from sake import schedule as S
from sake import water as W

bp = Blueprint("brewing", __name__)
DB = None        # set by init()
READONLY = None  # error text when brewing.db is newer than this code: nothing is written then
BUSY_S = 15      # how long a request waits for one that is writing
TEMPS = None    # (device, t0, t1) -> [(ts, °C)]: tracker temperatures, set by init()
DEVICES = None   # () -> [device ids]: known trackers, set by init()
RUNS = None      # () -> [{t0, t1, ongoing, steps}]: fermenter runs, set by init()
SERIES = None    # (t0, t1) -> ([(ts, core, chamber, rh, heater)], steps): fermenter log

SCHEMA_VERSION = 16

# Baseline = the layout of schema 3. init() creates it for a new database and
# then applies the numbered migrations (MIGRATIONS) up to SCHEMA_VERSION, so a
# new and a migrated database end up identical.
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

RECORDS = ("templates", "batches", "batch_events", "reference_curves",    # tables with uid / who / deleted
           "water_sources", "water_profiles", "snapshots", "partners", "inv_items", "inv_lots", "inv_moves",
           "sakes", "sake_tastings", "lab_records")
AUDITED = RECORDS + ("meta", "users")
SECRET = {"users": ("pw", "session_v", "last_login")}                    # never in the audit log
JSON_COLS = {"plan", "frozen", "settings", "data", "value"}               # logged as JSON, not as text
NOW = "((julianday('now') - 2440587.5) * 86400.0)"                       # unix time in SQL
LIVE = "deleted IS NULL"                                                 # records not deleted


def _m4(c):
    """Schema 4: global ids, who-fields, soft delete, audit log.

    uid          UUID per record; stays the same when records move between
                 databases (app, dashboard, export / import)
    created_by, updated_by  who wrote the record (NULL until there are user profiles)
    deleted      time of deletion: deleting hides a record, it is not removed
    audit        append-only log of every change (triggers, see _audit_triggers)
    """
    # Names stay unique among the records not deleted. SQLite cannot drop the
    # UNIQUE constraint, so the two tables that have one are rebuilt.
    for t, col in (("templates", "plan"), ("reference_curves", "data")):
        seq = c.execute("SELECT seq FROM sqlite_sequence WHERE name=?", (t,)).fetchone()
        c.execute(f"CREATE TABLE {t}_v4 (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, "
                  f"{col} TEXT NOT NULL, created REAL NOT NULL, updated REAL NOT NULL)")
        c.execute(f"INSERT INTO {t}_v4 (id, name, {col}, created, updated) "
                  f"SELECT id, name, {col}, created, updated FROM {t}")
        c.execute(f"DROP TABLE {t}")
        c.execute(f"ALTER TABLE {t}_v4 RENAME TO {t}")
        if seq:                                  # ids of records deleted earlier are not reused
            if not c.execute("UPDATE sqlite_sequence SET seq=MAX(seq, ?) WHERE name=?", (seq[0], t)).rowcount:
                c.execute("INSERT INTO sqlite_sequence (name, seq) VALUES (?, ?)", (t, seq[0]))
    for t in ("templates", "batches", "batch_events", "reference_curves"):
        for col in ("uid TEXT", "created_by TEXT", "updated_by TEXT", "deleted REAL"):
            c.execute(f"ALTER TABLE {t} ADD COLUMN {col}")
        for (rid,) in c.execute(f"SELECT id FROM {t}").fetchall():
            c.execute(f"UPDATE {t} SET uid=? WHERE id=?", (_uid(), rid))
        c.execute(f"CREATE UNIQUE INDEX {t}_uid ON {t}(uid)")
    c.execute("ALTER TABLE batch_events ADD COLUMN updated REAL")
    c.execute("UPDATE batch_events SET updated=created")
    for t in ("templates", "reference_curves"):
        c.execute(f"CREATE UNIQUE INDEX {t}_name ON {t}(name) WHERE {LIVE}")
    c.execute("ALTER TABLE meta ADD COLUMN updated REAL")
    c.execute("ALTER TABLE meta ADD COLUMN updated_by TEXT")
    c.execute("""CREATE TABLE audit (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ts REAL NOT NULL,
        who TEXT,
        tbl TEXT NOT NULL,
        row_id INTEGER NOT NULL,
        uid TEXT,
        action TEXT NOT NULL,
        old TEXT,
        new TEXT)""")
    c.execute("CREATE INDEX audit_row ON audit(tbl, row_id)")
    for op in ("UPDATE", "DELETE"):
        c.execute(f"CREATE TRIGGER audit_no_{op.lower()} BEFORE {op} ON audit "
                  "BEGIN SELECT RAISE(ABORT, 'the audit log is append-only'); END")


def _m5(c):
    """Schema 5: the brewing-water library (sake/water.py): water sources
    (analyses) and target profiles; data = their JSON."""
    for t in ("water_sources", "water_profiles"):
        c.execute(f"CREATE TABLE {t} (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, "
                  "data TEXT NOT NULL, created REAL NOT NULL, updated REAL NOT NULL, uid TEXT, "
                  "created_by TEXT, updated_by TEXT, deleted REAL)")
        c.execute(f"CREATE UNIQUE INDEX {t}_uid ON {t}(uid)")
        c.execute(f"CREATE UNIQUE INDEX {t}_name ON {t}(name) WHERE {LIVE}")


def _m6(c):
    """Schema 6: log data an imported batch brought along (exchange file):
    kind 'tracker' = its tracker temperatures {device, temps: [[ts, °C]]};
    kind 'koji' = the fermenter run of a koji lot (event_id) {t0, t1, steps,
    series}. The batch shows them in place of the local logs."""
    c.execute("CREATE TABLE snapshots (id INTEGER PRIMARY KEY AUTOINCREMENT, "
              "batch_id INTEGER NOT NULL REFERENCES batches(id) ON DELETE CASCADE, "
              "event_id INTEGER REFERENCES batch_events(id) ON DELETE CASCADE, kind TEXT NOT NULL, "
              "data TEXT NOT NULL, created REAL NOT NULL, updated REAL NOT NULL, uid TEXT, "
              "created_by TEXT, updated_by TEXT, deleted REAL)")
    c.execute("CREATE UNIQUE INDEX snapshots_uid ON snapshots(uid)")
    c.execute("CREATE INDEX snapshots_batch ON snapshots(batch_id)")


def _m7(c):
    """Schema 7: inventory (sake/inventory.py, routes in inventory_api.py).

    partners   manufacturers, suppliers, buyers {roles, contact, note}
    inv_items  what is kept in stock: category, unit, minimum, default price,
               manufacturer / usual supplier, category fields (data)
    inv_lots   one delivery each (origin 'purchase'), or later one production
               run ('production' with batch_id / event_id, e.g. koji, sake)
    inv_moves  stock changes of a lot (receipt, use, produce, out, correct,
               discard); batch_id / event_id: the batch event that caused it,
               partner_id: e.g. the buyer
    No cascades: records are only hidden (deleted), never removed, so the
    links of a trace stay."""
    rec = "created REAL NOT NULL, updated REAL NOT NULL, uid TEXT, created_by TEXT, updated_by TEXT, deleted REAL"
    c.execute(f"CREATE TABLE partners (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, "
              f"data TEXT NOT NULL DEFAULT '{{}}', {rec})")
    c.execute(f"CREATE UNIQUE INDEX partners_name ON partners(name) WHERE {LIVE}")
    c.execute(f"CREATE TABLE inv_items (id INTEGER PRIMARY KEY AUTOINCREMENT, category TEXT NOT NULL, "
              "name TEXT NOT NULL, unit TEXT NOT NULL, min_stock REAL, price REAL, "
              "manufacturer_id INTEGER REFERENCES partners(id), supplier_id INTEGER REFERENCES partners(id), "
              f"data TEXT NOT NULL DEFAULT '{{}}', note TEXT NOT NULL DEFAULT '', {rec})")
    c.execute("CREATE INDEX inv_items_category ON inv_items(category)")
    c.execute("CREATE TABLE inv_lots (id INTEGER PRIMARY KEY AUTOINCREMENT, "
              "item_id INTEGER NOT NULL REFERENCES inv_items(id), code TEXT NOT NULL DEFAULT '', "
              "supplier_id INTEGER REFERENCES partners(id), received REAL NOT NULL, best_before TEXT, price REAL, "
              "blocked INTEGER NOT NULL DEFAULT 0, origin TEXT NOT NULL DEFAULT 'purchase', "
              "batch_id INTEGER REFERENCES batches(id), event_id INTEGER REFERENCES batch_events(id), "
              f"data TEXT NOT NULL DEFAULT '{{}}', note TEXT NOT NULL DEFAULT '', {rec})")
    c.execute("CREATE INDEX inv_lots_item ON inv_lots(item_id)")
    c.execute("CREATE TABLE inv_moves (id INTEGER PRIMARY KEY AUTOINCREMENT, "
              "lot_id INTEGER NOT NULL REFERENCES inv_lots(id), ts REAL NOT NULL, kind TEXT NOT NULL, qty REAL NOT NULL, "
              "batch_id INTEGER REFERENCES batches(id), event_id INTEGER REFERENCES batch_events(id), "
              f"partner_id INTEGER REFERENCES partners(id), note TEXT NOT NULL DEFAULT '', {rec})")
    c.execute("CREATE INDEX inv_moves_lot ON inv_moves(lot_id)")
    c.execute("CREATE INDEX inv_moves_batch ON inv_moves(batch_id)")
    for t in ("partners", "inv_items", "inv_lots", "inv_moves"):
        c.execute(f"CREATE UNIQUE INDEX {t}_uid ON {t}(uid)")


def _m8(c):
    """Schema 8: the waters of the water calculator are inventory items
    (category water, the analysis in their fields). Each water source becomes
    one with the same uid (plans name their waters by uid); a water item that
    was linked to a source takes the source's analysis instead. The table
    water_sources stays as it was, no longer used."""
    now = time.time()
    rows = c.execute("SELECT id, name, data FROM inv_items WHERE category='water' AND deleted IS NULL").fetchall()
    names = {name.lower() for _, name, _ in rows}
    linked = {}
    for iid, _, data in rows:
        d = json.loads(data or "{}")
        if isinstance(d, dict) and isinstance(d.get("source_id"), int):
            linked.setdefault(d["source_id"], (iid, d))
    for sid, uid, name, data in c.execute("SELECT id, uid, name, data FROM water_sources WHERE deleted IS NULL "
                                          "ORDER BY id").fetchall():
        src = W.clean_source(json.loads(data or "{}"))
        fields = _water_item_data(src)
        if sid in linked:
            iid, old = linked[sid]
            c.execute("UPDATE inv_items SET data=?, price=COALESCE(price, ?), note=CASE WHEN note='' THEN ? "
                      "ELSE note END, updated=?, updated_by='migration' WHERE id=?",
                      (json.dumps({**{k: v for k, v in old.items() if k != "source_id"}, **fields}), src["price_l"],
                       src["note"], now, iid))
            continue
        nm, n = name, 1
        while nm.lower() in names:
            n += 1
            nm = f"{name} ({n})"
        names.add(nm.lower())
        if not uid or c.execute("SELECT 1 FROM inv_items WHERE uid=?", (uid,)).fetchone():
            uid = _uid()
        c.execute("INSERT INTO inv_items (category, name, unit, price, data, note, uid, created, updated, created_by, "
                  "updated_by) VALUES ('water', ?, 'L', ?, ?, ?, ?, ?, ?, 'migration', 'migration')",
                  (nm, src["price_l"], json.dumps(fields), src["note"], uid, now, now))


def _m9(c):
    """Schema 9: the costs come from the inventory only.
    - Lot rows: a rice lot, its koji-kin and each extra of an addition named
      one lot (inv_lot / lot_ref, kin_lot / kin_ref); now a list of rows
      [{inv_lot | lot_ref, qty}] (lots, kin_lots), so an amount can come from
      several lots. The bookings stay as they are.
    - The price list: a saved one (meta 'prices') becomes inventory items
      with default prices where no item of the name exists (additions:
      chemicals, yeast: cultures; per batch: consumables; rice and water
      only without any item of their category); its currency is meta
      'currency'. The price lists the batches kept are no longer read."""
    for eid, kind, data in c.execute("SELECT id, kind, data FROM batch_events WHERE kind IN ('rice', 'addition')"
                                     ).fetchall():
        d = json.loads(data or "{}")
        if not isinstance(d, dict):
            continue
        new = dict(d)
        if kind == "rice":
            for key, total, lk, rk in (("lots", "input_g", "inv_lot", "lot_ref"), ("kin_lots", "kin_g", "kin_lot", "kin_ref")):
                rows = INV.entry_lots(new, new.get(total), key, lk, rk)
                new.pop(lk, None)
                new.pop(rk, None)
                if rows:
                    new[key] = rows
        elif isinstance(new.get("extras"), list):
            ex = []
            for x in new["extras"]:
                if isinstance(x, dict):
                    rows = INV.entry_lots(x, x.get("amount"))
                    x = {k: v for k, v in x.items() if k not in ("inv_lot", "lot_ref")}
                    if rows:
                        x["lots"] = rows
                ex.append(x)
            new["extras"] = ex
        if new != d:
            c.execute("UPDATE batch_events SET data=? WHERE id=?", (json.dumps(new), eid))
    row = c.execute("SELECT value FROM meta WHERE key='prices'").fetchone()
    if not row:
        return
    p = C.list_items(json.loads(row[0] or "{}"))
    c.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('currency', ?)", (p["currency"],))
    live = c.execute("SELECT category, name FROM inv_items WHERE deleted IS NULL").fetchall()
    names, cats = {n.lower() for _, n in live}, {k for k, _ in live}
    units = {}                                     # the unit the plans give an addition in
    for (plan,) in c.execute("SELECT plan FROM templates WHERE deleted IS NULL UNION ALL "
                             "SELECT plan FROM batches WHERE deleted IS NULL").fetchall():
        for a in (json.loads(plan or "{}") or {}).get("additions") or []:
            if isinstance(a, dict) and a.get("name") and a.get("unit") in ("g", "ml"):
                units.setdefault(str(a["name"]).lower(), a["unit"])
    now = time.time()

    def add(category, name, unit, price, data=None):
        if name.lower() in names:
            return
        names.add(name.lower())
        c.execute("INSERT INTO inv_items (category, name, unit, price, data, note, uid, created, updated, created_by, "
                  "updated_by) VALUES (?, ?, ?, ?, ?, 'from the price list', ?, ?, ?, 'migration', 'migration')",
                  (category, name, unit, price, json.dumps(data or {}), _uid(), now, now))
    for x in p["items"]:
        yeast = "yeast" in x["name"].lower() and "nutrient" not in x["name"].lower()
        add("micro" if yeast else "chem", x["name"], units.get(x["name"].lower(), "g"), x["price"])
    for x in p["fixed"]:
        add("cons", x["name"], "pcs", x["cost"])
    if p["rice_kg"] is not None and "rice" not in cats:
        add("rice", "Rice", "kg", p["rice_kg"])
    if p["water_l"] is not None and "water" not in cats:
        add("water", "Water", "L", p["water_l"], {"kind": "tap"})


def _m10(c):
    """Schema 10: tasks of the schedule get an action (sake/schedule.py): the
    stage's amounts task logs its addition, the end step the pressing, tasks
    after it the steps (bottling, hiire, ori-biki, storage, filtration,
    dilution), by their wording; tasks after pressing hang on the step before
    them (same planned day). Templates and batches; ticks stay as they are."""
    for table in ("templates", "batches"):
        for rid, plan in c.execute(f"SELECT id, plan FROM {table}").fetchall():
            p = json.loads(plan or "{}")
            new = _old_actions(p) if isinstance(p, dict) else None
            if new is not None and new != p["tasks"]:
                p["tasks"] = new
                c.execute(f"UPDATE {table} SET plan=? WHERE id=?", (json.dumps(p), rid))


def _old_actions(p: dict) -> list | None:
    """Tasks of a plan from before schema 10 (old model, raw) with the actions
    their wording suggests (sake/schedule.py suggest_actions); None without tasks."""
    tasks = p.get("tasks")
    if not isinstance(tasks, list) or not tasks:
        return None
    tasks = [dict(t) for t in tasks if isinstance(t, dict) and isinstance(t.get("anchor"), str)]
    ids = {str(t.get("id")) for t in tasks if t.get("id")}
    for i, t in enumerate(tasks):
        if not t.get("id"):
            n = i + 1
            while f"t{n}" in ids:
                n += 1
            t["id"] = f"t{n}"
            ids.add(t["id"])
        t["name"] = str(t.get("name") or "")
        try:
            t["offset"] = float(t.get("offset") or 0)
        except (TypeError, ValueError):
            t["offset"] = 0.0
    stages = [s.get("name") for s in p.get("stages") or [] if isinstance(s, dict)]
    end = (p.get("process") or {}).get("end_name") or "Pressing"
    return S.suggest_actions(tasks, stages, end)


def _m11(c):
    """Schema 11: pressing and the steps after it become stages without rice
    and water (sake/plan.py upgrade), the tasks hang on them at the same
    planned days; anchors a batch moved by hand ("press", "task:<id>") are
    now its stages. Templates and batches; logged entries and ticks stay."""
    for table in ("templates", "batches"):
        cols = "id, plan, settings" if table == "batches" else "id, plan, NULL"
        for rid, plan, settings in c.execute(f"SELECT {cols} FROM {table}").fetchall():
            p = json.loads(plan or "{}")
            if not isinstance(p, dict):
                continue
            ren = P.upgrade(p)
            if json.dumps(p) != plan:
                c.execute(f"UPDATE {table} SET plan=? WHERE id=?", (json.dumps(p), rid))
            s = json.loads(settings or "{}") if table == "batches" else {}
            mv = s.get("moves") if isinstance(s, dict) else None
            if isinstance(mv, dict) and any(k in ren for k in mv):
                s["moves"] = {ren.get(k, k): v for k, v in mv.items()}
                c.execute("UPDATE batches SET settings=? WHERE id=?", (json.dumps(s), rid))


def _m12(c):
    """Schema 12: additions get ids and a task of the schedule that adds them
    at the stage they were added at; the dry yeast block becomes the addition
    "Dry yeast" (cells per kg rice), added by the task that listed it (sake/plan.py
    upgrade_additions). Frozen amounts of started batches follow (ids, the
    yeast among the additions). A yeast item's pitch factor becomes its pitch
    rate (sake/inventory.py upgrade_item_data). Logged entries stay."""
    for table in ("templates", "batches"):
        cols = "id, plan, frozen" if table == "batches" else "id, plan, NULL"
        for rid, plan, frozen in c.execute(f"SELECT {cols} FROM {table}").fetchall():
            p = json.loads(plan or "{}")
            if not isinstance(p, dict):
                continue
            info = P.upgrade_additions(p)
            if not info:
                continue
            c.execute(f"UPDATE {table} SET plan=? WHERE id=?", (json.dumps(p), rid))
            f = json.loads(frozen) if frozen else None
            if isinstance(f, dict):
                c.execute("UPDATE batches SET frozen=? WHERE id=?", (json.dumps(P.upgrade_frozen(f, info)), rid))
    for rid, data in c.execute("SELECT id, data FROM inv_items WHERE category='micro'").fetchall():
        d = json.loads(data or "{}")
        new = INV.upgrade_item_data(d)
        if new is not d:
            c.execute("UPDATE inv_items SET data=? WHERE id=?", (json.dumps(new), rid))


def _m13(c):
    """Schema 13: the Sensory view (sake/sensory.py, routes in sensory_api.py).

    sakes          sakes not brewed here (bought, given, tasted out): name,
                   master data (brewery, grade, traits, rice, polishing ratio,
                   analysis, bottled, price …), note
    sake_tastings  their tastings, in the format of the batch tastings
                   (sake/tasting.py): ts, data, note
    Records are only hidden (deleted), never removed."""
    rec = "created REAL NOT NULL, updated REAL NOT NULL, uid TEXT, created_by TEXT, updated_by TEXT, deleted REAL"
    c.execute(f"CREATE TABLE sakes (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, "
              f"data TEXT NOT NULL DEFAULT '{{}}', note TEXT NOT NULL DEFAULT '', {rec})")
    c.execute("CREATE TABLE sake_tastings (id INTEGER PRIMARY KEY AUTOINCREMENT, "
              "sake_id INTEGER NOT NULL REFERENCES sakes(id), ts REAL NOT NULL, "
              f"data TEXT NOT NULL DEFAULT '{{}}', note TEXT NOT NULL DEFAULT '', {rec})")
    c.execute("CREATE INDEX sake_tastings_sake ON sake_tastings(sake_id, ts)")
    for t in ("sakes", "sake_tastings"):
        c.execute(f"CREATE UNIQUE INDEX {t}_uid ON {t}(uid)")


def _m14(c):
    """Schema 14: lab records (lab_api.py) — pasteurisation runs (sake/pasteur.py)
    and, for the titration, the NaOH factor, the ethanol blank and the
    titrations themselves: kind, ts, name, the batch they belong to (if
    any), data, note. Records are only hidden (deleted), never removed."""
    rec = "created REAL NOT NULL, updated REAL NOT NULL, uid TEXT, created_by TEXT, updated_by TEXT, deleted REAL"
    c.execute("CREATE TABLE lab_records (id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, ts REAL NOT NULL, "
              "name TEXT NOT NULL DEFAULT '', batch_id INTEGER REFERENCES batches(id), "
              f"data TEXT NOT NULL DEFAULT '{{}}', note TEXT NOT NULL DEFAULT '', {rec})")
    c.execute("CREATE INDEX lab_records_kind ON lab_records(kind, ts)")
    c.execute("CREATE INDEX lab_records_batch ON lab_records(batch_id)")
    c.execute("CREATE UNIQUE INDEX lab_records_uid ON lab_records(uid)")


def _m15(c):
    """Schema 15: inventory movements of a lab record (lab_id: NaOH, ethanol and
    KHP used by the titration, lab_api.py); not part of a batch's costs."""
    c.execute("ALTER TABLE inv_moves ADD COLUMN lab_id INTEGER REFERENCES lab_records(id)")
    c.execute("CREATE INDEX inv_moves_lab ON inv_moves(lab_id)")


def _m16(c):
    """Schema 16: user accounts (auth.py, accounts.py) and the activity log
    (activity.py): every action through the API (who, when, method, path,
    status, the request without secrets), logins, device commands and
    settings included; append-only like audit.

    users: login (fixed, unique), name, role (read | document | write |
    admin), pw (werkzeug hash), active, session_v (raised to end the
    account's sessions), last_login; never deleted, only deactivated. In the
    audit log without pw, session_v and last_login (SECRET)."""
    c.execute("CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, login TEXT NOT NULL UNIQUE, "
              "name TEXT NOT NULL, role TEXT NOT NULL, pw TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1, "
              "session_v INTEGER NOT NULL DEFAULT 1, last_login REAL, uid TEXT, created REAL NOT NULL, "
              "updated REAL NOT NULL, created_by TEXT, updated_by TEXT, deleted REAL)")
    c.execute("CREATE TABLE activity (id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, who TEXT, via TEXT, "
              "ip TEXT, method TEXT, path TEXT, endpoint TEXT, status INTEGER, action TEXT, detail TEXT)")
    c.execute("CREATE INDEX activity_ts ON activity(ts)")
    c.execute("CREATE INDEX activity_who ON activity(who, ts)")
    for op in ("UPDATE", "DELETE"):
        c.execute(f"CREATE TRIGGER activity_no_{op.lower()} BEFORE {op} ON activity "
                  "BEGIN SELECT RAISE(ABORT, 'the activity log is append-only'); END")


MIGRATIONS = {4: _m4, 5: _m5, 6: _m6, 7: _m7, 8: _m8, 9: _m9, 10: _m10, 11: _m11, 12: _m12,
              13: _m13, 14: _m14, 15: _m15, 16: _m16}   # version -> step from version - 1


def _jrow(alias: str, cols: list[str]) -> str:
    """SQL for a JSON object of a trigger's OLD / NEW row."""
    parts = []
    for col in cols:
        v = f"{alias}.{col}"
        if col in JSON_COLS:
            v = f"CASE WHEN json_valid({v}) THEN json({v}) ELSE {v} END"
        parts.append(f"'{col}', {v}")
    return f"json_object({', '.join(parts)})"


def _audit_triggers(c):
    """(Re)create the triggers that log each insert, update and delete into
    audit. They list the columns, so they are rebuilt after every migration.

    action: insert | update | delete (soft) | restore | purge (row removed);
    old / new: the whole row as JSON; who: created_by / updated_by of the row.
    An update that only touches updated / updated_by is not logged.
    """
    _drop_log_triggers(c)
    q = "INSERT INTO audit (ts, who, tbl, row_id, uid, action, old, new) VALUES"
    for t in AUDITED:
        cols = [r[1] for r in c.execute(f"PRAGMA table_info({t})")]
        if not cols:                                   # created by a later migration
            continue
        rid, uid, who = ("rowid", "key", "updated_by") if t == "meta" else ("id", "uid", "created_by")
        action = ("CASE WHEN OLD.deleted IS NULL AND NEW.deleted IS NOT NULL THEN 'delete' "
                  "WHEN OLD.deleted IS NOT NULL AND NEW.deleted IS NULL THEN 'restore' ELSE 'update' END"
                  if "deleted" in cols else "'update'")
        cols = [x for x in cols if x not in SECRET.get(t, ())]
        changed = " OR ".join(f"OLD.{x} IS NOT NEW.{x}" for x in cols if x not in ("updated", "updated_by"))
        old, new = _jrow("OLD", cols), _jrow("NEW", cols)
        c.execute(f"CREATE TRIGGER log_{t}_ins AFTER INSERT ON {t} BEGIN "
                  f"{q} ({NOW}, NEW.{who}, '{t}', NEW.{rid}, NEW.{uid}, 'insert', NULL, {new}); END")
        c.execute(f"CREATE TRIGGER log_{t}_upd AFTER UPDATE ON {t} WHEN {changed} BEGIN "
                  f"{q} ({NOW}, NEW.updated_by, '{t}', NEW.{rid}, NEW.{uid}, {action}, {old}, {new}); END")
        c.execute(f"CREATE TRIGGER log_{t}_del AFTER DELETE ON {t} BEGIN "
                  f"{q} ({NOW}, NULL, '{t}', OLD.{rid}, OLD.{uid}, 'purge', {old}, NULL); END")


def _drop_log_triggers(c):
    for (name,) in c.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND name LIKE 'log!_%' "
                             "ESCAPE '!'").fetchall():
        c.execute(f"DROP TRIGGER {name}")


def _version(c) -> int | None:
    if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='meta'").fetchone():
        return None
    row = c.execute("SELECT value FROM meta WHERE key='schema'").fetchone()
    try:
        return int(row[0]) if row else None
    except (TypeError, ValueError):
        return None


def _migrate() -> str | None:
    """Bring brewing.db to SCHEMA_VERSION in one transaction, after a backup
    copy next to it. A database newer than this code is left alone: the
    returned error text makes the API read-only."""
    existed = os.path.exists(DB) and os.path.getsize(DB) > 0
    c = sqlite3.connect(DB, isolation_level=None)          # explicit BEGIN: DDL is rolled back too
    try:
        ver = _version(c)
        if ver == SCHEMA_VERSION:
            return None
        if ver is not None and ver > SCHEMA_VERSION:
            return (f"brewing.db has schema {ver}, this dashboard knows schema {SCHEMA_VERSION}: "
                    "read-only until the dashboard is updated")
        if existed:
            dst = f"{DB}.schema{ver if ver is not None else 'old'}-{time.strftime('%Y%m%d-%H%M%S')}.bak"
            out = sqlite3.connect(dst)
            try:
                c.backup(out)
            finally:
                out.close()
            print("[brewing] backup before the migration:", dst)
        c.execute("BEGIN")
        try:
            if ver is None or ver < 3:
                for stmt in SCHEMA.split(";"):
                    if stmt.strip():
                        c.execute(stmt)
                if "settings" not in {r[1] for r in c.execute("PRAGMA table_info(batches)")}:   # 1 -> 2
                    c.execute("ALTER TABLE batches ADD COLUMN settings TEXT NOT NULL DEFAULT '{}'")
                ver = 3                                                                        # 3: reference_curves
            for v in range(ver + 1, SCHEMA_VERSION + 1):
                _drop_log_triggers(c)                       # the steps themselves are not logged ...
                MIGRATIONS[v](c)
                _audit_triggers(c)
                _meta_set(c, "schema", str(v))                      # ... but the version change is
            c.execute("COMMIT")
        except BaseException:
            c.execute("ROLLBACK")
            raise
    finally:
        c.close()
    return None


def _db():
    if READONLY:
        c = sqlite3.connect(pathlib.Path(os.path.abspath(DB)).as_uri() + "?mode=ro", uri=True)
    else:
        c = sqlite3.connect(DB, timeout=BUSY_S)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys = ON")
    return c


@contextmanager
def _conn():
    """Connection that commits on success, rolls back on error (an exception or
    a refusal by _err) and always closes.  A request that changes something reserves the database before it
    reads: of two at the same moment the second one sees what the first wrote
    (else both would start from the same old state and one change got lost)."""
    c = _db()
    try:
        with c:
            if has_request_context() and request.method not in ("GET", "HEAD", "OPTIONS") and not READONLY \
                    and request.endpoint not in COMPUTE_ONLY:
                c.execute("BEGIN IMMEDIATE")
            yield c
            if has_request_context() and g.get("refused"):
                c.rollback()                          # the answer is an error: no half of the change stays
    finally:
        c.close()


def init(data_dir: str, temps=None, devices=None, runs=None, series=None):
    """Create / migrate the database and seed the default template once.

    temps, devices: access to the tracker log in the telemetry database;
    runs, series: the same for the fermenter log (koji runs).
    """
    global DB, READONLY, TEMPS, DEVICES, RUNS, SERIES
    DB = os.path.join(data_dir, "brewing.db")
    TEMPS, DEVICES, RUNS, SERIES = temps, devices, runs, series
    READONLY = None
    READONLY = _migrate()
    if READONLY:
        print("[brewing]", READONLY)
        return
    _carry_users()
    with _conn() as c:
        if _meta(c, "seeded") is None:
            _insert(c, "templates", name="Sokujo standard", plan=json.dumps(P.normalize(None)))
            _meta_set(c, "seeded", "1")
        if _meta(c, "water_seeded") is None:              # as inventory water items (schema 8)
            for d in WATER_SEED:
                if not c.execute(f"SELECT 1 FROM inv_items WHERE category='water' AND name=? AND {LIVE}",
                                 (d["name"],)).fetchone():
                    src = W.clean_source(d)
                    _insert(c, "inv_items", category="water", name=d["name"], unit="L", price=src["price_l"],
                            data=json.dumps(_water_item_data(src)), note=src["note"])
            _meta_set(c, "water_seeded", "1")


CARRY = "restore-users.json"       # the accounts before a restore (backup.apply_pending)


def _carry_users():
    """After a restore: this device's accounts as they were before, so an
    older backup never brings back an old password or a deactivated account,
    nor a dashboard without login; accounts only in the backup are kept."""
    p = os.path.join(os.path.dirname(DB), CARRY)
    if not os.path.exists(p):
        return
    try:
        with open(p) as f:
            rows = json.load(f)
        now = time.time()
        with _conn() as c:
            for u in rows:
                vals = (u["name"], u["role"], u["pw"], int(bool(u["active"])), int(u.get("session_v") or 1),
                        u.get("last_login"))
                if c.execute("UPDATE users SET name=?, role=?, pw=?, active=?, session_v=?, last_login=?, deleted=NULL, "
                             "updated=?, updated_by='restore' WHERE login=?", (*vals, now, u["login"])).rowcount:
                    continue
                c.execute("INSERT INTO users (name, role, pw, active, session_v, last_login, login, uid, created, "
                          "created_by, updated, updated_by) VALUES (?,?,?,?,?,?,?,?,?,?,?, 'restore')",
                          (*vals, u["login"], u.get("uid") or _uid(), u.get("created") or now, u.get("created_by"), now))
        print(f"[brewing] restore: {len(rows)} accounts of this device kept", flush=True)
    except (OSError, ValueError, KeyError, sqlite3.Error) as e:
        print("[brewing] restore: accounts not carried over:", e, flush=True)
    finally:
        os.remove(p)


# ------------------------------------------------------- record helpers
def _who():
    """Who makes the change (auth.py): the login of the account, "<login>
    (token <name>)"; before accounts "token:<name>" or None."""
    return g.get("who") if has_request_context() else None


def _uid() -> str:
    return str(uuid.uuid4())


def _insert(c, table: str, **cols) -> int:
    """Insert a record with a new uid, timestamps and who-fields; returns its id."""
    now, who = time.time(), _who()
    cols = {"uid": _uid(), "created": now, "updated": now, "created_by": who, "updated_by": who, **cols}
    return c.execute(f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                     tuple(cols.values())).lastrowid


def _update(c, table: str, rid: int, **cols):
    cols = {**cols, "updated": time.time(), "updated_by": _who()}
    c.execute(f"UPDATE {table} SET {', '.join(k + '=?' for k in cols)} WHERE id=?", (*cols.values(), rid))


def _delete(c, table: str, rid: int):
    """Soft delete: the record is hidden but stays, with its history in audit."""
    _update(c, table, rid, deleted=time.time())


def _meta(c, key: str):
    row = c.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return row[0] if row else None


def _meta_row(c, key: str):
    return c.execute("SELECT * FROM meta WHERE key=?", (key,)).fetchone()


def _meta_set(c, key: str, value: str):
    c.execute("INSERT INTO meta (key, value, updated, updated_by) VALUES (?,?,?,?) ON CONFLICT(key) DO UPDATE "
              "SET value=excluded.value, updated=excluded.updated, updated_by=excluded.updated_by",
              (key, value, time.time(), _who()))


def _err(msg, code=400):
    """A refusal. Nothing the request has written so far is kept (see _conn)."""
    g.refused = True
    return jsonify({"ok": False, "error": msg}), code


def _row_by_id(c, table, rid):
    """The live row with an id that came from outside, or None."""
    return c.execute(f"SELECT * FROM {table} WHERE id=? AND {LIVE}", (rid,)).fetchone() if isinstance(rid, (int, str)) else None


# ----------------------------------------------- two people at the same record
# Every record carries when it was last changed (updated; a batch: rev, one
# fingerprint per part).  A page sends back what it was opened with as the
# header If-Match; if somebody else saved in between, the change is refused
# (409, conflict: true) and the page asks.  Without the header (API, MCP)
# the last change wins, as before.
def _clash(at, who):
    """The refusal of a change made to an older state: who saved in between, and when."""
    when = datetime.datetime.fromtimestamp(at).strftime("%Y-%m-%d %H:%M")
    return jsonify({"ok": False, "conflict": True, "at": at, "by": who,
                    "error": f"changed by {who or 'someone else'} at {when}, after this form was opened"}), 409


def _seen():
    """What the caller last saw of the record (If-Match), else None."""
    v = (request.headers.get("If-Match") or "").strip().strip('"')
    if not v or v == "*":
        return None
    try:
        return json.loads(v)
    except ValueError:
        return None


def _stale(row):
    """Error response if the record was changed since the caller saw it."""
    seen = _seen()
    if row is None or not isinstance(seen, (int, float)) or abs(seen - (row["updated"] or 0)) < 1e-6:
        return None
    return _clash(row["updated"], row["updated_by"])


def _stamp(o, evs: list[dict]):
    """Adds updated to the rows of an analysis that are batch entries (same id and time)."""
    by = {(e["id"], e["ts"]): e["updated"] for e in evs}

    def walk(x):
        if isinstance(x, dict):
            k = (x.get("id"), x.get("ts"))
            if isinstance(k[0], int) and isinstance(k[1], (int, float)) and k in by:
                x["updated"] = by[k]
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk(o)
    return o


def _not_own(row):
    """A read & document account changes only its own entries (auth.own): the
    error response, else None."""
    import auth
    if row is not None and not auth.own(row["created_by"]):
        return _err(f"you may change only your own entries (this one is by {row['created_by'] or 'someone else'})", 403)
    return None


COMPUTE_ONLY = {"brewing.calc", "brewing.rice_preview", "brewing.preview",     # POSTs that write nothing
                "brewing.calc_quick", "brewing.calc_blend"}


@bp.before_request
def _read_only_guard():
    if READONLY and request.method not in ("GET", "HEAD", "OPTIONS") and request.endpoint not in COMPUTE_ONLY:
        return _err(READONLY, 409)


@bp.before_request
def _plan_guard():
    """A plan of the wrong shape is refused: completed from the defaults it would be another one."""
    if request.method not in ("POST", "PUT") or request.endpoint == "brewing.water_apply":
        return None
    b = _body()
    found = [("", b["plan"])] if "plan" in b else []
    if request.endpoint == "brewing.batch_rice":
        found.append(("", {"rice": b.get("rice")}))
    if request.endpoint == "brewing.batch_tasks":
        found.append(("", {"tasks": b.get("tasks")}))
    if request.endpoint == "brewing.import_file":
        for part in ("templates", "batches"):
            found += [(f"{part}[{i}] {str(x.get('name') or '')[:60]}: ", x.get("plan"))
                      for i, x in enumerate(B.as_list(b.get(part))) if isinstance(x, dict)]
    return next((_err(where + p) for where, x in found if (p := P.problem(x))), None)


@bp.route("/api/brewing/status")
def status():
    """Schema of brewing.db, the schema this code knows, read-only state."""
    with _conn() as c:
        ver = _version(c)
    return jsonify({"schema": ver, "supported": SCHEMA_VERSION, "read_only": bool(READONLY), "message": READONLY})


@bp.route("/api/brewing/audit")
def audit():
    """Change log, newest first. ?table=&id= one record, ?batch= a batch with
    its events, ?limit= (default 200)."""
    a = request.args
    where, args = [], []
    try:
        if a.get("batch"):
            bid = int(a["batch"])
            where.append("((tbl='batches' AND row_id=?) OR (tbl='batch_events' AND "
                         "COALESCE(json_extract(new, '$.batch_id'), json_extract(old, '$.batch_id'))=?))")
            args += [bid, bid]
        if a.get("table"):
            where.append("tbl=?")
            args.append(a["table"])
        if a.get("id"):
            where.append("row_id=?")
            args.append(int(a["id"]))
        limit = max(1, min(int(a.get("limit") or 200), 5000))
    except ValueError:
        return _err("batch, id and limit are numbers")
    if g.get("role", "admin") != "admin":             # the accounts: System → Users and Change log, admin only
        where.append("tbl <> 'users'")
    sql = "SELECT * FROM audit" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY id DESC LIMIT ?"
    with _conn() as c:
        rows = c.execute(sql, (*args, limit)).fetchall()
    return jsonify([{"id": r["id"], "ts": r["ts"], "who": r["who"], "table": r["tbl"], "row_id": r["row_id"],
                     "uid": r["uid"], "action": r["action"],
                     "old": json.loads(r["old"]) if r["old"] else None,
                     "new": json.loads(r["new"]) if r["new"] else None} for r in rows])


def _body():
    b = request.get_json(force=True, silent=True)
    return b if isinstance(b, dict) else {}


def _ts(v, default):
    x = B.num(v)
    return default if x is None else x


# ----------------------------------------------------------- instruments
def _clean_instruments(d) -> dict:
    """Calibration defaults for new batches, pycnometer flasks, the tares
    (cloth, bowl, baskets, ...) used when weighing rice and the ways of
    measuring a new batch starts with."""
    d = d if isinstance(d, dict) else {}
    flasks = []
    for f in B.as_list(d.get("flasks")):
        if not isinstance(f, dict):
            continue
        name = str(f.get("name") or "").strip()[:60]
        if name and name not in [x["name"] for x in flasks]:
            flasks.append({"name": name, "empty_g": B.num(f.get("empty_g")),
                           "water_g": B.num(f.get("water_g"))})
    tares = []
    for t in B.as_list(d.get("tares")):
        if not isinstance(t, dict):
            continue
        name = str(t.get("name") or "").strip()[:40]
        if name and name not in [x["name"] for x in tares]:
            tares.append({"name": name, "g": B.num(t.get("g"))})
    w = d.get("ways") if isinstance(d.get("ways"), dict) else {}
    ways = {"density_by": w.get("density_by") if w.get("density_by") in B.A.DENSITY_BY else "flask",
            "abv_by": w.get("abv_by") if w.get("abv_by") in (B.A.ABV_FORMULA, "measured") else B.A.ABV_FORMULA,
            "abv_method": w.get("abv_method") if w.get("abv_method") in B.A.ABV_METHODS else "ebulliometer"}
    return {"brix_offset": B.offset(d.get("brix_offset")),
            "abv_offset": B.offset(d.get("abv_offset")), "flasks": flasks, "tares": tares,
            "titration": CALC.titration(d.get("titration")), "ways": ways}


# the ways of measuring (sake/analysis.py), for the forms: [key, label] in the order of the choices
# (a JSON object would come out sorted by key); abv_by: the labels by key
WAY_LABELS = {"density": [list(x) for x in B.A.DENSITY_BY.items()], "abv": [list(x) for x in B.A.ABV_METHODS.items()],
              "abv_by": B.A.ABV_BY, "jp": list(B.A.JP_15_4)}


def _instruments(c) -> dict:
    """The instrument settings (ways: the ways a measurement starts with
    while its batch has none yet) and the labels of the ways."""
    row = _meta_row(c, "instruments")
    return {**_clean_instruments(json.loads(row["value"]) if row else None), "way_labels": WAY_LABELS,
            "updated": row["updated"] if row else 0}


@bp.route("/api/brewing/instruments", methods=["GET", "PUT"])
def instruments():
    with _conn() as c:
        if request.method == "PUT":
            old = _stale(_meta_row(c, "instruments"))
            if old:
                return old
            _meta_set(c, "instruments", json.dumps(_clean_instruments(_body())))
        return jsonify(_instruments(c))


def _currency(c) -> str:
    """The currency of all prices (inventory, costs): meta 'currency'."""
    return _meta(c, "currency") or "€"


def _inv(c, batch) -> dict:
    """For the costs of a batch: inventory prices by item name (as of its
    start) and what it booked from inventory lots."""
    return {"items": inventory_api.price_index(c, batch.get("started")),
            "used": inventory_api.used(c, batch["id"]) if batch.get("id") else []}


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
    t = {"id": row["id"], "uid": row["uid"], "name": row["name"], "created": row["created"],
         "updated": row["updated"]}
    if full:
        t["plan"] = P.normalize(json.loads(row["plan"]))
        t["amounts"] = P.compute(t["plan"])
    return t


@bp.route("/api/templates/examples")
def template_examples():
    """Starting points for a new template or batch (sake/plan.py EXAMPLES)."""
    return jsonify([{"key": k, "name": e["name"], "label": e["label"]} for k, e in P.EXAMPLES.items()])


@bp.route("/api/templates", methods=["GET", "POST"])
def templates():
    with _conn() as c:
        if request.method == "POST":
            b = _body()
            plan = b.get("plan")
            if b.get("example") is not None:                  # "Start from": empty / an example plan
                plan = P.example(b["example"])
                if plan is None:
                    return _err("no such example")
            name = str(b.get("name") or "").strip() or P.EXAMPLES.get(b.get("example"), {}).get("name", "")
            if not name:
                return _err("name missing")
            try:
                tid = _insert(c, "templates", name=name, plan=json.dumps(P.normalize(plan)))
            except sqlite3.IntegrityError:
                return _err(f'a template named "{name}" already exists', 409)
            return jsonify(_template(c.execute("SELECT * FROM templates WHERE id=?", (tid,)).fetchone()))
        rows = c.execute(f"SELECT * FROM templates WHERE {LIVE} ORDER BY name COLLATE NOCASE").fetchall()
        return jsonify([_template(r, full=False) for r in rows])


@bp.route("/api/templates/<int:tid>", methods=["GET", "PUT", "DELETE"])
def template_item(tid):
    with _conn() as c:
        row = c.execute(f"SELECT * FROM templates WHERE id=? AND {LIVE}", (tid,)).fetchone()
        if not row:
            return _err("no such template", 404)
        if request.method == "DELETE":
            _delete(c, "templates", tid)
            return jsonify({"ok": True})
        if request.method == "PUT":
            old = _stale(row)
            if old:
                return old
            b = _body()
            name = str(b.get("name") or row["name"]).strip()
            plan = P.normalize(b["plan"]) if "plan" in b else json.loads(row["plan"])
            try:
                _update(c, "templates", tid, name=name, plan=json.dumps(plan))
            except sqlite3.IntegrityError:
                return _err(f'a template named "{name}" already exists', 409)
            row = c.execute("SELECT * FROM templates WHERE id=?", (tid,)).fetchone()
        return jsonify(_template(row))


# ------------------------------------------------------------ references
def _ref_users(c) -> dict:
    """reference id -> {templates: [{id, name}], batches: [{id, name, status}]}"""
    out = {}
    for kind, sql in (("templates", f"SELECT id, name, plan FROM templates WHERE {LIVE}"),
                      ("batches", f"SELECT id, name, status, plan FROM batches WHERE {LIVE}")):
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
    out = {"id": row["id"], "uid": row["uid"], "name": row["name"], "created": row["created"],
           "updated": row["updated"],
           "n": len(d["points"]), "span": RF.span(d),
           "used_by": (users or {}).get(row["id"], {"templates": [], "batches": []})}
    if full:
        out.update(note=d["note"], baume_sd=d["baume_sd"], abv_sd=d["abv_sd"], points=d["points"])
    return out


def _ref_for(c, plan) -> dict | None:
    """The reference course a plan names (sake/reference.py dict with id), or None."""
    rid = P.ref_id((plan or {}).get("reference"))
    row = c.execute(f"SELECT * FROM reference_curves WHERE id=? AND {LIVE}", (rid,)).fetchone() if rid else None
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
            try:
                rid = _insert(c, "reference_curves", name=name, data=_ref_data(ref))
            except sqlite3.IntegrityError:
                return _err(f'a reference named "{name}" already exists', 409)
            return jsonify(_reference(c.execute("SELECT * FROM reference_curves WHERE id=?",
                                                (rid,)).fetchone(), _ref_users(c)))
        users = _ref_users(c)
        rows = c.execute(f"SELECT * FROM reference_curves WHERE {LIVE} ORDER BY name COLLATE NOCASE").fetchall()
        return jsonify([_reference(r, users, full=False) for r in rows])


@bp.route("/api/references/<int:rid>", methods=["GET", "PUT", "DELETE"])
def reference_item(rid):
    with _conn() as c:
        row = c.execute(f"SELECT * FROM reference_curves WHERE id=? AND {LIVE}", (rid,)).fetchone()
        if not row:
            return _err("no such reference", 404)
        if request.method == "DELETE":                     # plans naming it fall back to none
            for table in ("templates", "batches"):
                for r in c.execute(f"SELECT id, plan FROM {table} WHERE {LIVE}").fetchall():
                    plan = json.loads(r["plan"] or "{}")
                    if P.ref_id(plan.get("reference")) == rid:
                        plan["reference"] = None
                        _update(c, table, r["id"], plan=json.dumps(plan))
            _delete(c, "reference_curves", rid)
            return jsonify({"ok": True})
        if request.method == "PUT":
            stale = _stale(row)
            if stale:
                return stale
            b = _body()
            name = str(b.get("name") or row["name"]).strip()[:60]
            old = json.loads(row["data"] or "{}")
            data = _ref_data({**old, **{k: b[k] for k in ("note", "baume_sd", "abv_sd", "points") if k in b}})
            try:
                _update(c, "reference_curves", rid, name=name, data=data)
            except sqlite3.IntegrityError:
                return _err(f'a reference named "{name}" already exists', 409)
            row = c.execute("SELECT * FROM reference_curves WHERE id=?", (rid,)).fetchone()
        return jsonify(_reference(row, _ref_users(c)))


# --------------------------------------------------------------- batches
def _revs(row) -> dict:
    """{part: fingerprint} of a batch.  Its page saves name, plan, rice targets,
    reference, tasks and each setting apart from each other: two people at
    different parts are no conflict."""
    plan = P.normalize(json.loads(row["plan"]))
    rice = {k: v for k, v in plan["rice"].items() if k != "kin_g_per_kg"}
    parts = {"name": row["name"], "tasks": plan["tasks"], "rice": rice, "reference": plan["reference"],
             "plan": [{k: v for k, v in plan.items() if k not in ("tasks", "rice", "reference")},
                      plan["rice"]["kin_g_per_kg"]],
             **{"set:" + k: v for k, v in B.clean_settings(json.loads(row["settings"] or "{}")).items()}}
    return {k: hashlib.sha1(json.dumps(v, sort_keys=True).encode()).hexdigest()[:10] for k, v in parts.items()}


def _save_batch(c, row, touched, **cols):
    """Saves a change to the parts `touched` of a batch and returns the response."""
    seen, before = _seen(), _revs(row)
    seen = seen if isinstance(seen, dict) else {}
    other = {p for p, h in seen.items() if p in before and h != before[p]}     # changed by somebody else meanwhile
    after = _revs({**{k: row[k] for k in row.keys()}, **cols})
    if any(p in other and after[p] != before[p] for p in touched):
        return _clash(row["updated"], row["updated_by"])
    _update(c, "batches", row["id"], **cols)
    out = _batch(_get_batch(c, row["id"]))
    # a part changed by somebody else and not saved here: the page does not show it yet
    out["rev"].update({p: seen[p] for p in other - set(touched)})
    return jsonify(out)


def _batch(row, full=True):
    b = {k: row[k] for k in ("id", "uid", "name", "template_id", "status", "created", "updated",
                             "started", "finished")}
    b["settings"] = B.clean_settings(json.loads(row["settings"] or "{}"))
    if full:
        b["plan"] = P.normalize(json.loads(row["plan"]))     # fills keys added later
        # A started batch shows the amounts frozen at its start.
        b["amounts"] = json.loads(row["frozen"]) if row["frozen"] else P.compute(b["plan"])
        b["rev"] = _revs(row)
    return b


@bp.route("/api/batches", methods=["GET", "POST"])
def batches():
    with _conn() as c:
        if request.method == "POST":
            b = _body()
            plan = None
            if b.get("template_id") is not None:
                t = _row_by_id(c, "templates", b["template_id"])
                if not t:
                    return _err("no such template", 404)
                plan = json.loads(t["plan"])
            elif b.get("example") is not None:
                plan = P.example(b["example"])
                if plan is None:
                    return _err("no such example")
            elif b.get("plan") is not None:
                plan = b["plan"]
            name = str(b.get("name") or "").strip() or time.strftime("%y%m%d")
            ins = _instruments(c)
            settings = B.clean_settings({"tracker": _default_tracker(),
                                         "brix_offset": ins["brix_offset"],
                                         "abv_offset": ins["abv_offset"]})
            bid = _insert(c, "batches", name=name, template_id=b.get("template_id"),
                          plan=json.dumps(P.normalize(plan)), settings=json.dumps(settings))
            return jsonify(_batch(c.execute("SELECT * FROM batches WHERE id=?", (bid,)).fetchone()))
        rows = c.execute(f"SELECT * FROM batches WHERE {LIVE} ORDER BY "
                         "CASE status WHEN 'running' THEN 0 WHEN 'planned' THEN 1 ELSE 2 END, "
                         "COALESCE(started, created) DESC").fetchall()
        return jsonify([_batch(r, full=False) for r in rows])


def _get_batch(c, bid):
    return c.execute(f"SELECT * FROM batches WHERE id=? AND {LIVE}", (bid,)).fetchone()


@bp.route("/api/batches/<int:bid>", methods=["GET", "PUT", "DELETE"])
def batch_item(bid):
    with _conn() as c:
        row = _get_batch(c, bid)
        if not row:
            return _err("no such batch", 404)
        if request.method == "DELETE":
            try:
                inventory_api.drop_batch(c, bid)          # its bookings go, the stock comes back
            except inventory_api.BookingError as x:
                c.rollback()
                return _err(str(x), x.code)
            _delete(c, "batches", bid)
            return jsonify({"ok": True})
        if request.method == "PUT":
            b = _body()
            name = str(b.get("name") or row["name"]).strip()
            plan = row["plan"]
            if "plan" in b:
                if row["status"] != "planned":
                    return _err("the plan of a started batch is frozen; log deviations instead", 409)
                new, old = P.normalize(b["plan"]), P.normalize(json.loads(row["plan"]))
                new["rice"] = {**old["rice"], "kin_g_per_kg": new["rice"]["kin_g_per_kg"]}   # the rest via /rice
                # tasks are set via /tasks; follow renamed stages (same position, same
                # count); tasks of a removed stage go to the start at the same day
                ren = {o["name"]: n["name"] for o, n in zip(old["stages"], new["stages"])
                       if o["name"] != n["name"]} if len(old["stages"]) == len(new["stages"]) else {}
                names = {s["name"] for s in new["stages"]}
                gone = {s["name"]: s["day"] for s in old["stages"] if s["name"] not in ren and s["name"] not in names}
                tasks = [{**t, "anchor": S.ANCHOR_START, "offset": t["offset"] + gone[t["anchor"]], "action": ""}
                         if t["anchor"] in gone else {**t, "anchor": ren.get(t["anchor"], t["anchor"])}
                         for t in old["tasks"]]
                new["tasks"] = P.normalize({**new, "tasks": tasks})["tasks"]
                plan = json.dumps(new)
            settings = json.loads(row["settings"] or "{}")
            if "settings" in b:
                settings = B.clean_settings(b["settings"], base=settings)
            touched = [k for k in ("name", "plan") if k in b] + [
                "set:" + k for k in (b["settings"] if isinstance(b.get("settings"), dict) else {}) if k in settings]
            return _save_batch(c, row, touched, name=name, plan=plan, settings=json.dumps(settings))
        return jsonify({**_batch(row), "owners": _owners(c, bid)})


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
            _update(c, "batches", bid, status="running", plan=json.dumps(plan), frozen=json.dumps(amounts),
                    started=_ts(b.get("ts"), now))
        elif action == "finish":
            if row["status"] != "running":
                return _err("only a running batch can be finished", 409)
            _update(c, "batches", bid, status="finished", finished=_ts(b.get("ts"), now))
        elif action == "reopen":
            if row["status"] != "finished":
                return _err("only a finished batch can be reopened", 409)
            _update(c, "batches", bid, status="running", finished=None)
        elif action == "template":
            name = str(b.get("name") or "").strip()
            if not name:
                return _err("name missing")
            try:
                tid = _insert(c, "templates", name=name, plan=row["plan"])
            except sqlite3.IntegrityError:
                return _err(f'a template named "{name}" already exists', 409)
            return jsonify(_template(c.execute("SELECT * FROM templates WHERE id=?", (tid,)).fetchone()))
        else:
            return _err("unknown action", 404)
        return jsonify(_batch(_get_batch(c, bid)))


# ---------------------------------------------------------------- events
def _event(row) -> dict:
    return {"id": row["id"], "uid": row["uid"], "ts": row["ts"], "kind": row["kind"],
            "data": json.loads(row["data"] or "{}"), "note": row["note"],
            "excluded": bool(row["excluded"]), "created": row["created"], "created_by": row["created_by"],
            "updated": row["updated"]}


def _lot_gap(kind, data):
    """Pro mode with lots required: an error response naming the inputs without a lot."""
    if not prefs.lots_required():
        return None
    miss = inventory_api.I.lot_gaps(kind, data)
    if not miss:
        return None
    return _err("Pro mode: give the lot of " + ", ".join(miss) + " (from the inventory or its lot number)")


def _owners(c, bid) -> dict:
    """Who wrote each entry of a batch {event id: created_by}: the page offers
    a read & document account to change only its own (auth.own)."""
    return {r[0]: r[1] for r in c.execute("SELECT id, created_by FROM batch_events WHERE batch_id=?", (bid,))}


def _events(c, bid) -> list[dict]:
    return [_event(r) for r in c.execute(
        f"SELECT * FROM batch_events WHERE batch_id=? AND {LIVE} ORDER BY ts, id", (bid,))]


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
        gap = _lot_gap(kind, data)
        if gap:
            return gap
        eid = _insert(c, "batch_events", batch_id=bid, ts=ts, kind=kind, data=json.dumps(data), note=note,
                      excluded=int(excluded))
        try:
            low = inventory_api.sync_event(c, bid, eid, ts, kind, data)
        except inventory_api.BookingError as x:
            c.rollback()
            return _err(str(x), x.code)
        return jsonify({**_event(c.execute("SELECT * FROM batch_events WHERE id=?", (eid,)).fetchone()),
                        "inventory_low": low})


@bp.route("/api/batches/<int:bid>/events/<int:eid>", methods=["PUT", "DELETE"])
def event_item(bid, eid):
    with _conn() as c:
        row = c.execute(f"SELECT * FROM batch_events WHERE id=? AND batch_id=? AND {LIVE}", (eid, bid)).fetchone()
        if not row or not _get_batch(c, bid):
            return _err("no such event", 404)
        mine = _not_own(row)
        if mine:
            return mine
        if request.method == "DELETE":
            try:
                inventory_api.sync_event(c, bid, eid, row["ts"], row["kind"], None)
            except inventory_api.BookingError as x:
                c.rollback()
                return _err(str(x), x.code)
            _delete(c, "batch_events", eid)
            return jsonify({"ok": True})
        old = _stale(row)
        if old:
            return old
        e = _event_in(_body(), _event(row))
        if isinstance(e, str):
            return _err(e)
        ts, kind, data, note, excluded = e
        gap = _lot_gap(kind, data)
        if gap:
            return gap
        _update(c, "batch_events", eid, ts=ts, kind=kind, data=json.dumps(data), note=note, excluded=int(excluded))
        try:
            low = inventory_api.sync_event(c, bid, eid, ts, kind, data)
        except inventory_api.BookingError as x:
            c.rollback()
            return _err(str(x), x.code)
        return jsonify({**_event(c.execute("SELECT * FROM batch_events WHERE id=?", (eid,)).fetchone()),
                        "inventory_low": low})


def batch_name(bid: int) -> str | None:
    """The name of a batch not deleted (timers.py), else None."""
    with _conn() as c:
        row = _get_batch(c, bid)
        return row["name"] if row else None


def rice_lot(bid: int, eid: int) -> dict | None:
    """A rice lot of a batch as stored (timers.py), else None."""
    with _conn() as c:
        row = c.execute(f"SELECT * FROM batch_events WHERE id=? AND batch_id=? AND kind='rice' AND {LIVE}",
                        (eid, bid)).fetchone()
        return _event(row) if row and _get_batch(c, bid) else None


def set_lot_time(bid: int, eid: int, field: str, value: float):
    """Write a soaking (soak_h) or steaming time (steam_min) into a rice lot,
    as an edit of the lot (audit log); returns the previous value. LookupError:
    the lot is gone."""
    if field not in ("soak_h", "steam_min"):
        raise ValueError(field)
    with _conn() as c:
        row = c.execute(f"SELECT * FROM batch_events WHERE id=? AND batch_id=? AND kind='rice' AND {LIVE}",
                        (eid, bid)).fetchone()
        if not row or not _get_batch(c, bid):
            raise LookupError("the rice lot is gone")
        old = _event(row)
        e = _event_in({"data": {**old["data"], field: value}}, old)
        if isinstance(e, str):
            raise ValueError(e)
        _update(c, "batch_events", eid, data=json.dumps(e[2]))
    return old["data"].get(field)


def _snapshots(c, bid) -> dict:
    """Log data the batch brought along from an import: {"tracker": {device,
    temps} | None, "koji": {lot id: {t0, t1, steps, series}}}."""
    out = {"tracker": None, "koji": {}}
    for r in c.execute(f"SELECT kind, event_id, data FROM snapshots WHERE batch_id=? AND {LIVE} ORDER BY id",
                       (bid,)):
        d = json.loads(r["data"] or "{}")
        if r["kind"] == "tracker":
            out["tracker"] = d
        elif r["kind"] == "koji" and r["event_id"]:
            out["koji"][r["event_id"]] = d
    return out


def _tracker_temps(batch, snap=None) -> list:
    """[(ts, °C)]: the temperatures brought along from an import, then the
    log of the batch's tracker (from the end of those on)."""
    pts = [tuple(p) for p in ((snap or {}).get("tracker") or {}).get("temps") or []]
    dev = batch["settings"]["tracker"]
    if not (TEMPS and dev and batch["started"]):
        return pts
    t0, t1 = batch["started"], batch["finished"] or time.time()
    if pts:
        t0 = max(t0, pts[-1][0] + 1)
    if t0 >= t1:
        return pts
    try:
        return pts + list(TEMPS(dev, t0, t1))
    except Exception as e:             # the batch view must not fail on the tracker log
        print("[brewing] tracker temps:", e)
        return pts


@bp.route("/api/batches/<int:bid>/analysis")
def analysis(bid):
    with _conn() as c:
        batch, err = _started(c, bid)
        if err:
            return err
        evs, cur, ref, snap = _events(c, bid), _currency(c), _ref_for(c, batch["plan"]), _snapshots(c, bid)
        inv = _inv(c, batch)
    out = B.analyze(batch, evs, _tracker_temps(batch, snap), now=time.time(), currency=cur, reference=ref, inv=inv)
    return jsonify({**_stamp(out, evs), "owners": {e["id"]: e["created_by"] for e in evs}})


@bp.route("/api/batches/<int:bid>/yield")
def batch_yield(bid):
    with _conn() as c:
        row = _get_batch(c, bid)
        if not row:
            return _err("no such batch", 404)
        batch, evs, cur = _batch(row), _events(c, bid), _currency(c)
        ref, snap, inv = _ref_for(c, batch["plan"]), _snapshots(c, bid), _inv(c, batch)
    if batch["started"]:                 # with the forecast's ABV
        an = B.analyze(batch, evs, _tracker_temps(batch, snap), now=time.time(), currency=cur, reference=ref,
                       inv=inv)
        _stamp(an, evs)
        return jsonify({"yield": an["yield"], "costs": an["costs"], "owners": {e["id"]: e["created_by"] for e in evs}})
    return jsonify({**_stamp(B._finite(B.production(batch, evs, cur, inv=inv)), evs), "owners": {e["id"]: e["created_by"] for e in evs}})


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
    return jsonify(_stamp(B.lots(_batch(row), evs), evs))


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
        return _save_batch(c, row, ["rice"], plan=json.dumps(plan))


@bp.route("/api/batches/<int:bid>/reference", methods=["PUT"])
def batch_reference(bid):
    """The reference course is a yardstick, not an amount: it can be changed
    after the start, while the rest of the plan is frozen."""
    with _conn() as c:
        row = _get_batch(c, bid)
        if not row:
            return _err("no such batch", 404)
        rid = P.ref_id(_body().get("reference"))
        if rid and not c.execute(f"SELECT 1 FROM reference_curves WHERE id=? AND {LIVE}", (rid,)).fetchone():
            return _err("no such reference", 404)
        plan = P.normalize({**json.loads(row["plan"]), "reference": rid})
        return _save_batch(c, row, ["reference"], plan=json.dumps(plan))


# ------------------------------------------------------------------ links
def _runs() -> list:
    try:
        return list(RUNS()) if RUNS else []
    except Exception as e:             # the batch view must not fail on the fermenter log
        print("[brewing] fermenter runs:", e)
        return []


def _koji_links(c) -> list[dict]:
    """Every koji lot linked to a fermenter run of this log: [{batch_id,
    batch, lot_id, lot, link}]; lots with a run brought along from an import
    are not."""
    out = []
    for r in c.execute("SELECT e.id, e.data, b.id AS bid, b.name FROM batch_events e "
                       "JOIN batches b ON b.id = e.batch_id "
                       "WHERE e.kind='rice' AND e.deleted IS NULL AND b.deleted IS NULL AND NOT EXISTS "
                       "(SELECT 1 FROM snapshots s WHERE s.event_id = e.id AND s.deleted IS NULL)"):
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


def _koji(c, batch, evs, snap=None) -> dict:
    now = time.time()
    lots = [x for x in B.lots(batch, evs) if x["kind"] == "koji"]
    snap = _snapshots(c, batch["id"]) if snap is None else snap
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
        s = snap["koji"].get(x["id"])
        if s:                                           # brought along from an import
            item["link"] = lnk or {"t0": s["t0"], "t1": s["t1"]}
            item["run"] = {"t0": s["t0"], "t1": s["t1"], "ongoing": False, "steps": s["steps"],
                           "stats": K.stats(s["series"], s["t0"], s["t1"]), "series": s["series"],
                           "imported": True}
        elif lnk:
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
        for r in c.execute(f"SELECT * FROM batches WHERE started IS NOT NULL AND {LIVE} ORDER BY started"):
            dev = B.clean_settings(json.loads(r["settings"] or "{}"))["tracker"]
            if dev:
                trackers.setdefault(dev, []).append({"batch_id": r["id"], "batch": r["name"], "status": r["status"],
                                                     "t0": r["started"], "t1": r["finished"] or now})
        koji = _koji_links(c)
    runs = _runs() if any(l["link"]["t1"] is None for l in koji) else []
    for l in koji:
        l["t0"], l["t1"], l["ongoing"] = K.resolve(l.pop("link"), runs, now)
    return jsonify({"trackers": trackers, "koji": koji})


# ------------------------------------------------------------------ calculators (sake/calc.py)
@bp.route("/api/calc/quick", methods=["POST"])
def calc_quick():
    """A sample without a batch: SG, Baumé, SMV, ABV, extract, san-do."""
    return jsonify(B._finite(CALC.quick(_body())))


@bp.route("/api/calc/blend", methods=["POST"])
def calc_blend():
    """Blend sake (and water); amounts left open are solved for the targets."""
    b = _body()
    return jsonify(B._finite(CALC.blend(b.get("components"), b.get("targets"))))


@bp.route("/api/calc/sources")
def calc_sources():
    """Pressed or analysed batches for the blending calculator: the volume in
    the tank and the last value of each reading of the sake analyses."""
    out = []
    with _conn() as c:
        for r in c.execute(f"SELECT * FROM batches WHERE started IS NOT NULL AND {LIVE} ORDER BY started DESC"):
            st = B.clean_settings(json.loads(r["settings"] or "{}"))
            f = B.FN.summary(_events(c, r["id"]), st["brix_offset"], st["abv_offset"])
            if f["pressed_ts"] is None and not f["analyses"]:
                continue
            out.append({"batch_id": r["id"], "name": r["name"], "status": r["status"], "tank_l": f["tank_l"],
                        "latest": {k: f["latest"][k] for k in CALC.PROPS if k in f["latest"]}})
    return jsonify(B._finite(out))


# ------------------------------------------------------------------ schedule + export
def _units() -> str:
    """g/ml or kg/L for the texts and the workbook (System → Settings → Amounts)."""
    return prefs.load().get("units", "auto")


@bp.route("/api/batches/<int:bid>/schedule")
def batch_schedule(bid):
    with _conn() as c:
        row = _get_batch(c, bid)
        if not row:
            return _err("no such batch", 404)
        return jsonify(B.schedule(_batch(row), _events(c, bid), _units()))


@bp.route("/api/batches/<int:bid>/tasks", methods=["PUT"])
def batch_tasks(bid):
    """Tasks are guidance, not amounts: editable in every state."""
    with _conn() as c:
        row = _get_batch(c, bid)
        if not row:
            return _err("no such batch", 404)
        plan = P.normalize({**json.loads(row["plan"]), "tasks": _body().get("tasks") or []})
        return _save_batch(c, row, ["tasks"], plan=json.dumps(plan))


def _export_parts(bid):
    with _conn() as c:
        row = _get_batch(c, bid)
        if not row:
            return None
        batch, evs, cur, snap = _batch(row), _events(c, bid), _currency(c), _snapshots(c, bid)
        koji, ref = _koji(c, batch, evs, snap)["lots"], _ref_for(c, batch["plan"])
        inv = _inv(c, batch)
    an = (B.analyze(batch, evs, _tracker_temps(batch, snap), now=time.time(), currency=cur, reference=ref, inv=inv)
          if batch["started"] else None)
    prod = an if an else B._finite(B.production(batch, evs, cur, inv=inv))
    return batch, an, B.lots(batch, evs), B.schedule(batch, evs, _units()), koji, prod


def _fname(batch, ext, what="batch"):
    return (re.sub(r"[^A-Za-z0-9._-]+", "_", batch["name"]).strip("_") or f"{what}{batch['id']}") + ext


@bp.route("/api/batches/<int:bid>/export.<fmt>")
def batch_export(bid, fmt):
    if fmt == "json":
        with _conn() as c:
            row = _get_batch(c, bid)
            if not row:
                return _err("no such batch", 404)
        return _bundle_response(export_bundle(batches=[bid]), _fname(_batch(row, full=False), ".fermenti.json"))
    if fmt not in ("xlsx", "csv"):
        return _err("unknown format", 404)
    parts = _export_parts(bid)
    if not parts:
        return _err("no such batch", 404)
    batch, an, lots, sched, koji, prod = parts
    if fmt == "csv":
        return Response(X.measurements_csv(an), mimetype="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f"attachment; filename={_fname(batch, '_measurements.csv')}"})
    return Response(X.workbook(batch, an, lots, sched, koji, prod, _units()),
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
    return Response(X.ics(batch, B.schedule(batch, evs, _units()), time.time()), mimetype="text/calendar; charset=utf-8",
                    headers={"Content-Disposition": f"attachment; filename={_fname(batch, '_schedule.ics')}"})


@bp.route("/api/schedule.ics")
def all_ics():
    """Open tasks of all running batches as one calendar (Home Assistant
    "Remote calendar", calendar apps; ?token= when the dashboard is protected)."""
    with _conn() as c:
        rows = c.execute(f"SELECT * FROM batches WHERE status='running' AND {LIVE} ORDER BY started").fetchall()
        items = [(b, B.schedule(b, _events(c, b["id"]), _units())) for b in (_batch(r) for r in rows) if b["started"]]
    return Response(X.ics_calendar("Sake tasks", items, time.time()), mimetype="text/calendar; charset=utf-8",
                    headers={"Content-Disposition": "attachment; filename=sake_tasks.ics"})


# ------------------------------------------------------------------ exchange files
# A JSON file to move templates and batches between dashboards, or to keep
# them: {format, version, app, schema, exported, templates, batches,
# references}. Records carry their uid; links between them go by uid:
#   plan.reference                     uid of an entry in references
#   batch.template                     {uid, name} of the template it was made from
#   addition data.kakemai_lot / koji_lot   uid of a rice lot of the same batch
#   batch.logs  {tracker: {device, temps: [[ts, °C]]} | null,
#                koji: {lot uid: {t0, t1, steps: [{ts, name}], series: [[ts, core, chamber, rh, heater]]}}}
# The logs are copies (bucket averages as the batch view shows them): the
# receiving dashboard has neither the tracker nor the fermenter log of the
# sender. An import stores them as snapshots (schema 6).
EXCHANGE = "fermenti-exchange"
EXCHANGE_VERSION = 1
IMPORT_MAX = {"templates": 500, "batches": 100, "references": 200, "events": 5000, "points": 20000,
              "bytes": 20 * 1024 * 1024}


def _x_reference(c, plan, refs: dict) -> str | None:
    """Put the reference course a plan names into refs (uid -> entry); its uid."""
    rid = P.ref_id(plan.get("reference"))
    row = c.execute(f"SELECT * FROM reference_curves WHERE id=? AND {LIVE}", (rid,)).fetchone() if rid else None
    if not row:
        return None
    if row["uid"] not in refs:
        d = RF.clean(json.loads(row["data"] or "{}"))
        refs[row["uid"]] = {"uid": row["uid"], "name": row["name"],
                            **{k: d[k] for k in ("note", "baume_sd", "abv_sd", "points")}}
    return row["uid"]


def _x_lots(c, data: dict) -> dict:
    """Event data for an exchange file: inventory lots as external lot numbers
    ("item · lot"); the receiving dashboard books nothing."""
    def ref(d, lot_key="inv_lot", ref_key="lot_ref"):
        d = dict(d)
        lid = d.pop(lot_key, None)
        if lid and not d.get(ref_key):
            label = inventory_api.lot_label(c, lid)
            if label:
                d[ref_key] = label
        iid = d.pop("inv_item", None) if lot_key == "inv_lot" else None       # tap water: its name
        if iid and not d.get(ref_key):
            it = c.execute("SELECT name FROM inv_items WHERE id=?", (iid,)).fetchone()
            if it:
                d[ref_key] = f"{it['name']} (tap water)"[:60]
        return d

    def rows(d, key):
        if isinstance(d.get(key), list):
            d[key] = [ref(x) for x in d[key] if isinstance(x, dict)]
        return d
    d = rows(rows(ref(ref(data), "kin_lot", "kin_ref"), "lots"), "kin_lots")
    if isinstance(d.get("extras"), list):
        d["extras"] = [rows(ref(x), "lots") if isinstance(x, dict) else x for x in d["extras"]]
    for k in ("water_from", "pack", "rows"):
        rows(d, k)
    d.pop("kasu_item", None)                          # products of this inventory
    if isinstance(d.get("bottles"), list):
        d["bottles"] = [{k: v for k, v in x.items() if k != "inv_item"} if isinstance(x, dict) else x
                        for x in d["bottles"]]
    return d


def _x_batch(c, row, refs: dict) -> dict:
    b = _batch(row)
    evs, snap = _events(c, row["id"]), _snapshots(c, row["id"])
    uid_of = {e["id"]: e["uid"] for e in evs}
    events = []
    for e in evs:
        d = _x_lots(c, e["data"])
        if e["kind"] == "addition":
            for k in ("kakemai_lot", "koji_lot"):
                if k in d:
                    d[k] = uid_of.get(d[k])
        events.append({"uid": e["uid"], "ts": e["ts"], "kind": e["kind"], "data": d, "note": e["note"],
                       "excluded": e["excluded"], "created": e["created"]})
    tpl = (c.execute("SELECT uid, name FROM templates WHERE id=?", (row["template_id"],)).fetchone()
           if row["template_id"] else None)
    koji = {uid_of[k["id"]]: {x: k["run"][x] for x in ("t0", "t1", "steps", "series")}
            for k in _koji(c, b, evs, snap)["lots"] if k["run"]}
    temps = [[round(t, 1), round(v, 2)] for t, v in _tracker_temps(b, snap) if v is not None]
    dev = b["settings"]["tracker"] or (snap["tracker"] or {}).get("device") or ""
    return {"uid": row["uid"], "name": row["name"], "status": row["status"], "created": row["created"],
            "started": row["started"], "finished": row["finished"],
            "template": {"uid": tpl["uid"], "name": tpl["name"]} if tpl else None,
            "plan": {**b["plan"], "reference": _x_reference(c, b["plan"], refs)},
            "frozen": json.loads(row["frozen"]) if row["frozen"] else None,
            "settings": b["settings"], "events": events,
            "logs": {"tracker": {"device": dev, "temps": temps} if temps else None, "koji": koji}}


def export_bundle(templates=(), batches=()) -> dict:
    """The exchange file of these templates and batches (ids), with the
    reference courses their plans name."""
    refs, tout, bout = {}, [], []
    with _conn() as c:
        for tid in templates:
            row = c.execute(f"SELECT * FROM templates WHERE id=? AND {LIVE}", (tid,)).fetchone()
            if row:
                plan = P.normalize(json.loads(row["plan"]))
                tout.append({"uid": row["uid"], "name": row["name"],
                             "plan": {**plan, "reference": _x_reference(c, plan, refs)}})
        for bid in batches:
            row = _get_batch(c, bid)
            if row:
                bout.append(_x_batch(c, row, refs))
    return {"format": EXCHANGE, "version": EXCHANGE_VERSION, "app": "FermentiMcFermentiFace",
            "app_version": version.VERSION, "schema": SCHEMA_VERSION, "exported": round(time.time(), 1),
            "templates": tout, "batches": bout, "references": list(refs.values())}


def _bundle_response(bundle: dict, fname: str):
    return Response(json.dumps(bundle, ensure_ascii=False, separators=(",", ":")),
                    mimetype="application/json; charset=utf-8",
                    headers={"Content-Disposition": f"attachment; filename={fname}"})


@bp.route("/api/templates/export.json")
def templates_export():
    """All templates (?ids=1,2: these) as one exchange file."""
    with _conn() as c:
        ids = [r["id"] for r in c.execute(f"SELECT id FROM templates WHERE {LIVE} ORDER BY name COLLATE NOCASE")]
    if request.args.get("ids"):
        try:
            want = {int(x) for x in request.args["ids"].split(",") if x.strip()}
        except ValueError:
            return _err("ids: numbers separated by commas")
        ids = [i for i in ids if i in want]
    return _bundle_response(export_bundle(templates=ids), f"templates_{time.strftime('%y%m%d')}.fermenti.json")


@bp.route("/api/templates/<int:tid>/export.json")
def template_export(tid):
    with _conn() as c:
        row = c.execute(f"SELECT id, name FROM templates WHERE id=? AND {LIVE}", (tid,)).fetchone()
    if not row:
        return _err("no such template", 404)
    return _bundle_response(export_bundle(templates=[tid]), _fname(dict(row), ".fermenti.json", "template"))


class _DryRun(Exception):
    """Ends an import that only reports: everything is rolled back."""


def _x_list(d, key: str, limit=None) -> list:
    v = d.get(key) if isinstance(d, dict) else None
    if v is None:
        return []
    if not isinstance(v, list):
        raise ValueError(f"{key}: a list expected")
    limit = limit or IMPORT_MAX[key]
    if len(v) > limit:
        raise ValueError(f"{key}: at most {limit} in one file")
    return [x for x in v if isinstance(x, dict)]


def _x_uid(c, table: str, uid) -> str:
    """The uid from the file if it is a UUID this database does not have yet,
    else a new one (a record imported a second time becomes a copy)."""
    try:
        u = str(uuid.UUID(str(uid)))
    except (ValueError, TypeError, AttributeError):
        return _uid()
    return _uid() if c.execute(f"SELECT 1 FROM {table} WHERE uid=?", (u,)).fetchone() else u


def _x_name(c, table: str, name: str) -> str:
    """name, or "name (2)", "name (3)" … while a record of the table has it."""
    base, n = name, 1
    while c.execute(f"SELECT 1 FROM {table} WHERE name=? AND {LIVE}", (name,)).fetchone():
        n += 1
        name = f"{base} ({n})"
    return name


def _x_water(c, w):
    """plan.water with the water items of this database's inventory (by uid);
    a profile of the sender's own library is unknown here (its name stays)."""
    if not isinstance(w, dict) or not isinstance(w.get("sources"), list):
        return w
    sources = []
    for s in w["sources"]:
        if isinstance(s, dict):
            row = c.execute(f"SELECT id FROM inv_items WHERE category='water' AND uid=? AND {LIVE}",
                            (str(s.get("uid") or ""),)).fetchone()
            sources.append({**s, "id": row["id"] if row else None})
    prof = w.get("profile") if isinstance(w.get("profile"), dict) else {}
    return {**w, "sources": sources, "profile": {**prof, "ref": prof["ref"] if isinstance(prof.get("ref"), str) else None}}


def _x_points(v, width: int, what: str) -> list:
    """Rows [ts, value …] of a log copy: numbers (values may be null), by time."""
    if not isinstance(v, list):
        return []
    if len(v) > IMPORT_MAX["points"]:
        raise ValueError(f"{what}: more than {IMPORT_MAX['points']} log values")
    out = []
    for p in v:
        if isinstance(p, list) and len(p) == width and B.num(p[0]) is not None:
            row = [B.num(p[0])] + [B.num(x) for x in p[1:]]
            if width > 2 or row[1] is not None:
                out.append(row)
    return sorted(out, key=lambda p: p[0])


def import_bundle(d, dry=False) -> dict:
    """Create the templates and batches of an exchange file, with the reference
    courses their plans name, in one transaction. Nothing existing is changed:
    a name in use gets " (2)", a reference course already here (same uid, or
    same name and points) is used. dry: only report what would happen.
    ValueError: the file cannot be imported (nothing is written)."""
    if not isinstance(d, dict) or d.get("format") != EXCHANGE:
        raise ValueError("not an exchange file of this dashboard (export.json)")
    v = d.get("version")
    if not isinstance(v, int) or isinstance(v, bool) or v < 1:
        raise ValueError("the format version is missing")
    if v > EXCHANGE_VERSION:
        raise ValueError(f"the file has exchange format {v}, this dashboard reads up to {EXCHANGE_VERSION}: "
                         "update the dashboard first")
    refs_in = {str(r.get("uid")): r for r in _x_list(d, "references")}
    tpls_in, batches_in = _x_list(d, "templates"), _x_list(d, "batches")
    if not (tpls_in or batches_in):
        raise ValueError("the file holds no templates or batches")
    out = {"dry": bool(dry), "exported": B.num(d.get("exported")), "app": str(d.get("app") or "")[:60],
           "references": [], "templates": [], "batches": [], "notes": []}
    try:
        with _conn() as c:
            refmap, tmap = {}, {}

            def ref(uid):                           # reference uid in the file -> id here
                if not isinstance(uid, str) or uid not in refs_in:
                    return None
                if uid not in refmap:
                    r = refs_in[uid]
                    x = RF.clean(r)
                    name, data = x["name"] or "Reference", _ref_data(x)
                    row = (c.execute(f"SELECT id, name FROM reference_curves WHERE uid=? AND {LIVE}", (uid,)).fetchone()
                           or c.execute(f"SELECT id, name FROM reference_curves WHERE name=? AND data=? AND {LIVE}",
                                        (name, data)).fetchone())
                    if row:
                        refmap[uid] = row["id"]
                        out["references"].append({"id": row["id"], "name": row["name"], "existing": True})
                    else:
                        new = _x_name(c, "reference_curves", name)
                        refmap[uid] = _insert(c, "reference_curves", uid=_x_uid(c, "reference_curves", uid),
                                              name=new, data=data)
                        out["references"].append({"id": refmap[uid], "name": new, "existing": False,
                                                  **({"from": name} if new != name else {})})
                return refmap[uid]

            def plan_in(p):
                p = dict(p) if isinstance(p, dict) else {}
                p["reference"] = ref(p.get("reference"))
                p["water"] = _x_water(c, p.get("water"))
                if isinstance(p.get("tasks"), list) and p["tasks"] and \
                        not any(isinstance(t, dict) and "action" in t for t in p["tasks"]):
                    p["tasks"] = _old_actions(p)    # a file from before schema 10: actions as the migration gives them
                return P.normalize(p)               # before schema 11: steps become stages (plan.upgrade)

            for i, t in enumerate(tpls_in):
                name = str(t.get("name") or "").strip()[:100] or f"Imported template {i + 1}"
                plan = plan_in(t.get("plan"))
                new = _x_name(c, "templates", name)
                tid = _insert(c, "templates", uid=_x_uid(c, "templates", t.get("uid")), name=new,
                              plan=json.dumps(plan))
                tmap[str(t.get("uid"))] = tid
                out["templates"].append({"id": tid, "name": new, **({"from": name} if new != name else {})})

            for i, b in enumerate(batches_in):
                out["batches"].append(_x_batch_in(c, b, i, plan_in, tmap, out["notes"],
                                                  {"app": out["app"], "exported": out["exported"], "imported": time.time()}))
            if dry:
                raise _DryRun
    except _DryRun:
        pass
    return out


def _x_batch_in(c, b: dict, i: int, plan_in, tmap: dict, notes: list, origin: dict | None = None) -> dict:
    name = str(b.get("name") or "").strip()[:100] or f"Imported batch {i + 1}"
    what = f'batch "{name}"'
    status = b.get("status") if b.get("status") in ("planned", "running", "finished") else "planned"
    started, finished = B.num(b.get("started")), B.num(b.get("finished"))
    if status == "planned":
        started = finished = None
    elif started is None:
        raise ValueError(f"{what}: {status}, but without a start time")
    if status == "running":
        finished = None
    elif status == "finished" and finished is None:
        raise ValueError(f"{what}: finished, but without an end time")
    raw = json.loads(json.dumps(b["plan"])) if isinstance(b.get("plan"), dict) else {}
    ren = P.upgrade(raw)                           # before schema 11: moved anchors are stages now
    info = P.upgrade_additions(raw)                # before schema 12: frozen additions get ids, the yeast
    plan = plan_in(b.get("plan"))
    frozen = None
    if status != "planned":                        # the amounts as frozen at the start
        f = b.get("frozen")
        frozen = P.upgrade_frozen(f, info) if isinstance(f, dict) and {"stages", "sums"} <= set(f) else P.compute(plan)
    settings = B.clean_settings({**(b["settings"] if isinstance(b.get("settings"), dict) else {}), "tracker": "",
                                 **({"origin": origin} if origin else {})})
    if settings.get("experiment"):                 # the batches it was compared with are the other dashboard's
        settings["experiment"]["vs"] = []
    settings["moves"] = {ren.get(k, k): v for k, v in settings["moves"].items()}     # before schema 11
    tref = b.get("template") if isinstance(b.get("template"), dict) else {}
    tid = tmap.get(str(tref.get("uid")))
    if tid is None and tref.get("uid"):
        row = c.execute(f"SELECT id FROM templates WHERE uid=? AND {LIVE}", (str(tref["uid"]),)).fetchone()
        tid = row["id"] if row else None
    new = _x_name(c, "batches", name)
    created = B.num(b.get("created"))
    bid = _insert(c, "batches", uid=_x_uid(c, "batches", b.get("uid")), name=new, template_id=tid, status=status,
                  plan=json.dumps(plan), frozen=json.dumps(frozen) if frozen else None,
                  settings=json.dumps(settings), started=started, finished=finished,
                  **({"created": created} if created else {}))

    evs = _x_list(b, "events")
    lots, koji_lots = {}, set()                    # rice lot uid in the file -> id here; koji lots
    for j in sorted(range(len(evs)), key=lambda j: evs[j].get("kind") != "rice"):   # lots first: additions name them
        e = evs[j]
        data = dict(e["data"]) if isinstance(e.get("data"), dict) else {}
        for k in ("inv_lot", "kin_lot", "kasu_item"):    # lots and items of another inventory: not here
            data.pop(k, None)
        strip = lambda r: {x: v for x, v in r.items() if x not in ("inv_lot", "inv_item")} if isinstance(r, dict) else r
        for k in ("extras", "water_from", "pack", "bottles", "lots", "kin_lots", "rows"):
            if isinstance(data.get(k), list):
                data[k] = [strip(r) for r in data[k]]
        if isinstance(data.get("extras"), list):
            data["extras"] = [{**x, "lots": [strip(r) for r in x["lots"]]}
                              if isinstance(x, dict) and isinstance(x.get("lots"), list) else x for x in data["extras"]]
        if e.get("kind") == "consume" and not INV.lot_rows(data.get("rows")):
            continue                               # consumables of lots the file does not name
        if e.get("kind") == "task" and status == "planned":
            continue                               # ticks before the start (allowed before schema 11)
        if e.get("kind") == "addition":
            for k in ("kakemai_lot", "koji_lot"):
                if k in data:
                    data[k] = lots.get(data[k]) if isinstance(data[k], str) else None
                    if data[k] is None:
                        del data[k]
        if B.num(e.get("ts")) is None:
            raise ValueError(f"{what}, event {j + 1}: no time")
        x = _event_in({"ts": e["ts"], "kind": e.get("kind"), "data": data, "note": e.get("note") or "",
                       "excluded": e.get("excluded")})
        if isinstance(x, str):
            raise ValueError(f"{what}, event {j + 1}: {x}")
        ts, kind, data, note, excluded = x
        if status == "planned" and kind not in B.EVENT_KINDS_BEFORE_START:
            raise ValueError(f"{what}: planned, but with {kind} entries")
        created = B.num(e.get("created"))
        eid = _insert(c, "batch_events", uid=_x_uid(c, "batch_events", e.get("uid")), batch_id=bid, ts=ts,
                      kind=kind, data=json.dumps(data), note=note, excluded=int(excluded),
                      **({"created": created} if created else {}))
        if kind == "rice" and isinstance(e.get("uid"), str):
            lots[e["uid"]] = eid
            if data.get("kind") == "koji":
                koji_lots.add(e["uid"])

    logs = b.get("logs") if isinstance(b.get("logs"), dict) else {}
    n_temps = n_koji = 0
    tr = logs.get("tracker")
    if status != "planned" and isinstance(tr, dict):
        temps = _x_points(tr.get("temps"), 2, what)
        if temps:
            _insert(c, "snapshots", batch_id=bid, kind="tracker",
                    data=json.dumps({"device": str(tr.get("device") or "")[:60], "temps": temps}))
            n_temps = len(temps)
    koji = logs.get("koji") if isinstance(logs.get("koji"), dict) else {}
    for luid, r in koji.items():
        if luid not in koji_lots or not isinstance(r, dict):
            continue
        t0, t1 = B.num(r.get("t0")), B.num(r.get("t1"))
        if t0 is None or t1 is None or t1 <= t0:
            continue
        steps = [{"ts": B.num(s.get("ts")), "name": str(s.get("name") or "")[:60]}
                 for s in (r.get("steps") if isinstance(r.get("steps"), list) else [])[:500]
                 if isinstance(s, dict) and B.num(s.get("ts")) is not None]
        _insert(c, "snapshots", batch_id=bid, event_id=lots[luid], kind="koji",
                data=json.dumps({"t0": t0, "t1": t1, "steps": steps,
                                 "series": _x_points(r.get("series"), 5, what)}))
        n_koji += 1
    if status == "running":
        notes.append(f'"{new}" is running: choose its tracker in the batch settings to log on.')
    return {"id": bid, "name": new, "status": status, "events": len(evs), "tracker_temps": n_temps,
            "koji_runs": n_koji, **({"from": name} if new != name else {})}


@bp.route("/api/import", methods=["POST"])
def import_file():
    """An exchange file (export.json) -> new templates and batches; ?dry=1:
    only report what would be created."""
    if (request.content_length or 0) > IMPORT_MAX["bytes"]:
        return _err("the file is too large", 413)
    d = request.get_json(force=True, silent=True)
    if d is None:
        return _err("not a JSON file")
    try:
        return jsonify(import_bundle(d, dry=request.args.get("dry") in ("1", "true")))
    except ValueError as e:
        return _err(str(e))
    except sqlite3.IntegrityError as e:
        return _err(f"import failed: {e}", 409)


# ------------------------------------------------------------------ water
# Library and calculator for the brewing water (sake/water.py).
WATER_SEED = [                       # neutral starting points; own analyses are added in the dashboard
    {"name": "Distilled / RO water", "values": {k: 0.0 for k in W.MEASURED}, "bottle_l": 5.0,
     "note": "Demineralised, distilled or reverse-osmosis water: no minerals."},
    {"name": "Volvic", "values": {"Ca": 11.5, "Mg": 8.0, "Na": 11.6, "K": 6.2, "Cl": 13.5, "SO4": 8.1,
                                  "HCO3": 71.0, "NO3": 6.3, "Si": 14.8, "pH": 7.0},
     "note": "Manufacturer's mineral analysis; iron and manganese not declared."},
]
WATER_DEFAULTS = {"salts": ["epsom"], "profile": "okuda2022"}


def _water_item_data(src: dict) -> dict:
    """The fields of an inventory water item (sake/inventory.py) from a clean water source."""
    out = {"kind": "tap" if src["tap"] else "bottled"}
    if not src["tap"] and src["bottle_l"]:
        out["bottle_l"] = src["bottle_l"]
    if src["date"]:
        out["analysis"] = src["date"]
    out.update({k: v for k, v in src["values"].items() if v is not None})
    return out


def _water_settings(c) -> dict:
    raw = _meta(c, "water")
    d = json.loads(raw) if raw else {}
    d = d if isinstance(d, dict) else {}
    salts = d.get("salts") if isinstance(d.get("salts"), list) else WATER_DEFAULTS["salts"]
    prof = d.get("profile")
    return {"salts": [k for k in W.SALTS if k in salts],
            "profile": prof if isinstance(prof, (int, str)) and not isinstance(prof, bool) else "okuda2022",
            "order": W.clean_order(d.get("order")),
            "strength": d.get("strength") if d.get("strength") in W.STRENGTHS else "balanced"}


def _salt_prices(c) -> dict:
    """salt key -> price per kg: the inventory item linked to the salt (its
    last lot price, else its default price), else an item of the addition's
    name kept in g or kg."""
    inv, index = inventory_api.salt_items(c), inventory_api.price_index(c, None)
    out = {}
    for k, s in W.SALTS.items():
        hit = INV.lookup(index, s.addition, "g") if k not in inv else None
        out[k] = inv[k]["price"] if k in inv else hit["price"] if hit and not hit.get("convert") else None
    return out


def _wprofile(row) -> dict:
    return {**W.clean_profile(json.loads(row["data"] or "{}")), "id": row["id"], "uid": row["uid"],
            "key": None, "builtin": False, "name": row["name"], "updated": row["updated"]}


def _builtin_profiles() -> list[dict]:
    return [{**p, "id": None, "uid": None, "key": k, "builtin": True, "updated": None}
            for k, p in W.BUILTIN_PROFILES.items()]


@bp.route("/api/water")
def water():
    """Everything the water page needs: values, sources, profiles, salts, settings."""
    with _conn() as c:
        st, prices, inv = _water_settings(c), _salt_prices(c), inventory_api.salt_items(c)
        sources = inventory_api.waters(c)
        profiles = _builtin_profiles() + [_wprofile(r) for r in c.execute(
            f"SELECT * FROM water_profiles WHERE {LIVE} ORDER BY name COLLATE NOCASE")]
        currency = _currency(c)
    salts = [{"key": k, "name": s.name, "formula": s.formula, "addition": s.addition, "note": s.note,
              "fractions": s.fractions, "max_g_l": s.max_g_l, "price_kg": prices[k], "item": inv.get(k),
              "available": k in st["salts"]} for k, s in W.SALTS.items()]
    return jsonify(B._finite({"params": [{"key": k, "label": lbl, "unit": u} for k, lbl, u in W.PARAMS],
                              "sources": sources, "profiles": profiles, "salts": salts, "settings": st,
                              "strengths": list(W.STRENGTHS), "currency": currency}))


def _named_create(c, table, b, clean, label):
    name = str(b.get("name") or "").strip()[:60]
    if not name:
        return None, _err("name missing")
    data = clean({**b, "name": name})
    try:
        rid = _insert(c, table, name=name, data=json.dumps(data))
    except sqlite3.IntegrityError:
        return None, _err(f'a {label} named "{name}" already exists', 409)
    return c.execute(f"SELECT * FROM {table} WHERE id=?", (rid,)).fetchone(), None


def _named_item(c, table, rid, clean, label):
    row = c.execute(f"SELECT * FROM {table} WHERE id=? AND {LIVE}", (rid,)).fetchone()
    if not row:
        return None, _err(f"no such {label}", 404)
    if request.method == "DELETE":
        _delete(c, table, rid)
        return None, jsonify({"ok": True})
    if request.method == "PUT":
        old = _stale(row)
        if old:
            return None, old
        b = _body()
        name = str(b.get("name") or row["name"]).strip()[:60]
        data = clean({**json.loads(row["data"] or "{}"), **b, "name": name})
        try:
            _update(c, table, rid, name=name, data=json.dumps(data))
        except sqlite3.IntegrityError:
            return None, _err(f'a {label} named "{name}" already exists', 409)
        row = c.execute(f"SELECT * FROM {table} WHERE id=?", (rid,)).fetchone()
    return row, None


@bp.route("/api/water/profiles", methods=["POST"])
def water_profiles():
    """{name, note, limits}; {name, from: key | id} copies a profile."""
    b = _body()
    with _conn() as c:
        src = b.get("from")
        if src is not None:
            if isinstance(src, str) and src in W.BUILTIN_PROFILES:
                base = W.BUILTIN_PROFILES[src]
            else:
                r = _row_by_id(c, "water_profiles", src)
                if not r:
                    return _err("no such profile", 404)
                base = _wprofile(r)
            b = {"note": base["note"], "limits": base["limits"], **{k: v for k, v in b.items() if k != "from"}}
        row, err = _named_create(c, "water_profiles", b, W.clean_profile, "profile")
        return err or jsonify(_wprofile(row))


@bp.route("/api/water/profiles/<int:pid>", methods=["GET", "PUT", "DELETE"])
def water_profile_item(pid):
    with _conn() as c:
        row, out = _named_item(c, "water_profiles", pid, W.clean_profile, "profile")
        return out or jsonify(_wprofile(row))


@bp.route("/api/water/settings", methods=["PUT"])
def water_settings():
    """{salts: [keys selected], profile: key | id, order: [value keys, top first], strength}"""
    b = _body()
    with _conn() as c:
        st = _water_settings(c)
        if isinstance(b.get("salts"), list):
            st["salts"] = [k for k in W.SALTS if k in b["salts"]]
        if "profile" in b and isinstance(b["profile"], (int, str)) and not isinstance(b["profile"], bool):
            st["profile"] = b["profile"]
        if isinstance(b.get("order"), list):
            st["order"] = W.clean_order(b["order"])
        if B.one_of(b.get("strength"), W.STRENGTHS):
            st["strength"] = b["strength"]
        _meta_set(c, "water", json.dumps(st))
        return jsonify(_water_settings(c))


def _calc_sources(c, ids) -> list[dict]:
    """The inventory water items of these ids, in this order."""
    rows = {s["id"]: s for s in inventory_api.waters(c)}
    out = []
    for i in ids if isinstance(ids, list) else []:
        try:
            i = int(i)
        except (TypeError, ValueError):
            continue
        if i in rows and i not in [s["id"] for s in out]:
            out.append(rows[i])
    return out


def _amounts(b, sources):
    """litres per source (in the order of sources) and grams per salt key from a request."""
    lit = b.get("litres") if isinstance(b.get("litres"), dict) else {}
    litres = [B.num(lit.get(str(s["id"]))) or 0.0 for s in sources]
    gr = b.get("grams") if isinstance(b.get("grams"), dict) else {}
    grams = {k: B.num(gr.get(k)) for k in W.SALTS if B.num(gr.get(k))}
    return [max(0.0, x) for x in litres], {k: g for k, g in grams.items() if g > 0}


@bp.route("/api/water/calc", methods=["POST"])
def water_calc():
    """{sources: [ids], salts: [keys], profile: {limits}, volume_l, order?, strength?} -> {best, cheapest,
    same} (order and strength: else the settings); with manual: {litres: {id: L}, grams: {key: g}} ->
    {manual}: that blend evaluated."""
    b = _body()
    with _conn() as c:
        sources, prices, st = _calc_sources(c, b.get("sources")), _salt_prices(c), _water_settings(c)
    if not sources:
        return _err("select at least one water source")
    prof = W.clean_profile(b.get("profile"))
    if isinstance(b.get("manual"), dict):
        litres, grams = _amounts(b["manual"], sources)
        if not sum(litres):
            return _err("no water in the blend")
        return jsonify({"manual": W.mix(sources, litres, grams, prof, prices)})
    vol = B.num(b.get("volume_l"))
    if not vol:
        return _err("volume missing")
    salts = [k for k in B.as_list(b.get("salts")) if isinstance(k, str) and k in W.SALTS]
    order = W.clean_order(b["order"]) if isinstance(b.get("order"), list) else st["order"]
    strength = B.one_of(b.get("strength"), W.STRENGTHS, st["strength"])
    try:
        sug = W.suggest(sources, salts, prof, prices, order, strength)
    except Exception as e:                       # the LP must not take the page down
        return _err(f"no solution: {e}")
    out = {}
    for k, (shares, doses) in sug.items():
        litres, grams = W.realize_checked(shares, doses, vol, sources, prof, prices)
        out[k] = W.mix(sources, litres, grams, prof, prices)
    out["same"] = (out["best"]["litres"] == out["cheapest"]["litres"]
                   and out["best"]["grams"] == out["cheapest"]["grams"])
    out["sources"] = [s["id"] for s in sources]
    return jsonify(out)


@bp.route("/api/water/apply", methods=["POST"])
def water_apply():
    """{template_id | batch_id, sources: [ids], litres: {id: L}, grams: {key: g},
    profile: {ref, name}} -> the template / batch with the blend in its plan."""
    b = _body()
    with _conn() as c:
        sources = _calc_sources(c, b.get("sources"))
        litres, grams = _amounts(b, sources)
        if not sum(litres):
            return _err("no water in the blend")
        prof = b.get("profile") if isinstance(b.get("profile"), dict) else {}
        if b.get("template_id") is not None:
            table, row = "templates", _row_by_id(c, "templates", b["template_id"])
        else:
            table, row = "batches", _get_batch(c, b.get("batch_id"))
        if not row:
            return _err("no such template or batch", 404)
        if table == "batches" and row["status"] != "planned":
            return _err("the plan of a started batch is frozen", 409)
        links = {k: x["uid"] for k, x in inventory_api.salt_items(c).items()}
        plan = W.apply_to_plan(P.normalize(json.loads(row["plan"])), sources, litres, grams,
                               prof.get("ref"), str(prof.get("name") or ""), links)
        _update(c, table, row["id"], plan=json.dumps(P.normalize(plan)))
        row = c.execute(f"SELECT * FROM {table} WHERE id=?", (row["id"],)).fetchone()
        return jsonify(_template(row) if table == "templates" else _batch(row))


import inventory_api  # noqa: E402,F401  (inventory routes on bp; imported last, it uses this module)
import trace_api  # noqa: E402,F401  (traceability routes on bp, pro mode)
import sensory_api  # noqa: E402,F401  (Sensory view: sakes and their tastings)
import analysis_api  # noqa: E402,F401  (Analysis view: several batches side by side)
import lab_api  # noqa: E402,F401  (Lab: pasteurisation, titration)
import changelog  # noqa: E402,F401  (the history of a batch on bp; the change log: changelog.bp)
