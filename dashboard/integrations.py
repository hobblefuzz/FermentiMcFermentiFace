"""Integrations: the dashboard's values for other systems (System page).

Not tested against real brokers / servers yet (only against stand-ins in
tests/test_integrations.py) - reports welcome.

The dashboard sends (off by default, one switch each):
  MQTT        state as JSON per device, retained:
                <prefix>/status                  online / offline (last will)
                <prefix>/fermenter/state
                <prefix>/tracker/<device>/state
                <prefix>/batch/<id>/state        running batches
              Home Assistant discovery (optional): the fermenter, every tracker
              and every running batch appear as devices; a finished batch is
              removed. Also usable by Node-RED, ioBroker, openHAB.
  InfluxDB    line protocol over HTTP: 1.x (/write, user + password) or 2.x / 3.x
              (/api/v2/write, token). Measurements fermenter, tracker (every
              logged row), moromi (the evaluated measurements), batch (status).
              "Send history" sends everything stored once.
Every 30 s; batch values every 5 min (or at once after "Send now").

The other side fetches (read token when the dashboard is protected):
  GET /metrics                          Prometheus text format
  GET /api/schedule.ics                 open tasks of all running batches (brewing.py)
  GET /api/integrations/grafana.json    Grafana dashboard for the Infinity plugin

The values come from the dashboard's own API (Flask test client, marked as an
internal read by auth.INTERNAL), so they are the same as on the pages.
Settings in data/integrations.json: not part of backups (passwords, tokens),
the secrets are never sent back to the browser.

Endpoints:
  GET/PUT /api/integrations                 settings (secrets masked) + state
  POST    /api/integrations/<kind>/send     send now (mqtt | influx)
  POST    /api/integrations/influx/history  send the stored history once
  GET     /api/integrations/grafana.json
  GET     /metrics
"""

from __future__ import annotations

import base64
import datetime
import json
import math
import os
import re
import socket
import ssl
import struct
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from flask import Blueprint, Response, current_app, jsonify, request

import auth

bp = Blueprint("integrations", __name__)

FILE = "integrations.json"
TICK = 30                    # s between sends
BATCH_EVERY = 300            # s between batch value refreshes
REDISCOVER = 1800            # s: Home Assistant discovery sent again
FERM_OFFLINE = 60            # s without an ESP32 poll -> fermenter offline (polls every 5 s)
PAGE = 5000                  # rows per read / InfluxDB write
REPO = "https://github.com/hobblefuzz/FermentiMcFermentiFace"
DAY = 86400
NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,40}$")

DEFAULTS = {
    "mqtt": {"on": False, "host": "", "port": 1883, "tls": False, "user": "", "password": "",
             "prefix": "fermenti", "discovery": True, "discovery_prefix": "homeassistant"},
    "influx": {"on": False, "url": "", "version": 2, "org": "", "bucket": "", "token": "",
               "database": "", "user": "", "password": ""},
    "base_url": "",
}
SECRETS = {"mqtt": ("password",), "influx": ("token", "password")}

DATA = None
_lock = threading.RLock()        # one send at a time (scheduler, "send now", history)
_wake = threading.Event()
STATE = {"mqtt": {"ok": None, "last": None, "error": None, "sent": 0},
         "influx": {"ok": None, "last": None, "error": None, "sent": 0, "history": None}}
_cache = {"batches": None, "other": [], "ts": 0.0}
_mq = {"client": None, "key": None, "discovered": 0.0, "batches": set(), "cleared": False}
_cur = {}                        # InfluxDB: series -> last ts sent


class SendError(Exception):
    pass


def init(app, data_dir: str):
    global DATA
    DATA = data_dir
    app.register_blueprint(bp)


# ------------------------------------------------------------------ settings
def _path():
    return os.path.join(DATA, FILE)


def load() -> dict:
    cfg = json.loads(json.dumps(DEFAULTS))
    try:
        with open(_path()) as f:
            saved = json.load(f)
        for k in ("mqtt", "influx"):
            cfg[k].update({x: v for x, v in (saved.get(k) or {}).items() if x in cfg[k]})
        cfg["base_url"] = saved.get("base_url") or ""
    except (OSError, ValueError):
        pass
    return cfg


def save(cfg: dict):
    tmp = _path() + ".tmp"
    with open(tmp, "w") as f:
        json.dump(cfg, f, indent=1)
    os.chmod(tmp, 0o600)
    os.replace(tmp, _path())


def public(cfg: dict) -> dict:
    """The settings for the browser: secrets replaced by whether they are set."""
    out = json.loads(json.dumps(cfg))
    for k, keys in SECRETS.items():
        for x in keys:
            out[k][f"{x}_set"] = bool(out[k].pop(x))
    return out


def apply(cfg: dict, body: dict) -> dict:
    """Changes from the browser, checked. A secret left out (or null) stays."""
    cfg = json.loads(json.dumps(cfg))
    for k in ("mqtt", "influx"):
        for x, v in (body.get(k) or {}).items():
            if x not in cfg[k] or v is None:
                continue
            d = DEFAULTS[k][x]
            if isinstance(d, bool):
                v = bool(v)
            elif isinstance(d, int):
                try:
                    v = int(v)
                except (TypeError, ValueError):
                    raise ValueError(f"{k} {x}: a number") from None
            else:
                v = str(v).strip()
            cfg[k][x] = v
    m, ix = cfg["mqtt"], cfg["influx"]
    if not 1 <= m["port"] <= 65535:
        raise ValueError("MQTT port: 1 to 65535")
    for x in ("prefix", "discovery_prefix"):
        if not NAME_RE.match(m[x]):
            raise ValueError(f"MQTT {x.replace('_', ' ')}: letters, digits, _ and - only")
    if m["on"] and not m["host"]:
        raise ValueError("MQTT: enter the broker's address")
    if ix["url"] and not re.match(r"^https?://[^/\s]+", ix["url"]):
        raise ValueError("InfluxDB URL: http://host:8086 or https://...")
    if ix["version"] not in (1, 2):
        raise ValueError("InfluxDB version: 1 or 2")
    if ix["on"]:
        if not ix["url"]:
            raise ValueError("InfluxDB: enter the URL")
        if ix["version"] == 1 and not ix["database"]:
            raise ValueError("InfluxDB 1.x: enter the database")
        if ix["version"] == 2 and not ix["bucket"]:
            raise ValueError("InfluxDB: enter the bucket")
    return cfg


