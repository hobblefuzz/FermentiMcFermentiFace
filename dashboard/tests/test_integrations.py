"""Tests for integrations.py: settings, MQTT (against a stand-in broker in
this file), Home Assistant discovery, InfluxDB line protocol (against a
stand-in HTTP server), Prometheus, the Grafana dashboard, the calendar of all
batches. Not a test against real Home Assistant / InfluxDB / Grafana."""

import base64
import http.server
import json
import os
import socket
import stat
import struct
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

try:
    import flask
except ImportError:                 # these tests need Flask
    flask = None

NOW = time.time()
LOG = [{"ts": NOW - 600 + 10 * i, "core": 34.0 + i / 100, "chamber": 31.0, "rh": 88.0, "heater": i % 2,
        "fan1": 40, "fan2": 0, "fan": "rh"} for i in range(50)]
TRACK = [{"ts": NOW - 3600 + 60 * i, "temp": 11.5, "batt": 4.0} for i in range(30)]


def _window(rows):
    a = flask.request.args
    since, until = float(a.get("since", 0)), float(a.get("until", "inf"))
    out = [r for r in rows if since <= r["ts"] <= until]
    return out[:int(a["limit"])] if a.get("limit") else out


def make_app(data_dir):
    import auth
    import backup
    import brewing
    import integrations
    import openapi
    brewing.init(data_dir)
    backup.init(data_dir, schema=lambda: brewing.SCHEMA_VERSION)
    app = flask.Flask("dash", template_folder=os.path.join(HERE, "..", "templates"))
    auth.init(app, data_dir)
    app.register_blueprint(brewing.bp)
    app.register_blueprint(backup.bp)
    app.register_blueprint(openapi.bp)
    integrations.init(app, data_dir)
    app.add_url_rule("/api/status", "status", lambda: flask.jsonify(
        {"telemetry": {"core": 34.2, "chamber": 31.0, "rh": 88, "heater": True, "fan1": 40, "fan2": 0,
                       "fan": "rh", "core_fault": False, "chamber_alarm": False},
         "seen": time.time() - 3, "profile": {"running": True, "step": "Hold"}, "setpoints": {"target": 35}}))
    app.add_url_rule("/api/log", "log", lambda: flask.jsonify(_window(LOG)))
    app.add_url_rule("/api/track/latest", "track_latest", lambda: flask.jsonify(
        {"moromi": {"ts": time.time() - 30, "temp": 11.8, "seen": time.time() - 30, "batt": 4.01, "interval_s": 60}}))
    app.add_url_rule("/api/track/log", "track_log", lambda: flask.jsonify(_window(TRACK)))
    app.add_url_rule("/api/track/devices", "track_devices", lambda: flask.jsonify(["moromi"]))
    return app


class Broker:
    """A stand-in MQTT broker: answers CONNECT, records CONNECTs and PUBLISHes."""

    def __init__(self, rc=0):
        self.rc, self.connects, self.msgs, self.conns = rc, [], [], []
        self.srv = socket.socket()
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(5)
        self.port = self.srv.getsockname()[1]
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            try:
                conn, _ = self.srv.accept()
            except OSError:
                return
            self.conns.append(conn)
            threading.Thread(target=self._serve, args=(conn,), daemon=True).start()

    @staticmethod
    def _read(conn, n):
        b = b""
        while len(b) < n:
            c = conn.recv(n - len(b))
            if not c:
                raise OSError("closed")
            b += c
        return b

    def _serve(self, conn):
        conn.settimeout(5)
        try:
            while True:
                h = conn.recv(1)
                if not h:
                    return
                n, mult = 0, 1
                while True:
                    b = self._read(conn, 1)[0]
                    n += (b & 127) * mult
                    mult *= 128
                    if not b & 128:
                        break
                body = self._read(conn, n)
                kind = h[0] >> 4
                if kind == 1:
                    self.connects.append(self._connect(body))
                    conn.sendall(bytes([0x20, 2, 0, self.rc]))
                    if self.rc:
                        return
                elif kind == 3:
                    tl = struct.unpack(">H", body[:2])[0]
                    self.msgs.append((body[2:2 + tl].decode(), body[2 + tl:], h[0] & 1))
                elif kind == 14:
                    return
        except OSError:
            return
        finally:
            conn.close()

    @staticmethod
    def _connect(body):
        pos = 0

        def s():
            nonlocal pos
            n = struct.unpack(">H", body[pos:pos + 2])[0]
            v = body[pos + 2:pos + 2 + n]
            pos += 2 + n
            return v
        proto = s().decode()
        level, flags = body[pos], body[pos + 1]
        keep = struct.unpack(">H", body[pos + 2:pos + 4])[0]
        pos += 4
        out = {"proto": proto, "level": level, "flags": flags, "keepalive": keep, "client": s().decode()}
        if flags & 0x04:
            out["will"] = (s().decode(), s().decode(), bool(flags & 0x20))
        if flags & 0x80:
            out["user"] = s().decode()
        if flags & 0x40:
            out["password"] = s().decode()
        return out

    def wait(self, pred, timeout=3.0):
        end = time.time() + timeout
        while time.time() < end:
            if pred():
                return True
            time.sleep(0.02)
        return False

    def topics(self):
        return {t: p for t, p, _r in self.msgs}

    def drop(self):
        """Close the open connections (a broker restart)."""
        for c in self.conns:
            try:
                c.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            c.close()
        self.conns.clear()

    def close(self):
        try:                    # Linux: close() alone does not end the accept() of the other thread,
            self.srv.shutdown(socket.SHUT_RDWR)      # the port would still take connections
        except OSError:         # macOS: a listening socket is not connected
            pass
        self.srv.close()
        self.drop()


