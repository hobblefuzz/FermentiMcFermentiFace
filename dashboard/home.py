"""The Home page (start page): what needs attention, the running batches, the
tasks of the next days, the devices, the latest tastings and the sake cellar,
by the parts switched on (prefs.py: devices, brewing, sensory).

  GET /api/home   {now, parts, attention, batches, tasks, timers, devices,
                   tastings, cellar}; a part switched off gives None (devices,
                   batches/tasks, tastings/cellar)

attention  what to do, worst first: {level: bad | warn, text, link}
           brewing   tasks overdue (open, before today), the NaOH factor older
                     than its limit (titration settings) while a batch runs
           devices   fermenter offline while a profile runs, over-temperature,
                     core sensor fault; a tracker outside its alarm limits, a
                     tracker without signal that feeds a running batch
           always    inventory: expired, blocked, below zero, best-before soon,
                     below the minimum stock (sake cellar bottles: in cellar)
batches    each running batch: day, moromi day, the latest Baume / ABV / SMV
           and the change per day, the forecast's end, its tracker's
           temperature now, its warnings
tasks      open tasks of the running batches from today on for DAYS days
           (oldest first; with action: logged on the batch page)
timers     running timers (timers.py)
tastings   the latest LAST_TASTINGS tastings, of other sakes and own batches
cellar     bottles in the sake cellar: total, sakes, those to drink soon

The batch values are read uncached here (integrations.running); the cache of
integrations.collect stays for MQTT / InfluxDB.
"""

from __future__ import annotations

import datetime
import json
import time

from flask import Blueprint, current_app, jsonify

import brewing as BR
import integrations as IN
import inventory_api as IA
import prefs
import timers as TM
from sake import tasting as TS

bp = Blueprint("home", __name__)
LIVE = BR.LIVE
DAYS = 3                 # tasks of today and the next days
LAST_TASTINGS = 5
MAX_INV = 6              # inventory warnings listed, the rest counted
HIDE_CODES = {"method_density", "method_abv"}    # batch warnings not repeated on the Home page
DAY = 86400


def _midnight(now: float) -> float:
    d = datetime.datetime.fromtimestamp(now).date()
    return datetime.datetime.combine(d, datetime.time()).timestamp()


def _date(ts) -> str:
    return datetime.datetime.fromtimestamp(ts).strftime("%d.%m.") if ts else "–"


def _day(iso) -> str:
    return ".".join(reversed(iso.split("-"))) if iso else "–"


def _short(s, n=60) -> str:
    s = " ".join(str(s or "").split())
    return s if len(s) <= n else s[:n - 1] + "…"


# ------------------------------------------------------------------ parts
def _batches(app, now: float, trackers: dict) -> list[dict]:
    out = []
    for b in IN.running(app, now):
        t = trackers.get(b["tracker"]) if b.get("tracker") else None
        out.append({k: b.get(k) for k in (
            "id", "name", "started", "day", "moromi_day", "pressed", "baume", "abv", "smv", "delta_be", "last_measurement", "target_date",
            "final_baume", "abv_at_target", "next_task", "next_task_time", "overdue_tasks", "warnings", "tracker",
            "open_tasks")}
            | {"temp": t and t.get("temp"), "temp_ts": t and t.get("ts"), "tracker_online": t and t.get("online"),
               # a change of the ways of measuring is for the batch page, not the overview
               "warnings": [w for c, w in zip(b.get("warning_codes") or [], b.get("warnings") or [])
                            if c not in HIDE_CODES] if b.get("warning_codes") else b.get("warnings")})
    return out


def _tasks(batches: list[dict], now: float) -> tuple[list[dict], list[dict]]:
    """(tasks from today on for DAYS days, overdue tasks) of the running batches."""
    t0 = _midnight(now)
    t1 = _midnight(t0 + (DAYS + 0.5) * DAY)
    soon, late = [], []
    for b in batches:
        for t in b.pop("open_tasks") or []:
            if t.get("ts") is None:
                continue
            x = {**t, "batch_id": b["id"], "batch": b["name"]}
            if t["ts"] < t0:
                late.append(x)
            elif t["ts"] < t1:
                soon.append(x)
    return sorted(soon, key=lambda t: t["ts"]), sorted(late, key=lambda t: t["ts"])


