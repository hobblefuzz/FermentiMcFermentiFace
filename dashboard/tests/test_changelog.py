"""Tests for the change log (changelog.py): data changes made readable with
who and what changed, filters, the Excel / CSV export, the activity log as a
file, the History of a batch for every role; who wrote each entry (owners)
and the undo of a bottle drunk for read & document."""

import csv
import io
import os
import sys
import tempfile
import time
import unittest
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)

try:
    import flask
except ImportError:
    flask = None

PW = "geheim-123"


@unittest.skipIf(flask is None, "Flask not installed")
class ChangeLog(unittest.TestCase):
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
        r = self.c.post("/api/auth/setup", json={"login": "anna", "name": "Anna", "password": PW})
        self.assertEqual(r.status_code, 200, r.get_json())
        for login, role in (("rita", "read"), ("dora", "document"), ("walt", "write")):
            r = self.c.post("/api/users", json={"login": login, "name": login.title(), "role": role, "password": PW})
            self.assertEqual(r.status_code, 200, r.get_json())
        self.rita, self.dora, self.walt = (self.client(x) for x in ("rita", "dora", "walt"))
        tid = self.walt.get("/api/templates").get_json()[0]["id"]
        self.bid = self.walt.post("/api/batches", json={"name": "B1", "template_id": tid}).get_json()["id"]
        self.assertEqual(self.walt.post(f"/api/batches/{self.bid}/start", json={}).status_code, 200)

    def tearDown(self):
        self.auth.FAIL_DELAY = self.delay
        self.tmp.cleanup()

    def client(self, login):
        o = self.app.test_client()
        r = o.post("/api/auth/login", json={"login": login, "password": PW})
        self.assertEqual(r.status_code, 200, r.get_json())
        return o

    def measure(self, who, brix=12.0):
        r = who.post(f"/api/batches/{self.bid}/events", json={"kind": "measurement", "data": {"brix": brix, "sg": 1.01}})
        self.assertEqual(r.status_code, 200, r.get_json())
        return r.get_json()["id"]

    def test_changes(self):
        eid = self.measure(self.dora)
        self.assertEqual(self.dora.put(f"/api/batches/{self.bid}/events/{eid}",
                                       json={"data": {"brix": 13.5, "sg": 1.01}}).status_code, 200)
        self.assertEqual(self.walt.put(f"/api/batches/{self.bid}", json={"name": "B1 renamed"}).status_code, 200)
        for o in (self.rita, self.dora, self.walt):                   # admin only
            self.assertEqual(o.get("/api/changes").status_code, 403)
            self.assertEqual(o.get("/api/changes.csv").status_code, 403)
            self.assertEqual(o.get("/api/activity.xlsx").status_code, 403)
        rows = self.c.get("/api/changes").get_json()
        ren = next(r for r in rows if r["table"] == "batches" and r["action"] == "update"
                   and any(ch["field"] == "name" for ch in r["changes"]))
        self.assertEqual(ren["who"], "walt")
        self.assertEqual(ren["area"], "batches")
        self.assertEqual(ren["label"], "B1 renamed")
        self.assertIn({"field": "name", "old": "B1", "new": "B1 renamed"}, ren["changes"])
        edit = next(r for r in rows if r["table"] == "batch_events" and r["action"] == "update")
        self.assertEqual((edit["who"], edit["what"], edit["batch"], edit["batch_id"]), ("dora", "measurement", "B1 renamed", self.bid))
        self.assertIn({"field": "data.brix", "old": "12", "new": "13.5"}, edit["changes"])
        added = next(r for r in rows if r["table"] == "batch_events" and r["action"] == "insert")
        self.assertEqual(added["action_label"], "added")
        self.assertTrue(any(ch["field"] == "data.brix" and ch["new"] == "12" for ch in added["changes"]))
        self.assertFalse(any(ch["field"] in ("created_by", "uid", "updated") for r in rows for ch in r["changes"]))
        # filters
        dora = self.c.get("/api/changes?who=dora").get_json()
        self.assertTrue(dora and all(r["who"] == "dora" for r in dora))
        self.assertTrue(all(r["area"] == "users" for r in self.c.get("/api/changes?area=users").get_json()))
        self.assertTrue(all(r["batch_id"] == self.bid for r in self.c.get(f"/api/changes?batch={self.bid}").get_json()))
        self.assertTrue(self.c.get("/api/changes?q=renamed").get_json())
        self.assertEqual(self.c.get("/api/changes?until=1").get_json(), [])
        self.assertEqual(self.c.get("/api/changes?since=abc").status_code, 400)
        page = self.c.get("/api/changes?limit=2").get_json()
        older = self.c.get(f"/api/changes?limit=2&before={page[-1]['id']}").get_json()
        self.assertTrue(older and older[0]["id"] < page[-1]["id"])
        # the accounts: role changes without password hashes
        u = next(r for r in self.c.get("/api/changes?area=users").get_json() if r["label"] == "Rita (rita)")
        self.assertFalse(any(ch["field"] in ("pw", "session_v", "last_login") for ch in u["changes"]))

    def test_files(self):
        self.measure(self.dora)
        r = self.c.get("/api/changes.csv?who=dora")
        self.assertEqual(r.status_code, 200)
        self.assertIn("attachment; filename=changes-", r.headers["Content-Disposition"])
        lines = r.get_data(as_text=True).splitlines()
        self.assertEqual(lines[0], "sep=;")
        rows = list(csv.reader(io.StringIO("\n".join(lines[1:])), delimiter=";"))
        self.assertEqual(rows[0][:4], ["Time", "Who", "Area", "Record type"])
        self.assertTrue(all(x[1] == "dora" for x in rows[1:]))
        self.assertIn("brix", {x[7].split(".")[-1] for x in rows[1:]})
        self.assertIn("12", {x[9] for x in rows[1:]})
        r = self.c.get("/api/changes.xlsx")
        self.assertEqual(r.status_code, 200)
        self.assertIn("xl/worksheets/sheet1.xml", zipfile.ZipFile(io.BytesIO(r.data)).namelist())
        self.assertEqual(self.c.get("/api/changes.pdf").status_code, 404)
        r = self.c.get("/api/activity.csv?who=dora&point=1")
        rows = list(csv.reader(io.StringIO(r.get_data(as_text=True))))
        self.assertEqual(rows[0], ["Time", "Who", "Via", "Address", "Method", "Path", "Status", "Action", "Request"])
        self.assertTrue(any(x[5] == f"/api/batches/{self.bid}/events" and x[6] == "200" for x in rows[1:]))
        self.assertEqual(self.c.get("/api/activity.xlsx").status_code, 200)

    def test_history(self):
        eid = self.measure(self.dora)
        self.c.post("/api/lab/records", json={"kind": "naoh_factor", "data": {"rows": [{"mg": 452, "ml": 22.05}]}})
        for o in (self.rita, self.dora, self.walt, self.c):                  # every role
            h = o.get(f"/api/batches/{self.bid}/history").get_json()
            self.assertTrue(isinstance(h, list) and h, o)
        h = self.rita.get(f"/api/batches/{self.bid}/history").get_json()
        self.assertTrue({r["table"] for r in h} <= {"batches", "batch_events", "snapshots", "lab_records", "inv_lots"})
        ev = next(r for r in h if r["table"] == "batch_events")
        self.assertEqual((ev["row_id"], ev["who"], ev["what"]), (eid, "dora", "measurement"))
        started = next(r for r in h if r["table"] == "batches" and any(ch["field"] == "status" for ch in r["changes"]))
        self.assertIn({"field": "status", "old": "planned", "new": "running"}, started["changes"])
        self.assertTrue(any(ch["field"] == "frozen" and ch["new"] == "…" for ch in started["changes"]))
        self.assertEqual(self.rita.get(f"/api/batches/{self.bid}/history?limit=1").get_json()[0]["id"], h[0]["id"])
        self.assertEqual(len(self.rita.get(f"/api/batches/{self.bid}/history?before={h[0]['id']}").get_json()), len(h) - 1)
        self.assertEqual(self.rita.get("/api/batches/999/history").status_code, 404)
        # the raw audit log: the accounts only for admins
        self.assertFalse(any(r["table"] == "users" for r in self.rita.get("/api/brewing/audit").get_json()))
        self.assertTrue(any(r["table"] == "users" for r in self.c.get("/api/brewing/audit").get_json()))

    def test_owners(self):
        e1, e2 = self.measure(self.dora), self.measure(self.walt, 11.0)
        b = self.rita.get(f"/api/batches/{self.bid}").get_json()
        self.assertEqual(b["owners"], {str(e1): "dora", str(e2): "walt"})
        self.assertNotIn("owners", self.walt.put(f"/api/batches/{self.bid}", json={"name": "B"}).get_json())
        self.assertEqual(self.rita.get(f"/api/batches/{self.bid}/analysis").get_json()["owners"][str(e1)], "dora")
        self.assertEqual(self.rita.get(f"/api/batches/{self.bid}/yield").get_json()["owners"][str(e2)], "walt")

    def test_drink_undo(self):
        sid = self.dora.post("/api/sensory/sakes", json={"name": "Junmai"}).get_json()["sake"]["id"]
        self.assertEqual(self.dora.get(f"/api/sensory/sakes/{sid}").get_json()["sake"]["created_by"], "dora")
        self.assertEqual(self.dora.post(f"/api/sensory/sakes/{sid}/cellar", json={"qty": 3}).status_code, 403)
        self.assertEqual(self.walt.post(f"/api/sensory/sakes/{sid}/cellar", json={"qty": 3}).status_code, 200)
        mine = self.dora.post(f"/api/sensory/sakes/{sid}/drink", json={}).get_json()["drunk"]
        theirs = self.walt.post(f"/api/sensory/sakes/{sid}/drink", json={}).get_json()["drunk"]
        self.assertEqual(self.dora.get(f"/api/sensory/sakes/{sid}").get_json()["cellar"]["stock"], 1)
        self.assertEqual(self.rita.delete(f"/api/sensory/sakes/{sid}/drink/{mine}").status_code, 403)
        self.assertEqual(self.dora.delete(f"/api/sensory/sakes/{sid}/drink/{theirs}").status_code, 403)
        self.assertEqual(self.dora.delete(f"/api/inventory/moves/{mine}").status_code, 403)      # stock moves: write
        r = self.dora.delete(f"/api/sensory/sakes/{sid}/drink/{mine}")
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual((r.get_json()["cellar"]["stock"], r.get_json()["drunk"]), (2, None))
        self.assertEqual(self.dora.delete(f"/api/sensory/sakes/{sid}/drink/{mine}").status_code, 404)
        self.assertEqual(self.walt.delete(f"/api/sensory/sakes/{sid}/drink/{theirs}").status_code, 200)
        other = self.dora.post("/api/sensory/sakes", json={"name": "Other"}).get_json()["sake"]["id"]
        drunk = self.walt.post(f"/api/sensory/sakes/{sid}/drink", json={}).get_json()["drunk"]
        self.assertEqual(self.walt.delete(f"/api/sensory/sakes/{other}/drink/{drunk}").status_code, 404)

    def test_lab_and_tastings_name_their_author(self):
        r = self.dora.post("/api/lab/records", json={"kind": "naoh_factor", "ts": time.time(),
                                                      "data": {"rows": [{"mg": 452, "ml": 22.05}]}})
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(self.rita.get(f"/api/lab/records/{r.get_json()['id']}").get_json()["created_by"], "dora")
        sid = self.dora.post("/api/sensory/sakes", json={"name": "Ginjo"}).get_json()["sake"]["id"]
        r = self.dora.post(f"/api/sensory/sakes/{sid}/tastings", json={"data": {"rating": 4}})
        self.assertEqual(r.status_code, 200, r.get_json())
        rows = self.rita.get(f"/api/sensory/sakes/{sid}").get_json()["tastings"]["rows"]
        self.assertEqual(rows[0]["created_by"], "dora")
        self.dora.post(f"/api/batches/{self.bid}/events", json={"kind": "tasting", "data": {"rating": 3}})
        a = self.rita.get(f"/api/batches/{self.bid}/analysis").get_json()
        self.assertEqual(a["tastings"]["rows"][0]["created_by"], "dora")


if __name__ == "__main__":
    unittest.main()