class Influx:
    """A stand-in InfluxDB: records the write requests, answers `code`."""

    def __init__(self, code=204, body=b""):
        reqs = self.reqs = []
        me = self
        me.code, me.body = code, body

        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                reqs.append({"path": self.path, "headers": dict(self.headers), "body": self.rfile.read(n).decode()})
                self.send_response(me.code)
                self.send_header("Content-Length", str(len(me.body)))
                self.end_headers()
                self.wfile.write(me.body)

            def log_message(self, *a):
                pass
        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def lines(self):
        return [x for r in self.reqs for x in r["body"].split("\n") if x]

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


@unittest.skipIf(flask is None, "Flask not installed")
class Base(unittest.TestCase):
    def setUp(self):
        import integrations as I
        self.I = I
        I.STATE["mqtt"].update(ok=None, last=None, error=None, sent=0)
        I.STATE["influx"].update(ok=None, last=None, error=None, sent=0, history=None)
        I._cache.update(batches=None, other=[], ts=0.0)
        I._mq.update(client=None, key=None, discovered=0.0, batches=set(), cleared=False)
        I._cur.clear()
        self.tmp = tempfile.TemporaryDirectory()
        self.app = make_app(self.tmp.name)
        self.c = self.app.test_client()
        tid = self.c.get("/api/templates").get_json()[0]["id"]
        self.bid = self.c.post("/api/batches", json={"name": "Junmai 1", "template_id": tid}).get_json()["id"]
        self.c.post(f"/api/batches/{self.bid}/start", json={"ts": NOW - 12 * 86400})
        for d, sg in ((3, 1.030), (1, 1.020)):
            self.c.post(f"/api/batches/{self.bid}/events", json={
                "kind": "measurement", "ts": NOW - d * 86400, "data": {"brix": 18.0, "sg": sg}})
        self.done = self.c.post("/api/batches", json={"name": "Old one", "template_id": tid}).get_json()["id"]

    def tearDown(self):
        self.I._mqtt_close()
        self.tmp.cleanup()

    def put(self, body, status=200):
        r = self.c.put("/api/integrations", json=body)
        self.assertEqual(r.status_code, status, r.get_json())
        return r.get_json()


