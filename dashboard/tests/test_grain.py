"""Additions that count as grain (dry mass, e.g. nuruk): plan amounts,
dissolution and yield (sake/plan.py, sake/analysis.py, sake/batch.py,
sake/pressing.py).

Run from dashboard/:  python3 -m unittest discover -s tests -v
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sake import analysis as A, batch as B, plan as P, pressing as PR  # noqa: E402
from test_brewing import START, events_261107, plan_additions  # noqa: E402
from test_sake import EXPECTED  # noqa: E402

NURUK = {"name": "Nuruk", "dose": 350, "basis": "fixed", "unit": "g", "stage": "Moto", "grain": True}


def batch_with(*adds):
    plan = P.normalize(None)
    plan["additions"] += list(adds)
    plan = P.normalize(plan)
    return {"plan": plan, "amounts": P.compute(plan), "started": START, "finished": None, "settings": {}}


class PlanGrain(unittest.TestCase):
    def test_flag_and_amounts(self):
        self.assertFalse(any(a["grain"] for a in P.normalize(None)["additions"]))
        self.assertEqual(P.compute(P.normalize(None))["grain_g"], 0.0)
        b = batch_with(NURUK, {**NURUK, "name": "Wheat bran", "dose": 0.1, "unit": "kg", "grain": "on"})
        self.assertAlmostEqual(b["amounts"]["grain_g"], 450.0)
        self.assertEqual(b["amounts"]["problems"], [])
        b = batch_with({**NURUK, "unit": "ml"})
        self.assertEqual(b["amounts"]["grain_g"], 0.0)
        self.assertIn("Nuruk: counts as grain only in g or kg", b["amounts"]["problems"])

    def test_total_by_name(self):
        plan = batch_with(NURUK)["plan"]
        items = [{"name": " nuruk ", "amount": 0.2, "unit": "kg"}, {"name": "Lactic acid 88 %", "amount": 5, "unit": "g"},
                 {"name": "Nuruk", "amount": 50, "unit": "g"}]
        self.assertAlmostEqual(P.grain_total_g(plan, items), 250.0)


class Dissolution(unittest.TestCase):
    def test_formula(self):
        # grain counts per kg like rice but brings no bound water
        self.assertAlmostEqual(A.dissolution(20.0, 10.0, 3.0, 35.0, 1.0),
                               round((10 + 3 * 0.35) * 20 / 80 / 4.0, 3))
        self.assertEqual(A.dissolution(20.0, 10.0, 3.0, 35.0), A.dissolution(20.0, 10.0, 3.0, 35.0, 0.0))

    def test_planned_grain(self):
        a = B.analyze(batch_with(NURUK), events_261107())
        self.assertAlmostEqual(a["settings"]["grain_kg"], 0.35)
        for r, e in zip(a["rows"], EXPECTED):
            self.assertAlmostEqual(r["dissolution"], e[9] * 3.5 / 3.85, delta=0.0011)
            self.assertAlmostEqual(r["grain_kg"], 0.35)

    def test_logged_grain(self):
        b = batch_with(NURUK)
        ev = events_261107() + plan_additions(b["amounts"])       # logs Nuruk 350 g with the Moto
        a = B.analyze(b, ev)
        self.assertAlmostEqual(a["additions"][0]["grain_g"], 350.0)
        for r, e in zip(a["rows"], EXPECTED):
            self.assertAlmostEqual(r["dissolution"], e[9] * 3.5 / 3.85, delta=0.0011)

    def test_grain_with_water_is_no_dilution(self):
        b = batch_with(NURUK)
        ev = events_261107() + plan_additions(b["amounts"])
        late = {"id": 400, "ts": START + 16 * 86400, "kind": "addition", "note": "", "excluded": False,
                "data": B.clean_data("addition", {"stage": "Extra", "water_ml": 500,
                                                  "extras": [{"name": "Nuruk", "amount": 100, "unit": "g"}]})}
        rows = B.analyze(b, ev + [late])["rows"]
        r = rows[2]                                                 # day 17, after the addition
        self.assertTrue(r["diluted"])
        self.assertIsNone(r["dilution_be"])                         # grain came along: as measured
        self.assertAlmostEqual(r["grain_kg"], 0.45)


class Yield(unittest.TestCase):
    def test_grain_counts_like_koji(self):
        self.assertAlmostEqual(PR.base_l(4550, 875, 2625, 350), PR.base_l(4550, 875 + 350, 2625))
        a = B.analyze(batch_with(NURUK), events_261107())
        y = a["yield"]
        self.assertAlmostEqual(y["grain_g"], 350.0)
        self.assertAlmostEqual(y["base_l"], 9.275 + 0.35 * PR.KOJI_FACTOR)
        presses = [{"id": 1, "ts": START + 40 * 86400, "kind": "press", "data": {"volume_l": 7.7, "kasu_g": 1925}}]
        totals = {"water_ml": 4550, "koji_g": 875, "kakemai_g": 2625, "rice_g": 3500, "grain_g": 350}
        p = PR.summary(batch_with(NURUK)["plan"], totals, 18, "x", presses)["pressed"]
        self.assertAlmostEqual(p["l_per_kg_rice"], 7.7 / 3.85)          # per kg of all grain
        self.assertAlmostEqual(p["kasu_pct"], 50.0)


if __name__ == "__main__":
    unittest.main()
