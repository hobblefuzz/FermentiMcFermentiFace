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

import math  # noqa: E402

from sake import analysis as AN, batch as B, forecast as F, plan as P  # noqa: E402
from test_brewing import START, batch_261107, events_261107  # noqa: E402

DAY = 86400.0


def F_Row(day, baume):
    """An evaluated row for the forecast alone."""
    r = AN.Row.__new__(AN.Row)
    r.day, r.baume, r.abv, r.excluded = day, baume, None, False
    return r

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
        self.assertEqual(pr, {"forecast_from_mday": 0.0, "end_criterion": "target",
                              "done_below": 0.1, "end_follows_forecast": False, **P.WARN_DEFAULTS})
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
        self.assertNotIn("end_name", pr)                              # the end step: the stage of the pressing
        self.assertEqual(pr["forecast_from_mday"], 0.0)
        self.assertEqual((pr["stall_below"], pr["fast_above"], pr["stall_only_above_be"], pr["molality_warn"]),
                         (0.0, 20.0, -20.0, 4.5))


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


class EndCriterion(unittest.TestCase):
    def test_plan_and_settings_cleaned(self):
        pr = P.normalize({"process": {"end_criterion": "x", "done_below": 0, "end_follows_forecast": "on"}})["process"]
        self.assertEqual((pr["end_criterion"], pr["done_below"], pr["end_follows_forecast"]), ("target", 0.01, True))
        pr = P.normalize({"process": {"end_criterion": "done", "done_below": "0.2", "end_follows_forecast": "false"}})["process"]
        self.assertEqual((pr["end_criterion"], pr["done_below"], pr["end_follows_forecast"]), ("done", 0.2, False))
        s = B.clean_settings({"end_criterion": "done", "done_below": 9, "end_follows_forecast": 1})
        self.assertEqual((s["end_criterion"], s["done_below"], s["end_follows_forecast"]), ("done", 5.0, True))
        s = B.clean_settings({"end_criterion": "nope", "done_below": "", "end_follows_forecast": None})
        self.assertFalse({"end_criterion", "done_below", "end_follows_forecast"} & set(s))
        self.assertEqual(B.course(batch({"end_criterion": "done"}, done_below=0.3)),
                         {"end_criterion": "done", "done_below": 0.3, "end_follows_forecast": False})

    def test_done_day_of_an_exact_curve(self):
        # Bé = 1 + 6·exp(-0.3 (t - 12)) measured daily from day 12: drop 0.1 °Bé/day on
        # day 12 + ln(6·0.3 / 0.1) / 0.3, Baumé then 1 + 0.1 / 0.3
        rows = [F_Row(12 + i, 1 + 6 * math.exp(-0.3 * i)) for i in range(8)]
        fc = F.forecast(rows, target_be=-0.5, from_day=0, done_below=0.1)
        # k comes from a grid in 1 % steps: a few hundredths of a day off
        self.assertAlmostEqual(fc.decay.done_day.value, 12 + math.log(18) / 0.3, delta=0.05)
        self.assertAlmostEqual(fc.decay.done_be, 1 + 0.1 / 0.3, delta=0.01)
        self.assertIsNone(fc.decay.end_day)                          # target below the floor
        self.assertIsNone(F.forecast(rows, -0.5, 0).decay.done_day)   # not asked for

    def test_261107_target_unchanged(self):
        f = B.analyze(batch_261107(), events_261107())["forecast"]
        self.assertEqual(f["end"]["criterion"], "target")
        self.assertEqual(f["end"]["day"], f["decay"]["end_day"])
        self.assertEqual(f["end"]["abv"], f["ab"]["abv_at_target"])
        self.assertAlmostEqual(f["press"]["day"], 27.688549416823953, places=9)

    def test_261107_fermentation_done(self):
        a = B.analyze(batch_261107(end_criterion="done"), events_261107())
        f, d = a["forecast"], a["forecast"]["decay"]
        t = d["first_day"] + math.log(d["amplitude"] * d["k"] / 0.1) / d["k"]
        self.assertAlmostEqual(f["end"]["day"]["value"], t, places=9)
        self.assertAlmostEqual(f["end"]["be"], d["floor_be"] + 0.1 / d["k"], places=9)
        self.assertLess(f["end"]["day"]["low"], t)
        self.assertGreater(f["end"]["day"]["high"], t)
        self.assertEqual((f["press"]["source"], f["press"]["day"]), ("forecast", t))
        self.assertAlmostEqual(a["yield"]["expected"]["abv"], f["end"]["abv"]["value"], places=9)
        self.assertLess(f["end"]["day"]["value"], f["decay"]["end_day"]["value"])   # 25.5 before 27.7

    def test_schedule_follows_the_forecast(self):
        b = batch_261107(end_criterion="done", end_follows_forecast=True)
        b["plan"]["tasks"] = [{"id": "t1", "anchor": "Pressing", "offset": -2, "name": "Cold crash", "temp": "",
                               "amounts": "", "note": "", "action": ""},
                              {"id": "t2", "anchor": "Pressing", "offset": 0, "name": "Joso", "temp": "",
                               "amounts": "", "note": "", "action": "press"},
                              {"id": "t3", "anchor": "Bottling", "offset": 0, "name": "Bottle", "temp": "",
                               "amounts": "", "note": "", "action": "step:bottling"}]
        ev = events_261107()
        day = B.end_forecast(b, ev)
        sc = B.schedule(b, ev)
        anc = {a["name"]: a for a in sc["anchors"]}
        self.assertEqual((anc["Pressing"]["source"], anc["Bottling"]["source"]), ("forecast", "shifted"))
        self.assertAlmostEqual(anc["Pressing"]["day"], day, places=6)
        self.assertAlmostEqual(anc["Bottling"]["day"], day + 56, places=6)    # the steps after it follow
        self.assertAlmostEqual(sc["tasks"][0]["day"], day - 2, places=6)
        # moved by hand or logged wins; switched off: the plan
        b["settings"]["moves"] = {"Pressing": START + 30 * DAY}
        pr = next(a for a in B.schedule(b, ev)["anchors"] if a["name"] == "Pressing")
        self.assertEqual((pr["source"], pr["day"]), ("moved", 30.0))
        b["settings"]["moves"] = {}
        logged = ev + [{"id": 99, "ts": START + 29 * DAY, "kind": "press", "note": "", "excluded": False,
                        "data": {"volume_l": 10}}]
        self.assertEqual(next(a for a in B.schedule(b, logged)["anchors"] if a["name"] == "Pressing")["source"], "logged")
        b["settings"]["end_follows_forecast"] = False
        pr = next(a for a in B.schedule(b, ev)["anchors"] if a["name"] == "Pressing")
        self.assertEqual((pr["source"], pr["day"]), ("plan", 33.0))

    def test_no_forecast_yet(self):
        b = batch_261107(end_follows_forecast=True)
        ev = events_261107()[:2]
        self.assertIsNone(B.end_forecast(b, ev))
        self.assertEqual(next(a for a in B.schedule(b, ev)["anchors"] if a["name"] == "Pressing")["source"], "plan")
        self.assertIsNone(B.end_forecast({**b, "started": None}, events_261107()))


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
        t["plan"]["process"].update(fast_above=3.0, forecast_from_mday=1)
        t = self.c.put(f"/api/templates/{tid}", json={"name": t["name"], "plan": t["plan"]}).get_json()
        self.assertEqual(t["plan"]["process"]["forecast_from_mday"], 1.0)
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

    def test_end_settings_of_a_running_batch(self):
        tid = self.c.get("/api/templates").get_json()[0]["id"]
        b = self.c.post("/api/batches", json={"name": "b", "template_id": tid}).get_json()
        self.c.post(f"/api/batches/{b['id']}/start", json={"ts": START})
        b = self.c.put(f"/api/batches/{b['id']}", json={"settings": {"end_criterion": "done", "done_below": 0.05,
                                                                     "end_follows_forecast": True}}).get_json()
        a = self.c.get(f"/api/batches/{b['id']}/analysis").get_json()
        self.assertEqual((a["forecast"]["end"]["criterion"], a["forecast"]["end"]["done_below"]), ("done", 0.05))
        self.assertEqual(a["course_defaults"], {"end_criterion": "target", "done_below": 0.1, "end_follows_forecast": False})
        s = self.c.get(f"/api/batches/{b['id']}/schedule").get_json()
        self.assertEqual((next(x for x in s["anchors"] if x["name"] == s["press"])["source"], s["press"]),
                         ("plan", "Pressing"))                        # no measurements yet


if __name__ == "__main__":
    unittest.main()
