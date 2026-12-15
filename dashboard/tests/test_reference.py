"""Reference courses (sake/reference.py), a batch judged against one
(sake/batch.py) and the references API (brewing.py).

Run from dashboard/:  python3 -m unittest discover -s tests -v
The API tests need Flask and are skipped without it.
"""

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sake import batch as B, reference as RF  # noqa: E402
from test_brewing import batch_261107, events_261107  # noqa: E402
from test_sake import DAY, EXPECTED, START  # noqa: E402

try:
    import flask
except ImportError:          # pragma: no cover
    flask = None

# moromi day (Tomezoe = 1), Baumé, ABV of 261107
MDAY_261107 = [(e[1], e[2], e[4]) for e in EXPECTED]


def ref(points, **kw):
    return RF.clean({"name": "R", "points": [{"mday": m, "baume": b, "abv": a} for m, b, a in points], **kw})


class Clean(unittest.TestCase):
    def test_clean(self):
        r = RF.clean({"name": "  Ginjo  ", "baume_sd": "0", "abv_sd": 0.8, "points": [
            {"mday": 5, "baume": 4, "baume_sd": 0.3, "abv": None, "abv_sd": 2},
            {"mday": "1", "baume": "6.5", "abv": 3},
            {"mday": 3, "baume": None, "abv": None},          # nothing to compare: dropped
            {"mday": None, "baume": 5},                       # no day: dropped
            {"mday": 999, "baume": 5},                        # out of range: dropped
            {"mday": 5, "baume": 3.9, "abv": 9},              # same day: the later row wins
            "nonsense"]})
        self.assertEqual(r["name"], "Ginjo")
        self.assertEqual((r["baume_sd"], r["abv_sd"]), (RF.DEFAULT_SD["baume"], 0.8))
        self.assertEqual([p["mday"] for p in r["points"]], [1, 5])
        self.assertEqual(r["points"][1], {"mday": 5, "baume": 3.9, "baume_sd": None, "abv": 9, "abv_sd": None})
        self.assertEqual(RF.clean(None)["points"], [])

    def test_interpolation_and_edges(self):
        r = ref([(1, 6.0, 2.0), (3, 7.0, 4.0), (5, 5.0, None), (9, 1.0, 14.0)], baume_sd=0.4)
        r["points"][3]["baume_sd"] = 0.8
        self.assertEqual(RF.at(r, "baume", 2), (6.5, 0.4))
        v, sd = RF.at(r, "baume", 7)
        self.assertAlmostEqual(v, 3.0)
        self.assertAlmostEqual(sd, 0.6)                       # SD interpolated as well
        self.assertEqual(RF.at(r, "baume", 0.6), (6.0, 0.4))  # half a day before: end value
        self.assertIsNone(RF.at(r, "baume", 0.4))
        self.assertEqual(RF.at(r, "baume", 9.5), (1.0, 0.8))
        self.assertIsNone(RF.at(r, "baume", 9.6))
        self.assertAlmostEqual(RF.at(r, "abv", 6)[0], 9.0)    # ABV skips the point without ABV (4 → 14)
        self.assertIsNone(RF.at(r, "baume", None))

    def test_judge(self):
        self.assertEqual(RF.judge(5.2, (5.0, 0.5))["level"], "in")
        self.assertEqual(RF.judge(4.2, (5.0, 0.5))["level"], "near")
        j = RF.judge(3.9, (5.0, 0.5))
        self.assertEqual(j["level"], "out")
        self.assertAlmostEqual(j["z"], -2.2)
        self.assertIsNone(RF.judge(None, (5.0, 0.5)))
        self.assertIsNone(RF.judge(5.0, None))

    def test_days_ahead(self):
        r = ref([(1, 6.0, None), (3, 7.0, None), (5, 5.0, None), (9, 1.0, None)])
        self.assertAlmostEqual(RF.ahead_days(r, 5, 4.11), 0.89)       # reference gets there on day 5.89
        self.assertAlmostEqual(RF.ahead_days(r, 7, 4.0), -1.0)        # … on day 6: one day behind
        self.assertAlmostEqual(RF.ahead_days(r, 3.2, 6.5), 0.3)       # Baumé rises first: closest day
        self.assertIsNone(RF.ahead_days(r, 10, 0.5))                  # lower than the reference ever is
        self.assertIsNone(RF.ahead_days(ref([(1, 6.0, None)]), 1, 6.0))