class Settings(Base):
    def test_defaults_secrets_and_checks(self):
        d = self.c.get("/api/integrations").get_json()
        self.assertFalse(d["settings"]["mqtt"]["on"])
        self.assertEqual(d["settings"]["mqtt"]["prefix"], "fermenti")
        self.assertNotIn("password", d["settings"]["mqtt"])
        d = self.put({"mqtt": {"host": "broker", "user": "ha", "password": "pw1"},
                      "influx": {"url": "http://x:8086", "token": "tok"}})
        self.assertTrue(d["settings"]["mqtt"]["password_set"])
        self.assertTrue(d["settings"]["influx"]["token_set"])
        self.assertNotIn("pw1", json.dumps(d))
        self.put({"mqtt": {"host": "broker2"}})                       # secret left out: stays
        self.assertEqual(self.I.load()["mqtt"]["password"], "pw1")
        self.assertEqual(self.I.load()["base_url"], "http://localhost")
        path = os.path.join(self.tmp.name, "integrations.json")
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        self.put({"mqtt": {"prefix": "a/b"}}, 400)
        self.put({"mqtt": {"port": 0}}, 400)
        self.put({"mqtt": {"on": True, "host": ""}}, 400)
        self.put({"influx": {"on": True, "bucket": ""}}, 400)
        self.put({"influx": {"url": "x:8086"}}, 400)
        self.assertEqual(self.c.post("/api/integrations/mqtt/send").status_code, 409)   # not switched on
        import backup
        self.assertIn("integrations.json", backup.NOT_BACKED_UP)

    def test_collect(self):
        s = self.I.collect(self.app)
        f = s["fermenter"]
        self.assertTrue(f["online"])
        self.assertEqual((f["core"], f["heater"], f["target"], f["step"]), (34.2, True, 35.0, "Hold"))
        self.assertTrue(s["trackers"]["moromi"]["online"])
        self.assertEqual([b["name"] for b in s["batches"]], ["Junmai 1"])
        b = s["batches"][0]
        self.assertEqual(b["day"], 12)
        self.assertIsNotNone(b["baume"])
        self.assertEqual(s["other_batches"], [self.done])

    def test_internal_reads_when_protected(self):
        self.c.put("/api/auth/password", json={"new": "geheim-123"})
        tok = self.c.post("/api/auth/tokens", json={"name": "prom", "scope": "read"}).get_json()["token"]
        self.c.put("/api/auth/settings", json={"protect": True})
        o = self.app.test_client()
        self.assertEqual(o.get("/metrics").status_code, 401)
        self.assertEqual(o.get("/api/status").status_code, 401)
        r = o.get("/metrics", headers={"Authorization": "Bearer " + tok})
        self.assertEqual(r.status_code, 200)
        self.assertIn("fermenti_moromi_baume", r.get_data(as_text=True))
        self.assertEqual(self.I.collect(self.app)["fermenter"]["core"], 34.2)   # the background job
        self.assertEqual(o.post("/api/integrations/mqtt/send", headers={"Authorization": "Bearer " + tok}).status_code, 403)


class MqttTest(Base):
    def setUp(self):
        super().setUp()
        self.b = Broker()

    def tearDown(self):
        super().tearDown()
        self.b.close()

    def test_client(self):
        cl = self.I.Mqtt("127.0.0.1", self.b.port, "ha", "pw", client_id="t", will=("p/status", "offline", True))
        cl.connect()
        cl.publish("p/x", "1", retain=True)
        cl.publish("p/y", "ü" * 200)                          # remaining length over 127
        cl.close()
        self.assertTrue(self.b.wait(lambda: len(self.b.msgs) == 2))
        c = self.b.connects[0]
        self.assertEqual((c["proto"], c["level"], c["client"], c["user"], c["password"]), ("MQTT", 4, "t", "ha", "pw"))
        self.assertEqual(c["will"], ("p/status", "offline", True))
        self.assertEqual(self.b.msgs[0], ("p/x", b"1", 1))
        self.assertEqual(self.b.msgs[1][1].decode(), "ü" * 200)
        bad = Broker(rc=4)
        try:
            with self.assertRaisesRegex(self.I.MqttError, "wrong user name or password"):
                self.I.Mqtt("127.0.0.1", bad.port).connect()
        finally:
            bad.close()

    def test_home_assistant(self):
        self.put({"mqtt": {"on": True, "host": "127.0.0.1", "port": self.b.port, "user": "ha", "password": "pw"}})
        d = self.c.post("/api/integrations/mqtt/send").get_json()
        self.assertTrue(d["state"]["mqtt"]["ok"], d["state"]["mqtt"]["error"])
        t = self.b.topics
        node = f"fermenti_batch_{self.bid}"
        self.assertTrue(self.b.wait(lambda: f"fermenti/batch/{self.bid}/state" in t()))
        m = t()
        self.assertEqual(m["fermenti/status"], b"online")
        cfg = json.loads(m["homeassistant/sensor/fermenti_fermenter/core/config"])
        self.assertEqual(cfg["state_topic"], "fermenti/fermenter/state")
        self.assertEqual(cfg["device_class"], "temperature")
        self.assertEqual(cfg["device"]["configuration_url"], "http://localhost")
        self.assertEqual(len(cfg["availability"]), 2)
        seen = json.loads(m["homeassistant/sensor/fermenti_fermenter/seen/config"])
        self.assertEqual(len(seen["availability"]), 1)           # "last contact" stays visible when offline
        self.assertIn(f"homeassistant/binary_sensor/{node}/warning/config", m)
        self.assertIn("homeassistant/sensor/fermenti_tracker_moromi/batt/config", m)
        st = json.loads(m["fermenti/fermenter/state"])
        self.assertEqual((st["core"], st["heater"], st["online"]), (34.2, True, True))
        self.assertTrue(st["seen"].endswith("+00:00"))
        bs = json.loads(m[f"fermenti/batch/{self.bid}/state"])
        self.assertEqual(bs["name"], "Junmai 1")
        self.assertEqual(bs["day"], 12)
        self.assertTrue(all(r for _t, _p, r in self.b.msgs))     # all retained
        self.assertIn("will", self.b.connects[0])
        # an old batch is cleared once after connecting
        self.assertEqual(m[f"homeassistant/sensor/fermenti_batch_{self.done}/baume/config"], b"")
        # finishing the batch removes it from Home Assistant
        self.c.post(f"/api/batches/{self.bid}/finish", json={})
        n = len(self.b.msgs)
        self.I.tick(self.app, kinds=("mqtt",), batches=True)
        self.assertTrue(self.b.wait(lambda: len(self.b.msgs) > n and
                                    self.b.topics().get(f"homeassistant/sensor/{node}/baume/config") == b""))
        self.assertEqual(len(self.b.connects), 1)                # the connection stays open
        # switched off: offline is left to the last will; the connection closes
        self.put({"mqtt": {"on": False}})
        self.assertIsNone(self.I._mq["client"])

    def test_reconnect(self):
        self.put({"mqtt": {"on": True, "host": "127.0.0.1", "port": self.b.port}})
        self.assertTrue(self.c.post("/api/integrations/mqtt/send").get_json()["state"]["mqtt"]["ok"])
        self.b.drop()
        time.sleep(0.1)
        n = len(self.b.msgs)
        for _ in range(2):                  # the first write on a dead socket may still pass
            self.I.tick(self.app, kinds=("mqtt",))
            self.assertTrue(self.I.STATE["mqtt"]["ok"], self.I.STATE["mqtt"]["error"])
        self.assertTrue(self.b.wait(lambda: len(self.b.connects) == 2 and len(self.b.msgs) > n))

    def test_broker_down(self):
        self.put({"mqtt": {"on": True, "host": "127.0.0.1", "port": self.b.port}})
        self.b.close()
        time.sleep(0.05)
        port = self.b.port
        self.put({"mqtt": {"port": port}})
        d = self.c.post("/api/integrations/mqtt/send").get_json()["state"]["mqtt"]
        self.assertFalse(d["ok"])
        self.assertIn(f"127.0.0.1:{port}", d["error"])


