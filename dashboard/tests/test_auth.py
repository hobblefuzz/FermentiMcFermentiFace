"""Tests for auth.py (tokens, password, protection), openapi.py and the MCP
server mcp/fermenter_mcp.py (run as a subprocess against a test dashboard)."""

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
MCP = os.path.join(HERE, "..", "..", "mcp", "fermenter_mcp.py")

try:
    import flask
except ImportError:                 # these tests need Flask
    flask = None


def make_app(data_dir):
    """The dashboard's blueprints plus stand-ins for the routes of server.py
    that the tests need (device endpoints, fermenter, tracker)."""
    import auth
    import backup
    import brewing
    import openapi
    brewing.init(data_dir)
    backup.init(data_dir, schema=lambda: brewing.SCHEMA_VERSION)
    app = flask.Flask("dash", template_folder=os.path.join(HERE, "..", "templates"))
    auth.init(app, data_dir)
    app.register_blueprint(brewing.bp)
    app.register_blueprint(backup.bp)
    app.register_blueprint(openapi.bp)
    app.add_url_rule("/", "index", lambda: "dashboard")
    app.add_url_rule("/api/poll", "poll", lambda: flask.jsonify({"ok": True}), methods=["POST"])
    app.add_url_rule("/api/track", "track", lambda: flask.jsonify({"ok": True}), methods=["POST"])
    app.add_url_rule("/api/status", "status", lambda: flask.jsonify(
        {"telemetry": {"ts": time.time(), "core": 34.2, "chamber": 31.0, "rh": 88}, "profile": {"running": False},
         "setpoints": {"core": 35}}))
    app.add_url_rule("/api/track/latest", "track_latest", lambda: flask.jsonify(
        {"moromi": {"ts": time.time(), "temp": 11.8, "seen": time.time(), "batt": 4.01}}))
    app.add_url_rule("/api/track/log", "track_log", lambda: flask.jsonify(
        [{"ts": time.time() - 3600 * h, "temp": 11 + h / 10, "batt": 4.0} for h in range(10, 0, -1)]))
    return app


@unittest.skipIf(flask is None, "Flask not installed")
class Base(unittest.TestCase):
    def setUp(self):
        import auth
        self.auth = auth
        self.tmp = tempfile.TemporaryDirectory()
        self.delay, auth.FAIL_DELAY = auth.FAIL_DELAY, 0
        auth._fails.clear()
        self.app = make_app(self.tmp.name)
        self.c = self.app.test_client()

    def tearDown(self):
        self.auth.FAIL_DELAY = self.delay
        self.tmp.cleanup()

    def token(self, name, scope):
        r = self.c.post("/api/auth/tokens", json={"name": name, "scope": scope})
        self.assertEqual(r.status_code, 200, r.get_json())
        return r.get_json()["token"]

    @staticmethod
    def bearer(tok):
        return {"Authorization": "Bearer " + tok}


