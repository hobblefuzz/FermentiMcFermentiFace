"""Tests for home.py (GET /api/home): the start page by the parts switched on
(prefs.py devices / brewing / sensory): attention, running batches, tasks of
the next days, devices, the latest tastings, the sake cellar."""

import os
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)

try:
    import flask
except ImportError:
    flask = None

NOW = time.time()


@unittest.skipIf(flask is None, "Flask not installed")
class Home(unittest.TestCase):
    def setUp(self):
        import home
        import prefs
        from test_integrations import make_app
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.app = make_app(self.tmp.name)
        prefs.init(self.tmp.name)
        self.app.register_blueprint(prefs.bp)
        self.app.register_blueprint(home.bp)
        self.c = self.app.test_client()

    def get(self):
        r = self.c.get("/api/home")
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        return r.get_json()

    def test_empty(self):
        d = self.get()
        self.assertEqual(d["parts"], {"devices": True, "brewing": True, "sensory": True})
        self.assertEqual((d["attention"], d["batches"], d["tasks"], d["tastings"], d["cellar"]), ([], [], [], [], None))
        self.assertEqual(d["devices"]["fermenter"]["core"], 34.2)

    def test_running_batch(self):
        c = self.c
        tid = c.get("/api/templates").get_json()[0]["id"]
        bid = c.post("/api/batches", json={"name": "Junmai 1", "template_id": tid}).get_json()["id"]
        c.put(f"/api/batches/{bid}", json={"settings": {"tracker": "moromi"}})
        c.post(f"/api/batches/{bid}/start", json={"ts": NOW - 2.2 * 86400})
        for dd, sg in ((1.5, 1.030), (0.5, 1.020)):
            c.post(f"/api/batches/{bid}/events", json={"kind": "measurement", "ts": NOW - dd * 86400,
                                                       "data": {"brix": 18.0, "sg": sg}})
        d = self.get()
        b = d["batches"][0]
        self.assertEqual((b["name"], b["day"], b["temp"], b["tracker_online"]), ("Junmai 1", 2, 11.8, True))
        self.assertIsNotNone(b["baume"])
        self.assertNotIn("open_tasks", b)
        sched = c.get(f"/api/batches/{bid}/schedule").get_json()["tasks"]
        t0 = time.mktime(time.localtime(NOW)[:3] + (0, 0, 0, 0, 0, -1))         # today's midnight
        late = [t for t in sched if t.get("ts") is not None and t["ts"] < t0]
        soon = [t for t in sched if t.get("ts") is not None and t0 <= t["ts"] < t0 + 3 * 86400 - 3600]
        self.assertTrue(late and soon, "the template's tasks around day 2")
        self.assertEqual([t["id"] for t in d["tasks"]][:len(soon)], [t["id"] for t in soon])
        self.assertTrue(all(t["batch_id"] == bid and t["batch"] == "Junmai 1" for t in d["tasks"]))
        att = [a for a in d["attention"] if "overdue" in a["text"]]
        self.assertEqual(len(att), 1)
        self.assertEqual(att[0]["link"], f"#batches/{bid}/stages")
        # ticked off on Home: gone from the list
        plain = next(t for t in d["tasks"] if not t.get("action"))
        c.post(f"/api/batches/{bid}/events", json={"kind": "task", "data": {"task": plain["id"]}, "ts": time.time()})
        self.assertNotIn(plain["id"], [t["id"] for t in self.get()["tasks"]])
        # the NaOH factor older than its limit while a batch runs
        c.post("/api/lab/records", json={"kind": "naoh_factor", "ts": NOW - 40 * 86400,
                                         "data": {"label": "old", "rows": [{"mg": 452, "ml": 22.05}]}})
        self.assertTrue(any("NaOH factor" in a["text"] for a in self.get()["attention"]))
        # brewing switched off: no batches, tasks, brewing attention
        c.put("/api/prefs", json={"brewing": False})
        d = self.get()
        self.assertEqual((d["batches"], d["tasks"]), (None, None))
        self.assertFalse(any("overdue" in a["text"] or "NaOH" in a["text"] for a in d["attention"]))

    def test_sensory_and_inventory(self):
        c = self.c
        sid = c.post("/api/sensory/sakes", json={"name": "Shop sake"}).get_json()["sake"]["id"]
        c.post(f"/api/sensory/sakes/{sid}/tastings", json={"ts": NOW - 60, "data": {
            "rating": 8, "aromas": ["melon", "rice"], "faults": [], "taster": "R"}})
        c.post(f"/api/sensory/sakes/{sid}/cellar", json={"qty": 2, "best_before": "2000-01-01"})
        rice = c.post("/api/inventory/items", json={"category": "rice", "name": "Yamada", "unit": "kg",
                                                    "min_stock": 10}).get_json()
        c.post(f"/api/inventory/items/{rice['id']}/lots", json={"qty": 2, "best_before": "2000-01-01"})
        d = self.get()
        t = d["tastings"][0]
        self.assertEqual((t["name"], t["kind"], t["rating"], t["taster"], t["link"]), ("Shop sake", "sake", 8, "R", f"#sensory/{sid}"))
        self.assertEqual(t["aromas"][0], "melon")
        self.assertEqual((d["cellar"]["bottles"], d["cellar"]["sakes"], d["cellar"]["soon"][0]["status"]), (2.0, 1, "expired"))
        texts = [a["text"] for a in d["attention"]]
        self.assertTrue(any(x.startswith("Yamada: 2") and "minimum" in x for x in texts), texts)
        self.assertTrue(any(x.startswith("Yamada") and "has passed" in x for x in texts), texts)   # each kind of warning
        self.assertFalse(any("Shop sake" in x for x in texts))                # cellar bottles: in the cellar card
        c.put("/api/prefs", json={"sensory": False})
        d = self.get()
        self.assertEqual((d["tastings"], d["cellar"]), (None, None))
        c.put("/api/prefs", json={"devices": False})
        self.assertIsNone(self.get()["devices"])


if __name__ == "__main__":
    unittest.main()
