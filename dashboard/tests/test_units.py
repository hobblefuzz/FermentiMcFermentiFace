"""Units of the amounts that grow with the batch (sake/units.py): g/ml or
kg/L in the schedule texts and the workbook, by the setting (prefs.py)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sake import batch as B, export as X, plan as P, units as UN  # noqa: E402


class Units(unittest.TestCase):
    def test_rule(self):
        self.assertFalse(UN.big("auto", 9999))
        self.assertTrue(UN.big("auto", 10000))
        self.assertFalse(UN.big("auto", None))
        self.assertTrue(UN.big("large", 500))
        self.assertFalse(UN.big("small", 50000))
        self.assertFalse(UN.big("other", "x"))
        self.assertEqual((UN.mass(88, False), UN.mass(88, True), UN.volume(364, True), UN.volume(123456, True)),
                         ("88 g", "0.09 kg", "0.36 L", "123.5 L"))
        self.assertEqual((UN.label("g", True), UN.label("ml", True), UN.label("ml", False)), ("kg", "L", "ml"))
        self.assertEqual((UN.scale(1234.5, True), UN.scale(1234.5, False), UN.scale(None, True)), (1.234, 1234, None))

    def batch(self, rice_g=None):
        p = P.normalize({"size": {"mode": "rice", "rice_g": rice_g}} if rice_g else None)
        return {"id": 1, "name": "U", "status": "planned", "started": None, "finished": None, "plan": p,
                "amounts": P.compute(p), "settings": {"moves": {}, "tracker": None, "brix_offset": 0, "abv_offset": 0}}

    def test_schedule_texts(self):
        b = self.batch()                                       # 3.5 kg rice
        moto = lambda units: B.schedule(b, [], units)["tasks"][0]["amounts_text"]
        self.assertEqual(moto("auto"), "Koji 88 g · Kakemai 227 g · Water 364 ml")
        self.assertEqual(moto("large"), "Koji 0.09 kg · Kakemai 0.23 kg · Water 0.36 L")
        lactic = B.schedule(b, [], "large")["tasks"][1]["amounts_text"]
        self.assertEqual(lactic, "Lactic acid 88 % 2.2 g")    # additions keep their unit
        b = self.batch(20000)                                  # 20 kg: kg and L by the batch
        self.assertIn("Water 2.08 L", B.schedule(b, [])["tasks"][0]["amounts_text"])
        self.assertIn("Water 2080 ml", B.schedule(b, [], "small")["tasks"][0]["amounts_text"])

    def test_workbook(self):
        b = self.batch(20000)
        sched = B.schedule(b, [])
        sh = dict(X.sheets(b, None, [], sched, []))
        self.assertEqual(sh["Plan"][0][5:9], ["Rice [kg]", "Koji [kg]", "Kakemai [kg]", "Water [L]"])
        self.assertEqual(sh["Plan"][1][8], 2.08)
        sh = dict(X.sheets(b, None, [], sched, [], units="small"))
        self.assertEqual((sh["Plan"][0][8], sh["Plan"][1][8]), ("Water [ml]", 2080))
        lots = [{"name": "K1", "kind": "koji", "ts": 0, "input_g": 12000, "weights": {}, "report": {}, "used_g": 5000}]
        sh = dict(X.sheets(b, None, lots, sched, []))
        self.assertEqual((sh["Rice lots"][0][3], sh["Rice lots"][1][3], sh["Rice lots"][1][-2]), ("Dry [kg]", 12.0, 5.0))


if __name__ == "__main__":
    unittest.main()
