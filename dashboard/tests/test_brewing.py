"""Recipe plans (sake/plan.py) and the templates/batches API (brewing.py).

Run from dashboard/:  python3 -m unittest discover -s tests -v
The API tests need Flask and are skipped without it.
"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sake import plan as P  # noqa: E402

try:
    import flask
except ImportError:          # pragma: no cover
    flask = None


class Plans(unittest.TestCase):
    def test_default_plan_is_the_spreadsheet(self):
        a = P.compute(P.normalize(None))
        self.assertAlmostEqual(a["rice_g"], 3500)
        self.assertAlmostEqual(a["koji_g"], 875)
        self.assertAlmostEqual(a["water_ml"], 4550)
        self.assertAlmostEqual(a["stages"][0]["water_ml"], 364)
        self.assertAlmostEqual(a["stages"][3]["kakemai_g"], 1260)
        self.assertEqual([round(x["amount"], 5) for x in a["additions"]], [2.2022, 0.34125, 2.5025])
        self.assertAlmostEqual(a["yeast"]["dry_g"], 4.2)
        self.assertEqual(a["target_baume"], -0.5)
        self.assertEqual(a["problems"], [])

    def test_rice_amount_mode(self):
        p = P.normalize({"size": {"mode": "rice", "rice_g": 2000}})
        self.assertAlmostEqual(P.compute(p)["water_ml"], 2600)

    def test_normalize_repairs_input(self):
        p = P.normalize({
            "koji_pct": "30", "stages": [{"name": "A", "rice_pct": "100", "koji_pct": 100, "water_pct": 100},
                                         {"name": "A"}, {"name": ""}],
            "tome_stage": "gone",
            "additions": [{"name": "x", "dose": "1.5", "basis": "nonsense", "stage": "nowhere"}],
            "targets": {"smv": "abc"},
        })
        self.assertEqual(p["koji_pct"], 30.0)
        self.assertEqual([s["name"] for s in p["stages"]], ["A", "A (2)", "Stage 3"])
        self.assertEqual(p["tome_stage"], "Stage 3")
        self.assertEqual(p["additions"][0]["basis"], "water_total")
        self.assertEqual(p["additions"][0]["stage"], "A")
        self.assertEqual(p["targets"]["smv"], P.DEFAULT_PLAN["targets"]["smv"])
        self.assertEqual(p["targets"]["press_day"], 33)

    def test_problems(self):
        p = P.normalize(None)
        p["stages"][0]["rice_pct"] = 1
        a = P.compute(p)
        self.assertTrue(any("rice shares" in x for x in a["problems"]))
        self.assertTrue(P.compute({"stages": []})["problems"])


@unittest.skipIf(flask is None, "Flask not installed")
class Api(unittest.TestCase):
    def setUp(self):
        import brewing
        self.tmp = tempfile.TemporaryDirectory()
        brewing.init(self.tmp.name)
        app = flask.Flask(__name__)
        app.register_blueprint(brewing.bp)
        self.c = app.test_client()

    def tearDown(self):
        self.tmp.cleanup()

    def test_seeded_template_and_batch_lifecycle(self):
        tpls = self.c.get("/api/templates").get_json()
        self.assertEqual(len(tpls), 1)
        tid = tpls[0]["id"]

        b = self.c.post("/api/batches", json={"name": "261107", "template_id": tid}).get_json()
        self.assertEqual((b["status"], b["name"]), ("planned", "261107"))
        bid = b["id"]

        plan = b["plan"]
        plan["size"]["vessel_l"] = 21
        b = self.c.put(f"/api/batches/{bid}", json={"plan": plan}).get_json()
        self.assertAlmostEqual(b["amounts"]["rice_g"], 7000)

        r = self.c.post(f"/api/batches/{bid}/start", json={"ts": 1_000_000})
        b = r.get_json()
        self.assertEqual((b["status"], b["started"]), ("running", 1_000_000))
        self.assertAlmostEqual(b["amounts"]["rice_g"], 7000)        # frozen

        r = self.c.put(f"/api/batches/{bid}", json={"plan": P.normalize(None)})
        self.assertEqual(r.status_code, 409)                        # frozen plan
        r = self.c.put(f"/api/batches/{bid}", json={"name": "261107 Sokujo"})
        self.assertEqual(r.get_json()["name"], "261107 Sokujo")    # name stays editable

        self.assertEqual(self.c.post(f"/api/batches/{bid}/start", json={}).status_code, 409)
        self.assertEqual(self.c.post(f"/api/batches/{bid}/finish", json={}).get_json()["status"], "finished")
        self.assertEqual(self.c.post(f"/api/batches/{bid}/reopen", json={}).get_json()["status"], "running")

        t = self.c.post(f"/api/batches/{bid}/template", json={"name": "Double size"}).get_json()
        self.assertAlmostEqual(t["amounts"]["rice_g"], 7000)
        r = self.c.post(f"/api/batches/{bid}/template", json={"name": "Double size"})
        self.assertEqual(r.status_code, 409)                        # names are unique

        self.assertTrue(self.c.delete(f"/api/batches/{bid}").get_json()["ok"])
        self.assertEqual(self.c.get(f"/api/batches/{bid}").status_code, 404)

    def test_start_refuses_a_broken_plan(self):
        b = self.c.post("/api/batches", json={"plan": {"stages": []}}).get_json()
        r = self.c.post(f"/api/batches/{b['id']}/start", json={})
        self.assertEqual(r.status_code, 400)
        self.assertIn("no stages", r.get_json()["error"])

    def test_deleted_seed_template_stays_deleted(self):
        import brewing
        tid = self.c.get("/api/templates").get_json()[0]["id"]
        self.c.delete(f"/api/templates/{tid}")
        brewing.init(self.tmp.name)                                 # server restart
        self.assertEqual(self.c.get("/api/templates").get_json(), [])

    def test_calc(self):
        r = self.c.post("/api/sake/calc", json={"plan": {"size": {"mode": "rice", "rice_g": 1000}}})
        self.assertAlmostEqual(r.get_json()["amounts"]["water_ml"], 1300)


if __name__ == "__main__":
    unittest.main()
