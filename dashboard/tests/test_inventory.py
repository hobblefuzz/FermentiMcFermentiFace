"""Tests for the inventory (sake/inventory.py, inventory_api.py): categories
and their fields, items, lots with receipts, corrections and discards, stock,
warnings, the shopping list, partners, the audit log and soft deletes."""

import json
import os
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

from sake import inventory as I        # noqa: E402
from sake import plan as P             # noqa: E402

try:
    import flask
except ImportError:
    flask = None


class Logic(unittest.TestCase):
    def test_config_and_fields(self):
        cfg = I.clean_config({"extra": {"rice": [{"label": "Origin", "type": "select", "options": "Hyogo, Niigata, Hyogo"},
                                                 {"label": ""}, {"label": "Moisture", "type": "number", "unit": "%",
                                                                  "level": "lot"}],
                                        "nope": [{"label": "x"}]},
                               "own": [{"label": "Fruit", "unit": "kg", "perishable": True,
                                        "fields": [{"label": "Ripeness"}]}], "warn_days": 500})
        self.assertEqual(list(cfg["extra"]), ["rice"])
        origin, moist = cfg["extra"]["rice"]
        self.assertEqual((origin["type"], origin["options"], moist["level"], moist["unit"]),
                         ("select", [["Hyogo", "Hyogo"], ["Niigata", "Niigata"]], "lot", "%"))
        self.assertTrue(origin["key"].startswith("x_") and cfg["own"][0]["key"].startswith("c_"))
        self.assertEqual(cfg["warn_days"], 365)
        again = I.clean_config(cfg)                                     # keys stay
        self.assertEqual(again["extra"]["rice"][0]["key"], origin["key"])
        cats = {c["key"]: c for c in I.categories(cfg)}
        self.assertEqual(len(cats), 9)
        self.assertEqual((cats["cons"]["unit"], cats["cons"]["perishable"]), ("pcs", False))
        x = I.clean_item({"category": "rice", "name": " Yamada 60 ", "data": {
            "variety": "Yamada Nishiki", "polish_pct": "60", "protein_g": "x", "year": 2025, origin["key"]: "Hyogo",
            moist["key"]: 14}}, cats)
        self.assertEqual((x["name"], x["unit"], x["data"]),
                         ("Yamada 60", "kg", {"variety": "Yamada Nishiki", "polish_pct": 60.0, origin["key"]: "Hyogo"}))
        lot = I.clean_lot({"code": "A1", "best_before": "2027-02-30", "data": {"year": "2025", moist["key"]: 14.5}},
                          cats["rice"], 1000.0)
        self.assertEqual((lot["best_before"], lot["received"], lot["data"]), (None, 1000.0, {"year": 2025, moist["key"]: 14.5}))
        self.assertIsNone(I.clean_lot({"best_before": "2027-01-01"}, cats["pack"], 0)["best_before"])   # not perishable
        chem = I.clean_item({"category": "chem", "name": "Epsom", "data": {"water_salt": "epsom", "purity_pct": 48.8,
                                                                            "purity_of": " MgSO4 (anhydrous) "}}, cats)
        self.assertEqual(chem["data"], {"water_salt": "epsom", "purity_pct": 48.8, "purity_of": "MgSO4 (anhydrous)"})
        self.assertEqual(cats["micro"]["label"], "Cultures")
        kin = I.clean_item({"category": "micro", "name": "Umami koji", "data": {"kind": "koji_kin", "dose_g_kg": "2,5"}}, cats)
        self.assertEqual((kin["unit"], kin["data"]), ("g", {"kind": "koji_kin", "dose_g_kg": 2.5}))

    def test_stock_and_warnings(self):
        lot = lambda i, bb, price=2.0, blocked=False: {"id": i, "best_before": bb, "price": price, "blocked": blocked,
                                                        "received": i, "supplier_id": None, "code": f"L{i}"}
        mv = lambda *q: [{"kind": "receipt", "qty": q[0]}] + [{"kind": "use", "qty": x} for x in q[1:]]
        a = {**lot(1, "2026-12-20"), **I.lot_state(lot(1, "2026-12-20"), mv(10, -4), "2026-12-16", 30)}
        b = {**lot(2, "2026-12-01"), **I.lot_state(lot(2, "2026-12-01"), mv(5), "2026-12-16", 30)}
        c = {**lot(3, None, None, True), **I.lot_state(lot(3, None, None, True), mv(3), "2026-12-16", 30)}
        self.assertEqual((a["stock"], a["status"], a["days_left"], b["status"], c["status"]), (6, "soon", 4, "expired", "blocked"))
        it = {"id": 7, "name": "Rice", "min_stock": 20, "price": 3.0, "unit": "kg", "category": "rice", "supplier_id": None}
        it["lots"] = [a, b, c]
        it["state"] = I.item_state(it, it["lots"])
        st = it["state"]
        self.assertEqual((st["stock"], st["value"], st["lots_open"], st["next_best_before"]), (11, 22.0, 2, "2026-12-01"))
        self.assertEqual(st["flags"], ["low", "expired", "soon", "blocked"])
        self.assertEqual([w["code"] for w in I.warnings([it])], ["expired", "blocked", "soon", "low"])
        sh = I.shopping([it])
        self.assertEqual((sh[0]["need"], sh[0]["price"], sh[0]["cost"]), (9, 3.0, 27.0))   # last lot unpriced: item price
        it["lots"] = [a, b]
        it["state"] = I.item_state(it, it["lots"])
        self.assertEqual(I.shopping([it])[0]["cost"], 18.0)


    def test_prices(self):
        from sake import costs as C
        it = {"id": 1, "name": "Lactic acid 88 %", "unit": "g", "price": 30.0, "category": "chem", "data": {}}
        lots = [{"id": 1, "received": 100, "price": 40.0, "code": "A"}, {"id": 2, "received": 300, "price": None, "code": "B"},
                {"id": 3, "received": 500, "price": 50.0, "code": "C"}]
        self.assertEqual(I.price_at(it, lots, 400)["lot"], "A")            # last priced lot up to the start
        self.assertEqual(I.price_at(it, lots, None)["lot"], "C")
        self.assertEqual(I.price_at(it, lots, 50)["source"], "item")       # none before: the default price
        self.assertEqual(I.price_at({**it, "price": None}, lots, 50)["lot"], "A")
        self.assertIsNone(I.price_at({**it, "price": None}, [], None))
        it["lots"] = lots
        idx = I.price_index([it], 400)
        self.assertEqual(I.lookup(idx, " lactic ACID 88 % ", "g")["price"], 40.0)
        self.assertIsNone(I.lookup(idx, "Lactic acid 88 %", "ml"))        # unit does not match
        st = I.item_state({"unit": "g"}, [{"id": 1, "received": 1, "supplier_id": None, "blocked": 0, "stock": 500,
                                           "price": 40.0, "status": "ok"}])
        self.assertEqual(st["value"], 20.0)                                 # 500 g at 40 per kg
        cost = C.summary(1000, 2000, [{"name": "Lactic acid 88 %", "amount": 10, "unit": "g"},
                                      {"name": "Yeast nutrient", "amount": 2, "unit": "g"}], inv={"items": idx})
        ln = {x["name"]: x for x in cost["lines"]}
        self.assertEqual((ln["Lactic acid 88 %"]["source"], ln["Lactic acid 88 %"]["price_from"],
                          ln["Lactic acid 88 %"]["cost"], ln["Lactic acid 88 %"]["estimate"]), ("item", "lot", 0.4, True))
        self.assertEqual((ln["Yeast nutrient"]["source"], ln["Rice (dry)"]["source"], ln["Water"]["source"]),
                         ("none", "none", "none"))                       # no item, no lot: no price
        self.assertEqual((cost["total"], sorted(cost["missing"])), (0.4, ["Rice (dry)", "Water", "Yeast nutrient"]))
        blend = C.summary(0, 2000, [], water_price=0.2, currency="$")
        self.assertEqual((blend["lines"][0]["source"], blend["lines"][0]["cost"], blend["currency"]), ("blend", 0.4, "$"))


    def test_bookings(self):
        self.assertEqual(I.convert(1500, "g", "kg"), 1.5)
        self.assertEqual(I.convert(2, "L", "ml"), 2000)
        self.assertIsNone(I.convert(12, "g", "ml"))
        self.assertAlmostEqual(I.convert(12, "g", "ml", 1.2), 10)
        self.assertAlmostEqual(I.convert(500, "ml", "kg", 1.2), 0.6)
        self.assertIsNone(I.convert(1, "pcs", "g", 1.0))
        rice = {"kind": "koji", "input_g": 500, "inv_lot": 3, "kin_lot": 4, "kin_g": 0.5}
        add = {"extras": [{"name": "Lactic acid", "amount": 2.2, "unit": "g", "inv_lot": 5},
                          {"name": "Epsom", "amount": 0.3, "unit": "g", "lot_ref": "ERP-1"}],
               "water_from": [{"inv_lot": 6, "ml": 900}, {"lot_ref": "B-7", "ml": 100}]}
        self.assertEqual([(b["lot_id"], b["amount"], b["unit"]) for b in I.bookings("rice", rice)],
                         [(3, 500, "g"), (4, 0.5, "g")])
        self.assertEqual([(b["lot_id"], b["amount"], b["what"]) for b in I.bookings("addition", add)],
                         [(5, 2.2, "Lactic acid"), (6, 900, "water")])
        evs = [{"kind": "rice", "data": rice}, {"kind": "addition", "data": add},
               {"kind": "dilution", "data": {"water_from": [{"inv_lot": 6, "ml": 300}]}}]
        self.assertEqual(I.booked_amounts(evs), {"rice_g": 500, "water_ml": 900, "dilution_ml": 300})
        self.assertEqual(I.water_rows([{"ml": 5}, {"inv_lot": "2", "ml": "7"}, {"lot_ref": " x ", "ml": 0}]),
                         [{"inv_lot": 2, "ml": 7.0}])

    def test_yeast_pitch_rate(self):
        """Before schema 12 a yeast had a pitch factor (× the Kyokai standard): now its pitch rate."""
        self.assertEqual(I.upgrade_item_data({"kind": "yeast", "pitch": 4}), {"kind": "yeast", "pitch_rate": 1.2e10})
        self.assertEqual(I.upgrade_item_data({"pitch": 2, "pitch_rate": 5e9}), {"pitch_rate": 5e9})
        cats = {c["key"]: c for c in I.categories(I.clean_config({}))}
        it = I.clean_item({"category": "micro", "name": "K7", "data": {"kind": "yeast", "form": "liquid",
                                                                       "cells_ml": "1.81e9", "pitch": "4"}}, cats)
        self.assertEqual(it["data"], {"kind": "yeast", "form": "liquid", "cells_ml": 1.81e9, "pitch_rate": 1.2e10})

    def test_plan_needs(self):
        plan = P.normalize({"rice": {"kin_g_per_kg": 1.0}, "links": {"koji_rice": "u-rice", "bogus": "x"},
                            "additions": [{"name": "Lactic acid 88 %", "dose": 1, "basis": "fixed", "unit": "g",
                                           "item": "u-acid"}, {"name": "Salt", "dose": 2, "basis": "fixed", "unit": "g"}]})
        self.assertEqual(plan["links"], {"koji_rice": "u-rice", "kakemai": None, "koji_kin": None})
        am = P.compute(plan)
        self.assertAlmostEqual(am["koji_kin_g"], am["koji_g"] / 1000)
        rows = I.needs(plan, am)
        self.assertEqual([r["what"] for r in rows],
                         ["Koji rice (dry)", "Kakemai (dry)", "Koji-kin", "Lactic acid 88 %", "Salt"])
        st = lambda s: {"stock": s}
        items = [{"id": 1, "uid": "u-rice", "name": "Yamada", "unit": "kg", "category": "rice", "state": st(1.0)},
                 {"id": 2, "uid": "u-acid", "name": "Lactic acid 80 %", "unit": "ml", "category": "chem",
                  "data": {"density": 1.2}, "state": st(100)},
                 {"id": 3, "uid": "u-salt", "name": "salt", "unit": "g", "category": "chem", "state": st(1)}]
        out = {r["what"]: r for r in I.check(rows, items)}
        self.assertEqual(out["Koji rice (dry)"]["item"]["id"], 1)              # by the link
        self.assertAlmostEqual(out["Koji rice (dry)"]["need"], am["koji_g"] / 1000)
        self.assertIsNone(out["Kakemai (dry)"]["item"])                       # no link, no name
        self.assertAlmostEqual(out["Lactic acid 88 %"]["need"], 1 / 1.2)       # by the link, g -> ml
        self.assertEqual((out["Salt"]["item"]["id"], out["Salt"]["short"]), (3, 1.0))   # by name: 2 g of 1 g
        self.assertEqual(out["Lactic acid 88 %"]["short"], 0.0)
        idx = {"lactic acid 80 %": {"id": 2, "price_unit": "L"}, "#u-acid": {"id": 2, "price_unit": "L"}}
        self.assertIsNone(I.lookup(idx, "Lactic acid 88 %", "ml"))
        self.assertEqual(I.lookup(idx, "Lactic acid 88 %", "ml", "u-acid")["id"], 2)
        need = {1: 0.5}
        shop = I.shopping([{**items[0], "min_stock": 0.8, "state": {**st(1.0), "last_price": 6, "last_supplier_id": None}}], need)
        self.assertEqual((round(shop[0]["need"], 6), shop[0]["planned"]), (0.3, 0.5))


