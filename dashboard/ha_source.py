"""Home Assistant as a data source (System page, Integrations).

Reads sensor entities of Home Assistant over its REST API (a long-lived access
token) and logs them like the dashboard's own devices:
  trackers  a temperature entity, optionally a humidity entity, per tracker
            name (e.g. ha-moromi): rows in the tracker log, so a batch can take
            its moromi temperature from it
  koji      core, chamber and humidity entities: rows in the fermenter log
            (koji runs, koji lots) while "Record" is on. One source at a time:
            while Home Assistant records, the fermenter's own values are not
            logged.

Every 60 s each mapped entity is read (GET /api/states/<entity>). A row is
stored when a value changed, else at least every 5 minutes. °F and K are
converted to °C; "unavailable" / "unknown" leave the value out (a tracker row
needs its temperature). A value that Home Assistant has not had reported for
3 hours is no longer logged (a sensor that went quiet). A tracker's
calibration offset applies as for the dashboard's own trackers.

History: the values of a time span from Home Assistant's recorder (GET
/api/history/period; it keeps 10 days by default), thinned the same way; times
that already have rows within 5 minutes are left out.

Settings in data/ha_source.json (not part of backups: the token). URL and
token may stay empty: those of the push notifications to Home Assistant
(notify.json) are used then.

Endpoints:
  GET/PUT /api/ha             settings (token masked) and state
  POST    /api/ha/test        {url?, token?}: reach Home Assistant, read the mapped entities
  GET/POST /api/ha/entities   temperature and humidity sensors of Home Assistant (POST: {url?, token?})
  POST    /api/ha/history     {target: "koji" | <tracker>, since, until}: fetch the history
  POST    /api/ha/koji        {record: true | false}: record the koji values or stop
"""

from __future__ import annotations

import bisect
import datetime
import json
import math
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from flask import Blueprint, jsonify, request

bp = Blueprint("ha_source", __name__)

FILE = "ha_source.json"
POLL = 60                    # s between reads
KEEP = 300                   # s: a row at least this often while a value stays the same
STALE = 3 * 3600             # s: a value not reported for longer is no longer logged
MAX_TRACKERS = 8
MAX_SPAN = 31 * 86400        # s: history at most this long at once
NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
ENTITY_RE = re.compile(r"^[a-z0-9_]+\.[a-z0-9_]+$")
KOJI = ("core", "chamber", "rh")

DEFAULTS = {"on": False, "url": "", "token": "", "trackers": [],
            "koji": {"core": "", "chamber": "", "rh": "", "record": False, "since": None}}

DATA = None
_db = _seen = _offset = None
_lock = threading.RLock()        # settings changes
_hist = threading.Lock()         # one history fetch at a time
_wake = threading.Event()
_cfg = None                  # cached settings (koji_recording() is asked on every fermenter poll)
STATE = {"ok": None, "last": None, "error": None, "rows": 0, "entities": {}, "koji": None}
_last = {}                   # tracker name | "koji" -> (ts, values) of the last stored row


class HAError(Exception):
    def __init__(self, msg, http=None):
        super().__init__(msg)
        self.http = http


def init(app, data_dir: str, db=None, seen=None, offset=None):
    """db(): connection to the telemetry DB; seen(dev, entry): the newest
    tracker value for the live view; offset(dev): calibration offset °C."""
    global DATA, _db, _seen, _offset, _cfg
    DATA, _db, _seen, _offset, _cfg = data_dir, db, seen, offset, None
    STATE.update(ok=None, last=None, error=None, rows=0, entities={}, koji=None)
    _last.clear()
    app.register_blueprint(bp)


# ------------------------------------------------------------------ settings
def _path(name=FILE):
    return os.path.join(DATA, name)


