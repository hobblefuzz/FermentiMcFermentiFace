"""Push notifications: ntfy and Home Assistant (System page).

Off by default. Two channels, each with its own switch:
  ntfy            JSON publish to the server (ntfy.sh or an own one): topic and
                  an optional access token. On ntfy.sh anyone who knows the
                  topic can read it: take a long random topic name.
  Home Assistant  POST <url>/api/services/notify/<service> with a long-lived
                  access token; service e.g. mobile_app_pixel_8 (the companion
                  app), several separated by commas.

What is sent (each a switch; all on by default except "at the task's time"):
  tasks       a daily overview at the set hour: today's open tasks of the
              running batches and yesterday's still open ones; optionally
              also each task at its time
  batches     a warning of a running batch as it appears (stall, very fast,
              molality, off the reference, Baumé levels out above the target)
              and the end of the fermentation reached by the forecast
  devices     fermenter: chamber over-temperature, core sensor fault, offline
              while a profile runs; tracker: outside its alarm limits, no
              signal while it feeds a running batch; each with "back to normal"
  timers      a timer ran out, and its reminder before (timers.py, sent at once
              through push())
  inventory   once a day at the overview hour: lots whose best-before has
              passed or comes within the warning days, blocked lots still in
              stock, items below their minimum; only what is new since the
              last message (inventory_api.py, warnings of GET /api/inventory)

Notifications start when a channel is switched on: whatever is the case at
that moment counts as known (no flood of old warnings). Every message links to
its page (the dashboard's address as the browser saw it when saving). A message
that could not be sent is tried again for 15 minutes.

The values come from the same snapshot as MQTT / InfluxDB (integrations.collect):
fermenter and trackers every round (30 s), batch values at most every 5 minutes.

Files (not part of backups): notify.json the settings with the tokens,
notify_state.json what is known / was sent and the last messages.

Endpoints:
  GET/PUT /api/notify          settings (secrets masked), channel state, last messages
  POST    /api/notify/test     {channel: "ntfy" | "ha"}: a test message
"""

from __future__ import annotations

import datetime
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request

from flask import Blueprint, current_app, jsonify, request

import integrations as I

bp = Blueprint("notify", __name__)

FILE, STATE_FILE = "notify.json", "notify_state.json"
TICK = 30                    # s between rounds
RETRY_FOR = 900              # s a failed message is tried again
TASK_BACK = 3600             # s: "at the task's time" looks back at most this far (after a pause)
LATE_DIGEST = 12 * 3600      # s: a daily overview later than this after its hour is skipped
HYST = 0.2                   # °C back inside a tracker's limits before "back to normal"
LOG_KEEP = 30
QUIET_CODES = {"tome_not_logged", "method_density", "method_abv"}   # batch warnings that are a hint, not worth a push
CHANNELS = ("ntfy", "ha")
EVENTS = ("tasks", "task_times", "batches", "devices", "timers", "inventory")
INV_EVERY = 600              # s between readings of the inventory warnings
PRIO = {"low": 2, "default": 3, "high": 4}            # ntfy priorities

DEFAULTS = {
    "ntfy": {"on": False, "server": "https://ntfy.sh", "topic": "", "token": ""},
    "ha": {"on": False, "url": "", "token": "", "services": ""},
    "events": {"tasks": True, "task_times": False, "batches": True, "devices": True, "timers": True,
               "inventory": True},
    "digest_hour": 7,
    "base_url": "",
}
SECRETS = {"ntfy": ("token",), "ha": ("token",)}
TOPIC_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
SERVICE_RE = re.compile(r"^[a-z0-9_]{1,80}$")
URL_RE = re.compile(r"^https?://[^/\s]+")

DATA = None
_lock = threading.RLock()        # one round / test at a time
_wake = threading.Event()
STATE = {c: {"ok": None, "last": None, "error": None, "sent": 0} for c in CHANNELS}
_pending = []                    # [{"msg", "channel", "first", "log"}] to try again
_mem = {"task_until": None, "inv": None, "inv_ts": None}      # not persisted


