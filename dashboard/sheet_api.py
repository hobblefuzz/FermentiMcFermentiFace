"""Import of spreadsheet data on the brewing blueprint (sake/sheet.py reads it,
mcp_server.py offers it to Claude, import_guide.py explains it).

  POST   /api/import/sheet[?dry=1]   recipes, batches with their history, partners, inventory
                                     items with lots, sakes with tastings; dry: only check, with
                                     what the dashboard would compute, to compare with the sheet
  GET    /api/import/sheet           the last imports that can be taken back
  DELETE /api/import/sheet/<id>      take an import back

One import is one transaction: with a problem nothing is written. Records that
exist (same name) are left as they are and not created twice, so an import can
be repeated; only new lots are added to an item that exists. Taking back hides
what the import created (as deleting by hand does), except what was changed or
used since.
"""

from __future__ import annotations

import datetime
import json
import sqlite3
import time
import uuid

from flask import jsonify, request

import brewing as BR
import inventory_api as IA
from sake import inventory as I
from sake import plan as P
from sake import schedule as S
from sake import sheet as SH

bp = BR.bp
LIVE = BR.LIVE
APP = "spreadsheet"
KEEP = 30                       # imports that can be taken back
SAMPLES = 5                     # computed measurements per batch in the report


def fmt(ts) -> str | None:
    return None if ts is None else datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")


def _r(v, d=1):
    return None if v is None else round(v, d)


def _names(c, table: str) -> dict:
    """folded name -> id of the live records of a table."""
    return {SH.fold(r["name"]): r["id"] for r in c.execute(f"SELECT id, name FROM {table} WHERE {LIVE} ORDER BY id DESC")}


# ---------------------------------------------------------------- report
def recipe_view(plan: dict) -> dict:
    """The amounts of a plan, to compare with the sheet."""
    p = P.normalize(plan)
    a, at = P.compute(p), S.added_at(p)
    return {"rice_g": _r(a["rice_g"]), "koji_g": _r(a["koji_g"]), "kakemai_g": _r(a["kakemai_g"]), "water_ml": _r(a["water_ml"]),
            "moromi_day_1": p["tome_stage"],
            "stages": [{"name": s["name"], "day": s["day"], **({} if S.is_step(q) else {
                "kakemai_g": _r(s["kakemai_g"]), "koji_g": _r(s["koji_g"]), "water_ml": _r(s["water_ml"])})}
                for s, q in zip(a["stages"], p["stages"])],
            "additions": [{"name": x["name"], "amount": _r(x["amount"], 3), "unit": x["unit"], "stage": at[x["id"]]["stage"],
                           "after_days": at[x["id"]]["offset"]} for x in a["additions"]]}


def batch_view(c, bid: int) -> dict:
    """What a batch holds, with a few of its measurements as computed here."""
    b, evs, snap = BR._batch(BR._get_batch(c, bid)), BR._events(c, bid), BR._snapshots(c, bid)
    kinds = {}
    for e in evs:
        kinds[e["kind"]] = kinds.get(e["kind"], 0) + 1
    out = {"started": fmt(b["started"]), "finished": fmt(b["finished"]), "entries": kinds,
           "temperatures": len((snap["tracker"] or {}).get("temps") or []), "koji_logs": len(snap["koji"])}
    if b["started"] and kinds.get("measurement"):
        temps = [tuple(p) for p in (snap["tracker"] or {}).get("temps") or []]
        _, rows, _, _, s, _, _ = BR.B.evaluate(b, evs, temps)
        n = len(rows)
        pick = sorted({round(i * (n - 1) / (SAMPLES - 1)) for i in range(SAMPLES)}) if n > SAMPLES else range(n)
        out["moromi_day_1"] = fmt(s.tomezoe_ts)
        out["computed"] = [{k: v for k, v in {
            "time": fmt(rows[i].ts), "moromi_day": _r(rows[i].moromi_day), "sg": _r(rows[i].sg, 4), "baume": _r(rows[i].baume, 2),
            "smv": _r(rows[i].smv), "abv": _r(rows[i].abv)}.items() if v is not None} for i in pick]
    return out


