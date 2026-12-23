"""Fermenter control server (Raspberry Pi side).

Phase 1: receives ESP32 telemetry, logs it to SQLite, and returns the current
setpoints (from a running profile, or the manual setpoints otherwise).

Run:  python3 server.py [--port N] [--local]   (options.py; without them on 0.0.0.0:8080; web server: waitress)

Endpoints:
  POST /api/poll             ESP32 telemetry in, setpoints + time out
  GET  /api/status           latest telemetry + profile + active setpoints
  GET  /api/log?since=<ts>   telemetry rows since a unix timestamp (&until=, &limit=,
                             &points= for averaged values, e.g. Grafana)
  GET/POST /api/manual       get/set the manual setpoints
  GET/POST /api/profile      get/set the profile points
  POST /api/profile/start|stop
  /api/templates, /api/batches, /api/sake/calc   recipes + batch log (see brewing.py);
                             koji runs = stretches of this log (_ferm_runs)
  /api/backup                download, USB stick, restore (see backup.py)
  /api/auth                  tokens, optional password (see auth.py)
  /api/openapi.json, /api/docs   description of all endpoints (openapi.py)
  /mcp                       MCP for Claude (mcp_server.py)
  /api/integrations, /metrics    MQTT / Home Assistant, InfluxDB, Prometheus, Grafana
                             (integrations.py)
  /api/notify                push notifications: ntfy, Home Assistant (notify.py)
  /api/ha                    Home Assistant as a data source: trackers, koji values (ha_source.py)
  GET  /api/version          the version running here (version.py)
  /api/timers                soaking / steaming / free timers, kept on the server (timers.py)
  GET  /                     live status page

Environment: FMCFF_DATA  the data folder (default: data/ next to this file);
FMCFF_DESKTOP=1  run by the desktop app (desktop/app.py, desktop_mode.py): on
127.0.0.1 only, the Devices part off at first, no shutdown / reboot.
"""

import os
import io
import csv
import json
import math
import time
import datetime
import sqlite3
import threading
import shutil
import subprocess
from flask import Flask, request, jsonify, render_template, Response

if __name__ == "__main__":          # before anything opens the data folder
    import options
    ADDRESS = options.read(local=os.environ.get("FMCFF_DESKTOP") == "1")

from curve import Profile
import auth
import backup
import integrations
import ha_source
import mcp_server
import notify
import timers
import openapi
import brewing
import prefs
import home
import desktop_mode
import guard
import jsonfile
import setpoints
import version

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("FMCFF_DATA") or os.path.join(HERE, "data")
DESKTOP = os.environ.get("FMCFF_DESKTOP") == "1"
THREADS = 12        # requests answered at the same time; one more waits for a free thread
os.makedirs(DATA, exist_ok=True)
# a restore uploaded before the restart is applied first, before anything reads data/
backup.init(DATA, schema=lambda: brewing.SCHEMA_VERSION)
RESTORED = backup.apply_pending()          # noted in the activity log once brewing.db is open
DB            = os.path.join(DATA, "telemetry.db")
PROFILE_FILE  = os.path.join(DATA, "profile.json")
MANUAL_FILE   = os.path.join(DATA, "manual.json")
PROFILES_FILE = os.path.join(DATA, "profiles.json")   # named profile library
TRACKER_CFG_FILE = os.path.join(DATA, "tracker_config.json")  # per-tracker settings

app = Flask(__name__)
app.config["TEMPLATES_AUTO_RELOAD"] = True   # pick up index.html edits without a restart
app.jinja_env.auto_reload = True
if DESKTOP:
    desktop_mode.init(app, DATA)   # before auth: this computer only, the app's cookie
auth.init(app, DATA)        # tokens, optional password (off by default)
guard.init(app)             # input no page could work with is refused; errors of the API as JSON

# recipe templates + batches (data/brewing.db); batch temperatures come from the tracker log
brewing.init(DATA, temps=lambda dev, t0, t1: _tracker_temps(dev, t0, t1),
             devices=lambda: _tracker_device_ids(),
             runs=lambda: _ferm_runs(), series=lambda t0, t1: _ferm_series(t0, t1))
