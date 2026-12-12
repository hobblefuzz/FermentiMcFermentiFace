"""Recipe plans (sake/plan.py), batch analysis (sake/batch.py) and the
templates/batches API (brewing.py).

Run from dashboard/:  python3 -m unittest discover -s tests -v
The API tests need Flask and are skipped without it.
"""

import json
import os
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sake import batch as B, plan as P  # noqa: E402
from test_sake import B261107, DAY, EXPECTED, START, ts  # noqa: E402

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


def batch_261107(**settings):
    plan = P.normalize(None)
    return {"plan": plan, "amounts": P.compute(plan), "started": START, "finished": None,
            "settings": settings}


def events_261107():
    return [{"id": i + 1, "ts": ts(*d), "kind": "measurement", "note": "", "excluded": False,
             "data": {"brix": b, "flask_empty_g": 16.845, "flask_water_g": 27.15, "flask_sample_g": e}}
            for i, (d, b, e) in enumerate(B261107)]


class BatchAnalysis(unittest.TestCase):
    def test_stored_batch_gives_the_spreadsheet_results(self):
        a = B.analyze(batch_261107(), events_261107())
        self.assertEqual(a["settings"]["tomezoe_ts"], START + 11 * DAY)
        for r, e in zip(a["rows"], EXPECTED):
            self.assertAlmostEqual(r["baume"], e[2], places=9)
            self.assertAlmostEqual(r["abv"], e[4], places=9)
            self.assertAlmostEqual(r["dissolution"], e[9], places=9)
        self.assertEqual([r["id"] for r in a["rows"]], [1, 2, 3, 4, 5, 6])
        fc = a["forecast"]
        self.assertAlmostEqual(fc["linear"]["end_day"]["value"], 22.91745383371628, places=9)
        self.assertAlmostEqual(fc["deviation_vs_plan"], -10.08254616628372, places=9)
        self.assertEqual(fc["target_be"], -0.5)
        self.assertIsNotNone(fc["decay"])
        self.assertEqual(len(fc["curves"]["linear"]), 2)
        self.assertGreater(len(fc["curves"]["decay"]), 10)
        json.dumps(a, allow_nan=False)                   # valid JSON for the browser

    def test_calibration_offsets(self):
        a = B.analyze(batch_261107(abv_offset=0.4), events_261107())
        self.assertAlmostEqual(a["rows"][0]["abv"], 8.4, places=9)

    def test_temperatures(self):
        ev = events_261107()
        a = B.analyze(batch_261107(), ev)
        self.assertIsNone(a["temp_source"])
        ev[1]["data"]["temp_c"] = 12
        ev[2]["data"]["temp_c"] = 14
        a = B.analyze(batch_261107(), ev)
        self.assertEqual(a["temp_source"], "manual")
        self.assertEqual(a["rows"][2]["temp_mean"], 14)
        tracker = [(ts(2026, 11, 26), 13.0), (ts(2026, 11, 26, 12), 15.0)]
        a = B.analyze(batch_261107(), ev, temps=tracker)
        self.assertEqual(a["temp_source"], "tracker")
        self.assertEqual((a["rows"][2]["temp_min"], a["rows"][2]["temp_max"]), (13.0, 15.0))

    def test_preview_of_a_new_and_an_edited_measurement(self):
        ev = events_261107()
        last = ev.pop()
        draft = {"ts": last["ts"], "data": last["data"]}
        r = B.preview(batch_261107(), ev, draft)
        self.assertAlmostEqual(r["baume"], EXPECTED[5][2], places=9)
        self.assertAlmostEqual(r["delta_be"], EXPECTED[5][6], places=9)
        edited = {**ev[0], "data": {**ev[0]["data"], "brix": 15.9}}
        r = B.preview(batch_261107(), ev, edited)
        self.assertEqual(r["id"], 1)
        self.assertNotAlmostEqual(r["abv"], EXPECTED[0][4])

    def test_clean_data(self):
        d = B.clean_data("measurement", {"brix": "14,9", "sg": "1.04", "temp_c": "", "x": 1,
                                         "flask": " Pyk 1 ", "acidity": float("nan")})
        self.assertEqual(d, {"sg": 1.04, "flask": "Pyk 1"})
        self.assertEqual(B.clean_settings({"brix_offset": 99}, {"tracker": "moromi"}),
                         {"tracker": "moromi", "brix_offset": 5.0, "abv_offset": 0.0})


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

    def test_measurements_and_analysis(self):
        import brewing
        brewing.init(self.tmp.name, temps=lambda dev, t0, t1: [(t0 + 3600, 14.5)],
                     devices=lambda: ["moromi", "koji"])
        b = self.c.post("/api/batches", json={"name": "261107"}).get_json()
        bid = b["id"]
        self.assertEqual(b["settings"]["tracker"], "moromi")
        ev = events_261107()[0]
        body = {k: ev[k] for k in ("ts", "kind", "data")}
        self.assertEqual(self.c.post(f"/api/batches/{bid}/events", json=body).status_code, 409)
        self.c.post(f"/api/batches/{bid}/start", json={"ts": START})

        r = self.c.post(f"/api/batches/{bid}/events", json={"kind": "measurement", "data": {}})
        self.assertEqual(r.status_code, 400)
        ids = [self.c.post(f"/api/batches/{bid}/events",
                           json={k: e[k] for k in ("ts", "kind", "data")}).get_json()["id"]
               for e in events_261107()]
        self.c.post(f"/api/batches/{bid}/events", json={"kind": "note", "note": "stirred", "ts": START})

        a = self.c.get(f"/api/batches/{bid}/analysis").get_json()
        self.assertEqual(len(a["rows"]), 6)
        self.assertEqual(a["notes"][0]["note"], "stirred")
        self.assertEqual(a["temp_source"], "tracker")
        self.assertAlmostEqual(a["forecast"]["linear"]["end_day"]["value"], 22.91745383371628, places=9)

        r = self.c.put(f"/api/batches/{bid}/events/{ids[0]}", json={"excluded": True}).get_json()
        self.assertTrue(r["excluded"])
        self.assertEqual(r["data"]["brix"], 14.9)                  # untouched fields stay
        p = self.c.post(f"/api/batches/{bid}/preview", json={"ts": ts(2026, 12, 5),
                        "data": {"sg": 0.9995, "brix": 11}}).get_json()
        self.assertEqual(p["baume"], -0.07)
        self.c.delete(f"/api/batches/{bid}/events/{ids[1]}")
        self.assertEqual(len(self.c.get(f"/api/batches/{bid}/events").get_json()), 6)

        b = self.c.put(f"/api/batches/{bid}", json={"settings": {"tracker": "", "abv_offset": 0.4}}).get_json()
        self.assertEqual(b["settings"], {"tracker": "", "brix_offset": 0.0, "abv_offset": 0.4})
        a = self.c.get(f"/api/batches/{bid}/analysis").get_json()
        self.assertIsNone(a["temp_source"])
        self.assertAlmostEqual(a["rows"][-1]["abv"], EXPECTED[5][4] + 0.4, places=9)

    def test_instruments(self):
        i = self.c.get("/api/brewing/instruments").get_json()
        self.assertEqual(i, {"brix_offset": 0.0, "abv_offset": 0.0, "flasks": []})
        i = self.c.put("/api/brewing/instruments", json={
            "abv_offset": "0.4", "flasks": [{"name": "Pyk 10 ml", "empty_g": 16.845, "water_g": "27.15"},
                                            {"name": ""}, {"name": "Pyk 10 ml"}]}).get_json()
        self.assertEqual(i["flasks"], [{"name": "Pyk 10 ml", "empty_g": 16.845, "water_g": 27.15}])
        b = self.c.post("/api/batches", json={}).get_json()
        self.assertEqual(b["settings"]["abv_offset"], 0.4)           # default for new batches

    def test_schema_1_database_is_migrated(self):
        import brewing
        path = os.path.join(self.tmp.name, "brewing.db")
        os.remove(path)
        c = sqlite3.connect(path)
        c.executescript("""CREATE TABLE batches (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
            template_id INTEGER, status TEXT NOT NULL DEFAULT 'planned', plan TEXT NOT NULL, frozen TEXT,
            created REAL NOT NULL, updated REAL NOT NULL, started REAL, finished REAL);
            INSERT INTO batches (name, plan, created, updated) VALUES ('old', '{}', 1, 1);""")
        c.commit(); c.close()
        brewing.init(self.tmp.name)
        b = self.c.get("/api/batches/1").get_json()
        self.assertEqual(b["settings"]["tracker"], "")

    def test_calc(self):
        r = self.c.post("/api/sake/calc", json={"plan": {"size": {"mode": "rice", "rice_g": 1000}}})
        self.assertAlmostEqual(r.get_json()["amounts"]["water_ml"], 1300)


if __name__ == "__main__":
    unittest.main()