# ---------------------------------------------------------------- writing
class Writer:
    """Writes what sake/sheet.py read; ids: {table: [ids created]}."""

    def __init__(self, c):
        self.c, self.ids = c, {}
        self.skipped, self.partners = [], _names(c, "partners")

    def insert(self, table: str, **cols) -> int:
        rid = BR._insert(self.c, table, **cols)
        self.ids.setdefault(table, []).append(rid)
        return rid

    def skip(self, kind: str, name: str, why="exists already, left as it is"):
        self.skipped.append({"kind": kind, "name": name, "why": why})

    def add_partners(self, rows: list, items: list) -> list:
        """The partners given and those only named by items and lots, with the
        roles they have there."""
        roles, names = {}, {}
        for it in items:
            for who, role in [(it["manufacturer"], "manufacturer"), (it["supplier"], "supplier"),
                              *((l["supplier"], "supplier") for l in it["lots"])]:
                if who:
                    names.setdefault(SH.fold(who), who)
                    roles.setdefault(SH.fold(who), set()).add(role)
        given, made = {SH.fold(p["name"]) for p in rows}, []
        rows = rows + [{"name": n[:80], "data": {"roles": [], "contact": {}, "note": ""}} for k, n in names.items() if k not in given]
        for p in rows:
            key = SH.fold(p["name"])
            if key in self.partners:
                if key in given:
                    self.skip("partner", p["name"])
                continue
            has = set(p["data"]["roles"]) | roles.get(key, set())
            self.partners[key] = self.insert("partners", name=p["name"], data=json.dumps(
                {**p["data"], "roles": [r for r in I.ROLES if r in has]}))
            made.append({"name": p["name"], "roles": [r for r in I.ROLES if r in has]})
        return made

    def add_sakes(self, rows: list) -> list:
        have, made = _names(self.c, "sakes"), []
        for s in rows:
            if SH.fold(s["name"]) in have:
                self.skip("sake", s["name"])
                continue
            sid = self.insert("sakes", name=s["name"], data=json.dumps(s["data"]), note=s["note"])
            for t in s["tastings"]:
                self.insert("sake_tastings", sake_id=sid, ts=t["ts"], data=json.dumps(t["data"]), note=t["note"])
            made.append({"name": s["name"], "tastings": len(s["tastings"])})
        return made

    def add_items(self, rows: list) -> list:
        partner = lambda n: self.partners.get(SH.fold(n)) if n else None
        made = []
        for it in rows:
            old = next((r for r in self.c.execute(f"SELECT * FROM inv_items WHERE category=? AND {LIVE}", (it["category"],))
                        if SH.fold(r["name"]) == SH.fold(it["name"])), None)
            lots, unit = it["lots"], it["unit"]
            if old:
                iid = old["id"]
                there = {(r["code"], round(r["received"] / SH.DAY), r["qty"]) for r in self.c.execute(
                    "SELECT l.code, l.received, m.qty FROM inv_lots l JOIN inv_moves m ON m.lot_id=l.id AND m.kind='receipt' "
                    "AND m.deleted IS NULL WHERE l.item_id=? AND l.deleted IS NULL", (iid,))}
                lots = [l for l in lots if (l["code"], round(l["received"] / SH.DAY), l["qty"]) not in there]
                self.skip("item", it["name"], "exists already, left as it is" + (f"; {len(lots)} new lots added" if lots else ""))
                if lots and old["unit"] != unit:
                    raise ValueError(f'item "{it["name"]}" exists and is kept in {old["unit"]}, not in {unit}: give its lots in '
                                     f'{old["unit"]}')
            else:
                data = dict(it["data"])
                if it["category"] == I.CELLAR:            # a bottle of a sake of the Sensory view
                    sid = _names(self.c, "sakes").get(SH.fold(it["name"]))
                    if sid and IA._cellar_item(self.c, sid):
                        raise ValueError(f'the sake "{it["name"]}" is in the cellar already')
                    data["sake_id"] = sid or self.insert("sakes", name=it["name"], data="{}", note="")
                iid = self.insert("inv_items", category=it["category"], name=it["name"], unit=unit, min_stock=it["min_stock"],
                                  price=it["price"], manufacturer_id=partner(it["manufacturer"]),
                                  supplier_id=partner(it["supplier"]), data=json.dumps(data), note=it["note"])
            for l in lots:
                lid = self.insert("inv_lots", item_id=iid, origin="purchase", code=l["code"], supplier_id=partner(l["supplier"]),
                                  received=l["received"], best_before=l["best_before"], price=l["price"], blocked=l["blocked"],
                                  data=json.dumps(l["data"]), note=l["note"])
                self.insert("inv_moves", lot_id=lid, ts=l["received"], kind="receipt", qty=l["qty"])
                if l["left"] is not None and l["left"] != l["qty"]:       # used before the dashboard kept the books
                    self.insert("inv_moves", lot_id=lid, ts=max(l["received"], time.time()), kind="correct",
                                qty=l["left"] - l["qty"], note="stock at the import")
            if lots or not old:
                made.append({"category": it["category"], "name": it["name"], "lots": len(lots), "unit": unit,
                             "stock": sum(l["qty"] if l["left"] is None else l["left"] for l in lots)})
        return made


