"""Tests for the Sensory view (sake/sensory.py, sensory_api.py): a sake's
label values are cleaned, sakes and their tastings are records (audit, hidden
when deleted), the list holds other sakes and own batches with tastings, an own
batch shows its latest analysis."""

import json
import os
import sqlite3
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

from sake import finishing as FN        # noqa: E402
from sake import sensory as SN         # noqa: E402

try:
    import flask
except ImportError:
    flask = None


class Sensory(unittest.TestCase):
    def test_clean(self):
        x, err = SN.clean({"name": "  Kurodaki ", "note": " n ", "data": {
            "brewery": " B ", "grade": "junmai_ginjo", "traits": ["genshu", "nama", "x", "genshu"], "polish": "55",
            "abv": "16,5", "smv": -120, "acidity": "", "amino": "a", "bottled": "2026-13", "price": 28, "size_ml": 720,
            "rice": "Omachi", "unknown": 1}})
        self.assertIsNone(err)
        self.assertEqual(x, {"name": "Kurodaki", "note": "n", "data": {
            "brewery": "B", "rice": "Omachi", "grade": "junmai_ginjo", "traits": ["nama", "genshu"], "polish": 55.0,
            "abv": 16.5, "smv": -100.0, "price": 28.0, "size_ml": 720.0}})
        self.assertEqual(SN.clean({"name": "x", "data": {"bottled": "2026-10-05", "grade": "nope"}})[0]["data"],
                         {"bottled": "2026-10-05"})
        self.assertEqual(SN.clean({"name": " "}), (None, "enter a name"))

    def test_latest_analysis(self):
        ev = [{"id": 1, "ts": 10, "kind": "analysis", "data": {"abv": 18.0, "smv": 2.0}},
              {"id": 2, "ts": 20, "kind": "analysis", "data": {"abv": 15.5, "ph": 4.3}},
              {"id": 3, "ts": 30, "kind": "tasting", "data": {"rating": 7}}]
        self.assertEqual(SN.latest_analysis(ev), {"abv": 15.5, "smv": 2.0, "ph": 4.3, "ts": 20})
        self.assertEqual(SN.latest_analysis([]), {})

    def test_latest_analysis_computed(self):
        """As the batch shows them: SMV from an SG reading, ABV from Brix and SG with the batch's offsets."""
        ev = [{"id": 1, "ts": 10, "kind": "analysis", "data": {"sg": 0.996, "brix": 12.0, "density_by": "sg", "abv_by": "brix_sg"}}]
        st = {"brix_offset": 0.1, "abv_offset": 0.5}
        row = FN.analysis_row(ev[0], 0.1, 0.5)
        got = SN.latest_analysis(ev, st)
        self.assertEqual(got, {"abv": round(row["abv"], 2), "smv": round(row["smv"], 2), "ts": 10})
        self.assertGreater(got["smv"], 5)
        self.assertNotEqual(got["abv"], SN.latest_analysis(ev)["abv"])

    @unittest.skipIf(flask is None, "Flask not installed")
    def test_api(self):
        import brewing
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        brewing.init(tmp.name)
        app = flask.Flask(__name__)
        app.register_blueprint(brewing.bp)
        c = app.test_client()
        self.assertEqual(c.get("/api/sensory").get_json()["rows"], [])
        self.assertEqual(c.post("/api/sensory/sakes", json={"name": ""}).status_code, 400)
        r = c.post("/api/sensory/sakes", json={"name": "Shop sake", "data": {"grade": "junmai", "polish": 70}})
        sid = r.get_json()["sake"]["id"]
        self.assertEqual(r.get_json()["tastings"]["rows"], [])
        body = {"ts": 2_000_000, "data": {"scores": {"nose": 4, "body": 3}, "aromas": ["melon", "musty"],
                                          "faults": ["musty"], "rating": 7}, "note": "fruity"}
        self.assertEqual(c.post(f"/api/sensory/sakes/{sid}/tastings", json={"data": {}}).status_code, 400)
        t = c.post(f"/api/sensory/sakes/{sid}/tastings", json=body).get_json()["tastings"]
        self.assertEqual((len(t["rows"]), t["rating"], t["ssi"]), (1, 7.0, "jukushu"))
        tid = t["rows"][0]["id"]
        t = c.put(f"/api/sensory/sakes/{sid}/tastings/{tid}", json={**body, "data": {"rating": 9}}).get_json()["tastings"]
        self.assertEqual((t["rating"], t["ssi"]), (9.0, None))
        self.assertEqual(c.put(f"/api/sensory/sakes/{sid + 1}/tastings/{tid}", json=body).status_code, 404)
        c.post(f"/api/sensory/sakes/{sid}/tastings", json=body)
        r = c.put(f"/api/sensory/sakes/{sid}", json={"name": "Shop sake 2", "data": {"brewery": "B"}}).get_json()
        self.assertEqual((r["sake"]["name"], r["sake"]["data"]), ("Shop sake 2", {"brewery": "B"}))
        # an own batch appears once it has a tasting, with its latest analysis
        bid = c.post("/api/batches", json={"name": "own", "template_id": 1}).get_json()["id"]
        c.post(f"/api/batches/{bid}/start", json={"ts": 1_000_000})
        self.assertEqual([x["kind"] for x in c.get("/api/sensory").get_json()["rows"]], ["sake"])
        c.post(f"/api/batches/{bid}/events", json={"ts": 1_000_000 + 40 * 86400, "kind": "tasting",
                                                     "data": {"rating": 6}, "note": ""})
        c.post(f"/api/batches/{bid}/events", json={"ts": 1_000_000 + 41 * 86400, "kind": "analysis",
                                                     "data": {"abv": 17.5, "smv": 3}, "note": ""})
        rows = c.get("/api/sensory").get_json()["rows"]
        self.assertEqual([(x["kind"], x["name"], x["n"], x["rating"]) for x in rows],
                         [("sake", "Shop sake 2", 2, 8.0), ("batch", "own", 1, 6.0)])
        self.assertEqual(rows[0]["aromas"][0], ["melon", 1])
        d = c.get(f"/api/sensory/batches/{bid}").get_json()
        self.assertEqual((d["batch"]["name"], d["analysis"]["abv"], d["analysis"]["smv"], len(d["tastings"]["rows"])),
                         ("own", 17.5, 3.0, 1))
        self.assertEqual(c.get("/api/sensory/batches/999").status_code, 404)
        # compare: sakes and batches by key, unknown keys left out, at most MAX_COMPARE
        x = c.get(f"/api/sensory/compare?ids=s{sid},b{bid},x1,b999,s{sid}").get_json()
        self.assertEqual([(i["key"], i["kind"], i["figures_from"], len(i["tastings"]["rows"])) for i in x["items"]],
                         [(f"s{sid}", "sake", "label", 2), (f"b{bid}", "batch", "analysis", 1)])
        self.assertEqual((x["items"][1]["figures"]["abv"], x["items"][0]["tastings"]["rating"], x["max"]), (17.5, 8.0, 3))
        self.assertNotIn("vocab", x["items"][0]["tastings"])
        self.assertIn("tasting", x["vocab"])
        self.assertEqual(len(c.get(f"/api/sensory/compare?ids=s{sid},b{bid},s{sid},b{bid},s1,b1").get_json()["items"]), 2)
        self.assertEqual(c.get("/api/sensory/compare").get_json()["items"], [])
        # tasting and sake deleted: hidden, kept in the audit log
        c.delete(f"/api/sensory/sakes/{sid}/tastings/{tid}")
        self.assertEqual(len(c.get(f"/api/sensory/sakes/{sid}").get_json()["tastings"]["rows"]), 1)
        self.assertEqual(c.delete(f"/api/sensory/sakes/{sid}").status_code, 200)
        self.assertEqual(c.get(f"/api/sensory/sakes/{sid}").status_code, 404)
        self.assertEqual([x["kind"] for x in c.get("/api/sensory").get_json()["rows"]], ["batch"])
        db = sqlite3.connect(os.path.join(tmp.name, "brewing.db"))
        self.assertEqual(db.execute("SELECT COUNT(*) FROM sakes WHERE deleted IS NOT NULL").fetchone()[0], 1)
        log = db.execute("SELECT tbl, action FROM audit WHERE tbl IN ('sakes', 'sake_tastings') ORDER BY id").fetchall()
        self.assertEqual(log[0], ("sakes", "insert"))
        self.assertIn(("sake_tastings", "update"), log)
        db.close()


    def test_cellar(self):
        """Sake cellar: purchases as lots of the sake's cellar item, bottles drunk, the
        same in the inventory; no part in a batch's costs or stock check."""
        import brewing
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        brewing.init(tmp.name)
        app = flask.Flask(__name__)
        app.register_blueprint(brewing.bp)
        c = app.test_client()
        sid = c.post("/api/sensory/sakes", json={"name": "Dassai 45"}).get_json()["sake"]["id"]
        d = c.get(f"/api/sensory/sakes/{sid}").get_json()
        self.assertIsNone(d["cellar"])
        self.assertEqual(c.post(f"/api/sensory/sakes/{sid}/drink", json={}).status_code, 404)    # not in the cellar
        self.assertEqual(c.post(f"/api/sensory/sakes/{sid}/cellar", json={"qty": 0}).status_code, 400)
        self.assertEqual(c.post(f"/api/sensory/sakes/{sid + 9}/cellar", json={"qty": 1}).status_code, 404)
        d = c.post(f"/api/sensory/sakes/{sid}/cellar", json={"qty": 2, "price": 24.5, "shop": "Sake Shop",
                                                              "received": 1_700_000_000, "best_before": "2027-06-30"}).get_json()
        d = c.post(f"/api/sensory/sakes/{sid}/cellar", json={"qty": 1, "price_total": 30, "shop": "sake shop",
                                                              "best_before": "2027-01-31"}).get_json()
        k = d["cellar"]
        self.assertEqual((k["stock"], k["bought"], k["spent"], k["drink_by"]), (3.0, 3.0, 79.0, "2027-01-31"))
        self.assertEqual({l["shop"] for l in k["lots"]}, {"Sake Shop"})               # the same partner, any case
        self.assertEqual(d["shops"], ["Sake Shop"])
        d = c.post(f"/api/sensory/sakes/{sid}/drink", json={"note": "with friends"}).get_json()
        k = d["cellar"]
        self.assertTrue(d["drunk"])
        self.assertEqual((k["stock"], len(k["drunk"]), k["drunk"][0]["note"]), (2.0, 1, "with friends"))
        jan = next(l for l in k["lots"] if l["drink_by"] == "2027-01-31")
        self.assertEqual(jan["left"], 0.0)                                             # the earliest drink-by first
        c.post(f"/api/sensory/sakes/{sid}/drink", json={"qty": 2})
        self.assertEqual(c.post(f"/api/sensory/sakes/{sid}/drink", json={}).status_code, 409)   # none left
        row = next(r for r in c.get("/api/sensory").get_json()["rows"] if r["id"] == sid)
        self.assertEqual(row["cellar"], 0.0)
        # the inventory: one item linked to the sake, the moves as "drink"
        inv = c.get("/api/inventory").get_json()
        it = next(i for i in inv["items"] if i["category"] == "cellar")
        self.assertEqual((it["name"], it["data"]["sake_id"], it["state"]["stock"]), ("Dassai 45", sid, 0.0))
        self.assertIn({"id": sid, "name": "Dassai 45"}, inv["sakes"])
        full = c.get(f"/api/inventory/items/{it['id']}").get_json()
        self.assertEqual(full["sake"], {"id": sid, "name": "Dassai 45"})
        self.assertEqual(sorted(m["kind"] for m in full["moves"]), ["drink", "drink", "receipt", "receipt"])
        mid = next(m["id"] for m in full["moves"] if m["kind"] == "drink")
        self.assertEqual(c.delete(f"/api/inventory/moves/{mid}").status_code, 200)        # a bottle back
        lot = full["lots"][0]["id"]
        r = c.post(f"/api/inventory/lots/{lot}/moves", json={"kind": "drink"}).get_json()
        self.assertEqual(r["moves"][0]["qty"], -1)
        # renamed in the Sensory view: the item follows; a sake in the cellar is not deleted
        c.put(f"/api/sensory/sakes/{sid}", json={"name": "Dassai 45 (2024)"})
        self.assertEqual(c.get(f"/api/inventory/items/{it['id']}").get_json()["name"], "Dassai 45 (2024)")
        self.assertEqual(c.delete(f"/api/sensory/sakes/{sid}").status_code, 409)
        # a cellar item made in the inventory: a sake of its name; one item per sake
        r = c.post("/api/inventory/items", json={"category": "cellar", "name": "Kubota Senju"}).get_json()
        new = r["data"]["sake_id"]
        self.assertEqual(c.get(f"/api/sensory/sakes/{new}").get_json()["sake"]["name"], "Kubota Senju")
        self.assertEqual(c.post("/api/inventory/items", json={"category": "cellar", "name": "X",
                                                              "data": {"sake_id": new}}).status_code, 409)
        self.assertEqual(c.post("/api/inventory/items", json={"category": "cellar", "name": "Y",
                                                              "data": {"sake_id": 999}}).status_code, 404)
        r = c.post("/api/inventory/items", json={"category": "rice", "name": "Z", "data": {"sake_id": new}}).get_json()
        self.assertNotIn("sake_id", r["data"])
        # a drink-by warning says so
        c.post(f"/api/sensory/sakes/{new}/cellar", json={"qty": 1, "best_before": "2000-01-01"})
        w = [x for x in c.get("/api/inventory").get_json()["warnings"] if x["code"] == "expired"]
        self.assertEqual((w[0]["name"], w[0]["category"]), ("Kubota Senju", "cellar"))
        import notify
        self.assertIn("drink by 01.01.2000", notify._inv_line(w[0]))
        c.delete(f"/api/inventory/items/{it['id']}")
        self.assertEqual(c.delete(f"/api/sensory/sakes/{sid}").status_code, 200)       # its item gone first


if __name__ == "__main__":
    unittest.main()
