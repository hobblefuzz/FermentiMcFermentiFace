"""Timers: soaking, steaming and free timers (batch page).

Kept on the server (data/timers.json, not part of backups), so they run on
while the browser is closed and survive a restart of the dashboard.

  countdown   runs to its duration, then on (overtime) until it is stopped;
              a push when it runs out (notifications, event "timers") and
              optionally a reminder some minutes before
  stopwatch   counts up until it is stopped

A timer can belong to a batch and to a rice lot of it (field soak_h or
steam_min, one timer per lot and field): stopping it with record writes the
time into the lot (soak_h in hours, steam_min in minutes) as an edit of the
lot. The browser asks first when the lot has a time already.

Endpoints:
  GET    /api/timers              running timers (elapsed / remaining s) and the server time
  POST   /api/timers              {mode: countdown | stopwatch, duration_s, remind_s?, label?,
                                   batch_id?, lot?: event id, field?: soak_h | steam_min}
  PUT    /api/timers/<id>         {label?, duration_s?, remind_s?}   e.g. 5 min more
  POST   /api/timers/<id>/stop    {record: bool}: elapsed, what was written into the lot
  DELETE /api/timers/<id>         cancel, nothing recorded
"""

from __future__ import annotations

import datetime
import json
import os
import threading
import time

from flask import Blueprint, jsonify, request

import brewing
import notify

bp = Blueprint("timers", __name__)

FILE = "timers.json"
TICK = 2                         # s between checks
MAX_TIMERS = 20
MAX_S = 7 * 86400
MODES = ("countdown", "stopwatch")
FIELDS = {"soak_h": ("Soak", 3600.0, 3), "steam_min": ("Steam", 60.0, 1)}   # label, s per unit, decimals

DATA = None
_lock = threading.RLock()


def init(app, data_dir: str):
    global DATA
    DATA = data_dir
    app.register_blueprint(bp)


# ------------------------------------------------------------------ storage
def _path():
    return os.path.join(DATA, FILE)


def load() -> dict:
    try:
        with open(_path()) as f:
            d = json.load(f)
        if isinstance(d, dict) and isinstance(d.get("timers"), list):
            return {"seq": int(d.get("seq") or 0), "timers": d["timers"]}
    except (OSError, ValueError, TypeError):
        pass
    return {"seq": 0, "timers": []}


def save(d: dict):
    tmp = _path() + ".tmp"
    with open(tmp, "w") as f:
        json.dump(d, f, indent=1, ensure_ascii=False)
    os.replace(tmp, _path())


def view(t: dict, now: float) -> dict:
    """A timer for the browser: with elapsed, remaining (countdown) and end."""
    el = max(0.0, now - t["started"])
    out = {**t, "elapsed_s": round(el, 1)}
    if t["mode"] == "countdown":
        out["ends"] = t["started"] + t["duration_s"]
        out["remaining_s"] = round(out["ends"] - now, 1)
    return out


# ------------------------------------------------------------------ checks
def _num(v, what, lo=0.0, hi=MAX_S):
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise ValueError(f"{what}: a number") from None
    if not lo <= f <= hi:
        raise ValueError(f"{what}: {lo:g} to {hi:g}")
    return f


def _hm(ts) -> str:
    return datetime.datetime.fromtimestamp(ts).strftime("%H:%M")


def dur(s: float) -> str:
    """4 h 12 min, 12 min 30 s, 45 s."""
    s = int(round(s))
    h, m, sec = s // 3600, s % 3600 // 60, s % 60
    if h:
        return f"{h} h {m} min" if m else f"{h} h"
    if m:
        return f"{m} min {sec} s" if sec else f"{m} min"
    return f"{sec} s"


def new_timer(body: dict, timers: list, seq: int, now: float) -> dict:
    """A checked timer from a request body; ValueError / LookupError."""
    mode = body.get("mode") or "countdown"
    if mode not in MODES:
        raise ValueError("mode: countdown or stopwatch")
    t = {"id": f"t{seq}", "mode": mode, "started": now, "duration_s": None, "remind_s": None,
         "batch_id": None, "lot": None, "field": None, "reminded": False, "fired": False}
    if mode == "countdown":
        t["duration_s"] = _num(body.get("duration_s"), "Duration [s]", 1)
        if body.get("remind_s") not in (None, "", 0):
            t["remind_s"] = _num(body["remind_s"], "Reminder [s]", 1, t["duration_s"] - 1)
    label = " ".join(str(body.get("label") or "").split())[:80]
    if body.get("batch_id") is not None:
        bid = int(_num(body["batch_id"], "batch_id", 1, 1e12))
        if brewing.batch_name(bid) is None:
            raise LookupError("no such batch")
        t["batch_id"] = bid
    if body.get("lot") is not None:
        if t["batch_id"] is None:
            raise ValueError("a lot needs its batch_id")
        field = body.get("field")
        if field not in FIELDS:
            raise ValueError("field: soak_h or steam_min")
        eid = int(_num(body["lot"], "lot", 1, 1e12))
        lot = brewing.rice_lot(t["batch_id"], eid)
        if lot is None:
            raise LookupError("no such rice lot")
        if any(x.get("lot") == eid and x.get("field") == field for x in timers):
            raise FileExistsError(f"a {FIELDS[field][0].lower()} timer runs for this lot already")
        t.update(lot=eid, field=field)
        label = label or f"{FIELDS[field][0]} {lot['data'].get('name') or 'lot'}"
    t["label"] = label or "Timer"
    return t


