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

from sake import analysis as A, forecast as F, lp, plan as P, recipe as R, rice, schedule as S, water as W  # noqa: E402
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


class Dilution(unittest.TestCase):
    """Water added between two measurements: ΔBé split into fermentation and
    dilution; measurements converted to the water now."""
    D = A.DAY

    @staticmethod
    def sg_of(be):
        return 1 / (1 - be / 144.3)

    def setUp(self):
        self.s = A.Settings(start_ts=0, tomezoe_ts=0, water_l=4.0, rice_kg=3.5)
        self.base = [A.Addition(0, 4.0, 3.5)]                    # all stages: 4 L water, 3.5 kg dry rice

    def rows(self, adds, *bes):
        ms = [A.Measurement(ts=(i + 1) * self.D, sg=self.sg_of(be)) for i, be in enumerate(bes)]
        return A.evaluate(ms, self.s, additions=self.base + adds)

    def test_water_only(self):
        r1, r2 = self.rows([A.Addition(1.5 * self.D, 0.3)], 5.0, 4.24)
        f = 5.225 / 5.525                                       # total water (35 % bound) before / after
        be0 = A.baume(A.diluted_sg(self.sg_of(5.0), f))
        self.assertEqual(be0, 4.74)
        self.assertTrue(r2.diluted)
        self.assertEqual(r2.delta_be_measured, 0.76)
        self.assertEqual(r2.dilution_be, round(5.0 - be0, 2))
        self.assertEqual(r2.delta_be, round(be0 - 4.24, 2))    # fermentation only
        self.assertEqual(r1.baume_now, be0)                    # converted to the water now
        self.assertIsNone(r2.baume_now)
        fc = A.as_now([r1, r2])
        self.assertEqual((fc[0].baume, fc[1].baume), (be0, 4.24))
        self.assertEqual(fc[0].sg, r1.sg)                      # only Baumé / ABV converted

    def test_rice_addition_only_marked(self):
        r1, r2 = self.rows([A.Addition(1.5 * self.D, 0.3, 0.2)], 5.0, 4.24)
        self.assertTrue(r2.diluted)
        self.assertIsNone(r2.dilution_be)
        self.assertEqual(r2.delta_be, r2.delta_be_measured)
        self.assertIsNone(r1.baume_now)

    def test_negative_baume_moves_up(self):
        r1, r2 = self.rows([A.Addition(1.5 * self.D, 0.5)], -1.0, -1.2)
        self.assertLess(r2.dilution_be, 0)                     # water lifts a negative Baumé towards 0
        self.assertGreater(r1.baume_now, -1.0)
        self.assertGreater(r2.delta_be, r2.delta_be_measured)

    def test_no_water_unchanged(self):
        r1, r2 = self.rows([], 5.0, 4.24)
        self.assertFalse(r2.diluted)
        self.assertEqual((r2.delta_be, r2.delta_be_measured, r2.dilution_be), (0.76, 0.76, None))

    def test_now_basis(self):
        adds = [A.Addition(2.5 * self.D, 0.3)]                 # after the last measurement
        rows = self.rows(adds, 5.0, 4.24)
        nb = A.now_basis(rows, self.s, self.base + adds)
        self.assertEqual(nb["water_l"], 5.525)
        self.assertAlmostEqual(nb["baume"], A.baume(A.diluted_sg(self.sg_of(4.24), 5.225 / 5.525)), places=6)
        self.assertEqual(rows[1].baume_now, nb["baume"])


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
        # an addition per kg of a stage's rice; yeast as cells per kg of all rice (BrewSake.org calculator:
        # 12.5 t rice at the Kyokai standard 3e9 cells/kg, liquid yeast of 1.81e9 cells/ml: 20718 ml)
        p = P.normalize({"size": {"mode": "rice", "rice_g": 12.5e6}, "additions": [
            {"name": "Acid", "dose": 2, "basis": "rice_stage", "stage": "Hatsuzoe"},
            {"name": "Liquid yeast", "dose": R.PITCH_STANDARD, "basis": "cells_rice", "unit": "ml",
             "cells_per_unit": 1.81e9}]})
        a = P.compute(p)["additions"]
        self.assertAlmostEqual(a[0]["amount"], 2 * 0.15 * 12500)
        self.assertAlmostEqual(a[1]["amount"], 20718.23204, places=4)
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


SPRING = {"name": "Spring A", "values": {"Ca": 29.2, "Mg": 3.1, "Na": 14.9, "K": 1.5, "Cl": 34.7, "SO4": 46.5,
                                         "HCO3": 32.1, "NO3": 0.5, "Fe": 0.01, "Mn": 0.01, "Si": 8.6, "pH": 6.5},
          "price_l": 0.15}                                # the spreadsheet's spring water
