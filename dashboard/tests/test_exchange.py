"""Tests for the exchange files of brewing.py: export of templates and
batches, import into another database (new ids, links remapped, log copies
as snapshots), a second import as a copy, the trial run, files that cannot
be imported."""

import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

try:
    import flask
except ImportError:                 # these tests need Flask
    flask = None

H = 3600.0
RUN = {"t0": 1_000_000.0, "t1": 1_000_000.0 + 45 * H, "ongoing": False, "steps": []}
SERIES = [(RUN["t0"] + i * H, 30.0 + i, 28.0, 88.0, 0.5) for i in range(46)]
START = RUN["t1"] + 2 * 86400


@unittest.skipIf(flask is None, "Flask not installed")
class Exchange(unittest.TestCase):
    def setUp(self):
        import brewing
        self.br = brewing
        self.a, self.b = tempfile.TemporaryDirectory(), tempfile.TemporaryDirectory()
        app = flask.Flask(__name__)
        app.register_blueprint(brewing.bp)
        self.c = app.test_client()
        self.source()

    def tearDown(self):
        self.a.cleanup()
        self.b.cleanup()

    def source(self):
        """The sending dashboard: tracker and fermenter log."""
        self.br.init(self.a.name, temps=lambda dev, t0, t1: [(t0 + i * H, 14.0 + i / 10) for i in range(5)],
                     runs=lambda: [dict(RUN)], devices=lambda: ["moromi"],
                     series=lambda t0, t1: ([p for p in SERIES if t0 <= p[0] <= t1], [{"ts": RUN["t0"], "name": "Toko"}]))

    def target(self):
        """The receiving dashboard: its own (empty) logs."""
        self.br.init(self.b.name, temps=lambda dev, t0, t1: [], runs=lambda: [], devices=lambda: [],
                     series=lambda t0, t1: ([], []))

    def ok(self, r, code=200):
        self.assertEqual(r.status_code, code, r.get_json())
        return r.get_json()

    def make_batch(self):
        c = self.c
        ref = self.ok(c.post("/api/references", json={"name": "Ref A", "points": [
            {"day": 1, "baume": 8}, {"day": 10, "baume": 1}]}))
        t = c.get("/api/templates/1").get_json()
        self.ok(c.put("/api/templates/1", json={"plan": {**t["plan"], "reference": ref["id"]}}))
        bid = self.ok(c.post("/api/batches", json={"name": "261107", "template_id": 1}))["id"]
        self.ok(c.put(f"/api/batches/{bid}", json={"settings": {"tracker": "moromi"}}))
        koji = self.ok(c.post(f"/api/batches/{bid}/events", json={"ts": RUN["t0"] - 7 * H, "kind": "rice", "data": {
            "kind": "koji", "name": "Koji 1", "input_g": 500, "run": {"t0": RUN["t0"], "t1": RUN["t1"]}}}))
        kake = self.ok(c.post(f"/api/batches/{bid}/events", json={"ts": START - H, "kind": "rice", "data": {
            "kind": "kakemai", "name": "Tome", "input_g": 1000, "soak_h": 4.2}}))
        self.ok(c.post(f"/api/batches/{bid}/start", json={"ts": START}))
        stage = c.get(f"/api/batches/{bid}").get_json()["plan"]["stages"][0]["name"]
        self.ok(c.post(f"/api/batches/{bid}/events", json={"ts": START + H, "kind": "addition", "data": {
            "stage": stage, "water_ml": 500, "kakemai_g": 300, "kakemai_lot": kake["id"], "koji_lot": koji["id"]}}))
        self.ok(c.post(f"/api/batches/{bid}/events", json={"ts": START + 86400, "kind": "measurement",
                                                           "data": {"brix": 14.2, "sg": 1.035, "temp_c": 12}, "note": "smells good"}))
        self.ok(c.post(f"/api/batches/{bid}/finish", json={"ts": START + 30 * 86400}))
        return bid

    def test_batch_round_trip_into_another_dashboard(self):
        bid = self.make_batch()
        src = self.c.get(f"/api/batches/{bid}").get_json()
        r = self.c.get(f"/api/batches/{bid}/export.json")
        self.assertIn("attachment; filename=261107.fermenti.json", r.headers["Content-Disposition"])
        x = r.get_json()
        self.assertEqual((x["format"], x["version"], len(x["batches"]), len(x["references"])),
                         ("fermenti-exchange", 1, 1, 1))
        xb = x["batches"][0]
        self.assertEqual(xb["plan"]["reference"], x["references"][0]["uid"])
        uids = {e["data"].get("name"): e["uid"] for e in xb["events"] if e["kind"] == "rice"}
        add = next(e for e in xb["events"] if e["kind"] == "addition")
        self.assertEqual((add["data"]["kakemai_lot"], add["data"]["koji_lot"]), (uids["Tome"], uids["Koji 1"]))
        self.assertEqual((xb["logs"]["tracker"]["device"], len(xb["logs"]["tracker"]["temps"])), ("moromi", 5))
        self.assertEqual(len(xb["logs"]["koji"][uids["Koji 1"]]["series"]), 46)

        self.target()
        dry = self.ok(self.c.post("/api/import?dry=1", json=x))
        b = dry["batches"][0]
        self.assertEqual((dry["dry"], b["name"], b["status"], b["events"], b["tracker_temps"], b["koji_runs"]),
                         (True, "261107", "finished", 4, 5, 1))
        self.assertEqual(dry["references"][0]["existing"], False)
        self.assertEqual(self.c.get("/api/batches").get_json(), [])              # the trial run wrote nothing
        self.assertEqual(self.c.get("/api/references").get_json(), [])
        res = self.ok(self.c.post("/api/import", json=x))
        nid = res["batches"][0]["id"]
        nb = self.c.get(f"/api/batches/{nid}").get_json()
        self.assertEqual((nb["uid"], nb["name"], nb["status"], nb["started"], nb["finished"]),
                         (src["uid"], "261107", "finished", src["started"], src["finished"]))
        self.assertEqual((nb["settings"]["tracker"], nb["template_id"]), ("", None))   # not here
        self.assertEqual(nb["amounts"], src["amounts"])                                   # frozen at the start
        refs = self.c.get("/api/references").get_json()
        self.assertEqual((refs[0]["name"], nb["plan"]["reference"]), ("Ref A", refs[0]["id"]))
        evs = self.c.get(f"/api/batches/{nid}/events").get_json()
        lots = {e["data"]["name"]: e["id"] for e in evs if e["kind"] == "rice"}
        add = next(e for e in evs if e["kind"] == "addition")
        self.assertEqual((add["data"]["kakemai_lot"], add["data"]["koji_lot"]), (lots["Tome"], lots["Koji 1"]))
        self.assertEqual(next(e for e in evs if e["kind"] == "measurement")["note"], "smells good")
        # the log copies: tracker temperatures in the analysis, the koji run
        an = self.c.get(f"/api/batches/{nid}/analysis").get_json()
        self.assertEqual((an["temp_source"], len(an["temps"]), an["temps"][0][1]), ("tracker", 5, 14.0))
        k = self.c.get(f"/api/batches/{nid}/koji").get_json()
        run = k["lots"][0]["run"]
        self.assertEqual((run["imported"], run["stats"]["hours"], len(run["series"]), run["steps"][0]["name"]),
                         (True, 45.0, 46, "Toko"))
        self.assertEqual(self.c.get("/api/brewing/links").get_json()["koji"], [])   # claims no run of this log
        # exported again from here: the same logs
        y = self.c.get(f"/api/batches/{nid}/export.json").get_json()["batches"][0]
        self.assertEqual(y["logs"]["tracker"], xb["logs"]["tracker"])
        self.assertEqual(list(y["logs"]["koji"].values()), list(xb["logs"]["koji"].values()))
        # a tracker chosen here logs on after the copy
        self.br.TEMPS = lambda dev, t0, t1: [(t0 + 60, 13.0)]
        self.ok(self.c.post(f"/api/batches/{nid}/reopen"))
        self.ok(self.c.put(f"/api/batches/{nid}", json={"settings": {"tracker": "here"}}))
        an = self.c.get(f"/api/batches/{nid}/analysis").get_json()
        self.assertEqual((len(an["temps"]), an["temps"][-1][1]), (6, 13.0))
        self.assertGreater(an["temps"][-1][0], an["temps"][-2][0])

    def test_koji_run_in_the_analysis(self):
        """The key figures of a koji lot's run are quantities of the analysis: from the log, and from the copy
        an imported batch brought along."""
        bid = self.make_batch()
        v = self.ok(self.c.get(f"/api/analysis/variables?ids={bid}"))
        self.assertEqual((v["values"]["kr_hours"][str(bid)], v["values"]["kr_core_max"][str(bid)]), (45.0, 75.0))
        self.assertEqual(v["values"]["kake_soak_h"][str(bid)], 4.2)
        x = self.c.get(f"/api/batches/{bid}/export.json").get_json()
        self.target()
        nid = self.ok(self.c.post("/api/import", json=x))["batches"][0]["id"]
        v = self.ok(self.c.get(f"/api/analysis/variables?ids={nid}"))
        self.assertEqual((v["values"]["kr_hours"][str(nid)], v["values"]["kr_core_max"][str(nid)]), (45.0, 75.0))

    def test_second_import_is_a_copy(self):
        self.make_batch()
        x = self.c.get("/api/templates/1/export.json").get_json()
        self.assertEqual((len(x["templates"]), len(x["references"]), x["batches"]), (1, 1, []))
        res = self.ok(self.c.post("/api/import", json=x))
        t = res["templates"][0]
        self.assertEqual((t["name"], t["from"]), ("Sokujo standard (2)", "Sokujo standard"))
        self.assertEqual(res["references"], [{"id": 1, "name": "Ref A", "existing": True}])
        new = self.c.get(f"/api/templates/{t['id']}").get_json()
        self.assertNotEqual(new["uid"], x["templates"][0]["uid"])
        self.assertEqual(new["plan"]["reference"], 1)
        b = self.c.get("/api/batches/1/export.json").get_json()
        res = self.ok(self.c.post("/api/import", json=b))
        self.assertEqual(res["batches"][0]["name"], "261107 (2)")
        self.assertEqual(len(self.c.get("/api/references").get_json()), 1)
        # all templates; ?ids
        self.assertEqual(len(self.c.get("/api/templates/export.json").get_json()["templates"]), 2)
        self.assertEqual(len(self.c.get("/api/templates/export.json?ids=1").get_json()["templates"]), 1)
        self.assertEqual(self.c.get("/api/templates/export.json?ids=x").status_code, 400)
        self.assertEqual(self.c.get("/api/templates/99/export.json").status_code, 404)

    def test_older_files_are_converted(self):
        """Files from before schema 10 (tasks without actions) and 11 (pressing and the steps after it as
        anchors): converted as the migrations do; a batch's anchors moved by hand follow."""
        bid = self.make_batch()
        x = self.c.get("/api/templates/1/export.json").get_json()
        plan = x["templates"][0]["plan"]
        plan["stages"] = [s for s in plan["stages"] if any(s[k] for k in ("rice_pct", "koji_pct", "water_pct"))]
        plan["schedule"] = {"press_after_tome": 22}
        plan["process"]["end_name"] = "Joso"
        plan["tasks"] = [{"id": "a", "anchor": "Tomezoe", "offset": 0, "amounts": "stage", "name": "Tomezoe: add"},
                         {"id": "b", "anchor": "press", "offset": -2, "name": "Cold crash"},
                         {"id": "c", "anchor": "press", "offset": 0, "name": "Joso: press it"},
                         {"id": "d", "anchor": "press", "offset": 14, "name": "Pasteurisation 1"},
                         {"id": "e", "anchor": "press", "offset": 56, "name": "Bottling"}]
        old = json.loads(json.dumps(plan))
        res = self.ok(self.c.post("/api/import", json=x))
        p = self.c.get(f"/api/templates/{res['templates'][0]['id']}").get_json()["plan"]
        tasks = {t["id"]: t for t in p["tasks"]}
        self.assertEqual([(tasks[k]["action"], tasks[k]["anchor"], tasks[k]["offset"]) for k in "abcde"],
                         [("addition", "Tomezoe", 0), ("", "Joso", -2), ("press", "Joso", 0),
                          ("step:hiire", "Pasteurisation", 0), ("step:bottling", "Bottling", 0)])
        self.assertEqual([(s["name"], s["day"]) for s in p["stages"]][-3:],
                         [("Joso", 33), ("Pasteurisation", 47), ("Bottling", 89)])
        self.assertFalse("schedule" in p or "end_name" in p["process"])
        # a file with actions keeps them; without a pressing task the plan gets one
        plan["tasks"] = [{"id": "a", "anchor": "press", "offset": 3, "name": "Bottle", "action": ""}]
        res = self.ok(self.c.post("/api/import", json=x))
        t = self.c.get(f"/api/templates/{res['templates'][0]['id']}").get_json()["plan"]["tasks"]
        self.assertEqual([(x_["action"], x_["anchor"], x_["offset"]) for x_ in t], [("", "Joso", 3), ("press", "Joso", 0)])
        # a batch moved its pressing by hand
        y = self.c.get(f"/api/batches/{bid}/export.json").get_json()
        y["batches"][0]["plan"] = old
        y["batches"][0]["settings"]["moves"] = {"press": START + 30 * 86400, "Tomezoe": START + 12 * 86400}
        res = self.ok(self.c.post("/api/import", json=y))
        b = self.c.get(f"/api/batches/{res['batches'][0]['id']}").get_json()
        self.assertEqual(b["settings"]["moves"], {"Joso": START + 30 * 86400, "Tomezoe": START + 12 * 86400})
        # before schema 12: the yeast block and additions "added at" a stage; frozen amounts with the yeast apart
        z = self.c.get(f"/api/batches/{bid}/export.json").get_json()
        zb = z["batches"][0]
        zb["plan"]["additions"] = [{"name": "Acid", "dose": 1, "basis": "water_total", "unit": "g", "stage": "Hatsuzoe"}]
        zb["plan"]["yeast"] = {"factor": 4, "cells_per_g": 1e10, "stage": "Moto"}
        zb["plan"]["tasks"] = [t for t in zb["plan"]["tasks"] if not t["amounts"].startswith("add:")]
        zb["frozen"]["additions"] = [{"name": "Acid", "amount": 4.6, "stage": "Hatsuzoe"}]
        zb["frozen"]["yeast"] = {"cells": 4.2e10, "dry_g": 4.2}
        res = self.ok(self.c.post("/api/import", json=z))
        b = self.c.get(f"/api/batches/{res['batches'][0]['id']}").get_json()
        self.assertEqual([(a["id"], a["name"], a["amount"]) for a in b["amounts"]["additions"]],
                         [("a1", "Acid", 4.6), ("yeast", "Dry yeast", 4.2)])
        rows = {t["amounts"]: t["anchor"] for t in b["plan"]["tasks"] if t["amounts"].startswith("add:")}
        self.assertEqual(rows, {"add:a1": "Hatsuzoe", "add:yeast": "Moto"})

    def test_files_that_cannot_be_imported(self):
        x = self.c.get("/api/templates/export.json").get_json()
        err = lambda body, code=400: self.ok(self.c.post("/api/import", data=body if isinstance(body, str)
                                                         else json.dumps(body)), code)["error"]
        self.assertIn("not a JSON file", err("{nope"))
        self.assertIn("not an exchange file", err({"templates": []}))
        self.assertIn("update the dashboard", err({**x, "version": 2}))
        self.assertIn("no templates or batches", err({**x, "templates": []}))
        self.assertIn("a list expected", err({**x, "batches": {}}))
        running = {"name": "b", "status": "running", "plan": {}, "events": []}
        self.assertIn("without a start time", err({**x, "batches": [running]}))
        planned = {"name": "b", "status": "planned", "plan": {},
                   "events": [{"ts": 5, "kind": "measurement", "data": {"brix": 12}}]}
        self.assertIn("planned, but with measurement", err({**x, "batches": [planned]}))
        self.assertIn("unknown kind", err({**x, "batches": [{**planned, "events": [{"ts": 5, "kind": "x"}]}]}))
        self.assertIn("no time", err({**x, "batches": [{**planned, "events": [{"kind": "note", "note": "a"}]}]}))
        # all or nothing: the valid template of such a file is not created either
        self.assertEqual(len(self.c.get("/api/templates").get_json()), 1)


if __name__ == "__main__":
    unittest.main()
