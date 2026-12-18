"""Tests for ha_source.py: Home Assistant as a data source, against a stand-in
Home Assistant (REST API) in this file. Not a test against a real one."""

import datetime
import http.server
import json
import os
import sqlite3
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

TOKEN = "test-token"
ISO = lambda t: datetime.datetime.fromtimestamp(t, datetime.timezone.utc).isoformat()


class FakeHA:
    """States by entity id; history as [(ts, state)] per entity."""

    def __init__(self):
        self.states, self.history, self.calls = {}, {}, []
        ha = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, body):
                b = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def do_GET(self):
                ha.calls.append(self.path)
                if self.headers.get("Authorization") != f"Bearer {TOKEN}":
                    return self._send(401, {"message": "Unauthorized"})
                u = urllib.parse.urlparse(self.path)
                if u.path == "/api/":
                    return self._send(200, {"message": "API running."})
                if u.path == "/api/config":
                    return self._send(200, {"version": "2026.12.1", "location_name": "x"})
                if u.path == "/api/states":
                    return self._send(200, [dict(v, entity_id=k) for k, v in ha.states.items()])
                if u.path.startswith("/api/states/"):
                    e = urllib.parse.unquote(u.path[len("/api/states/"):])
                    if e not in ha.states:
                        return self._send(404, {"message": "Entity not found."})
                    return self._send(200, dict(ha.states[e], entity_id=e))
                if u.path.startswith("/api/history/period/"):
                    t0 = datetime.datetime.fromisoformat(urllib.parse.unquote(u.path.rsplit("/", 1)[1])).timestamp()
                    q = urllib.parse.parse_qs(u.query, keep_blank_values=True)
                    t1 = datetime.datetime.fromisoformat(q["end_time"][0]).timestamp()
                    out = []
                    for e in q["filter_entity_id"][0].split(","):
                        pts = ha.history.get(e, [])
                        before = [p for p in pts if p[0] <= t0]
                        lst = ([(t0, before[-1][1])] if before else []) + [p for p in pts if t0 < p[0] <= t1]
                        if lst:
                            out.append([{"entity_id": e, "state": lst[0][1], "last_changed": ISO(lst[0][0])}]
                                       + [{"state": s, "last_changed": ISO(t)} for t, s in lst[1:]])
                    return self._send(200, out)
                return self._send(404, {"message": "not found"})

        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def set(self, e, state, unit="°C", reported=None, cls=None, name=None):
        a = {"unit_of_measurement": unit}
        if cls:
            a["device_class"] = cls
        if name:
            a["friendly_name"] = name
        self.states[e] = {"state": state, "attributes": a, "last_reported": ISO(reported or time.time())}

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


def tables(path):
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE IF NOT EXISTS telemetry (ts REAL, core REAL, chamber REAL, rh REAL, "
              "heater INTEGER, fan1 INTEGER, fan2 INTEGER, fan TEXT)")
    c.execute("CREATE TABLE IF NOT EXISTS tracker (ts REAL, device TEXT, temp REAL, batt REAL, rh REAL)")
    c.commit()
    return c