app.register_blueprint(brewing.bp)
app.register_blueprint(backup.bp)
app.register_blueprint(openapi.bp)
app.register_blueprint(mcp_server.bp)
prefs.init(DATA, devices=not DESKTOP)   # dashboard-wide view settings (Devices on / off)
app.register_blueprint(prefs.bp)
app.register_blueprint(home.bp)   # Home page (start page): attention, batches, tasks, devices, tastings, cellar
if RESTORED:
    import activity
    activity.note("backup restored" if RESTORED.get("ok") else "restore failed",
                  {k: RESTORED.get(k) for k in ("created", "files", "safety", "error")}, who=RESTORED.get("by"))
integrations.init(app, DATA)   # MQTT / Home Assistant, InfluxDB, Prometheus, Grafana
notify.init(app, DATA)         # push notifications: ntfy, Home Assistant
timers.init(app, DATA)         # soaking / steaming timers
# Home Assistant as a data source: trackers and koji values (rows in the telemetry DB)
ha_source.init(app, DATA, db=lambda: _db(), seen=lambda dev, e: _ha_seen(dev, e),
               offset=lambda dev: _tcfg(dev)["offset"])

profile = Profile()
profile.load(PROFILE_FILE)

# Factory defaults — kept in sync with the ESP32's config.py.
FACTORY = {
    "heat_enabled": 1, "temp_enabled": 1, "rh_enabled": 1, "idle_enabled": 1,
    "target": 30.0, "dt_lower": 0.5, "dt_floor": 2.0, "dt_ceil": 2.0,
    "temp_lower": 31.0, "temp_upper": 32.0,
    "temp_pwm_f1": 100, "temp_pwm_f2": 100,
    "rh_lower": 85, "rh_upper": 90,
    "rh_pwm_f1": 50, "rh_pwm_f2": 35,
    "idle_max_idle": 30,
    "idle_pwm_f1": 35, "idle_pwm_f2": 50,
}
# Setpoints used when no profile is running (also the base a profile builds on).
manual = dict(FACTORY)
# Only adopt keys we still know about, so orphaned pre-redesign keys
# (heat_lower/heat_upper/min_room) don't linger and get pushed.
manual.update(setpoints.clean(jsonfile.load(MANUAL_FILE, {}), strict=False))

# Named profile library: {name: [points]}
profiles = {str(k): setpoints.points(v, strict=False) for k, v in jsonfile.load(PROFILES_FILE, {}).items()}

last_telemetry = {}
last_poll_ts = None # time of the last ESP32 poll
last_tracker = {}   # device_id -> {"ts", "temp", "raw", "batt", "interval_s", "power"}
tracker_seen = {}   # device_id -> time of the last contact (reading or heartbeat)
tracker_power = {}  # device_id -> "usb" / "batt", as last reported (heartbeats too)
tracker_measure = set()   # device ids with a pending "measure now" request

# Per-tracker settings, edited in the dashboard and handed to the node in the
# reply to every heartbeat / reading.  Offset and alarm limits are applied here
# on the Pi; only the interval actually travels to the node.
TRACKER_DEFAULTS = {"interval_s": 1800, "offset": 0.0, "alarm_min": None, "alarm_max": None}
TRACKER_INTERVAL_MIN, TRACKER_INTERVAL_MAX = 10, 24 * 3600
tracker_cfg = jsonfile.load(TRACKER_CFG_FILE, {})


def _save_manual():
    jsonfile.save(MANUAL_FILE, manual)


def _save_tracker_cfg():
    jsonfile.save(TRACKER_CFG_FILE, tracker_cfg)


def _tcfg(dev):
    """Effective settings for a tracker: defaults overlaid with what was saved."""
    c = dict(TRACKER_DEFAULTS)
    c.update(tracker_cfg.get(dev, {}))
    return c


def _json() -> dict:
    d = request.get_json(force=True, silent=True)
    return d if isinstance(d, dict) else {}


