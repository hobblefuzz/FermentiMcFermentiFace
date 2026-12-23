"""Recipe plans (sake/plan.py), batch analysis (sake/batch.py) and the
templates/batches API (brewing.py).

Run from dashboard/:  python3 -m unittest discover -s tests -v
The API tests need Flask and are skipped without it.
"""

import json
import os
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sake import batch as B, costs as C, inventory as I, plan as P, pressing as PR, schedule as S, water as W  # noqa: E402
from test_sake import B261107, DAY, EXPECTED, START, ts  # noqa: E402

try:
    import flask
except ImportError:          # pragma: no cover
    flask = None


class Plans(unittest.TestCase):
    def test_default_plan_is_the_spreadsheet(self):
        a = P.compute(P.normalize(None))
        self.assertAlmostEqual(a["rice_g"], 3500)
        self.assertAlmostEqual(a["koji_g"], 875)
        self.assertAlmostEqual(a["water_ml"], 4550)
        self.assertAlmostEqual(a["stages"][0]["water_ml"], 364)
        self.assertAlmostEqual(a["stages"][3]["kakemai_g"], 1260)
        self.assertEqual([round(x["amount"], 5) for x in a["additions"]], [2.2022, 0.34125, 2.5025, 4.2])
        self.assertEqual(a["additions"][3]["name"], "Dry yeast")             # pitch factor 4 × Kyokai standard
        self.assertEqual(a["target_baume"], -0.5)
        self.assertEqual(a["problems"], [])

    def test_rice_amount_mode(self):
        p = P.normalize({"size": {"mode": "rice", "rice_g": 2000}})
        self.assertAlmostEqual(P.compute(p)["water_ml"], 2600)

    def test_normalize_repairs_input(self):
        p = P.normalize({
            "koji_pct": "30", "stages": [{"name": "A", "rice_pct": "100", "koji_pct": 100, "water_pct": 100},
                                         {"name": "A"}, {"name": ""}],
            "tome_stage": "gone",
            "additions": [{"name": "x", "dose": "1.5", "basis": "nonsense", "stage": "nowhere"},
                          {"name": "y", "basis": "rice_stage", "stage": "nowhere", "id": "z"},
                          {"name": "z", "basis": "cells_rice", "cells_per_unit": "abc", "id": "z"}],
            "targets": {"smv": "abc"},
        })
        self.assertEqual(p["koji_pct"], 30.0)
        self.assertEqual([s["name"] for s in p["stages"]], ["A", "A (2)", "Stage 3"])
        self.assertEqual(p["tome_stage"], "Stage 3")
        self.assertEqual(p["additions"][0]["basis"], "water_total")
        self.assertEqual([(a["id"], a["stage"]) for a in p["additions"]], [("a1", None), ("z", "A"), ("a2", None)])
        self.assertEqual(p["additions"][2]["cells_per_unit"], 0.0)
        self.assertIn("z: cells per g missing", P.compute(p)["problems"])
        self.assertNotIn("yeast", p)
        self.assertEqual(p["targets"]["smv"], P.DEFAULT_PLAN["targets"]["smv"])
        self.assertNotIn("schedule", p)
        self.assertNotIn("press_day", p["targets"])
        old = P.normalize({"targets": {"press_day": 35}})            # stored before 2026-12: a target
        self.assertEqual((P.press_day(old), P.end_name(old), P.press_mday(old)), (35, "Pressing", 25))
        am = P.compute(P.normalize(None))
        self.assertEqual((am["press_day"], am["press_mday"], am["end_name"], am["warnings"]), (33, 23, "Pressing", []))
        bare = P.compute(P.normalize({"tasks": []}))               # no pressing task: a question, no problem
        self.assertEqual((bare["press_day"], len(bare["warnings"]), bare["problems"]), (None, 2, []))
        self.assertTrue(bare["warnings"][1].startswith("not in the schedule: Lactic acid 88 %, Epsom salt"))

    def test_problems(self):
        p = P.normalize(None)
        p["stages"][0]["rice_pct"] = 1
        a = P.compute(p)
        self.assertTrue(any("rice shares" in x for x in a["problems"]))
        self.assertTrue(P.compute({"stages": []})["problems"])


def batch_261107(**settings):
    plan = P.normalize(None)
    return {"plan": plan, "amounts": P.compute(plan), "started": START, "finished": None,
            "settings": settings}


def events_261107():
    return [{"id": i + 1, "ts": ts(*d), "kind": "measurement", "note": "", "excluded": False,
             "data": {"brix": b, "flask_empty_g": 16.845, "flask_water_g": 27.15, "flask_sample_g": e}}
            for i, (d, b, e) in enumerate(B261107)]


class BatchAnalysis(unittest.TestCase):
    def test_stored_batch_gives_the_spreadsheet_results(self):
        a = B.analyze(batch_261107(), events_261107())
        self.assertEqual(a["settings"]["tomezoe_ts"], START + 11 * DAY)
        for r, e in zip(a["rows"], EXPECTED):
            self.assertAlmostEqual(r["baume"], e[2], places=9)
            self.assertAlmostEqual(r["abv"], e[4], places=9)
            self.assertAlmostEqual(r["dissolution"], e[9], places=9)
        self.assertEqual([r["id"] for r in a["rows"]], [1, 2, 3, 4, 5, 6])
        fc = a["forecast"]
        self.assertAlmostEqual(fc["linear"]["end_day"]["value"], 22.91745383371628, places=9)
        self.assertAlmostEqual(fc["deviation_vs_plan"], -10.08254616628372, places=9)
        self.assertEqual(fc["press"]["plan_day"], 33)
        self.assertEqual(fc["press"]["source"], "forecast")
        self.assertAlmostEqual(fc["press"]["day"], fc["decay"]["end_day"]["value"])
        self.assertEqual(fc["target_be"], -0.5)
        self.assertIsNotNone(fc["decay"])
        self.assertEqual(len(fc["curves"]["linear"]), 2)
        self.assertGreater(len(fc["curves"]["decay"]), 10)
        json.dumps(a, allow_nan=False)                   # valid JSON for the browser

    def test_calibration_offsets(self):
        a = B.analyze(batch_261107(abv_offset=0.4), events_261107())
        self.assertAlmostEqual(a["rows"][0]["abv"], 8.4, places=9)

    def test_temperatures(self):
        ev = events_261107()
        a = B.analyze(batch_261107(), ev)
        self.assertIsNone(a["temp_source"])
        ev[1]["data"]["temp_c"] = 12
        ev[2]["data"]["temp_c"] = 14
        a = B.analyze(batch_261107(), ev)
        self.assertEqual(a["temp_source"], "manual")
        self.assertEqual(a["rows"][2]["temp_mean"], 14)
        tracker = [(ts(2026, 11, 26), 13.0), (ts(2026, 11, 26, 12), 15.0)]
        a = B.analyze(batch_261107(), ev, temps=tracker)
        self.assertEqual(a["temp_source"], "tracker")
        self.assertEqual((a["rows"][2]["temp_min"], a["rows"][2]["temp_max"]), (13.0, 15.0))

    def test_preview_of_a_new_and_an_edited_measurement(self):
        ev = events_261107()
        last = ev.pop()
        draft = {"ts": last["ts"], "data": last["data"]}
        r = B.preview(batch_261107(), ev, draft)
        self.assertAlmostEqual(r["baume"], EXPECTED[5][2], places=9)
        self.assertAlmostEqual(r["delta_be"], EXPECTED[5][6], places=9)
        edited = {**ev[0], "data": {**ev[0]["data"], "brix": 15.9}}
        r = B.preview(batch_261107(), ev, edited)
        self.assertEqual(r["id"], 1)
        self.assertNotAlmostEqual(r["abv"], EXPECTED[0][4])

    def test_clean_data(self):
        d = B.clean_data("measurement", {"brix": "14,9", "sg": "1.04", "temp_c": "", "x": 1,
                                         "flask": " Pyk 1 ", "acidity": float("nan")})
        self.assertEqual(d, {"sg": 1.04, "flask": "Pyk 1"})
        self.assertEqual(B.clean_settings({"brix_offset": 99, "prices": {"rice_kg": 1}}, {"tracker": "moromi", "prices": {}}),
                         {"tracker": "moromi", "brix_offset": 5.0, "abv_offset": 0.0, "moves": {}, "experiment": None})   # no own price list
        s = B.clean_settings({"fast_above": "0.9", "molality_warn": "", "stall_below": -1})
        self.assertEqual((s["fast_above"], s["stall_below"]), (0.9, 0.0))
        self.assertNotIn("molality_warn", s)                       # not given: the plan's limit applies

    def test_warning_limits_from_the_batch_settings(self):
        a = B.analyze(batch_261107(), events_261107())
        self.assertEqual(a["limits"], B.WARN_DEFAULTS)
        self.assertEqual([r["rate"] for r in a["rows"]][2], "fast")            # 0.90 > 0.7
        a = B.analyze(batch_261107(fast_above=1.0, molality_warn=3.5), events_261107())
        self.assertIsNone(a["rows"][2]["rate"])
        self.assertTrue(any("Molality 3.87" in w and "close" in w for w in a["warnings"]))
        self.assertEqual(len(a["warning_codes"]), len(a["warnings"]))     # a code per warning (notify.py)
        self.assertIn("molality_warn", a["warning_codes"])
        a = B.analyze(batch_261107(molality_limit=3.8), events_261107())
        self.assertTrue(any("at the yeast's limit" in w for w in a["warnings"]))
        self.assertIn("molality_limit", a["warning_codes"])


def koji_lot(id_=101):
    return {"id": id_, "ts": START - 2 * DAY, "kind": "rice", "note": "", "excluded": False,
            "data": {"kind": "koji", "name": "Koji 1", "input_g": 500, "weights": {
                "soaked": {"gross_g": 724, "tares": [{"name": "Cloth", "g": 58}]},
                "steamed": {"gross_g": 2321, "tares": [{"name": "Steamer", "g": 1628}]},
                "dekoji": {"gross_g": 2195, "tares": [{"name": "Steamer", "g": 1628}]}}}}


def plan_additions(amounts, lot_id=None):
    """The plan logged exactly: one addition per stage on its planned day."""
    out = []
    for i, st in enumerate(amounts["stages"]):
        d = {"stage": st["name"], "water_ml": st["water_ml"], "kakemai_g": st["kakemai_g"],
             "koji_g": st["koji_g"], "extras": []}
        if st["name"] == "Moto":
            d["extras"] = [{"name": x["name"], "amount": x["amount"], "unit": "g"} for x in amounts["additions"]]
        if lot_id and st["name"] == "Tomezoe":
            d["koji_lot"], d["koji_g"] = lot_id, st["koji_g"] * 567 / 500   # weighed as koji
        out.append({"id": 200 + i, "ts": START + st["day"] * DAY, "kind": "addition",
                    "note": "", "excluded": False, "data": B.clean_data("addition", d)})
    return out


