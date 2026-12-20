"""Tests for the ways of measuring (sake/analysis.py): the density by a
pycnometer, SG or a Japanese hydrometer, the ABV from Brix + SG or measured
directly; the other ABV as a comparison, a change of ways marked (with the
reference note between the Japanese 15/4 hydrometers and room temperature),
no stall / fast alarm across it, the batch warning, the ABV offset from
measurements with both, old entries without ways, the API."""

import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)

from sake import analysis as A, batch as B, finishing as FN  # noqa: E402

try:
    import flask
except ImportError:
    flask = None

DAY = 86400.0
S0 = A.Settings(start_ts=0.0, tomezoe_ts=0.0, water_l=10.0, rice_kg=5.0)


def m(day, d, **kw):
    return A.Measurement.of(day * DAY, d, **kw)


class Conversions(unittest.TestCase):
    def test_hydrometer_readings_give_the_sg(self):
        self.assertAlmostEqual(A.baume(A.sg_from_baume(3.12)), 3.12)
        self.assertAlmostEqual(A.smv(A.sg_from_smv(-31.0)), -31.0)
        self.assertAlmostEqual(A.baume(A.sg_from_smv(4.0)), -0.4)
        self.assertAlmostEqual(A.sg_from_smv(0), 1.0)
        self.assertEqual(m(1, {"baume": 99.0}).specific_gravity(), None)      # out of range: nothing

    def test_old_entries_get_their_way_from_the_readings(self):
        self.assertEqual(m(1, {"sg": 1.02, "brix": 14}).density_method(), "sg")
        self.assertEqual(m(1, {"flask_empty_g": 20, "flask_water_g": 70, "flask_sample_g": 71}).density_method(), "flask")
        self.assertEqual(m(1, {"smv": 4}).density_method(), "smv")
        self.assertEqual(m(1, {"brix": 14}).density_method(), None)
        # a chosen way without its reading: the reading there is
        self.assertEqual(m(1, {"density_by": "baume", "sg": 1.02}).density_method(), "sg")
        rows = A.evaluate([m(1, {"sg": 1.02, "brix": 14})], S0)
        self.assertEqual((rows[0].density_by, rows[0].abv_by, rows[0].abv_alt), ("sg", "brix_sg", None))
        r = FN.analysis_row({"id": 1, "ts": 5, "data": {"abv": 16.5, "smv": 4}})
        self.assertEqual((r["abv_by"], r["density_by"], r["abv_source"]), ("measured", "smv", "measured"))


class AbvChoice(unittest.TestCase):
    def test_the_way_chosen_counts_the_other_is_a_comparison(self):
        calc = A.evaluate([m(1, {"sg": 1.02, "brix": 14})], S0)[0].abv
        d = {"sg": 1.02, "brix": 14, "abv": 6.0, "abv_factor": 2, "abv_method": "ebulliometer"}
        r = A.evaluate([m(1, {**d, "abv_by": "measured"})], S0)[0]
        self.assertEqual((r.abv, r.abv_by, r.abv_alt, r.abv_alt_by), (12.0, "ebulliometer", calc, "brix_sg"))
        self.assertIsNotNone(r.extract)                        # SG + the measured ABV
        r = A.evaluate([m(1, {**d, "abv_by": "brix_sg"})], S0)[0]
        self.assertEqual((r.abv, r.abv_by, r.abv_alt, r.abv_alt_by), (calc, "brix_sg", 12.0, "ebulliometer"))
        # the way chosen has no value: the other one counts
        r = A.evaluate([m(1, {"abv": 12.0, "abv_method": "lab", "abv_by": "brix_sg"})], S0)[0]
        self.assertEqual((r.abv, r.abv_by, r.sg, r.extract), (12.0, "lab", None, None))
        r = A.evaluate([m(1, {"abv": 12.0, "abv_method": "other", "abv_name": "Alcolyzer"})], S0)[0]
        self.assertEqual((r.abv_by, r.abv_name, A.way_label("abv", r.abv_by, r.abv_name)),
                         ("other", "Alcolyzer", "Other (Alcolyzer)"))

    def test_offsets_act_on_the_formula_only(self):
        s = A.Settings(**{**S0.__dict__, "abv_offset": 1.0, "brix_offset": 0.5})
        r = A.evaluate([m(1, {"sg": 1.02, "brix": 14, "abv": 12.0, "abv_method": "meter"})], s)[0]
        self.assertEqual(r.abv, 12.0)
        self.assertEqual(r.abv_alt, round(A.abv_from_brix_sg(14.5, 1.02) + 1.0, 1))

    def test_offset_from_measurements_with_both(self):
        self.assertIsNone(A.abv_check([], 0.0))
        c = A.abv_check([(12.0, 11.5), (13.0, 12.7)], 0.2)
        self.assertEqual((c["n"], c["diff"], c["offset"], c["current"]), (2, 0.4, 0.6, 0.2))
        rows = A.evaluate([m(1, {"sg": 1.02, "brix": 14, "abv": 9.0, "abv_method": "ebulliometer"}),
                           m(2, {"sg": 1.01, "brix": 13}),
                           m(3, {"sg": 1.00, "brix": 12, "abv": 99.0, "abv_method": "lab"}, excluded=True)], S0)
        pairs = B._abv_pairs(rows, [{"abv": 15.0, "abv_by": "brix_sg", "abv_alt": 15.5, "abv_alt_by": "lab"},
                                    {"abv": 15.0, "abv_by": "lab", "abv_alt": None, "abv_alt_by": None}])
        self.assertEqual(pairs, [(9.0, rows[0].abv_alt), (15.5, 15.0)])