class BatchAgainstReference(unittest.TestCase):
    def test_own_course_as_reference(self):
        rows = B.evaluate(batch_261107(), events_261107())[1]
        r = RF.from_rows(rows, "261107", "From batch 261107.")
        self.assertEqual([(p["mday"], p["baume"], p["abv"]) for p in r["points"]], MDAY_261107)
        a = B.analyze(batch_261107(), events_261107(), reference={**r, "id": 7})
        for row in a["rows"]:
            self.assertEqual(row["ref"]["baume"]["level"], "in")
            self.assertAlmostEqual(row["ref"]["baume"]["z"], 0)
            self.assertAlmostEqual(row["ref"]["ahead_days"], 0)
        ref_ = a["reference"]
        self.assertEqual((ref_["id"], ref_["name"], ref_["span"]), (7, "261107", [3, 13]))
        self.assertEqual(ref_["points"][0]["day"], 13)                 # Tomezoe on day 11 = moromi day 1
        self.assertEqual(ref_["points"][0]["baume_sd"], RF.DEFAULT_SD["baume"])
        self.assertEqual(ref_["last"]["mday"], 13)
        # the analysis charts: the reference's own BMD, molality, dissolution match the measurements
        # (moromi days rounded to a tenth, Baumé to 0.01 in the reference)
        for p, row in zip(ref_["points"], a["rows"]):
            self.assertAlmostEqual(p["bmd"], row["bmd"], delta=0.3)
            self.assertAlmostEqual(p["bmd_sd"], RF.DEFAULT_SD["baume"] * p["mday"])
            self.assertAlmostEqual(p["molality"], row["molality"], delta=0.02)
            self.assertAlmostEqual(p["dissolution"], row["dissolution"], delta=0.005)
        json.dumps(a, allow_nan=False)

    def test_fast_warning_only_without_a_reference(self):
        self.assertEqual(B.analyze(batch_261107(), events_261107())["rows"][2]["rate"], "fast")   # 0.90 > 0.7
        a = B.analyze(batch_261107(), events_261107(), reference={**ref(MDAY_261107), "id": 1})
        self.assertIsNone(a["rows"][2]["rate"])
        self.assertIsNone(a["settings"]["fast_above"])
        self.assertEqual(a["limits"]["fast_above"], 0.7)               # the setting itself stays

    def test_slower_reference(self):
        late = [(m + 2, b, a) for m, b, a in MDAY_261107]              # the same course two days later
        a = B.analyze(batch_261107(), events_261107(), reference={**ref(late, baume_sd=0.2), "id": 1})
        self.assertAlmostEqual(a["rows"][0]["ref"]["ahead_days"], 2)
        self.assertIsNone(a["rows"][0]["ref"]["baume"])                # day 3: before the reference starts
        last = a["reference"]["last"]["cmp"]
        self.assertEqual(last["baume"]["level"], "out")                # 0.01 vs 0.46 ± 0.2 on day 13
        self.assertAlmostEqual(last["ahead_days"], 2)
        self.assertTrue(any("SD below the reference" in w for w in a["warnings"]))
        self.assertIn("ref_baume", a["warning_codes"])
        self.assertGreaterEqual(a["x_end"], a["reference"]["points"][-1]["day"])
        self.assertEqual(a["reference"]["points"][-1]["day"], 25)

    def test_no_warning_after_pressing(self):
        late = [(m + 2, b, a) for m, b, a in MDAY_261107]
        ev = events_261107() + [{"id": 99, "ts": START + 25 * DAY, "kind": "press", "note": "",
                                 "excluded": False, "data": {"volume_l": 4}}]
        a = B.analyze(batch_261107(), ev, reference={**ref(late, baume_sd=0.3), "id": 1})
        self.assertFalse(any("reference" in w for w in a["warnings"]))

    def test_preview_compares_too(self):
        ev = events_261107()
        last = ev.pop()
        p = B.preview(batch_261107(), ev, {"ts": last["ts"], "data": last["data"]},
                      {**ref(MDAY_261107), "id": 1})
        self.assertEqual(p["ref"]["baume"]["level"], "in")