class RiceAndAdditions(unittest.TestCase):
    def test_lot_report_matches_the_rice_sheet(self):
        x = B.lot(koji_lot(), B.rice_targets(P.normalize(None)))
        self.assertEqual(x["report"]["soaked"], {"weight_g": 666, "gain_pct": 33.2, "diff_pct": 3.2})
        self.assertEqual(x["report"]["dekoji"]["diff_pct"], -6.6)
        self.assertEqual(x["latest_stage"], "dekoji")
        self.assertAlmostEqual(x["dry_per_g"] * 567, 500)

    def test_logging_the_plan_reproduces_the_spreadsheet(self):
        b = batch_261107()
        ev = events_261107() + [koji_lot()] + plan_additions(b["amounts"], lot_id=101)
        a = B.analyze(b, ev)
        self.assertFalse(a["settings"]["tomezoe_planned"])
        for r, e in zip(a["rows"], EXPECTED):
            self.assertAlmostEqual(r["dissolution"], e[9], places=9)
            self.assertFalse(r["diluted"])
        pva = a["plan_vs_actual"]
        self.assertTrue(pva["done"])
        tome = pva["stages"][3]
        self.assertAlmostEqual(tome["actual"]["koji_g"], 350)      # koji weighed, counted as dry rice
        self.assertAlmostEqual(tome["diff"]["water_ml"], 0)
        self.assertAlmostEqual(a["lots"][0]["used_g"], 350 * 567 / 500)
        epsom = [m for m in a["minerals"] if m["name"].startswith("Epsom")][0]
        self.assertAlmostEqual(epsom["actual_per_l"], 0.075)
        y = a["yield"]
        self.assertAlmostEqual(y["base_l"], 9.275)                 # spreadsheet Kostenkalkulation B22 / 50 %
        self.assertAlmostEqual(y["expected"]["volume_l"], 4.6375)
        self.assertEqual(y["basis"], "logged")
        self.assertIsNone(y["pressed"])
        self.assertEqual(a["costs"]["volume_basis"], "expected")

    def test_actual_tomezoe_and_dilution(self):
        b = batch_261107()
        adds = plan_additions(b["amounts"])
        adds[3]["ts"] += 0.5 * DAY                                   # Tomezoe half a day late
        yodan = {"id": 300, "ts": ts(2026, 11, 30), "kind": "addition", "note": "", "excluded": False,
                 "data": {"stage": "Yodan", "water_ml": 500, "extras": []}}
        a = B.analyze(b, events_261107() + adds + [yodan])
        self.assertEqual(a["settings"]["tomezoe_ts"], START + 11.5 * DAY)
        self.assertEqual(a["forecast"]["press"]["plan_day"], 33.5)            # moves with Tomezoe
        self.assertEqual(a["moromi"]["tome"], {"name": "Tomezoe", "ts": START + 11.5 * DAY, "planned": False})
        self.assertEqual(a["moromi"]["hatsu"]["ts"], START + 8 * DAY)
        self.assertAlmostEqual(a["rows"][0]["moromi_day"], 2.5)
        self.assertEqual([r["diluted"] for r in a["rows"]], [False, False, False, False, True, False])
        self.assertGreater(a["rows"][4]["dissolution"], EXPECTED[4][9])   # more water counted
        self.assertEqual(a["plan_vs_actual"]["other"][0]["water_ml"], 500)
        self.assertAlmostEqual(a["plan_vs_actual"]["actual"]["water_ml"], 5050)

    def test_water_to_bottling_abv(self):
        self.assertAlmostEqual(PR.water_to(4.6375, 18, 16), 0.5796875)     # spreadsheet C23
        self.assertEqual(PR.water_to(4.6375, 15, 16), 0.0)
        self.assertIsNone(PR.water_to(4.6375, None, 16))

    def test_event_checks(self):
        self.assertEqual(B.check_event("rice", B.clean_data("rice", {"name": "x"}), ""), "enter the dry input weight")
        self.assertIsNotNone(B.check_event("addition", B.clean_data("addition", {"stage": "Moto"}), ""))
        d = B.clean_data("rice", {"kind": "kakemai", "name": "Tome", "input_g": 1260,
                                  "weights": {"dried": {"gross_g": 1}, "soaked": {"gross_g": "2245"}}})
        self.assertEqual(list(d["weights"]), ["soaked"])             # kakemai is not dried
        d = B.clean_data("rice", {"name": "Koji 2", "input_g": 500, "soak_h": "5.5", "steam_min": "", "weights": {}})
        self.assertEqual((d["soak_h"], "steam_min" in d), (5.5, False))
        self.assertEqual(B.lot({"ts": 0, "data": d})["soak_h"], 5.5)


@unittest.skipIf(flask is None, "Flask not installed")
class Api(unittest.TestCase):
    def setUp(self):
        import brewing
        self.tmp = tempfile.TemporaryDirectory()
        brewing.init(self.tmp.name)
        app = flask.Flask(__name__)
        app.register_blueprint(brewing.bp)
        self.c = app.test_client()

    def tearDown(self):
        self.tmp.cleanup()

    def test_planned_batch_stages_and_ticks(self):
        """A removed stage: its tasks go to the start at the same day; no ticks before the start."""
        tid = self.c.get("/api/templates").get_json()[0]["id"]
        b = self.c.post("/api/batches", json={"name": "s", "template_id": tid}).get_json()
        plan = b["plan"]
        hiire = next(t for t in plan["tasks"] if t["action"] == "step:hiire")
        plan["stages"] = [s for s in plan["stages"] if s["name"] != "Pasteurisation"]
        b = self.c.put(f"/api/batches/{b['id']}", json={"plan": plan}).get_json()
        t = next(x for x in b["plan"]["tasks"] if x["id"] == hiire["id"])
        self.assertEqual((t["anchor"], t["offset"], t["action"]), ("start", 47.0, ""))
        r = self.c.post(f"/api/batches/{b['id']}/events", json={"kind": "task", "data": {"task": t["id"]}, "ts": START})
        self.assertEqual(r.status_code, 409)
        self.assertEqual(self.c.post(f"/api/batches/{b['id']}/start", json={"ts": START}).status_code, 200)
        r = self.c.post(f"/api/batches/{b['id']}/events", json={"kind": "task", "data": {"task": t["id"]}, "ts": START})
        self.assertEqual(r.status_code, 200)

    def test_seeded_template_and_batch_lifecycle(self):
        tpls = self.c.get("/api/templates").get_json()
        self.assertEqual(len(tpls), 1)
        tid = tpls[0]["id"]

        b = self.c.post("/api/batches", json={"name": "261107", "template_id": tid}).get_json()
        self.assertEqual((b["status"], b["name"]), ("planned", "261107"))
        bid = b["id"]

        plan = b["plan"]
        plan["size"]["vessel_l"] = 21
        b = self.c.put(f"/api/batches/{bid}", json={"plan": plan}).get_json()
        self.assertAlmostEqual(b["amounts"]["rice_g"], 7000)

        r = self.c.post(f"/api/batches/{bid}/start", json={"ts": 1_000_000})
        b = r.get_json()
        self.assertEqual((b["status"], b["started"]), ("running", 1_000_000))
        self.assertAlmostEqual(b["amounts"]["rice_g"], 7000)        # frozen

        r = self.c.put(f"/api/batches/{bid}", json={"plan": P.normalize(None)})
        self.assertEqual(r.status_code, 409)                        # frozen plan
        r = self.c.put(f"/api/batches/{bid}", json={"name": "261107 Sokujo"})
        self.assertEqual(r.get_json()["name"], "261107 Sokujo")    # name stays editable

        self.assertEqual(self.c.post(f"/api/batches/{bid}/start", json={}).status_code, 409)
        self.assertEqual(self.c.post(f"/api/batches/{bid}/finish", json={}).get_json()["status"], "finished")
        self.assertEqual(self.c.post(f"/api/batches/{bid}/reopen", json={}).get_json()["status"], "running")

        t = self.c.post(f"/api/batches/{bid}/template", json={"name": "Double size"}).get_json()
        self.assertAlmostEqual(t["amounts"]["rice_g"], 7000)
        r = self.c.post(f"/api/batches/{bid}/template", json={"name": "Double size"})
        self.assertEqual(r.status_code, 409)                        # names are unique

        self.assertTrue(self.c.delete(f"/api/batches/{bid}").get_json()["ok"])
        self.assertEqual(self.c.get(f"/api/batches/{bid}").status_code, 404)

    def test_start_refuses_a_broken_plan(self):
        b = self.c.post("/api/batches", json={"plan": {"stages": []}}).get_json()
        r = self.c.post(f"/api/batches/{b['id']}/start", json={})
        self.assertEqual(r.status_code, 400)
        self.assertIn("no stages", r.get_json()["error"])

    def test_deleted_seed_template_stays_deleted(self):
        import brewing
        tid = self.c.get("/api/templates").get_json()[0]["id"]
        self.c.delete(f"/api/templates/{tid}")
        brewing.init(self.tmp.name)                                 # server restart
        self.assertEqual(self.c.get("/api/templates").get_json(), [])

    def test_measurements_and_analysis(self):
        import brewing
        brewing.init(self.tmp.name, temps=lambda dev, t0, t1: [(t0 + 3600, 14.5)],
                     devices=lambda: ["moromi", "koji"])
        b = self.c.post("/api/batches", json={"name": "261107"}).get_json()
        bid = b["id"]
        self.assertEqual(b["settings"]["tracker"], "moromi")
        ev = events_261107()[0]
        body = {k: ev[k] for k in ("ts", "kind", "data")}
        self.assertEqual(self.c.post(f"/api/batches/{bid}/events", json=body).status_code, 409)
        self.c.post(f"/api/batches/{bid}/start", json={"ts": START})

        r = self.c.post(f"/api/batches/{bid}/events", json={"kind": "measurement", "data": {}})
        self.assertEqual(r.status_code, 400)
        ids = [self.c.post(f"/api/batches/{bid}/events",
                           json={k: e[k] for k in ("ts", "kind", "data")}).get_json()["id"]
               for e in events_261107()]
        self.c.post(f"/api/batches/{bid}/events", json={"kind": "note", "note": "stirred", "ts": START})

        a = self.c.get(f"/api/batches/{bid}/analysis").get_json()
        self.assertEqual(len(a["rows"]), 6)
        self.assertEqual(a["notes"][0]["note"], "stirred")
        self.assertEqual(a["temp_source"], "tracker")
        self.assertAlmostEqual(a["forecast"]["linear"]["end_day"]["value"], 22.91745383371628, places=9)

        r = self.c.put(f"/api/batches/{bid}/events/{ids[0]}", json={"excluded": True}).get_json()
        self.assertTrue(r["excluded"])
        self.assertEqual(r["data"]["brix"], 14.9)                  # untouched fields stay
        p = self.c.post(f"/api/batches/{bid}/preview", json={"ts": ts(2026, 12, 5),
                        "data": {"sg": 0.9995, "brix": 11}}).get_json()
        self.assertEqual(p["baume"], -0.07)
        self.c.delete(f"/api/batches/{bid}/events/{ids[1]}")
        self.assertEqual(len(self.c.get(f"/api/batches/{bid}/events").get_json()), 6)

        b = self.c.put(f"/api/batches/{bid}", json={"settings": {"tracker": "", "abv_offset": 0.4}}).get_json()
        self.assertEqual(b["settings"], {"tracker": "", "brix_offset": 0.0, "abv_offset": 0.4, "moves": {}, "experiment": None})
        a = self.c.get(f"/api/batches/{bid}/analysis").get_json()
        self.assertIsNone(a["temp_source"])
        self.assertAlmostEqual(a["rows"][-1]["abv"], EXPECTED[5][4] + 0.4, places=9)

    def test_rice_lots_before_the_start(self):
        bid = self.c.post("/api/batches", json={}).get_json()["id"]
        lot = koji_lot()
        r = self.c.post(f"/api/batches/{bid}/events", json={k: lot[k] for k in ("ts", "kind", "data")})
        self.assertEqual(r.status_code, 200)
        lots = self.c.get(f"/api/batches/{bid}/lots").get_json()
        self.assertEqual(lots[0]["report"]["steamed"]["gain_pct"], 38.6)
        r = self.c.post(f"/api/batches/{bid}/events", json={"kind": "addition", "data": {"water_ml": 1}})
        self.assertEqual(r.status_code, 409)
        p = self.c.post("/api/sake/rice", json={"data": lot["data"]}).get_json()
        self.assertEqual(p["weights"]["soaked"]["net_g"], 666)
        b = self.c.put(f"/api/batches/{bid}/rice", json={"rice": {"steamed": 45, "soak_h": "x"}}).get_json()
        self.assertEqual((b["plan"]["rice"]["steamed"], b["plan"]["rice"]["soak_h"]), (45.0, 5.0))
        lots = self.c.get(f"/api/batches/{bid}/lots").get_json()
        self.assertEqual(lots[0]["report"]["steamed"]["diff_pct"], -6.4)        # 38.6 vs 45
        self.c.post(f"/api/batches/{bid}/start", json={})
        b = self.c.put(f"/api/batches/{bid}/rice", json={"rice": {"steamed": 40}}).get_json()
        self.assertEqual(b["plan"]["rice"]["steamed"], 40.0)                   # also when started

    def test_instruments(self):
        i = self.c.get("/api/brewing/instruments").get_json()
        self.assertEqual({k: v for k, v in i.items() if k not in ("way_labels", "updated")},
                         {"brix_offset": 0.0, "abv_offset": 0.0, "flasks": [], "tares": [],
                          "titration": {"sample_ml": 10.0, "naoh_n": 0.1},
                          "ways": {"density_by": "flask", "abv_by": "brix_sg", "abv_method": "ebulliometer"}})
        i = self.c.put("/api/brewing/instruments", json={
            "abv_offset": "0.4", "flasks": [{"name": "Pyk 10 ml", "empty_g": 16.845, "water_g": "27.15"},
                                            {"name": ""}, {"name": "Pyk 10 ml"}],
            "tares": [{"name": "Cloth", "g": "58"}]}).get_json()
        self.assertEqual(i["tares"], [{"name": "Cloth", "g": 58.0}])
        self.assertEqual(i["flasks"], [{"name": "Pyk 10 ml", "empty_g": 16.845, "water_g": 27.15}])
        b = self.c.post("/api/batches", json={}).get_json()
        self.assertEqual(b["settings"]["abv_offset"], 0.4)           # default for new batches

    def test_schema_1_database_is_migrated(self):
        import brewing
        path = os.path.join(self.tmp.name, "brewing.db")
        os.remove(path)
        c = sqlite3.connect(path)
        c.executescript("""CREATE TABLE batches (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
            template_id INTEGER, status TEXT NOT NULL DEFAULT 'planned', plan TEXT NOT NULL, frozen TEXT,
            created REAL NOT NULL, updated REAL NOT NULL, started REAL, finished REAL);
            INSERT INTO batches (name, plan, created, updated) VALUES ('old', '{}', 1, 1);""")
        c.commit(); c.close()
        brewing.init(self.tmp.name)
        b = self.c.get("/api/batches/1").get_json()
        self.assertEqual(b["settings"]["tracker"], "")

    def test_calc(self):
        r = self.c.post("/api/sake/calc", json={"plan": {"size": {"mode": "rice", "rice_g": 1000}}})
        self.assertAlmostEqual(r.get_json()["amounts"]["water_ml"], 1300)