def _num(v):
    """float(v), or None for empty / missing / unparsable input."""
    if v is None or v == "":
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) and abs(x) < guard.MAX_NUM else None


def _power(t):
    return t.get("power") if t.get("power") in ("usb", "batt") else None


def _node_reply(dev):
    """What a tracker node gets back: its interval + a pending measure request."""
    reply = {"ok": True, "interval_s": int(_tcfg(dev)["interval_s"])}
    if dev in tracker_measure:
        tracker_measure.discard(dev)
        reply["measure"] = True
    return reply


def _save_profiles():
    jsonfile.save(PROFILES_FILE, profiles)


def _db():
    c = sqlite3.connect(DB)
    c.execute("""CREATE TABLE IF NOT EXISTS telemetry (
        ts REAL, core REAL, chamber REAL, rh REAL,
        heater INTEGER, fan1 INTEGER, fan2 INTEGER, fan TEXT)""")
    c.execute("CREATE TABLE IF NOT EXISTS events (ts REAL, name TEXT)")
    c.execute("CREATE TABLE IF NOT EXISTS tracker (ts REAL, device TEXT, temp REAL, batt REAL, rh REAL)")
    c.execute("CREATE INDEX IF NOT EXISTS tracker_dev_ts ON tracker(device, ts)")
    c.execute("CREATE INDEX IF NOT EXISTS telemetry_ts ON telemetry(ts)")
    return c


_last_step = -2   # index of the last-logged profile step (-2 = not running)
logging_on = True # whether telemetry is written to the DB (auto-on at profile start)


# Migrate older DBs that predate the `fan` (fan status) column and the
# trackers' humidity (Home Assistant sources).
for _sql in ("ALTER TABLE telemetry ADD COLUMN fan TEXT", "ALTER TABLE tracker ADD COLUMN rh REAL"):
    try:
        _c = _db(); _c.execute(_sql); _c.commit(); _c.close()
    except Exception:
        pass


def current_setpoints():
    sp = dict(manual)
    if profile.running:
        sp.update(profile.current_setpoints())
    return sp


# ------------------------------------------------------------------- routes
@app.route("/api/poll", methods=["POST"])
def poll():
    global last_telemetry, last_poll_ts, _last_step
    tel = guard.device_body()
    if "fan" in tel:                                     # a text: which control runs the fans
        tel["fan"] = guard.text(tel["fan"], 20)
    last_telemetry = tel
    last_poll_ts = time.time()

    # While Home Assistant records the koji values, they are the log (one source at a time).
    if logging_on and not ha_source.koji_recording():
        try:
            c = _db()
            c.execute("INSERT INTO telemetry (ts,core,chamber,rh,heater,fan1,fan2,fan) "
                      "VALUES (?,?,?,?,?,?,?,?)",
                      (time.time(), *(_num(tel.get(k)) for k in ("core", "chamber", "rh")),
                       1 if tel.get("heater") else 0, _num(tel.get("fan1")), _num(tel.get("fan2")),
                       guard.text(tel.get("fan"), 20) or None))
            c.commit()
            c.close()
        except Exception as e:
            print("[db] error:", e)

        # Log profile step transitions as events (chart markers + history)
        if profile.running:
            idx = profile.current_index()
            if idx >= 0 and idx != _last_step:
                _last_step = idx
                try:
                    cc = _db()
                    cc.execute("INSERT INTO events VALUES (?,?)", (time.time(), profile.current_name()))
                    cc.commit(); cc.close()
                except Exception as e:
                    print("[db] event error:", e)
        else:
            _last_step = -2

    resp = {
        "time": int(time.time()),
        "running": profile.running,
        "setpoints": current_setpoints(),
        # prof_ver identifies the active curve; 0 = no running profile → the
        # ESP32 clears its local copy.  The full curve rides along only when the
        # ESP32 advertises a different version (start / edit / it lost its copy).
        "prof_ver": profile.ver if profile.running else 0,
    }
    if profile.running and tel.get("prof_ver", 0) != profile.ver:
        resp["profile"] = {
            "start_epoch": profile.started_at,   # Unix epoch, matches the ESP32
            "ver":         profile.ver,
            "points":      profile.points,
        }
    return jsonify(resp)