def init(app, data_dir: str):
    global DATA
    DATA = data_dir
    app.register_blueprint(bp)


# ------------------------------------------------------------------ settings
def _path(name):
    return os.path.join(DATA, name)


def _write(name, obj, private=False):
    tmp = _path(name) + ".tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f, indent=1, ensure_ascii=False)
    if private:
        os.chmod(tmp, 0o600)
    os.replace(tmp, _path(name))


def load() -> dict:
    cfg = json.loads(json.dumps(DEFAULTS))
    try:
        with open(_path(FILE)) as f:
            saved = json.load(f)
        for k in ("ntfy", "ha", "events"):
            cfg[k].update({x: v for x, v in (saved.get(k) or {}).items() if x in cfg[k]})
        for k in ("digest_hour", "base_url"):
            if k in saved:
                cfg[k] = saved[k]
    except (OSError, ValueError):
        pass
    return cfg


def save(cfg: dict):
    _write(FILE, cfg, private=True)


def public(cfg: dict) -> dict:
    """The settings for the browser: secrets replaced by whether they are set."""
    out = json.loads(json.dumps(cfg))
    for k, keys in SECRETS.items():
        for x in keys:
            out[k][f"{x}_set"] = bool(out[k].pop(x))
    return out


def _services(v) -> str:
    out = []
    for s in re.split(r"[,\s]+", str(v or "").strip()):
        s = s.strip()
        if s.startswith("notify."):
            s = s[len("notify."):]
        if not s:
            continue
        if not SERVICE_RE.match(s):
            raise ValueError(f'Home Assistant service "{s}": lower-case letters, digits and _ '
                             '(e.g. mobile_app_pixel_8)')
        if s not in out:
            out.append(s)
    return ", ".join(out)


def apply(cfg: dict, body: dict) -> dict:
    """Changes from the browser, checked. A secret left out (or null) stays;
    an empty string clears it."""
    cfg = json.loads(json.dumps(cfg))
    for k in ("ntfy", "ha", "events"):
        for x, v in (body.get(k) or {}).items():
            if x not in cfg[k] or v is None:
                continue
            cfg[k][x] = bool(v) if isinstance(DEFAULTS[k][x], bool) else str(v).strip()
    if body.get("digest_hour") is not None:
        try:
            h = int(body["digest_hour"])
        except (TypeError, ValueError):
            raise ValueError("Daily overview: an hour 0 to 23") from None
        if not 0 <= h <= 23:
            raise ValueError("Daily overview: an hour 0 to 23")
        cfg["digest_hour"] = h
    n, h = cfg["ntfy"], cfg["ha"]
    n["server"] = (n["server"] or DEFAULTS["ntfy"]["server"]).rstrip("/")
    if not URL_RE.match(n["server"]):
        raise ValueError("ntfy server: https://ntfy.sh or the address of an own server")
    if n["topic"] and not TOPIC_RE.match(n["topic"]):
        raise ValueError("ntfy topic: letters, digits, _ and - only (at most 64)")
    if n["on"] and not n["topic"]:
        raise ValueError("ntfy: enter a topic")
    h["url"] = h["url"].rstrip("/")
    if h["url"] and not URL_RE.match(h["url"]):
        raise ValueError("Home Assistant URL: http://homeassistant.local:8123 or https://...")
    h["services"] = _services(h["services"])
    if h["on"]:
        if not h["url"]:
            raise ValueError("Home Assistant: enter the URL")
        if not h["token"]:
            raise ValueError("Home Assistant: enter a long-lived access token")
        if not h["services"]:
            raise ValueError("Home Assistant: enter a notify service (e.g. mobile_app_pixel_8)")
    return cfg


def _fresh_state(log=None) -> dict:
    return {"armed": False, "digest_day": None, "alarms": {}, "warnings": {}, "ended": [], "log": log or []}