@unittest.skipIf(flask is None, "Flask not installed")
class SchemaAndAudit(unittest.TestCase):
    """Schema 4 (brewing.py): numbered migrations with backup, uids, soft
    delete, append-only audit log, read-only mode for newer databases."""

    def setUp(self):
        import brewing
        self.brewing = brewing
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "brewing.db")
        app = flask.Flask(__name__)
        app.register_blueprint(brewing.bp)
        self.c = app.test_client()

    def tearDown(self):
        self.brewing.MIGRATIONS[4] = self.brewing._m4
        self.tmp.cleanup()

    def db(self):
        c = sqlite3.connect(self.path)
        c.row_factory = sqlite3.Row
        return c

    def schema3(self):
        """A schema-3 database as the dashboard wrote it before schema 4."""
        c = sqlite3.connect(self.path)
        c.executescript(self.brewing.SCHEMA)
        c.executescript("""
            INSERT INTO meta VALUES ('schema', '3'), ('seeded', '1'), ('prices', '{"rice_kg": 5}');
            INSERT INTO templates (name, plan, created, updated) VALUES ('A', '{}', 1, 1), ('B', '{}', 1, 1),
                                                                        ('C', '{}', 1, 1);
            DELETE FROM templates WHERE id = 3;
            INSERT INTO batches (name, plan, settings, created, updated) VALUES ('b1', '{}', '{}', 2, 2);
            INSERT INTO batch_events (batch_id, ts, kind, data, created) VALUES (1, 10, 'note', '{}', 11),
                                                                                (1, 12, 'note', '{}', 13);
            INSERT INTO reference_curves (name, data, created, updated) VALUES ('R', '{}', 3, 3);""")
        c.commit()
        c.close()

    def test_schema_3_is_migrated_with_backup(self):
        self.schema3()
        self.brewing.init(self.tmp.name)
        baks = [f for f in os.listdir(self.tmp.name) if f.startswith("brewing.db.schema3-")]
        self.assertEqual(len(baks), 1)
        b = sqlite3.connect(os.path.join(self.tmp.name, baks[0]))
        self.assertEqual(b.execute("SELECT value FROM meta WHERE key='schema'").fetchone()[0], "3")
        b.close()
        c = self.db()
        self.assertEqual(c.execute("SELECT value FROM meta WHERE key='schema'").fetchone()[0],
                         str(self.brewing.SCHEMA_VERSION))
        uids = []
        for t in ("templates", "batches", "batch_events", "reference_curves"):
            uids += [r[0] for r in c.execute(f"SELECT uid FROM {t}")]
        self.assertEqual(len(uids), 6)                      # 2 templates, batch, 2 events, reference
        self.assertEqual(len(set(uids)), 6)
        self.assertTrue(all(len(u) == 36 for u in uids))
        self.assertEqual([tuple(r) for r in c.execute("SELECT created, updated FROM batch_events")],
                         [(11, 11), (13, 13)])
        # each migration step is one audit entry, the version change; no entries for the backfills
        log = [dict(r) for r in c.execute("SELECT tbl, uid, action, old, new FROM audit WHERE uid='schema'")]
        self.assertEqual([(x["action"], json.loads(x["old"])["value"], json.loads(x["new"])["value"]) for x in log],
                         [("update", 3, 4), ("update", 4, 5), ("update", 5, 6), ("update", 6, 7),
                          ("update", 7, 8), ("update", 8, 9), ("update", 9, 10), ("update", 10, 11),
                          ("update", 11, 12), ("update", 12, 13), ("update", 13, 14), ("update", 14, 15), ("update", 15, 16)])
        self.assertEqual(c.execute("SELECT COUNT(*) FROM audit WHERE tbl IN "
                                   "('templates', 'batches', 'batch_events', 'reference_curves')").fetchone()[0], 0)
        c.close()
        # ids of templates deleted before the migration are not handed out again
        t = self.c.post("/api/templates", json={"name": "D"}).get_json()
        self.assertEqual(t["id"], 4)
        self.assertEqual(len(t["uid"]), 36)
        inv = self.c.get("/api/inventory").get_json()                   # the saved price list: an item
        self.assertEqual([(x["name"], x["unit"], x["price"]) for x in inv["items"] if x["category"] == "rice"],
                         [("Rice", "kg", 5)])
        self.assertEqual(inv["currency"], "€")
        e = self.c.get("/api/batches/1/events").get_json()
        self.assertEqual(len({x["uid"] for x in e}), 2)
        n = len(os.listdir(self.tmp.name))
        self.brewing.init(self.tmp.name)                            # restart: nothing to do, no new backup
        self.assertEqual(len(os.listdir(self.tmp.name)), n)

    def test_failed_migration_leaves_the_database_untouched(self):
        self.schema3()

        def broken(c):
            c.execute("ALTER TABLE batches ADD COLUMN half_done TEXT")
            raise RuntimeError("boom")
        self.brewing.MIGRATIONS[4] = broken
        with self.assertRaises(RuntimeError):
            self.brewing.init(self.tmp.name)
        c = self.db()
        self.assertEqual(c.execute("SELECT value FROM meta WHERE key='schema'").fetchone()[0], "3")
        self.assertNotIn("half_done", [r[1] for r in c.execute("PRAGMA table_info(batches)")])
        c.close()

    def test_soft_delete_and_audit_log(self):
        self.brewing.init(self.tmp.name)
        t = self.c.post("/api/templates", json={"name": "Ginjo"}).get_json()
        self.c.put(f"/api/templates/{t['id']}", json={"name": "Ginjo 2"})
        self.c.put(f"/api/templates/{t['id']}", json={"name": "Ginjo 2"})        # no change: not logged
        self.assertTrue(self.c.delete(f"/api/templates/{t['id']}").get_json()["ok"])
        self.assertEqual(self.c.get(f"/api/templates/{t['id']}").status_code, 404)
        self.assertNotIn("Ginjo 2", [x["name"] for x in self.c.get("/api/templates").get_json()])
        again = self.c.post("/api/templates", json={"name": "Ginjo 2"})         # the name is free again
        self.assertEqual(again.status_code, 200)
        self.assertEqual(self.c.post("/api/templates", json={"name": "Ginjo 2"}).status_code, 409)

        log = self.c.get(f"/api/brewing/audit?table=templates&id={t['id']}").get_json()
        self.assertEqual([x["action"] for x in log], ["delete", "update", "insert"])   # newest first
        self.assertEqual((log[1]["old"]["name"], log[1]["new"]["name"]), ("Ginjo", "Ginjo 2"))
        self.assertEqual(log[2]["new"]["plan"]["koji_pct"], P.normalize(None)["koji_pct"])  # JSON, not text
        self.assertTrue(all(x["who"] is None and x["uid"] == t["uid"] for x in log))

        b = self.c.post("/api/batches", json={"name": "x"}).get_json()
        self.c.post(f"/api/batches/{b['id']}/start", json={})
        e = self.c.post(f"/api/batches/{b['id']}/events", json={"kind": "note", "note": "hi"}).get_json()
        self.c.put(f"/api/batches/{b['id']}/events/{e['id']}", json={"note": "hello"})
        self.c.delete(f"/api/batches/{b['id']}/events/{e['id']}")
        self.assertEqual(self.c.get(f"/api/batches/{b['id']}/events").get_json(), [])
        self.c.delete(f"/api/batches/{b['id']}")
        self.assertEqual(self.c.get(f"/api/batches/{b['id']}/events").status_code, 404)
        log = self.c.get(f"/api/brewing/audit?batch={b['id']}").get_json()
        self.assertEqual([(x["table"], x["action"]) for x in log],
                         [("batches", "delete"), ("batch_events", "delete"), ("batch_events", "update"),
                          ("batch_events", "insert"), ("batches", "update"), ("batches", "insert")])
        c = self.db()
        self.assertEqual(c.execute("SELECT COUNT(*) FROM batch_events").fetchone()[0], 1)   # still stored
        with self.assertRaises(sqlite3.DatabaseError):
            c.execute("UPDATE audit SET who='me'")
        with self.assertRaises(sqlite3.DatabaseError):
            c.execute("DELETE FROM audit")
        c.close()

    def test_newer_database_is_read_only(self):
        self.brewing.init(self.tmp.name)
        c = self.db()
        c.execute("UPDATE meta SET value='99' WHERE key='schema'")
        c.commit()
        c.close()
        before = sorted(os.listdir(self.tmp.name))
        self.brewing.init(self.tmp.name)
        s = self.c.get("/api/brewing/status").get_json()
        self.assertEqual((s["schema"], s["supported"], s["read_only"]), (99, self.brewing.SCHEMA_VERSION, True))
        self.assertEqual(len(self.c.get("/api/templates").get_json()), 1)              # reading works
        r = self.c.post("/api/batches", json={"name": "x"})
        self.assertEqual(r.status_code, 409)
        self.assertIn("read-only", r.get_json()["error"])
        self.assertEqual(self.c.post("/api/inventory/currency", json={"currency": "$", "mode": "keep"}).status_code, 409)
        self.assertEqual(self.c.post("/api/sake/calc", json={}).status_code, 200)      # computing works
        self.assertEqual(sorted(os.listdir(self.tmp.name)), before)                    # no backup, no change
        self.brewing.READONLY = None