class Access(Base):
    def test_open_by_default(self):
        self.assertEqual(self.c.get("/api/batches").status_code, 200)
        self.assertEqual(self.c.get("/").get_data(as_text=True), "dashboard")
        s = self.c.get("/api/auth/status").get_json()
        self.assertEqual((s["protect"], s["password_set"], s["tokens"]), (False, False, 0))
        w = self.c.get("/api/auth/whoami").get_json()
        self.assertEqual((w["via"], w["scope"]), ("open", "full"))

    def test_tokens_and_scopes(self):
        r = self.c.post("/api/auth/tokens", json={"name": "Reader", "scope": "read"}).get_json()
        rd = r["token"]
        self.assertTrue(rd.startswith("fmc_"))
        self.assertEqual(r["prefix"], rd[:8])
        wr = self.token("Writer", "write")
        self.assertEqual(self.c.post("/api/auth/tokens", json={"name": "reader"}).status_code, 409)
        lst = self.c.get("/api/auth/tokens").get_json()
        self.assertEqual([t["name"] for t in lst], ["Reader", "Writer"])
        self.assertNotIn("hash", lst[0])
        self.assertNotIn("token", lst[0])
        with open(os.path.join(self.tmp.name, "auth.json")) as f:
            self.assertNotIn(rd, f.read())                       # only the hash is stored

        # read token: GET and computing POSTs, nothing that changes data
        self.assertEqual(self.c.get("/api/batches", headers=self.bearer(rd)).status_code, 200)
        self.assertEqual(self.c.get("/api/batches?token=" + rd).status_code, 200)
        self.assertEqual(self.c.post("/api/sake/calc", json={}, headers=self.bearer(rd)).status_code, 200)
        r = self.c.post("/api/batches", json={"name": "x"}, headers=self.bearer(rd))
        self.assertEqual(r.status_code, 403)
        self.assertIn("may only read", r.get_json()["error"])
        w = self.c.get("/api/auth/whoami", headers=self.bearer(rd)).get_json()
        self.assertEqual((w["via"], w["scope"], w["name"]), ("token", "read", "Reader"))

        # write token: changes carry its name
        b = self.c.post("/api/batches", json={"name": "B1"}, headers=self.bearer(wr))
        self.assertEqual(b.status_code, 200)
        bid = b.get_json()["id"]
        aud = self.c.get(f"/api/brewing/audit?table=batches&id={bid}").get_json()
        self.assertEqual(aud[0]["who"], "token:Writer")
        b = self.c.post("/api/batches", json={"name": "B2"})          # browser: no name
        aud = self.c.get(f"/api/brewing/audit?table=batches&id={b.get_json()['id']}").get_json()
        self.assertIsNone(aud[0]["who"])

        # no token may manage access; an unknown token is refused, also unprotected
        self.assertEqual(self.c.get("/api/auth/tokens", headers=self.bearer(wr)).status_code, 403)
        self.assertEqual(self.c.post("/api/auth/tokens", json={"name": "y"}, headers=self.bearer(wr)).status_code, 403)
        self.assertEqual(self.c.put("/api/auth/settings", json={"protect": False},
                                    headers=self.bearer(wr)).status_code, 403)
        self.assertEqual(self.c.get("/api/batches", headers=self.bearer("fmc_nope")).status_code, 401)
        self.assertEqual(self.c.post("/api/batches", json={}, headers=self.bearer("fmc_nope")).status_code, 401)
        self.assertEqual(self.c.post("/api/batches?token=" + wr, json={"name": "B3"}).status_code, 200)  # query ignored: browser

        # delete: stops working at once
        tid = next(t["id"] for t in lst if t["name"] == "Reader")
        self.assertTrue(self.c.delete("/api/auth/tokens/" + tid).get_json()["ok"])
        self.assertEqual(self.c.get("/api/batches", headers=self.bearer(rd)).status_code, 401)
        self.assertEqual(self.c.delete("/api/auth/tokens/" + tid).status_code, 404)

    def test_protection_and_login(self):
        r = self.c.put("/api/auth/settings", json={"protect": True})
        self.assertEqual(r.status_code, 400)                    # no password yet
        self.assertEqual(self.c.put("/api/auth/password", json={"new": "short"}).status_code, 400)
        self.assertEqual(self.c.put("/api/auth/password", json={"new": "geheim-123"}).status_code, 200)
        tok = self.token("Claude", "read")
        self.assertTrue(self.c.put("/api/auth/settings", json={"protect": True}).get_json()["protect"])
        self.assertEqual(self.c.get("/api/batches").status_code, 200)   # this browser stays logged in

        o = self.app.test_client()                               # another browser
        self.assertEqual(o.get("/api/batches").status_code, 401)
        self.assertIn("Dashboard password", o.get("/").get_data(as_text=True))
        r = o.get("/static/style.css")
        self.assertEqual(r.status_code, 200)
        r.close()
        self.assertEqual(o.post("/api/poll", json={}).status_code, 200)     # devices need no token
        self.assertEqual(o.post("/api/track", json={}).status_code, 200)
        self.assertEqual(o.get("/api/auth/status").status_code, 200)
        self.assertEqual(o.get("/api/batches", headers=self.bearer(tok)).status_code, 200)
        self.assertEqual(o.get("/api/openapi.json").status_code, 401)
        r = o.get("/api/docs", headers={"Accept": "text/html,*/*"})              # opened in the browser
        self.assertEqual(r.status_code, 401)
        self.assertIn("Dashboard password", r.get_data(as_text=True))

        self.assertEqual(o.post("/api/auth/login", json={"password": "falsch"}).status_code, 401)
        self.assertEqual(o.post("/api/auth/login", json={"password": "geheim-123"}).status_code, 200)
        self.assertEqual(o.get("/api/batches").status_code, 200)
        self.assertTrue(o.get("/api/auth/status").get_json()["logged_in"])

        # a new password ends the other sessions, not this one
        r = self.c.put("/api/auth/password", json={"current": "falsch", "new": "neu-geheim-1"})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.c.put("/api/auth/password", json={"current": "geheim-123",
                                                                "new": "neu-geheim-1"}).status_code, 200)
        self.assertEqual(self.c.get("/api/batches").status_code, 200)
        self.assertEqual(o.get("/api/batches").status_code, 401)

        self.assertEqual(self.c.post("/api/auth/logout").status_code, 200)
        self.assertEqual(self.c.get("/api/batches").status_code, 401)

    def test_login_rate_limit(self):
        self.c.put("/api/auth/password", json={"new": "geheim-123"})
        o = self.app.test_client()
        for _ in range(self.auth.MAX_FAILS):
            self.assertEqual(o.post("/api/auth/login", json={"password": "x"}).status_code, 401)
        self.assertEqual(o.post("/api/auth/login", json={"password": "geheim-123"}).status_code, 429)

    def test_recovery_and_backups(self):
        import backup
        self.c.put("/api/auth/password", json={"new": "geheim-123"})
        self.c.put("/api/auth/settings", json={"protect": True})
        self.assertNotIn("auth.json", backup.data_files())      # tokens and hash stay on the device
        self.assertTrue(os.path.exists(os.path.join(self.tmp.name, "auth.json")))
        cfg = self.auth.load()
        cfg["password"] = None                                   # a broken file: never locked out
        self.auth.save(cfg)
        self.assertFalse(self.auth.load()["protect"])
        self.assertEqual(self.app.test_client().get("/api/batches").status_code, 200)


