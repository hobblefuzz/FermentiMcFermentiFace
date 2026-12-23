"""Tests for the import of spreadsheet data: sake/sheet.py (reading),
sheet_api.py (checking, writing, taking back), import_guide.py and the MCP
tools. The way a Claude that knows nothing of the dashboard goes: guide,
check, import."""

import copy
import datetime
import json
import os
import re
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)

try:
    import flask
except ImportError:                 # these tests need Flask
    flask = None

DAY = 86400.0
STAGES = [{"name": "Moto", "day": 0, "kakemai_g": 230, "koji_g": 90, "water_ml": 370},
          {"name": "Hatsuzoe", "day": 8, "kakemai_g": 350, "koji_g": 180, "water_ml": 640},
          {"name": "Nakazoe", "day": 10, "kakemai_g": 790, "koji_g": 260, "water_ml": 1270},
          {"name": "Tomezoe", "day": 11, "kakemai_g": 1260, "koji_g": 350, "water_ml": 2280},
          {"name": "Joso", "day": 33, "logs": "pressing", "text": "Press in bags", "temp": "4 °C"},
          {"name": "Hiire", "day": 47, "logs": "hiire"}]
RECIPE = {"name": "House junmai", "target_smv": 3, "target_abv": 16, "stages": STAGES, "notes": "Yamada Nishiki 60 %",
          "additions": [{"name": "Lactic acid", "amount": 2.28, "per": "water"},
                        {"name": "Dry yeast", "amount": 4.2, "after_days": 2},
                        {"name": "Campden", "amount": 1, "per": "nothing", "unit": "pcs", "stage": "joso"}],
          "schedule": [{"stage": "Hatsuzoe", "after_days": 1, "text": "Odori: rest", "temp": "15 °C"}, {"text": "Clean"}],
          "course": {"columns": ["moromi_day", "smv", "abv"], "rows": [[3, -55, 8], [13, 0, 16]]}}


def at(s):
    return datetime.datetime.fromisoformat(s).timestamp()


def batch(**kw):
    return {"name": "Batch 7", "recipe": "house junmai", "started": "2026-01-10", "finished": "2026-02-12", **kw}