def load_state() -> dict:
    try:
        with open(_path(STATE_FILE)) as f:
            st = json.load(f)
        if isinstance(st, dict):
            return {**_fresh_state(), **st}
    except (OSError, ValueError):
        pass
    return _fresh_state()


def save_state(st: dict):
    _write(STATE_FILE, st)


# ------------------------------------------------------------------ what to say
def _msg(event, title, text, link="", prio="default", emoji="", tag=""):
    return {"event": event, "title": title, "text": text, "link": link, "prio": prio, "emoji": emoji,
            "tag": tag or event}


def _f(v, d=1):
    return "–" if v is None else f"{v:.{d}f}"


def _hm(ts) -> str:
    return datetime.datetime.fromtimestamp(ts).strftime("%H:%M")


def _date(ts) -> str:
    return datetime.datetime.fromtimestamp(ts).strftime("%d.%m. %H:%M")


def _short(s, n=120) -> str:
    s = " ".join(str(s or "").split())
    return s if len(s) <= n else s[:n - 1] + "…"


def _days(now: float):
    """Local midnight of yesterday, today, tomorrow (DST-proof)."""
    d = datetime.datetime.fromtimestamp(now).date()
    mid = lambda x: datetime.datetime.combine(x, datetime.time()).timestamp()
    return mid(d - datetime.timedelta(days=1)), mid(d), mid(d + datetime.timedelta(days=1))


def _task_line(t) -> str:
    hm = _hm(t["ts"])
    out = "• " + ("" if hm == "00:00" else hm + " ") + _short(t.get("name"))
    if t.get("temp"):
        out += f" ({t['temp']})"
    if t.get("amounts_text"):
        out += f" — {_short(t['amounts_text'], 160)}"
    return out


def _batch_head(b) -> str:
    md = b.get("moromi_day")
    return f"{b['name']} (day {b['day']}" + (f", moromi day {md}" if md else "") + ")"


def _inv_line(w) -> str:
    day = lambda s: ".".join(reversed(s.split("-"))) if s else "–"
    lot = f", lot {w['lot']}" if w.get("lot") else ""
    bb = "drink by" if w.get("category") == "cellar" else "best-before"     # sake cellar bottles
    if w["code"] == "low":
        return f"{w['name']}: {_f(w['stock'], 2)} {w['unit']}, minimum {_f(w['min_stock'], 2)} {w['unit']}"
    if w["code"] == "blocked":
        return f"{w['name']}{lot}: blocked, still in stock"
    if w["code"] == "negative":
        return f"{w['name']}{lot}: stock {_f(w['stock'], 2)} {w['unit']}, below zero: count it"
    if w["code"] == "expired":
        return f"{w['name']}{lot}: {bb} {day(w.get('best_before'))} has passed"
    return f"{w['name']}{lot}: {bb} {day(w.get('best_before'))} (in {w.get('days_left')} days)"


def digest(snap: dict, now: float, link) -> dict | None:
    """The daily overview: today's open tasks, yesterday's still open."""
    y0, t0, t1 = _days(now)
    blocks, ids = [], []
    for b in snap["batches"]:
        today = [t for t in b.get("open_tasks") or [] if t.get("ts") is not None and t0 <= t["ts"] < t1]
        left = [t for t in b.get("open_tasks") or [] if t.get("ts") is not None and y0 <= t["ts"] < t0]
        if not today and not left:
            continue
        lines = [_batch_head(b)] + [_task_line(t) for t in today]
        if left:
            names = "; ".join(_short(t.get("name"), 60) for t in left[:3]) + (" …" if len(left) > 3 else "")
            lines.append(f"Still open from yesterday: {names}")
        blocks.append("\n".join(lines))
        ids.append(b["id"])
    if not blocks:
        return None
    return _msg("tasks", "Tasks today", "\n\n".join(blocks),
                link(f"batches/{ids[0]}" if len(ids) == 1 else "batches"), emoji="clipboard", tag="digest")