@app.route("/api/status")
def status():
    return jsonify({
        "telemetry": last_telemetry,
        "seen":      last_poll_ts,
        "profile":   profile.to_dict(),
        "setpoints": current_setpoints(),
        "logging":   logging_on,
        "koji_ha":   _koji_ha(),
    })


def _koji_ha():
    """Koji values from Home Assistant, where mapped: recording, since, the last values."""
    k = ha_source.load()["koji"] if ha_source.DATA else None
    if not k or not any(k[x] for x in ha_source.KOJI):
        return None
    return {"record": ha_source.koji_recording(), "since": k["since"], "last": ha_source.STATE.get("koji"),
            "error": ha_source.STATE.get("error")}


def _range(default_since):
    """?since= / ?until= (unix time), ?limit= (rows), ?points= (averaged)."""
    since, until = guard.number("since", default_since), guard.number("until")
    limit, points = guard.number("limit", whole=True), guard.number("points", whole=True)
    return (since, until, None if limit is None else max(1, min(limit, 100000)),
            None if points is None else max(10, min(points, 5000)))


@app.route("/api/log")
def log():
    since, until, limit, points = _range(time.time() - 3600)
    if points:                     # averaged: [{ts, core, chamber, rh, heater (share on)}]
        rows, _ = _ferm_series(since, until or time.time(), points)
        rd = lambda v, n=3: None if v is None else round(v, n)
        return jsonify([{"ts": r[0], "core": rd(r[1]), "chamber": rd(r[2]), "rh": rd(r[3], 2), "heater": rd(r[4])}
                        for r in rows])
    c = _db()
    rows = c.execute(
        "SELECT ts,core,chamber,rh,heater,fan1,fan2,fan FROM telemetry "
        "WHERE ts>=? AND ts<=? ORDER BY ts" + (f" LIMIT {limit}" if limit else ""),
        (since, until if until is not None else float("inf"))).fetchall()
    c.close()
    return jsonify([
        {"ts": r[0], "core": r[1], "chamber": r[2], "rh": r[3],
         "heater": r[4], "fan1": r[5], "fan2": r[6], "fan": r[7]} for r in rows])


@app.route("/api/manual", methods=["GET", "POST"])
def api_manual():
    if request.method == "POST":
        try:
            manual.update(setpoints.clean(_json()))
        except ValueError as e:
            return jsonify({"ok": False, "error": str(e)}), 400
        _save_manual()
    return jsonify(manual)


@app.route("/api/manual/reset", methods=["POST"])
def api_manual_reset():
    manual.clear()
    manual.update(FACTORY)
    _save_manual()
    return jsonify(manual)


# ------------------------------------------------------ named profile library
@app.route("/api/profiles")
def profiles_list():
    return jsonify(sorted(profiles.keys()))


@app.route("/api/profiles/<name>", methods=["GET", "POST", "DELETE"])
def profiles_item(name):
    if request.method == "POST":
        try:
            profiles[name[:60]] = setpoints.points(_json().get("points", []))
        except ValueError as e:
            return jsonify({"ok": False, "error": str(e)}), 400
        _save_profiles()
        return jsonify({"ok": True})
    if request.method == "DELETE":
        profiles.pop(name, None)
        _save_profiles()
        return jsonify({"ok": True})
    return jsonify({"points": profiles.get(name, [])})


@app.route("/api/profile", methods=["GET", "POST"])
def api_profile():
    if request.method == "POST":
        try:
            profile.set_points(setpoints.points(_json().get("points", [])))
        except ValueError as e:
            return jsonify({"ok": False, "error": str(e)}), 400
        profile.save(PROFILE_FILE)
    return jsonify(profile.to_dict())