@unittest.skipIf(flask is None, "Flask not installed")
class WaterApi(unittest.TestCase):
    def setUp(self):
        import brewing
        self.tmp = tempfile.TemporaryDirectory()
        brewing.init(self.tmp.name)
        app = flask.Flask(__name__)
        app.register_blueprint(brewing.bp)
        self.c = app.test_client()

    def tearDown(self):
        self.tmp.cleanup()

    def test_library_calculator_and_plan(self):
        w = self.c.get("/api/water").get_json()
        self.assertEqual([x["name"] for x in w["sources"]], ["Distilled / RO water", "Volvic"])   # inventory items
        self.assertEqual(w["sources"][1]["values"]["Fe"], None)                                 # unknown, not 0
        self.assertEqual(w["profiles"][0]["key"], "okuda2022")
        self.assertTrue(w["profiles"][0]["builtin"])
        self.assertEqual([x["key"] for x in w["salts"] if x["available"]], ["epsom"])
        self.assertIsNone({x["key"]: x["price_kg"] for x in w["salts"]}["epsom"])     # no item: no price
        self.assertEqual(w["settings"]["order"][:2], ["hardness", "SO4"])
        self.assertEqual(w["settings"]["strength"], "balanced")
        dist = w["sources"][0]["id"]
        sp = self.c.post("/api/inventory/items", json={"category": "water", "name": "Spring A", "unit": "pcs",
                                                       "price": "0.225", "data": {
            "kind": "bottled", "bottle_l": 1.5, "Ca": 29.2, "Mg": 3.1, "Na": 14.9, "K": 1.5, "Cl": 34.7,
            "SO4": 46.5, "HCO3": 32.1, "Fe": 0.01, "Mn": 0.01}}).get_json()
        self.c.put(f"/api/inventory/items/{dist}", json={"price": 0.29})
        src = {s["id"]: s for s in self.c.get("/api/water").get_json()["sources"]}
        self.assertAlmostEqual(src[sp["id"]]["price_l"], 0.15)                           # per bottle / 1.5 L
        self.assertEqual((src[sp["id"]]["values"]["Ca"], src[sp["id"]]["values"]["NO3"]), (29.2, None))
        self.assertEqual(src[dist]["price_l"], 0.29)
        # a salt linked to a chemicals item takes its price
        salt = self.c.post("/api/inventory/items", json={"category": "chem", "name": "Epsom", "unit": "g",
                                                         "price": 40, "data": {"water_salt": "epsom"}}).get_json()
        ws = {x["key"]: x for x in self.c.get("/api/water").get_json()["salts"]}
        self.assertEqual((ws["epsom"]["price_kg"], ws["epsom"]["item"]["id"]), (40.0, salt["id"]))

        pr = self.c.post("/api/water/profiles", json={"name": "Mine", "from": "okuda2022"}).get_json()
        self.assertFalse(pr["builtin"])
        self.assertEqual(pr["limits"]["SO4"]["low"], {"prio": "should", "value": 90.0, "tol": None})
        st = self.c.put("/api/water/settings", json={"salts": ["k2so4", "epsom", "bogus"], "order": ["K", "x"],
                                                     "strength": "strict"}).get_json()
        self.assertEqual(st["salts"], ["epsom", "k2so4"])
        self.assertEqual((st["order"][:3], st["strength"]), (["K", "hardness", "SO4"], "strict"))
        self.assertEqual(self.c.put("/api/water/settings", json={"strength": "bogus"}).get_json()["strength"], "strict")

        r = self.c.post("/api/water/calc", json={"sources": [sp["id"], dist], "salts": st["salts"],
                                                 "profile": pr, "volume_l": 4.55, "strength": "balanced"}).get_json()
        best = r["best"]
        self.assertAlmostEqual(sum(best["litres"]), 4.55)
        self.assertEqual(best["count"]["bad"], 0)
        self.assertFalse(r["same"])
        m = self.c.post("/api/water/calc", json={"sources": [sp["id"]], "profile": pr, "manual": {
            "litres": {str(sp["id"]): 4.55}, "grams": {"epsom": 0.34}}}).get_json()["manual"]
        self.assertEqual(m["eval"]["Ca"]["status"], "bad")
        self.assertEqual(self.c.post("/api/water/calc", json={"sources": [], "profile": pr}).status_code, 400)

        tid = self.c.get("/api/templates").get_json()[0]["id"]
        body = {"template_id": tid, "sources": [sp["id"], dist],
                "litres": {str(sp["id"]): best["litres"][0], str(dist): best["litres"][1]},
                "grams": best["grams"], "profile": {"ref": pr["id"], "name": pr["name"]}}
        t = self.c.post("/api/water/apply", json=body).get_json()
        self.assertEqual([s["name"] for s in t["plan"]["water"]["sources"]], ["Spring A", "Distilled / RO water"])
        self.assertEqual(t["plan"]["water"]["sources"][0]["uid"], sp["uid"])            # the item, by uid
        self.assertEqual(t["plan"]["water"]["profile"], {"ref": pr["id"], "name": "Mine"})
        names = [a["name"] for a in t["plan"]["additions"]]
        self.assertIn("Lactic acid 88 %", names)
        if "epsom" in best["grams"]:                                                   # linked to its item
            ep = next(a for a in t["plan"]["additions"] if a["name"] == W.SALTS["epsom"].addition)
            self.assertEqual(ep["item"], salt["uid"])
        b = self.c.post("/api/batches", json={"template_id": tid}).get_json()
        costs = self.c.get(f"/api/batches/{b['id']}/yield").get_json()["costs"]
        water_line = costs["lines"][1]
        self.assertEqual(water_line["name"], "Water (planned blend)")
        self.assertAlmostEqual(water_line["price"], t["plan"]["water"]["price_l"])
        self.c.post(f"/api/batches/{b['id']}/start", json={})
        self.assertEqual(self.c.post("/api/water/apply", json={**body, "template_id": None,
                                                               "batch_id": b["id"]}).status_code, 409)
        self.assertEqual(self.c.get("/api/water/sources").status_code, 404)              # the old library is gone

    def test_migration_8_waters_to_inventory(self):
        """Schema 8: water sources become inventory water items with the same uid."""
        import brewing
        with brewing._conn() as c:
            c.execute("DELETE FROM inv_items")
            for name, data in (("Spring", {"values": {"Ca": 20, "Mg": 4}, "price_l": 0.2, "bottle_l": 1.5,
                                           "date": "2025"}),
                               ("Tap", {"values": {"Ca": 60}, "price_l": 0.004, "tap": True}),
                               ("Gone", {"values": {}})):
                brewing._insert(c, "water_sources", name=name, data=json.dumps(data))
            c.execute("UPDATE water_sources SET deleted=1 WHERE name='Gone'")
            sid = c.execute("SELECT id FROM water_sources WHERE name='Tap'").fetchone()[0]
            brewing._insert(c, "inv_items", category="water", name="Tap", unit="L", price=0.005,
                            data=json.dumps({"source_id": sid}))
            brewing._insert(c, "inv_items", category="water", name="spring", unit="L", data="{}")
            uids = dict(c.execute("SELECT name, uid FROM water_sources").fetchall())
            brewing._m8(c)
            rows = {r["name"]: r for r in c.execute("SELECT * FROM inv_items WHERE category='water'")}
        self.assertEqual(sorted(rows), ["Spring (2)", "Tap", "spring"])        # a name taken: numbered
        sp = rows["Spring (2)"]
        self.assertEqual((sp["uid"], sp["unit"], sp["price"], sp["created_by"]), (uids["Spring"], "L", 0.2, "migration"))
        self.assertEqual(json.loads(sp["data"]), {"kind": "bottled", "bottle_l": 1.5, "analysis": "2025",
                                                  "Ca": 20.0, "Mg": 4.0})
        tap = rows["Tap"]                                                       # the linked item takes the analysis
        self.assertEqual((json.loads(tap["data"]), tap["price"]), ({"kind": "tap", "Ca": 60.0}, 0.005))

    def test_migration_10_task_actions(self):
        """Schema 10: tasks of templates and batches get actions; tasks after pressing chain on the steps."""
        import brewing
        old = [{"id": "t1", "anchor": "Hatsuzoe", "offset": 0, "amounts": "stage", "name": "Hatsuzoe: add"},
               {"id": "t2", "anchor": "press", "offset": 0, "name": "Pressing."},
               {"id": "t3", "anchor": "press", "offset": 14, "name": "Pasteurisation 1: pasteurise, cool."},
               {"id": "t4", "anchor": "press", "offset": 56, "name": "Bottling: fill bottles."}]
        plan = {"stages": [{"name": "Hatsuzoe", "day": 0}], "tasks": old}
        with brewing._conn() as c:
            tid = brewing._insert(c, "templates", name="Old", plan=json.dumps(plan))
            bid = brewing._insert(c, "batches", name="b", plan=json.dumps(plan), settings="{}")
            mine = {**plan, "tasks": [{**old[0], "action": ""}, {**old[1], "action": "step:other"}]}   # set already
            bid2 = brewing._insert(c, "batches", name="c", plan=json.dumps(mine), settings="{}")
            brewing._m10(c)
            got = {r["id"]: json.loads(r["plan"])["tasks"] for r in c.execute("SELECT id, plan FROM batches")}
            tpl = json.loads(c.execute("SELECT plan FROM templates WHERE id=?", (tid,)).fetchone()[0])["tasks"]
        self.assertEqual([(t["action"], t["anchor"], t["offset"]) for t in got[bid]],
                         [("addition", "Hatsuzoe", 0), ("press", "press", 0), ("step:hiire", "press", 14),
                          ("step:bottling", "task:t3", 42)])
        self.assertEqual(tpl, got[bid])
        self.assertEqual(got[bid2], mine["tasks"])                                     # actions chosen: untouched

    def test_migration_11_steps_as_stages(self):
        """Schema 11: pressing and the steps after it become stages; a batch's moved anchors follow."""
        import brewing
        plan = {"stages": [{"name": "Tomezoe", "day": 11, "rice_pct": 100, "koji_pct": 100, "water_pct": 100}],
                "tome_stage": "Tomezoe", "schedule": {"press_after_tome": 22}, "process": {"end_name": "Pressing"},
                "tasks": [{"id": "t1", "anchor": "press", "offset": 0, "name": "Joso", "action": "press"},
                          {"id": "t2", "anchor": "press", "offset": 0, "name": "Rack", "action": "step:oribiki"},
                          {"id": "t3", "anchor": "task:t2", "offset": 14, "name": "Hiire", "action": "step:hiire"}]}
        with brewing._conn() as c:
            tid = brewing._insert(c, "templates", name="Old", plan=json.dumps(plan))
            bid = brewing._insert(c, "batches", name="b", plan=json.dumps(plan), settings=json.dumps(
                {"moves": {"press": 1000.0, "task:t3": 2000.0, "Tomezoe": 500.0}}))
            brewing._m11(c)
            tpl = json.loads(c.execute("SELECT plan FROM templates WHERE id=?", (tid,)).fetchone()[0])
            b = c.execute("SELECT plan, settings FROM batches WHERE id=?", (bid,)).fetchone()
            brewing._m11(c)                                                    # once only
            again = c.execute("SELECT plan FROM batches WHERE id=?", (bid,)).fetchone()[0]
        self.assertEqual([(s["name"], s["day"]) for s in tpl["stages"]],
                         [("Tomezoe", 11), ("Pressing", 33), ("Racking", 33), ("Pasteurisation", 47)])
        self.assertEqual([(t["anchor"], t["offset"]) for t in tpl["tasks"]],
                         [("Pressing", 0), ("Racking", 0), ("Pasteurisation", 0)])
        self.assertEqual(json.loads(b[0]), tpl)
        self.assertEqual(json.loads(b[1])["moves"], {"Pressing": 1000.0, "Pasteurisation": 2000.0, "Tomezoe": 500.0})
        self.assertEqual(again, b[0])

    def test_migration_12_yeast_as_addition(self):
        """Schema 12: the yeast block becomes an addition with a task; frozen amounts and a yeast
        item's pitch factor follow."""
        import brewing
        plan = {"stages": [{"name": "Moto", "day": 0, "rice_pct": 100, "koji_pct": 100, "water_pct": 100}],
                "additions": [{"name": "Acid", "dose": 1, "basis": "water_total", "unit": "g", "stage": "Moto"}],
                "yeast": {"factor": 4, "cells_per_g": 1e10, "stage": "Moto"},
                "tasks": [{"id": "t1", "anchor": "Moto", "offset": 2, "name": "Pitch", "amounts": "yeast"}]}
        frozen = {"stages": [], "sums": {}, "additions": [{"name": "Acid", "amount": 4.5}],
                  "yeast": {"cells": 4.2e10, "dry_g": 4.2}}
        with brewing._conn() as c:
            tid = brewing._insert(c, "templates", name="Old", plan=json.dumps(plan))
            bid = brewing._insert(c, "batches", name="b", status="running", started=1.0, plan=json.dumps(plan),
                                  frozen=json.dumps(frozen), settings="{}")
            iid = brewing._insert(c, "inv_items", category="micro", name="K7", unit="g",
                                  data=json.dumps({"kind": "yeast", "cfu_g": 1e10, "pitch": 4.0}))
            brewing._m12(c)
            tpl = json.loads(c.execute("SELECT plan FROM templates WHERE id=?", (tid,)).fetchone()[0])
            b = [json.loads(x) for x in c.execute("SELECT plan, frozen FROM batches WHERE id=?", (bid,)).fetchone()]
            item = json.loads(c.execute("SELECT data FROM inv_items WHERE id=?", (iid,)).fetchone()[0])
            brewing._m12(c)                                                    # once only
            again = [json.loads(x) for x in c.execute("SELECT plan, frozen FROM batches WHERE id=?", (bid,)).fetchone()]
        self.assertEqual([(a["id"], a["name"]) for a in tpl["additions"]], [("a1", "Acid"), ("yeast", "Dry yeast")])
        self.assertEqual([(t["anchor"], t["offset"], t["amounts"], t["action"]) for t in tpl["tasks"]],
                         [("Moto", 0.0, "add:a1", "addition"), ("Moto", 2, "add:yeast", "addition")])  # by day
        self.assertEqual(b[0], tpl)
        self.assertEqual([(a["id"], a["amount"]) for a in b[1]["additions"]], [("a1", 4.5), ("yeast", 4.2)])
        self.assertEqual(item, {"kind": "yeast", "cfu_g": 1e10, "pitch_rate": 1.2e10})
        self.assertEqual(again, b)

    def test_migration_9_lot_rows_and_the_price_list(self):
        """Schema 9: single lots become lot rows; a saved price list becomes inventory items."""
        import brewing
        plan = {"additions": [{"name": "Lactic acid 80 %", "unit": "ml", "amount": 3}]}
        with brewing._conn() as c:
            bid = brewing._insert(c, "batches", name="b", plan=json.dumps(plan), settings="{}")
            ev = lambda kind, d: brewing._insert(c, "batch_events", batch_id=bid, ts=1, kind=kind, data=json.dumps(d))
            r1 = ev("rice", {"kind": "koji", "input_g": 2000, "inv_lot": 7, "kin_g": 2, "kin_ref": "TK-1"})
            r2 = ev("rice", {"kind": "kakemai", "input_g": 3000, "lot_ref": "bag"})
            r3 = ev("rice", {"kind": "kakemai", "input_g": 1000})
            a1 = ev("addition", {"stage": "Moto", "extras": [{"name": "Lactic acid 80 %", "amount": 3, "unit": "ml",
                                                              "inv_lot": 9, "lot_ref": ""}, {"name": "Yeast", "amount": 1}]})
            brewing._insert(c, "inv_items", category="chem", name="lactic acid 80 %", unit="ml", data="{}")
            c.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('prices', ?)", (json.dumps({
                "currency": "CHF", "rice_kg": 5, "water_l": 0.3,
                "items": [{"name": "Lactic acid 80 %", "price": 40}, {"name": "Dry yeast", "price": "200"},
                          {"name": "Yeast nutrient", "price": 90}, {"name": "Citric acid", "price": None}],
                "fixed": [{"name": "Filter paper", "cost": 0.4}]}),))
            brewing._m9(c)
            data = {r["id"]: json.loads(r["data"]) for r in c.execute("SELECT id, data FROM batch_events")}
            items = {r["name"]: (r["category"], r["unit"], r["price"], r["created_by"])
                     for r in c.execute("SELECT * FROM inv_items WHERE deleted IS NULL AND category != 'water'")}
            cur = c.execute("SELECT value FROM meta WHERE key='currency'").fetchone()[0]
        self.assertEqual(data[r1], {"kind": "koji", "input_g": 2000, "kin_g": 2, "lots": [{"inv_lot": 7, "qty": 2000.0}],
                                    "kin_lots": [{"lot_ref": "TK-1", "qty": 2.0}]})
        self.assertEqual(data[r2]["lots"], [{"lot_ref": "bag", "qty": 3000.0}])
        self.assertEqual(data[r3], {"kind": "kakemai", "input_g": 1000})              # no lot: no rows
        self.assertEqual(data[a1]["extras"], [{"name": "Lactic acid 80 %", "amount": 3, "unit": "ml",
                                               "lots": [{"inv_lot": 9, "qty": 3.0}]}, {"name": "Yeast", "amount": 1}])
        self.assertEqual(cur, "CHF")
        self.assertEqual(items, {"lactic acid 80 %": ("chem", "ml", None, None),         # the name exists: kept
                                 "Dry yeast": ("micro", "g", 200.0, "migration"),
                                 "Yeast nutrient": ("chem", "g", 90.0, "migration"),
                                 "Filter paper": ("cons", "pcs", 0.4, "migration"),
                                 "Rice": ("rice", "kg", 5.0, "migration")})            # waters exist: no "Water"


