"""Tests for the Analysis view (sake/multi.py, analysis_api.py): series of
valid measurements, whole days inside a batch's span only, the spread per
day, a reference course from the spread (SD floor, at least two batches),
key figures, the API with CSV, and the origin an import leaves on a batch."""

import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

from sake import multi as M            # noqa: E402

try:
    import flask
except ImportError:
    flask = None

DAY = 86400


class Multi(unittest.TestCase):
    def test_series_and_days(self):
        rows = [{"moromi_day": 2.5, "day": 12.5, "baume": 6.0, "excluded": False},
                {"moromi_day": 1.0, "day": 11.0, "baume": 8.0, "excluded": False},
                {"moromi_day": 4.5, "day": 14.5, "baume": 2.0, "excluded": False},
                {"moromi_day": 3.0, "day": 13.0, "baume": 99.0, "excluded": True},
                {"moromi_day": None, "day": 5.0, "baume": 12.0, "excluded": False}]
        s = M.series(rows, "baume")
        self.assertEqual(s, [(1.0, 8.0), (2.5, 6.0), (4.5, 2.0)])
        self.assertEqual(M.series(rows, "baume", "day")[0], (5.0, 12.0))
        d = M.on_days(s)
        self.assertEqual(sorted(d), [1, 2, 3, 4])                     # not 5: beyond the last measurement
        self.assertAlmostEqual(d[2], 8.0 - 2.0 * (1 / 1.5))
        self.assertAlmostEqual(d[3], 6.0 - 4.0 * 0.25)
        self.assertEqual(M.on_days([(2.2, 5.0)]), {})
        self.assertEqual(M.on_days([(2.0, 5.0)]), {2: 5.0})

    def test_stats_and_band(self):
        self.assertEqual(M.stats([None, "x"]), {"n": 0, "mean": None, "sd": None, "min": None, "max": None})
        self.assertEqual(M.stats([3.0]), {"n": 1, "mean": 3.0, "sd": None, "min": 3.0, "max": 3.0})
        s = M.stats([2.0, 4.0, 6.0])
        self.assertEqual((s["n"], s["mean"], s["sd"], s["min"], s["max"]), (3, 4.0, 2.0, 2.0, 6.0))
        b = M.band({1: {1: 8.0, 2: 6.0}, 2: {2: 7.0, 3: 5.0}})
        self.assertEqual([(p["x"], p["n"], p["mean"]) for p in b], [(1, 1, 8.0), (2, 2, 6.5), (3, 1, 5.0)])

    def test_reference(self):
        mk = lambda bid, vals: {"id": bid, "rows": [{"moromi_day": float(d), "baume": v, "abv": a, "excluded": False}
                                                    for d, v, a in vals]}
        batches = [mk(1, [(1, 8.0, 2.0), (2, 6.0, 5.0), (3, 4.0, 8.0)]),
                   mk(2, [(1, 8.1, 2.0), (2, 5.0, 6.0)]),
                   mk(3, [(2, 7.0, None)])]
        ref = M.reference(batches, "R")
        pts = {p["mday"]: p for p in ref["points"]}
        self.assertEqual(sorted(pts), [1, 2])                         # day 3: one batch only
        self.assertEqual((pts[1]["baume"], pts[1]["baume_sd"]), (8.05, 0.2))      # SD 0.07 → the floor
        self.assertEqual((pts[1]["abv"], pts[1]["abv_sd"]), (2.0, 0.3))
        self.assertEqual((pts[2]["baume"], pts[2]["baume_sd"]), (6.0, 1.0))
        self.assertEqual(pts[2]["abv"], 5.5)

    def test_figures(self):
        t0 = 1_000_000.0
        tome = t0 + 10 * DAY
        a = {"settings": {"tomezoe_ts": tome},
             "yield": {"pressed": {"ts": tome + 20 * DAY, "l_per_kg_rice": 1.6, "kasu_pct": 35.0}},
             "rows": [{"ts": tome + 2 * DAY, "baume": 7.0, "abv": 5.0, "delta_be": 0.9, "excluded": False},
                      {"ts": tome + 10 * DAY, "baume": 1.0, "abv": 14.0, "delta_be": 0.6, "excluded": False},
                      {"ts": tome + 12 * DAY, "baume": 9.0, "abv": 1.0, "delta_be": 3.0, "excluded": True},
                      {"ts": tome + 25 * DAY, "baume": -1.0, "abv": 18.0, "delta_be": 0.1, "excluded": False}],
             "temps": [[t0, 20.0], [tome, 10.0], [tome + 10 * DAY, 14.0], [tome + 20 * DAY, 10.0], [tome + 30 * DAY, 30.0]],
             "finishing": {"latest": {"abv": {"value": 17.5, "ts": 1}, "smv": {"value": 3.0, "ts": 1},
                                      "acidity": {"value": 1.6, "ts": 1}}},
             "costs": {"per_l_genshu": 4.2}, "tastings": {"rating": 7.5, "rows": [{}, {}], "ssi": "junshu"}}
        f = M.figures({"amounts": {"rice_g": 3500.0, "koji_g": 875.0, "water_ml": 4550.0}}, a)
        self.assertEqual((f["rice_kg"], f["koji_pct"], f["water_ratio"]), (3.5, 25.0, 1.3))
        self.assertEqual((f["moromi_days"], f["temp_max"], f["temp_mean"]), (21.0, 14.0, 12.0))
        self.assertEqual((f["drop_max"], f["baume_end"], f["abv_end"]), (0.9, 1.0, 14.0))   # before pressing, valid only
        self.assertEqual((f["abv"], f["smv"], f["acidity"], f["amino"]), (17.5, 3.0, 1.6, None))
        self.assertEqual((f["l_per_kg"], f["kasu_pct"], f["cost_l"], f["rating"], f["tastings"], f["ssi"]),
                         (1.6, 35.0, 4.2, 7.5, 2, "junshu"))
        empty = M.figures({}, {})
        self.assertTrue(all(v is None for v in empty.values()))
        t = M.figure_table({1: f, 2: {**f, "rice_kg": 4.5}})
        r = next(x for x in t if x["key"] == "rice_kg")
        self.assertEqual((r["values"], r["stats"]["mean"], r["stats"]["n"]), ({1: 3.5, 2: 4.5}, 4.0, 2))

    @unittest.skipIf(flask is None, "Flask not installed")
    def test_api(self):
        import brewing
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        brewing.init(tmp.name)
        app = flask.Flask(__name__)
        app.register_blueprint(brewing.bp)
        c = app.test_client()
        ids = []
        for i, drop in enumerate((1.0, 1.4)):
            bid = c.post("/api/batches", json={"name": f"b{i}", "template_id": 1}).get_json()["id"]
            c.post(f"/api/batches/{bid}/start", json={"ts": 1_000_000})
            for d in range(0, 30, 3):
                c.post(f"/api/batches/{bid}/events", json={"ts": 1_000_000 + (d + 0.5) * DAY, "kind": "measurement",
                                                             "data": {"brix": max(4.0, 20 - drop * d), "sg": 1.06 - 0.003 * d},
                                                             "note": ""})
            ids.append(bid)
        planned = c.post("/api/batches", json={"name": "planned", "template_id": 1}).get_json()["id"]
        lst = c.get("/api/analysis/batches").get_json()
        self.assertEqual(sorted(x["name"] for x in lst), ["b0", "b1"])
        self.assertEqual(lst[0]["measurements"], 10)
        a = c.get(f"/api/analysis?ids={ids[0]},{ids[1]},{planned},x").get_json()
        self.assertEqual([b["name"] for b in a["batches"]], ["b0", "b1"])
        be = a["courses"]["baume"]
        self.assertEqual(sorted(be["series"]), [str(ids[0]), str(ids[1])])
        self.assertTrue(any(p["n"] == 2 and p["sd"] is not None for p in be["band"]))
        self.assertEqual(a["axis"], "mday")
        self.assertEqual(c.get(f"/api/analysis?ids={ids[0]}&axis=day").get_json()["axis"], "day")
        fig = {r["key"]: r for r in a["figures"]}
        self.assertEqual(fig["rice_kg"]["stats"]["n"], 2)
        csv = c.get(f"/api/analysis/figures.csv?ids={ids[0]},{ids[1]}").get_data(as_text=True)
        self.assertTrue(csv.startswith("sep=;"))
        self.assertIn("Rice in all;kg;3,5;3,5;2;3,5", csv)
        self.assertIn("Rice in all,kg,3.5", c.get(f"/api/analysis/figures.csv?ids={ids[0]}&point=1").get_data(as_text=True))
        # a reference from the spread
        self.assertEqual(c.post("/api/analysis/reference", json={"ids": [ids[0]], "name": "R"}).status_code, 400)
        r = c.post("/api/analysis/reference", json={"ids": ids, "name": "From two"})
        self.assertEqual(r.status_code, 200)
        ref = c.get(f"/api/references/{r.get_json()['id']}").get_json()
        self.assertGreater(len(ref["points"]), 3)
        self.assertIn("From 2 batches (b0, b1)", ref["note"])
        self.assertTrue(all((p["baume_sd"] or 1) >= 0.2 for p in ref["points"]))
        self.assertEqual(c.post("/api/analysis/reference", json={"ids": ids, "name": "From two"}).status_code, 409)

    @unittest.skipIf(flask is None, "Flask not installed")
    def test_import_origin(self):
        import brewing
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        brewing.init(tmp.name)
        app = flask.Flask(__name__)
        app.register_blueprint(brewing.bp)
        c = app.test_client()
        bid = c.post("/api/batches", json={"name": "src", "template_id": 1}).get_json()["id"]
        c.post(f"/api/batches/{bid}/start", json={"ts": 1_000_000})
        x = c.get(f"/api/batches/{bid}/export.json").get_json()
        r = c.post("/api/import", json=x).get_json()
        new = r["batches"][0]["id"]
        o = c.get(f"/api/batches/{new}").get_json()["settings"]["origin"]
        self.assertEqual(o["exported"], x["exported"])
        self.assertIsNotNone(o["imported"])
        self.assertNotIn("origin", c.get(f"/api/batches/{bid}").get_json()["settings"])
        c.put(f"/api/batches/{new}", json={"settings": {"brix_offset": 0.5}})      # a change keeps it
        self.assertEqual(c.get(f"/api/batches/{new}").get_json()["settings"]["origin"], o)
        lst = {b["id"]: b for b in c.get("/api/analysis/batches").get_json()}
        self.assertEqual((lst[bid]["origin"], lst[new]["origin"]["exported"]), (None, x["exported"]))


if __name__ == "__main__":
    unittest.main()
