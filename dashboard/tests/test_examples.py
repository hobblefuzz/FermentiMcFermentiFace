"""Starting points for new templates and batches (sake/plan.py EXAMPLES,
POST /api/templates and /api/batches with "example").

Run from dashboard/:  python3 -m unittest discover -s tests -v
The API tests need Flask and are skipped without it.
"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sake import batch as B, plan as P, schedule as S  # noqa: E402

try:
    import flask
except ImportError:          # pragma: no cover
    flask = None

DAY = 86400.0
START = 1_800_000_000.0


class Examples(unittest.TestCase):
    def test_stable_and_complete(self):
        for k in P.EXAMPLES:
            p = P.example(k)
            self.assertEqual(P.normalize(p), p, k)
        self.assertIsNone(P.example("nope"))

    def test_empty(self):
        p = P.example("empty")
        self.assertEqual((p["stages"], p["additions"], p["tasks"], p["tome_stage"]), ([], [], [], None))
        self.assertEqual(P.compute(p)["additions"], [])

    def test_sokujo_is_the_default_plan(self):
        self.assertEqual(P.example("sokujo"), P.normalize(None))
        self.assertEqual(len(P.example("sokujo")["tasks"]), len(S.DEFAULT_TASKS))

    def test_makgeolli(self):
        p = P.example("makgeolli")
        a = P.compute(p)
        self.assertEqual(a["problems"], [])
        self.assertEqual((a["rice_g"], a["koji_g"], a["water_ml"], a["grain_g"], [x["name"] for x in a["additions"]]),
                         (1000.0, 0.0, 1500.0, 100.0, ["Nuruk"]))                # no dry yeast
        self.assertEqual(S.added_at(p), {"nuruk": {"stage": "Start", "offset": 0.0, "task": "t3"}})
        self.assertEqual((p["tome_stage"], P.press_day(p), a["warnings"]), ("Start", 10.0, []))
        pr = p["process"]
        self.assertEqual((P.end_name(p), pr["end_criterion"], pr["end_follows_forecast"], pr["fast_above"]),
                         ("Filtering", "done", True, 0.0))
        self.assertEqual({t["anchor"] for t in p["tasks"]}, {"Start", "Filtering", "Bottling"})

    def test_makgeolli_batch_runs(self):
        p = P.example("makgeolli")
        b = {"plan": p, "amounts": P.compute(p), "started": START, "finished": None, "settings": {}}
        # Baumé 8 → ~0.6 over a week, slowing down
        ev = [{"id": i + 1, "ts": START + d * DAY, "kind": "measurement", "note": "", "excluded": False,
               "data": {"sg": sg, "brix": bx}}
              for i, (d, sg, bx) in enumerate([(1, 1.058, 15.0), (2, 1.040, 13.0), (3, 1.026, 11.5),
                                               (4, 1.016, 10.4), (5, 1.010, 9.8), (6, 1.007, 9.5)])]
        a = B.analyze(b, ev)
        self.assertAlmostEqual(a["settings"]["grain_kg"], 0.1)
        self.assertEqual(a["rows"][0]["moromi_day"], 2.0)             # Start = moromi day 1 = day 0
        f = a["forecast"]
        self.assertEqual(f["end"]["criterion"], "done")
        self.assertIsNotNone(f["end"]["day"])
        anc = {x["name"]: x for x in B.schedule(b, ev)["anchors"]}
        self.assertEqual((anc["Filtering"]["source"], anc["Bottling"]["source"]), ("forecast", "shifted"))
        self.assertAlmostEqual(anc["Filtering"]["day"], f["end"]["day"]["value"], places=6)
        self.assertAlmostEqual(anc["Bottling"]["day"], f["end"]["day"]["value"], places=6)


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

    def test_new_template_from_an_example(self):
        ex = self.c.get("/api/templates/examples").get_json()
        self.assertEqual([e["key"] for e in ex], ["empty", "sokujo", "makgeolli"])
        t = self.c.post("/api/templates", json={"example": "makgeolli"}).get_json()
        self.assertEqual(t["name"], "Makgeolli – single stage")
        self.assertEqual(t["plan"], P.example("makgeolli"))
        r = self.c.post("/api/templates", json={"example": "makgeolli"})
        self.assertEqual(r.status_code, 409)                          # the name exists
        t = self.c.post("/api/templates", json={"example": "empty", "name": "Mine"}).get_json()
        self.assertEqual(t["plan"]["stages"], [])
        self.assertEqual(self.c.post("/api/templates", json={"example": "empty"}).status_code, 400)  # no name
        self.assertEqual(self.c.post("/api/templates", json={"example": "x", "name": "y"}).status_code, 400)
        t = self.c.post("/api/templates", json={"name": "Old way"}).get_json()   # without: as before
        self.assertEqual(t["plan"], P.normalize(None))

    def test_batch_from_the_empty_plan(self):
        b = self.c.post("/api/batches", json={"name": "e", "example": "empty"}).get_json()
        self.assertEqual((b["plan"]["stages"], b["plan"]["tasks"]), ([], []))
        self.assertEqual(self.c.post("/api/batches", json={"example": "x"}).status_code, 400)


if __name__ == "__main__":
    unittest.main()