class KojiRunTest(unittest.TestCase):
    """Koji lots linked to stretches of the fermenter log (sake/koji.py)."""

    H = 3600.0
    RUNS = [{"t0": 1_000_000.0, "t1": 1_000_000.0 + 45 * 3600, "ongoing": False, "steps": []},
            {"t0": 1_900_000.0, "t1": 1_900_000.0 + 50 * 3600, "ongoing": True, "steps": []}]

    def test_link_resolve_suggest_stats(self):
        from sake import koji as K
        self.assertIsNone(K.link({"t0": "x"}))
        self.assertEqual(K.link({"t0": 5, "t1": 3}), {"t0": 5.0, "t1": None})    # end before start: open
        r0, r1 = self.RUNS
        self.assertEqual(K.resolve({"t0": r1["t0"], "t1": None}, self.RUNS, 9e9), (r1["t0"], r1["t1"], True))
        self.assertEqual(K.resolve({"t0": 5.0, "t1": 9.0}, self.RUNS, 9e9), (5.0, 9.0, False))
        # a koji lot made 7 h before the run starts
        self.assertIs(K.suggest(r0["t0"] - 7 * self.H, self.RUNS, set()), r0)
        self.assertIsNone(K.suggest(r0["t0"] - 7 * self.H, self.RUNS, {r0["t0"]}))
        self.assertIsNone(K.suggest(r0["t0"] - 5 * 86400, self.RUNS, set()))
        series = [(r0["t0"] + i * self.H, 30 + i, 28.0, 90.0, 1.0 if i < 2 else 0.0) for i in range(4)]
        st = K.stats(series, r0["t0"], r0["t1"])
        self.assertEqual((st["hours"], st["core_max"], st["core_max_h"], st["heater_pct"], st["rh_mean"]),
                         (45.0, 33, 3.0, 50.0, 90.0))

    @unittest.skipIf(flask is None, "Flask not installed")
    def test_koji_endpoint_and_links(self):
        import brewing
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        r0 = self.RUNS[0]
        series = [(r0["t0"] + i * self.H, 30.0 + i, 28.0, 88.0, 0.5) for i in range(46)]
        brewing.init(tmp.name, runs=lambda: [dict(r) for r in self.RUNS],
                     series=lambda t0, t1: ([p for p in series if t0 <= p[0] <= t1],
                                            [{"ts": r0["t0"], "name": "Toko-momi"}]),
                     temps=lambda dev, t0, t1: [], devices=lambda: ["moromi"])
        app = flask.Flask(__name__)
        app.register_blueprint(brewing.bp)
        c = app.test_client()
        bid = c.post("/api/batches", json={"name": "k", "template_id": 1}).get_json()["id"]
        lot = {"kind": "koji", "name": "Koji 1", "input_g": 500, "weights": {}}
        ev = c.post(f"/api/batches/{bid}/events", json={"ts": r0["t0"] - 7 * self.H, "kind": "rice", "data": lot}).get_json()
        k = c.get(f"/api/batches/{bid}/koji").get_json()
        self.assertEqual((len(k["runs"]), k["lots"][0]["suggest"], k["lots"][0]["run"]), (2, r0["t0"], None))
        # link it: the run is kept with the lot, also through a later weighing
        c.put(f"/api/batches/{bid}/events/{ev['id']}", json={"data": {**lot, "run": {"t0": r0["t0"], "t1": r0["t1"]}}})
        k = c.get(f"/api/batches/{bid}/koji").get_json()
        run = k["lots"][0]["run"]
        self.assertEqual((run["stats"]["hours"], run["stats"]["core_max"], run["steps"][0]["name"]), (45.0, 75.0, "Toko-momi"))
        self.assertEqual(k["runs"][0]["lots"][0]["lot"], "Koji 1")
        self.assertIsNone(k["lots"][0]["suggest"])
        # a kakemai lot does not keep a run
        d = B.clean_data("rice", {**lot, "kind": "kakemai", "run": {"t0": 1}})
        self.assertNotIn("run", d)
        # reverse links: the run, and the tracker once the batch is started
        c.post(f"/api/batches/{bid}/start", json={"ts": 2_000_000})
        L = c.get("/api/brewing/links").get_json()
        self.assertEqual((L["koji"][0]["batch"], L["koji"][0]["t1"]), ("k", r0["t1"]))
        self.assertEqual(L["trackers"]["moromi"][0]["t0"], 2_000_000)


