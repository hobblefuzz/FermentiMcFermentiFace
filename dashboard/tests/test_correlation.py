"""Tests for sake/correlation.py against values worked out by hand (and as
scipy / R give them): ranks with ties, Pearson, Spearman, Fisher's interval,
the exact and the random permutation test, partial correlation,
Benjamini-Hochberg, too few batches, no spread; and the correlation API."""

import math
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

from sake import correlation as CR     # noqa: E402

try:
    import flask
except ImportError:
    flask = None


class Correlation(unittest.TestCase):
    def test_coefficients(self):
        self.assertEqual(CR.ranks([10, 20, 20, 30]), [1, 2.5, 2.5, 4])
        self.assertEqual(CR.ranks([3, 1, 2]), [3, 1, 2])
        x, y = [1, 2, 3, 4, 5], [2, 4, 5, 4, 5]
        self.assertAlmostEqual(CR.pearson(x, y), 0.7745966692, places=9)      # scipy.stats.pearsonr
        self.assertAlmostEqual(CR.spearman(x, y), 0.7378647874, places=9)     # scipy.stats.spearmanr
        self.assertIsNone(CR.pearson([1, 2, 3], [5, 5, 5]))
        self.assertAlmostEqual(CR.pearson([1, 2, 3], [3, 2, 1]), -1.0)

    def test_interval(self):
        lo, hi = CR.ci(0.5, 20, "pearson")
        self.assertAlmostEqual(lo, math.tanh(math.atanh(0.5) - 1.959964 / math.sqrt(17)))
        self.assertAlmostEqual(lo, 0.0736, places=3)
        self.assertAlmostEqual(hi, 0.7720, places=3)
        lo2, hi2 = CR.ci(0.5, 20, "spearman")                  # a little wider (1.06)
        self.assertTrue(lo2 < lo and hi2 > hi)
        self.assertIsNone(CR.ci(0.5, 3))
        self.assertIsNone(CR.ci(0.5, 4, controls=1))
        self.assertIsNotNone(CR.ci(1.0, 10))                   # r = 1 does not break atanh

    def test_permutation(self):
        x = [1, 2, 3, 4, 5]
        self.assertAlmostEqual(CR.p_perm(x, x), 2 / 120)        # exact: only the order and its reverse
        self.assertEqual(CR.p_perm(x, [1, 1, 1, 1, 1]), None)
        x12 = list(range(12))
        self.assertAlmostEqual(CR.p_perm(x12, x12, "pearson"), 1 / 10001)      # random orders: (0 + 1) / (N + 1)
        noise = [3, 9, 1, 7, 5, 11, 0, 8, 2, 10, 6, 4]
        p1, p2 = CR.p_perm(x12, noise), CR.p_perm(x12, noise)
        self.assertEqual(p1, p2)                                # seeded: the same data, the same p
        self.assertTrue(0.05 < p1 <= 1)
        r = 2 / math.sqrt(14)                                   # t = 2 with df 10
        self.assertAlmostEqual(CR.p_t(r, 12), 0.07339, places=4)                # scipy.stats.t.sf(2, 10) * 2
        self.assertAlmostEqual(CR.p_t(0.9, 9), 0.000943, places=6)               # t = 5.46, df 7
        self.assertAlmostEqual(CR.p_t(0.0, 20), 1.0)
        self.assertEqual((CR.p_t(1.0, 6), CR.p_t(0.5, 2), CR.p_t(None, 9)), (0.0, None, None))

    def test_partial_bh_words(self):
        z = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
        x = [a + e for a, e in zip(z, [0.3, -0.2, 0.1, 0.4, -0.3, 0.2, -0.1, 0.3, -0.4, 0.1])]
        y = [2 * a + e for a, e in zip(z, [-0.2, 0.4, -0.3, 0.1, 0.2, -0.4, 0.3, -0.1, 0.2, -0.3])]
        xs, ys, zs = ({i: v[i] for i in range(10)} for v in (x, y, z))
        raw, part = CR.pair(xs, ys, "pearson"), CR.pair(xs, ys, "pearson", zs)
        self.assertGreater(raw["r"], 0.95)
        rxy, rxz, ryz = CR.pearson(x, y), CR.pearson(x, z), CR.pearson(y, z)   # the textbook formula
        self.assertAlmostEqual(part["r"], (rxy - rxz * ryz) / math.sqrt((1 - rxz ** 2) * (1 - ryz ** 2)))
        self.assertLess(part["r"], raw["r"] - 0.2)              # mostly z: taken out
        self.assertTrue(part["partial"])
        self.assertEqual([round(q, 4) for q in CR.bh([0.01, 0.04, 0.03, 0.005])], [0.02, 0.04, 0.04, 0.02])  # R p.adjust BH
        self.assertEqual(CR.bh([None, 0.5]), [None, 0.5])
        self.assertEqual((CR.strength(0.05), CR.strength(0.2), CR.strength(-0.4), CR.strength(0.7)),
                         ("no", "weak positive", "moderate negative", "strong positive"))

    def test_pair_limits(self):
        xs = {1: 1.0, 2: 2.0, 3: 3.0, 4: 4.0, 5: None, 6: 6.0}
        ys = {1: 2.0, 2: 1.0, 3: 4.0, 4: 3.0, 5: 5.0}
        r = CR.pair(xs, ys)
        self.assertEqual((r["n"], r["r"], r["too_few"], r["ids"]), (4, None, True, [1, 2, 3, 4]))
        flat = CR.pair({i: 1.0 for i in range(6)}, {i: float(i) for i in range(6)})
        self.assertEqual((flat["flat"], flat["r"]), ("x", None))
        ok = CR.pair({i: float(i) for i in range(6)}, {i: float(i % 3) for i in range(6)})
        self.assertEqual((ok["n"], ok["few"], ok["too_few"]), (6, True, False))
        self.assertTrue(ok["words"])
        m = CR.matrix({"a": {i: float(i) for i in range(6)}, "b": {i: float(-i) for i in range(6)},
                       "c": {i: float(i % 2) for i in range(6)}}, ["a", "b", "c"])
        cells = {(c["x"], c["y"]): c for c in m["cells"]}
        self.assertAlmostEqual(cells[("a", "b")]["r"], -1.0)
        self.assertEqual(len(cells), 3)
        self.assertTrue(all("q" in c for c in m["cells"]))

    @unittest.skipIf(flask is None, "Flask not installed")
    def test_within(self):
        lin = [(d, float(d), 2.0 * d) for d in range(1, 7)]
        g = {1: lin, 2: [(d, x + 10, y + 50) for d, x, y in lin], 3: [(1, 5.0, 5.0)]}   # 3: one day only, left out
        r = CR.within(g, "pearson")
        self.assertEqual((r["n"], r["batches"], r["ids"]), (12, 2, [1, 2]))
        self.assertAlmostEqual(r["r"], 1.0)
        self.assertAlmostEqual(r["r1x"], 0.5)              # centred -2.5…2.5: 8.75 / 17.5
        self.assertAlmostEqual(r["n_eff"], 12 * 0.75 / 1.25)
        self.assertEqual((r["too_few"], r["few"]), (False, True))     # 7.2 - 1 left
        self.assertEqual(r["p"], 0.0)
        self.assertAlmostEqual(r["points"][6]["cx"], -2.5)  # batch 2 around its own mean
        self.assertAlmostEqual(CR.within(g, "spearman")["r"], 1.0)
        one = CR.within({1: lin}, "pearson")                # 6 days with a trend: about 3.6 independent
        self.assertEqual((one["too_few"], one["r"]), (True, None))
        self.assertAlmostEqual(one["n_eff"], 3.6)
        alt = [(d, float((-1) ** d), float((-1) ** d) + 0.1 * (d % 3)) for d in range(1, 13)]
        a = CR.within({1: alt}, "pearson")                   # r1 of both negative: their product positive
        self.assertLess(a["n_eff"], 12)
        self.assertEqual(CR.within({1: [(d, float(d), 1.0) for d in range(1, 8)]})["flat"], "y")

    def test_day_values(self):
        from sake import multi as M
        rows = [{"moromi_day": 1, "baume": 8, "data": {"acidity": 1.0}}, {"moromi_day": 2.1, "baume": 7.4},
                {"moromi_day": 2.9, "baume": 7.0, "data": {"acidity": 1.2}}, {"moromi_day": 5, "baume": 6, "excluded": True},
                {"moromi_day": 6, "baume": 5.0}, {"moromi_day": None, "baume": 9}]
        self.assertEqual(M.day_values(rows, "baume"), {1: 8.0, 2: 7.4, 3: 7.0, 6: 5.0})
        self.assertEqual(M.day_values(rows, "acidity"), {1: 1.0, 3: 1.2})
        ch = M.changes({1: 8.0, 3: 7.0, 6: 5.0})
        self.assertEqual(ch, {3: -0.5})                     # 3 -> 6: more than MAX_GAP days
        pairs = M.day_pairs(rows, "baume", "baume", "value", "change", 1)
        self.assertEqual([(d, x) for d, x, _ in pairs], [(1, 8.0), (2, 7.4)])
        self.assertAlmostEqual(pairs[0][2], -0.6)

    def test_experiment(self):
        from sake import batch as B
        self.assertEqual(B.experiment({"what": " koji 25 % ", "var": "koji_pct", "vs": [3, "4", 3, "x", -1]}),
                         {"what": "koji 25 %", "var": "koji_pct", "vs": [3, 4]})
        self.assertIsNone(B.experiment({"what": "", "var": "", "vs": [1]}))
        self.assertIsNone(B.experiment({"var": "drop;table"}))          # not a key: nothing left
        self.assertEqual(B.experiment({"var": "stage:Hatsu%20zoe:temp"})["var"], "stage:Hatsu%20zoe:temp")   # a family
        self.assertEqual(B.experiment({"var": "at_day:baume:10.5"})["var"], "at_day:baume:10.5")
        s = B.clean_settings({"experiment": {"what": "x"}})
        self.assertEqual(B.clean_settings({"tracker": "t"}, base=s)["experiment"]["what"], "x")   # kept on other changes
        self.assertIsNone(B.clean_settings({"experiment": None}, base=s)["experiment"])

    def test_api(self):
        import brewing
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        brewing.init(tmp.name)
        app = flask.Flask(__name__)
        app.register_blueprint(brewing.bp)
        c = app.test_client()
        ids = []
        for i in range(6):
            bid = c.post("/api/batches", json={"name": f"b{i}", "template_id": 1}).get_json()["id"]
            c.post(f"/api/batches/{bid}/start", json={"ts": 1_000_000})
            c.post(f"/api/batches/{bid}/events", json={"ts": 1_000_000 + 40 * 86400, "kind": "analysis",
                                                         "data": {"abv": 15 + i, "acidity": 1.2 + 0.1 * i, "smv": (-1) ** i}})
            c.post(f"/api/batches/{bid}/events", json={"ts": 1_000_000 + 41 * 86400, "kind": "tasting",
                                                         "data": {"scores": {"acid": 1 + 0.5 * i}, "rating": 7}})
            ids.append(bid)
        q = ",".join(map(str, ids))
        v = c.get(f"/api/analysis/variables?ids={q}").get_json()
        self.assertEqual(len(v["batches"]), 6)
        self.assertEqual(v["values"]["acidity"][str(ids[2])], 1.4)
        self.assertIn("t_acid", [x["key"] for x in v["variables"]])
        by = {x["key"]: x for x in v["variables"]}                # the catalogue (sake/catalogue.py)
        self.assertEqual(v["groups"][:3], ["Plan", "Rice & koji", "Water"])
        self.assertTrue(by["acidity"]["core"] and not by["t_acid"]["core"])
        self.assertIn("日本酒度", by["smv"]["words"])
        self.assertTrue(all(x["group"] in v["groups"] and x["label"] for x in v["variables"]))
        r = c.get(f"/api/analysis/correlation?ids={q}&x=acidity&y=t_acid").get_json()
        self.assertEqual((r["n"], round(r["r"], 6), r["words"]), (6, 1.0, "strong positive"))
        self.assertAlmostEqual(r["p"], 2 / 720)
        self.assertEqual(len(r["points"]), 6)
        r = c.get(f"/api/analysis/correlation?ids={q}&x=acidity&y=rating").get_json()
        self.assertEqual((r["flat"], r["r"]), ("y", None))       # every rating 7
        r = c.get(f"/api/analysis/correlation?ids={q}&x=acidity&y=t_acid&control=abv&method=pearson").get_json()
        self.assertTrue(r["partial"])
        self.assertEqual(c.get(f"/api/analysis/correlation?ids={q}&x=acidity&y=acidity").status_code, 400)
        self.assertEqual(c.get(f"/api/analysis/correlation?ids={q}&x=nope&y=abv").status_code, 400)
        m = c.get(f"/api/analysis/matrix?ids={q}&vars=abv,acidity,smv,t_acid").get_json()
        self.assertEqual(len(m["cells"]), 6)
        self.assertEqual(c.get(f"/api/analysis/matrix?ids={q}&vars=abv").status_code, 400)
        csv = c.get(f"/api/analysis/variables.csv?ids={q}&point=1").get_data(as_text=True)
        self.assertIn("Polish ratio, kakemai [%]", csv.splitlines()[0])     # the core ones
        self.assertNotIn("Acidity (mean)", csv.splitlines()[0])
        self.assertEqual(len(csv.splitlines()), 7)
        long_ = c.get(f"/api/analysis/variables.csv?ids={q}&point=1&long=1").get_data(as_text=True).splitlines()
        self.assertEqual(long_[0], "batch,started,origin,group,quantity,unit,key,value")
        self.assertIn("b2,", next(x for x in long_ if ",t_acid," in x and x.startswith("b2,")))
        # the experiment mark and the day values
        c.put(f"/api/batches/{ids[0]}", json={"settings": {"experiment": {"what": "more koji", "var": "koji_pct", "vs": [ids[1]]}}})
        lst = {b["id"]: b for b in c.get("/api/analysis/batches").get_json()}
        self.assertEqual(lst[ids[0]]["experiment"], {"what": "more koji", "var": "koji_pct", "vs": [ids[1]]})
        self.assertIsNone(lst[ids[1]]["experiment"])
        v = c.get(f"/api/analysis/variables?ids={q}").get_json()
        self.assertIn("delta_be", [x["key"] for x in v["day_variables"]])
        bid = ids[0]
        t1 = c.get(f"/api/batches/{bid}/analysis").get_json()["settings"]["tomezoe_ts"]     # moromi day 1
        for d in range(1, 9):
            c.post(f"/api/batches/{bid}/events", json={"ts": t1 + (d - 1) * 86400 + 3600, "kind": "measurement", "data": {
                "brix": 20 - d, "sg": 1.06 - 0.005 * d, "acidity": 1.0 + 0.1 * d + 0.05 * (d % 2), "amino": 0.8 + 0.07 * d}})
        r = c.get(f"/api/analysis/days?ids={bid}&x=acidity&y=amino").get_json()
        self.assertEqual((r["n"], r["batches"], r["xmode"], r["lag"]), (8, 1, "value", 0))
        self.assertEqual([p["day"] for p in r["points"]], list(range(1, 9)))
        self.assertEqual(r["points"][0]["name"], "b0")
        r = c.get(f"/api/analysis/days?ids={bid}&x=acidity&y=amino&xmode=change&ymode=change&lag=1").get_json()
        self.assertEqual((r["n"], r["lag"]), (6, 1))         # changes from day 2, y one day later
        self.assertEqual(c.get(f"/api/analysis/days?ids={bid}&x=acidity&y=acidity").status_code, 400)
        self.assertEqual(c.get(f"/api/analysis/days?ids={bid}&x=nope&y=amino").status_code, 400)
        self.assertEqual(c.get(f"/api/analysis/days?ids={bid}&x=acidity&y=amino&lag=9").get_json()["lag"], 0)
        # families: with a number (asked for), from the data (stages, additions)
        from urllib.parse import quote
        v = c.get(f"/api/analysis/variables?ids={q}&keys=at_day:baume:3,at_day:baume:999,nope").get_json()
        self.assertIsNotNone(v["values"]["at_day:baume:3"][str(bid)])
        self.assertIsNone(v["values"]["at_day:baume:3"][str(ids[1])])
        self.assertNotIn("at_day:baume:999", v["values"])
        self.assertIn("at_day:baume", {x["key"]: x for x in v["variables"]})
        for i, b in enumerate(ids):
            for st, kg, kk, w in (("Moto", 60 + i, 0, 300), ("Hatsuzoe", 50, 100 + 10 * i, 600)):
                c.post(f"/api/batches/{b}/events", json={"ts": 1_000_000 + 3600 * (1 if st == "Moto" else 30), "kind": "addition",
                       "data": {"stage": st, "koji_g": kg, "kakemai_g": kk, "water_ml": w,
                                "extras": [{"name": "Lactic acid 88 %", "amount": 0.9 + 0.1 * i, "unit": "g"}] if st == "Moto" else []}})
        v = c.get(f"/api/analysis/variables?ids={q}").get_json()
        keys = {x["key"]: x for x in v["variables"]}
        moto = f"stage:{quote('Moto', safe='')}:water"
        self.assertEqual((keys[moto]["group"], keys[moto]["label"]), ("Stages", "Moto: water"))
        self.assertAlmostEqual(v["values"][moto][str(ids[0])], 100 / 3)
        lac = "add:" + quote("Lactic acid 88 %", safe="") + ":" + quote("g/L water", safe="")
        self.assertAlmostEqual(v["values"][lac][str(ids[2])], 1.1 / 0.9)          # per litre of all water
        r = c.get(f"/api/analysis/correlation?ids={q}&x={quote(lac)}&y=acidity").get_json()
        self.assertEqual((r["x"], r["n"], round(r["r"], 6)), (lac, 6, 1.0))
        self.assertEqual(c.get(f"/api/analysis/correlation?ids={q}&x=stage:nope:water&y=acidity").status_code, 400)
        m = c.get(f"/api/analysis/matrix?ids={q}&vars={quote(lac)},acidity,{quote('at_day:baume:3')}").get_json()
        self.assertEqual(len(m["cells"]), 3)
        # what goes with acidity: the additions only among all quantities; the categories that tell batches apart
        rk = c.get(f"/api/analysis/ranking?ids={q}&y=acidity").get_json()
        self.assertEqual((rk["y"], rk["scope"], rk["batches"]), ("acidity", "core", 6))
        self.assertNotIn(lac, [r["key"] for r in rk["rows"]])
        rk = c.get(f"/api/analysis/ranking?ids={q}&y=acidity&scope=all").get_json()
        row = next(r for r in rk["rows"] if r["key"] == lac)
        self.assertEqual((row["n"], round(row["r"], 6), row["linked"], row["q"]), (6, 1.0, "same", None))   # a straight line
        self.assertEqual(rk["tests"], len([r for r in rk["rows"] if not r["linked"]]))
        rk = c.get(f"/api/analysis/ranking?ids={q}&y={quote(moto)}&scope=all").get_json()
        self.assertNotIn(moto.replace("Moto", "Hatsuzoe"), [r["key"] for r in rk["rows"]])   # the same share in all
        self.assertGreaterEqual(rk["flat"], 1)
        self.assertEqual(c.get(f"/api/analysis/ranking?ids={q}&y=nope").status_code, 400)
        self.assertEqual(v["categories"], [])          # one template, all own and running: nothing tells them apart
        c.post(f"/api/batches/{ids[0]}/finish", json={})
        v = c.get(f"/api/analysis/variables?ids={q}").get_json()
        self.assertEqual([(x["key"], x["values"][str(ids[0])]) for x in v["categories"]], [("status", "finished")])