def evaluate(snap: dict, st: dict, cfg: dict, now: float) -> list[dict]:
    """Messages for what changed since the last round; updates `st` in place.
    Not armed yet (just switched on): the current state counts as known."""
    arm = bool(st.get("armed"))
    base = (cfg.get("base_url") or "").rstrip("/")
    link = lambda frag: f"{base}/#{frag}" if base else ""
    msgs = []
    al = st.setdefault("alarms", {})

    def edge(key, value, on, off=None):
        """value truthy = condition active. on(value) / off(old) build the message (off may return None)."""
        old = al.get(key)
        if value and value != old:
            al[key] = value
            if arm:
                msgs.append(on(value))
        elif not value and old:
            al.pop(key, None)
            m = off(old) if off and arm else None
            if m:
                msgs.append(m)

    # fermenter
    f = snap["fermenter"]
    fl = link("fermenter")
    if f["online"]:                                   # offline: the alarms are unknown, keep them
        temps = f"chamber {_f(f['chamber'])} °C, core {_f(f['core'])} °C"
        edge("fermenter:chamber_alarm", f["chamber_alarm"],
             lambda v: _msg("devices", "Fermenter: over-temperature", f"The chamber is too hot ({temps}).",
                            fl, "high", "rotating_light", "fermenter_temp"),
             lambda o: _msg("devices", "Fermenter: temperature back to normal", temps.capitalize() + ".",
                            fl, "low", "white_check_mark", "fermenter_temp"))
        edge("fermenter:core_fault", f["core_fault"],
             lambda v: _msg("devices", "Fermenter: core sensor fault",
                            "The core temperature sensor gives no valid reading.", fl, "high", "rotating_light",
                            "fermenter_core"),
             lambda o: _msg("devices", "Fermenter: core sensor back", f"Core {_f(f['core'])} °C.", fl, "low",
                            "white_check_mark", "fermenter_core"))
    edge("fermenter:offline", bool(not f["online"] and f.get("seen") and f.get("profile_running")),
         lambda v: _msg("devices", "Fermenter offline",
                        f"No contact since {_date(f['seen'])} while a profile is running"
                        + (f" (step {f['step']})" if f.get("step") else "") + ".", fl, "high", "rotating_light",
                        "fermenter_online"),
         lambda o: _msg("devices", "Fermenter back online", "The fermenter reports again.", fl, "low",
                        "white_check_mark", "fermenter_online") if f["online"] else None)

    # trackers
    feeding = {}
    for b in snap["batches"]:
        if b.get("tracker"):
            feeding.setdefault(b["tracker"], []).append(b["name"])
    for dev, t in snap["trackers"].items():
        tl = link("tracker")
        temp, lo, hi = t.get("temp"), t.get("alarm_min"), t.get("alarm_max")
        key = f"tracker:{dev}:range"
        if temp is not None:
            old = al.get(key)
            now_ = "low" if lo is not None and temp < lo else "high" if hi is not None and temp > hi else None
            if not now_ and old == "low" and lo is not None and temp < lo + HYST:
                now_ = old
            if not now_ and old == "high" and hi is not None and temp > hi - HYST:
                now_ = old
            edge(key, now_,
                 lambda v: _msg("devices", f"Tracker {dev}: too {'cold' if v == 'low' else 'warm'}",
                                f"{_f(temp)} °C, {'below' if v == 'low' else 'above'} the alarm limit "
                                f"{_f(lo if v == 'low' else hi)} °C.", tl, "high", "rotating_light", f"tracker_{dev}"),
                 lambda o: _msg("devices", f"Tracker {dev}: back within the limits", f"{_f(temp)} °C.", tl, "low",
                                "white_check_mark", f"tracker_{dev}"))
        edge(f"tracker:{dev}:signal", bool(dev in feeding and not t["online"] and t.get("seen")),
             lambda v: _msg("devices", f"Tracker {dev}: no signal",
                            f"No contact since {_date(t['seen'])}; it feeds {', '.join(feeding[dev])}.", tl, "high",
                            "rotating_light", f"tracker_{dev}_signal"),
             lambda o: _msg("devices", f"Tracker {dev}: back online",
                            f"{_f(temp)} °C." if temp is not None else "It reports again.", tl, "low",
                            "white_check_mark", f"tracker_{dev}_signal") if t["online"] else None)

    # batches: new warnings, end of the fermentation reached
    wst = st.setdefault("warnings", {})
    ended = set(st.get("ended") or [])
    for bid in snap.get("other_batches") or []:      # finished / planned: forget
        wst.pop(str(bid), None)
        ended.discard(bid)
    for b in snap["batches"]:
        bl = link(f"batches/{b['id']}")
        texts = dict(zip(b.get("warning_codes") or [], b.get("warnings") or []))
        codes = [c for c in texts if c not in QUIET_CODES]
        new = str(b["id"]) not in wst                   # first seen (imported, reopened): its state counts as known
        old = set(wst.get(str(b["id"])) or [])
        for c in codes:
            if c not in old and arm and not new:
                msgs.append(_msg("batches", f"{b['name']}: warning", texts[c], bl, emoji="warning",
                                 tag=f"batch_{b['id']}_{c}"))
        wst[str(b["id"])] = codes
        end = b.get("target_date")
        if end and now >= end and not b.get("pressed") and b["id"] not in ended:
            ended.add(b["id"])
            if arm and not new:
                what = "Fermentation done" if b.get("end_criterion") == "done" else "Target Baumé reached"
                text = f"{what} according to the forecast ({_date(end)})."
                if b.get("abv_at_target") is not None:
                    text += f" Expected ABV {_f(b['abv_at_target'])} %."
                if b.get("baume") is not None:
                    text += f" Last Baumé {_f(b['baume'], 2)}."
                msgs.append(_msg("batches", f"{b['name']}: {what.lower()}", text, bl, emoji="sake",
                                 tag=f"batch_{b['id']}_end"))
    st["ended"] = sorted(ended)

    # tasks: the daily overview, each task at its time
    local = datetime.datetime.fromtimestamp(now)
    today = local.date().isoformat()
    at = datetime.datetime.combine(local.date(), datetime.time(int(cfg.get("digest_hour") or 0))).timestamp()
    if st.get("digest_day") != today and now >= at:
        st["digest_day"] = today
        m = digest(snap, now, link) if arm and now - at <= LATE_DIGEST else None
        if m:
            msgs.append(m)
    since = max(_mem["task_until"] or now, now - TASK_BACK)
    if arm:
        for b in snap["batches"]:
            due = [t for t in b.get("open_tasks") or [] if t.get("ts") is not None and since < t["ts"] <= now]
            if due:
                msgs.append(_msg("task_times", f"{b['name']}: task now", "\n".join(_task_line(t) for t in due),
                                 link(f"batches/{b['id']}"), emoji="clipboard", tag=f"task_{b['id']}"))
    _mem["task_until"] = now

    # inventory: once a day at the overview hour, the warnings not sent before
    inv = snap.get("inventory")
    if inv is not None and st.get("inv_day") != today and now >= at:
        st["inv_day"] = today
        cur = {f"{w['code']}:{w.get('lot_id') or w['item_id']}": w for w in inv}
        known = set(st.get("inv_known") or [])
        st["inv_known"] = sorted(cur)
        new = [w for k, w in cur.items() if k not in known]
        if arm and new and now - at <= LATE_DIGEST:
            bad = any(w["code"] in ("expired", "blocked") for w in new)
            msgs.append(_msg("inventory", "Inventory", "\n".join(_inv_line(w) for w in new), link("inventory"),
                             "high" if bad else "default", "package", "inventory"))
    return msgs