@unittest.skipIf(flask is None, "Flask not installed")
class Sheet(unittest.TestCase):
    def setUp(self):
        import test_auth
        self.dir = tempfile.TemporaryDirectory()
        self.app = test_auth.make_app(self.dir.name)
        self.c, self.n = self.app.test_client(), 0
        self.tokens = {s: self.c.post("/api/auth/tokens", json={"name": s, "scope": s}).get_json()["token"]
                       for s in ("read", "write")}

    def tearDown(self):
        self.dir.cleanup()

    def rpc(self, method, params=None, scope="write"):
        self.n += 1
        return self.c.post("/mcp", json={"jsonrpc": "2.0", "id": self.n, "method": method, "params": params or {}},
                           headers={"Authorization": "Bearer " + self.tokens[scope]}).get_json()

    def tool(self, name, scope="write", **args):
        """(answer, whether it is an error)"""
        res = self.rpc("tools/call", {"name": name, "arguments": args}, scope)["result"]
        text = res["content"][0]["text"]
        return (text if res["isError"] or name == "import_guide" else json.loads(text)), res["isError"]

    def check(self, **data):
        out, err = self.tool("check_import", **data)
        self.assertFalse(err, out)
        return out

    def problems(self, **data):
        out = self.check(**data)
        self.assertFalse(out["can_be_imported"], out)
        return "\n".join(out["problems"])

    def load(self, **data):
        """Check, then import: the check has to have promised the same."""
        first = self.check(**data)
        self.assertTrue(first["can_be_imported"], first)
        out, err = self.tool("import_data", **data)
        self.assertFalse(err, out)
        self.assertTrue(out["imported"], out)
        strip = lambda d: {k: [{x: v for x, v in r.items() if x != "id"} for r in d.get(k, [])] for k in
                           ("recipes", "batches", "items", "partners", "sakes")}
        self.assertEqual(strip(first), strip(out))
        return out

    def get(self, path):
        r = self.c.get(path)
        self.assertEqual(r.status_code, 200, path)
        return r.get_json()

    # ------------------------------------------------------------- the guide
    def test_guide(self):
        import import_guide
        from sake import sheet
        text, _ = self.tool("import_guide")
        for kind, spec in sheet.FIELDS.items():
            self.assertRegex(text, rf"(?m)^{kind}( \(.*\))?:$")
            for k in spec:
                self.assertRegex(text, rf"\b{k}\b", f"{kind}.{k}")
        self.assertIn("Sokujo standard", text)                       # what is there already
        self.assertNotIn("may not write", text)
        example = json.loads(import_guide.SKELETON.split("Example:\n")[1])
        out = self.load(**example)
        self.assertEqual(out["batches"][0]["computed"][0]["baume"], 5.43)
        words, _ = self.tool("import_guide", topic="tasting")
        self.assertIn("umami", words)
        # a token that may only read: the guide says what is missing, the tools are not there
        text, _ = self.tool("import_guide", scope="read")
        self.assertIn("may not write", text)
        names = {t["name"]: t for t in self.rpc("tools/list", scope="read")["result"]["tools"]}
        self.assertIn("import_guide", names)
        self.assertFalse({"check_import", "import_data", "undo_import"} & set(names))
        names = {t["name"]: t["annotations"] for t in self.rpc("tools/list")["result"]["tools"]}
        self.assertTrue(names["check_import"]["readOnlyHint"])
        self.assertFalse(names["import_data"]["readOnlyHint"])
        self.assertTrue(names["undo_import"]["destructiveHint"])
        self.assertIn("import_guide", self.rpc("initialize", {"protocolVersion": "2025-06-18"})["result"]["instructions"])
        r = self.c.post("/api/import/sheet?dry=1", json={}, headers={"Authorization": "Bearer " + self.tokens["read"]})
        self.assertEqual(r.status_code, 403)

    # ------------------------------------------------------------- recipes
    def test_recipe(self):
        out = self.load(recipes=[RECIPE])
        r = out["recipes"][0]
        self.assertEqual((r["rice_g"], r["koji_g"], r["water_ml"], r["moromi_day_1"]), (3510, 880, 4560, "Tomezoe"))
        self.assertEqual([(s["name"], s.get("kakemai_g"), s.get("koji_g"), s.get("water_ml")) for s in r["stages"]][:2],
                         [("Moto", 230, 90, 370), ("Hatsuzoe", 350, 180, 640)])
        self.assertEqual([(a["name"], a["amount"], a["stage"], a["after_days"]) for a in r["additions"]],
                         [("Lactic acid", 2.28, "Moto", 0), ("Dry yeast", 4.2, "Moto", 2), ("Campden", 1, "Joso", 0)])
        t = self.get(f"/api/templates/{r['id']}")
        self.assertEqual([(x["anchor"], x["offset"], x["action"], x["name"]) for x in t["plan"]["tasks"]], [
            ("Moto", 0, "addition", "Moto"), ("Moto", 0, "addition", "Lactic acid"), ("start", 0, "", "Clean"),
            ("Moto", 2, "addition", "Dry yeast"), ("Hatsuzoe", 0, "addition", "Hatsuzoe"), ("Hatsuzoe", 1, "", "Odori: rest"),
            ("Nakazoe", 0, "addition", "Nakazoe"), ("Tomezoe", 0, "addition", "Tomezoe"), ("Joso", 0, "press", "Press in bags"),
            ("Joso", 0, "addition", "Campden"), ("Hiire", 0, "step:hiire", "Hiire")])
        self.assertEqual((t["plan"]["targets"], t["plan"]["notes"]), ({"smv": 3, "abv": 16}, "Yamada Nishiki 60 %"))
        ref = self.get(f"/api/references/{t['plan']['reference']}")
        self.assertEqual([(p["mday"], p["baume"], p["abv"]) for p in ref["points"]], [(3, 5.5, 8), (13, 0, 16)])
        self.assertEqual([s["rice_pct"] for s in t["plan"]["stages"]][:4], [9.1168, 15.0997, 29.9145, 45.8689])   # readable
        # another size: what grows with the rice or the water does, the rest stays
        plan = copy.deepcopy(t["plan"])
        plan["size"]["rice_g"] *= 2
        from sake import plan as P
        self.assertEqual([round(a["amount"], 3) for a in P.compute(plan)["additions"]], [4.56, 8.4, 1])

    def test_shares(self):
        """The same recipe in % gives the same amounts; rounded shares are scaled."""
        rice, koji, water = 3510, 880, 4560
        shares = [{"name": s["name"], "day": s["day"], "rice_pct": 100 * (s["kakemai_g"] + s["koji_g"]) / rice,
                   "koji_pct": 100 * s["koji_g"] / koji, "water_pct": 100 * s["water_ml"] / water} for s in STAGES[:4]]
        r = {"name": "S", "rice_g": rice, "koji_pct": 100 * koji / rice, "water_pct": 100 * water / rice, "stages": shares}
        got = self.check(recipes=[r])["recipes"][0]["stages"]
        self.assertEqual([(s["kakemai_g"], s["koji_g"], s["water_ml"]) for s in got], [(s["kakemai_g"], s["koji_g"], s["water_ml"]) for s in STAGES[:4]])
        for s in shares:
            s.update({k: round(s[k]) for k in ("rice_pct", "koji_pct", "water_pct")})
        shares[3]["rice_pct"] += 0.5
        out = self.check(recipes=[r])
        self.assertTrue(out["can_be_imported"], out)
        self.assertTrue(any("scaled to 100 %" in w for w in out["warnings"]))
        shares[3]["rice_pct"] += 5
        self.assertIn("rice shares add up to", self.problems(recipes=[r]))
        self.assertIn('"water_pct" is missing', self.problems(recipes=[{k: v for k, v in r.items() if k != "water_pct"}]))

    def test_no_koji(self):
        r = {"name": "Makgeolli", "stages": [{"name": "Start", "day": 0, "kakemai_g": 1000, "water_ml": 1500},
                                             {"name": "Filtering", "day": 9, "logs": "pressing"}],
             "additions": [{"name": "Nuruk", "amount": 100, "grain": True}]}
        got = self.load(recipes=[r])["recipes"][0]
        self.assertEqual((got["rice_g"], got["koji_g"], got["water_ml"], got["additions"][0]["amount"]), (1000, 0, 1500, 100))

    def test_units_mixed_up(self):
        """kg for g, a total that does not fit, a column that is something else."""
        kg = [{**s, **{k: s[k] / 1000 for k in ("kakemai_g", "koji_g", "water_ml") if k in s}} for s in STAGES]
        out = self.check(recipes=[{**RECIPE, "stages": kg}])
        self.assertTrue(any("in kg?" in w for w in out["warnings"]))
        self.assertIn("4000 given, but the stages add up to 3510", self.problems(recipes=[{**RECIPE, "rice_g": 4000}]))
        self.assertIn("not both", self.problems(recipes=[{**RECIPE, "stages": [*STAGES[:3], {"name": "T", "day": 11, "rice_pct": 40}]}]))

    # ------------------------------------------------------------- batches
    def full(self):
        return batch(
            recipe="House junmai", rice_g=7020, note="Cold cellar", brix_offset=0.2,
            measurements={"columns": ["time", "brix", "sg", "temp_c", "note"], "rows": [
                [46044, 14.9, 1.0391, 11, None], ["2026-01-25 08:30", 14, 1.0293, "", "foam high"]]},
            notes=[{"moromi_day": 5, "text": "Melon"}],
            rice=[{"name": "Koji 1", "kind": "koji", "input_g": 500, "soaked_g": 660, "steamed_g": 700, "dekoji_g": 590, "kin_g": 0.5,
                   "rice_lot": "Y-22", "koji_log": {"columns": ["time", "core_c", "humidity"], "rows": [
                       ["2026-01-07 18:00", 31, 90], ["2026-01-09 14:00", 42, 60]]}},
                  {"name": "Kake 1", "time": "2026-01-10 09:00", "kind": "kakemai", "input_g": 460, "steamed_g": 644}],
            additions=[{"day": 0, "stage": "moto", "water_ml": 740, "koji_g": 212.4, "koji_portion": "koji 1", "kakemai_g": 644,
                        "kakemai_portion": "Kake 1", "extras": [{"name": "lactic ACID", "amount": 4.5}]},
                       {"time": "2026-01-22 10:00", "stage": "Tomezoe", "water_ml": 4560, "kakemai_g": 2520, "koji_g": 700}],
            press=[{"time": "2026-02-12", "volume_l": 8.1, "abv": 16.4, "kasu_g": 2100}],
            dilutions=[{"time": "2026-02-20", "water_ml": 500, "target_abv": 15.5}],
            steps=[{"time": "2026-02-26", "step": "Hiire", "temp_c": 65, "hold_min": 10},
                   {"time": "2026-04-08", "step": "bottling", "bottles": [{"size_ml": 720, "count": 11}]}],
            analyses=[{"time": "2026-02-13", "sample": "genshu", "smv": 2.5, "acidity": 1.6, "ph": 4.3}],
            tastings=[{"time": "2026-05-01", "taster": "K", "rating": 7.5, "scores": {"umami": 3}, "aromas": ["melon"], "note": "round"}],
            temperatures={"columns": ["day", "temp_c"], "rows": [[12, 11.2], [13, 11.6], [14, 12.1]]})

    def test_batch(self):
        out = self.load(recipes=[RECIPE], batches=[self.full()])["batches"][0]
        self.assertEqual(out["entries"], {"measurement": 2, "note": 2, "rice": 2, "addition": 2, "press": 1, "dilution": 1, "step": 2,
                                          "analysis": 1, "tasting": 1})
        self.assertEqual((out["temperatures"], out["koji_logs"], out["started"], out["finished"]),
                         (3, 1, "2026-01-10 12:00", "2026-02-12 12:00"))
        self.assertEqual(out["moromi_day_1"], "2026-01-22 10:00")               # as logged, not as planned (01-21)
        bid = out["id"]
        b, an = self.get(f"/api/batches/{bid}"), self.get(f"/api/batches/{bid}/analysis")
        self.assertEqual((b["status"], b["started"], round(b["amounts"]["rice_g"])), ("finished", at("2026-01-10 12:00"), 7020))
        self.assertEqual(b["template_id"], next(t["id"] for t in self.get("/api/templates") if t["name"] == "House junmai"))
        self.assertTrue(b["plan"]["reference"])
        self.assertEqual(b["settings"]["origin"]["app"], "spreadsheet")
        self.assertEqual(an["rows"][0]["baume"], 5.43)
        evs = self.get(f"/api/batches/{bid}/events")
        by = lambda k: [e for e in evs if e["kind"] == k]
        self.assertEqual([e["ts"] for e in by("measurement")], [at("2026-01-22 12:00"), at("2026-01-25 08:30")])
        self.assertEqual({e["note"]: e["ts"] for e in by("note")}, {"Cold cellar": b["started"], "Melon": at("2026-01-26 10:00")})
        koji = next(e for e in by("rice") if e["data"]["kind"] == "koji")
        self.assertEqual(koji["ts"], at("2026-01-07 18:00"))                      # from its temperature log
        self.assertEqual(koji["data"]["lots"], [{"lot_ref": "Y-22", "qty": 500}])
        moto = by("addition")[0]["data"]
        self.assertEqual((moto["koji_lot"], moto["extras"][0]["name"]), (koji["id"], "Lactic acid"))
        lot = next(l for l in self.get(f"/api/batches/{bid}/lots") if l["kind"] == "koji")
        self.assertEqual({k: v["net_g"] for k, v in lot["weights"].items()}, {"soaked": 660, "steamed": 700, "dekoji": 590})
        self.assertEqual(self.get(f"/api/batches/{bid}/koji")["lots"][0]["run"]["t1"], at("2026-01-09 14:00"))
        for path in ("schedule", "yield", "stock", "history", "trace", "export.json", "export.xlsx"):    # its pages work
            r = self.c.get(f"/api/batches/{bid}/{path}")
            self.assertEqual(r.status_code, 200, path)
            r.close()

    def test_problems_have_places(self):
        b = batch(measurements=[{"time": "2026-01-22", "sg": 1039}, {"brix": 12}, {"day": 3, "gravity": 1.03}, {"day": 4, "brix": "12,5"}],
                  steps=[{"day": 31, "step": "drink"}], additions=[{"day": 1, "stage": "Yodan", "water_ml": 5},
                                                                   {"day": 1, "stage": "Moto", "koji_g": 5, "koji_portion": "K9"}],
                  tastings=[{"day": 60, "aromas": ["melon", "blimey"], "scores": {"umami": 9}}])
        text = self.problems(recipes=[RECIPE], batches=[b])
        for part in ("measurements[0]: the SG is out of range", "measurements[1]: give one of time, day or moromi_day",
                     'measurements[2]: unknown field "gravity"', "measurements[3].brix: a number is expected",
                     "steps[0].step: 'drink' is not one of", 'additions[0].stage: no stage "Yodan"',
                     'additions[1]: no koji portion "K9"', "aromas: unknown: blimey", "umami: 9 is not a score"):
            self.assertIn("batches[0]." + part if "[" in part[:14] else part, text)
        for b, part in ((batch(finished=None), "running or finished?"), (batch(started=None), '"started" is missing'),
                        (batch(started="10.01.2026"), "YYYY-MM-DD"), (batch(finished="2025-01-01"), "finished before it was started"),
                        (batch(started="2190-01-01", finished=None, status="running"), "a local date"),
                        (batch(recipe="Nobody's"), 'no recipe "Nobody\'s". Recipes: House junmai'),
                        ({"name": "P", "recipe": "House junmai", "notes": [{"time": "2026-01-01", "text": "x"}]}, "planned, but with entries")):
            self.assertIn(part, self.problems(recipes=[RECIPE], batches=[b]))
        self.assertIn("given twice", self.problems(recipes=[RECIPE], batches=[batch(), batch(name="BATCH 7")]))
        self.assertEqual(self.get("/api/batches"), [])                              # nothing was written
        out, err = self.tool("import_data", batches=[batch(started=None)])
        self.assertTrue(err)
        self.assertIn("nothing imported", out)

    def test_warnings(self):
        b = batch(finished=None, status="finished", measurements=[{"day": 12, "brix": 14, "sg": 1.03, "temp_c": 52},
                                                                  {"day": 20, "acidity": 15, "brix": 10}, {"time": "2025-12-01", "brix": 1}])
        out = self.check(recipes=[RECIPE], batches=[b])
        text = "\n".join(out["warnings"])
        for part in ("is it °F?", "acidity 15 is very high", "before the start", "the last entry counts as the end"):
            self.assertIn(part, text)
        self.assertEqual(out["batches"][0]["finished"], "2026-01-30 12:00")
        out = self.check(recipes=[RECIPE], batches=[self.full()])
        self.assertIn("given for Moto, Tomezoe, but not for Hatsuzoe, Nakazoe", "\n".join(out["warnings"]))
        # measurements alone are fine, too
        out = self.load(batches=[{k: v for k, v in b.items() if k != "recipe"}])
        self.assertTrue(any("no recipe" in w for w in out["warnings"]))
        self.assertEqual(self.c.get(f"/api/batches/{out['batches'][0]['id']}/analysis").status_code, 200)

    def test_recipe_from_the_dashboard(self):
        out = self.load(batches=[{"name": "Next", "recipe": "sokujo STANDARD", "note": "with new rice"},
                                 {"name": "Old", "started": "2026-01-01", "finished": "2026-02-01",
                                  "recipe": {"stages": [{"name": "One", "day": 0, "kakemai_g": 900, "koji_g": 100, "water_ml": 1300}]}}])
        nxt, old = (self.get(f"/api/batches/{b['id']}") for b in out["batches"])
        self.assertEqual((nxt["status"], nxt["template_id"], nxt["plan"]["notes"]), ("planned", 1, "with new rice"))
        self.assertEqual(len(nxt["plan"]["tasks"]), len(self.get("/api/templates/1")["plan"]["tasks"]))
        self.assertEqual((old["amounts"]["rice_g"], old["template_id"]), (1000, None))
        self.assertEqual(len(self.get("/api/templates")), 1)                        # a batch's own recipe is no template

    # ------------------------------------------------------------- inventory, sakes
    def test_inventory(self):
        data = {"partners": [{"name": "Rice shop", "city": "Ghent", "roles": ["buyer"]}],
                "items": [{"category": "Rice", "name": "Yamada 60", "supplier": "rice shop", "manufacturer": "Mill",
                           "fields": {"Polish ratio": 60, "variety": "Yamada Nishiki"}, "lots": [
                               {"code": "Y-22", "received": "2025-11-01", "qty": 10, "left": 3.5, "price_total": 60, "fields": {"year": 2025},
                                "best_before": "2027-01-01"}, {"received": "2025-12-01", "qty": 5, "price": 7}]},
                          {"category": "water", "name": "Spring", "unit": "L", "fields": {"Ca": 40, "kind": "Tap water"}},
                          {"category": "cellar", "name": "Blue label", "lots": [{"received": "2026-01-05", "qty": 2, "price": 30}]}],
                "sakes": [{"name": "Blue label", "grade": "Junmai Ginjō", "polish": 55, "traits": ["nama"],
                           "tastings": [{"time": "2026-01-06", "note": "pear", "rating": 8}]}]}
        out = self.load(**data)
        self.assertEqual(out["items"][0]["stock"], 8.5)
        inv = {i["name"]: i for i in self.get("/api/inventory")["items"]}
        rice = inv["Yamada 60"]
        self.assertEqual((rice["state"]["stock"], rice["unit"], rice["data"]), (8.5, "kg", {"polish_pct": 60, "variety": "Yamada Nishiki"}))
        self.assertEqual([(l["code"], l["stock"], l["price"]) for l in rice["lots"]], [("Y-22", 3.5, 6), ("", 5, 7)])
        self.assertEqual(inv["Spring"]["data"], {"Ca": 40, "kind": "tap"})
        partners = {p["name"]: p for p in self.get("/api/partners")}
        self.assertEqual((partners["Rice shop"]["roles"], partners["Mill"]["roles"]), (["supplier", "buyer"], ["manufacturer"]))
        sakes = [s for s in self.get("/api/sensory")["rows"] if s["kind"] == "sake"]
        self.assertEqual([(s["name"], s["data"]["grade"], s["cellar"], s["n"]) for s in sakes], [("Blue label", "junmai_ginjo", 2, 1)])
        # once more: nothing twice; a new lot goes to the item that is there
        again, _ = self.tool("import_data", **data)
        self.assertFalse(again["imported"])
        data["items"][0]["lots"].append({"code": "Y-23", "received": "2026-02-01", "qty": 4})
        self.assertEqual(self.load(items=data["items"])["items"], [{"category": "rice", "name": "Yamada 60", "lots": 1, "unit": "kg", "stock": 4}])
        self.assertEqual(len(self.get("/api/inventory")["items"]), len(inv))
        for item, part in (({"category": "Malt", "name": "x"}, 'no category "Malt"'),
                           ({"category": "rice", "name": "x", "fields": {"polish": 1}}, 'no item field "polish"'),
                           ({"category": "micro", "name": "x", "fields": {"kind": "beast"}}, "is not one of: koji_kin"),
                           ({"category": "rice", "name": "x", "lots": [{"received": "2026-01-01", "qty": 5, "left": 6}]}, "only 5 received"),
                           ({"category": "rice", "name": "Yamada 60", "unit": "g", "lots": [{"received": "2026-03-01", "qty": 5}]}, "kept in kg")):
            self.assertIn(part, self.problems(items=[item]))

    # ------------------------------------------------------------- again, and back
    def test_repeat_and_undo(self):
        out = self.load(recipes=[RECIPE], batches=[self.full()], items=[{"category": "rice", "name": "R", "supplier": "Shop",
                                                                          "lots": [{"received": "2026-01-01", "qty": 5}]}])
        again, _ = self.tool("import_data", recipes=[RECIPE], batches=[batch(), batch(name="Batch 8")])
        self.assertEqual([(s["kind"], s["name"]) for s in again["skipped"]], [("recipe", "House junmai"), ("batch", "Batch 7")])
        eight = self.get(f"/api/batches/{again['batches'][0]['id']}")
        self.assertEqual(eight["template_id"], out["recipes"][0]["id"])              # the recipe that was there
        listed, _ = self.tool("undo_import")
        self.assertEqual([i["import_id"] for i in listed["imports"]], [again["import_id"], out["import_id"]])
        # changed since: it stays; the rest goes
        time.sleep(0.01)
        r = self.c.post(f"/api/batches/{eight['id']}/events", json={"kind": "note", "note": "mine"})
        self.assertEqual(r.status_code, 200)
        back, _ = self.tool("undo_import", import_id=again["import_id"])
        self.assertEqual(back, {"kept": ['batch "Batch 8": changed since']})
        back, _ = self.tool("undo_import", import_id=out["import_id"])
        self.assertEqual({k: v for k, v in back["taken_back"].items() if k != "inv_moves"},
                         {"batches": 1, "templates": 1, "inv_items": 1, "inv_lots": 1, "partners": 1})
        self.assertIn("reference course", back["kept"][0])                           # batch 8 is compared with it
        self.assertEqual([b["name"] for b in self.get("/api/batches")], ["Batch 8"])
        self.assertEqual(self.get("/api/partners"), [])
        _, err = self.tool("undo_import", import_id=out["import_id"])
        self.assertTrue(err)
        self.load(batches=[batch(recipe="Sokujo standard")])                         # the name is free again

    def test_values(self):
        from sake import sheet
        noon = at("2026-11-23 12:00")
        for v in ("2026-11-23", "2026-11-23 12:00", "2026-11-23T12:00:00", 46349, 46349.5):
            self.assertEqual(sheet.parse_time(v), noon, v)
        self.assertEqual(sheet.parse_time(46349.375), at("2026-11-23 09:00"))
        for v in ("23.11.2026", "2026-13-01", 5, 1.7e9, True, "", None, [], "yesterday"):
            self.assertIsNone(sheet.parse_time(v), v)
        self.assertEqual([k for k, s in sheet.FIELDS.items() if not re.fullmatch(r"[a-z_]+", k)], [])


if __name__ == "__main__":
    unittest.main()
