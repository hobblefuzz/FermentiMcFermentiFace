"""Checks the sake calculations against the brewing spreadsheets.

Expected values are the spreadsheet results of batch 261107 (Rezept_Vorlage_v5)
and of the Brauwasser-Rezeptrechner.

Run from dashboard/:  python3 -m unittest discover -s tests -v
"""

import datetime as dt
import os
import sys
import unittest
from dataclasses import replace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sake import analysis as A, forecast as F, recipe as R, rice, water as W  # noqa: E402
from sake.numeric import linfit, xround  # noqa: E402

DAY = 86400


def ts(y, m, d, h=0):
    return dt.datetime(y, m, d, h, tzinfo=dt.timezone.utc).timestamp()


START = ts(2026, 11, 10)                 # brew start (day 0)
TOMEZOE = START + 11 * DAY               # moromi day 1

# date, Brix, flask + sample [g]; flask empty 16.845 g, flask + water 27.15 g
B261107 = [((2026, 11, 23), 14.9, 27.553), ((2026, 11, 25), 14.0, 27.452),
           ((2026, 11, 27), 12.2, 27.318), ((2026, 11, 29), 11.2, 27.236),
           ((2026, 12, 1), 11.1, 27.183), ((2026, 12, 3), 11.1, 27.151)]

# spreadsheet columns G H J K L M N O P Q R
EXPECTED = [
    (13, 3, 5.43, -54.3, 8.0, 16.29, None, 13.0, 23.4, 0.504, 2.15),
    (15, 5, 4.11, -41.1, 10.1, 20.55, 0.66, 11.13, 24.6, 0.538, 2.58),
    (17, 7, 2.31, -23.1, 12.0, 16.17, 0.90, 8.35, 24.9, 0.547, 2.86),
    (19, 9, 1.19, -11.9, 13.4, 10.71, 0.56, 6.71, 25.4, 0.562, 3.11),
    (21, 11, 0.46, -4.6, 15.2, 5.06, 0.37, 5.91, 27.0, 0.610, 3.56),
    (23, 13, 0.01, -0.1, 16.4, 0.13, 0.23, 5.45, 28.2, 0.648, 3.87),
]


def measurements(excluded=()):
    return [A.Measurement(ts(*d), brix=b, flask_empty_g=16.845, flask_water_g=27.15,
                          flask_sample_g=e, excluded=i in excluded)
            for i, (d, b, e) in enumerate(B261107)]


def settings(**kw):
    return A.Settings(start_ts=START, tomezoe_ts=TOMEZOE, water_l=4.55, rice_kg=3.5, **kw)


class Rounding(unittest.TestCase):
    def test_half_away_from_zero(self):
        self.assertEqual(xround(0.125, 2), 0.13)
        self.assertEqual(xround(2.675, 2), 2.68)
        self.assertEqual(xround(-0.125, 2), -0.13)
        self.assertEqual(xround(0.30000000000000004, 1), 0.3)