@unittest.skipIf(flask is None, "needs Flask")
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

    def started_batch(self, tid=1, measurements=True):
        bid = self.c.post("/api/batches", json={"name": "261107", "template_id": tid}).get_json()["id"]
        self.c.post(f"/api/batches/{bid}/start", json={"ts": START})
        if measurements:
            for e in events_261107():
                self.c.post(f"/api/batches/{bid}/events", json={k: e[k] for k in ("ts", "kind", "data")})
        return bid

    def test_crud_and_use(self):
        pts = [{"mday": m, "baume": b, "abv": a} for m, b, a in MDAY_261107]
        r = self.c.post("/api/references", json={"name": "Ginjo", "baume_sd": 0.4, "points": pts}).get_json()
        rid = r["id"]
        self.assertEqual((r["n"], r["span"], r["baume_sd"]), (6, [3, 13], 0.4))
        self.assertEqual(self.c.post("/api/references", json={"name": "Ginjo"}).status_code, 409)
        self.assertEqual(self.c.post("/api/references", json={}).status_code, 400)

        tpl = self.c.get("/api/templates/1").get_json()
        self.c.put("/api/templates/1", json={"plan": {**tpl["plan"], "reference": rid}})
        bid = self.started_batch()
        a = self.c.get(f"/api/batches/{bid}/analysis").get_json()
        self.assertEqual(a["reference"]["name"], "Ginjo")               # carried over from the template
        self.assertEqual(a["rows"][0]["ref"]["baume"]["level"], "in")
        used = self.c.get("/api/references").get_json()[0]["used_by"]
        self.assertEqual(([t["id"] for t in used["templates"]], [b["id"] for b in used["batches"]]), ([1], [bid]))

        r = self.c.put(f"/api/references/{rid}", json={"name": "Ginjo 2", "points": pts[:3]}).get_json()
        self.assertEqual((r["name"], r["n"], r["baume_sd"]), ("Ginjo 2", 3, 0.4))   # unsent fields stay

        self.assertEqual(self.c.put(f"/api/batches/{bid}/reference", json={"reference": 999}).status_code, 404)
        b = self.c.put(f"/api/batches/{bid}/reference", json={"reference": None}).get_json()
        self.assertIsNone(b["plan"]["reference"])                       # a started batch can change it
        self.assertIsNone(self.c.get(f"/api/batches/{bid}/analysis").get_json()["reference"])
        self.c.put(f"/api/batches/{bid}/reference", json={"reference": rid})
        csv = self.c.get(f"/api/batches/{bid}/export.csv").data.decode("utf-8-sig")
        self.assertIn("Reference Baumé", csv.splitlines()[1])          # after "sep=;"

        self.assertTrue(self.c.delete(f"/api/references/{rid}").get_json()["ok"])
        self.assertIsNone(self.c.get("/api/templates/1").get_json()["plan"]["reference"])
        self.assertIsNone(self.c.get(f"/api/batches/{bid}").get_json()["plan"]["reference"])
        self.assertIsNone(self.c.get(f"/api/batches/{bid}/analysis").get_json()["reference"])
        self.assertEqual(self.c.get(f"/api/references/{rid}").status_code, 404)

    def test_from_a_batch(self):
        planned = self.c.post("/api/batches", json={"name": "p"}).get_json()["id"]
        self.assertEqual(self.c.post("/api/references", json={"name": "x", "batch_id": planned}).status_code, 409)
        empty = self.started_batch(measurements=False)
        self.assertEqual(self.c.post("/api/references", json={"name": "x", "batch_id": empty}).status_code, 409)
        bid = self.started_batch()
        r = self.c.post("/api/references", json={"name": "From 261107", "batch_id": bid}).get_json()
        self.assertEqual([(p["mday"], p["baume"], p["abv"]) for p in r["points"]], MDAY_261107)
        self.assertIn("261107", r["note"])


if __name__ == "__main__":
    unittest.main()