class Catalogue(unittest.TestCase):
    def test_quantities(self):
        """Each quantity once; the key figures are the core ones; every batch quantity is one sake/multi.py
        figures gives (the tasting means once there are tastings); every day value one day_values knows."""
        from sake import catalogue as CAT
        from sake import multi as M
        for qs in (CAT.BATCH, CAT.DAY):
            self.assertEqual(len({q.key for q in qs}), len(qs))
            self.assertTrue(all(q.group in CAT.GROUPS for q in qs))
        self.assertEqual([f[0] for f in M.FIGURES], [q.key for q in CAT.BATCH if q.core])
        self.assertEqual([v[0] for v in M.VARIABLES], [q.key for q in CAT.BATCH])
        made = set(M.figures({"amounts": {}, "plan": {}}, {}))
        self.assertEqual({q.key for q in CAT.BATCH} - made, {q.key for q in CAT.BATCH if q.key.startswith("t_")})
        row = {"moromi_day": 3, "baume": 5.0, "abv": 8.0, "smv": -50, "bmd": 15.0, "dissolution": 40.0, "molality": 1.0,
               "delta_be": 1.0, "temp_mean": 12.0, "temp_max": 13.0, "data": {"acidity": 1.5, "amino": 1.0}}
        for q in CAT.DAY:
            self.assertEqual(list(M.day_values([row], q.key)), [3], q.key)