class Analysis(unittest.TestCase):
    def test_batch_261107_matches_spreadsheet(self):
        rows = A.evaluate(measurements(), settings())
        for r, e in zip(rows, EXPECTED):
            got = (r.day, r.moromi_day, r.baume, r.smv, r.abv, r.bmd, r.delta_be,
                   r.extract, r.orig_extract, r.dissolution, r.molality)
            for g, x in zip(got, e):
                if x is None:
                    self.assertIsNone(g)
                else:
                    self.assertAlmostEqual(g, x, places=9)

    def test_sg_baume_smv(self):
        sg = A.sg_pycnometer(16.845, 27.15, 27.553)
        self.assertAlmostEqual(sg, 1.0391072295002428, places=12)
        self.assertEqual(A.baume(sg), 5.43)
        self.assertEqual(A.smv(sg), -54.3)

    def test_direct_sg(self):
        m = A.Measurement(START + 13 * DAY, brix=14.9, sg=1.0391072295002428)
        r = A.evaluate([m], settings())[0]
        self.assertEqual((r.baume, r.abv, r.dissolution), (5.43, 8.0, 0.504))

    def test_rate_flags(self):
        rows = A.evaluate(measurements(), settings())
        self.assertEqual(rows[2].rate, "fast")            # 0.90 Bé/day
        self.assertEqual([r.rate for r in rows[3:]], [None, None, None])
        slow = [A.Measurement(START + d * DAY, brix=14, sg=sg)
                for d, sg in ((13, 1.030), (14, 1.029), (15, 1.028))]
        rows = A.evaluate(slow, settings())
        self.assertEqual([r.rate for r in rows], [None, "stall", "stall"])
        self.assertEqual([r.stall_suspected for r in rows], [False, False, True])

    def test_excluded_measurement_is_skipped_as_reference(self):
        rows = A.evaluate(measurements(excluded={2}), settings())
        self.assertTrue(rows[2].excluded)
        self.assertEqual(rows[2].baume, 2.31)              # still evaluated
        self.assertEqual(rows[3].delta_be, xround((4.11 - 1.19) / 4, 2))

    def test_dissolution_uses_actual_additions(self):
        adds = [A.Addition(START, water_l=0.364, rice_kg=0.315),
                A.Addition(TOMEZOE, water_l=4.186, rice_kg=3.185)]
        rows = A.evaluate(measurements(), settings(), additions=adds)
        self.assertEqual(rows[0].dissolution, 0.504)       # same totals as the plan
        more = adds + [A.Addition(START + 20 * DAY, water_l=0.3)]
        rows = A.evaluate(measurements(), settings(), additions=more)
        self.assertEqual(rows[3].dissolution, 0.562)       # day 19: before the extra water
        self.assertEqual(rows[4].dissolution, A.dissolution(27.0, 4.85, 3.5))
        self.assertTrue(rows[4].diluted)
        self.assertFalse(rows[5].diluted)

    def test_temperature_between_measurements(self):
        temps = [(START + 14 * DAY, 8.0), (START + 14.5 * DAY, 9.0), (START + 15 * DAY, 10.0),
                 (START + 16 * DAY, 20.0)]
        r = A.evaluate(measurements(), settings(), temps=temps)[1]
        self.assertEqual((r.temp_mean, r.temp_min, r.temp_max), (9.0, 8.0, 10.0))

    def test_moto_has_no_moromi_values(self):
        r = A.evaluate(measurements(), settings())[0]
        s = replace(settings(), tomezoe_ts=None)
        m = A.evaluate(measurements(), s)[0]
        self.assertIsNotNone(r.dissolution)
        self.assertEqual((m.moromi_day, m.bmd, m.dissolution, m.molality), (None,) * 4)
        self.assertEqual(m.baume, 5.43)