class InfluxTest(Base):
    def setUp(self):
        super().setUp()
        self.ix = Influx()

    def tearDown(self):
        super().tearDown()
        self.ix.close()

    def test_line_protocol(self):
        L = self.I.line("m x", {"a b": "c,d", "empty": ""}, {"s": 'q"x', "i": 3, "f": 1.5, "n": None, "b": True,
                                                            "nan": float("nan")}, 1.2346)
        self.assertEqual(L, 'm\\ x,a\\ b=c\\,d s="q\\"x",i=3i,f=1.5,b=true 1235')
        self.assertIsNone(self.I.line("m", {}, {"n": None}, 1))

    def test_v2_live_and_cursor(self):
        self.put({"influx": {"on": True, "url": self.ix.url, "org": "home", "bucket": "sake", "token": "T0K"}})
        d = self.c.post("/api/integrations/influx/send").get_json()["state"]["influx"]
        self.assertTrue(d["ok"], d["error"])
        r = self.ix.reqs[0]
        q = urllib.parse.parse_qs(urllib.parse.urlparse(r["path"]).query)
        self.assertTrue(r["path"].startswith("/api/v2/write?"))
        self.assertEqual((q["bucket"], q["org"], q["precision"]), (["sake"], ["home"], ["ms"]))
        self.assertEqual(r["headers"]["Authorization"], "Token T0K")
        lines = self.ix.lines()
        ferm = [x for x in lines if x.startswith("fermenter ")]
        self.assertEqual(len(ferm), len(LOG))
        self.assertIn("heater=1i", ferm[1])
        self.assertIn("core=34.01,", ferm[1])
        self.assertIn('status="rh"', ferm[1])
        self.assertEqual(len([x for x in lines if x.startswith("tracker,device=moromi ")]), len(TRACK))
        self.assertEqual(len([x for x in lines if x.startswith(f"moromi,batch=Junmai\\ 1,batch_id={self.bid} ")]), 2)
        self.assertEqual(len([x for x in lines if x.startswith("batch,")]), 1)
        n = len(lines)
        self.I.tick(self.app, kinds=("influx",))              # nothing new: no request
        self.assertEqual(len(self.ix.lines()), n)
        LOG.append({"ts": time.time(), "core": 35.0, "chamber": 31.0, "rh": 88.0, "heater": 1, "fan1": 40, "fan2": 0, "fan": "rh"})
        try:
            self.I.tick(self.app, kinds=("influx",))
            self.assertEqual(self.ix.lines()[n:], self.I.ferm_lines(LOG[-1:]))
        finally:
            LOG.pop()

    def test_v1_and_errors(self):
        self.put({"influx": {"on": True, "url": self.ix.url, "version": 1, "database": "sake",
                             "user": "u", "password": "p"}})
        self.c.post("/api/integrations/influx/send")
        r = self.ix.reqs[0]
        self.assertTrue(r["path"].startswith("/write?db=sake&precision=ms"))
        self.assertEqual(r["headers"]["Authorization"], "Basic " + base64.b64encode(b"u:p").decode())
        self.ix.code, self.ix.body = 401, b'{"code":"unauthorized","message":"unauthorized access"}'
        self.I._cur.clear()
        d = self.c.post("/api/integrations/influx/send").get_json()["state"]["influx"]
        self.assertFalse(d["ok"])
        self.assertEqual(d["error"], "InfluxDB: HTTP 401 unauthorized access")
        self.put({"influx": {"url": "http://127.0.0.1:9"}})
        d = self.c.post("/api/integrations/influx/send").get_json()["state"]["influx"]
        self.assertIn("not reachable", d["error"])

    def test_history(self):
        self.put({"influx": {"on": True, "url": self.ix.url, "bucket": "sake"}})
        self.I.PAGE, page = 20, self.I.PAGE                   # several pages
        try:
            self.I.influx_history(self.app, self.I.load())
        finally:
            self.I.PAGE = page
        h = self.I.STATE["influx"]["history"]
        self.assertIsNone(h["error"])
        self.assertFalse(h["running"])
        self.assertEqual(h["sent"], len(LOG) + len(TRACK) + 2)
        self.assertEqual(len(self.ix.lines()), h["sent"])


