"""Tests for sake/finishing.py: steps after pressing (checks, volume along
the way, bottles) and analyses of the finished sake (measured or computed
values), and both through the batch API."""

import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

from sake import batch as B            # noqa: E402
from sake import finishing as FN       # noqa: E402

try:
    import flask
except ImportError:                     # the API test needs Flask
    flask = None

H = 3600.0


def ev(i, ts, kind, data, note=""):
    return {"id": i, "ts": ts, "kind": kind, "data": B.clean_data(kind, data), "note": note}


class Steps(unittest.TestCase):
    def test_clean_and_check(self):
        d = B.clean_data("step", {"step": "x", "volume_l": "-3", "method": " paper ", "bottles": [{"size_ml": 720, "count": 2}]})
        self.assertEqual(d, {"step": "other", "volume_l": 0.0, "method": "paper"})     # bottles only for bottling
        self.assertEqual(B.check_event("step", d, ""), "name the step")
        d = B.clean_data("step", {"step": "bottling", "bottles": [{"size_ml": 720, "count": 0}, {"size_ml": "x"}]})
        self.assertEqual(B.check_event("step", d, ""), "enter the bottles or the volume bottled")
        d = B.clean_data("step", {"step": "hiire", "temp_c": "65", "hold_min": 2, "lot": "A1"})
        self.assertEqual(d, {"step": "hiire", "temp_c": 65.0, "hold_min": 2.0, "lot": "A1"})
        self.assertIsNone(B.check_event("step", d, ""))

    def test_volume_along_the_way(self):
        evs = [ev(1, 0, "press", {"volume_l": 20, "abv": 18}),
               ev(2, 1 * H, "step", {"step": "oribiki", "volume_l": 19}),
               ev(3, 2 * H, "dilution", {"water_ml": 2000, "target_abv": 16}),
               ev(4, 3 * H, "step", {"step": "hiire", "temp_c": 65, "hold_min": 2}),
               ev(5, 4 * H, "step", {"step": "bottling", "bottles": [{"size_ml": 720, "count": 12},
                                                                     {"size_ml": 1800, "count": 1}], "lot": "261107-1"}),
               ev(6, 5 * H, "step", {"step": "bottling", "volume_l": 1.5})]
        s = FN.summary(evs)
        self.assertEqual([(x["kind"], x["label"]) for x in s["steps"]],
                         [("press", "Press"), ("step", "Racking"), ("dilution", "Dilution"), ("step", "Pasteurisation"),
                          ("step", "Bottling"), ("step", "Bottling")])
        tank = [None if x["tank_l"] is None else round(x["tank_l"], 2) for x in s["steps"]]
        self.assertEqual(tank, [20.0, 19.0, 21.0, 21.0, 10.56, 9.06])
        self.assertEqual([None if x["change_l"] is None else round(x["change_l"], 2) for x in s["steps"]],
                         [None, -1.0, 2.0, 0.0, -10.44, -1.5])
        self.assertEqual((round(s["bottled_l"], 2), round(s["tank_l"], 2), s["pressed_ts"]), (11.94, 9.06, 0))
        self.assertEqual(s["bottles"], [{"size_ml": 720.0, "count": 12}, {"size_ml": 1800.0, "count": 1}])
        self.assertIsNone(FN.summary([ev(1, 0, "step", {"step": "hiire"})])["steps"][0]["tank_l"])   # before pressing