class Forecasts(unittest.TestCase):
    def setUp(self):
        self.rows = A.evaluate(measurements(), settings())
        self.fc = F.forecast(self.rows, F.target_baume(5), from_day=10, planned_press_day=33)

    def test_linear_matches_spreadsheet(self):
        lin = self.fc.linear
        self.assertAlmostEqual(lin.end_day.value, 22.91745383371628, places=9)
        self.assertAlmostEqual(lin.slope, -0.5595714285714286, places=12)
        self.assertAlmostEqual(lin.end_abv_time, 16.640302952940175, places=9)
        self.assertAlmostEqual(self.fc.deviation_vs_plan(), -10.08254616628372, places=9)
        self.assertEqual(lin.n, 6)
        self.assertLess(lin.end_day.low, lin.end_day.value)
        self.assertGreater(lin.end_day.high, lin.end_day.value)

    def test_ab_line_matches_spreadsheet(self):
        ab = self.fc.ab
        self.assertAlmostEqual(ab.abv_at_target.value, 16.609289718597942, places=9)
        self.assertAlmostEqual(ab.slope, -0.6723479371910831, places=12)
        self.assertLess(ab.abv_at_target.low, 16.6)
        self.assertGreater(ab.abv_at_target.high, 16.6)

    def test_decay_starts_at_fastest_drop(self):
        d = self.fc.decay
        self.assertEqual(d.first_day, 15)
        self.assertEqual(d.n, 5)
        self.assertLess(d.floor_be, F.target_baume(5))     # target is reachable
        self.assertTrue(d.end_day.low < d.end_day.value < d.end_day.high)

    def test_backtest_decay_beats_linear(self):
        # fit on days 13-21, predict day 23 (measured: 0.01 Bé)
        early = [r for r in self.rows if r.day <= 21]
        fc = F.forecast(early, F.target_baume(5), from_day=10)
        line = linfit([r.day for r in early], [r.baume for r in early])
        self.assertLess(abs(fc.decay.baume_at(23) - 0.01), 0.1)
        self.assertGreater(abs(line(23) - 0.01), 0.5)

    def test_backtest_batch_260701(self):
        # Baumé by day of an earlier batch; fit on days 13-28, predict day 32 (measured: 0.03)
        data = [(13, 5.22), (16, 3.98), (20, 2.45), (24, 1.30), (28, 0.46)]
        rows = [A.Row(ts=START + d * DAY, day=d, moromi_day=None, excluded=False, note="", baume=b)
                for d, b in data]
        fc = F.forecast(rows, 0.0)
        line = linfit([d for d, _ in data], [b for _, b in data])
        self.assertLess(abs(fc.decay.baume_at(32) - 0.03), 0.35)
        self.assertGreater(abs(line(32) - 0.03), 1.0)

    def test_excluded_rows_leave_the_forecast(self):
        rows = A.evaluate(measurements(excluded={5}), settings())
        fc = F.forecast(rows, F.target_baume(5))
        self.assertEqual(fc.linear.n, 5)

    def test_too_few_points(self):
        fc = F.forecast(self.rows[:2], F.target_baume(5))
        self.assertIsNone(fc.linear.end_day.low)           # 2 points: no interval
        self.assertIsNone(fc.decay)