class Ranking(unittest.TestCase):
    def test_rank(self):
        """y against every other quantity: by p, q over the tests; too few, flat, linked by construction and
        straight lines of y apart."""
        from sake import correlation as CR
        ids = range(1, 9)
        y = {i: float(i) for i in ids}
        table = {"y": y, "good": {i: i + (0.5 if i % 2 else -0.5) for i in ids},
                 "noise": {i: [3, 1, 4, 1, 5, 9, 2, 6][i - 1] for i in ids}, "twice": {i: 2 * i + 1.0 for i in ids},
                 "few": {i: (i if i < 4 else None) for i in ids}, "flat": {i: 1.0 for i in ids},
                 "sib": {i: -float(i) ** 2 for i in ids}}
        res = CR.rank(table, "y", list(table), "spearman", lambda k: "src" if k == "sib" else None)
        keys = [r["key"] for r in res["rows"]]
        self.assertEqual(keys[:2], ["good", "noise"])
        self.assertEqual(set(keys[2:]), {"twice", "sib"})
        by = {r["key"]: r for r in res["rows"]}
        self.assertEqual((by["twice"]["linked"], by["sib"]["linked"], by["sib"]["q"]), ("same", "src", None))
        self.assertEqual((res["tests"], res["too_few"], res["flat"]), (2, 1, 1))
        self.assertLessEqual(by["good"]["q"], by["noise"]["q"])
        self.assertAlmostEqual(by["good"]["q"], min(1.0, by["good"]["p"] * 2))
        self.assertAlmostEqual(by["sib"]["r"], -1.0)

    def test_sources(self):
        from sake import catalogue as CAT
        self.assertEqual({CAT.source(k) for k in ("cost_l", "cost_rice")}, {"costs"})
        self.assertEqual({CAT.source(k) for k in ("baume_end", "at_day:smv:10", "reach:baume:0", "drop_max")}, {"baume"})
        self.assertEqual(CAT.source(CAT.stage_q("Moto", "rice").key), "stage_rice")
        self.assertIsNone(CAT.source(CAT.stage_q("Moto", "temp").key))
        self.assertIsNone(CAT.source("acidity"))
        self.assertTrue(all(CAT.source(k) in CAT.SOURCES for k in ("w_Ca", "kr_hours", "temp_min", "kake_soak", "koji_dekoji")))

    def test_categories(self):
        """The item (or a text field) of the largest amount per category."""
        from sake import multi as M
        a = {"lots": [{"kind": "kakemai", "lots": [{"inv_lot": 1, "qty": 100}, {"inv_lot": 2, "qty": 300}]},
                      {"kind": "koji", "lots": [{"inv_lot": 1, "qty": 50}], "kin_lots": [{"inv_lot": 3, "qty": 1}]}],
             "additions": [{"extras": [{"lots": [{"inv_lot": 4, "qty": 5}, {"inv_lot": 5, "qty": 2}]}]}]}
        ctx = {"inv": {1: {"category": "rice", "item": "Yamada", "values": {"variety": "Yamadanishiki"}},
                       2: {"category": "rice", "item": "Omachi", "values": {"variety": "Omachi"}},
                       3: {"category": "micro", "kind": "koji_kin", "item": "Hishiroku"},
                       4: {"category": "micro", "kind": "yeast", "item": "K7"},
                       5: {"category": "chem", "item": "Lactic acid"}},
               "fields": {"rice": [{"key": "variety", "label": "Variety", "type": "text"},
                                   {"key": "protein_g", "label": "Protein", "type": "number"}]}}
        c = M.categories(a, ctx)
        self.assertEqual({k: v for k, (_, v) in c.items()}, {"rice_kake": "Omachi", "rice_koji": "Yamada",
                         "koji_kin": "Hishiroku", "yeast": "K7", "catfield:rice:variety": "Omachi"})
        self.assertEqual(c["catfield:rice:variety"][0], "Rice used: Variety")
        self.assertIsNone(M.categories({}, {})["yeast"][1])