def load() -> dict:
    global _cfg
    if _cfg is not None:
        return json.loads(json.dumps(_cfg))
    cfg = json.loads(json.dumps(DEFAULTS))
    try:
        with open(_path()) as f:
            saved = json.load(f)
        for k in ("on", "url", "token"):
            if k in saved:
                cfg[k] = saved[k]
        cfg["trackers"] = [t for t in saved.get("trackers") or [] if isinstance(t, dict)]
        cfg["koji"].update({k: v for k, v in (saved.get("koji") or {}).items() if k in cfg["koji"]})
    except (OSError, ValueError):
        pass
    _cfg = cfg
    return json.loads(json.dumps(cfg))


def save(cfg: dict):
    global _cfg
    tmp = _path() + ".tmp"
    with open(tmp, "w") as f:
        json.dump(cfg, f, indent=1)
    os.chmod(tmp, 0o600)
    os.replace(tmp, _path())
    _cfg = json.loads(json.dumps(cfg))


def _notify_ha() -> dict:
    """URL and token of the push notifications to Home Assistant, if set."""
    try:
        with open(_path("notify.json")) as f:
            h = json.load(f).get("ha") or {}
        return {"url": str(h.get("url") or "").rstrip("/"), "token": str(h.get("token") or "")}
    except (OSError, ValueError, AttributeError):
        return {"url": "", "token": ""}


def creds(cfg: dict, url: str | None = None, token: str | None = None) -> tuple[str, str]:
    """The URL and token to use: given, saved, else those of the push notifications."""
    n = _notify_ha()
    return ((url or cfg["url"] or n["url"]).rstrip("/"), token or cfg["token"] or n["token"])


def _entity(v, what) -> str:
    v = str(v or "").strip()
    if v and not ENTITY_RE.match(v):
        raise ValueError(f"{what}: an entity id like sensor.moromi_temperature")
    return v


def apply(cfg: dict, body: dict) -> dict:
    """Changes from the browser, checked. A token left out (or null) stays."""
    cfg = json.loads(json.dumps(cfg))
    if "on" in body:
        cfg["on"] = bool(body["on"])
    if body.get("url") is not None:
        u = str(body["url"]).strip().rstrip("/")
        if u and not re.match(r"^https?://[^/\s]+", u):
            raise ValueError("Home Assistant URL: http://homeassistant.local:8123 or https://...")
        cfg["url"] = u
    if body.get("token") is not None:
        cfg["token"] = str(body["token"]).strip()
    if body.get("trackers") is not None:
        if not isinstance(body["trackers"], list) or len(body["trackers"]) > MAX_TRACKERS:
            raise ValueError(f"trackers: at most {MAX_TRACKERS}")
        out, names = [], set()
        for t in body["trackers"]:
            t = t if isinstance(t, dict) else {}
            dev = str(t.get("device") or "").strip()
            if not NAME_RE.match(dev):
                raise ValueError("tracker name: letters, digits, _ and - only (e.g. ha-moromi)")
            if dev in names:
                raise ValueError(f'tracker "{dev}" twice')
            names.add(dev)
            temp = _entity(t.get("temp"), f"{dev}, temperature")
            if not temp:
                raise ValueError(f"{dev}: enter the temperature entity")
            out.append({"device": dev, "temp": temp, "rh": _entity(t.get("rh"), f"{dev}, humidity")})
        cfg["trackers"] = out
    if isinstance(body.get("koji"), dict):
        for k, what in zip(KOJI, ("koji core", "koji chamber", "koji humidity")):
            if k in body["koji"]:
                cfg["koji"][k] = _entity(body["koji"][k], what)
        if not any(cfg["koji"][k] for k in KOJI):
            cfg["koji"].update(record=False, since=None)
    if cfg["on"] and not all(creds(cfg)):
        raise ValueError("Home Assistant: enter the URL and a long-lived access token "
                         "(or set them for the push notifications)")
    return cfg


def public(cfg: dict) -> dict:
    out = json.loads(json.dumps(cfg))
    out["token_set"] = bool(out.pop("token"))
    n = _notify_ha()
    out["fallback"] = {"url": n["url"], "token_set": bool(n["token"])}
    return out


def koji_recording() -> bool:
    """Whether the koji values come from Home Assistant now (the fermenter's are not logged then)."""
    if DATA is None:
        return False
    c = load()
    return bool(c["on"] and c["koji"]["record"] and any(c["koji"][k] for k in KOJI))