class Recipe(unittest.TestCase):
    def setUp(self):
        stages = R.DEFAULT_STAGES + [R.Stage("Yodan", 0, 0, 0)]
        self.pa = R.amounts(R.Plan(R.rice_for_vessel(10.5), 25, 130, stages))

    def test_totals(self):
        pa = self.pa
        self.assertAlmostEqual(pa.rice_kg, 3.5)
        self.assertAlmostEqual(pa.koji_kg, 0.875)
        self.assertAlmostEqual(pa.kakemai_kg, 2.625)
        self.assertAlmostEqual(pa.water_l, 4.55)
        self.assertEqual(pa.problems, [])

    def test_stages_match_spreadsheet(self):
        # Reis kg, Koji kg, Kakemai %, Kakemai kg, Wasser L, Koji-Buai, Kumimizu
        expected = [(0.315, 0.0875, 8.666666666666666, 0.2275, 0.364, 27.77777777777778, 115.55555555555556),
                    (0.525, 0.175, 13.333333333333334, 0.35, 0.637, 33.33333333333333, 121.33333333333333),
                    (1.05, 0.2625, 30.0, 0.7875, 1.274, 25.0, 121.33333333333333),
                    (1.61, 0.35, 48.0, 1.26, 2.275, 21.739130434782606, 141.30434782608694)]
        for st, e in zip(self.pa.stages, expected):
            got = (st.rice_kg, st.koji_kg, st.kakemai_pct, st.kakemai_kg, st.water_l,
                   st.koji_buai, st.kumimizu)
            for g, x in zip(got, e):
                self.assertAlmostEqual(g, x, places=9)
        yodan = self.pa.stages[4]
        self.assertEqual((yodan.rice_kg, yodan.koji_buai, yodan.kumimizu), (0, None, None))

    def test_share_check(self):
        bad = R.amounts(R.Plan(3.5, stages=[R.Stage("Moto", 10, 50, 10), R.Stage("Tome", 85, 50, 90)]))
        self.assertIn("rice shares add up to 95 %, not 100 %", bad.problems)
        self.assertIn("Moto: more koji rice than rice", bad.problems)

    def test_additions(self):
        got = [R.addition_amount(a, self.pa) for a in R.DEFAULT_ADDITIONS]
        for g, x in zip(got, (2.2022, 0.34125, 2.5025)):
            self.assertAlmostEqual(g, x, places=9)
        self.assertEqual(R.lactic_product_g(2.2022, 60), 3.23)
        alt = R.AdditionSpec("Lactic acid 88 % (moto water)", 6 / 0.88, "water_stage", stage="Moto")
        self.assertAlmostEqual(R.addition_amount(alt, self.pa), 2.481818181818, places=9)

    def test_yeast(self):
        cells = R.yeast_cells(3.5, factor=4)
        self.assertEqual(cells, 42e9)
        self.assertAlmostEqual(R.yeast_grams(cells, 1e10), 4.2)
        self.assertAlmostEqual(R.yeast_grams(cells, 1.57e9), 26.751592356687897, places=9)
        self.assertAlmostEqual(R.yeast_grams(cells, 1e11 / (96 + 32)), 53.76, places=9)
        self.assertAlmostEqual(R.yeast_grams(cells, 1e11 / 43), 18.06, places=9)

    def test_yield_and_dilution(self):
        v = R.expected_yield_l(50, 4.55, 0.875, 2.625)
        self.assertAlmostEqual(v, 4.6375)
        self.assertAlmostEqual(R.water_for_abv(v, 18, 16), 0.5796875)
        cs = R.cost_summary([R.CostLine("Rice", 3500, 4.78 / 1000), R.CostLine("Water", 4550, 0.29 / 1000)])
        self.assertAlmostEqual(cs["total"], 16.73 + 1.3195)


class Rice(unittest.TestCase):
    def test_koji_batch(self):
        tare_cloth, tare_bowl, tare_baskets = 58, 645, 349
        rep = rice.stage_report(500, {"soaked": rice.net(724, [tare_cloth]),
                                      "steamed": rice.net(2321, [1628]),
                                      "dekoji": rice.net(2195, [1628])})
        self.assertEqual(rep["soaked"], {"weight_g": 666, "gain_pct": 33.2, "diff_pct": 3.2})
        self.assertEqual(rep["steamed"]["gain_pct"], 38.6)
        self.assertEqual(rep["steamed"]["diff_pct"], -1.4)
        self.assertEqual(rep["dekoji"]["diff_pct"], -6.6)
        tome = rice.stage_report(1260, {"soaked": rice.net(2245, [150, tare_baskets]),
                                        "steamed": rice.net(2454, [tare_bowl])})
        self.assertEqual(tome["soaked"]["weight_g"], 1746)
        self.assertEqual((tome["soaked"]["gain_pct"], tome["soaked"]["diff_pct"]), (38.6, 8.6))
        self.assertEqual((tome["steamed"]["gain_pct"], tome["steamed"]["diff_pct"]), (43.6, 3.6))

    def test_dry_equivalent(self):
        w = {"soaked": 666, "steamed": 693, "dekoji": 567}
        self.assertAlmostEqual(rice.dry_equivalent(567, 500, w), 500)
        self.assertAlmostEqual(rice.dry_equivalent(200, 500, w), 176.36684303350973)
        self.assertEqual(rice.dry_equivalent(200, 500, {}), 200)


