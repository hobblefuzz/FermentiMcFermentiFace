"""Tests for sake/titration.py against the user's sheet (example rows) and for
the titration records of lab_api.py: F per NaOH lot, blank per ethanol lot,
the bookings from inventory lots, the reference from a measurement."""

import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

from sake import titration as T     # noqa: E402

try:
    import flask
except ImportError:
    flask = None

SHEET = {"b1": 1.32, "b2": 1.36, "a1": 1.21, "a2": 1.17, "pre_ml": 1.45, "smv": 8, "abv": 16.6, "sample_ml": 10,
         "etoh_ml": 25, "f": 1.0033, "blank": 0.03}


class Titration(unittest.TestCase):
    def test_sheet(self):
        k = T.model()
        r = T.titrate(SHEET, k)
        for key, v in (("san_do", 1.344422), ("amino", 1.163828), ("mmol_l", 13.44422), ("succinic_g_l", 0.7938139699),
                       ("lactic_g_l", 1.2110553376), ("glycine_g_l", 0.8736856796), ("alpha_n_mg_l", 163.01738796),
                       ("amakara", -0.70912979567197), ("etoh_final", 70.39780521262)):
            self.assertAlmostEqual(r[key], v, places=8, msg=key)
        self.assertEqual((r["checks"], r["f_source"], r["blank_source"]), ([], "entered", "entered"))
        self.assertAlmostEqual(r["naoh_ml"], 1.32 + 1.36 + 1.21 + 1.17 + 2 * 1.45)
        self.assertEqual(r["etoh_used_ml"], 50)
        f = T.factor({"rows": [{"mg": 452, "ml": 22.05}], "purity": 99.95}, k)
        self.assertAlmostEqual(f["f"], 1.00326201057905, places=12)             # sheet NaOH-Faktor F9
        self.assertEqual(f["khp_mg_aim"], 430)                                  # 25 ml burette: F4
        self.assertAlmostEqual(T.khp_mg_ml(k), 20.422)

    def test_rules(self):
        k = T.model()
        f = T.factor({"rows": [{"mg": 430, "ml": 21.0}, {"mg": 431, "ml": 21.2}, {"mg": 0, "ml": 3}]}, k, item_purity=99.9)
        self.assertEqual((f["n"], f["purity"]), (2, 99.9))
        self.assertGreater(f["spread_pct"], 0.5)
        self.assertTrue(any("spread" in x for x in f["checks"]))
        self.assertTrue(any("outside" in x for x in T.factor({"rows": [{"mg": 400, "ml": 21}]}, k)["checks"]))
        self.assertEqual([T.rating(x, k) for x in (0.03, 0.05, 0.08, 0.2, None)], ["ok", "ok", "border", "high", None])
        b = T.blank({"rows": [0.04, 0.06, "x"], "compare": {"pure": 1.20, "lot": 1.27}}, k, item_pct=94)
        self.assertAlmostEqual(b["blank"], 0.05)
        self.assertEqual((b["etoh_pct"], b["etoh_used_ml"], b["compare"]["ok"]), (94, 50, False))
        # F and blank from records; age, nominal F, duplicates, ethanol concentration
        r = T.titrate({"b1": 1.3, "b2": 1.5, "a1": 1.0, "sample_ml": 10}, k,
                      {"id": 4, "ts": 0, "value": 1.01}, {"id": 5, "ts": 0, "value": 0.04}, ts=40 * 86400, etoh_pct=96)
        self.assertEqual((r["f"], r["f_record"], r["blank"], r["blank_record"]), (1.01, 4, 0.04, 5))
        self.assertAlmostEqual(r["amino"], (1.0 - 0.04) * 1.01)
        self.assertTrue(any("40 days" in x for x in r["checks"]))
        self.assertTrue(any("acid: the two titrations differ by 0.20" in x for x in r["checks"]))
        self.assertIsNone(r["amakara"])                                         # no SMV
        r = T.titrate({"a1": 1.0, "etoh_ml": 5}, k)
        self.assertEqual((r["f"], r["f_source"], r["blank_source"], r["san_do"]), (1.0, "nominal", "none", None))
        self.assertTrue(any("nominal" in x for x in r["checks"]) and any("no ethanol blank" in x for x in r["checks"]))
        self.assertTrue(any("ethanol at the end" in x for x in r["checks"]))
        self.assertEqual(T.titrate({"b1": 1.3}, T.model({"korr_sando": 0.05}))["san_do"], 1.3 + 0.05)
        self.assertEqual(T.model({"korr_sando": 5, "v_ref": -1})["korr_sando"], 0.0)
        self.assertEqual(T.empty("titration", T.clean("titration", {"smv": 3})), "enter at least one titration (b or a)")
        self.assertEqual(T.clean("titration", {"b1": "1,32", "naoh_lot": "7", "sample": " Moromi "}),
                         {"b1": 1.32, "naoh_lot": 7, "sample": "Moromi", "method": "ethanol"})

    @unittest.skipIf(flask is None, "Flask not installed")
    def test_formol(self):
        k = T.model()
        d = {"method": "formol", "b1": 1.32, "b2": 1.36, "a1": 1.21, "a2": 1.17, "pre_ml": 1.45, "f": 1.0033,
             "etoh_ml": 25, "etoh_lot": 3, "formol_lot": 4}
        r = T.titrate(d, k, blank_rec={"id": 1, "ts": 0, "value": 0.05})
        self.assertEqual((r["method"], r["blank"], r["blank_source"], r["etoh_final"], r["etoh_used_ml"]),
                         ("formol", 0.0, "none", None, 0.0))           # no ethanol blank, no ethanol
        self.assertAlmostEqual(r["amino"], 1.19 * 1.0033)               # = a × F for 10 ml (NTA 3-6-2)
        self.assertEqual(r["checks"], [])
        self.assertEqual((r["formol_used_ml"], r["formol_stock_ml"]), (10.0, 5.0))   # 2 × 5 ml, half of it stock
        self.assertAlmostEqual(T.titrate(dict(d, blank=0.02), k)["amino"], 1.17 * 1.0033)   # entered blank still counts
        c = T.clean("titration", d)
        self.assertEqual((c["method"], c.get("formol_lot"), "etoh_ml" in c, "etoh_lot" in c), ("formol", 4, False, False))
        c = T.clean("titration", dict(d, method="x"))
        self.assertEqual((c["method"], c.get("etoh_lot"), "formol_lot" in c), ("ethanol", 3, False))
        self.assertEqual(T.method({}), "ethanol")

    def test_api(self):
        import brewing
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        brewing.init(tmp.name)
        app = flask.Flask(__name__)
        app.register_blueprint(brewing.bp)
        c = app.test_client()
        item = lambda name, unit, **d: c.post("/api/inventory/items", json={"category": "chem", "name": name, "unit": unit,   # noqa: E731
                                                                         "data": {"kind": "reagent", **d}}).get_json()
        lot = lambda it, qty, code: c.post(f"/api/inventory/items/{it['id']}/lots",                                       # noqa: E731
                                           json={"qty": qty, "code": code}).get_json()["lots"][-1]["id"]
        naoh, khp, etoh = item("NaOH 0.1 mol/L", "L"), item("KHP", "g", purity_pct=99.95), item("Ethanol 96 %", "ml", purity_pct=96)
        n1, n2, k1, e1 = lot(naoh, 1, "N1"), lot(naoh, 1, "N2"), lot(khp, 100, "K1"), lot(etoh, 1000, "E1")
        T0 = 1_800_000_000
        r = c.post("/api/lab/records", json={"kind": "naoh_factor", "ts": T0, "data": {
            "naoh_lot": n1, "khp_lot": k1, "rows": [{"mg": 452, "ml": 22.05}, {"mg": 451, "ml": 22.0}]}}).get_json()
        self.assertAlmostEqual(r["data"]["result"]["purity"], 99.95)            # from the KHP item
        f1 = r["data"]["result"]["f"]
        self.assertEqual(r["low"], [])
        moves = lambda it: {(m["lot"], round(m["qty"], 6), m["lab"]) for m in c.get(f"/api/inventory/items/{it['id']}").get_json()["moves"]   # noqa: E731
                            if m["kind"] == "use"}
        self.assertEqual(moves(naoh), {("N1", -0.04405, "naoh_factor")})        # 44.05 ml from a lot kept in L
        self.assertEqual(moves(khp), {("K1", -0.903, "naoh_factor")})
        c.post("/api/lab/records", json={"kind": "ethanol_blank", "ts": T0, "data": {"etoh_lot": e1, "naoh_lot": n1, "rows": [0.03, 0.05]}})
        lst = c.get("/api/lab/titration").get_json()
        self.assertEqual(([x["item"] for x in lst["lots"]][:2], lst["factors"][0]["summary"]["lot"], lst["blanks"][0]["summary"]["rating"]),
                         (["Ethanol 96 %", "KHP"], "NaOH 0.1 mol/L · N1", "ok"))
        # a titration: F of its NaOH lot, the blank of its ethanol lot, the ethanol's % from the blank
        calc = c.post("/api/lab/titration/calc", json={"kind": "titration", "ts": T0 + 3600, "data": {
            "naoh_lot": n1, "etoh_lot": e1, "b1": 1.32, "b2": 1.36, "a1": 1.21, "a2": 1.17}}).get_json()
        self.assertEqual((calc["f"], calc["f_source"], calc["blank"], calc["etoh_pct"]), (f1, "record", 0.04, 96))
        other = c.post("/api/lab/titration/calc", json={"kind": "titration", "ts": T0 + 3600, "data": {"naoh_lot": n2, "b1": 1}}).get_json()
        self.assertEqual((other["f"], other["checks"][0]), (1.0, "F = 1: this NaOH lot has no factor up to this time"))
        before = c.post("/api/lab/titration/calc", json={"kind": "titration", "ts": T0 - 3600, "data": {"naoh_lot": n1, "b1": 1}}).get_json()
        self.assertEqual(before["f_source"], "nominal")                         # standardised later
        bid = c.post("/api/batches", json={"name": "B", "template_id": 1}).get_json()["id"]
        t = c.post("/api/lab/records", json={"kind": "titration", "ts": T0 + 3600, "batch_id": bid, "data": {
            "naoh_lot": n1, "etoh_lot": e1, "b1": 1.32, "b2": 1.36, "a1": 1.21, "a2": 1.17, "sample": "Genshu"}}).get_json()
        self.assertAlmostEqual(t["summary"]["san_do"], 1.34 * f1)
        self.assertEqual(t["batch"], "B")
        self.assertIn(("E1", -50.0, "titration"), moves(etoh))
        # formol: no ethanol, no ethanol blank; the formalin stock is booked
        form = item("Formaldehyde solution 37 %", "ml")
        fo1 = lot(form, 500, "FO1")
        fm = c.post("/api/lab/records", json={"kind": "titration", "ts": T0 + 3600, "data": {
            "method": "formol", "naoh_lot": n1, "etoh_lot": e1, "formol_lot": fo1, "a1": 1.21, "a2": 1.17}}).get_json()
        self.assertEqual((fm["summary"]["method"], fm["summary"]["blank_source"], fm["summary"]["etoh_final"]), ("formol", "none", None))
        self.assertAlmostEqual(fm["summary"]["amino"], 1.19 * f1)
        self.assertEqual(moves(form), {("FO1", -5.0, "titration")})
        self.assertEqual(len(moves(etoh)), 2)                                   # the blank and the ethanol titration only
        c.delete(f"/api/lab/records/{fm['id']}")
        # a measurement refers to the record
        c.post(f"/api/batches/{bid}/start", json={"ts": T0 - 86400})
        e = c.post(f"/api/batches/{bid}/events", json={"ts": T0 + 3600, "kind": "measurement", "data": {
            "brix": 10, "sg": 1.0, "acidity": t["summary"]["san_do"], "amino": t["summary"]["amino"], "lab_id": t["id"]}}).get_json()
        self.assertEqual(e["data"]["lab_id"], t["id"])
        e = c.post(f"/api/batches/{bid}/events", json={"ts": T0 + 7200, "kind": "measurement", "data": {"brix": 9, "sg": 1.0, "lab_id": t["id"]}}).get_json()
        self.assertNotIn("lab_id", e["data"])                                   # no acids: no reference
        # editing re-books, deleting takes the movements back; blocked lots refuse
        c.put(f"/api/lab/records/{t['id']}", json={"data": {"naoh_lot": n1, "etoh_lot": e1, "b1": 1.3, "sample": "Genshu"}})
        self.assertNotIn(("E1", -50.0, "titration"), moves(etoh))
        self.assertEqual(c.delete(f"/api/lab/records/{t['id']}").get_json(), {"ok": True})
        self.assertFalse(any(m[2] == "titration" for m in moves(naoh)))
        c.put(f"/api/inventory/lots/{n2}", json={"blocked": True})
        self.assertEqual(c.post("/api/lab/records", json={"kind": "titration", "data": {"naoh_lot": n2, "b1": 1}}).status_code, 409)
        self.assertEqual(len(c.get("/api/lab/records?kind=titration").get_json()), 0)
        self.assertEqual(c.post("/api/lab/records", json={"kind": "titration", "data": {"naoh_lot": 999, "b1": 1}}).status_code, 400)
        self.assertEqual(c.put("/api/lab/titration/model", json={"korr_sando": 0.05}).get_json()["korr_sando"], 0.05)


if __name__ == "__main__":
    unittest.main()