def _naoh(c, now: float) -> dict | None:
    """The NaOH factor older than its limit (only asked while a batch runs)."""
    row = c.execute(f"SELECT ts FROM lab_records WHERE kind='naoh_factor' AND {LIVE} ORDER BY ts DESC LIMIT 1").fetchone()
    if not row:
        return None
    m = c.execute("SELECT value FROM meta WHERE key='titration'").fetchone()
    from sake import titration as TI
    limit = TI.model(json.loads(m["value"]) if m else None)["f_age_days"]
    age = (now - row["ts"]) / DAY
    return {"age": int(age), "limit": int(limit)} if age > limit else None


def _attention(now, parts, batches, late, ferm, trackers, inv, naoh) -> list[dict]:
    out = []
    add = lambda level, text, link: out.append({"level": level, "text": text, "link": link})
    if parts["brewing"]:
        by = {}
        for t in late:
            by.setdefault((t["batch_id"], t["batch"]), []).append(t)
        for (bid, name), ts in by.items():
            first = ts[0]
            more = f" and {len(ts) - 1} more" if len(ts) > 1 else ""
            add("warn", f"{name}: task overdue since {_date(first['ts'])}: {_short(first['name'])}{more}",
                f"#batches/{bid}/stages")
        if naoh:
            add("warn", f"NaOH factor F is {naoh['age']} days old (limit {naoh['limit']} days): standardise it again",
                "#titration")
    if parts["devices"] and ferm:
        if ferm["online"]:
            if ferm["chamber_alarm"]:
                add("bad", f"Fermenter: over-temperature, chamber {ferm['chamber']} °C", "#fermenter")
            if ferm["core_fault"]:
                add("bad", "Fermenter: core sensor fault", "#fermenter")
        elif ferm.get("seen") and ferm.get("profile_running"):
            add("bad", f"Fermenter offline since {_date(ferm['seen'])} {time.strftime('%H:%M', time.localtime(ferm['seen']))}"
                       f" while a profile runs", "#fermenter")
    if parts["devices"] or parts["brewing"]:
        feeding = {}
        for b in batches or []:
            if b.get("tracker"):
                feeding.setdefault(b["tracker"], []).append(b["name"])
        for dev, t in (trackers or {}).items():
            temp, lo, hi = t.get("temp"), t.get("alarm_min"), t.get("alarm_max")
            if parts["devices"] and temp is not None and t["online"]:
                if lo is not None and temp < lo:
                    add("bad", f"Tracker {dev}: {temp} °C, below its alarm limit {lo} °C", "#tracker")
                elif hi is not None and temp > hi:
                    add("bad", f"Tracker {dev}: {temp} °C, above its alarm limit {hi} °C", "#tracker")
            if dev in feeding and not t["online"] and t.get("seen"):
                add("bad", f"Tracker {dev}: no signal since {_date(t['seen'])}, it feeds {', '.join(feeding[dev])}",
                    "#tracker" if parts["devices"] else "#batches")
    if inv:
        shown = [w for w in inv if w.get("category") != IA.I.CELLAR]
        for w in shown[:MAX_INV]:
            add("bad" if w["code"] in ("expired", "blocked", "negative") else "warn", _inv_text(w),
                f"#inventory/{w['item_id']}")
        if len(shown) > MAX_INV:
            add("warn", f"{len(shown) - MAX_INV} more in the inventory", "#inventory")
    return sorted(out, key=lambda a: a["level"] != "bad")


def _inv_text(w: dict) -> str:
    lot = f" (lot {w['lot']})" if w.get("lot") else ""
    if w["code"] == "expired":
        return f"{w['name']}{lot}: best-before {_day(w.get('best_before'))} has passed"
    if w["code"] == "blocked":
        return f"{w['name']}{lot}: blocked, still in stock"
    if w["code"] == "negative":
        return f"{w['name']}{lot}: stock below zero: count it"
    if w["code"] == "soon":
        return f"{w['name']}{lot}: best-before {_day(w.get('best_before'))}, in {w.get('days_left')} days"
    return f"{w['name']}: {IN._r(w['stock'])} {w['unit']}, below the minimum {IN._r(w['min_stock'])} {w['unit']}"