@app.route("/api/profile/<action>", methods=["POST"])
def profile_action(action):
    global _last_step, logging_on
    if action == "start":
        profile.start()
        _last_step = -2          # ensure the first step is logged on next poll
        logging_on = True        # auto-start logging with the profile
    elif action == "stop":
        profile.stop()
    profile.save(PROFILE_FILE)   # persist run-state so a restart resumes it
    return jsonify(profile.to_dict())


@app.route("/api/events")
def events():
    since = guard.number("since", time.time() - 3600)
    c = _db()
    rows = c.execute("SELECT ts,name FROM events WHERE ts>=? ORDER BY ts", (since,)).fetchall()
    c.close()
    return jsonify([{"ts": r[0], "name": r[1]} for r in rows])


# ------------------------------------------------------------- logging control
@app.route("/api/logging/<action>", methods=["POST"])
def logging_ctl(action):
    global logging_on
    if action == "on":
        logging_on = True
    elif action == "off":
        logging_on = False
    elif action == "toggle":
        logging_on = not logging_on
    return jsonify({"logging": logging_on})


@app.route("/api/log/reset", methods=["POST"])
def log_reset():
    c = _db()
    c.execute("DELETE FROM telemetry")
    c.execute("DELETE FROM events")
    c.commit()
    c.close()
    return jsonify({"ok": True})


@app.route("/api/export.csv")
def export_csv():
    c = _db()
    rows = c.execute("SELECT ts,core,chamber,rh,heater,fan1,fan2,fan "
                     "FROM telemetry ORDER BY ts").fetchall()
    c.close()

    # German-Excel friendly: ';' as column separator, ',' as decimal point.
    def de(v):
        if v is None:
            return ""
        if isinstance(v, float):
            return str(v).replace(".", ",")
        return str(v)

    buf = io.StringIO()
    buf.write("sep=;\r\n")                    # tells Excel the delimiter
    w = csv.writer(buf, delimiter=";")
    w.writerow(["timestamp", "datetime", "core_c", "chamber_c", "rh_pct",
                "heater", "fan1_pct", "fan2_pct", "fan_state"])
    for r in rows:
        dt = datetime.datetime.fromtimestamp(r[0]).isoformat(sep=" ", timespec="seconds")
        w.writerow([de(r[0]), dt, de(r[1]), de(r[2]), de(r[3]),
                    de(r[4]), de(r[5]), de(r[6]), de(r[7])])
    return Response(buf.getvalue(), mimetype="text/csv; charset=utf-8",
                    headers={"Content-Disposition": "attachment; filename=fermenter_log.csv"})


POWER_CMDS = {"shutdown": "poweroff", "reboot": "reboot"}


def _power_allowed():
    """True if the service user may run poweroff/reboot via sudo without a
    password (sudoers rule, see README).  Not the case in the server
    container, where the service runs without sudo, nor in the desktop app."""
    sudo = shutil.which("sudo")
    if DESKTOP:
        return False
    if not sudo:
        return False
    try:
        return all(subprocess.run([sudo, "-n", "-l", c], capture_output=True,
                                  timeout=5).returncode == 0
                   for c in POWER_CMDS.values())
    except (OSError, subprocess.SubprocessError):
        return False


@app.route("/api/power", methods=["GET"])
def power_info():
    return jsonify({"available": _power_allowed()})


@app.route("/api/power/<action>", methods=["POST"])
def power(action):
    """Clean shutdown / reboot of the host.  Delayed by a second so the HTTP
    response reaches the browser first."""
    if action not in POWER_CMDS:
        return jsonify({"ok": False, "error": "unknown action"}), 400
    if not _power_allowed():
        return jsonify({"ok": False, "error": "not available on this host: "
                        "the service user has no sudo rule for poweroff/reboot"}), 501
    cmd = ["sudo", "-n", POWER_CMDS[action]]
    threading.Timer(1.0, lambda: subprocess.Popen(cmd)).start()
    return jsonify({"ok": True, "action": action})