def _inventory(app, now: float):
    """Warnings of the inventory, read at most every INV_EVERY s (None if unreadable)."""
    if _mem["inv_ts"] is None or now - _mem["inv_ts"] >= INV_EVERY:
        _mem["inv_ts"] = now
        try:
            _mem["inv"] = (I._get(app, "/api/inventory") or {}).get("warnings")
        except Exception as e:                           # noqa: BLE001
            print(f"[notify] reading the inventory: {e}", flush=True)
            _mem["inv"] = None
    return _mem["inv"]


# ------------------------------------------------------------------ sending
def _http(url: str, body: dict, headers: dict | None = None, timeout: float = 10):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "User-Agent": "FermentiMcFermentiFace",
                                          **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            r.read()
    except urllib.error.HTTPError as e:
        try:
            detail = e.read(300).decode("utf-8", "replace").strip()
        except Exception:                                # noqa: BLE001
            detail = ""
        hint = {401: " (token?)", 403: " (token / access?)", 404: " (address / service?)"}.get(e.code, "")
        raise I.SendError(f"HTTP {e.code}{hint}" + (f": {detail[:150]}" if detail else "")) from None
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise I.SendError(str(getattr(e, "reason", e))) from None


def send_ntfy(n: dict, m: dict):
    body = {"topic": n["topic"], "title": m["title"], "message": m["text"][:3500],
            "priority": PRIO.get(m["prio"], 3)}
    if m.get("emoji"):
        body["tags"] = [m["emoji"]]
    if m.get("link"):
        body["click"] = m["link"]
    _http(n["server"] + "/", body, {"Authorization": f"Bearer {n['token']}"} if n.get("token") else None)