def devices() -> dict:
    """Tracker name -> its entities, for every mapped tracker (also when switched off)."""
    if DATA is None:
        return {}
    return {t["device"]: {"temp": t["temp"], "rh": t["rh"]} for t in load()["trackers"]}


# ------------------------------------------------------------------ reading
def _get(url: str, tok: str, path: str, timeout: float = 10):
    req = urllib.request.Request(url + path, headers={
        "Authorization": f"Bearer {tok}", "Accept": "application/json", "User-Agent": "FermentiMcFermentiFace"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        hint = {401: " (token?)", 403: " (token / access?)", 404: " (entity / address?)"}.get(e.code, "")
        raise HAError(f"HTTP {e.code}{hint}", http=e.code) from None
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise HAError(str(getattr(e, "reason", e))) from None


def _ts(s) -> float | None:
    try:
        return datetime.datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        return None


def value(state, kind: str, unit: str | None = None) -> float | None:
    """The number of an entity state in °C (kind "temp") or % (kind "rh"), or None."""
    if not isinstance(state, dict):
        return None
    try:
        v = float(state.get("state"))
    except (TypeError, ValueError):
        return None                                  # unavailable, unknown, ""
    if not math.isfinite(v):
        return None
    u = unit if unit is not None else str((state.get("attributes") or {}).get("unit_of_measurement") or "")
    u = u.replace("°", "").replace("℃", "C").replace("℉", "F").strip().upper()
    if kind == "temp":
        if u == "F":
            v = (v - 32) * 5 / 9
        elif u == "K":
            v -= 273.15
        return round(v, 2) if -40 <= v <= 120 else None
    return round(v, 1) if 0 <= v <= 100 else None


def _reported(state) -> float | None:
    """When Home Assistant last had a value reported (also an unchanged one)."""
    if not isinstance(state, dict):
        return None
    return _ts(state.get("last_reported") or state.get("last_updated") or state.get("last_changed"))


def _store(conn, kind: str, dev: str | None, ts: float, vals: tuple):
    if kind == "koji":
        conn.execute("INSERT INTO telemetry (ts, core, chamber, rh) VALUES (?,?,?,?)", (ts, *vals))
    else:
        conn.execute("INSERT INTO tracker (ts, device, temp, batt, rh) VALUES (?,?,?,NULL,?)", (ts, dev, *vals))


def _due(key: str, vals: tuple, now: float) -> bool:
    last = _last.get(key)
    return last is None or last[1] != vals or now - last[0] >= KEEP


def tick(now: float | None = None) -> int:
    """One round: read the mapped entities, store what is due. Rows stored."""
    now = now or time.time()
    cfg = load()
    if not cfg["on"]:
        STATE.update(ok=None, error=None)
        return 0
    url, tok = creds(cfg)
    if not (url and tok):
        STATE.update(ok=False, last=now, error="no URL / token")
        return 0
    want = {t["temp"] for t in cfg["trackers"]} | {t["rh"] for t in cfg["trackers"] if t["rh"]}
    if cfg["koji"]["record"]:
        want |= {cfg["koji"][k] for k in KOJI if cfg["koji"][k]}
    states, ents = {}, {}
    for e in sorted(want):
        try:
            states[e] = _get(url, tok, "/api/states/" + urllib.parse.quote(e))
            st = states[e]
            ents[e] = {"state": st.get("state"), "unit": (st.get("attributes") or {}).get("unit_of_measurement"),
                       "reported": _reported(st), "error": None}
        except HAError as x:
            if x.http is None:                       # not reachable: no point in asking for the rest
                STATE.update(ok=False, last=now, error=str(x))
                return 0
            ents[e] = {"error": str(x)}
    STATE["entities"] = ents

    def read(eid, kind):
        st = states.get(eid)
        rep = _reported(st)
        if rep is not None and now - rep > STALE:
            return None, rep
        return value(st, kind), rep

    n = 0
    conn = _db() if _db else None
    try:
        for t in cfg["trackers"]:
            dev = t["device"]
            temp, rep = read(t["temp"], "temp")
            rh = read(t["rh"], "rh")[0] if t["rh"] else None
            if temp is None:
                continue
            raw = temp
            temp = round(temp + float((_offset(dev) if _offset else 0) or 0), 2)
            vals = (temp, rh)
            if _seen:
                _seen(dev, {"ts": now, "temp": temp, "raw": raw, "rh": rh, "batt": None, "source": "ha",
                            "value_ts": rep})
            if _due(dev, vals, now):
                if conn:
                    _store(conn, "tracker", dev, now, vals)
                _last[dev] = (now, vals)
                n += 1
        if cfg["koji"]["record"]:
            k = cfg["koji"]
            got = [read(k[x], "rh" if x == "rh" else "temp") if k[x] else (None, None) for x in KOJI]
            vals = tuple(v for v, _ in got)
            if any(v is not None for v in vals):
                reps = [r for _, r in got if r is not None]
                STATE["koji"] = {"ts": now, "core": vals[0], "chamber": vals[1], "rh": vals[2],
                                 "value_ts": max(reps) if reps else None}
                if _due("koji", vals, now):
                    if conn:
                        _store(conn, "koji", None, now, vals)
                    _last["koji"] = (now, vals)
                    n += 1
        if conn:
            conn.commit()
    finally:
        if conn:
            conn.close()
    errs = [f"{e}: {v['error']}" for e, v in ents.items() if v.get("error")]
    STATE.update(ok=not errs, last=now, error="; ".join(errs) or None, rows=STATE["rows"] + n)
    return n


def scheduler(period: float = POLL):
    """Background thread: a round every `period` s (or at once when woken)."""
    def loop():
        while True:
            try:
                tick()
            except Exception as e:                   # noqa: BLE001 - keep the thread alive
                STATE.update(ok=False, last=time.time(), error=f"{type(e).__name__}: {e}")
                print(f"[ha_source] {e}", flush=True)
            _wake.wait(period)
            _wake.clear()
    t = threading.Thread(target=loop, name="ha_source", daemon=True)
    t.start()
    return t


# ------------------------------------------------------------------ history
def thin(series: dict, keys: tuple, t0: float, t1: float, need: str | None = None) -> list[tuple]:
    """Step series {key: [(ts, value)]} as rows (ts, v1, v2, …): a row a minute
    at most, when a value changed or KEEP after the last; `need` must have a value."""
    events = sorted((ts, keys.index(k), v) for k, pts in series.items() for ts, v in pts)
    cur, out, last, i = [None] * len(keys), [], None, 0
    m = math.floor(t0 / 60) * 60
    while m <= t1:
        ev = None
        while i < len(events) and events[i][0] < m + 60:
            ts, j, v = events[i]
            cur[j], ev, i = v, ts, i + 1
        vals = tuple(cur)
        ok = vals[keys.index(need)] is not None if need else any(v is not None for v in vals)
        if ok and (last is None or last[1] != vals or m - last[0] >= KEEP):
            ts = min(t1, max(t0, ev if ev is not None and (last is None or last[1] != vals) else m))
            if not out or ts > out[-1][0]:
                out.append((ts, *vals))
                last = (ts, vals)
        m += 60
    return out


def history(cfg: dict, target: str, since: float, until: float) -> dict:
    """The values of [since, until] from Home Assistant's recorder into the log."""
    if not until > since:
        raise ValueError("history: the end must be after the start")
    if until - since > MAX_SPAN:
        raise ValueError("history: at most 31 days at once")
    if target == "koji":
        ents = [(x, cfg["koji"][x]) for x in KOJI if cfg["koji"][x]]
        keys, need, dev = KOJI, None, None
    else:
        t = next((t for t in cfg["trackers"] if t["device"] == target), None)
        if not t:
            raise ValueError(f'no tracker "{target}" mapped')
        ents = [("temp", t["temp"])] + ([("rh", t["rh"])] if t["rh"] else [])
        keys, need, dev = ("temp", "rh"), "temp", target
    if not ents:
        raise ValueError("koji: no entity mapped")
    url, tok = creds(cfg)
    if not (url and tok):
        raise ValueError("Home Assistant: enter the URL and token first")
    units = {}
    for _, e in ents:                                # the history without attributes: units from now
        st = _get(url, tok, "/api/states/" + urllib.parse.quote(e))
        units[e] = str((st.get("attributes") or {}).get("unit_of_measurement") or "")
    iso = lambda t: datetime.datetime.fromtimestamp(t, datetime.timezone.utc).isoformat(timespec="seconds")
    q = urllib.parse.urlencode({"filter_entity_id": ",".join(e for _, e in ents), "end_time": iso(until)})
    data = _get(url, tok, f"/api/history/period/{urllib.parse.quote(iso(since))}?{q}"
                "&minimal_response&no_attributes&significant_changes_only=0", timeout=60)
    by = {}
    for lst in data if isinstance(data, list) else []:
        if not lst or not isinstance(lst, list):
            continue
        eid = lst[0].get("entity_id")
        by[eid] = [(_ts(s.get("last_changed") or s.get("last_updated")), s) for s in lst if isinstance(s, dict)]
    series = {}
    for k, e in ents:
        kind = "rh" if k == "rh" else "temp"
        series[k] = [(ts, value(s, kind, units[e])) for ts, s in by.get(e, []) if ts is not None]
    rows = thin(series, keys, since, until, need)
    off = float((_offset(dev) if (_offset and dev) else 0) or 0)
    if dev and off:
        rows = [(r[0], round(r[1] + off, 2), r[2]) for r in rows]
    conn = _db()
    try:
        if dev:
            have = [r[0] for r in conn.execute("SELECT ts FROM tracker WHERE device=? AND ts>=? AND ts<=? ORDER BY ts",
                                               (dev, since - KEEP, until + KEEP))]
        else:
            have = [r[0] for r in conn.execute("SELECT ts FROM telemetry WHERE ts>=? AND ts<=? ORDER BY ts",
                                               (since - KEEP, until + KEEP))]
        new = []
        for r in rows:
            j = bisect.bisect_left(have, r[0])
            near = [have[x] for x in (j - 1, j) if 0 <= x < len(have)]
            if not any(abs(h - r[0]) < KEEP for h in near):
                new.append(r)
        for r in new:
            _store(conn, "koji" if not dev else "tracker", dev, r[0], tuple(r[1:]))
        conn.commit()
    finally:
        conn.close()
    return {"target": target, "rows": len(new), "skipped": len(rows) - len(new),
            "first": new[0][0] if new else None, "last": new[-1][0] if new else None}


# ------------------------------------------------------------------ endpoints
def _err(msg, code=400):
    return jsonify({"error": msg}), code


def _out():
    return jsonify({"settings": public(load()), "state": STATE})


@bp.route("/api/ha", methods=["GET", "PUT"])
def settings():
    """Home Assistant as a data source: settings (token masked) and state."""
    if request.method == "GET":
        return _out()
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return _err("JSON object expected")
    try:
        with _lock:
            cfg = apply(load(), body)
            save(cfg)
            if not cfg["on"]:
                STATE.update(ok=None, error=None, entities={})
            _last.clear()
    except ValueError as e:
        return _err(str(e))
    _wake.set()
    return _out()


@bp.route("/api/ha/test", methods=["POST"])
def test():
    """{url?, token?}: reach Home Assistant and read the mapped entities (saved settings where left out)."""
    cfg = load()
    url, tok = _body_creds(cfg)
    if not (url and tok):
        return _err("Home Assistant: enter the URL and a long-lived access token", 409)
    try:
        msg = (_get(url, tok, "/api/") or {}).get("message")
        ver = (_get(url, tok, "/api/config") or {}).get("version")
    except HAError as e:
        return _err(f"not reached: {e}", 502)
    out = []
    ents = [(t["device"], "temp", t["temp"]) for t in cfg["trackers"]] + \
           [(t["device"], "rh", t["rh"]) for t in cfg["trackers"] if t["rh"]] + \
           [("koji", k, cfg["koji"][k]) for k in KOJI if cfg["koji"][k]]
    for who, kind, e in ents:
        try:
            st = _get(url, tok, "/api/states/" + urllib.parse.quote(e))
            out.append({"for": who, "kind": kind, "entity": e, "state": st.get("state"),
                        "unit": (st.get("attributes") or {}).get("unit_of_measurement"),
                        "value": value(st, "rh" if kind == "rh" else "temp"), "error": None})
        except HAError as x:
            out.append({"for": who, "kind": kind, "entity": e, "error": str(x)})
    return jsonify({"ok": True, "message": msg, "version": ver, "entities": out})


def _body_creds(cfg):
    body = (request.get_json(silent=True) or {}) if request.method == "POST" else {}
    return creds(cfg, str(body.get("url") or "").strip().rstrip("/") or None, str(body.get("token") or "") or None)


@bp.route("/api/ha/entities", methods=["GET", "POST"])
def entities():
    """Temperature and humidity sensors of Home Assistant, for the entity fields (POST: {url?, token?})."""
    cfg = load()
    url, tok = _body_creds(cfg)
    if not (url and tok):
        return _err("Home Assistant: enter the URL and token first", 409)
    try:
        states = _get(url, tok, "/api/states", timeout=20)
    except HAError as e:
        return _err(f"not reached: {e}", 502)
    out = []
    for s in states if isinstance(states, list) else []:
        eid = str(s.get("entity_id") or "")
        if not eid.startswith("sensor.") or not ENTITY_RE.match(eid):
            continue
        a = s.get("attributes") or {}
        unit, cls = str(a.get("unit_of_measurement") or ""), a.get("device_class")
        if cls == "temperature" or unit in ("°C", "°F", "K", "℃", "℉"):
            kind = "temp"
        elif cls == "humidity" or (unit == "%" and "humid" in (eid + str(a.get("friendly_name") or "")).lower()):
            kind = "rh"
        else:
            continue
        out.append({"id": eid, "name": str(a.get("friendly_name") or "")[:80], "unit": unit, "kind": kind,
                    "state": s.get("state")})
    out.sort(key=lambda x: (x["kind"], x["id"]))
    return jsonify(out[:500])


@bp.route("/api/ha/history", methods=["POST"])
def fetch_history():
    """{target: "koji" | tracker name, since, until (unix s)}: the recorder's values into the log."""
    body = request.get_json(silent=True) or {}
    try:
        since, until = float(body.get("since")), float(body.get("until") or time.time())
    except (TypeError, ValueError):
        return _err("since / until: unix time in s")
    if not (math.isfinite(since) and math.isfinite(until)):
        return _err("since / until: unix time in s")
    if not _hist.acquire(blocking=False):
        return _err("a history fetch is already running", 409)
    try:
        return jsonify(history(load(), str(body.get("target") or ""), since, min(until, time.time())))
    except ValueError as e:
        return _err(str(e))
    except HAError as e:
        return _err(f"Home Assistant: {e}", 502)
    finally:
        _hist.release()


@bp.route("/api/ha/koji", methods=["POST"])
def koji():
    """{record: bool}: record the koji values from Home Assistant (the fermenter's are not logged meanwhile)."""
    body = request.get_json(silent=True) or {}
    with _lock:
        cfg = load()
        rec = bool(body.get("record"))
        if rec and not any(cfg["koji"][k] for k in KOJI):
            return _err("koji: map at least one entity and save first", 409)
        if rec and not cfg["on"]:
            return _err("switch on reading from Home Assistant first", 409)
        if rec != cfg["koji"]["record"]:
            cfg["koji"].update(record=rec, since=time.time() if rec else None)
            save(cfg)
            _last.pop("koji", None)
            if not rec:
                STATE["koji"] = None
    _wake.set()
    return _out()