# ------------------------------------------------------------------ values
def _get(app, path: str):
    """GET on the dashboard's own API (internal read, see auth.INTERNAL)."""
    r = app.test_client(use_cookies=False).get(path, environ_base={auth.INTERNAL: True},
                                                headers={"Accept": "application/json"})
    try:
        if r.status_code >= 400:
            raise SendError(f"dashboard {path}: HTTP {r.status_code}")
        return r.get_json()
    finally:
        r.close()


def _num(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _r(v, n=2):
    v = _num(v)
    return None if v is None else round(v, n)


def collect(app, now: float | None = None, batches: bool | None = None) -> dict:
    """All current values: fermenter, trackers, running batches (cached for
    BATCH_EVERY; batches=True refreshes, False takes the cache)."""
    now = now or time.time()
    ferm, trackers = devices_now(app, now)
    with _lock:
        due = batches is True or _cache["batches"] is None or (batches is None and now - _cache["ts"] >= BATCH_EVERY)
        fresh = False
        if due:
            items = _get(app, "/api/batches") or []
            _cache["batches"] = running(app, now, items)
            _cache["other"] = [b["id"] for b in items if b["status"] != "running"]
            _cache["ts"], fresh = now, True
        bl, other = _cache["batches"], _cache["other"]
    return {"ts": now, "fermenter": ferm, "trackers": trackers, "batches": bl, "other_batches": other,
            "batches_fresh": fresh}


def devices_now(app, now: float) -> tuple[dict, dict]:
    """The fermenter's and the trackers' values now."""
    st = _get(app, "/api/status")
    tel, seen = st.get("telemetry") or {}, st.get("seen")
    prof, sp = st.get("profile") or {}, st.get("setpoints") or {}
    ferm = {"online": bool(seen and now - seen < FERM_OFFLINE), "seen": seen,
            "core": _r(tel.get("core")), "chamber": _r(tel.get("chamber")), "rh": _r(tel.get("rh"), 1),
            "heater": bool(tel["heater"]) if tel.get("heater") is not None else None,
            "fan1": _r(tel.get("fan1"), 1), "fan2": _r(tel.get("fan2"), 1), "status": tel.get("fan") or None,
            "target": _r(sp.get("target"), 1), "step": prof.get("step") or None,
            "profile_running": bool(prof.get("running")),
            "core_fault": bool(tel.get("core_fault")), "chamber_alarm": bool(tel.get("chamber_alarm"))}
    trackers = {}
    for dev, e in sorted((_get(app, "/api/track/latest") or {}).items()):
        last = e.get("seen") or e.get("ts")
        grace = max(300.0, 2.5 * (_num(e.get("interval_s")) or 60) + 60)
        cfg_ = e.get("config") or {}
        trackers[dev] = {"online": bool(last and now - last < grace), "seen": last,
                         "temp": _r(e.get("temp")), "batt": _r(e.get("batt")), "rh": _r(e.get("rh"), 1), "ts": e.get("ts"),
                         "alarm_min": _num(cfg_.get("alarm_min")), "alarm_max": _num(cfg_.get("alarm_max"))}
    return ferm, trackers


def running(app, now: float, items: list | None = None) -> list[dict]:
    """The running batches' values now (uncached: the Home page reads them so)."""
    out = []
    for b in items if items is not None else _get(app, "/api/batches") or []:
        if b["status"] == "running" and b.get("started"):
            try:
                out.append(_batch(app, b, now))
            except Exception as e:                       # noqa: BLE001 - one batch must not stop the rest
                print(f"[integrations] batch {b['name']}: {e}", flush=True)
    return out


def _batch(app, b: dict, now: float) -> dict:
    A = _get(app, f"/api/batches/{b['id']}/analysis")
    sched = _get(app, f"/api/batches/{b['id']}/schedule")
    start = A["settings"]["start_ts"]
    m = A.get("moromi") or {}
    rows = [x for x in A["rows"] if not x.get("excluded")]
    last = rows[-1] if rows else {}
    f = A.get("forecast") or {}
    dc, ab, fe = f.get("decay") or {}, f.get("ab") or {}, f.get("end") or {}
    end = (fe.get("day") or {}).get("value")             # target reached / fermentation done (plan)
    soon = now - DAY / 2                                  # as the MCP tools: today's tasks still count as next
    open_ = sorted((t for t in sched["tasks"] if not t.get("done_ts") and t.get("ts") is not None), key=lambda t: t["ts"])
    nxt = next((t for t in open_ if t["ts"] >= soon), None)
    return {"id": b["id"], "name": b["name"],
            "started": b["started"], "day": int((now - b["started"]) // DAY),
            "moromi_day": int((now - m["tome"]["ts"]) // DAY) + 1 if m.get("tome") and now >= m["tome"]["ts"] else None,
            "baume": _r(last.get("baume")), "abv": _r(last.get("abv"), 1), "smv": _r(last.get("smv"), 1),
            "delta_be": _r(last.get("delta_be")), "last_measurement": last.get("ts"),
            "target_date": start + end * DAY if end is not None and start else None,
            "final_baume": _r(dc.get("floor_be")), "abv_at_target": _r((fe.get("abv") or {}).get("value"), 1),
            "next_task": nxt["name"][:250] if nxt else None, "next_task_time": nxt["ts"] if nxt else None,
            "overdue_tasks": sum(1 for t in open_ if t["ts"] < soon),
            "warnings": A.get("warnings") or [],
            # for notifications (notify.py)
            "warning_codes": A.get("warning_codes") or [],
            "tracker": (b.get("settings") or {}).get("tracker") or "",
            "end_criterion": fe.get("criterion"),
            "pressed": (f.get("press") or {}).get("source") == "logged",
            "open_tasks": [{k: t.get(k) for k in ("id", "name", "ts", "temp", "amounts_text", "action")} for t in open_],
            "rows": A["rows"]}


# ------------------------------------------------------------------ MQTT (3.1.1, QoS 0)
class MqttError(Exception):
    pass


CONNACK = {1: "protocol version refused", 2: "client id refused", 3: "broker unavailable",
           4: "wrong user name or password", 5: "not authorised"}


def _vlen(n: int) -> bytes:
    out = bytearray()
    while True:
        b, n = n % 128, n // 128
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)


def _mstr(s) -> bytes:
    b = s if isinstance(s, bytes) else str(s).encode()
    return struct.pack(">H", len(b)) + b


class Mqtt:
    """A minimal MQTT 3.1.1 client: connect (user, password, TLS, last will),
    publish with QoS 0, disconnect. Nothing is subscribed."""

    def __init__(self, host, port=1883, user="", password="", tls=False, client_id="fermenti",
                 will=None, keepalive=120, timeout=10):
        self.host, self.port, self.user, self.password, self.tls = host, int(port), user, password, tls
        self.client_id, self.will, self.keepalive, self.timeout = client_id, will, keepalive, timeout
        self.sock = None

    def connect(self):
        s = socket.create_connection((self.host, self.port), timeout=self.timeout)
        try:
            if self.tls:
                s = ssl.create_default_context().wrap_socket(s, server_hostname=self.host)
            flags, payload = 0x02, _mstr(self.client_id)              # clean session
            if self.will:
                topic, msg, retain = self.will
                flags |= 0x04 | (0x20 if retain else 0)
                payload += _mstr(topic) + _mstr(msg.encode() if isinstance(msg, str) else msg)
            if self.user:
                flags |= 0x80
                payload += _mstr(self.user)
                if self.password:
                    flags |= 0x40
                    payload += _mstr(self.password)
            var = _mstr("MQTT") + bytes([4, flags]) + struct.pack(">H", self.keepalive)
            s.sendall(bytes([0x10]) + _vlen(len(var) + len(payload)) + var + payload)
            ack = b""
            while len(ack) < 4:
                chunk = s.recv(4 - len(ack))
                if not chunk:
                    raise MqttError("the broker closed the connection")
                ack += chunk
            if ack[0] != 0x20:
                raise MqttError("no MQTT broker answered")
            if ack[3]:
                raise MqttError("broker: " + CONNACK.get(ack[3], f"refused ({ack[3]})"))
        except BaseException:
            s.close()
            raise
        self.sock = s

    def publish(self, topic: str, payload, retain=False):
        body = payload if isinstance(payload, bytes) else str(payload).encode()
        var = _mstr(topic)
        self.sock.sendall(bytes([0x30 | (1 if retain else 0)]) + _vlen(len(var) + len(body)) + var + body)

    def close(self, clean=True):
        if self.sock:
            try:
                if clean:
                    self.sock.sendall(b"\xe0\x00")
            except OSError:
                pass
            try:
                self.sock.close()
            except OSError:
                pass
        self.sock = None


def _iso(ts):
    return None if ts is None else datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).isoformat(timespec="seconds")


TEMP = {"device_class": "temperature", "unit_of_measurement": "°C", "state_class": "measurement"}
STAMP = {"device_class": "timestamp"}
FERMENTER = [
    ("sensor", "core", "Core temperature", TEMP),
    ("sensor", "chamber", "Chamber temperature", TEMP),
    ("sensor", "rh", "Humidity", {"device_class": "humidity", "unit_of_measurement": "%", "state_class": "measurement"}),
    ("binary_sensor", "heater", "Heater", {"device_class": "heat"}),
    ("sensor", "fan1", "Fan 1", {"unit_of_measurement": "%", "state_class": "measurement", "icon": "mdi:fan"}),
    ("sensor", "fan2", "Fan 2", {"unit_of_measurement": "%", "state_class": "measurement", "icon": "mdi:fan"}),
    ("sensor", "status", "Status", {"icon": "mdi:information-outline"}),
    ("sensor", "target", "Target temperature", {"device_class": "temperature", "unit_of_measurement": "°C"}),
    ("sensor", "step", "Profile step", {"icon": "mdi:stairs"}),
    ("binary_sensor", "core_fault", "Core sensor fault", {"device_class": "problem"}),
    ("binary_sensor", "chamber_alarm", "Chamber alarm", {"device_class": "problem"}),
    ("sensor", "seen", "Last contact", {**STAMP, "entity_category": "diagnostic", "_always": True}),
]
TRACKER = [
    ("sensor", "temp", "Temperature", TEMP),
    ("sensor", "batt", "Battery", {"device_class": "voltage", "unit_of_measurement": "V", "state_class": "measurement",
                                   "entity_category": "diagnostic"}),
    ("sensor", "seen", "Last contact", {**STAMP, "entity_category": "diagnostic", "_always": True}),
]
BATCH = [
    ("sensor", "baume", "Baumé", {"unit_of_measurement": "°Bé", "state_class": "measurement", "icon": "mdi:water-opacity"}),
    ("sensor", "abv", "ABV", {"unit_of_measurement": "%", "state_class": "measurement", "icon": "mdi:glass-wine"}),
    ("sensor", "smv", "SMV", {"state_class": "measurement", "icon": "mdi:scale-balance"}),
    ("sensor", "delta_be", "ΔBé per day", {"unit_of_measurement": "°Bé/d", "state_class": "measurement",
                                           "icon": "mdi:trending-down"}),
    ("sensor", "day", "Day", {"unit_of_measurement": "d", "icon": "mdi:calendar-today"}),
    ("sensor", "moromi_day", "Moromi day", {"unit_of_measurement": "d", "icon": "mdi:calendar-today"}),
    ("sensor", "last_measurement", "Last measurement", STAMP),
    ("sensor", "target_date", "Target reached", STAMP),
    ("sensor", "final_baume", "Final Baumé", {"unit_of_measurement": "°Bé", "icon": "mdi:water-opacity"}),
    ("sensor", "next_task", "Next task", {"icon": "mdi:clipboard-text-clock"}),
    ("sensor", "next_task_time", "Next task time", STAMP),
    ("sensor", "overdue_tasks", "Overdue tasks", {"icon": "mdi:clipboard-alert", "state_class": "measurement"}),
    ("binary_sensor", "warning", "Warning", {"device_class": "problem"}),
]


def _node(prefix, kind, key=None):
    return re.sub(r"[^A-Za-z0-9_-]", "_", f"{prefix}_{kind}" + (f"_{key}" if key is not None else ""))


def _devices(snap: dict, prefix: str) -> list[dict]:
    """[{node, topic, name, model, entities, state, own}] for the snapshot."""
    f = snap["fermenter"]
    out = [{"node": _node(prefix, "fermenter"), "topic": f"{prefix}/fermenter/state", "name": "Fermenter",
            "model": "Koji fermenter", "entities": FERMENTER, "own": True,
            "state": {**{k: f[k] for k in ("online", "core", "chamber", "rh", "heater", "fan1", "fan2", "status",
                                           "target", "step", "core_fault", "chamber_alarm")}, "seen": _iso(f["seen"])}}]
    for dev, t in snap["trackers"].items():
        out.append({"node": _node(prefix, "tracker", dev), "topic": f"{prefix}/tracker/{dev}/state",
                    "name": f"Tracker {dev}", "model": "Temperature tracker", "entities": TRACKER, "own": True,
                    "state": {"online": t["online"], "temp": t["temp"], "batt": t["batt"], "seen": _iso(t["seen"])}})
    for b in snap["batches"]:
        st = {k: b[k] for k in ("name", "day", "moromi_day", "baume", "abv", "smv", "delta_be", "final_baume",
                                "next_task", "overdue_tasks", "warnings")}
        st.update({k: _iso(b[k]) for k in ("last_measurement", "target_date", "next_task_time")})
        out.append({"node": _node(prefix, "batch", b["id"]), "topic": f"{prefix}/batch/{b['id']}/state",
                    "name": f"Sake {b['name']}", "model": "Sake batch", "entities": BATCH, "own": False,
                    "state": st, "batch": b["id"]})
    return out


def discovery(dev: dict, m: dict, base_url: str = "") -> list[tuple[str, dict]]:
    """Home Assistant MQTT discovery configs [(topic, payload)] of a device."""
    P, DP = m["prefix"], m["discovery_prefix"]
    device = {"identifiers": [dev["node"]], "name": dev["name"], "manufacturer": "FermentiMcFermentiFace",
              "model": dev["model"]}
    if base_url.startswith(("http://", "https://")):
        device["configuration_url"] = base_url
    out = []
    for comp, key, name, extra in dev["entities"]:
        extra = dict(extra)
        always = extra.pop("_always", False)
        avail = [{"topic": f"{P}/status"}]
        if dev["own"] and not always:                 # the device's own reachability
            avail.append({"topic": dev["topic"], "value_template": "{{ 'online' if value_json.online else 'offline' }}"})
        c = {"name": name, "unique_id": f"{dev['node']}_{key}", "state_topic": dev["topic"],
             "availability": avail, "availability_mode": "all", "device": device,
             "origin": {"name": "FermentiMcFermentiFace", "url": REPO}, **extra}
        if key == "warning":
            c["value_template"] = "{{ 'ON' if value_json.warnings else 'OFF' }}"
            c["json_attributes_topic"] = dev["topic"]
            c["json_attributes_template"] = "{{ {'warnings': value_json.warnings} | tojson }}"
        elif comp == "binary_sensor":
            c["value_template"] = "{{ 'ON' if value_json.%s else 'OFF' }}" % key
        else:
            c["value_template"] = "{{ value_json.%s }}" % key
        out.append((f"{DP}/{comp}/{dev['node']}/{key}/config", c))
    return out


def _clear_batch(cl, m, bid):
    """Remove a batch from Home Assistant: empty retained configs and state."""
    node = _node(m["prefix"], "batch", bid)
    for comp, key, _n, _e in BATCH:
        cl.publish(f"{m['discovery_prefix']}/{comp}/{node}/{key}/config", b"", retain=True)
    cl.publish(f"{m['prefix']}/batch/{bid}/state", b"", retain=True)


def _mqtt_close():
    cl = _mq["client"]
    if cl:
        cl.close()
    _mq.update(client=None, key=None)


def send_mqtt(snap: dict, cfg: dict, rediscover=False) -> int:
    """Publish the snapshot; (re)connects when needed. -> messages sent.
    A connection that died since the last round (broker restarted) is
    noticed on sending: then once more on a new one."""
    reused = _mq["client"] is not None
    try:
        return _send_mqtt(snap, cfg, rediscover)
    except SendError:
        if not reused:
            raise
        return _send_mqtt(snap, cfg, rediscover)


def _send_mqtt(snap: dict, cfg: dict, rediscover=False) -> int:
    m, now = cfg["mqtt"], snap["ts"]
    P = m["prefix"]
    key = (m["host"], m["port"], m["tls"], m["user"], m["password"], P, m["discovery_prefix"])
    if _mq["client"] and _mq["key"] != key:
        _mqtt_close()
    n = 0
    try:
        if not _mq["client"]:
            cl = Mqtt(m["host"], m["port"], m["user"], m["password"], m["tls"], client_id=f"{P}-dashboard",
                      will=(f"{P}/status", "offline", True))
            cl.connect()
            _mq.update(client=cl, key=key, discovered=0.0, cleared=False)
            cl.publish(f"{P}/status", "online", retain=True)
            n += 1
        cl = _mq["client"]
        devs = _devices(snap, P)
        if m["discovery"] and (rediscover or now - _mq["discovered"] >= REDISCOVER or snap["batches_fresh"]):
            running = {d["batch"] for d in devs if "batch" in d}
            gone = _mq["batches"] - running
            if not _mq["cleared"]:                       # after connecting: batches no longer running
                gone |= set(snap["other_batches"])
                _mq["cleared"] = True
            for bid in sorted(gone):
                _clear_batch(cl, m, bid)
                n += len(BATCH) + 1
            if rediscover or now - _mq["discovered"] >= REDISCOVER or running - _mq["batches"]:
                for d in devs:
                    for topic, c in discovery(d, m, cfg.get("base_url", "")):
                        cl.publish(topic, json.dumps(c, ensure_ascii=False), retain=True)
                        n += 1
                _mq["discovered"] = now
            _mq["batches"] = running
        for d in devs:
            cl.publish(d["topic"], json.dumps(d["state"], ensure_ascii=False), retain=True)
            n += 1
    except (OSError, MqttError) as e:
        _mqtt_close()
        raise SendError(f"MQTT {m['host']}:{m['port']}: {e}") from None
    return n


# ------------------------------------------------------------------ InfluxDB
def _esc_tag(s) -> str:
    return re.sub(r"([,= \\])", r"\\\1", str(s))


def _esc_meas(s) -> str:
    return re.sub(r"([, \\])", r"\\\1", str(s))


def _fval(v):
    """A field value, or None to leave it out. int -> 12i, str -> "..."."""
    if v is None:
        return None
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return f"{v}i"
    if isinstance(v, float):
        return repr(v) if math.isfinite(v) else None
    return '"' + str(v).replace("\\", "\\\\").replace('"', '\\"') + '"'


def line(meas: str, tags: dict, fields: dict, ts: float) -> str | None:
    """One line of InfluxDB line protocol (time in ms), None without fields."""
    fs = [f"{_esc_tag(k)}={x}" for k, v in fields.items() if (x := _fval(v)) is not None]
    if not fs:
        return None
    tg = "".join(f",{_esc_tag(k)}={_esc_tag(v)}" for k, v in sorted(tags.items()) if v not in (None, ""))
    return f"{_esc_meas(meas)}{tg} {','.join(fs)} {int(round(ts * 1000))}"


def _f(v):
    v = _num(v)
    return None if v is None else float(v)


def _i(v):
    v = _num(v)
    return None if v is None else int(round(v))


def ferm_lines(rows) -> list[str]:
    return [x for r in rows if (x := line("fermenter", {}, {
        "core": _f(r.get("core")), "chamber": _f(r.get("chamber")), "rh": _f(r.get("rh")),
        "heater": _i(r.get("heater")), "fan1": _f(r.get("fan1")), "fan2": _f(r.get("fan2")),
        "status": r.get("fan") or None}, r["ts"]))]


def tracker_lines(dev, rows) -> list[str]:
    return [x for r in rows if (x := line("tracker", {"device": dev},
                                          {"temp": _f(r.get("temp")), "batt": _f(r.get("batt")),
                                           "rh": _f(r.get("rh"))}, r["ts"]))]


def moromi_lines(bid, name, rows) -> list[str]:
    out = []
    for r in rows:
        if r.get("excluded"):
            continue
        d = r.get("data") or {}
        temp = r.get("temp_mean") if r.get("temp_mean") is not None else d.get("temp_c")
        x = line("moromi", {"batch": name, "batch_id": bid}, {
            "day": _f(r.get("day")), "moromi_day": _f(r.get("moromi_day")), "brix": _f(d.get("brix")),
            "sg": _f(r.get("sg")), "baume": _f(r.get("baume")), "smv": _f(r.get("smv")), "abv": _f(r.get("abv")),
            "delta_be": _f(r.get("delta_be")), "delta_be_measured": _f(r.get("delta_be_measured")),
            "dilution_be": _f(r.get("dilution_be")), "temp": _f(temp), "acidity": _f(d.get("acidity")),
            "amino": _f(d.get("amino")), "bmd": _f(r.get("bmd"))}, r["ts"])
        if x:
            out.append(x)
    return out


def batch_line(b: dict, now: float) -> str | None:
    return line("batch", {"batch": b["name"], "batch_id": b["id"]}, {
        "day": _i(b["day"]), "moromi_day": _i(b["moromi_day"]), "target_ts": _i(b["target_date"]),
        "final_baume": _f(b["final_baume"]), "abv_at_target": _f(b["abv_at_target"]),
        "overdue_tasks": _i(b["overdue_tasks"]), "warnings": len(b["warnings"])}, now)


def influx_write(ix: dict, lines: list[str]):
    if not lines:
        return
    base = ix["url"].rstrip("/")
    headers = {"Content-Type": "text/plain; charset=utf-8"}
    if int(ix["version"]) == 1:
        url = f"{base}/write?" + urllib.parse.urlencode({"db": ix["database"], "precision": "ms"})
        if ix["user"]:
            headers["Authorization"] = "Basic " + base64.b64encode(f"{ix['user']}:{ix['password']}".encode()).decode()
    else:
        q = {"bucket": ix["bucket"], "precision": "ms"}
        if ix["org"]:
            q["org"] = ix["org"]
        url = f"{base}/api/v2/write?" + urllib.parse.urlencode(q)
        if ix["token"]:
            headers["Authorization"] = "Token " + ix["token"]
    for i in range(0, len(lines), PAGE):
        req = urllib.request.Request(url, data="\n".join(lines[i:i + PAGE]).encode(), headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=20):
                pass
        except urllib.error.HTTPError as e:
            body = e.read(500).decode("utf-8", "replace")
            try:
                body = json.loads(body).get("message") or json.loads(body).get("error") or body
            except (ValueError, AttributeError):
                pass
            raise SendError(f"InfluxDB: HTTP {e.code} {str(body).strip()[:200]}") from None
        except (urllib.error.URLError, OSError) as e:
            raise SendError(f"InfluxDB not reachable: {getattr(e, 'reason', e)}") from None


def _pages(app, path: str, since: float):
    """Rows of a log endpoint from `since` on, PAGE at a time."""
    while True:
        sep = "&" if "?" in path else "?"
        rows = _get(app, f"{path}{sep}since={since!r}&limit={PAGE}") or []
        if rows:
            yield rows
        if len(rows) < PAGE:
            return
        since = rows[-1]["ts"] + 1e-6


def send_influx(app, snap: dict, cfg: dict) -> int:
    """New log rows since the last send (at start: the last 6 h; InfluxDB
    overwrites equal points), plus the batches when refreshed. -> lines."""
    ix, now = cfg["influx"], snap["ts"]
    start = now - 6 * 3600
    lines, advance = [], {}
    series = [("fermenter", "/api/log", ferm_lines)]
    series += [(f"tracker:{d}", f"/api/track/log?device={urllib.parse.quote(d)}", lambda rows, d=d: tracker_lines(d, rows))
               for d in snap["trackers"]]
    for key, path, conv in series:
        since = _cur.get(key, start)
        for i, rows in enumerate(_pages(app, path, since)):
            lines += conv(rows)
            advance[key] = rows[-1]["ts"] + 1e-6
            if i >= 19:                                  # at most 100 000 rows per series and round
                break
    if snap["batches_fresh"] or not _cur.get("batches"):
        for b in snap["batches"]:
            lines += moromi_lines(b["id"], b["name"], b["rows"])
            x = batch_line(b, now)
            if x:
                lines.append(x)
        advance["batches"] = now
    influx_write(ix, lines)
    _cur.update(advance)
    return len(lines)


def influx_history(app, cfg: dict):
    """Everything stored, once (background thread): fermenter log, trackers,
    the measurements of all started batches."""
    h = STATE["influx"]["history"] = {"running": True, "sent": 0, "error": None, "started": time.time(), "done": None}
    ix = cfg["influx"]
    try:
        def put(lines):
            influx_write(ix, lines)
            h["sent"] += len(lines)
        for rows in _pages(app, "/api/log", 0.0):
            put(ferm_lines(rows))
        for d in _get(app, "/api/track/devices") or []:
            for rows in _pages(app, f"/api/track/log?device={urllib.parse.quote(d)}", 0.0):
                put(tracker_lines(d, rows))
        for b in _get(app, "/api/batches") or []:
            if b.get("started"):
                A = _get(app, f"/api/batches/{b['id']}/analysis")
                put(moromi_lines(b["id"], b["name"], A["rows"]))
    except Exception as e:                               # noqa: BLE001 - shown on the page
        h["error"] = str(e)
    finally:
        h["running"], h["done"] = False, time.time()


# ------------------------------------------------------------------ the loop
def _mark(kind, ok, n=0, err=None):
    s = STATE[kind]
    s.update(ok=ok, last=time.time(), error=err)
    if ok:
        s["sent"] += n


def tick(app, now=None, kinds=("mqtt", "influx"), batches=None, rediscover=False):
    """One round: collect and send to every target switched on."""
    cfg = load()
    on = [k for k in kinds if cfg[k]["on"]]
    with _lock:
        if not cfg["mqtt"]["on"]:
            _mqtt_close()
        if not on:
            return
        try:
            snap = collect(app, now, batches)
        except Exception as e:                           # noqa: BLE001
            for k in on:
                _mark(k, False, err=f"reading the values: {e}")
            return
        for k in on:
            try:
                n = send_mqtt(snap, cfg, rediscover) if k == "mqtt" else send_influx(app, snap, cfg)
                _mark(k, True, n)
            except SendError as e:
                _mark(k, False, err=str(e))
            except Exception as e:                       # noqa: BLE001
                _mark(k, False, err=f"{type(e).__name__}: {e}")


def scheduler(app, period: float = TICK):
    """Background thread: a round every `period` s (or at once when woken)."""
    def loop():
        while True:
            try:
                tick(app)
            except Exception as e:                       # noqa: BLE001 - keep the thread alive
                print(f"[integrations] {e}", flush=True)
            _wake.wait(period)
            _wake.clear()
    t = threading.Thread(target=loop, name="integrations", daemon=True)
    t.start()
    return t


# ------------------------------------------------------------------ Prometheus
def _lbl(**kw) -> str:
    esc = lambda v: str(v).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
    return "{" + ",".join(f'{k}="{esc(v)}"' for k, v in kw.items()) + "}" if kw else ""


def metrics(snap: dict) -> str:
    out, seen = [], set()

    def g(name, help_, value, **labels):
        if value is None:
            return
        if isinstance(value, bool):
            value = int(value)
        name = "fermenti_" + name
        if name not in seen:
            seen.add(name)
            out.append(f"# HELP {name} {help_}")
            out.append(f"# TYPE {name} gauge")
        out.append(f"{name}{_lbl(**labels)} {value}")

    f = snap["fermenter"]
    g("fermenter_online", "1 if the ESP32 reported within the last minute", f["online"])
    g("fermenter_last_seen_timestamp_seconds", "Time of the last ESP32 report", f["seen"])
    for k in ("core", "chamber"):
        g("fermenter_temperature_celsius", "Fermenter temperatures", f[k], sensor=k)
    g("fermenter_target_celsius", "Target temperature", f["target"])
    g("fermenter_humidity_percent", "Relative humidity in the chamber", f["rh"])
    g("fermenter_heater_on", "1 while the heater is on", f["heater"])
    for k in ("fan1", "fan2"):
        g("fermenter_fan_percent", "Fan duty", f[k], fan=k[-1])
    g("fermenter_core_fault", "1 when the core sensor fails", f["core_fault"])
    g("fermenter_chamber_alarm", "1 when the chamber is too warm", f["chamber_alarm"])
    g("fermenter_profile_running", "1 while a temperature profile runs", f["profile_running"])
    for dev, t in snap["trackers"].items():
        g("tracker_online", "1 if the tracker reported in time", t["online"], device=dev)
        g("tracker_last_seen_timestamp_seconds", "Time of the tracker's last contact", t["seen"], device=dev)
        g("tracker_temperature_celsius", "Tracker temperature", t["temp"], device=dev)
        g("tracker_battery_volts", "Tracker battery voltage", t["batt"], device=dev)
    for b in snap["batches"]:
        L = {"batch": b["name"], "batch_id": b["id"]}
        g("batch_day", "Days since the Moto (day 0)", b["day"], **L)
        g("batch_moromi_day", "Moromi day (Tomezoe = 1)", b["moromi_day"], **L)
        g("moromi_baume", "Last Baume", b["baume"], **L)
        g("moromi_abv_percent", "Last ABV", b["abv"], **L)
        g("moromi_smv", "Last SMV (nihonshu-do)", b["smv"], **L)
        g("moromi_delta_baume_per_day", "Baume drop per day by fermentation", b["delta_be"], **L)
        g("moromi_last_measurement_timestamp_seconds", "Time of the last measurement", b["last_measurement"], **L)
        g("batch_target_timestamp_seconds", "Forecast: target Baume reached", b["target_date"], **L)
        g("batch_final_baume", "Forecast: where Baume levels out", b["final_baume"], **L)
        g("batch_tasks_overdue", "Open tasks older than half a day", b["overdue_tasks"], **L)
        g("batch_warnings", "Number of warnings", len(b["warnings"]), **L)
        g("batch_next_task_timestamp_seconds", "Time of the next open task", b["next_task_time"], **L)
    return "\n".join(out) + "\n"


# ------------------------------------------------------------------ Grafana
DS = {"type": "yesoreyeram-infinity-datasource", "uid": "${DS_INFINITY}"}
FROM_TO = "since=${__from:date:seconds}&until=${__to:date:seconds}"


def _target(url, cols, root=""):
    return {"refId": "A", "datasource": DS, "type": "json", "source": "url", "parser": "backend",
            "format": "timeseries", "url": url, "url_options": {"method": "GET", "data": ""},
            "root_selector": root,
            "columns": [{"selector": "ts", "text": "Time", "type": "timestamp_epoch_s"}]
            + [{"selector": k, "text": t, "type": "number"} for k, t in cols]}


def _panel(pid, title, y, target, unit=None, bars=False, w=24, x=0, extra=None):
    d = {"custom": {"drawStyle": "bars" if bars else "line", "lineWidth": 2, "spanNulls": True,
                    "showPoints": "auto", "fillOpacity": 60 if bars else 0}}
    if unit:
        d["unit"] = unit
    p = {"id": pid, "type": "timeseries", "title": title, "datasource": DS, "targets": [target],
         "gridPos": {"h": 8, "w": w, "x": x, "y": y}, "fieldConfig": {"defaults": d, "overrides": extra or []},
         "options": {"legend": {"displayMode": "list", "placement": "bottom"}, "tooltip": {"mode": "multi"}}}
    return p


def grafana(base_url: str, batches: list[dict], devices: list[str]) -> dict:
    """A Grafana dashboard reading this dashboard with the Infinity plugin.
    Variables: the dashboard address, the batch, the tracker."""
    run = [b for b in batches if b["status"] == "running"] or batches
    opts = [{"text": b["name"], "value": str(b["id"]), "selected": i == 0}
            for i, b in enumerate(run + [b for b in batches if b not in run])]
    dev_opts = [{"text": d, "value": d, "selected": i == 0} for i, d in enumerate(devices)]
    right = lambda name, unit: {"matcher": {"id": "byName", "options": name},
                                "properties": [{"id": "custom.axisPlacement", "value": "right"}, {"id": "unit", "value": unit}]}
    U = "${url}"
    panels = [
        _panel(1, "Fermenter: temperatures", 0,
               _target(f"{U}/api/log?{FROM_TO}&points=800", [("core", "Core"), ("chamber", "Chamber")]), "celsius"),
        _panel(2, "Fermenter: humidity and heater", 8,
               _target(f"{U}/api/log?{FROM_TO}&points=800", [("rh", "Humidity"), ("heater", "Heater on")]), "percent",
               extra=[right("Heater on", "percentunit")]),
        _panel(3, "Tracker ${device}", 16,
               _target(f"{U}/api/track/log?device=${{device}}&{FROM_TO}&points=800", [("temp", "Temperature")]), "celsius"),
        _panel(4, "Moromi: Baumé and ABV", 24,
               _target(f"{U}/api/batches/${{batch}}/analysis", [("baume", "Baumé"), ("abv", "ABV")], "rows"),
               extra=[right("ABV", "percent")]),
        _panel(5, "Moromi: ΔBé per day (fermentation)", 32,
               _target(f"{U}/api/batches/${{batch}}/analysis", [("delta_be", "ΔBé / day")], "rows"), bars=True),
    ]
    q = lambda t: str(t).replace(",", "\\,")                # a comma in a name is escaped in Grafana
    var = lambda name, label, options: {
        "name": name, "label": label, "type": "custom", "options": options,
        "current": next((o for o in options if o.get("selected")), options[0] if options else {}),
        "query": ",".join(f"{q(o['text'])} : {o['value']}" if o["text"] != o["value"] else q(o["value"]) for o in options)}
    url_var = {"name": "url", "label": "Dashboard address", "type": "textbox", "query": base_url,
               "current": {"text": base_url, "value": base_url},
               "options": [{"text": base_url, "value": base_url, "selected": True}]}
    return {
        "__inputs": [{"name": "DS_INFINITY", "label": "Infinity", "description": "Infinity data source with this "
                      "dashboard's address under allowed hosts (and a read token as Bearer token when it is protected)",
                      "type": "datasource", "pluginId": "yesoreyeram-infinity-datasource", "pluginName": "Infinity"}],
        "__requires": [{"type": "datasource", "id": "yesoreyeram-infinity-datasource", "name": "Infinity", "version": "2.0.0"}],
        "title": "FermentiMcFermentiFace", "uid": "fermentimcfermentiface", "editable": True,
        "schemaVersion": 39, "time": {"from": "now-7d", "to": "now"}, "refresh": "1m", "tags": ["sake", "koji"],
        "templating": {"list": [
            url_var, var("batch", "Batch", opts), var("device", "Tracker", dev_opts)]},
        "panels": panels,
    }


# ------------------------------------------------------------------ endpoints
def _err(msg, code=400):
    return jsonify({"error": msg}), code


def _out():
    cfg = load()
    return jsonify({"settings": public(cfg), "state": STATE})


@bp.route("/api/integrations", methods=["GET", "PUT"])
def settings():
    if request.method == "GET":
        return _out()
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return _err("JSON object expected")
    try:
        with _lock:
            cfg = apply(load(), body)
            cfg["base_url"] = request.host_url.rstrip("/")
            save(cfg)
            if not cfg["mqtt"]["on"]:
                _mqtt_close()
                STATE["mqtt"].update(ok=None, error=None)
            if not cfg["influx"]["on"]:
                STATE["influx"].update(ok=None, error=None)
    except ValueError as e:
        return _err(str(e))
    _wake.set()
    return _out()


@bp.route("/api/integrations/<kind>/send", methods=["POST"])
def send_now(kind):
    if kind not in ("mqtt", "influx"):
        return _err("mqtt or influx", 404)
    if not load()[kind]["on"]:
        return _err("switch it on and save first", 409)
    tick(current_app._get_current_object(), kinds=(kind,), batches=True, rediscover=True)
    return _out()


@bp.route("/api/integrations/influx/history", methods=["POST"])
def history():
    cfg = load()
    if not cfg["influx"]["on"]:
        return _err("switch InfluxDB on and save first", 409)
    h = STATE["influx"]["history"]
    if h and h.get("running"):
        return _err("already running", 409)
    threading.Thread(target=influx_history, args=(current_app._get_current_object(), cfg),
                     name="influx-history", daemon=True).start()
    time.sleep(0.2)
    return _out()


@bp.route("/metrics")
def prometheus():
    """Prometheus text format: fermenter, trackers, running batches."""
    snap = collect(current_app._get_current_object())
    return Response(metrics(snap), mimetype="text/plain; version=0.0.4; charset=utf-8")


@bp.route("/api/integrations/grafana.json")
def grafana_json():
    app = current_app._get_current_object()
    base = request.host_url.rstrip("/")
    d = grafana(base, _get(app, "/api/batches") or [], _get(app, "/api/track/devices") or [])
    return Response(json.dumps(d, indent=1, ensure_ascii=False), mimetype="application/json",
                    headers={"Content-Disposition": "attachment; filename=fermentimcfermentiface_grafana.json"})