# ------------------------------------------------------ sensor-only trackers
@app.route("/api/track", methods=["POST"])
def track():
    t = guard.device_body()
    dev = guard.text(t.get("id")) or "tracker"
    now = time.time()
    raw = _num(t.get("temp"))
    batt = _num(t.get("batt"))
    # Calibration offset is applied here, so the log, chart and CSV all carry
    # the corrected value and the node never needs to know about it.
    temp = None if raw is None else round(raw + float(_tcfg(dev)["offset"] or 0), 2)
    reply = _node_reply(dev)
    # interval_s = what the node runs on from now on (the one we hand it back),
    # so the dashboard can estimate the next reading even for a sleeping node.
    last_tracker[dev] = {"ts": now, "temp": temp, "raw": raw, "batt": batt,
                         "interval_s": reply["interval_s"], "power": _power(t)}
    tracker_seen[dev] = now
    try:
        c = _db()
        c.execute("INSERT INTO tracker (ts, device, temp, batt) VALUES (?,?,?,?)", (now, dev, temp, batt))
        c.commit(); c.close()
    except Exception as e:
        print("[db] track error:", e)
    return jsonify(reply)


@app.route("/api/track/ping", methods=["POST"])
def track_ping():
    """Heartbeat from an always-on (mains-powered) tracker, every few seconds.

    Keeps the dashboard's "last signal" fresh between readings and hands the
    node its current interval plus any pending "measure now" request — so a
    change in the dashboard takes effect within one heartbeat.
    """
    t = guard.device_body()
    dev = guard.text(t.get("id")) or "tracker"
    tracker_seen[dev] = time.time()
    tracker_power[dev] = _power(t) or tracker_power.get(dev)
    if dev in last_tracker:
        last_tracker[dev]["power"] = tracker_power[dev]
    return jsonify(_node_reply(dev))


@app.route("/api/track/config", methods=["GET", "POST"])
def track_config():
    """Dashboard: read / change one tracker's settings (device=<id>)."""
    dev = request.args.get("device", "moromi")
    if request.method == "POST":
        d = _json()
        cur = _tcfg(dev)
        if "interval_s" in d and _num(d["interval_s"]) is not None:
            cur["interval_s"] = int(max(TRACKER_INTERVAL_MIN,
                                        min(TRACKER_INTERVAL_MAX, _num(d["interval_s"]))))
        if "offset" in d:
            off = _num(d["offset"]) or 0.0
            cur["offset"] = max(-10.0, min(10.0, off))
        for k in ("alarm_min", "alarm_max"):
            if k in d:
                cur[k] = _num(d[k])            # empty field → no limit
        tracker_cfg[dev] = cur
        _save_tracker_cfg()
    return jsonify(_tcfg(dev))


@app.route("/api/track/measure", methods=["POST"])
def track_measure():
    """Ask an always-on tracker for a reading now (delivered with its next heartbeat)."""
    dev = request.args.get("device", "moromi")
    tracker_measure.add(dev)
    return jsonify({"ok": True})


@app.route("/api/track/reset", methods=["POST"])
def track_reset():
    """Delete a tracker's logged rows (device=<id>), or all if unspecified."""
    dev = request.args.get("device")
    c = _db()
    if dev:
        c.execute("DELETE FROM tracker WHERE device=?", (dev,))
        last_tracker.pop(dev, None)
        tracker_seen.pop(dev, None)
    else:
        c.execute("DELETE FROM tracker")
        last_tracker.clear()
        tracker_seen.clear()
    c.commit(); c.close()
    return jsonify({"ok": True})


@app.route("/api/track/latest")
def track_latest():
    """Latest reading per tracker, plus last contact and current settings.
    Trackers from Home Assistant: source "ha", their entities and read errors."""
    out = {}
    ha = ha_source.devices()
    for dev in set(last_tracker) | set(tracker_seen) | set(ha):
        e = dict(last_tracker.get(dev, {}))
        e["seen"] = tracker_seen.get(dev)
        e.setdefault("power", tracker_power.get(dev))
        e["config"] = _tcfg(dev)
        if dev in ha:
            ents = ha_source.STATE.get("entities") or {}
            e.update(source="ha", entities=ha[dev], power=None,
                     error="; ".join(f"{x}: {ents[x]['error']}" for x in ha[dev].values()
                                     if x in ents and ents[x].get("error")) or None)
        out[dev] = e
    return jsonify(out)