def _tastings(c) -> list[dict]:
    rows = []
    for r in c.execute(f"SELECT t.id, t.ts, t.data, t.sake_id, s.name FROM sake_tastings t JOIN sakes s ON s.id=t.sake_id "
                       f"WHERE t.deleted IS NULL AND s.deleted IS NULL ORDER BY t.ts DESC, t.id DESC LIMIT ?",
                       (LAST_TASTINGS,)):
        rows.append({"ts": r["ts"], "name": r["name"], "kind": "sake", "link": f"#sensory/{r['sake_id']}",
                     "data": json.loads(r["data"] or "{}")})
    for r in c.execute(f"SELECT e.ts, e.data, e.batch_id, b.name FROM batch_events e JOIN batches b ON b.id=e.batch_id "
                       f"WHERE e.kind='tasting' AND e.deleted IS NULL AND b.deleted IS NULL ORDER BY e.ts DESC, e.id DESC "
                       f"LIMIT ?", (LAST_TASTINGS,)):
        rows.append({"ts": r["ts"], "name": r["name"], "kind": "batch", "link": f"#sensory/batch/{r['batch_id']}",
                     "data": json.loads(r["data"] or "{}")})
    rows = sorted(rows, key=lambda x: -x["ts"])[:LAST_TASTINGS]
    terms = {t["key"]: t["label"] for g in TS.vocab()["groups"] for t in g["terms"]}
    ssi = {s["key"]: s["label"] for s in TS.vocab()["ssi"]}
    out = []
    for x in rows:
        d = TS.upgrade(x.pop("data"))
        out.append({**x, "rating": d.get("rating"), "taster": d.get("taster"),
                    "ssi": ssi.get(TS.ssi_type(d.get("scores"))),
                    "aromas": [terms.get(k, k) for k in (d.get("aromas") or [])[:3]],
                    "faults": [terms.get(k, k) for k in (d.get("faults") or [])]})
    return out


def _cellar(items: list[dict]) -> dict | None:
    cel = [it for it in items if it["category"] == IA.I.CELLAR]
    if not cel:
        return None
    soon = []
    for it in cel:
        sid = (it.get("data") or {}).get("sake_id")
        for l in it["lots"]:
            if l["stock"] > 1e-9 and not l["blocked"] and l["status"] in ("soon", "expired"):
                soon.append({"name": it["name"], "sake_id": sid, "left": l["stock"], "drink_by": l["best_before"],
                             "status": l["status"]})
    stock = {it["id"]: it["state"]["stock"] for it in cel}
    return {"bottles": round(sum(max(0.0, v) for v in stock.values()), 6),
            "sakes": sum(1 for v in stock.values() if v > 1e-9),
            "soon": sorted(soon, key=lambda x: x["drink_by"] or "")}


# ------------------------------------------------------------------ endpoint
@bp.route("/api/home")
def home():
    app, now = current_app._get_current_object(), time.time()
    p = prefs.load()
    parts = {k: p[k] for k in prefs.PARTS}
    ferm = trackers = None
    try:
        ferm, trackers = IN.devices_now(app, now)
    except Exception as e:                               # noqa: BLE001 - no device part (e.g. no telemetry here)
        print(f"[home] devices: {e}", flush=True)
    batches = tasks = late = None
    if parts["brewing"]:
        batches = _batches(app, now, trackers or {})
        tasks, late = _tasks(batches, now)
    with BR._conn() as c:
        items, _, _ = IA._load(c)
        naoh = _naoh(c, now) if batches else None
        tastings = _tastings(c) if parts["sensory"] else None
    inv = IA.I.warnings(items)
    tl = TM.load()["timers"]
    return jsonify(BR.B._finite({
        "now": now, "parts": parts,
        "attention": _attention(now, parts, batches, late or [], ferm, trackers, inv, naoh),
        "batches": batches, "tasks": tasks,
        "timers": [TM.view(t, now) for t in tl],
        "devices": {"fermenter": ferm, "trackers": trackers} if parts["devices"] and ferm is not None else None,
        "tastings": tastings,
        "cellar": _cellar(items) if parts["sensory"] else None,
    }))