class ScheduleTest(unittest.TestCase):
    """Tasks on the calendar (sake/schedule.py) and the exports (sake/export.py)."""

    def plan(self):
        return P.normalize(None)            # Moto 0, Hatsuzoe 8, Nakazoe 10, Tomezoe 11, pressing +22

    def test_default_tasks_and_anchors(self):
        from sake import schedule as S
        p = self.plan()
        self.assertEqual(len(p["tasks"]), len(S.DEFAULT_TASKS))
        self.assertEqual(len({t["id"] for t in p["tasks"]}), len(p["tasks"]))
        # stored tasks stay as they are, an unknown anchor falls back to the start
        q = P.normalize({**p, "tasks": [{"id": "a", "anchor": "Gone", "offset": 2, "name": "x"}]})
        self.assertEqual((q["tasks"][0]["anchor"], q["tasks"][0]["offset"]), ("start", 2.0))
        # without stages the defaults keep only what still has an anchor: nothing
        self.assertEqual(P.normalize({"stages": []})["tasks"], [])
        a = {x["name"]: x for x in S.anchors(p)}
        self.assertEqual((a["Tomezoe"]["day"], a["Tomezoe"]["step"], a["Pressing"]["day"], a["Pressing"]["source"],
                          a["Pressing"]["step"]), (11.0, False, 33.0, "plan", True))
        # Hatsuzoe logged 1.5 days late: Naka/Tome follow, pressing and the steps after it too
        a = {x["name"]: x for x in S.anchors(p, logged={"Hatsuzoe": 9.5})}
        self.assertEqual((a["Hatsuzoe"]["source"], a["Nakazoe"]["day"], a["Nakazoe"]["source"], a["Pressing"]["day"],
                          a["Bottling"]["day"]), ("logged", 11.5, "shifted", 34.5, 90.5))
        # Nakazoe moved back to its plan day: Tomezoe follows the move, not the late Hatsuzoe
        a = {x["name"]: x for x in S.anchors(p, logged={"Hatsuzoe": 9.5}, moves={"Nakazoe": 10.0, "Pressing": 40.0})}
        self.assertEqual((a["Tomezoe"]["day"], a["Pressing"]["day"], a["Pressing"]["source"], a["Bottling"]["day"]),
                         (11.0, 40.0, "moved", 96.0))

    def test_batch_schedule_done_and_amounts(self):
        p = self.plan()
        b = {"plan": p, "amounts": P.compute(p), "settings": {"moves": {"Pressing": START + 40 * DAY}}, "started": START}
        hatsu = next(t for t in p["tasks"] if t["anchor"] == "Hatsuzoe" and t["offset"] == 0)
        evs = [{"id": 1, "ts": START + 9 * DAY, "kind": "addition", "data": {"stage": "Hatsuzoe", "water_ml": 600}},
               {"id": 2, "ts": START + 9.2 * DAY, "kind": "task", "data": {"task": hatsu["id"]}}]
        s = B.schedule(b, evs)
        t = next(x for x in s["tasks"] if x["id"] == hatsu["id"])
        self.assertEqual((t["day"], t["ts"], t["done_event"], t["source"], t["done_by"]),
                         (9.0, START + 9 * DAY, 1, "logged", "entry"))          # done by its addition, not the tick
        cool = next(x for x in s["tasks"] if x["anchor"] == "Hatsuzoe" and x["offset"] == 1)
        self.assertIsNone(cool["done_ts"])
        self.assertIn("Kakemai 350 g", t["amounts_text"])
        moto = s["tasks"][0]
        self.assertEqual(moto["amounts_text"], "Koji 88 g · Kakemai 227 g · Water 364 ml")
        self.assertEqual(s["tasks"][1]["amounts_text"], "Lactic acid 88 % 2.2 g")    # its own task
        press = [x for x in s["tasks"] if x["action"] == "press"]
        self.assertEqual((press[0]["day"], press[0]["source"], s["press"]), (40.0, "moved", "Pressing"))
        self.assertEqual([x["day"] for x in s["tasks"]], sorted(x["day"] for x in s["tasks"]))
        # a planned batch: days only, nothing done (no ticks before the start)
        s = B.schedule({**b, "started": None}, evs)
        self.assertIsNone(s["tasks"][0]["ts"])
        self.assertTrue(all(x["done_ts"] is None for x in s["tasks"]))
        self.assertEqual(next(x for x in s["anchors"] if x["name"] == "Pressing")["day"], 33.0)
        self.assertNotIn("task", B.EVENT_KINDS_BEFORE_START)

    def test_steps_are_stages(self):
        """Steps after pressing are stages: their task is done when the step is logged; later stages follow."""
        from sake import schedule as S
        p = self.plan()
        b = {"plan": p, "amounts": P.compute(p), "settings": {}, "started": START}
        by = lambda s: {x["id"]: x for x in s["tasks"]}
        tk = {t["action"]: t["id"] for t in p["tasks"] if t["action"] not in ("", "addition")}
        sec = next(t["id"] for t in p["tasks"] if t["name"].startswith("Secondary"))
        s = B.schedule(b, [])
        t = by(s)
        self.assertEqual([t[tk[k]]["day"] for k in ("press", "step:hiire", "step:storage", "step:bottling")],
                         [33, 47, 47, 89])
        anc = {a["name"]: a for a in s["anchors"]}
        self.assertEqual((anc["Pasteurisation"]["day"], anc["Pasteurisation"]["logs"], anc["Pasteurisation"]["step"],
                          anc["Pressing"]["logs"], anc["Tomezoe"]["logs"], s["press"]),
                         (47.0, "step:hiire", True, "press", "addition", "Pressing"))
        press = {"id": 1, "ts": START + 30 * DAY, "kind": "press", "data": {"volume_l": 4}}
        hiire = {"id": 2, "ts": START + 50 * DAY, "kind": "step", "data": {"step": "hiire", "temp_c": 63}}
        t = by(B.schedule(b, [press, hiire]))
        self.assertEqual((t[tk["press"]]["done_event"], t[tk["press"]]["day"]), (1, 30))     # Joso: the pressing
        self.assertEqual((t[sec]["day"], t[sec]["source"], t[sec]["done_ts"]), (30, "logged", None))   # on its stage
        self.assertEqual((t[tk["step:hiire"]]["done_event"], t[tk["step:hiire"]]["day"], t[tk["step:hiire"]]["source"]),
                         (2, 50, "logged"))
        self.assertEqual((t[tk["step:storage"]]["day"], t[tk["step:storage"]]["source"], t[tk["step:bottling"]]["day"]),
                         (50, "shifted", 92))                                          # 3 d later, follows the hiire
        # a second hiire goes to no task (only one planned); naming the task links it
        h2 = {"id": 3, "ts": START + 52 * DAY, "kind": "step", "data": {"step": "hiire"}}
        self.assertEqual(by(B.schedule(b, [press, hiire, h2]))[tk["step:hiire"]]["done_event"], 2)
        h2["data"]["task"] = tk["step:hiire"]
        self.assertEqual(by(B.schedule(b, [press, hiire, h2]))[tk["step:hiire"]]["done_event"], 3)
        h2["data"]["task"] = tk["step:bottling"]                                       # not a hiire task: ignored
        self.assertIsNone(by(B.schedule(b, [press, hiire, h2]))[tk["step:bottling"]]["done_ts"])
        # an addition at a step logs it too (e.g. sulfite at the pasteurisation)
        sulf = {"id": 4, "ts": START + 45 * DAY, "kind": "addition", "data": {"stage": "Pasteurisation"}}
        self.assertEqual(by(B.schedule(b, [press, sulf]))[tk["step:storage"]]["day"], 45)
        # a stage moved by hand
        b["settings"] = {"moves": {"Maturation": START + 60 * DAY}}
        t = by(B.schedule(b, [press]))
        self.assertEqual((t[tk["step:storage"]]["day"], t[tk["step:storage"]]["source"], t[tk["step:bottling"]]["day"]),
                         (60, "moved", 102))
        # entries name their task
        self.assertEqual(B.clean_data("step", {"step": "hiire", "task": " h1 "})["task"], "h1")
        self.assertNotIn("task", B.clean_data("measurement", {"brix": 9, "task": "x"}))
        # an action needs a stage and sits on it at +0; one task logs the pressing
        q = S.normalize_tasks([{"id": "a", "anchor": "start", "action": "addition", "name": "v"},
                               {"id": "b", "anchor": "P", "offset": 3, "action": "press", "name": "x"},
                               {"id": "c", "anchor": "P", "action": "press", "name": "y"},
                               {"id": "d", "anchor": "task:b", "offset": 2, "name": "z"},
                               {"id": "e", "anchor": "P", "action": "step:other", "name": "w"}], ["P"])
        self.assertEqual([(x["anchor"], x["action"], x["offset"]) for x in q],
                         [("start", "", 0.0), ("P", "press", 0.0), ("P", "", 0.0), ("start", "", 2.0), ("P", "", 0.0)])

    def test_additions_by_the_schedule(self):
        """Tasks add the additions: the Moto's entry does its own task and the additions in it;
        the yeast's task (Moto + 2) is done by its own entry, which does not log the Moto."""
        p = self.plan()
        b = {"plan": p, "amounts": P.compute(p), "settings": {}, "started": START}
        tid = {t["amounts"]: t["id"] for t in p["tasks"] if t["amounts"].startswith("add:")}
        moto = next(t for t in p["tasks"] if t["anchor"] == "Moto" and t["amounts"] == "stage")
        evs = [{"id": 1, "ts": START + 0.5 * DAY, "kind": "addition",          # the yeast first, from its task
                "data": {"stage": "Moto", "task": tid["add:yeast"], "extras": [{"name": "Dry yeast", "amount": 4.2}]}},
               {"id": 2, "ts": START + 1 * DAY, "kind": "addition", "data": {
                   "stage": "Moto", "water_ml": 364, "extras": [{"name": "Lactic acid 88 %", "amount": 2.2},
                                                                {"name": " epsom salt mgso4·7h2o", "amount": 0.3}]}}]
        s = B.schedule(b, evs)
        t = {x["id"]: x for x in s["tasks"]}
        self.assertEqual(next(a for a in s["anchors"] if a["name"] == "Moto")["day"], 1.0)     # not by the yeast's entry
        self.assertEqual([t[i]["done_event"] for i in (moto["id"], tid["add:lactic"], tid["add:epsom"],
                                                        tid["add:nutrient"], tid["add:yeast"])], [2, 2, 2, None, 1])
        self.assertEqual((t[tid["add:yeast"]]["day"], t[tid["add:yeast"]]["amounts_text"]), (3.0, "Dry yeast 4.2 g"))
        pva = B.plan_vs_actual(b, B.additions(evs, [], START, p))
        y = next(x for x in pva["stages"][0]["planned"]["extras"] if x["name"] == "Dry yeast")
        self.assertEqual((y["id"], y["task"], y["offset"], round(y["amount"], 2)), ("yeast", tid["add:yeast"], 2.0, 4.2))
        # an addition moved to the Hatsuzoe by its task; one without a task counts at the first stage
        q = json.loads(json.dumps(p))
        for x in q["tasks"]:
            if x["amounts"] == "add:lactic":
                x["anchor"] = "Hatsuzoe"
        q["tasks"] = [x for x in q["tasks"] if x["amounts"] != "add:nutrient"]
        q = P.normalize(q)
        at = S.added_at(q)
        self.assertEqual((at["lactic"]["stage"], at["nutrient"]["stage"], at["nutrient"]["task"]), ("Hatsuzoe", "Moto", None))
        self.assertEqual(S.unscheduled(q), ["Yeast nutrient"])
        s = S.build(q, P.compute(q), None)
        self.assertEqual(s["tasks"][0]["amounts_text"], "Koji 88 g · Kakemai 227 g · Water 364 ml · Yeast nutrient 2.5 g")
        pva = B.plan_vs_actual({**b, "plan": q, "amounts": P.compute(q)}, [])
        self.assertEqual([x["name"] for x in pva["stages"][1]["planned"]["extras"]], ["Lactic acid 88 %"])
        # one task per addition, on a stage; its offset stays
        n = S.normalize_tasks([{"id": "a", "anchor": "Moto", "offset": 2, "amounts": "add:x"},
                               {"id": "b", "anchor": "Moto", "offset": 1, "amounts": "add:x", "action": "addition"},
                               {"id": "c", "anchor": "start", "offset": 3, "amounts": "add:y"},
                               {"id": "d", "anchor": "Moto", "offset": 4, "amounts": "add:gone", "action": "addition"}],
                              ["Moto"], ["x", "y"])
        self.assertEqual([(x["amounts"], x["action"], x["offset"]) for x in n],
                         [("add:x", "addition", 2.0), ("", "", 1.0), ("", "", 3.0), ("", "", 4.0)])

    def test_upgrade_additions(self):
        """Schema 12: additions get ids and a task at their stage; the yeast block is an addition,
        added by the task that listed it; frozen amounts follow."""
        from sake import recipe as R
        old = {"stages": [{"name": "Moto", "day": 0, "rice_pct": 50, "koji_pct": 50, "water_pct": 50},
                          {"name": "Hatsuzoe", "day": 8, "rice_pct": 50, "koji_pct": 50, "water_pct": 50}],
               "additions": [{"name": "Acid", "dose": 1, "basis": "water_total", "unit": "g", "stage": "Moto"},
                             {"name": "Salt", "dose": 1, "basis": "water_stage", "unit": "g", "stage": "Hatsuzoe"}],
               "yeast": {"factor": 2, "cells_per_g": 2e10, "stage": "Moto"}, "links": {"yeast": "u-y"},
               "tasks": [{"id": "t1", "anchor": "Moto", "offset": 0, "name": "Moto", "amounts": "stage", "action": "addition"},
                         {"id": "t2", "anchor": "Moto", "offset": 1, "name": "Pitch", "amounts": "yeast"},
                         {"id": "t3", "anchor": "Hatsuzoe", "offset": 0, "name": "Hatsu", "amounts": "stage",
                          "action": "addition"},
                         {"id": "t4", "anchor": "Hatsuzoe", "offset": 2, "name": "Yeast again", "amounts": "yeast"}]}
        info = P.upgrade_additions(json.loads(json.dumps(old)))
        self.assertEqual((info["ids"], info["yeast"]["id"], info["yeast"]["dose"], info["yeast"]["item"]),
                         (["a1", "a2"], "yeast", 6e9, "u-y"))
        n = P.normalize(old)
        self.assertEqual([(t["id"], t["anchor"], t["offset"], t["amounts"], t["action"]) for t in n["tasks"]],
                         [("t1", "Moto", 0, "stage", "addition"), ("t5", "Moto", 0, "add:a1", "addition"),
                          ("t2", "Moto", 1, "add:yeast", "addition"), ("t3", "Hatsuzoe", 0, "stage", "addition"),
                          ("t6", "Hatsuzoe", 0, "add:a2", "addition"), ("t4", "Hatsuzoe", 2, "", "")])
        self.assertEqual([(a["id"], a["basis"], a["stage"]) for a in n["additions"]],
                         [("a1", "water_total", None), ("a2", "water_stage", "Hatsuzoe"), ("yeast", "cells_rice", None)])
        self.assertFalse("yeast" in n or "yeast" in n["links"])
        am = P.compute(n)
        self.assertAlmostEqual(am["additions"][2]["amount"], R.yeast_grams(R.yeast_cells(3.5, 2), 2e10))   # as before
        self.assertEqual((P.upgrade_additions(json.loads(json.dumps(n))), P.normalize(n)), ({}, n))         # once only
        f = P.upgrade_frozen({"stages": [], "sums": {}, "additions": [{"name": "Acid", "amount": 4.5},
                              {"name": "Salt", "amount": 2.0}], "yeast": {"cells": 2.1e10, "dry_g": 1.05}}, info)
        self.assertEqual([(a["id"], a["name"], a["amount"]) for a in f["additions"]],
                         [("a1", "Acid", 4.5), ("a2", "Salt", 2.0), ("yeast", "Dry yeast", 1.05)])
        self.assertNotIn("yeast", f)
        # without yeast (pitch factor 0): no addition, its tasks list nothing
        q = P.normalize({**json.loads(json.dumps(old)), "yeast": {"factor": 0}})
        self.assertEqual(([a["name"] for a in q["additions"]], [t["amounts"] for t in q["tasks"]][2]), (["Acid", "Salt"], ""))

    def test_upgrade_to_steps_as_stages(self):
        """Schema 11: pressing (an anchor of its own) and the steps (task anchors) become stages, same days."""
        old = {"stages": [{"name": "Moto", "day": 0, "rice_pct": 100, "koji_pct": 100, "water_pct": 100},
                          {"name": "Pressing", "day": 5}],                 # a stage of that name already
               "tome_stage": "Moto", "schedule": {"press_after_tome": 20}, "process": {"end_name": "Joso"},
               "tasks": [{"id": "a", "anchor": "press", "offset": -2, "name": "Cold crash", "action": ""},
                         {"id": "b", "anchor": "press", "offset": 0, "name": "Joso", "action": "press"},
                         {"id": "c", "anchor": "press", "offset": 3, "name": "Rack", "action": "step:oribiki"},
                         {"id": "d", "anchor": "task:c", "offset": 10, "name": "Hiire", "action": "step:hiire"},
                         {"id": "e", "anchor": "task:d", "offset": 1, "name": "Taste", "action": ""},
                         {"id": "f", "anchor": "task:d", "offset": 30, "name": "Hiire again", "action": "step:hiire"},
                         {"id": "g", "anchor": "task:f", "offset": 0, "name": "Something", "action": "step:other"}]}
        p = json.loads(json.dumps(old))
        ren = P.upgrade(p)
        self.assertEqual(ren, {"press": "Joso", "task:c": "Racking", "task:d": "Pasteurisation 1",
                               "task:f": "Pasteurisation 2", "task:g": "Other step"})
        self.assertEqual([(s["name"], s["day"]) for s in p["stages"]],
                         [("Moto", 0), ("Pressing", 5), ("Joso", 20), ("Racking", 23), ("Pasteurisation 1", 33),
                          ("Pasteurisation 2", 63), ("Other step", 63)])
        self.assertEqual([(t["anchor"], t["offset"], t["action"]) for t in p["tasks"]],
                         [("Joso", -2, ""), ("Joso", 0, "press"), ("Racking", 0, "step:oribiki"),
                          ("Pasteurisation 1", 0, "step:hiire"), ("Pasteurisation 1", 1, ""),
                          ("Pasteurisation 2", 0, "step:hiire"), ("Other step", 0, "")])
        self.assertFalse({"schedule"} & set(p) or "end_name" in p["process"])
        n = P.normalize(old)                                                  # the same through normalize
        self.assertEqual((P.press_day(n), P.end_name(n), P.upgrade(json.loads(json.dumps(n)))), (20, "Joso", {}))
        # without a pressing task: one is added, so the plan keeps its pressing day
        q = P.normalize({"stages": [{"name": "A", "day": 0, "rice_pct": 100, "koji_pct": 100, "water_pct": 100}],
                         "schedule": {"press_after_tome": 9}, "tasks": [{"id": "x", "anchor": "A", "name": "y"}]})
        self.assertEqual((P.press_day(q), P.end_name(q), [t["action"] for t in q["tasks"]]), (9, "Pressing", ["", "press"]))

    def test_actions_from_the_wording(self):
        """Schema 10: tasks written before actions get them by their wording; after pressing they chain."""
        from sake import schedule as S
        tasks = [{"id": "a", "anchor": "Moto", "offset": 0, "amounts": "stage", "name": "Moto: mix"},
                 {"id": "b", "anchor": "Moto", "offset": 0, "name": "Moto: also"},
                 {"id": "c", "anchor": "Hatsuzoe", "offset": 0, "name": "Hatsuzoe: add"},
                 {"id": "d", "anchor": "press", "offset": -5, "name": "Optional: add the remaining water"},
                 {"id": "e", "anchor": "press", "offset": 0, "name": "Pressing."},
                 {"id": "f", "anchor": "press", "offset": 3, "name": "Rack off the lees"},
                 {"id": "g", "anchor": "press", "offset": 10, "name": "Pasteurise at 63 °C"},
                 {"id": "h", "anchor": "press", "offset": 12, "name": "Taste"},
                 {"id": "i", "anchor": "press", "offset": 40, "name": "Bottle it, store cold"}]
        out = {t["id"]: t for t in S.suggest_actions(tasks, ["Moto", "Hatsuzoe"])}
        self.assertEqual([out[k]["action"] for k in "abcdefghi"],
                         ["addition", "", "addition", "", "press", "step:oribiki", "step:hiire", "", "step:bottling"])
        self.assertEqual([(out[k]["anchor"], out[k]["offset"]) for k in "fghi"],
                         [("press", 3), ("task:f", 7), ("task:g", 2), ("task:g", 30)])
        self.assertEqual(S.suggest_actions(list(out.values()), ["Moto"]), list(out.values()))   # once only
        mk = S.suggest_actions([{"id": "x", "anchor": "press", "offset": 0, "name": "Filtering: through a cloth"}],
                               ["Start"], "Filtering")
        self.assertEqual(mk[0]["action"], "press")

    def test_exports(self):
        import io, zipfile
        from sake import export as X, xlsx
        data = xlsx.write([("A/B", [["x", "y"], [1.5, "ä<&>"], [None, __import__("datetime").datetime(2026, 1, 2, 3, 4)]])])
        z = zipfile.ZipFile(io.BytesIO(data))
        self.assertIn("xl/worksheets/sheet1.xml", z.namelist())
        sheet = z.read("xl/worksheets/sheet1.xml").decode()
        self.assertIn("ä&lt;&amp;&gt;", sheet)
        self.assertIn('s="2"', sheet)                                     # the date cell
        self.assertIn('name="AB"', z.read("xl/workbook.xml").decode())   # "/" is not allowed
        p = self.plan()
        b = {"id": 7, "name": "261107", "plan": p, "amounts": P.compute(p), "settings": {}, "started": START}
        ics = X.ics(b, B.schedule(b, []), START)
        self.assertEqual(ics.count("BEGIN:VEVENT"), len(p["tasks"]))
        self.assertIn("SUMMARY:261107: Wash and soak the kakemai\\, steam it (45–60 min)\r\n", ics)
        self.assertEqual(X.ics(b, B.schedule(b, []), START + 20 * DAY).count("BEGIN:VEVENT"),
                         sum(1 for t in B.schedule(b, [])["tasks"] if t["day"] >= 20))
        self.assertTrue(all(len(line.encode()) <= 75 for line in ics.split("\r\n")))
        csv_text = X.measurements_csv({"rows": [{"ts": START, "day": 13.0, "moromi_day": 3.0, "data": {"brix": 14.9},
                                                  "sg": 1.0391, "baume": 5.43, "excluded": False, "note": ""}]})
        self.assertIn(";14,9;", csv_text)