DISTILLED = {"name": "Distilled", "values": {k: 0 for k in W.MEASURED}, "price_l": 0.29}
SALT_PRICES = {"epsom": 2.0, "gypsum": 3.0, "k2so4": 6.0}


def waters(*ds):
    out = []
    for i, d in enumerate(ds):
        out.append({**W.clean_source(d), "id": i + 1})
    return out


class LinearProgram(unittest.TestCase):
    def test_solve(self):
        x, f = lp.solve([-1, -1], [[1, 2], [3, 1]], [4, 6])
        self.assertAlmostEqual(f, -2.8)
        self.assertAlmostEqual(x[0], 1.6)
        x, f = lp.solve([1, 1], [[-1, -1]], [-2], [[1, -1]], [0.5])
        self.assertEqual([round(v, 9) for v in x], [1.25, 0.75])
        self.assertEqual(lp.solve([-1, 0], upper=[3, None])[0], [3.0, 0.0])
        self.assertEqual(lp.solve([1, 2, 3], A_eq=[[1, 1, 1], [2, 2, 2]], b_eq=[1, 2])[0], [1.0, 0.0, 0.0])
        with self.assertRaises(lp.Infeasible):
            lp.solve([1], [[1]], [-1])


class Water(unittest.TestCase):
    def setUp(self):
        self.prof = W.BUILTIN_PROFILES["okuda2022"]
        self.spring, self.dist = waters(SPRING, DISTILLED)

    def test_mix_matches_spreadsheet(self):
        r = W.mix([self.spring], [4.55], {"epsom": 0.075 * 4.55}, self.prof, SALT_PRICES)
        v = r["values"]
        self.assertAlmostEqual(v["Ca"], 29.2)
        self.assertAlmostEqual(v["Mg"], 10.49575, places=9)
        self.assertAlmostEqual(v["SO4"], 75.73125, places=9)
        self.assertAlmostEqual(v["hardness"], 6.498319989248695, places=9)
        self.assertAlmostEqual(v["hardness"] * W.DH_TO_CACO3, 115.9820151681107, places=6)
        self.assertEqual(r["items"][0]["bottles"], 4)                         # 1.5 L bottles
        self.assertAlmostEqual(r["cost"]["total"], 0.6831825)
        self.assertAlmostEqual(r["cost"]["per_l"], 0.15015)
        st = {p: e["status"] for p, e in r["eval"].items()}
        self.assertEqual((st["Ca"], st["Cl"], st["SO4"], st["hardness"], st["HCO3"], st["NO3"]),
                         ("bad", "bad", "tol", "bad", "ok", "none"))         # hardness 6.5 > 4.5 + 30 %
        self.assertIn("waters alone", r["notes"]["Ca"])

    def test_judge(self):
        lim = {"low": {"prio": "should", "value": 10.0, "tol": 20.0},
               "high": {"prio": "must", "value": 20.0, "tol": None}, "weight": 1.0}
        self.assertEqual(W.judge(15, lim)["status"], "ok")
        self.assertEqual((W.judge(9, lim)["status"], round(W.judge(9, lim)["dev_pct"], 6)), ("tol", 10.0))
        self.assertEqual(W.judge(7.9, lim)["status"], "bad")                   # beyond the 20 % tolerance
        self.assertEqual((W.judge(20.5, lim)["status"], W.judge(20.5, lim)["side"]), ("bad", "high"))
        self.assertEqual(W.judge(None, lim)["status"], "unknown")
        ign = W.clean_profile({})["limits"]["Ca"]
        self.assertEqual(W.judge(5, ign)["status"], "none")

    def test_clean_profile(self):
        p = W.clean_profile({"name": " x ", "limits": {"Ca": {"low": {"prio": "must", "value": "-3"},
                                                               "high": {"prio": "should", "value": "30", "tol": "10"},
                                                               "weight": "2"}, "nope": {}}})
        self.assertEqual(p["name"], "x")
        self.assertEqual(p["limits"]["Ca"]["low"]["prio"], "ignore")            # no valid value
        self.assertEqual(p["limits"]["Ca"]["high"], {"prio": "should", "value": 30.0, "tol": 10.0})
        self.assertEqual(p["limits"]["Ca"]["weight"], 2.0)
        self.assertNotIn("nope", p["limits"])
        self.assertAlmostEqual(W.hard_limit("high", p["limits"]["Ca"]["high"]), 33.0)

    def suggest(self, salts=("epsom", "gypsum", "k2so4"), prof=None, srcs=None):
        srcs = srcs or [self.spring, self.dist]
        prof = prof or self.prof
        out = {}
        for k, (sh, d) in W.suggest(srcs, list(salts), prof, SALT_PRICES).items():
            litres, grams = W.realize(sh, d, 4.55)
            out[k] = W.mix(srcs, litres, grams, prof, SALT_PRICES)
        return out

    def test_best_and_cheapest(self):
        s = self.suggest()
        best, cheap = s["best"], s["cheapest"]
        for r in (best, cheap):
            self.assertAlmostEqual(sum(r["litres"]), 4.55)
            self.assertEqual(r["count"]["bad"], 0)                             # every must limit holds
        self.assertLessEqual(best["values"]["hardness"], 4.5)
        self.assertLess(best["values"]["Ca"], 24.1)
        self.assertGreater(best["values"]["SO4"], cheap["values"]["SO4"] + 15)  # salts for sulfate
        self.assertEqual(cheap["grams"], {})                                   # no salt needed for the musts
        self.assertLess(cheap["cost"]["total"], best["cost"]["total"])
        self.assertGreater(cheap["litres"][0], best["litres"][0])             # more of the cheaper spring water
        self.assertTrue(all(abs(g * 100 - round(g * 100)) < 1e-9 for g in best["grams"].values()))

    def test_order_shifts_the_trade_off(self):
        def best(order, strength):
            sh, d = W.suggest([self.spring, self.dist], ["epsom"], self.prof, SALT_PRICES, order, strength)["best"]
            return W.mix([self.spring, self.dist], *W.realize(sh, d, 20), self.prof, SALT_PRICES)
        last = [k for k in W.DEFAULT_ORDER if k != "SO4"] + ["SO4"]
        for st in W.STRENGTHS:
            first, low = best(["SO4"], st), best(last, st)
            self.assertGreaterEqual(first["values"]["SO4"], low["values"]["SO4"] - 1e-6, st)
            self.assertEqual(first["count"]["bad"], 0)
        self.assertGreater(best(["SO4"], "strict")["values"]["SO4"], best(last, "strict")["values"]["SO4"] + 3)

    def test_more_waters_never_worse(self):
        """A water with a missing value is used only where nothing else does
        (the value is unknown, not 0); more waters to choose from: at least as
        close to the should limits (the misses of the ranked values)."""
        part = {**self.spring, "id": 3, "name": "Part", "values": {**self.spring["values"], "Fe": None, "Mn": None,
                                                                     "Mg": 1.0, "SO4": 5.0}, "price_l": 0.01}
        tap = {**W.clean_source({"name": "Tap", "values": {"Ca": 80, "Mg": 12, "Na": 20, "K": 3, "Cl": 40,
               "SO4": 70, "HCO3": 200, "NO3": 5, "Fe": 0.01, "Mn": 0.0, "Si": 7}, "price_l": 0.004, "tap": True}),
               "id": 4}

        def miss(srcs):
            sh, d = W.suggest(srcs, ["epsom", "gypsum"], self.prof, SALT_PRICES)["best"]
            r = W.mix(srcs, sh, d, self.prof, SALT_PRICES)
            return r, sum(e["dev_pct"] or 0 for e in r["eval"].values() if e["status"] in ("tol", "bad"))
        base, m0 = miss([self.spring, self.dist])
        more, m1 = miss([self.spring, self.dist, part, tap])
        self.assertLessEqual(m1, m0 + 0.5)
        self.assertEqual(more["count"]["unknown"], 0)                          # Part (no Fe, Mn) not used
        self.assertEqual(more["litres"][2], 0)
        for x in more["litres"]:                                               # no tiny shares
            self.assertTrue(x == 0 or x >= W.MIN_SHARE - 1e-9)

    def test_source_from_item_and_order(self):
        it = {"id": 7, "uid": "u", "name": "Spring", "note": "n",
              "data": {"kind": "bottled", "bottle_l": 2, "Ca": 12.5, "analysis": "2025"}}
        s = W.source_from_item(it, 0.6, "pcs")
        self.assertEqual((s["id"], s["uid"], s["price_l"], s["bottle_l"], s["values"]["Ca"], s["values"]["Mg"],
                          s["date"], s["tap"]), (7, "u", 0.3, 2.0, 12.5, None, "2025", False))
        t = W.source_from_item({"name": "Tap", "data": {"kind": "tap"}}, 0.004, "L")
        self.assertEqual((t["tap"], t["bottle_l"], t["price_l"]), (True, None, 0.004))
        self.assertIsNone(W.source_from_item({"name": "x", "data": {}}, 2, "kg")["price_l"])
        self.assertEqual(W.clean_order(["K", "K", "bogus", "SO4"])[:3], ["K", "SO4", "hardness"])
        self.assertEqual(sorted(W.clean_order(None)), sorted(W.KEYS))

    def test_rounding_keeps_the_limits(self):
        """realize_checked(): a salt rounded down where rounding up breaks a limit."""
        prof = W.clean_profile(self.prof)
        prof["limits"]["Mg"]["high"] = {"prio": "must", "value": 10.0, "tol": None}
        g_l = 10.0 / (W.salt_value("epsom", "Mg")) * 0.9999                    # Mg just below 10 mg/L
        srcs = [self.spring, self.dist]
        lit, g = W.realize_checked([0.0, 1.0], {"epsom": g_l}, 3.0, srcs, prof, SALT_PRICES)
        self.assertLessEqual(W.mix(srcs, lit, g, prof, SALT_PRICES)["values"]["Mg"], 10.0)
        self.assertEqual(W.realize_checked([0.5, 0.5], {}, 3.0, srcs, prof, SALT_PRICES), W.realize([0.5, 0.5], {}, 3.0))

    def test_conflicts_are_reported(self):
        r = self.suggest(salts=("epsom",), srcs=[self.spring])["best"]           # no softer water
        st = {p: e["status"] for p, e in r["eval"].items()}
        self.assertEqual((st["Ca"], st["Cl"]), ("bad", "bad"))
        self.assertIn("softer water", r["notes"]["Ca"])

    def test_missing_price_is_not_free(self):
        _, free, dear = waters(SPRING, {**SPRING, "name": "Spring B", "price_l": None},
                               {**SPRING, "name": "Spring C", "price_l": 0.4})
        s = W.suggest([free, self.spring, dear], [], self.prof, SALT_PRICES)
        self.assertGreater(s["cheapest"][0][1], 0.99)                      # B counts as dear as C

    def test_unknown_values(self):
        other = waters({"name": "Bottled", "values": {"Ca": 11.5, "Mg": 8, "Na": 11.6, "K": 6.2, "Cl": 13.5,
                                                      "SO4": 8.1, "HCO3": 71}})[0]
        r = W.mix([other], [1.0], {}, self.prof)
        self.assertEqual(r["eval"]["Fe"]["status"], "unknown")                 # not declared is not 0
        self.assertIn("Fe", r["unknown"])
        self.assertIsNone(r["water_price_l"])
        self.assertEqual(r["cost"]["missing"], ["Bottled"])

    def test_apply_to_plan(self):
        plan = P.normalize(None)                                               # has Epsom salt at the Moto
        plan["additions"].append({"id": "gyp", "name": "Gypsum CaSO4·2H2O", "dose": 0.1, "basis": "water_total",
                                  "unit": "g"})
        S.add_row(plan["tasks"], plan["stages"], "gyp", "Gypsum CaSO4·2H2O", "Tomezoe")
        epsom = next(t for t in plan["tasks"] if t["amounts"] == "add:epsom")
        out = W.apply_to_plan(P.normalize(plan), [self.spring, self.dist], [3.15, 1.4],
                              {"epsom": 0.23, "k2so4": 0.04}, "okuda2022", "Okuda")
        adds = {a["name"]: a for a in out["additions"]}
        self.assertNotIn("Gypsum CaSO4·2H2O", adds)                            # not in the blend: removed
        self.assertFalse(any(t["name"].startswith("Gypsum") for t in out["tasks"]))     # its task too
        self.assertAlmostEqual(adds["Epsom salt MgSO4·7H2O"]["dose"], round(0.23 / 4.55, 6))
        self.assertIn(epsom, out["tasks"])                                     # keeps its task
        k2 = adds["Potassium sulfate K2SO4"]
        at = S.added_at(P.normalize(out))
        self.assertEqual((k2["id"], at[k2["id"]]["stage"], at[k2["id"]]["offset"]), ("a1", "Moto", 0.0))   # new: first stage
        ids = [t["amounts"] for t in out["tasks"][:6]]
        self.assertEqual(ids, ["stage", "add:lactic", "add:epsom", "add:nutrient", "add:a1", ""])   # after the Moto's rows
        self.assertIn("Lactic acid 88 %", adds)                                # other additions stay
        w = out["water"]
        self.assertEqual([round(s["share"], 4) for s in w["sources"]], [0.6923, 0.3077])
        self.assertAlmostEqual(w["price_l"], (3.15 * 0.15 + 1.4 * 0.29) / 4.55)
        n = P.normalize(out)
        self.assertEqual(n["water"], w)
        self.assertIsNone(P.normalize(None)["water"])


if __name__ == "__main__":
    unittest.main()
