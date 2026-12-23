"""Tests for the user accounts (auth.py, accounts.py) and the activity log
(activity.py): setting up, logging in, the roles read / document / write /
admin, tokens of an account, who made a change, the log without secrets."""

import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)

try:
    import flask
except ImportError:
    flask = None

PW = "geheim-123"


@unittest.skipIf(flask is None, "Flask not installed")
class Accounts(unittest.TestCase):
    def setUp(self):
        import auth
        import prefs
        from test_auth import make_app
        self.auth = auth
        self.delay, auth.FAIL_DELAY = auth.FAIL_DELAY, 0
        auth._fails.clear()
        self.tmp = tempfile.TemporaryDirectory()
        self.app = make_app(self.tmp.name)
        prefs.init(self.tmp.name)
        self.app.register_blueprint(prefs.bp)
        self.c = self.app.test_client()

    def tearDown(self):
        self.auth.FAIL_DELAY = self.delay
        self.tmp.cleanup()

    def client(self, login, pw=PW):
        o = self.app.test_client()
        r = o.post("/api/auth/login", json={"login": login, "password": pw})
        self.assertEqual(r.status_code, 200, r.get_json())
        return o

    def setup_accounts(self):
        r = self.c.post("/api/auth/setup", json={"login": "Anna", "name": "Anna A.", "password": PW})
        self.assertEqual(r.status_code, 200, r.get_json())
        for login, role in (("rita", "read"), ("dora", "document"), ("walt", "write")):
            r = self.c.post("/api/users", json={"login": login, "name": login.title(), "role": role, "password": PW})
            self.assertEqual(r.status_code, 200, r.get_json())
        tid = self.c.get("/api/templates").get_json()[0]["id"]
        self.bid = self.c.post("/api/batches", json={"name": "B1", "template_id": tid}).get_json()["id"]
        self.c.post(f"/api/batches/{self.bid}/start", json={})

    def test_setup_and_login(self):
        old = self.c.post("/api/auth/tokens", json={"name": "Claude", "scope": "write"}).get_json()["token"]
        self.assertFalse(self.c.get("/api/auth/status").get_json()["accounts"])
        self.assertEqual(self.c.post("/api/auth/setup", json={"login": "x", "password": PW}).status_code, 400)
        self.assertEqual(self.c.post("/api/auth/setup", json={"login": "anna", "password": "short"}).status_code, 400)
        self.setup_accounts()
        s = self.c.get("/api/auth/status").get_json()
        self.assertEqual((s["accounts"], s["logged_in"], s["user"]["login"], s["user"]["role"]), (True, True, "anna", "admin"))
        self.assertEqual(self.c.post("/api/auth/setup", json={"login": "b", "password": PW}).status_code, 409)
        o = self.app.test_client()                                     # another browser: login needed
        self.assertEqual(o.get("/api/batches").status_code, 401)
        self.assertIn('id="lg"', o.get("/").get_data(as_text=True))  # the login page asks for the name
        self.assertEqual(o.post("/api/poll", json={}).status_code, 200)   # devices need none
        self.assertEqual(o.post("/api/auth/login", json={"login": "anna", "password": "falsch-123"}).status_code, 401)
        self.assertEqual(o.post("/api/auth/login", json={"login": "nobody", "password": PW}).status_code, 401)
        self.assertEqual(o.post("/api/auth/login", json={"login": "ANNA", "password": PW}).status_code, 200)
        self.assertEqual(o.get("/api/batches").status_code, 200)
        self.assertEqual(o.put("/api/auth/settings", json={"protect": False}).status_code, 409)
        # the token so far belongs to the admin now, as a write token
        t = self.app.test_client().get("/api/auth/whoami", headers={"Authorization": "Bearer " + old}).get_json()
        self.assertEqual((t["login"], t["role"], t["name"]), ("anna", "write", "Claude"))
        o.post("/api/auth/logout")
        self.assertEqual(o.get("/api/batches").status_code, 401)

    def test_roles(self):
        self.setup_accounts()
        rd, dc, wr = self.client("rita"), self.client("dora"), self.client("walt")
        bid = self.bid
        meas = {"kind": "measurement", "data": {"brix": 18, "sg": 1.02}}
        # read only: reads, changes nothing
        self.assertEqual(rd.get(f"/api/batches/{bid}").status_code, 200)
        self.assertEqual(rd.post("/api/sake/calc", json={}).status_code, 200)          # computing is reading
        r = rd.post(f"/api/batches/{bid}/events", json=meas)
        self.assertEqual(r.status_code, 403)
        self.assertIn("read only", r.get_json()["error"])
        # document: entries yes, the batch itself no; only its own entries
        e = dc.post(f"/api/batches/{bid}/events", json=meas)
        self.assertEqual(e.status_code, 200, e.get_json())
        mine = e.get_json()["id"]
        theirs = self.c.post(f"/api/batches/{bid}/events", json={"kind": "note", "data": {}, "note": "by anna"}).get_json()["id"]
        self.assertEqual(dc.put(f"/api/batches/{bid}/events/{mine}", json={**meas, "note": "fixed"}).status_code, 200)
        r = dc.put(f"/api/batches/{bid}/events/{theirs}", json={"kind": "note", "data": {}, "note": "x"})
        self.assertEqual(r.status_code, 403)
        self.assertIn("own entries", r.get_json()["error"])
        self.assertEqual(dc.delete(f"/api/batches/{bid}/events/{theirs}").status_code, 403)
        self.assertEqual(dc.put(f"/api/batches/{bid}", json={"name": "renamed"}).status_code, 403)
        self.assertEqual(dc.post(f"/api/batches/{bid}/finish", json={}).status_code, 403)
        self.assertEqual(dc.post("/api/inventory/items", json={"category": "rice", "name": "R"}).status_code, 403)
        sid = dc.post("/api/sensory/sakes", json={"name": "Shop sake"}).get_json()["sake"]["id"]
        self.assertEqual(dc.post(f"/api/sensory/sakes/{sid}/tastings", json={"data": {"rating": 7}}).status_code, 200)
        self.assertEqual(dc.delete(f"/api/batches/{bid}/events/{mine}").status_code, 200)
        # write: everything but accounts and the system settings
        self.assertEqual(wr.put(f"/api/batches/{bid}", json={"name": "B1x"}).status_code, 200)
        self.assertEqual(wr.put(f"/api/batches/{bid}/events/{theirs}", json={"kind": "note", "data": {}}).status_code, 200)
        self.assertEqual(wr.put("/api/prefs", json={"brewing": False}).status_code, 403)
        self.assertEqual(wr.get("/api/users").status_code, 403)
        self.assertEqual(wr.get("/api/activity").status_code, 403)
        self.assertEqual(wr.get("/api/backup/download").status_code, 403)
        self.assertEqual(self.c.put("/api/prefs", json={"brewing": True}).status_code, 200)   # admin
        # who: the login in the records and in the audit log
        aud = self.c.get(f"/api/brewing/audit?table=batch_events&id={mine}").get_json()
        self.assertEqual({a["who"] for a in aud}, {"dora"})
        self.assertEqual(self.c.get(f"/api/brewing/audit?table=batches&id={bid}").get_json()[0]["who"], "walt")
        # every role: its own password
        self.assertEqual(rd.put("/api/auth/password", json={"current": "x", "new": "neu-geheim-1"}).status_code, 403)
        self.assertEqual(rd.put("/api/auth/password", json={"current": PW, "new": "neu-geheim-1"}).status_code, 200)
        self.assertEqual(rd.get("/api/batches").status_code, 200)           # this browser stays logged in

    def test_mcp_tools_by_role(self):
        """Claude gets the tools its token may use: logging from read & document on, the import from read & write on."""
        self.setup_accounts()
        log = {"add_measurement", "add_note", "complete_task", "log_addition"}
        imp = {"check_import", "import_data", "undo_import"}
        for scope, want in (("read", set()), ("document", log), ("write", log | imp), ("admin", log | imp)):
            tok = self.c.post("/api/auth/tokens", json={"name": scope, "scope": scope}).get_json()["token"]
            o, head = self.app.test_client(), {"Authorization": "Bearer " + tok}
            rpc = lambda m, p: o.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": m, "params": p}, headers=head).get_json()
            names = {t["name"] for t in rpc("tools/list", {})["result"]["tools"]}
            self.assertEqual(names & (log | imp), want, scope)
            self.assertIn("import_guide", names)
            note = rpc("tools/call", {"name": "add_note", "arguments": {"text": "foam"}})
            self.assertEqual("error" in note, scope == "read", note)
            if want:
                self.assertFalse(note["result"]["isError"], note)
            got = rpc("tools/call", {"name": "import_data", "arguments": {"partners": [{"name": "Shop " + scope}]}})
            self.assertEqual("error" in got, scope in ("read", "document"), got)
        self.assertEqual({p["name"] for p in self.c.get("/api/partners").get_json()}, {"Shop write", "Shop admin"})

    def test_tokens_of_accounts(self):
        self.setup_accounts()
        dc = self.client("dora")
        self.assertEqual(dc.post("/api/auth/tokens", json={"name": "too much", "scope": "write"}).status_code, 403)
        tok = dc.post("/api/auth/tokens", json={"name": "phone", "scope": "document"}).get_json()["token"]
        self.c.post("/api/auth/tokens", json={"name": "grafana", "scope": "read"})
        self.assertEqual([t["name"] for t in dc.get("/api/auth/tokens").get_json()], ["phone"])     # its own
        self.assertEqual({t["name"] for t in self.c.get("/api/auth/tokens").get_json()}, {"phone", "grafana"})
        h = {"Authorization": "Bearer " + tok}
        o = self.app.test_client()
        r = o.post(f"/api/batches/{self.bid}/events", json={"kind": "note", "data": {}, "note": "via token"}, headers=h)
        self.assertEqual(r.status_code, 200)
        eid = r.get_json()["id"]
        self.assertEqual(self.c.get(f"/api/brewing/audit?table=batch_events&id={eid}").get_json()[0]["who"],
                         "dora (token phone)")
        self.assertEqual(dc.put(f"/api/batches/{self.bid}/events/{eid}", json={"kind": "note", "data": {}}).status_code,
                         200)                                         # its own, also when made with its token
        self.assertEqual(o.get("/api/users", headers=h).status_code, 403)       # tokens never manage access
        # deactivated: its sessions and tokens stop
        uid = next(u["id"] for u in self.c.get("/api/users").get_json() if u["login"] == "dora")
        self.assertFalse(self.c.put(f"/api/users/{uid}", json={"active": False}).get_json()["active"])
        self.assertEqual(o.get("/api/batches", headers=h).status_code, 401)
        self.assertEqual(dc.get("/api/batches").status_code, 401)
        self.assertEqual(self.app.test_client().post("/api/auth/login", json={"login": "dora", "password": PW}).status_code,
                         401)

    def test_admin_rules(self):
        self.setup_accounts()
        us = {u["login"]: u for u in self.c.get("/api/users").get_json()}
        self.assertNotIn("pw", us["anna"])
        self.assertEqual(self.c.post("/api/users", json={"login": "Walt", "password": PW}).status_code, 409)
        self.assertEqual(self.c.post("/api/users", json={"login": "eve", "role": "boss", "password": PW}).status_code, 400)
        self.assertEqual(self.c.put(f"/api/users/{us['anna']['id']}", json={"role": "write"}).status_code, 409)
        self.assertEqual(self.c.put(f"/api/users/{us['anna']['id']}", json={"active": False}).status_code, 409)
        wr = self.client("walt")
        self.c.put(f"/api/users/{us['walt']['id']}", json={"role": "admin"})
        self.assertEqual(wr.get("/api/users").status_code, 200)            # the new role applies at once
        self.assertEqual(self.c.put(f"/api/users/{us['anna']['id']}", json={"role": "write"}).status_code, 200)
        r = wr.put(f"/api/users/{us['rita']['id']}", json={"password": "neu-geheim-1", "name": "Rita R."})
        self.assertEqual(r.get_json()["name"], "Rita R.")
        self.assertEqual(self.app.test_client().post("/api/auth/login", json={"login": "rita", "password": PW}).status_code,
                         401)
        self.client("rita", "neu-geheim-1")

    def test_command_line_password(self):
        self.setup_accounts()
        from werkzeug.security import generate_password_hash
        cfg = self.auth.load()
        cfg["reset"] = {"login": "anna", "pw": generate_password_hash("vergessen-1")}
        self.auth.save(cfg)
        self.assertEqual(self.c.get("/api/batches").status_code, 401)        # her old sessions ended
        self.client("anna", "vergessen-1")
        cfg = self.auth.load()
        cfg["reset"] = {"login": "root", "pw": generate_password_hash("notfall-123")}
        self.auth.save(cfg)
        o = self.client("root", "notfall-123")                              # unknown: a new admin
        self.assertEqual(o.get("/api/users").status_code, 200)
        acts = o.get("/api/activity?q=command").get_json()
        self.assertEqual(len(acts), 2)

    def test_activity_log(self):
        self.app.test_client().post("/api/batches", json={"name": "before"})   # before accounts: logged without a name
        self.setup_accounts()
        o = self.app.test_client()
        o.post("/api/auth/login", json={"login": "walt", "password": "falsch-123"})
        o.post("/api/auth/login", json={"login": "walt", "password": PW})
        o.put("/api/prefs", json={"devices": False})                             # refused: logged too
        self.app.test_client().post("/api/batches", json={"name": "x"})         # not logged in: not logged
        self.c.post("/api/users", json={"login": "eve", "role": "read", "password": "eve-geheim-1"})
        log = self.c.get("/api/activity?limit=50").get_json()
        logins = [a for a in log if a["endpoint"] == "auth.login"]
        self.assertEqual([(a["who"], a["status"]) for a in logins], [("walt", 200), ("walt", 401)])
        self.assertEqual(logins[0]["detail"]["body"], {"login": "walt", "password": "•••"})
        pref = next(a for a in log if a["endpoint"] == "prefs.prefs")
        self.assertEqual((pref["who"], pref["status"], pref["method"]), ("walt", 403, "PUT"))
        new = next(a for a in log if a["path"] == "/api/users" and a["status"] == 200 and
                   (a["detail"] or {}).get("body", {}).get("login") == "eve")
        self.assertEqual(new["detail"]["body"]["password"], "•••")
        self.assertNotIn("eve-geheim-1", str(log))
        self.assertNotIn(PW, str(log))
        self.assertEqual([a["detail"]["body"]["name"] for a in log if a["path"] == "/api/batches"],
                         ["B1", "before"])
        self.assertIsNone(log[-1]["who"])                                     # before accounts
        self.assertTrue(all(a["who"] == "walt" for a in self.c.get("/api/activity?who=walt").get_json()))
        import sqlite3
        db = sqlite3.connect(os.path.join(self.tmp.name, "brewing.db"))
        with self.assertRaises(sqlite3.DatabaseError):
            db.execute("DELETE FROM activity")                                  # append-only
        db.close()

    def test_audit_without_secrets(self):
        self.setup_accounts()
        us = {u["login"]: u for u in self.c.get("/api/users").get_json()}
        self.c.put(f"/api/users/{us['dora']['id']}", json={"role": "write", "password": "neu-geheim-1"})
        self.client("dora", "neu-geheim-1")                                  # last login: not a change
        aud = self.c.get(f"/api/brewing/audit?table=users&id={us['dora']['id']}").get_json()
        self.assertEqual([(a["action"], a["who"]) for a in aud], [("update", "anna"), ("insert", "anna")])
        self.assertEqual((aud[0]["old"]["role"], aud[0]["new"]["role"]), ("document", "write"))
        for a in aud:
            for k in ("pw", "session_v", "last_login"):
                self.assertNotIn(k, a["new"])
        import sqlite3
        db = sqlite3.connect(os.path.join(self.tmp.name, "brewing.db"))
        self.assertNotIn("pbkdf2", str(db.execute("SELECT * FROM audit").fetchall()) +
                         str(db.execute("SELECT * FROM activity").fetchall()))
        db.close()

    def test_restore_keeps_the_accounts(self):
        import backup
        import brewing
        def download():
            r = self.c.get("/api/backup/download")
            data = r.get_data()
            r.close()
            return data
        old = download()                                                      # before accounts
        self.setup_accounts()
        mid = download()                                                      # with dora still active
        us = {u["login"]: u for u in self.c.get("/api/users").get_json()}
        self.c.put(f"/api/users/{us['dora']['id']}", json={"active": False})
        self.c.put(f"/api/users/{us['rita']['id']}", json={"password": "neu-geheim-1"})
        for data, n in ((old, "old"), (mid, "mid")):
            p = os.path.join(self.tmp.name, n + ".zip")
            with open(p, "wb") as f:
                f.write(data)
            backup.stage_restore(p)
            self.assertTrue(backup.apply_pending()["ok"])
            brewing.init(self.tmp.name)                                       # the restart
            self.assertFalse(os.path.exists(os.path.join(self.tmp.name, brewing.CARRY)))
            self.assertTrue(self.auth.accounts(), n)                          # never open again by a restore
            self.assertEqual(self.app.test_client().post(
                "/api/auth/login", json={"login": "dora", "password": PW}).status_code, 401, n)
            self.client("rita", "neu-geheim-1")
            self.client("anna")
        self.assertEqual(self.c.get("/api/batches").status_code, 200)        # this browser stays logged in

    def test_session_needs_the_same_login(self):
        self.setup_accounts()
        with self.c.session_transaction() as s:                              # the id of another account
            uid = next(u["id"] for u in self.auth.users() if u["login"] == "rita")
            s["u"] = uid
        self.assertEqual(self.c.get("/api/batches").status_code, 401)


if __name__ == "__main__":
    unittest.main()