class Changes(unittest.TestCase):
    def test_a_change_is_marked_and_no_alarm_comes_from_it(self):
        s = A.Settings(**{**S0.__dict__, "stall_below": 0.2, "fast_above": 0.7})
        flask = {"flask_empty_g": 20.0, "flask_water_g": 70.0}
        rows = A.evaluate([m(1, {**flask, "flask_sample_g": 71.5, "brix": 18}),
                           m(2, {**flask, "flask_sample_g": 71.3, "brix": 17}),
                           m(3, {"baume": 2.5, "density_by": "baume", "brix": 16}),      # a drop of > 0.7 Bé
                           m(4, {"baume": 2.45, "density_by": "baume", "brix": 15.5})], s)
        self.assertEqual([bool(r.method_change) for r in rows], [False, False, True, False])
        c = rows[2].method_change["density"]
        self.assertEqual((c["from"], c["to"], c["basis"]), ("flask", "baume", True))
        self.assertEqual(c["to_label"], "Baumé hydrometer (15 °C)")
        self.assertGreater(rows[2].delta_be, 0.7)
        self.assertIsNone(rows[2].rate)                       # not "fast": measured another way
        self.assertEqual(rows[3].rate, "stall")               # same way again: the alarm is back
        w = B.method_warnings(rows)
        self.assertEqual([c for c, _ in w], ["method_density"])
        self.assertIn("moromi day 4", w[0][1])            # Tomezoe on day 0 = moromi day 1
        self.assertIn("Pycnometer → Baumé hydrometer (15 °C)", w[0][1])
        self.assertIn("15/4 °C vs. room temperature", w[0][1])

    def test_excluded_and_abv_changes(self):
        rows = A.evaluate([m(1, {"sg": 1.03, "brix": 18}),
                           m(2, {"smv": -20, "brix": 17}, excluded=True),
                           m(3, {"sg": 1.02, "brix": 16}),
                           m(4, {"sg": 1.01, "abv": 14.0, "abv_method": "other", "abv_name": "A"}),
                           m(5, {"sg": 1.01, "abv": 14.5, "abv_method": "other", "abv_name": "a "}),
                           m(6, {"sg": 1.01, "abv": 15.0, "abv_method": "other", "abv_name": "B"})], S0)
        self.assertTrue(rows[1].method_change["density"])     # marked against the last valid one …
        self.assertIsNone(rows[2].method_change)              # … but it is not the reference for the next
        self.assertEqual(rows[3].method_change["abv"]["to_label"], "Other (A)")
        self.assertIsNone(rows[4].method_change)              # the same name (case, spaces)
        self.assertEqual(rows[5].method_change["abv"]["from_label"], "Other (a )")
        w = dict(B.method_warnings(rows))
        self.assertEqual(list(w), ["method_abv"])             # the excluded density change does not warn
        self.assertIn("2 changes", w["method_abv"])
        self.assertNotIn("15/4", w["method_abv"])
        sg_rows = A.evaluate([m(1, {"sg": 1.03}), m(2, {"flask_empty_g": 20, "flask_water_g": 70, "flask_sample_g": 71})], S0)
        self.assertFalse(sg_rows[1].method_change["density"]["basis"])    # both at room temperature

    def test_quiet_for_push(self):
        import notify
        self.assertTrue({"method_density", "method_abv"} <= notify.QUIET_CODES)