@unittest.skipIf(flask is None, "Flask not installed")
class Api(unittest.TestCase):
    def setUp(self):
        import brewing
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        brewing.init(self.tmp.name)
        self.db = os.path.join(self.tmp.name, "brewing.db")
        app = flask.Flask(__name__)
        app.register_blueprint(brewing.bp)
        self.c = app.test_client()

    def test_flow(self):
        c = self.c
        inv = c.get("/api/inventory").get_json()
        self.assertEqual(([x["key"] for x in inv["categories"]], [(x["category"], x["name"]) for x in inv["items"]],
                          inv["partners"]), (["rice", "micro", "chem", "pack", "cons", "water", "product", "cellar"],
                                             [("water", "Distilled / RO water"), ("water", "Volvic")], []))
        vol = inv["items"][1]                       # the seeded waters of the water calculator, analysis in fields
        self.assertEqual((vol["unit"], vol["data"]["kind"], vol["data"]["Ca"], vol["data"].get("Fe")),
                         ("L", "bottled", 11.5, None))
        for x in inv["items"]:
            self.assertTrue(c.delete(f"/api/inventory/items/{x['id']}").get_json()["ok"])
        sup = c.post("/api/partners", json={"name": "Sake Supply", "roles": ["supplier", "x"],
                                            "contact": {"city": "Kobe", "bad": 1}}).get_json()
        self.assertEqual((sup["roles"], sup["contact"]), (["supplier"], {"city": "Kobe"}))
        self.assertEqual(c.post("/api/partners", json={"name": "Sake Supply"}).status_code, 409)
        mfr = c.post("/api/partners", json={"name": "Mill", "roles": ["manufacturer"]}).get_json()

        self.assertEqual(c.post("/api/inventory/items", json={"category": "rice"}).status_code, 400)
        self.assertEqual(c.post("/api/inventory/items", json={"category": "nope", "name": "x"}).status_code, 400)
        self.assertEqual(c.post("/api/inventory/items", json={"category": "rice", "name": "x",
                                                              "manufacturer_id": 99}).status_code, 404)
        it = c.post("/api/inventory/items", json={"category": "rice", "name": "Yamada 60", "min_stock": 10,
                                                  "manufacturer_id": mfr["id"], "supplier_id": sup["id"],
                                                  "data": {"variety": "Yamada Nishiki", "polish_pct": 60}}).get_json()
        iid = it["id"]
        self.assertEqual((it["unit"], it["state"]["stock"], it["state"]["flags"]), ("kg", 0, ["low"]))
        self.assertEqual(c.post("/api/inventory/items", json={"category": "rice", "name": "Yamada 60"}).status_code, 409)

        self.assertEqual(c.post(f"/api/inventory/items/{iid}/lots", json={"code": "A"}).status_code, 400)
        it = c.post(f"/api/inventory/items/{iid}/lots", json={
            "code": "A-2025", "supplier_id": sup["id"], "qty": 15, "price_total": 75, "best_before": "2027-06-30",
            "data": {"year": 2025}}).get_json()
        lot = it["lots"][0]
        self.assertEqual((lot["price"], lot["stock"], lot["received_qty"], lot["data"], it["state"]["flags"]),
                         (5.0, 15, 15, {"year": 2025}, []))
        lid = lot["id"]
        it = c.put(f"/api/inventory/lots/{lid}", json={"qty": 20, "code": "A-2025b"}).get_json()
        self.assertEqual((it["lots"][0]["stock"], it["lots"][0]["code"], it["lots"][0]["data"]), (20, "A-2025b", {"year": 2025}))

        it = c.post(f"/api/inventory/lots/{lid}/moves", json={"kind": "count", "counted": 18.5}).get_json()
        self.assertEqual((it["lots"][0]["stock"], it["moves"][0]["kind"], it["moves"][0]["qty"], it["moves"][0]["note"]),
                         (18.5, "correct", -1.5, "count: 18.5"))
        self.assertEqual(c.post(f"/api/inventory/lots/{lid}/moves", json={"kind": "count", "counted": 18.5}).status_code, 400)
        it = c.post(f"/api/inventory/lots/{lid}/moves", json={"kind": "discard", "qty": 0.5, "note": "mice"}).get_json()
        self.assertEqual((it["lots"][0]["stock"], it["state"]["value"]), (18, 90.0))
        self.assertEqual(c.post(f"/api/inventory/lots/{lid}/moves", json={"kind": "use", "qty": 1}).status_code, 400)
        rc = next(m for m in it["moves"] if m["kind"] == "receipt")
        self.assertEqual(c.delete(f"/api/inventory/moves/{rc['id']}").status_code, 409)
        it = c.delete(f"/api/inventory/moves/{it['moves'][0]['id']}").get_json()
        self.assertEqual(it["lots"][0]["stock"], 18.5)

        it = c.put(f"/api/inventory/items/{iid}", json={"min_stock": 30, "data": {"protein_g": 5.1}}).get_json()
        self.assertEqual((it["data"], it["state"]["flags"]),
                         ({"variety": "Yamada Nishiki", "polish_pct": 60.0, "protein_g": 5.1}, ["low"]))
        inv = c.get("/api/inventory").get_json()
        self.assertEqual(([w["code"] for w in inv["warnings"]], inv["shopping"][0]["need"], inv["shopping"][0]["cost"]),
                         (["low"], 11.5, 57.5))

        self.assertEqual(c.delete(f"/api/partners/{sup['id']}").status_code, 409)        # named by the item and lot
        self.assertEqual(c.put(f"/api/inventory/lots/{lid}", json={"blocked": True}).get_json()["state"]["stock"], 0)
        it = c.delete(f"/api/inventory/lots/{lid}").get_json()
        self.assertEqual(it["lots"], [])
        self.assertTrue(c.delete(f"/api/inventory/items/{iid}").get_json()["ok"])
        self.assertEqual(c.get(f"/api/inventory/items/{iid}").status_code, 404)
        import sqlite3
        db = sqlite3.connect(self.db)
        acts = db.execute("SELECT tbl, action FROM audit WHERE tbl LIKE 'inv_%' OR tbl='partners' ORDER BY id").fetchall()
        db.close()
        self.assertIn(("inv_lots", "delete"), acts)
        self.assertIn(("inv_items", "delete"), acts)
        self.assertEqual(sum(1 for t, a in acts if t == "inv_moves" and a == "insert"), 3)

    def test_prices_from_the_inventory(self):
        c = self.c
        b = c.post("/api/batches", json={"name": "261216"}).get_json()
        lines = lambda: {x["name"]: x for x in c.get(f"/api/batches/{b['id']}/yield").get_json()["costs"]["lines"]}
        self.assertEqual((lines()["Lactic acid 88 %"]["source"], lines()["Lactic acid 88 %"]["cost"]), ("none", None))
        self.assertEqual(c.get("/api/brewing/prices").status_code, 404)      # no price list any more
        it = c.post("/api/inventory/items", json={"category": "chem", "name": "Lactic acid 88 %", "unit": "g",
                                                  "price": 20.0}).get_json()
        ln = lines()["Lactic acid 88 %"]
        self.assertEqual((ln["source"], ln["price_from"], ln["price"], ln["item_id"], ln["estimate"]),
                         ("item", "item", 20.0, it["id"], True))
        lot = c.post(f"/api/inventory/items/{it['id']}/lots", json={"qty": 500, "price_total": 15}).get_json()["lots"][0]
        self.assertAlmostEqual(lot["price"], 30.0)                          # 15 for 500 g: 30 per kg
        ln = lines()["Lactic acid 88 %"]                                     # not started: the last lot
        self.assertEqual((ln["price_from"], ln["price"]), ("lot", 30.0))
        epsom = c.post("/api/inventory/items", json={"category": "chem", "name": "Bitter salt", "unit": "kg",
                                                     "price": 9.5, "data": {"water_salt": "epsom"}}).get_json()
        salt = next(s for s in c.get("/api/water").get_json()["salts"] if s["key"] == "epsom")
        self.assertEqual((salt["price_kg"], salt["item"]["id"]), (9.5, epsom["id"]))

    def test_batch_bookings(self):
        c = self.c
        rice = c.post("/api/inventory/items", json={"category": "rice", "name": "Yamada 60", "unit": "kg"}).get_json()
        rl = c.post(f"/api/inventory/items/{rice['id']}/lots", json={"code": "R1", "qty": 10, "price": 6}).get_json()["lots"][0]
        r2 = c.post(f"/api/inventory/items/{rice['id']}/lots", json={"code": "R2", "qty": 5, "price": 8}).get_json()["lots"][-1]
        acid = c.post("/api/inventory/items", json={"category": "chem", "name": "Lactic acid 80 %", "unit": "ml",
                                                    "price": 40}).get_json()
        al = c.post(f"/api/inventory/items/{acid['id']}/lots", json={"code": "A1", "qty": 50, "price": 50}).get_json()["lots"][0]
        b = c.post("/api/batches", json={"name": "261216"}).get_json()
        bid = b["id"]
        ev = lambda body: c.post(f"/api/batches/{bid}/events", json=body)
        r = ev({"kind": "rice", "ts": 1000, "data": {"kind": "koji", "name": "Koji 1", "input_g": 2000, "inv_lot": rl["id"]}})
        self.assertEqual(r.status_code, 200)
        stock = lambda iid, lid: next(l["stock"] for l in c.get(f"/api/inventory/items/{iid}").get_json()["lots"]
                                      if l["id"] == lid)
        self.assertEqual(stock(rice["id"], rl["id"]), 8)                     # a single lot (as before schema 9)
        kake = ev({"kind": "rice", "ts": 1100, "data": {"kind": "kakemai", "name": "Kake 1", "input_g": 3000,
                   "lots": [{"inv_lot": rl["id"], "qty": 2500}, {"inv_lot": r2["id"], "qty": 400}, {"lot_ref": "bag 3", "qty": 50}]}})
        self.assertEqual(kake.get_json()["data"]["lots"][2], {"lot_ref": "bag 3", "qty": 50.0})
        self.assertEqual((stock(rice["id"], rl["id"]), stock(rice["id"], r2["id"])), (5.5, 4.6))
        self.assertEqual(c.post(f"/api/batches/{bid}/start").status_code, 200)
        add = {"kind": "addition", "ts": 2000, "data": {"stage": "Moto", "water_ml": 1000, "extras": [
            {"name": "Lactic acid 88 %", "amount": 12, "unit": "g", "inv_lot": al["id"]}]}}
        r = ev(add)
        self.assertEqual(r.status_code, 400)                                # g from ml: no density
        self.assertIn("density", r.get_json()["error"])
        self.assertEqual(len(c.get(f"/api/batches/{bid}/events").get_json()), 2)       # rolled back
        c.put(f"/api/inventory/items/{acid['id']}", json={"data": {"density": 1.2}})
        r = ev(add).get_json()
        self.assertEqual(stock(acid["id"], al["id"]), 40)                    # 12 g = 10 ml
        self.assertEqual(r["inventory_low"], [])
        costs = c.get(f"/api/batches/{bid}/yield").get_json()["costs"]
        ln = {x["name"]: x for x in costs["lines"]}
        self.assertEqual((ln["Yamada 60 · lot R1"]["cost"], ln["Yamada 60 · lot R2"]["cost"],
                          ln["Lactic acid 80 % · lot A1"]["cost"]), (4.5 * 6, 0.4 * 8, 0.5))
        self.assertEqual((ln["Yamada 60 · lot R1"]["estimate"], ln["Yamada 60 · lot R1"]["source"]), (False, "lot"))
        self.assertNotIn("Lactic acid 88 %", ln)
        # not booked (the external 50 g, the rice the plan wants beyond the logged lots): no plan link, so at the
        # price of the item the batch booked lots of (its last lot received up to the start: R2)
        self.assertEqual((ln["Yamada 60"]["source"], ln["Yamada 60"]["estimate"], ln["Yamada 60"]["price"],
                          ln["Yamada 60"]["lot"]), ("item", True, 8, "R2"))
        self.assertAlmostEqual(costs["estimated"], sum(x["cost"] or 0 for x in costs["lines"] if x["estimate"]))
        # edit: more acid, then delete the event: the stock follows
        add["data"]["extras"][0]["amount"] = 72
        r = c.put(f"/api/batches/{bid}/events/{r['id']}", json=add).get_json()
        self.assertEqual((stock(acid["id"], al["id"]), r["inventory_low"][0]["stock"]), (-10, -10))
        inv = c.get("/api/inventory").get_json()
        self.assertIn("negative", [w["code"] for w in inv["warnings"]])
        self.assertEqual(c.delete(f"/api/inventory/items/{acid['id']}").status_code, 409)
        c.put(f"/api/inventory/lots/{al['id']}", json={"blocked": True})
        add["data"]["extras"][0]["amount"] = 6
        self.assertEqual(c.put(f"/api/batches/{bid}/events/{r['id']}", json=add).status_code, 409)   # blocked
        self.assertEqual(c.delete(f"/api/batches/{bid}/events/{r['id']}").status_code, 200)
        self.assertEqual(stock(acid["id"], al["id"]), 50)
        # export: the lot as an external number
        x = c.get(f"/api/batches/{bid}/export.json").get_json()
        d = [e["data"] for e in x["batches"][0]["events"] if e["kind"] == "rice"]
        self.assertEqual(d[0]["lots"], [{"lot_ref": "Yamada 60 · R1", "qty": 2000.0}])
        self.assertEqual([r["lot_ref"] for r in d[1]["lots"]], ["Yamada 60 · R1", "Yamada 60 · R2", "bag 3"])
        c.delete(f"/api/batches/{bid}")
        self.assertEqual((stock(rice["id"], rl["id"]), stock(rice["id"], r2["id"])), (10, 5))
        nid = c.post("/api/import", json=x).get_json()["batches"][0]["id"]   # an import books nothing
        self.assertEqual((stock(rice["id"], rl["id"]), stock(rice["id"], r2["id"])), (10, 5))
        d = [e["data"] for e in c.get(f"/api/batches/{nid}/events").get_json() if e["kind"] == "rice"]
        self.assertEqual(d[1]["lots"][1], {"lot_ref": "Yamada 60 · R2", "qty": 400.0})

    def test_water_of_an_addition_opened_again(self):
        """The analysis gives an addition's water rows: the form shows them again, and saving the
        addition again (e.g. for another change) keeps the water booked."""
        c = self.c
        w = c.post("/api/inventory/items", json={"category": "water", "name": "Spring water", "unit": "L"}).get_json()
        wl = c.post(f"/api/inventory/items/{w['id']}/lots", json={"code": "W1", "qty": 4}).get_json()["lots"][0]
        bid = c.post("/api/batches", json={"name": "261222"}).get_json()["id"]
        self.assertEqual(c.post(f"/api/batches/{bid}/start").status_code, 200)
        rows = [{"inv_lot": wl["id"], "ml": 364.0}, {"lot_ref": "bottle 2", "ml": 50.0}]
        e = c.post(f"/api/batches/{bid}/events", json={"kind": "addition", "ts": 2000, "data": {
            "stage": "Moto", "water_ml": 414, "extras": [], "water_from": rows}}).get_json()
        stock = lambda: next(l["stock"] for l in c.get(f"/api/inventory/items/{w['id']}").get_json()["lots"])
        self.assertAlmostEqual(stock(), 3.636)
        a = next(x for x in c.get(f"/api/batches/{bid}/analysis").get_json()["additions"] if x["id"] == e["id"])
        self.assertEqual(a["water_from"], rows)
        again = {k: a[k] for k in ("stage", "water_ml", "extras", "water_from")}
        again["extras"] = [{"name": "Lactic acid", "amount": 2, "unit": "g"}]           # the other change
        self.assertEqual(c.put(f"/api/batches/{bid}/events/{e['id']}", json={"kind": "addition", "ts": 2000,
                                                                          "data": again}).status_code, 200)
        self.assertAlmostEqual(stock(), 3.636)                                         # still booked

    def test_tap_water_rows(self):
        """A water row may name a tap water item: kept with the addition, no stock, no booking, not a gap
        in the trace; an exchange file names it as text."""
        c = self.c
        tap = c.post("/api/inventory/items", json={"category": "water", "name": "Town water", "unit": "L",
                                                  "data": {"kind": "tap"}}).get_json()
        acid = c.post("/api/inventory/items", json={"category": "chem", "name": "Lactic acid", "unit": "g"}).get_json()
        w = c.post("/api/inventory/items", json={"category": "water", "name": "Spring water", "unit": "L"}).get_json()
        wl = c.post(f"/api/inventory/items/{w['id']}/lots", json={"code": "W1", "qty": 4}).get_json()["lots"][0]
        bid = c.post("/api/batches", json={"name": "261223"}).get_json()["id"]
        c.post(f"/api/batches/{bid}/start")
        rows = [{"inv_lot": wl["id"], "ml": 218.4}, {"inv_item": tap["id"], "ml": 145.6}]
        add = lambda rows: c.post(f"/api/batches/{bid}/events", json={"kind": "addition", "ts": 2000, "data": {
            "stage": "Moto", "water_ml": 364, "extras": [], "water_from": rows}})
        self.assertEqual(add([{"inv_item": acid["id"], "ml": 10}]).status_code, 404)        # not a water
        e = add(rows).get_json()
        self.assertEqual(e["data"]["water_from"], rows)
        self.assertEqual(e["inventory_low"], [])
        self.assertEqual(c.get(f"/api/inventory/items/{tap['id']}").get_json()["lots"], [])  # no stock, no booking
        self.assertAlmostEqual(next(l["stock"] for l in c.get(f"/api/inventory/items/{w['id']}").get_json()["lots"]), 3.7816)
        t = c.get(f"/api/batches/{bid}/trace").get_json()
        x = next(i for i in t["inputs"] if i.get("item_id"))
        self.assertEqual((x["item"], x["amount"], x["lot_id"]), ("Town water", 145.6, None))
        self.assertFalse([g for g in t["gaps"] if "Water" in g["text"]])
        d = next(ev["data"] for ev in c.get(f"/api/batches/{bid}/export.json").get_json()["batches"][0]["events"]
                 if ev["kind"] == "addition")
        self.assertEqual(d["water_from"], [{"lot_ref": "Spring water · W1", "ml": 218.4},
                                           {"lot_ref": "Town water (tap water)", "ml": 145.6}])

    def test_plan_links(self):
        c = self.c
        rice = c.post("/api/inventory/items", json={"category": "rice", "name": "Yamada 60", "unit": "kg"}).get_json()
        c.post(f"/api/inventory/items/{rice['id']}/lots", json={"code": "R1", "qty": 1, "price": 6})
        kin = c.post("/api/inventory/items", json={"category": "micro", "name": "Tane-koji", "unit": "g", "price": 2,
                                                   "data": {"kind": "koji_kin"}}).get_json()
        acid = c.post("/api/inventory/items", json={"category": "chem", "name": "Lactic acid 80 %", "unit": "ml",
                                                    "price": 40, "data": {"density": 1.2}}).get_json()
        c.post(f"/api/inventory/items/{acid['id']}/lots", json={"code": "A1", "qty": 100, "price": 4})
        b = c.post("/api/batches", json={"name": "261217"}).get_json()
        plan = b["plan"]
        plan["rice"]["kin_g_per_kg"] = 1.0
        plan["links"].update(koji_rice=rice["uid"], kakemai=rice["uid"], koji_kin=kin["uid"])
        plan["additions"][0]["item"] = acid["uid"]
        b = c.put(f"/api/batches/{b['id']}", json={"plan": plan}).get_json()
        self.assertEqual(b["plan"]["links"]["koji_kin"], kin["uid"])
        r = c.get(f"/api/batches/{b['id']}/stock").get_json()
        rows = {x["what"]: x for x in r["rows"]}
        self.assertEqual(rows["Koji rice (dry)"]["item"]["name"], "Yamada 60")
        self.assertAlmostEqual(rows["Kakemai (dry)"]["short"], b["amounts"]["rice_g"] / 1000 - 1)   # both on one item
        self.assertEqual(rows["Koji-kin"]["short"], rows["Koji-kin"]["need"])   # no lot yet
        self.assertEqual(rows["Lactic acid 88 %"]["item"]["name"], "Lactic acid 80 %")
        self.assertEqual(rows["Lactic acid 88 %"]["short"], 0.0)
        self.assertIsNone(rows["Dry yeast"]["item"])
        # costs: the linked item's price for the planned acid and koji-kin
        ln = {x["name"]: x for x in c.get(f"/api/batches/{b['id']}/yield").get_json()["costs"]["lines"]}
        self.assertEqual(ln["Lactic acid 88 %"]["source"], "item")
        self.assertEqual((ln["Lactic acid 88 %"]["unit"], ln["Lactic acid 88 %"]["price_from"]), ("ml", "lot"))
        self.assertAlmostEqual(ln["Lactic acid 88 %"]["cost"], b["amounts"]["additions"][0]["amount"] / 1.2 / 1000 * 4, 4)
        self.assertAlmostEqual(ln["Koji-kin"]["amount"], b["amounts"]["koji_g"] / 1000)
        self.assertAlmostEqual(ln["Yamada 60"]["amount"], b["amounts"]["rice_g"])     # both kinds on the linked item
        self.assertEqual((ln["Yamada 60"]["price"], ln["Yamada 60"]["price_from"]), (6, "lot"))
        self.assertNotIn("Rice (dry)", ln)
        self.assertEqual(ln["Koji-kin"]["source"], "item")
        # the shopping list counts planned batches only when switched on
        sh = lambda: {x["name"]: x for x in c.get("/api/inventory").get_json()["shopping"]}
        self.assertEqual(sh(), {})
        cfg = c.get("/api/inventory/settings").get_json()
        c.put("/api/inventory/settings", json={**cfg, "plan_need": True})
        self.assertAlmostEqual(sh()["Yamada 60"]["need"], b["amounts"]["rice_g"] / 1000 - 1)
        self.assertIn("Tane-koji", sh())
        c.post(f"/api/batches/{b['id']}/start")
        self.assertNotIn("Yamada 60", sh())                                    # started: not planned any more

    def test_products(self):
        c = self.c
        item = lambda body: c.post("/api/inventory/items", json=body).get_json()
        lot = lambda iid, body: c.post(f"/api/inventory/items/{iid}/lots", json=body).get_json()["lots"][-1]
        bottle = item({"category": "pack", "name": "Bottle 720 ml", "unit": "pcs", "data": {"kind": "bottle", "size_ml": 720}})
        bl = lot(bottle["id"], {"code": "G1", "qty": 50, "price": 0.8})
        cap = item({"category": "pack", "name": "Cap", "unit": "pcs", "data": {"kind": "closure"}})
        cl = lot(cap["id"], {"code": "C1", "qty": 100, "price": 0.1})
        buyer = c.post("/api/partners", json={"name": "Wine shop", "roles": ["buyer"]}).get_json()
        b = c.post("/api/batches", json={"name": "261218"}).get_json()
        bid = b["id"]
        c.post(f"/api/batches/{bid}/start", json={"ts": 1000})
        ev = lambda body: c.post(f"/api/batches/{bid}/events", json=body).get_json()
        stock = lambda iid: c.get(f"/api/inventory/items/{iid}").get_json()["state"]["stock"]
        # pressing: the kasu into a new product item (kg)
        pr = ev({"kind": "press", "ts": 2000, "data": {"volume_l": 2, "abv": 17, "kasu_g": 1500, "kasu_item": "new"}})
        kasu = c.get(f"/api/inventory/items/{pr['data']['kasu_item']}").get_json()
        self.assertEqual((kasu["name"], kasu["unit"], kasu["category"], kasu["state"]["stock"]), ("Sake kasu", "kg", "product", 1.5))
        self.assertEqual((kasu["lots"][0]["code"], kasu["lots"][0]["origin"], kasu["lots"][0]["batch"]), ("261218", "production", "261218"))
        # bottling: 10 bottles into "Sake 720 ml", bottles and caps from their lots
        step = {"kind": "step", "ts": 3000, "data": {"step": "bottling", "lot": "B-1",
                "bottles": [{"size_ml": 720, "count": 10, "inv_item": "new"}],
                "pack": [{"inv_lot": bl["id"], "qty": 10}, {"inv_lot": cl["id"], "qty": 10}, {"lot_ref": "L-9", "qty": 10}]}}
        st = ev(step)
        sid = st["data"]["bottles"][0]["inv_item"]
        sake = c.get(f"/api/inventory/items/{sid}").get_json()
        self.assertEqual((sake["name"], sake["unit"], sake["data"]["size_ml"], sake["state"]["stock"]), ("Sake 720 ml", "pcs", 720, 10))
        sl = sake["lots"][0]
        self.assertEqual((sl["code"], sl["received_qty"]), ("B-1", 10))
        self.assertEqual((stock(bottle["id"]), stock(cap["id"])), (40, 90))
        costs = c.get(f"/api/batches/{bid}/yield").get_json()["costs"]
        self.assertIn("Bottle 720 ml · lot G1", [x["name"] for x in costs["lines"]])
        self.assertAlmostEqual(sl["price"], costs["per_l_bottled"] * 0.72, 3)     # costs per bottle
        self.assertEqual(c.delete(f"/api/inventory/lots/{sl['id']}").status_code, 409)
        x = next(e for e in c.get(f"/api/batches/{bid}/export.json").get_json()["batches"][0]["events"]
                 if e["kind"] == "step")["data"]
        self.assertEqual(([r.get("lot_ref") for r in x["pack"]], x["bottles"]),
                         (["Bottle 720 ml · G1", "Cap · C1", "L-9"], [{"size_ml": 720, "count": 10}]))
        # out to a buyer
        r = c.post(f"/api/inventory/lots/{sl['id']}/moves", json={"kind": "out", "qty": 4, "partner_id": buyer["id"],
                                                               "note": "invoice 17"})
        self.assertEqual(r.get_json()["state"]["stock"], 6)
        out = next(m for m in r.get_json()["moves"] if m["kind"] == "out")
        self.assertEqual((out["qty"], out["partner"]), (-4, "Wine shop"))
        d = c.get(f"/api/partners/{buyer['id']}").get_json()["deliveries"]
        self.assertEqual([(x["item"], x["lot"], x["qty"], x["batch"]) for x in d], [("Sake 720 ml", "B-1", 4, "261218")])
        self.assertEqual(c.delete(f"/api/partners/{buyer['id']}").status_code, 409)
        # fewer bottles: the lot follows; the same item stays
        step["data"]["bottles"] = st["data"]["bottles"]
        step["data"]["bottles"][0]["count"] = 8
        c.put(f"/api/batches/{bid}/events/{st['id']}", json=step)
        self.assertEqual(stock(sid), 4)
        self.assertEqual(len(c.get(f"/api/inventory/items/{sid}").get_json()["lots"]), 1)
        # deleting the bottling: not while bottles went out
        r = c.delete(f"/api/batches/{bid}/events/{st['id']}")
        self.assertEqual(r.status_code, 409)
        self.assertIn("delete it in the inventory", r.get_json()["error"])
        self.assertEqual(stock(bottle["id"]), 40)                              # rolled back
        self.assertEqual(c.delete(f"/api/inventory/moves/{out['id']}").status_code, 200)
        self.assertEqual(c.delete(f"/api/batches/{bid}/events/{st['id']}").status_code, 200)
        self.assertEqual((stock(sid), stock(bottle["id"]), stock(cap["id"])), (0, 50, 100))
        self.assertEqual(c.get(f"/api/inventory/items/{sid}").get_json()["lots"], [])
        # the batch deleted: its kasu lot goes too
        self.assertEqual(c.delete(f"/api/batches/{bid}").status_code, 200)
        self.assertEqual(stock(kasu["id"]), 0)

    def test_trace(self):
        import prefs
        c = self.c
        item = lambda body: c.post("/api/inventory/items", json=body).get_json()
        lot = lambda iid, body: c.post(f"/api/inventory/items/{iid}/lots", json=body).get_json()["lots"][-1]
        sup = c.post("/api/partners", json={"name": "Rice Farm", "roles": ["supplier"]}).get_json()
        buyer = c.post("/api/partners", json={"name": "Wine shop", "roles": ["buyer"],
                                              "contact": {"city": "Kyoto", "email": "shop@example.com"}}).get_json()
        rice = item({"category": "rice", "name": "Yamada 60", "unit": "kg"})
        rl = lot(rice["id"], {"code": "R1", "qty": 10, "price": 6, "supplier_id": sup["id"]})
        acid = item({"category": "chem", "name": "Lactic acid", "unit": "g"})
        al = lot(acid["id"], {"code": "A1", "qty": 100})
        bottle = item({"category": "pack", "name": "Bottle 720", "unit": "pcs", "data": {"kind": "bottle", "size_ml": 720}})
        bl = lot(bottle["id"], {"code": "G1", "qty": 20})
        b = c.post("/api/batches", json={"name": "261219"}).get_json()
        bid = b["id"]
        ev = lambda body: c.post(f"/api/batches/{bid}/events", json=body)
        ev({"kind": "rice", "ts": 1000, "data": {"kind": "koji", "name": "Koji 1", "input_g": 1000, "inv_lot": rl["id"],
                                                 "kin_g": 1, "kin_ref": "KIN-7"}})
        c.post(f"/api/batches/{bid}/start", json={"ts": 2000})
        ev({"kind": "addition", "ts": 3000, "data": {"stage": "Moto", "water_ml": 1000, "kakemai_g": 1000, "extras": [
            {"name": "Lactic acid", "amount": 2, "unit": "g", "inv_lot": al["id"]},
            {"name": "Yeast nutrient", "amount": 2.5, "unit": "g"}]}})
        ev({"kind": "press", "ts": 9000, "data": {"volume_l": 3, "kasu_g": 1000, "kasu_item": "new"}})
        ev({"kind": "dilution", "ts": 9100, "data": {"water_ml": 500}})
        st = ev({"kind": "step", "ts": 9200, "data": {"step": "bottling", "lot": "T-1", "pack": [{"inv_lot": bl["id"], "qty": 3}],
                                                      "bottles": [{"size_ml": 720, "count": 3, "inv_item": "new"}]}}).get_json()
        sake_lot = c.get(f"/api/inventory/items/{st['data']['bottles'][0]['inv_item']}").get_json()["lots"][0]
        c.post(f"/api/inventory/lots/{sake_lot['id']}/moves", json={"kind": "out", "qty": 2, "partner_id": buyer["id"]})
        # the batch: back and forward
        t = c.get(f"/api/batches/{bid}/trace").get_json()
        self.assertEqual([(x["kind"], x["what"]) for x in t["inputs"]],
                         [("rice", "Koji 1 (dry)"), ("koji-kin", "Koji-kin for Koji 1"), ("addition", "Lactic acid"),
                          ("addition", "Yeast nutrient"), ("packaging", "Packaging")])
        self.assertEqual((t["inputs"][0]["lot"]["supplier"], t["inputs"][1]["ref"]), ("Rice Farm", "KIN-7"))
        self.assertEqual([g["text"] for g in t["gaps"]],
                         ["Yeast nutrient: no lot (Moto)", "Kakemai: 1.00 kg added, no rice lot of it logged"])
        self.assertEqual(sorted(p["item"] for p in t["products"]), ["Sake 720 ml", "Sake kasu"])
        sp = next(p for p in t["products"] if p["item"] == "Sake 720 ml")
        self.assertEqual((sp["balance"]["in"], sp["balance"]["out"], sp["balance"]["stock"], sp["out"][0]["partner"]),
                         (3, 2, 1, "Wine shop"))
        self.assertIn("Kyoto", sp["out"][0]["contact"])
        bal = t["balance"]
        self.assertEqual((bal["pressed_l"], bal["dilution_l"], bal["kasu_g"]), (3, 0.5, 1000))
        self.assertAlmostEqual(bal["bottled_l"], 2.16)
        self.assertAlmostEqual(bal["tank_l"], 1.34)
        self.assertAlmostEqual(bal["rest_l"], 0)
        # a bought lot: forward to the buyers
        t = c.get(f"/api/inventory/lots/{rl['id']}/trace").get_json()
        self.assertEqual((t["balance"]["in"], t["balance"]["used"], t["balance"]["stock"]), (10, 1, 9))
        self.assertEqual([(x["name"], x["qty"]) for x in t["batches"]], [("261219", 1)])
        self.assertEqual([(x["name"], len(x["deliveries"])) for x in t["buyers"]], [("Wine shop", 1)])
        self.assertIsNone(t["back"])
        # a product lot: back to its batch's inputs
        t = c.get(f"/api/inventory/lots/{sake_lot['id']}/trace").get_json()
        self.assertEqual(len(t["back"]), 5)
        self.assertEqual(t["products"][0]["lot_id"], sake_lot["id"])
        # search: lot codes, external numbers, batches
        r = c.get("/api/trace/search?q=kin-7").get_json()
        self.assertEqual([(x["ref"], x["batches"][0]["name"]) for x in r["refs"]], [("KIN-7", "261219")])
        self.assertEqual([x["code"] for x in c.get("/api/trace/search?q=R1").get_json()["lots"]], ["R1"])
        self.assertEqual([x["name"] for x in c.get("/api/trace/search?q=2612").get_json()["batches"]], ["261219"])
        # reports and CSV
        for u in (f"/api/batches/{bid}/trace.xlsx", f"/api/inventory/lots/{rl['id']}/trace.xlsx",
                  f"/api/inventory/lots/{sake_lot['id']}/trace.xlsx"):
            r = c.get(u)
            self.assertEqual((r.status_code, r.data[:2]), (200, b"PK"))
        csv_ = c.get("/api/inventory/moves.csv").get_data(as_text=True).splitlines()
        self.assertEqual(csv_[0], "sep=;")
        self.assertTrue(csv_[1].startswith("date;movement;item"))
        self.assertTrue(any(";use;Lactic acid;chem;g;-2;A1;" in x for x in csv_))
        self.assertTrue(any(";out;Sake 720 ml;product;pcs;-2;T-1;production;;Wine shop;" in x for x in csv_))
        pt = c.get("/api/inventory/stock.csv?point=1").get_data(as_text=True).splitlines()
        self.assertTrue(pt[0].startswith("item,category,unit,lot"))
        self.assertTrue(any(x.startswith("Sake kasu,product,kg,261219,production,") for x in pt))
        self.assertEqual(len(c.get("/api/inventory/moves.csv?from=2100-01-01").get_data(as_text=True).splitlines()), 2)
        # a recall blocks the lot and what was made from it
        r = c.post(f"/api/inventory/lots/{rl['id']}/recall").get_json()
        self.assertEqual(sorted(r["blocked"]), ["Sake 720 ml · T-1", "Sake kasu · 261219", "Yamada 60 · R1"])
        self.assertEqual(c.post(f"/api/inventory/lots/{rl['id']}/recall").get_json()["blocked"], [])
        # pro mode with lots required
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        old = prefs.DATA
        self.addCleanup(setattr, prefs, "DATA", old)
        prefs.init(tmp.name)
        prefs.save({"devices": True, "mode": "pro", "lots_required": True})
        add = {"kind": "addition", "ts": 4000, "data": {"stage": "Moto", "extras": [{"name": "Salt", "amount": 1, "unit": "g"}]}}
        r = ev(add)
        self.assertEqual(r.status_code, 400)
        self.assertIn("Salt", r.get_json()["error"])
        add["data"]["extras"][0]["lot_ref"] = "S-1"
        self.assertEqual(ev(add).status_code, 200)
        self.assertEqual(ev({"kind": "step", "ts": 9300, "data": {"step": "bottling",
                                                                 "bottles": [{"size_ml": 720, "count": 1}]}}).status_code, 400)
        prefs.save({"devices": True, "mode": "normal", "lots_required": True})
        self.assertEqual(ev({"kind": "step", "ts": 9300, "data": {"step": "bottling",
                                                                 "bottles": [{"size_ml": 720, "count": 1}]}}).status_code, 200)

    def test_settings(self):
        c = self.c
        s = c.put("/api/inventory/settings", json={"extra": {"pack": [{"label": "Closure", "type": "text"}]},
                                                    "own": [{"label": "Fruit", "unit": "kg"}]}).get_json()
        own = s["own"][0]["key"]
        self.assertEqual([x["key"] for x in s["categories"]][-1], own)
        it = c.post("/api/inventory/items", json={"category": own, "name": "Yuzu"}).get_json()
        self.assertEqual(it["unit"], "kg")
        self.assertEqual(c.put("/api/inventory/settings", json={"own": []}).status_code, 409)
        c.delete(f"/api/inventory/items/{it['id']}")
        self.assertEqual(c.put("/api/inventory/settings", json={"own": []}).status_code, 200)


if __name__ == "__main__":
    unittest.main()