def _ha_seen(dev, e):
    """A value of a tracker from Home Assistant (ha_source.py) for the live view."""
    last_tracker[dev] = dict(e, interval_s=None, power=None)
    tracker_seen[dev] = e["ts"]


def _tracker_device_ids():
    """Every tracker id we know of: from the DB (survives a restart) plus the
    in-memory state, so a node that just reported shows up right away."""
    devs = set(last_tracker) | set(tracker_seen) | set(ha_source.devices())
    try:
        c = _db()
        devs |= {r[0] for r in c.execute(
            "SELECT DISTINCT device FROM tracker WHERE device IS NOT NULL")}
        c.close()
    except Exception as e:
        print("[db] devices error:", e)
    return sorted(devs)


def _tracker_temps(dev, t0, t1, max_points=1500):
    """A tracker's temperatures between t0 and t1 as [(ts, °C)], averaged into
    at most `max_points` buckets (an always-on node logs every few seconds)."""
    bucket = max(60.0, (t1 - t0) / max_points)
    c = _db()
    rows = c.execute(
        "SELECT AVG(ts), AVG(temp) FROM tracker WHERE device=? AND ts>=? AND ts<=? "
        "AND temp > -20 AND temp < 80 GROUP BY CAST((ts - ?) / ? AS INTEGER) ORDER BY 1",
        (dev, t0, t1, t0, bucket)).fetchall()
    c.close()
    return [(r[0], r[1]) for r in rows]


RUN_GAP_S = 2 * 3600     # a pause in the fermenter log longer than this ends a run
RUN_MIN_S = 3600         # shorter stretches (tests, a quick look) are no runs


def _ferm_runs():
    """Stretches of the fermenter log without a gap longer than RUN_GAP_S, with
    the profile steps logged in them: [{t0, t1, ongoing, steps}], oldest first."""
    c = _db()
    try:
        edges = c.execute(
            "SELECT ts, gp, gn FROM (SELECT ts, ts - LAG(ts) OVER w AS gp, LEAD(ts) OVER w - ts AS gn "
            "FROM telemetry WINDOW w AS (ORDER BY ts)) "
            "WHERE gp IS NULL OR gp > ? OR gn IS NULL OR gn > ?", (RUN_GAP_S, RUN_GAP_S)).fetchall()
        runs, t0 = [], None
        for ts, gp, gn in edges:
            if gp is None or gp > RUN_GAP_S:
                t0 = ts
            if t0 is not None and (gn is None or gn > RUN_GAP_S):
                if ts - t0 >= RUN_MIN_S:
                    runs.append({"t0": t0, "t1": ts, "ongoing": gn is None and time.time() - ts < 600})
                t0 = None
        for r in runs:
            r["steps"] = [{"ts": t, "name": n} for t, n in c.execute(
                "SELECT ts, name FROM events WHERE ts>=? AND ts<=? ORDER BY ts", (r["t0"], r["t1"]))]
        return runs
    finally:
        c.close()


def _ferm_series(t0, t1, max_points=600):
    """The fermenter log between t0 and t1 as bucket averages
    [(ts, core, chamber, rh, heater share)], plus the profile steps."""
    bucket = max(60.0, (t1 - t0) / max_points)
    c = _db()
    try:
        rows = c.execute(
            "SELECT AVG(ts), AVG(CASE WHEN core > 0 AND core < 80 THEN core END), "
            "AVG(CASE WHEN chamber > -20 AND chamber < 80 THEN chamber END), "
            "AVG(CASE WHEN rh >= 0 AND rh <= 100 THEN rh END), AVG(heater) "
            "FROM telemetry WHERE ts>=? AND ts<=? GROUP BY CAST((ts - ?) / ? AS INTEGER) ORDER BY 1",
            (t0, t1, t0, bucket)).fetchall()
        steps = [{"ts": t, "name": n} for t, n in c.execute(
            "SELECT ts, name FROM events WHERE ts>=? AND ts<=? ORDER BY ts", (t0, t1))]
        return [tuple(r) for r in rows], steps
    finally:
        c.close()