class OpenApi(Base):
    def test_spec_and_docs(self):
        s = self.c.get("/api/openapi.json").get_json()
        self.assertEqual(s["openapi"], "3.1.0")
        p = s["paths"]
        self.assertIn("/api/batches/{bid}/events", p)
        ev = p["/api/batches/{bid}/events"]
        self.assertEqual(ev["post"]["x-token-scope"], "write")
        self.assertEqual(ev["get"]["x-token-scope"], "read")
        self.assertEqual(ev["get"]["parameters"][0]["schema"]["type"], "integer")
        self.assertEqual(ev["get"]["tags"], ["Batches"])
        self.assertEqual(p["/api/poll"]["post"]["security"], [])
        self.assertEqual(p["/api/sake/calc"]["post"]["x-token-scope"], "read")
        self.assertEqual(p["/api/auth/tokens"]["post"]["x-token-scope"], "none (browser only)")
        self.assertEqual(p["/api/water"]["get"]["tags"], ["Water"])
        ids = [op["operationId"] for ops in p.values() for op in ops.values()]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(all(op["summary"] for ops in p.values() for op in ops.values()))
        d = self.c.get("/api/docs").get_data(as_text=True)
        self.assertIn("/api/batches/{bid}/events", d)
        r = self.c.get("/api/mcp/fermenter_mcp.py")
        self.assertEqual(r.status_code, 200)
        self.assertIn(b"FERMENTER_TOKEN", r.get_data())
        r.close()


