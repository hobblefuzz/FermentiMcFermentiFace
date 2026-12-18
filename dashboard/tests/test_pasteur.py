"""Tests for sake/pasteur.py (PU by the z-value model) against the values of
the user's sheet, and for the lab API (lab_api.py) and the hiire step."""

import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

from sake import pasteur as P     # noqa: E402

try:
    import flask
except ImportError:
    flask = None

SHEET = [{"name": "Heat", "t_start": 50, "t_end": 66, "rate": 1.33},
         {"name": "Cool", "t_start": 64, "t_end": 57, "rate": 1.82},
         {"name": "Cool", "t_start": 57, "t_end": 50, "rate": 2}]


class Pasteur(unittest.TestCase):
    def test_model_and_sheet(self):
        m = P.model()
        self.assertAlmostEqual(1 / P.rate(60, m), 0.9911)
        self.assertAlmostEqual(1 / P.rate(50, m), 27.33949943, places=6)         # sheet "Referenz" A5
        self.assertAlmostEqual(P.rate(70, m), 27.83271716, places=6)
        r = P.phases(SHEET, m)
        self.assertEqual([round(x["pu"], 6) for x in r["rows"]], [16.65317, 5.681629, 0.507041])   # sheet G12:G14
        self.assertAlmostEqual(r["pu"], 22.84184031, places=6)                  # G17
        self.assertAlmostEqual(r["minutes"], 19.37622903, places=6)             # F17
        self.assertEqual(r["peak"], 66)
        self.assertAlmostEqual(r["curve"][-1][2], r["pu"])
        self.assertEqual(r["curve"][0], [0.0, 50, 0.0])
        e = P.estimate({"target": 25, "lower": 50, "peak": 66, "heat_rate": 0.7, "cool_rate": 1.5}, m)
        self.assertAlmostEqual(e["pu_heat"], 31.64102362, places=6)             # B27
        self.assertAlmostEqual(e["pu_cool"], 14.76581102, places=6)             # B28
        self.assertEqual(e["hold"], 0.0)                                         # ramps give enough
        e = P.estimate({"peak": 62, "heat_rate": 1, "cool_rate": 2}, m)
        self.assertGreater(e["hold"], 0)
        self.assertAlmostEqual(e["pu_ramps"] + e["hold"] * P.rate(62, m), 25.0)
        self.assertEqual(P.estimate({"peak": 45, "heat_rate": 1, "cool_rate": 1}, m)["problem"],
                         "the peak must lie above the lower bound")
        self.assertEqual(P.model({"z": 0, "t_ref": "x", "target_pu": 30})["z"], 6.9412)
        self.assertEqual(P.model({"target_pu": 30})["target_pu"], 30)
        self.assertEqual([round(t["t"]) for t in P.table(m)][:2], [50, 51])

    def test_phases_and_readings(self):
        m = P.model()
        r = P.phases([{"t_start": 60, "hold": 10}, {"t_start": 60, "t_end": 65, "hold": 5}, {"t_start": 60, "t_end": 70},
                      {"t_start": 60, "t_end": 60}, {"t_end": 60}], m)
        self.assertAlmostEqual(r["rows"][0]["pu"], 10 / 0.9911)
        self.assertEqual(r["rows"][1]["problem"], "a hold keeps one temperature: end = start")
        self.assertEqual([x["problem"] for x in r["rows"][2:]],
                         ["rate missing (°C per minute)", "same start and end: enter the hold time",
                          "start temperature missing"])
        # readings along the sheet's phases give the same PU (linear in between)
        t1 = 16 / 1.33
        t2 = t1 + 7 / 1.82
        x = P.readings([[0, 50], [t1, 66], [t1, 64], [t2, 57], [t2 + 3.5, 50]], m)
        self.assertAlmostEqual(x["pu"], P.ramp_pu(50, 66, t1, m) + P.ramp_pu(64, 57, t2 - t1, m) + P.ramp_pu(57, 50, 3.5, m))
        self.assertEqual(x["peak"], 66)
        h = P.readings([[0, 40], [10, 60], [20, 60], [30, 40]], m)
        self.assertAlmostEqual(h["above_lower"], 20.0)                           # 5 + 10 + 5 minutes at 50 °C or more
        self.assertAlmostEqual(h["pu"], 2 * P.ramp_pu(40, 60, 10, m) + 10 * P.rate(60, m))
        self.assertEqual(P.readings([[0, 50]], m)["problem"], "at least two readings")
        run = P.clean_run({"mode": "readings", "readings": [[5, 60], [0, 50], ["x", 1]], "source": {"kind": "tracker", "device": "moromi"}})
        self.assertEqual(run["readings"], [[0, 50], [5, 60]])
        self.assertEqual(run["source"]["device"], "moromi")
        self.assertFalse(run["result"]["reached"])
        run = P.clean_run({"phases": SHEET, "model": {"target_pu": 20}})
        self.assertTrue(run["result"]["reached"])
        self.assertEqual(run["mode"], "phases")

    @unittest.skipIf(flask is None, "Flask not installed")
    def test_api(self):
        import brewing
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        brewing.init(tmp.name)
        app = flask.Flask(__name__)
        app.register_blueprint(brewing.bp)
        c = app.test_client()
        self.assertEqual(c.get("/api/lab/pasteur/model").get_json()["z"], 6.9412)
        self.assertEqual(c.put("/api/lab/pasteur/model", json={"target_pu": 30}).get_json()["target_pu"], 30)
        r = c.post("/api/lab/pasteur/calc", json={"phases": SHEET, "estimate": {"peak": 66, "heat_rate": 0.7, "cool_rate": 1.5}}).get_json()
        self.assertAlmostEqual(r["run"]["pu"], 22.84184031, places=6)
        self.assertEqual((r["model"]["target_pu"], r["reached"], len(r["table"])), (30, False, 21))
        self.assertEqual(c.put("/api/lab/pasteur/model", json={"reset": True}).get_json()["target_pu"], 25)
        self.assertEqual(c.post("/api/lab/records", json={"kind": "pasteurisation", "data": {"phases": []}}).status_code, 400)
        self.assertEqual(c.post("/api/lab/records", json={"kind": "nope", "data": {}}).status_code, 400)
        rec = c.post("/api/lab/records", json={"kind": "pasteurisation", "ts": 1000, "name": "Test",
                                               "data": {"phases": SHEET}}).get_json()
        self.assertAlmostEqual(rec["summary"]["pu"], 22.84184031, places=6)
        self.assertIsNone(rec["batch_id"])
        bid = c.post("/api/batches", json={"name": "B", "template_id": 1}).get_json()["id"]
        r = c.put(f"/api/lab/records/{rec['id']}", json={"batch_id": bid, "note": "n"}).get_json()
        self.assertEqual((r["batch"], r["note"], r["name"]), ("B", "n", "Test"))
        self.assertEqual(c.put(f"/api/lab/records/{rec['id']}", json={"batch_id": 999}).status_code, 400)
        lst = c.get("/api/lab/records?kind=pasteurisation").get_json()
        self.assertEqual([x["id"] for x in lst], [rec["id"]])
        self.assertEqual(c.get(f"/api/lab/records?batch={bid}").get_json()[0]["id"], rec["id"])
        self.assertEqual(c.delete(f"/api/lab/records/{rec['id']}").get_json(), {"ok": True})
        self.assertEqual(c.get("/api/lab/records").get_json(), [])
        self.assertEqual(c.get(f"/api/lab/records/{rec['id']}").status_code, 404)
        # the hiire step keeps the run; other steps do not
        c.post(f"/api/batches/{bid}/start", json={"ts": 1_000_000})
        e = c.post(f"/api/batches/{bid}/events", json={"ts": 1_000_000 + 40 * 86400, "kind": "step",
                                                       "data": {"step": "hiire", "temp_c": 66, "pu": {"phases": SHEET}}}).get_json()
        self.assertAlmostEqual(e["data"]["pu"]["result"]["pu"], 22.84184031, places=6)
        e = c.post(f"/api/batches/{bid}/events", json={"ts": 1_000_000 + 41 * 86400, "kind": "step",
                                                       "data": {"step": "oribiki", "pu": {"phases": SHEET}}}).get_json()
        self.assertNotIn("pu", e["data"])


if __name__ == "__main__":
    unittest.main()