def send_ha(h: dict, m: dict):
    data = {"tag": m.get("tag") or "fermenti", "group": "fermenti"}
    if m.get("link"):
        data.update(url=m["link"], clickAction=m["link"])
    if m.get("prio") == "high":
        data.update(priority="high", ttl=0, push={"interruption-level": "time-sensitive"})
    errs = []
    for svc in [s.strip() for s in h["services"].split(",") if s.strip()]:
        try:
            _http(f"{h['url']}/api/services/notify/{svc}", {"title": m["title"], "message": m["text"], "data": data},
                  {"Authorization": f"Bearer {h['token']}"})
        except I.SendError as e:
            errs.append(f"{svc}: {e}")
    if errs:
        raise I.SendError("; ".join(errs))


def _send(channel: str, cfg: dict, m: dict) -> str | None:
    """Send on one channel; the error text or None."""
    s = STATE[channel]
    try:
        (send_ntfy if channel == "ntfy" else send_ha)(cfg[channel], m)
    except I.SendError as e:
        s.update(ok=False, last=time.time(), error=str(e))
        return str(e)
    except Exception as e:                               # noqa: BLE001
        s.update(ok=False, last=time.time(), error=f"{type(e).__name__}: {e}")
        return s["error"]
    s.update(ok=True, last=time.time(), error=None)
    s["sent"] += 1
    return None


def _log(st: dict, m: dict, result: dict, now: float) -> dict:
    e = {"ts": now, "title": m["title"], "text": m["text"], "event": m["event"], "result": result}
    st["log"] = (st.get("log") or [])[-(LOG_KEEP - 1):] + [e]
    return e


def dispatch(m: dict, cfg: dict, st: dict, now: float):
    on = [c for c in CHANNELS if cfg[c]["on"]]
    result = {}
    for c in on:
        err = _send(c, cfg, m)
        result[c] = "ok" if err is None else err
    e = _log(st, m, result, now)
    for c in on:
        if result[c] != "ok":
            _pending.append({"msg": m, "channel": c, "first": now, "log": e})


def retry(cfg: dict, st: dict, now: float) -> bool:
    """Try the failed messages again; True when something changed."""
    changed = False
    for p in list(_pending):
        c = p["channel"]
        if not cfg[c]["on"]:
            _pending.remove(p)
            continue
        err = _send(c, cfg, p["msg"])
        if err is None or now - p["first"] >= RETRY_FOR:
            _pending.remove(p)
            p["log"]["result"][c] = "ok (sent again)" if err is None else f"given up: {err}"
            changed = True
    return changed