class Mcp(Base):
    """The MCP server as Claude would run it: a subprocess on stdio."""

    def setUp(self):
        super().setUp()
        from werkzeug.serving import WSGIRequestHandler, make_server

        class Quiet(WSGIRequestHandler):
            def log(self, *a):
                pass
        self.srv = make_server("127.0.0.1", 0, self.app, threaded=True, request_handler=Quiet)
        self.url = f"http://127.0.0.1:{self.srv.server_port}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.procs = []
        # a running batch with a measurement
        tid = self.c.get("/api/templates").get_json()[0]["id"]
        b = self.c.post("/api/batches", json={"name": "Junmai 1", "template_id": tid}).get_json()
        self.bid = b["id"]
        self.c.post(f"/api/batches/{self.bid}/start", json={"ts": time.time() - 12 * 86400})
        self.c.post(f"/api/batches/{self.bid}/events", json={
            "kind": "measurement", "ts": time.time() - 86400, "data": {"brix": 18.0, "sg": 1.012}})
        self.c.post("/api/batches", json={"name": "Next one", "template_id": tid})

    def tearDown(self):
        for p in self.procs:
            p.stdin.close()
            p.wait(5)
            p.stdout.close()
        self.srv.shutdown()
        self.srv.server_close()
        super().tearDown()

    def start(self, token="", **env):
        p = subprocess.Popen([sys.executable, MCP], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             env={**os.environ, "FERMENTER_URL": self.url, "FERMENTER_TOKEN": token, **env},
                             text=True, bufsize=1)
        self.procs.append(p)
        self.n = 0
        r = self.rpc(p, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                       "clientInfo": {"name": "test", "version": "0"}})
        self.assertEqual(r["result"]["protocolVersion"], "2025-06-18")
        p.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
        return p

    def rpc(self, p, method, params=None):
        self.n += 1
        p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params or {}}) + "\n")
        p.stdin.flush()
        r = json.loads(p.stdout.readline())
        self.assertEqual(r["id"], self.n)
        return r

    def call(self, p, name, **args):
        r = self.rpc(p, "tools/call", {"name": name, "arguments": args})
        res = r["result"]
        text = res["content"][0]["text"]
        return (json.loads(text) if not res["isError"] else text), res["isError"]

    def tools(self, p):
        return [t["name"] for t in self.rpc(p, "tools/list")["result"]["tools"]]

    def test_read_token(self):
        p = self.start(self.token("Claude", "read"))
        names = self.tools(p)
        self.assertIn("batch_status", names)
        self.assertNotIn("add_measurement", names)
        r = self.rpc(p, "tools/call", {"name": "add_note", "arguments": {"text": "x"}})
        self.assertIn("error", r)
        self.assertEqual(self.rpc(p, "ping")["result"], {})
        self.assertEqual(self.rpc(p, "nope")["error"]["code"], -32601)

        lst, err = self.call(p, "list_batches")
        self.assertFalse(err)
        self.assertEqual({b["name"]: b["status"] for b in lst}, {"Junmai 1": "running", "Next one": "planned"})
        st, err = self.call(p, "batch_status")                   # the only running batch
        self.assertFalse(err, st)
        self.assertEqual(st["name"], "Junmai 1")
        self.assertEqual(st["day"], 12)
        self.assertEqual(st["last_measurement"]["brix"], 18.0)
        self.assertIn("baume", st["last_measurement"])
        self.assertIn("forecast", st)
        self.assertIn("next_tasks", st)
        m, _ = self.call(p, "batch_measurements", batch="junmai")
        self.assertEqual(len(m["measurements"]), 1)
        pl, err = self.call(p, "batch_plan", batch=str(self.bid))
        self.assertFalse(err, pl)
        self.assertTrue(pl["frozen"])
        self.assertGreater(len(pl["stages"]), 2)
        sc, _ = self.call(p, "batch_schedule", batch="Next one")
        self.assertTrue(sc["tasks"])
        co, err = self.call(p, "batch_costs")
        self.assertFalse(err, co)
        self.assertIn("total", co)
        fs, err = self.call(p, "fermenter_status")
        self.assertFalse(err, fs)
        self.assertEqual(fs["reading"]["core"], 34.2)
        tr, err = self.call(p, "tracker_status", hours=24)
        self.assertFalse(err, tr)
        self.assertEqual((tr["device"], tr["readings"]), ("moromi", 10))
        wb, err = self.call(p, "water_blend", volume_l=5)
        self.assertFalse(err, wb)
        self.assertIn("best_values", wb)
        msg, err = self.call(p, "batch_status", batch="Daiginjo")
        self.assertTrue(err)
        self.assertIn("no single batch", msg)

    def test_write_token(self):
        p = self.start(self.token("Claude", "write"))
        self.assertIn("add_measurement", self.tools(p))
        r, err = self.call(p, "add_measurement", brix=16.5, sg=1.008, temp_c=11.5, note="by MCP")
        self.assertFalse(err, r)
        self.assertIn("baume", r["computed"])
        r, err = self.call(p, "add_note", text="Smells of pear")
        self.assertFalse(err, r)
        sched = self.c.get(f"/api/batches/{self.bid}/schedule").get_json()["tasks"]
        first = next(t for t in sched if not t.get("done_ts"))
        r, err = self.call(p, "complete_task", task=first["id"])
        self.assertFalse(err, r)
        self.assertTrue(r["done"])
        r, err = self.call(p, "log_addition", stage="Hatsuzoe", water_ml=500, kakemai_g=300, koji_g=150,
                           time="2026-12-01 09:30")
        self.assertFalse(err, r)
        msg, err = self.call(p, "log_addition", stage="Yodanjikomi")
        self.assertTrue(err)
        self.assertIn("Stages:", msg)
        ev = self.c.get(f"/api/batches/{self.bid}/events").get_json()
        kinds = sorted(e["kind"] for e in ev)
        self.assertEqual(kinds, ["addition", "measurement", "measurement", "note", "task"])
        aud = self.c.get(f"/api/brewing/audit?batch={self.bid}&limit=5").get_json()
        self.assertEqual(aud[0]["who"], "token:Claude")
        # FERMENTER_READONLY offers the reading tools only
        q = self.start(self.token("Claude 2", "write"), FERMENTER_READONLY="1")
        self.assertNotIn("add_note", self.tools(q))

    def test_bad_token_and_no_dashboard(self):
        p = self.start("fmc_wrong")
        self.assertNotIn("add_note", self.tools(p))
        msg, err = self.call(p, "list_batches")
        self.assertTrue(err)
        self.assertIn("FERMENTER_TOKEN", msg)
        q = self.start(FERMENTER_URL="http://127.0.0.1:9")
        msg, err = self.call(q, "list_batches")
        self.assertTrue(err)
        self.assertIn("not reachable", msg)


if __name__ == "__main__":
    unittest.main()