class Families(unittest.TestCase):
    """The quantities beyond the plan and the course (sake/multi.py): rice and koji, the water blend, after
    pressing, costs by category, the families from the data and those with a number."""

    def test_rice_water_after_costs(self):
        from sake import multi as M
        from sake import water as W
        a = {"lots": [
            {"id": 1, "kind": "kakemai", "input_g": 1000, "report": {"soaked": {"gain_pct": 30}, "steamed": {"gain_pct": 40}},
             "lots": [{"inv_lot": 5, "qty": 1000}]},
            {"id": 2, "kind": "kakemai", "input_g": 3000, "report": {"soaked": {"gain_pct": 34}}, "soak_h": 1.5},
            {"id": 3, "kind": "koji", "input_g": 500, "report": {"dekoji": {"gain_pct": 18}}, "kin_g": 0.5,
             "lots": [{"inv_lot": 6, "qty": 500}]}],
            "yield": {"pressed": {"volume_l": 5.0}},
            "finishing": {"pressed_ts": 1000.0, "steps": [
                {"kind": "dilution", "ts": 2000.0, "data": {"water_ml": 500}},
                {"kind": "step", "ts": 3000.0, "data": {"step": "hiire", "temp_c": 65, "pu": {"result": {"pu": 30}}}},
                {"kind": "step", "ts": 4000.0, "data": {"step": "storage", "temp_c": 10}},
                {"kind": "step", "ts": 1000.0 + 20 * 86400, "data": {"step": "bottling"}}]},
            "costs": {"genshu_l": 5.0, "lines": [{"item_id": 5, "cost": 20.0}, {"key": "water", "cost": 1.0},
                                                 {"item_id": 9, "cost": 4.0, "consumable": True}, {"key": "item", "cost": 7.0}]}}
        ctx = {"inv": {5: {"category": "rice", "values": {"polish_pct": 60}}, 6: {"category": "rice", "values": {"polish_pct": 50}}},
               "koji": {3: {"hours": 44.0, "core_max": 41.5}}, "items": {5: "rice", 9: "cons"},
               "waters": {"u1": W.clean_source({"values": {"Ca": 20, "Mg": 5}}), "B": W.clean_source({"values": {"Ca": 40}})}}
        plan = {"water": {"sources": [{"uid": "u1", "name": "A", "share": 0.5}, {"name": "B", "share": 0.5}],
                          "salts": {"epsom": 0.1}}}
        f = M.figures({"amounts": {}, "plan": plan}, a, ctx)
        self.assertAlmostEqual(f["kake_soak"], 33.0)                    # by dry input
        self.assertEqual((f["kake_steam"], f["kake_soak_h"], f["kake_polish"], f["koji_polish"]), (40, 1.5, 60, 50))
        self.assertEqual((f["koji_dekoji"], f["kin_used"], f["kr_hours"], f["kr_core_max"], f["kr_rh_mean"]),
                         (18, 1.0, 44.0, 41.5, None))
        self.assertAlmostEqual(f["w_Ca"], 30.0)
        self.assertIsNone(f["w_Mg"])                                     # unknown in one water
        self.assertIsNone(f["w_hardness"])
        self.assertAlmostEqual(f["dil_pct"], 10.0)
        self.assertEqual((f["pu"], f["hiire_temp"], f["hiire_n"], f["storage_temp"]), (30, 65, 1, 10))
        self.assertAlmostEqual(f["mature_days"], 20.0)
        self.assertEqual((f["cost_rice"], f["cost_water"], f["cost_cons"], f["cost_chem"]), (4.0, 0.2, 0.8, None))
        f = M.figures({"amounts": {}, "plan": {"water": {"sources": [{"name": "X", "share": 1}]}}}, {}, ctx)
        self.assertIsNone(f["w_Ca"])                                     # a water not in the inventory

    def test_dynamic_and_numbers(self):
        from sake import catalogue as CAT
        from sake import multi as M
        a = {"additions": [
            {"stage": "Moto", "ts": 0.0, "day": 0.0, "koji_dry_g": 100, "kakemai_dry_g": 0, "water_ml": 400,
             "extras": [{"name": "Lactic acid", "amount": 2.0, "unit": "ml", "lots": [{"inv_lot": 7, "qty": 2.0}]},
                        {"name": "Dry yeast", "amount": 5.0, "unit": "g", "lots": [{"inv_lot": 8, "qty": 5.0}]}]},
            {"stage": "Tome", "ts": 86400.0, "day": 1.0, "koji_dry_g": 100, "kakemai_dry_g": 300, "water_ml": 1600,
             "extras": [{"name": "Lactic acid", "amount": 2.0, "unit": "ml"}, {"name": "Salt", "amount": 1.0}]}],
            "lots": [{"id": 1, "kind": "kakemai", "input_g": 300, "lots": [{"inv_lot": 5, "qty": 100}, {"inv_lot": 6, "qty": 300}]}],
            "temps": [[3600.0, 10.0], [7200.0, 12.0], [86400.0 + 3600, 7.0], [86400.0 + 50000, 99.0]],
            "settings": {"tomezoe_ts": 86400.0},
            "rows": [{"moromi_day": 0.5, "baume": 1.0}, {"moromi_day": 1, "baume": 9.0}, {"moromi_day": 3, "baume": 5.0},
                     {"moromi_day": 5, "baume": 1.0, "excluded": True}, {"moromi_day": 6, "baume": -1.0}]}
        plan = {"additions": [{"name": "Lactic acid", "basis": "water_total"}, {"name": "Dry yeast", "basis": "cells_rice"}]}
        ctx = {"inv": {5: {"category": "rice", "values": {"protein_g": 6.0}}, 6: {"category": "rice", "values": {"protein_g": 8.0}},
                       7: {"category": "chem", "values": {"purity_pct": 88}},
                       8: {"category": "micro", "kind": "yeast", "values": {"cfu_g": 2e10}}},
               "fields": {"rice": [{"key": "polish_pct", "label": "Polish ratio", "type": "number"},
                                   {"key": "protein_g", "label": "Protein", "type": "number", "unit": "g/100 g"},
                                   {"key": "variety", "label": "Variety", "type": "text"}],
                          "micro": [{"key": "cfu_g", "label": "cfu/g", "type": "number"}]}}
        vals, qs = M.dynamic({"plan": plan}, a, ctx)
        by = {q.key: q for q in qs}
        st = lambda n, w: CAT.stage_q(n, w).key
        self.assertEqual((vals[st("Moto", "day")], vals[st("Tome", "day")]), (0.0, 1.0))
        self.assertAlmostEqual(vals[st("Moto", "rice")], 20.0)
        self.assertAlmostEqual(vals[st("Tome", "koji")], 25.0)
        self.assertAlmostEqual(vals[st("Moto", "water")], 20.0)
        self.assertAlmostEqual(vals[st("Moto", "temp")], 11.0)            # its first 12 h
        self.assertEqual(by[st("Moto", "water")].label, "Moto: water")
        self.assertAlmostEqual(vals[CAT.add_q("Lactic acid", "ml/L water").key], 2.0)    # 4 ml in 2 L
        self.assertAlmostEqual(vals[CAT.add_q("Dry yeast", "g/kg rice").key], 10.0)     # 5 g, 500 g rice
        self.assertEqual(vals[CAT.add_q("Salt", "g").key], 1.0)                         # not in the plan: the amount
        self.assertAlmostEqual(vals["field:rice:protein_g"], 7.5)
        self.assertEqual(vals["field:yeast:cfu_g"], 2e10)
        self.assertNotIn("field:rice:polish_pct", vals)
        self.assertNotIn("field:rice:variety", vals)
        self.assertEqual(CAT.parse(st("Moto", "day")), ["stage", "Moto", "day"])
        self.assertEqual(M.param_value("at_day:baume:2", a), 7.0)               # between day 1 and 3
        self.assertIsNone(M.param_value("at_day:baume:9", a))
        self.assertAlmostEqual(M.param_value("at_day:temp:1", a), 7.0)          # the day around moromi day 1
        self.assertAlmostEqual(M.param_value("reach:baume:0", a), 5.5)          # 5.0 on day 3, -1.0 on day 6; the moto not
        self.assertEqual(M.param_value("reach:baume:9.5", a), 1)
        self.assertIsNone(M.param_value("reach:baume:-5", a))
        self.assertIsNone(M.param_value("at_day:baume:x", a))
        self.assertEqual(CAT.param_label(CAT.PARAM_BY_KEY["reach:baume"], 0.5), "Moromi day Baumé falls to 0.5 °Bé")


if __name__ == "__main__":
    unittest.main()