class Cleaning(unittest.TestCase):
    def test_clean_and_check(self):
        d = B.clean_data("measurement", {"brix": "14", "baume": "3.5", "density_by": "baume", "abv_by": "measured",
                                         "abv": 6, "abv_factor": 2, "abv_method": "nope", "abv_name": "x", "junk": 1})
        self.assertEqual(d, {"brix": 14.0, "baume": 3.5, "abv": 6.0, "density_by": "baume", "abv_by": "measured",
                             "abv_factor": 2.0})
        self.assertIsNone(B.check_event("measurement", d, ""))
        d = B.clean_data("measurement", {"abv_method": "other", "abv_name": "Alcolyzer", "abv_factor": 1, "density_by": "sg"})
        self.assertEqual(d, {"abv_method": "other", "abv_name": "Alcolyzer", "density_by": "sg"})
        self.assertEqual(B.check_event("measurement", d, ""), "enter at least one reading")
        self.assertIn("Baumé reading", B.check_event("measurement", B.clean_data("measurement", {"baume": 60}), ""))
        self.assertIn("dilution factor", B.check_event("measurement", B.clean_data("measurement", {"abv": 6, "abv_factor": 0.5}), ""))
        a = B.clean_data("analysis", {"baume": 1.2, "density_by": "baume", "abv": 15.5, "abv_method": "distillation"})
        self.assertEqual(a, {"baume": 1.2, "abv": 15.5, "density_by": "baume", "abv_method": "distillation"})
        self.assertIsNone(B.check_event("analysis", a, ""))
        self.assertIn("ABV", B.check_event("analysis", B.clean_data("analysis", {"abv": 120}), ""))


@unittest.skipIf(flask is None, "Flask not installed")
class Api(unittest.TestCase):
    def setUp(self):
        from test_auth import make_app
        self.tmp = tempfile.TemporaryDirectory()
        self.c = make_app(self.tmp.name).test_client()
        tid = self.c.get("/api/templates").get_json()[0]["id"]
        self.bid = self.c.post("/api/batches", json={"name": "W1", "template_id": tid}).get_json()["id"]
        self.assertEqual(self.c.post(f"/api/batches/{self.bid}/start", json={}).status_code, 200)

    def tearDown(self):
        self.tmp.cleanup()

    def test_instruments_and_a_batch(self):
        ins = self.c.get("/api/brewing/instruments").get_json()
        self.assertEqual(ins["ways"], {"density_by": "flask", "abv_by": "brix_sg", "abv_method": "ebulliometer"})
        self.assertEqual(ins["way_labels"]["jp"], ["baume", "smv"])
        ins["ways"] = {"density_by": "smv", "abv_by": "measured", "abv_method": "nope"}
        out = self.c.put("/api/brewing/instruments", json=ins).get_json()
        self.assertEqual(out["ways"], {"density_by": "smv", "abv_by": "measured", "abv_method": "ebulliometer"})
        b = self.bid
        import time
        t = time.time()
        for i, d in enumerate([{"sg": 1.03, "brix": 18},
                               {"sg": 1.02, "brix": 17, "abv": 9.0, "abv_method": "ebulliometer", "abv_by": "brix_sg"},
                               {"baume": 1.5, "density_by": "baume", "brix": 16, "abv_by": "brix_sg"}]):
            r = self.c.post(f"/api/batches/{b}/events", json={"ts": t - (3 - i) * DAY, "kind": "measurement", "data": d})
            self.assertEqual(r.status_code, 200, r.get_json())
        a = self.c.get(f"/api/batches/{b}/analysis").get_json()
        self.assertEqual([r["density_by"] for r in a["rows"]], ["sg", "sg", "baume"])
        self.assertEqual(a["rows"][1]["abv_alt"], 9.0)
        self.assertEqual(a["abv_check"]["n"], 1)
        self.assertIn("method_density", a["warning_codes"])
        p = self.c.post(f"/api/batches/{b}/preview", json={"ts": t, "kind": "measurement",
                                                           "data": {"smv": -10, "density_by": "smv"}}).get_json()
        self.assertEqual(p["method_change"]["density"]["from"], "baume")
        self.assertFalse(p["method_change"]["density"]["basis"])        # both Japanese hydrometers
        csv = self.c.get(f"/api/batches/{b}/export.csv").get_data(as_text=True)
        self.assertIn("Density by", csv.splitlines()[1] + csv.splitlines()[0])
        self.assertIn("Baumé hydrometer (15 °C)", csv)


if __name__ == "__main__":
    unittest.main()