def run(d, dry: bool) -> dict:
    """Check, and unless dry write, one import; {"problems": [...]} if it cannot be."""
    out = {"dry": dry, "problems": [], "warnings": [], "recipes": [], "batches": [], "partners": [], "items": [], "sakes": [],
           "skipped": []}
    try:
        with BR._conn() as c:
            pool, tpls = {}, {}
            for r in c.execute(f"SELECT * FROM templates WHERE {LIVE}").fetchall():
                plan = P.normalize(json.loads(r["plan"]))
                tpls[SH.fold(r["name"])] = {"uid": r["uid"], "name": r["name"],
                                            "plan": {**plan, "reference": BR._x_reference(c, plan, pool)}}
            sheet = SH.Sheet(IA._cats(c), tpls, time.time())
            got = sheet.read(d)
            out["problems"], out["warnings"] = sheet.problems, sheet.warnings
            if out["problems"]:
                return out
            w, have = Writer(c), _names(c, "batches")
            for kind, key, there in (("recipe", "templates", tpls), ("batch", "batches", have)):
                for x in got[key]:
                    if SH.fold(x["name"]) in there:
                        w.skip(kind, x["name"])
                got[key] = [x for x in got[key] if SH.fold(x["name"]) not in there]
            for b in got["batches"]:                      # a recipe that was here before, not the one given
                t = b["template"] and sheet.recipes.get(next((k for k, v in sheet.recipes.items() if v["uid"] == b["template"]["uid"]), ""))
                if t and SH.fold(t["name"]) in tpls:
                    b["template"] = {"uid": tpls[SH.fold(t["name"])]["uid"]}
            res = {"app": APP, "exported": None, "references": [], "templates": [], "batches": [], "notes": []}
            BR._x_write(c, res, {r["uid"]: r for r in (*pool.values(), *got["references"])}, got["templates"], got["batches"])
            w.ids.update({"templates": [t["id"] for t in res["templates"]], "batches": [b["id"] for b in res["batches"]],
                          "reference_curves": [r["id"] for r in res["references"] if not r["existing"]]})
            plans = {t["id"]: x["plan"] for t, x in zip(res["templates"], got["templates"])}
            rid = lambda x: {} if dry else {"id": x["id"]}          # tried ids mean nothing
            out["recipes"] = [{"name": t["name"], **rid(t), **recipe_view(plans[t["id"]])} for t in res["templates"]]
            out["batches"] = [{"name": b["name"], **rid(b), "status": b["status"], **batch_view(c, b["id"])}
                              for b in res["batches"]]
            out["partners"] = w.add_partners(got["partners"], got["items"])
            out["sakes"] = w.add_sakes(got["sakes"])
            out["items"] = w.add_items(got["items"])
            out["skipped"] = w.skipped
            if out["items"]:
                out["currency"] = BR._currency(c)
            if dry:
                raise BR._DryRun
            ids = {k: v for k, v in w.ids.items() if v}
            if ids:
                out["import_id"] = uuid.uuid4().hex[:8]
                entry = {"id": out["import_id"], "ts": time.time(), "who": BR._who(), "ids": ids}
                BR._meta_set(c, "imports", json.dumps((imports(c) + [entry])[-KEEP:]))
    except BR._DryRun:
        pass
    except (ValueError, sqlite3.IntegrityError) as e:
        out["problems"] = [str(e)]
    return out


def imports(c) -> list:
    return json.loads(BR._meta(c, "imports") or "[]")


@bp.route("/api/import/sheet", methods=["GET", "POST"])
def import_sheet():
    if request.method == "GET":
        with BR._conn() as c:
            return jsonify([{"id": i["id"], "ts": i["ts"], "who": i["who"], "records": {k: len(v) for k, v in i["ids"].items()}}
                            for i in reversed(imports(c))])
    if (request.content_length or 0) > BR.IMPORT_MAX["bytes"]:
        return BR._err("too much for one import: split it", 413)
    d = request.get_json(force=True, silent=True)
    if d is None:
        return BR._err("not JSON")
    out = BR.B._finite(run(d, dry=request.args.get("dry") in ("1", "true")))
    if out["problems"] and not out["dry"]:
        n = len(out["problems"])
        return jsonify({**out, "ok": False, "error": f"nothing imported, {n} problem{'s' if n > 1 else ''}: "
                                                     + "; ".join(out["problems"][:5]) + ("; … (dry=1 lists all)" if n > 5 else "")}), 400
    return jsonify(out)