class Fetched(Base):
    def test_metrics(self):
        r = self.c.get("/metrics")
        self.assertTrue(r.mimetype.startswith("text/plain"))
        t = r.get_data(as_text=True)
        self.assertIn('fermenti_fermenter_temperature_celsius{sensor="core"} 34.2', t)
        self.assertIn("fermenti_fermenter_heater_on 1", t)
        self.assertIn('fermenti_tracker_temperature_celsius{device="moromi"} 11.8', t)
        self.assertIn(f'fermenti_batch_day{{batch="Junmai 1",batch_id="{self.bid}"}} 12', t)
        self.assertEqual(t.count("# TYPE fermenti_fermenter_temperature_celsius gauge"), 1)
        self.assertEqual(self.I._lbl(a='x"y\\z'), '{a="x\\"y\\\\z"}')

    def test_grafana(self):
        r = self.c.get("/api/integrations/grafana.json")
        self.assertIn("grafana.json", r.headers["Content-Disposition"])
        d = json.loads(r.get_data(as_text=True))
        self.assertEqual(d["__inputs"][0]["pluginId"], "yesoreyeram-infinity-datasource")
        self.assertEqual(len(d["panels"]), 5)
        v = {x["name"]: x for x in d["templating"]["list"]}
        self.assertEqual(v["url"]["query"], "http://localhost")
        self.assertEqual(v["batch"]["current"]["text"], "Junmai 1")
        self.assertEqual(v["device"]["query"], "moromi")
        urls = [p["targets"][0]["url"] for p in d["panels"]]
        self.assertTrue(urls[0].startswith("${url}/api/log?since=${__from:date:seconds}"))
        self.assertIn("/api/batches/${batch}/analysis", urls[3])

    def test_calendar_and_api_description(self):
        r = self.c.get("/api/schedule.ics")
        self.assertEqual(r.mimetype, "text/calendar")
        t = r.get_data(as_text=True)
        self.assertTrue(t.startswith("BEGIN:VCALENDAR"))
        self.assertIn("X-WR-CALNAME:Sake tasks", t)
        self.assertIn("SUMMARY:Junmai 1: ", t)
        self.assertEqual(t.count("BEGIN:VCALENDAR"), 1)
        p = self.c.get("/api/openapi.json").get_json()["paths"]
        self.assertEqual(p["/metrics"]["get"]["tags"], ["Integrations"])
        self.assertEqual(p["/api/integrations"]["put"]["x-token-scope"], "write")
        self.assertEqual(p["/api/schedule.ics"]["get"]["tags"], ["Batches"])
        self.assertTrue(all(op["summary"] for ops in p.values() for op in ops.values()))


if __name__ == "__main__":
    unittest.main()
