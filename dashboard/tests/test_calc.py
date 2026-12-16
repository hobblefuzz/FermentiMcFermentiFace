"""Tests for sake/calc.py: titration to san-do, the quick analysis, blending
(solving open volumes for targets), and the acids in moromi measurements and
sake analyses (ml kept with the setup, san-do stored)."""

import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

from sake import batch as B            # noqa: E402
from sake import calc as C             # noqa: E402

try:
    import flask
except ImportError:
    flask = None


class Titration(unittest.TestCase):
    def test_san_do(self):
        self.assertEqual(C.san_do(1.6), 1.6)                              # 10 ml, 0.1 N: ml = san-do
        self.assertEqual(C.san_do(0.8, sample_ml=5), 1.6)
        self.assertEqual(C.san_do(3.2, naoh_n=0.05), 1.6)
        self.assertEqual(C.titration({"sample_ml": "x", "naoh_n": -1}), {"sample_ml": 10.0, "naoh_n": 0.1})

    def test_events(self):
        d = B.clean_data("measurement", {"brix": 9, "acid_ml": 0.9, "titr_sample_ml": 5, "acidity": 7, "amino": 1.1})
        self.assertEqual((d["acidity"], d["acid_ml"], d["titr_sample_ml"], d["titr_naoh_n"], d["amino"]), (1.8, 0.9, 5.0, 0.1, 1.1))
        d = B.clean_data("measurement", {"acidity": 1.5})                 # san-do entered directly
        self.assertEqual(d, {"acidity": 1.5})
        d = B.clean_data("analysis", {"amino_ml": 2.4, "titr_naoh_n": 0.05})
        self.assertEqual((d["amino"], d["titr_sample_ml"]), (1.2, 10.0))
        self.assertIsNone(B.check_event("analysis", d, ""))


class Quick(unittest.TestCase):
    def test_sg_brix(self):
        r = C.quick({"brix": 9.6, "sg": 0.997, "acid_ml": 1.6})
        self.assertEqual((r["sg_source"], r["baume"], r["smv"], r["abv"], r["abv_source"]),
                         ("measured", -0.43, 4.3, 15.2, "from Brix and SG"))
        self.assertEqual((r["acidity"], r["hints"]), (1.6, []))
        self.assertIsNotNone(r["orig_extract"])

    def test_pycnometer_smv_offsets(self):
        r = C.quick({"brix": 9.6, "flask_empty_g": 30, "flask_water_g": 80, "flask_sample_g": 79.85, "abv_offset": 0.5})
        self.assertEqual((r["sg_source"], round(r["sg"], 4), r["abv"]), ("pycnometer", 0.997, 15.7))
        r = C.quick({"smv": 5})
        self.assertEqual((r["sg_source"], r["baume"], r["abv"]), ("from the SMV", -0.5, None))
        self.assertTrue(r["hints"])
        self.assertTrue(C.quick({})["hints"])


class Blend(unittest.TestCase):
    def test_mix(self):
        r = C.blend([{"name": "A", "volume_l": 2, "abv": 16, "smv": -20, "acidity": 1.4},
                     {"name": "B", "volume_l": 2, "abv": 18, "smv": 40, "acidity": 1.8}])
        m = r["mix"]
        self.assertEqual((m["volume_l"], m["abv"], m["acidity"], m["amino"]), (4, 17.0, 1.6, None))
        self.assertEqual(m["smv"], 9.4)                                   # through the SG, not the plain mean (10)

    def test_water_to_target_abv(self):
        r = C.blend([{"name": "Genshu", "volume_l": 3, "abv": 18.5, "smv": 3}, {"water": True}], {"abv": 15.5})
        self.assertEqual((r["problems"], r["solved"]), ([], [1]))
        self.assertAlmostEqual(r["components"][1]["volume_l"], 3 * 18.5 / 15.5 - 3, places=3)
        self.assertEqual(r["mix"]["abv"], 15.5)

    def test_two_open(self):
        r = C.blend([{"name": "A", "abv": 17, "smv": -4}, {"name": "B", "abv": 18, "smv": 8}], {"smv": 2, "volume_l": 5})
        a, b = (c["volume_l"] for c in r["components"])
        self.assertAlmostEqual(a + b, 5, places=3)
        self.assertEqual(r["mix"]["smv"], 2.0)

    def test_problems(self):
        p = lambda comps, t: C.blend(comps, t)["problems"]
        self.assertIn("negative", p([{"name": "A", "abv": 17}, {"name": "B", "volume_l": 1, "abv": 18}], {"abv": 19})[0])
        self.assertIn("1 amount open", p([{"name": "A", "abv": 17}, {"volume_l": 1, "abv": 16}], {})[0])
        self.assertIn("at most two", p([{}, {}, {}], {"abv": 15})[0])
        self.assertIn("ABV missing for B", p([{"name": "A", "abv": 17}, {"name": "B", "volume_l": 1}], {"abv": 16})[0])
        self.assertIn("cannot be met", p([{"name": "A", "abv": 17}, {"name": "B", "abv": 17}], {"abv": 16, "volume_l": 3})[0])


@unittest.skipIf(flask is None, "Flask not installed")
class Api(unittest.TestCase):
    def test_routes(self):
        import brewing
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        brewing.init(tmp.name)
        app = flask.Flask(__name__)
        app.register_blueprint(brewing.bp)
        c = app.test_client()
        ins = c.get("/api/brewing/instruments").get_json()
        self.assertEqual(ins["titration"], {"sample_ml": 10.0, "naoh_n": 0.1})
        ins["titration"] = {"sample_ml": "5", "naoh_n": "0.1"}
        self.assertEqual(c.put("/api/brewing/instruments", json=ins).get_json()["titration"]["sample_ml"], 5.0)
        self.assertEqual(c.post("/api/calc/quick", json={"sg": 0.997}).get_json()["smv"], 4.3)
        r = c.post("/api/calc/blend", json={"components": [{"volume_l": 1, "abv": 18}, {"water": True}],
                                             "targets": {"abv": 15}}).get_json()
        self.assertEqual(r["mix"]["abv"], 15.0)
        self.assertEqual(c.get("/api/calc/sources").get_json(), [])
        bid = c.post("/api/batches", json={"name": "b", "template_id": 1}).get_json()["id"]
        c.post(f"/api/batches/{bid}/start", json={"ts": 1_000_000})
        for ev in ({"kind": "press", "data": {"volume_l": 3.2}}, {"kind": "analysis", "data": {"abv": 18.2, "smv": 2, "acid_ml": 0.8,
                                                                                               "titr_sample_ml": 5}}):
            self.assertEqual(c.post(f"/api/batches/{bid}/events", json={"ts": 1_000_000 + 30 * 86400, **ev}).status_code, 200)
        s = c.get("/api/calc/sources").get_json()
        self.assertEqual((s[0]["name"], s[0]["tank_l"], s[0]["latest"]["abv"]["value"], s[0]["latest"]["acidity"]["value"]),
                         ("b", 3.2, 18.2, 1.6))


if __name__ == "__main__":
    unittest.main()