@app.route("/api/track/devices")
def track_devices():
    """Tracker ids for the dashboard's picker. Trackers register themselves
    simply by POSTing — nothing to configure here."""
    return jsonify(_tracker_device_ids())


@app.route("/api/track/log")
def track_log():
    dev = request.args.get("device", "moromi")
    since, until, limit, points = _range(time.time() - 24 * 3600)
    if points:                     # averaged: [{ts, temp}]
        return jsonify([{"ts": t, "temp": None if v is None else round(v, 3)}
                        for t, v in _tracker_temps(dev, since, until or time.time(), points)])
    c = _db()
    rows = c.execute("SELECT ts,temp,batt,rh FROM tracker WHERE device=? AND ts>=? AND ts<=? ORDER BY ts"
                     + (f" LIMIT {limit}" if limit else ""),
                     (dev, since, until if until is not None else float("inf"))).fetchall()
    c.close()
    return jsonify([{"ts": r[0], "temp": r[1], "batt": r[2], "rh": r[3]} for r in rows])


@app.route("/api/track/export.csv")
def track_export_csv():
    dev = request.args.get("device", "moromi")
    c = _db()
    rows = c.execute("SELECT ts,temp,batt,rh FROM tracker WHERE device=? ORDER BY ts",
                     (dev,)).fetchall()
    c.close()

    def de(v):
        if v is None:
            return ""
        return str(v).replace(".", ",") if isinstance(v, float) else str(v)

    buf = io.StringIO()
    buf.write("sep=;\r\n")
    w = csv.writer(buf, delimiter=";")
    w.writerow(["timestamp", "datetime", "temp_c", "batt_v", "rh_pct"])
    for r in rows:
        dt = datetime.datetime.fromtimestamp(r[0]).isoformat(sep=" ", timespec="seconds")
        w.writerow([de(r[0]), dt, de(r[1]), de(r[2]), de(r[3])])
    # Quote the filename and strip anything awkward — a device id may contain
    # spaces, which an unquoted Content-Disposition token can't carry (browsers
    # truncate the name there).
    safe = "".join(c if (c.isalnum() or c in "._-") else "_" for c in dev) or "tracker"
    return Response(buf.getvalue(), mimetype="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="%s_log.csv"' % safe})


@app.route("/")
def index():
    # ?v=<mtime> on the static files: browsers fetch them anew after an update
    static = os.path.join(HERE, "static")
    v = int(max(os.path.getmtime(os.path.join(static, f))
                for f in os.listdir(static) if f.endswith((".js", ".css"))))
    return render_template("index.html", v=v, prefs=prefs.load(), me=auth.me(), desktop=DESKTOP, version=version.info())


@app.route("/api/version")
def version_info():
    return jsonify(version.info())


def background():
    """The server's background threads (also started by the desktop app)."""
    backup.scheduler()          # daily USB backup, where set up
    integrations.scheduler(app) # sends to MQTT / InfluxDB, where switched on
    notify.scheduler(app)       # push notifications, where switched on
    timers.scheduler()          # timers that run out: push
    ha_source.scheduler()       # reads Home Assistant, where switched on


def serve(host: str, port: int = 8080):
    """Answers requests until the process ends. waitress is a web server made
    for lasting use; without it (not installed) Flask's own one."""
    try:
        import waitress
    except ImportError:
        print("[server] waitress is missing (pip install -r requirements.txt): Flask's development server instead")
        app.run(host=host, port=port)
        return
    waitress.serve(app, host=host, port=port, threads=THREADS, ident=None, clear_untrusted_proxy_headers=True)


if __name__ == "__main__":
    print(f"[server] FermentiMcFermentiFace {version.info()['label']} {version.info()['commit']}".rstrip(), flush=True)
    background()
    print(f"[server] {options.address(*ADDRESS)}", flush=True)
    serve(*ADDRESS)