class Analyses(unittest.TestCase):
    def test_measured_and_computed(self):
        self.assertEqual(B.check_event("analysis", B.clean_data("analysis", {"sample": "genshu", "temp_c": 15}), ""),
                         "enter at least one value")
        d = B.clean_data("analysis", {"sample": "nope", "abv": "16.5", "smv": 4, "acidity": 1.6})
        self.assertEqual(d, {"abv": 16.5, "smv": 4.0, "acidity": 1.6})
        r = FN.analysis_row({"id": 1, "ts": 5, "data": d})
        self.assertEqual((r["abv"], r["abv_source"], r["smv"], r["smv_source"], r["baume"], r["density_by"], r["abv_by"]),
                         (16.5, "measured", 4.0, "measured", -0.4, "smv", "measured"))
        self.assertAlmostEqual(r["sg"], 1443 / 1447)              # the SMV reading gives the SG
        r = FN.analysis_row({"id": 2, "ts": 6, "data": B.clean_data("analysis", {"brix": 8.0, "sg": 0.995})},
                            brix_offset=0.2, abv_offset=0.5)
        self.assertEqual((r["smv"], r["smv_source"], r["baume"], r["abv_source"]), (7.3, "calculated", -0.73, "calculated"))
        from sake import analysis as A
        self.assertEqual(r["abv"], round(A.abv_from_brix_sg(8.2, 0.995) + 0.5, 1))
        r = FN.analysis_row({"id": 3, "ts": 7, "data": {"flask_empty_g": 20.0, "flask_water_g": 70.0, "flask_sample_g": 69.75}})
        self.assertAlmostEqual(r["sg"], 0.995)
        s = FN.summary([{"id": 1, "ts": 5, "kind": "analysis", "data": d},
                        {"id": 2, "ts": 9, "kind": "analysis", "data": {"acidity": 1.7, "ph": 4.2}}])
        self.assertEqual({k: v["value"] for k, v in s["latest"].items() if k != "sg"},
                         {"abv": 16.5, "smv": 4.0, "baume": -0.4, "acidity": 1.7, "ph": 4.2})


@unittest.skipIf(flask is None, "Flask not installed")
class Api(unittest.TestCase):
    def test_steps_and_analyses_of_a_batch(self):
        import brewing
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        brewing.init(tmp.name)
        app = flask.Flask(__name__)
        app.register_blueprint(brewing.bp)
        c = app.test_client()
        bid = c.post("/api/batches", json={"name": "b", "template_id": 1}).get_json()["id"]
        r = c.post(f"/api/batches/{bid}/events", json={"ts": 10, "kind": "analysis", "data": {"abv": 17}})
        self.assertEqual(r.status_code, 409)                              # not before the start
        c.post(f"/api/batches/{bid}/start", json={"ts": 1_000_000})
        post = lambda ts, kind, data: c.post(f"/api/batches/{bid}/events", json={"ts": ts, "kind": kind, "data": data})
        post(1_000_000 + 86400, "measurement", {"brix": 14, "sg": 1.04})
        post(1_000_000 + 30 * 86400, "press", {"volume_l": 10, "abv": 18})
        self.assertEqual(post(1_000_000 + 31 * 86400, "step", {"step": "other"}).status_code, 400)
        post(1_000_000 + 31 * 86400, "step", {"step": "oribiki", "volume_l": 9.5})
        post(1_000_000 + 32 * 86400, "analysis", {"sample": "genshu", "brix": 8, "sg": 0.996, "acidity": 1.8})
        a = c.get(f"/api/batches/{bid}/analysis").get_json()
        self.assertEqual(len(a["rows"]), 1)                               # analyses stay out of the moromi course
        f = a["finishing"]
        self.assertEqual((f["tank_l"], [x["label"] for x in f["steps"]]), (9.5, ["Press", "Racking"]))
        self.assertEqual((f["analyses"][0]["sample"], f["analyses"][0]["smv_source"], f["latest"]["acidity"]["value"]),
                         ("genshu", "calculated", 1.8))
        from sake import export as X
        sh = dict(X.sheets(c.get(f"/api/batches/{bid}").get_json(), a, [], {"tasks": [], "anchors": []}, []))
        rows = sh["After pressing"]
        self.assertEqual([r[1] for r in rows[1:3]], ["Pressing", "Racking"])
        self.assertEqual(rows[-1][1:8], ["genshu", 12.9, "Brix + SG", None, 5.8, "calculated", "SG"])
        x = c.get(f"/api/batches/{bid}/export.xlsx")
        self.assertEqual(x.status_code, 200)


if __name__ == "__main__":
    unittest.main()