# ------------------------------------------------------------------ the clock
def due(t: dict, now: float) -> list[dict]:
    """The messages a countdown owes at `now`; marks them as sent in `t`."""
    if t["mode"] != "countdown":
        return []
    end = t["started"] + t["duration_s"]
    link = (notify.load().get("base_url") or "").rstrip("/")
    link = f"{link}/#batches/{t['batch_id']}" if link and t.get("batch_id") else (f"{link}/#batches" if link else "")
    out = []
    if not t["fired"] and now >= end:
        t["fired"] = t["reminded"] = True
        late = now - end > 60
        out.append(notify._msg("timers", f"Timer: {t['label']}",
                               f"Ran out{' at ' + _hm(end) if late else ''} ({dur(t['duration_s'])}).",
                               link, "high", "alarm_clock", f"timer_{t['id']}"))
    elif t.get("remind_s") and not t["reminded"] and now >= end - t["remind_s"]:
        t["reminded"] = True
        out.append(notify._msg("timers", f"Timer: {t['label']}",
                               f"{dur(end - now)} left (runs out at {_hm(end)}).", link, "default", "hourglass",
                               f"timer_{t['id']}"))
    return out


def check(now: float | None = None):
    """One round: send what the countdowns owe."""
    now = now or time.time()
    with _lock:
        d = load()
        msgs = [m for t in d["timers"] for m in due(t, now)]
        if msgs:
            save(d)
    for m in msgs:
        try:
            notify.push(m)
        except Exception as e:                           # noqa: BLE001 - the clock must go on
            print(f"[timers] push: {e}", flush=True)


def scheduler(period: float = TICK):
    def loop():
        while True:
            try:
                check()
            except Exception as e:                       # noqa: BLE001
                print(f"[timers] {e}", flush=True)
            time.sleep(period)
    t = threading.Thread(target=loop, name="timers", daemon=True)
    t.start()
    return t


# ------------------------------------------------------------------ endpoints
def _err(msg, code=400):
    return jsonify({"error": msg}), code


def _out(extra=None):
    now = time.time()
    return jsonify({"now": now, "timers": [view(t, now) for t in load()["timers"]], **(extra or {})})


def _find(d, tid):
    return next((t for t in d["timers"] if t["id"] == tid), None)


@bp.route("/api/timers", methods=["GET", "POST"])
def timers():
    """Running timers; POST starts one."""
    if request.method == "GET":
        return _out()
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return _err("JSON object expected")
    with _lock:
        d = load()
        if len(d["timers"]) >= MAX_TIMERS:
            return _err(f"at most {MAX_TIMERS} timers at a time", 409)
        try:
            t = new_timer(body, d["timers"], d["seq"] + 1, time.time())
        except LookupError as e:
            return _err(str(e), 404)
        except FileExistsError as e:
            return _err(str(e), 409)
        except ValueError as e:
            return _err(str(e))
        d["seq"] += 1
        d["timers"].append(t)
        save(d)
    return _out({"timer": view(t, time.time())})


@bp.route("/api/timers/<tid>", methods=["PUT", "DELETE"])
def timer_item(tid):
    """PUT: label, duration, reminder; DELETE: cancel (nothing recorded)."""
    with _lock:
        d = load()
        t = _find(d, tid)
        if not t:
            return _err("no such timer", 404)
        if request.method == "DELETE":
            d["timers"].remove(t)
            save(d)
            return _out()
        b = request.get_json(silent=True) or {}
        try:
            if b.get("label") is not None:
                t["label"] = " ".join(str(b["label"]).split())[:80] or t["label"]
            if t["mode"] == "countdown":
                if b.get("duration_s") is not None:
                    t["duration_s"] = _num(b["duration_s"], "Duration [s]", 1)
                if "remind_s" in b:
                    t["remind_s"] = (None if b["remind_s"] in (None, "", 0)
                                     else _num(b["remind_s"], "Reminder [s]", 1, t["duration_s"] - 1))
                end, now = t["started"] + t["duration_s"], time.time()
                t["fired"] = now >= end                  # longer again: it may run out once more
                t["reminded"] = t["fired"] or bool(t["remind_s"] and now >= end - t["remind_s"])
        except ValueError as e:
            return _err(str(e))
        save(d)
    return _out({"timer": view(t, time.time())})


@bp.route("/api/timers/<tid>/stop", methods=["POST"])
def stop(tid):
    """{record: bool}: stops the timer; with record and a lot, its time goes into the lot."""
    b = request.get_json(silent=True) or {}
    with _lock:
        d = load()
        t = _find(d, tid)
        if not t:
            return _err("no such timer", 404)
        now = time.time()
        el = max(0.0, now - t["started"])
        rec = None
        if b.get("record") and t.get("lot"):
            _, per, digits = FIELDS[t["field"]]
            value = round(el / per, digits)
            try:
                prev = brewing.set_lot_time(t["batch_id"], t["lot"], t["field"], value)
                rec = {"field": t["field"], "value": value, "previous": prev}
            except (LookupError, ValueError) as e:
                rec = {"field": t["field"], "error": str(e)}
        d["timers"].remove(t)
        save(d)
    return _out({"stopped": {**view(t, now), "elapsed_s": round(el, 1)}, "recorded": rec})