@unittest.skipIf(flask is None, "needs Flask")
class HASource(unittest.TestCase):
    def setUp(self):
        import ha_source as H
        self.H = H
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "telemetry.db")
        tables(self.db).close()
        self.seen, self.off = {}, {"ha-moromi": 0.5}
        self.app = flask.Flask("t")
        H.init(self.app, self.tmp.name, db=lambda: sqlite3.connect(self.db),
               seen=lambda dev, e: self.seen.__setitem__(dev, e), offset=lambda dev: self.off.get(dev, 0))
        self.c = self.app.test_client()
        self.ha = FakeHA()

    def tearDown(self):
        self.ha.close()
        self.tmp.cleanup()

    def rows(self, sql):
        c = sqlite3.connect(self.db)
        try:
            return c.execute(sql).fetchall()
        finally:
            c.close()

    def setup_ha(self, **koji):
        r = self.c.put("/api/ha", json={"on": True, "url": self.ha.url + "/", "token": TOKEN, "trackers": [
            {"device": "ha-moromi", "temp": "sensor.moromi_t", "rh": "sensor.moromi_rh"}], "koji": koji})
        self.assertEqual(r.status_code, 200, r.get_json())
        return r.get_json()

    def test_value(self):
        v = self.H.value
        self.assertEqual(v({"state": "21.37", "attributes": {"unit_of_measurement": "°C"}}, "temp"), 21.37)
        self.assertEqual(v({"state": "68", "attributes": {"unit_of_measurement": "°F"}}, "temp"), 20.0)
        self.assertEqual(v({"state": "300.15", "attributes": {"unit_of_measurement": "K"}}, "temp"), 27.0)
        self.assertEqual(v({"state": "85.04"}, "rh"), 85.0)
        for bad in ("unavailable", "unknown", "", "nan", None):
            self.assertIsNone(v({"state": bad}, "temp"))
        self.assertIsNone(v({"state": "130"}, "rh"))
        self.assertIsNone(v({"state": "500", "attributes": {"unit_of_measurement": "°C"}}, "temp"))
        self.assertEqual(v({"state": "50"}, "temp", unit="°F"), 10.0)

    def test_settings(self):
        r = self.c.put("/api/ha", json={"on": True})
        self.assertEqual(r.status_code, 400)                             # no URL / token anywhere
        with open(os.path.join(self.tmp.name, "notify.json"), "w") as f:   # those of the push notifications
            json.dump({"ha": {"url": self.ha.url, "token": TOKEN}}, f)
        d = self.c.put("/api/ha", json={"on": True}).get_json()
        self.assertEqual(d["settings"]["fallback"], {"url": self.ha.url, "token_set": True})
        self.assertNotIn("token", d["settings"])
        self.assertEqual(self.H.creds(self.H.load()), (self.ha.url, TOKEN))
        for bad in ({"url": "ftp://x"}, {"trackers": [{"device": "a b", "temp": "sensor.t"}]},
                    {"trackers": [{"device": "a", "temp": "Sensor T"}]}, {"trackers": [{"device": "a"}]},
                    {"trackers": [{"device": "a", "temp": "sensor.t"}] * 2}, {"koji": {"core": "core"}}):
            self.assertEqual(self.c.put("/api/ha", json=bad).status_code, 400, bad)
        d = self.setup_ha(core="sensor.koji_core")
        self.assertTrue(d["settings"]["token_set"])
        self.assertEqual(d["settings"]["url"], self.ha.url)
        with open(os.path.join(self.tmp.name, "ha_source.json")) as f:
            self.assertEqual(json.load(f)["token"], TOKEN)
        self.assertEqual(oct(os.stat(os.path.join(self.tmp.name, "ha_source.json")).st_mode & 0o777), "0o600")
        d = self.c.put("/api/ha", json={"url": self.ha.url}).get_json()      # token left out: stays
        self.assertTrue(d["settings"]["token_set"])
        self.assertEqual(self.H.devices(), {"ha-moromi": {"temp": "sensor.moromi_t", "rh": "sensor.moromi_rh"}})

    def test_tick(self):
        self.setup_ha()
        self.ha.set("sensor.moromi_t", "12.0")
        self.ha.set("sensor.moromi_rh", "unavailable", unit="%")
        t = time.time()
        self.assertEqual(self.H.tick(now=t), 1)
        self.assertEqual(self.rows("SELECT temp, rh FROM tracker WHERE device='ha-moromi'"), [(12.5, None)])  # + offset
        self.assertEqual(self.seen["ha-moromi"]["source"], "ha")
        self.assertEqual(self.seen["ha-moromi"]["raw"], 12.0)
        self.assertEqual(self.H.tick(now=t + 60), 0)                    # unchanged
        self.assertEqual(self.H.tick(now=t + self.H.KEEP + 1), 1)        # at least every 5 min
        self.ha.set("sensor.moromi_rh", "80", unit="%")
        self.assertEqual(self.H.tick(now=t + self.H.KEEP + 61), 1)       # changed
        self.ha.set("sensor.moromi_t", "54.5", unit="°F")
        self.H.tick(now=t + self.H.KEEP + 121)
        self.assertEqual(self.rows("SELECT temp, rh FROM tracker ORDER BY ts")[-1], (13.0, 80.0))
        self.ha.set("sensor.moromi_t", "unknown")
        self.assertEqual(self.H.tick(now=t + 2 * self.H.KEEP + 200), 0)  # no temperature: no row
        self.ha.set("sensor.moromi_t", "12.0", reported=t - self.H.STALE - 10)
        self.assertEqual(self.H.tick(now=t + 3 * self.H.KEEP), 0)       # quiet for 3 h: not logged
        del self.ha.states["sensor.moromi_rh"]
        self.ha.set("sensor.moromi_t", "12.0")
        self.H.tick(now=t + 4 * self.H.KEEP)
        self.assertIn("HTTP 404", self.H.STATE["error"])
        self.assertIsNone(self.rows("SELECT rh FROM tracker ORDER BY ts DESC LIMIT 1")[0][0])
        self.c.put("/api/ha", json={"token": "wrong"})
        self.assertEqual(self.H.tick(now=t + 5 * self.H.KEEP), 0)
        self.assertIn("HTTP 401", self.H.STATE["error"])

    def test_unreachable(self):
        self.setup_ha()
        self.ha.close()
        self.ha = FakeHA()                                               # the old address is gone
        self.assertEqual(self.H.tick(), 0)
        self.assertFalse(self.H.STATE["ok"])
        self.assertTrue(self.H.STATE["error"])

    def test_koji(self):
        self.setup_ha(core="sensor.koji_core", chamber="sensor.koji_air", rh="sensor.koji_rh")
        self.ha.set("sensor.moromi_t", "12")
        self.ha.set("sensor.koji_core", "35.5")
        self.ha.set("sensor.koji_air", "31.0")
        self.ha.set("sensor.koji_rh", "88", unit="%")
        self.assertFalse(self.H.koji_recording())
        self.H.tick(now=time.time())
        self.assertEqual(self.rows("SELECT COUNT(*) FROM telemetry"), [(0,)])     # not recording
        d = self.c.post("/api/ha/koji", json={"record": True}).get_json()
        self.assertTrue(d["settings"]["koji"]["record"])
        self.assertTrue(self.H.koji_recording())
        self.H.tick(now=time.time())
        self.assertEqual(self.rows("SELECT core, chamber, rh, heater FROM telemetry"), [(35.5, 31.0, 88.0, None)])
        self.assertEqual(self.H.STATE["koji"]["core"], 35.5)
        self.c.post("/api/ha/koji", json={"record": False})
        self.assertFalse(self.H.koji_recording())
        self.c.put("/api/ha", json={"koji": {"core": "", "chamber": "", "rh": ""}})
        self.assertEqual(self.c.post("/api/ha/koji", json={"record": True}).status_code, 409)

    def test_test_and_entities(self):
        self.setup_ha()
        self.ha.set("sensor.moromi_t", "68", unit="°F", cls="temperature", name="Moromi")
        self.ha.set("sensor.cellar_humidity", "70", unit="%")
        self.ha.set("sensor.power", "100", unit="W")
        self.ha.set("sensor.moromi_rh", "71", unit="%", cls="humidity")
        d = self.c.post("/api/ha/test", json={}).get_json()
        self.assertEqual((d["message"], d["version"]), ("API running.", "2026.12.1"))
        self.assertEqual([(e["entity"], e["value"]) for e in d["entities"]],
                         [("sensor.moromi_t", 20.0), ("sensor.moromi_rh", 71.0)])
        self.assertEqual(self.c.post("/api/ha/test", json={"token": "nope"}).status_code, 502)
        e = self.c.get("/api/ha/entities").get_json()
        self.assertEqual([(x["id"], x["kind"]) for x in e],
                         [("sensor.cellar_humidity", "rh"), ("sensor.moromi_rh", "rh"), ("sensor.moromi_t", "temp")])

    def test_history(self):
        self.setup_ha(core="sensor.koji_core")
        self.ha.set("sensor.moromi_t", "12")
        self.ha.set("sensor.moromi_rh", "80", unit="%")
        self.ha.set("sensor.koji_core", "30")
        t0 = float(int(time.time() // 60 * 60) - 3 * 86400)              # on a whole minute, in the past
        self.ha.history["sensor.moromi_t"] = [(t0 - 500, "11.0")] + [(t0 + 20 * i, str(11 + i / 100)) for i in range(1, 60)] \
            + [(t0 + 1300, "unavailable"), (t0 + 3000, "12.0")]
        self.ha.history["sensor.moromi_rh"] = [(t0 + 100, "75")]
        self.ha.history["sensor.koji_core"] = [(t0, "33"), (t0 + 7000, "35")]
        sqlite3.connect(self.db).execute("INSERT INTO tracker (ts, device, temp) VALUES (?, 'ha-moromi', 1)",
                                         (t0 + 3600,)).connection.commit()
        r = self.c.post("/api/ha/history", json={"target": "ha-moromi", "since": t0, "until": t0 + 4000}).get_json()
        self.assertIn("rows", r, r)
        rows = self.rows("SELECT ts, temp, rh FROM tracker WHERE temp > 1 ORDER BY ts")
        self.assertEqual(r["rows"], len(rows))
        self.assertGreater(r["skipped"], 0)                              # near the row at t0 + 3600
        self.assertEqual(rows[0], (t0 + 40, 11.52, None))                # the first minute's last value, + offset
        ts = [x[0] for x in rows]
        self.assertTrue(all(b - a >= 59 for a, b in zip(ts, ts[1:])))    # a row a minute at most
        self.assertFalse([x for x in rows if t0 + 1320 <= x[0] < t0 + 2999])   # unavailable: a gap
        self.assertTrue([x for x in rows if x[2] == 75.0])
        self.assertFalse([x for x in rows if abs(x[0] - (t0 + 3600)) < self.H.KEEP])
        r2 = self.c.post("/api/ha/history", json={"target": "ha-moromi", "since": t0, "until": t0 + 4000}).get_json()
        self.assertEqual(r2["rows"], 0)                                  # nothing twice
        k = self.c.post("/api/ha/history", json={"target": "koji", "since": t0, "until": t0 + 7200}).get_json()
        tel = self.rows("SELECT ts, core FROM telemetry ORDER BY ts")
        self.assertEqual(k["rows"], len(tel))
        self.assertEqual((tel[0][1], tel[-1][1]), (33.0, 35.0))
        gaps = [b[0] - a[0] for a, b in zip(tel, tel[1:])]
        self.assertLessEqual(max(gaps), self.H.KEEP + 60)               # steady: a row every 5 min
        for bad in ({"target": "nope", "since": t0}, {"target": "koji", "since": t0, "until": t0 - 1},
                    {"target": "koji", "since": t0 - 40 * 86400, "until": t0}, {"target": "koji", "since": "x"}):
            self.assertEqual(self.c.post("/api/ha/history", json=bad).status_code, 400, bad)

    def test_thin(self):
        rows = self.H.thin({"a": [(0, 1.0), (10, 2.0), (30, 3.0), (200, 3.0)], "b": [(50, 9.0)]}, ("a", "b"), 0, 700)
        self.assertEqual(rows[0], (50, 3.0, 9.0))                        # at the last change in the first minute
        self.assertEqual([r[0] for r in rows], [50, 360, 660])           # then every KEEP while the same


if __name__ == "__main__":
    unittest.main()