class Water(unittest.TestCase):
    def setUp(self):
        self.base = W.blend(W.WATERS["saskia_loeningen"])
        self.v = W.profile(self.base, {"epsom": 0.075})

    def test_profile_matches_spreadsheet(self):
        v = self.v
        self.assertAlmostEqual(v["Ca"], 29.2)
        self.assertAlmostEqual(v["Mg"], 10.49575, places=9)
        self.assertAlmostEqual(v["SO4"], 75.73125, places=9)
        self.assertAlmostEqual(v["hardness"], 6.498319989248695, places=9)
        self.assertAlmostEqual(v["hardness"] * W.DH_TO_CACO3, 115.9820151681107, places=6)

    def test_evaluation_matches_spreadsheet(self):
        ev = {e.row: (e.status, e.target) for e in W.evaluate(self.v)}
        self.assertEqual(ev, {
            "Ca": ("above", "off_target"), "Mg": ("in", "off_target"),
            "Na": ("in", "no_target"), "K": ("in", "no_target"),
            "Cl": ("above", "off_target"), "SO4": ("in", "below_target"),
            "HCO3": ("in", "reached"), "hardness": ("above", "above_target")})
        pos = {e.row: e.position for e in W.evaluate(self.v)}
        self.assertAlmostEqual(pos["Ca"], 1.2198275862068964, places=9)

    def test_shopping_list(self):
        a = replace(W.WATERS["saskia_loeningen"], price_per_l=0.15)
        salts = dict(W.SALTS)
        W.SALTS["epsom"] = replace(salts["epsom"], price_per_kg=2.0)
        try:
            sl = W.shopping_list(4.55, a, W.WATERS["volvic"], 1.0, {"epsom": 0.075})
        finally:
            W.SALTS.update(salts)
        self.assertEqual(sl["items"][0]["bottles"], 4)
        self.assertAlmostEqual(sl["items"][1]["amount"], 0.34125)
        self.assertAlmostEqual(sl["total"], 0.6831825)
        self.assertAlmostEqual(sl["per_l"], 0.15015)

    def test_quality(self):
        self.assertEqual(W.quality(W.WATERS["saskia_loeningen"]), {"fe": "ok", "mn": "ok"})
        self.assertEqual(W.quality(W.WATERS["volvic"])["fe"], "unknown")

    def test_more_water_than_planned(self):
        doses = W.doses_for_volume({"epsom": 0.34125}, 4.85)
        v = W.profile(self.base, doses)
        self.assertAlmostEqual(v["SO4"], 46.5 + 0.34125 * 0.38975 * 1000 / 4.85, places=9)
        self.assertLess(self.v["SO4"] - v["SO4"], 2.0)

    def test_optimizer_blends_into_every_band(self):
        s = W.optimize(W.WATERS["saskia_loeningen"], ["epsom", "gypsum", "k2so4"],
                       water_b=W.WATERS["distilled"])
        self.assertTrue(all(e.status == "in" for e in s.evaluation))
        self.assertLess(s.share_a, 0.83)       # Ca and Cl need dilution
        self.assertEqual(s.notes, {})

    def test_optimizer_explains_what_salts_cannot_fix(self):
        s = W.optimize(W.WATERS["saskia_loeningen"], ["epsom"])
        self.assertEqual(s.share_a, 1.0)
        self.assertEqual(set(s.notes), {"Ca", "Cl"})
        self.assertEqual({e.row for e in s.evaluation if e.status != "in"}, {"Ca", "Cl"})

    def test_priority_raises_sulfate(self):
        prof = dict(W.DEFAULT_PROFILE)
        plain = W.optimize(W.WATERS["saskia_loeningen"], ["epsom", "gypsum", "k2so4"],
                           water_b=W.WATERS["distilled"])
        prof["SO4"] = replace(prof["SO4"], weight=3)
        prio = W.optimize(W.WATERS["saskia_loeningen"], ["epsom", "gypsum", "k2so4"],
                          water_b=W.WATERS["distilled"], prof=prof)
        self.assertGreater(prio.values["SO4"], plain.values["SO4"] + 3)
        self.assertTrue(all(e.status == "in" for e in prio.evaluation))


if __name__ == "__main__":
    unittest.main()