def push(m: dict) -> bool:
    """Send a message now, outside the rounds (timers): on every channel switched
    on, when its event is switched on. False: nothing to send it to."""
    cfg = load()
    if not any(cfg[c]["on"] for c in CHANNELS) or not cfg["events"].get(m["event"], True):
        return False
    with _lock:
        st = load_state()
        dispatch(m, cfg, st, time.time())
        save_state(st)
    return True


def tick(app, now: float | None = None):
    """One round: read the values, compare, send."""
    now = now or time.time()
    cfg = load()
    with _lock:
        st = load_state()
        before = json.dumps(st, sort_keys=True)
        if not any(cfg[c]["on"] for c in CHANNELS):
            _pending.clear()
            _mem["task_until"] = None
            if st.get("armed"):
                save_state(_fresh_state(st.get("log")))
            return
        changed = retry(cfg, st, now)
        try:
            snap = I.collect(app, now)
            if cfg["events"].get("inventory", True):
                snap["inventory"] = _inventory(app, now)
        except Exception as e:                           # noqa: BLE001
            print(f"[notify] reading the values: {e}", flush=True)
            if changed:
                save_state(st)
            return
        msgs = evaluate(snap, st, cfg, now)
        st["armed"] = True
        for m in msgs:
            if cfg["events"].get(m["event"], True):
                dispatch(m, cfg, st, now)
        if changed or json.dumps(st, sort_keys=True) != before:
            save_state(st)


def scheduler(app, period: float = TICK):
    """Background thread: a round every `period` s (or at once when woken)."""
    def loop():
        while True:
            try:
                tick(app)
            except Exception as e:                       # noqa: BLE001 - keep the thread alive
                print(f"[notify] {e}", flush=True)
            _wake.wait(period)
            _wake.clear()
    t = threading.Thread(target=loop, name="notify", daemon=True)
    t.start()
    return t


# ------------------------------------------------------------------ endpoints
def _err(msg, code=400):
    return jsonify({"error": msg}), code


def _out():
    st = load_state()
    return jsonify({"settings": public(load()), "state": STATE, "log": list(reversed(st.get("log") or [])),
                    "armed": bool(st.get("armed"))})


@bp.route("/api/notify", methods=["GET", "PUT"])
def settings():
    """Notification settings (secrets masked), channel state, last messages."""
    if request.method == "GET":
        return _out()
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return _err("JSON object expected")
    try:
        with _lock:
            old = load()
            cfg = apply(old, body)
            cfg["base_url"] = request.host_url.rstrip("/")
            save(cfg)
            was_on = any(old[c]["on"] for c in CHANNELS)
            if not was_on and any(cfg[c]["on"] for c in CHANNELS):
                st = load_state()
                save_state(_fresh_state(st.get("log")))    # start from now
                _mem["task_until"] = None
            for c in CHANNELS:
                if not cfg[c]["on"]:
                    STATE[c].update(ok=None, error=None)
    except ValueError as e:
        return _err(str(e))
    _wake.set()
    return _out()


@bp.route("/api/notify/test", methods=["POST"])
def test():
    """{channel: ntfy | ha}: a test message on a saved channel (also when switched off)."""
    body = request.get_json(silent=True) or {}
    c = body.get("channel")
    if c not in CHANNELS:
        return _err("channel: ntfy or ha")
    cfg = load()
    if c == "ntfy" and not cfg["ntfy"]["topic"]:
        return _err("ntfy: enter a topic and save first", 409)
    if c == "ha" and not (cfg["ha"]["url"] and cfg["ha"]["token"] and cfg["ha"]["services"]):
        return _err("Home Assistant: enter URL, token and service and save first", 409)
    base = (cfg.get("base_url") or request.host_url).rstrip("/")
    m = _msg("test", "FermentiMcFermentiFace", "Test message: notifications reach you here.", base + "/#system",
             emoji="wave", tag="test")
    with _lock:
        err = _send(c, cfg, m)
        st = load_state()
        _log(st, m, {c: "ok" if err is None else err}, time.time())
        save_state(st)
    if err:
        return _err(f"not sent: {err}", 502)
    return _out()