# ---------------------------------------------------------------- taking back
def _undo(c, entry: dict) -> tuple[dict, list]:
    """Hide the records of an import; (how many per table, what stays and why)."""
    ids, done, gone, kept = entry["ids"], entry["ts"], {}, []

    def live(table):
        q = f"SELECT * FROM {table} WHERE id=? AND {LIVE}"
        return [r for r in (c.execute(q, (i,)).fetchone() for i in ids.get(table, [])) if r]

    def drop(table, rid):
        BR._delete(c, table, rid)
        gone[table] = gone.get(table, 0) + 1

    for b in live("batches"):
        later = c.execute("SELECT 1 FROM batch_events WHERE batch_id=? AND updated>? LIMIT 1", (b["id"], done)).fetchone()
        if b["updated"] > done or later:
            kept.append(f'batch "{b["name"]}": changed since')
            continue
        try:
            IA.drop_batch(c, b["id"])
        except IA.BookingError as e:
            kept.append(f'batch "{b["name"]}": {e}')
            continue
        drop("batches", b["id"])

    lots = {l["id"]: l for l in live("inv_lots")}
    mine = set(ids.get("inv_moves", []))
    for l in lots.values():
        it = c.execute("SELECT name FROM inv_items WHERE id=?", (l["item_id"],)).fetchone()
        moves = c.execute(f"SELECT id FROM inv_moves WHERE lot_id=? AND {LIVE}", (l["id"],)).fetchall()
        if l["updated"] > done or any(m["id"] not in mine for m in moves):
            kept.append(f'lot {l["code"] or "without number"} of "{it["name"]}": changed or used since')
            continue
        for m in moves:
            drop("inv_moves", m["id"])
        drop("inv_lots", l["id"])
    for it in live("inv_items"):
        if it["updated"] > done or c.execute(f"SELECT 1 FROM inv_lots WHERE item_id=? AND {LIVE}", (it["id"],)).fetchone():
            kept.append(f'item "{it["name"]}": changed or used since')
        else:
            drop("inv_items", it["id"])
    for p in live("partners"):
        used = any(c.execute(q, (p["id"],)).fetchone() for q in (
            f"SELECT 1 FROM inv_items WHERE manufacturer_id=? AND {LIVE}", f"SELECT 1 FROM inv_items WHERE supplier_id=? AND {LIVE}",
            f"SELECT 1 FROM inv_lots WHERE supplier_id=? AND {LIVE}", f"SELECT 1 FROM inv_moves WHERE partner_id=? AND {LIVE}"))
        if used or p["updated"] > done:
            kept.append(f'partner "{p["name"]}": changed or used since')
        else:
            drop("partners", p["id"])
    for s in live("sakes"):
        later = c.execute("SELECT 1 FROM sake_tastings WHERE sake_id=? AND updated>? LIMIT 1", (s["id"], done)).fetchone()
        if s["updated"] > done or later or IA._cellar_item(c, s["id"]):
            kept.append(f'sake "{s["name"]}": changed or in the cellar')
        else:
            drop("sakes", s["id"])                        # its tastings stay with it, hidden too
    for t in live("templates"):
        if t["updated"] > done:
            kept.append(f'recipe "{t["name"]}": changed since')
        else:
            drop("templates", t["id"])
    users = BR._ref_users(c)
    for r in live("reference_curves"):
        if r["updated"] > done or any(users.get(r["id"], {}).values()):
            kept.append(f'reference course "{r["name"]}": changed or used')
        else:
            drop("reference_curves", r["id"])
    return gone, kept


@bp.route("/api/import/sheet/<iid>", methods=["DELETE"])
def import_undo(iid):
    with BR._conn() as c:
        rows = imports(c)
        entry = next((i for i in rows if i["id"] == iid), None)
        if not entry:
            return BR._err("no such import (or taken back already)", 404)
        gone, kept = _undo(c, entry)
        BR._meta_set(c, "imports", json.dumps([i for i in rows if i["id"] != iid]))
        return jsonify({"ok": True, "removed": gone, "kept": kept})