class YieldAndCosts(unittest.TestCase):
    def test_planned_costs_from_the_inventory(self):
        b = batch_261107()
        r = B.production(b, [])
        y, c = r["yield"], r["costs"]
        self.assertEqual((y["basis"], y["expected"]["abv_source"]), ("plan", "plan"))
        self.assertAlmostEqual(y["expected"]["water_l"], 4.6375 * (17 / 16 - 1))
        self.assertEqual((c["total"], {x["source"] for x in c["lines"]}), (0, {"none"}))   # no inventory: no prices
        # the spreadsheet's prices as inventory items: rice the plan links, acid by name; water: the planned blend
        b["plan"]["links"].update(koji_rice="u-r", kakemai="u-r")
        b["plan"]["water"] = {"price_l": 0.29}
        items = [{"id": 1, "uid": "u-r", "name": "Yamada 60", "unit": "kg", "price": 4.78, "category": "rice", "lots": []},
                 {"id": 2, "uid": "u-a", "name": "Lactic acid 88 %", "unit": "g", "price": 35.9, "category": "chem",
                  "lots": []}]
        c = B.production(b, [], "CHF", inv={"items": I.price_index(items, START), "used": []})["costs"]
        ln = {x["name"]: x for x in c["lines"]}
        self.assertAlmostEqual(ln["Yamada 60"]["cost"], 3.5 * 4.78)
        self.assertAlmostEqual(ln["Water (planned blend)"]["cost"], 4.55 * 0.29)
        self.assertAlmostEqual(ln["Lactic acid 88 %"]["cost"], 2.2022 * 0.0359)
        self.assertEqual((ln["Yamada 60"]["source"], ln["Water (planned blend)"]["source"], ln["Lactic acid 88 %"]["source"]),
                         ("item", "blend", "item"))
        self.assertIsNone(ln["Dry yeast"]["cost"])                       # no item
        self.assertIn("Dry yeast", c["missing"])
        self.assertNotIn("Rice (dry)", ln)
        total = 3.5 * 4.78 + 4.55 * 0.29 + 2.2022 * 0.0359
        self.assertAlmostEqual(c["total"], total)
        self.assertAlmostEqual(c["estimated"], total)                    # nothing booked yet: all estimated
        self.assertEqual(c["currency"], "CHF")
        self.assertAlmostEqual(c["per_l_genshu"], c["total"] / 4.6375)
        # spreadsheet C22 with its 18 % genshu
        s = PR.summary(b["plan"], {"water_ml": 4550, "koji_g": 875, "kakemai_g": 2625, "rice_g": 3500}, 18, "x")
        self.assertAlmostEqual(s["expected"]["final_l"], 5.2171875)

    def test_pressing_and_dilution(self):
        b = batch_261107()
        b["plan"]["water"] = {"price_l": 0.29}                         # the dilution water: the planned blend
        evs = events_261107() + plan_additions(b["amounts"]) + [
            {"id": 400, "ts": START + 33 * DAY, "kind": "press", "note": "", "excluded": False,
             "data": {"volume_l": 3.0, "abv": 18.0, "kasu_g": 1800}},
            {"id": 401, "ts": START + 33.2 * DAY, "kind": "press", "note": "", "excluded": False,
             "data": {"volume_l": 1.2, "abv": 19.75}},
            {"id": 402, "ts": START + 34 * DAY, "kind": "dilution", "note": "", "excluded": False,
             "data": {"water_ml": 400, "target_abv": 16}}]
        a = B.analyze(b, evs)
        p, d = a["yield"]["pressed"], a["yield"]["dilution"]
        self.assertAlmostEqual(p["volume_l"], 4.2)
        self.assertAlmostEqual(p["abv"], 18.5)                         # volume-weighted
        self.assertAlmostEqual(p["yield_pct"], 4.2 / 9.275 * 100)
        self.assertAlmostEqual(p["l_per_kg_rice"], 1.2)
        self.assertAlmostEqual(p["kasu_pct"], 1800 / 3500 * 100)
        self.assertAlmostEqual(d["water_l"], 4.2 * (18.5 / 16 - 1))
        self.assertAlmostEqual(d["open_l"], 4.2 * (18.5 / 16 - 1) - 0.4)
        self.assertAlmostEqual(d["final_l"], 4.6)
        self.assertAlmostEqual(d["final_abv"], 18.5 * 4.2 / 4.6)
        c = a["costs"]
        self.assertEqual((c["volume_basis"], c["dilution_l"]), ("pressed", 0.4))
        self.assertAlmostEqual(c["per_l_bottled"], (c["total"] + 0.4 * 0.29) / 4.6)
        self.assertEqual(a["forecast"]["press"]["source"], "logged")
        self.assertAlmostEqual(a["forecast"]["press"]["day"], 33)
        self.assertEqual(a["warnings"], [])                             # fermentation warnings end
        press = [x for x in B.schedule(b, evs)["anchors"] if x["name"] == "Pressing"][0]
        self.assertEqual(press["source"], "logged")
        self.assertAlmostEqual(press["day"], 33)

    def test_event_and_price_checks(self):
        self.assertEqual(B.check_event("press", B.clean_data("press", {"abv": 18}), ""), "enter the volume pressed")
        self.assertEqual(B.check_event("dilution", B.clean_data("dilution", {}), ""), "enter the water added")
        self.assertEqual(B.clean_data("press", {"volume_l": "4.2", "abv": 140, "kasu_g": -3}),
                         {"volume_l": 4.2, "kasu_g": 0.0})
        p = C.list_items({"rice_kg": "x", "items": [{"name": " A ", "price": "2"}, {"name": "a", "price": 3}, {"price": 1}],
                          "fixed": [{"name": "Filter paper", "cost": "0,4"}]})        # a price list before schema 9
        self.assertEqual((p["rice_kg"], p["items"], p["water_l"], p["fixed"], p["currency"]),
                         (None, [{"name": "A", "price": 2.0}], None, [{"name": "Filter paper", "cost": 0.4}], "€"))
        self.assertNotIn("prices", B.clean_settings({"prices": {"currency": "CHF"}}))

    @unittest.skipIf(flask is None, "needs Flask")
    def test_yield_endpoints_and_consumables(self):
        import io
        import zipfile
        import brewing
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        brewing.init(tmp.name)
        app = flask.Flask(__name__)
        app.register_blueprint(brewing.bp)
        c = app.test_client()
        self.assertEqual(c.get("/api/brewing/prices").status_code, 404)           # no price list any more
        bid = c.post("/api/batches", json={"name": "x", "template_id": 1}).get_json()["id"]
        self.assertNotIn("prices", c.get(f"/api/batches/{bid}").get_json()["settings"])
        r = c.get(f"/api/batches/{bid}/yield").get_json()
        self.assertEqual((r["costs"]["currency"], r["costs"]["total"], r["costs"]["consumables"]), ("€", 0, []))
        # consumables: an item of category cons, booked from its lot before the start
        it = c.post("/api/inventory/items", json={"category": "cons", "name": "Filter paper", "data": {"kind": "filter"}}).get_json()
        self.assertEqual(it["unit"], "pcs")
        lot = c.post(f"/api/inventory/items/{it['id']}/lots", json={"code": "F1", "qty": 100, "price_total": 8}).get_json()["lots"][0]
        self.assertEqual(c.post(f"/api/batches/{bid}/events", json={"kind": "consume", "data": {"rows": []}}).status_code, 400)
        ev = c.post(f"/api/batches/{bid}/events", json={"kind": "consume", "note": "pressing",
                                                       "data": {"rows": [{"inv_lot": lot["id"], "qty": 5}]}}).get_json()
        stock = lambda: c.get(f"/api/inventory/items/{it['id']}").get_json()["state"]["stock"]
        self.assertEqual(stock(), 95)
        cs = c.get(f"/api/batches/{bid}/yield").get_json()["costs"]
        ln = next(x for x in cs["lines"] if x["consumable"])
        self.assertEqual((ln["name"], ln["source"], ln["estimate"]), ("Filter paper · lot F1", "lot", False))
        self.assertAlmostEqual(ln["cost"], 0.4)
        self.assertEqual([(r["name"], r["code"], r["unit"], r["qty"]) for r in cs["consumables"][0]["rows"]],
                         [("Filter paper", "F1", "pcs", 5.0)])
        self.assertAlmostEqual(cs["consumables"][0]["rows"][0]["cost"], 0.4)
        c.put(f"/api/batches/{bid}/events/{ev['id']}", json={"kind": "consume", "data": {"rows": [{"inv_lot": lot["id"], "qty": 2}]}})
        self.assertEqual(stock(), 98)
        x = c.get(f"/api/batches/{bid}/export.json").get_json()             # exported as an external lot number
        self.assertEqual(next(e for e in x["batches"][0]["events"] if e["kind"] == "consume")["data"]["rows"],
                         [{"lot_ref": "Filter paper · F1", "qty": 2.0}])
        c.delete(f"/api/batches/{bid}/events/{ev['id']}")
        self.assertEqual(stock(), 100)
        r = c.post(f"/api/batches/{bid}/events", json={"kind": "press", "data": {"volume_l": 4}})
        self.assertEqual(r.status_code, 409)                                       # not started
        c.post(f"/api/batches/{bid}/start", json={"ts": START})
        c.post(f"/api/batches/{bid}/events", json={"kind": "press", "ts": START + 30 * DAY,
                                                   "data": {"volume_l": 4, "abv": 18}})
        r = c.get(f"/api/batches/{bid}/yield").get_json()
        self.assertAlmostEqual(r["yield"]["dilution"]["water_l"], 0.5)
        z = zipfile.ZipFile(io.BytesIO(c.get(f"/api/batches/{bid}/export.xlsx").data))
        self.assertIn("Yield &amp; costs", z.read("xl/workbook.xml").decode())


if __name__ == "__main__":
    unittest.main()
