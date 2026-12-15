"""The plan's process group (sake/plan.py): name of the end step, forecast
from a moromi day, warning limits a batch starts with (sake/batch.py).

Run from dashboard/:  python3 -m unittest discover -s tests -v
The API test needs Flask and is skipped without it.
"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sake import batch as B, plan as P  # noqa: E402
from test_brewing import START, batch_261107, events_261107  # noqa: E402

try:
    import flask
except ImportError:          # pragma: no cover
    flask = None


def batch(process=None, **settings):
    plan = P.normalize({"process": process or {}})
    return {"plan": plan, "amounts": P.compute(plan), "started": START, "finished": None, "settings": settings}


class PlanProcess(unittest.TestCase):
    def test_defaults(self):
        pr = P.normalize(None)["process"]
        self.assertEqual(pr, {"end_name": "Pressing", "forecast_from_mday": 0.0, **P.WARN_DEFAULTS})
        self.assertNotIn("regression_from_day", P.normalize(None)["analysis"])

    def test_old_plans_converted(self):
        # "forecast from day 10 after the start" with Tomezoe on day 11 = moromi day 0
        p = P.normalize({"analysis": {"bound_water_pct": 30, "regression_from_day": 10}})
        self.assertEqual(p["process"]["forecast_from_mday"], 0.0)
        self.assertEqual(p["analysis"], {"bound_water_pct": 30.0})
        p = P.normalize({"analysis": {"regression_from_day": 13},
                         "stages": [{"name": "Start", "day": 0, "rice_pct": 100, "koji_pct": 100, "water_pct": 100}]})
        self.assertEqual(p["process"]["forecast_from_mday"], 14.0)    # Tomezoe = the only stage, day 0
        p = P.normalize({"analysis": {"regression_from_day": 13}, "process": {"forecast_from_mday": 2}})
        self.assertEqual(p["process"]["forecast_from_mday"], 2.0)     # the new value wins

    def test_clean(self):
        pr = P.normalize({"process": {"end_name": "  Filtering  ", "forecast_from_mday": "x", "stall_below": -3,
                                      "fast_above": 99, "stall_only_above_be": -50, "molality_warn": float("nan")}})["process"]
        self.assertEqual(pr["end_name"], "Filtering")
        self.assertEqual(pr["forecast_from_mday"], 0.0)
        self.assertEqual((pr["stall_below"], pr["fast_above"], pr["stall_only_above_be"], pr["molality_warn"]),
                         (0.0, 20.0, -20.0, 4.5))
        self.assertEqual(P.normalize({"process": {"end_name": " "}})["process"]["end_name"], "Pressing")
        self.assertEqual(len(P.normalize({"process": {"end_name": "x" * 50}})["process"]["end_name"]), 30)


class Limits(unittest.TestCase):
    def test_from_the_plan(self):
        b = batch({"fast_above": 1.0, "molality_warn": 3.5})
        self.assertEqual(B.limits(b), {**P.WARN_DEFAULTS, "fast_above": 1.0, "molality_warn": 3.5})
        a = B.analyze({**batch_261107(), "plan": b["plan"]}, events_261107())
        self.assertIsNone(a["rows"][2]["rate"])                        # 0.90 < 1.0
        self.assertTrue(any("Molality 3.87" in w and "close" in w for w in a["warnings"]))
        self.assertEqual(a["limits"]["fast_above"], 1.0)
        self.assertEqual(a["limit_defaults"]["fast_above"], 1.0)       # the plan's, for "Template limits"

    def test_batch_settings_override(self):
        b = batch({"fast_above": 1.0}, fast_above=0.5)
        self.assertEqual(B.limits(b)["fast_above"], 0.5)
        # a batch stored before 2026-12-15 has all limits in its settings: they keep applying
        old = batch({"fast_above": 1.0}, **P.WARN_DEFAULTS)
        self.assertEqual(B.limits(old), P.WARN_DEFAULTS)

    def test_zero_is_off(self):
        a = B.analyze(batch_261107(fast_above=0, stall_below=0, molality_warn=0, molality_limit=0), events_261107())
        self.assertEqual([r["rate"] for r in a["rows"]], [None] * 6)
        self.assertIsNone(a["settings"]["fast_above"])
        self.assertIsNone(a["settings"]["stall_below"])
        self.assertFalse(any("Molality" in w for w in a["warnings"]))
        a = B.analyze(batch_261107(stall_below=2.0, stall_only_above_be=0), events_261107())
        self.assertIn("stall", [r["rate"] for r in a["rows"]])        # the stall check itself still works


class ForecastFrom(unittest.TestCase):
    def test_same_forecast_as_before(self):
        a = B.analyze(batch_261107(), events_261107())
        f = a["forecast"]
        self.assertEqual((f["from_mday"], f["from_day"]), (0.0, 10.0))  # Tomezoe planned on day 11
        self.assertAlmostEqual(f["linear"]["end_day"]["value"], 22.91745383371628, places=9)

    def test_later_start_leaves_out_early_measurements(self):
        b = batch_261107()
        b["plan"]["process"]["forecast_from_mday"] = 5          # day 15 after the start
        f = B.analyze(b, events_261107())["forecast"]
        self.assertEqual(f["from_day"], 15.0)
        self.assertEqual(f["linear"]["n"], 5)                   # days 15 … 23 (the one on day 13 is left out)

    def test_no_tomezoe(self):
        b = batch_261107()
        b["plan"]["stages"] = []
        b["plan"]["tome_stage"] = None
        b["plan"]["process"]["forecast_from_mday"] = 1
        self.assertEqual(B.analyze(b, events_261107())["forecast"]["from_day"], 0.0)   # start = moromi day 1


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

    def test_template_limits_reach_new_batches(self):
        tid = self.c.get("/api/templates").get_json()[0]["id"]
        t = self.c.get(f"/api/templates/{tid}").get_json()
        t["plan"]["process"].update(end_name="Filtering", fast_above=3.0, forecast_from_mday=1)
        t = self.c.put(f"/api/templates/{tid}", json={"name": t["name"], "plan": t["plan"]}).get_json()
        self.assertEqual(t["plan"]["process"]["end_name"], "Filtering")
        b = self.c.post("/api/batches", json={"name": "mk1", "template_id": tid}).get_json()
        self.assertNotIn("fast_above", b["settings"])                 # follows its plan
        self.assertEqual(b["plan"]["process"]["fast_above"], 3.0)
        self.c.post(f"/api/batches/{b['id']}/start", json={"ts": START})
        a = self.c.get(f"/api/batches/{b['id']}/analysis").get_json()
        self.assertEqual(a["limits"]["fast_above"], 3.0)
        b = self.c.put(f"/api/batches/{b['id']}", json={"settings": {"fast_above": 2.5}}).get_json()
        self.assertEqual(b["settings"]["fast_above"], 2.5)
        a = self.c.get(f"/api/batches/{b['id']}/analysis").get_json()
        self.assertEqual((a["limits"]["fast_above"], a["limit_defaults"]["fast_above"]), (2.5, 3.0))


if __name__ == "__main__":
    unittest.main()
