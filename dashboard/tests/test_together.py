"""Several people at once (brewing._conn, _stale, _save_batch): nothing gets
lost at the same moment, and a form opened before somebody else's change is
refused instead of replacing it."""

import json
import os
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from flask import Flask  # noqa: E402

import brewing  # noqa: E402

DAY = 86400
T0 = 1_750_000_000.0


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        brewing.init(self.dir.name)
        self.app = Flask(__name__)
        self.app.register_blueprint(brewing.bp)
        self.tid = self.call("GET", "/api/templates")[1][0]["id"]
        self.b = self.call("POST", "/api/batches", {"name": "A", "template_id": self.tid})[1]

    def tearDown(self):
        self.dir.cleanup()

    def call(self, method, path, body=None, seen=None):
        h = {} if seen is None else {"If-Match": json.dumps(seen)}
        r = self.app.test_client().open(path, method=method, json=body, headers=h)
        return r.status_code, r.get_json()

    def ok(self, *a, **k):
        code, j = self.call(*a, **k)
        self.assertEqual(code, 200, j)
        return j

    def refused(self, *a, **k):
        code, j = self.call(*a, **k)
        self.assertEqual((code, j.get("conflict")), (409, True), j)
        return j

    def together(self, *calls):
        go, out = threading.Barrier(len(calls)), [None] * len(calls)

        def run(i, c):
            go.wait()
            out[i] = self.call(*c)
        ts = [threading.Thread(target=run, args=(i, c)) for i, c in enumerate(calls)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        return out

    def path(self, tail=""):
        return f"/api/batches/{self.b['id']}{tail}"

    def start(self):
        self.ok("POST", self.path("/start"), {"ts": T0})


class SameMoment(Base):
    def test_two_changes_both_stay(self):
        for k in range(10):
            out = self.together(("PUT", self.path(), {"name": f"N{k}"}),
                                ("PUT", self.path(), {"settings": {"tracker": f"t{k}"}}))
            self.assertEqual([x[0] for x in out], [200, 200])
            b = self.ok("GET", self.path())
            self.assertEqual((b["name"], b["settings"]["tracker"]), (f"N{k}", f"t{k}"))

    def test_started_once(self):
        out = self.together(*[("POST", self.path("/start"), {"ts": T0})] * 3)
        self.assertEqual(sorted(x[0] for x in out), [200, 409, 409])

    def test_counted_once(self):
        it = self.ok("POST", "/api/inventory/items", {"category": "cons", "name": "Filter", "unit": "pcs"})
        lot = self.ok("POST", f"/api/inventory/items/{it['id']}/lots", {"qty": 100})["lots"][0]["id"]
        for want in range(90, 80, -1):
            self.together(*[("POST", f"/api/inventory/lots/{lot}/moves", {"kind": "count", "counted": want})] * 2)
            self.assertEqual(self.ok("GET", f"/api/inventory/items/{it['id']}")["state"]["stock"], want)


class OlderForm(Base):
    def test_records(self):
        """Each kind of record: the second save with the state before the first one is refused."""
        item = self.ok("POST", "/api/inventory/items", {"category": "cons", "name": "Filter", "unit": "pcs"})
        lot = self.ok("POST", f"/api/inventory/items/{item['id']}/lots", {"qty": 5})["lots"][0]
        partner = self.ok("POST", "/api/partners", {"name": "P", "roles": ["supplier"]})
        partner = next(p for p in self.ok("GET", "/api/partners") if p["id"] == partner["id"])
        sake = self.ok("POST", "/api/sensory/sakes", {"name": "S"})["sake"]
        prof = self.ok("POST", "/api/water/profiles", {"name": "W", "from": "okuda2022"})
        ref = self.ok("POST", "/api/references", {"name": "R", "points": [{"mday": 1, "baume": 8}]})
        run = self.ok("POST", "/api/lab/records", {"kind": "pasteurisation", "name": "x", "data": {
            "mode": "phases", "phases": [{"t_start": 65, "hold": 10}]}})
        for path, seen, body in (
                (f"/api/templates/{self.tid}", self.ok("GET", f"/api/templates/{self.tid}")["updated"], {"name": "T2"}),
                (f"/api/inventory/items/{item['id']}", item["updated"], {"note": "n"}),
                (f"/api/inventory/lots/{lot['id']}", lot["updated"], {"code": "n"}),
                (f"/api/partners/{partner['id']}", partner["updated"], {"name": "P", "note": "n"}),
                (f"/api/sensory/sakes/{sake['id']}", sake["updated"], {"name": "S", "note": "n"}),
                (f"/api/water/profiles/{prof['id']}", prof["updated"], {"note": "n"}),
                (f"/api/references/{ref['id']}", ref["updated"], {"note": "n"}),
                (f"/api/lab/records/{run['id']}", run["updated"], {"note": "n"}),
                ("/api/brewing/instruments", self.ok("GET", "/api/brewing/instruments")["updated"], {"tares": []}),
                ("/api/inventory/settings", self.ok("GET", "/api/inventory/settings")["updated"], {"warn_days": 9})):
            with self.subTest(path):
                self.ok("PUT", path, body, seen=seen)
                self.refused("PUT", path, body, seen=seen)
                self.ok("PUT", path, body)                    # without the header (API, "Save mine") it goes through

    def test_entries(self):
        self.start()
        e = self.ok("POST", self.path("/events"), {"kind": "measurement", "ts": T0 + 9 * DAY, "data": {"brix": 12, "sg": 1.03}})
        p = self.path(f"/events/{e['id']}")
        first = self.ok("PUT", p, {"data": {"brix": 12, "sg": 1.03, "temp_c": 11}}, seen=e["updated"])
        j = self.refused("PUT", p, {"data": {"brix": 12.5, "sg": 1.03}}, seen=e["updated"])
        self.assertIn("changed by", j["error"])
        self.assertEqual(self.ok("GET", self.path("/events"))[0]["data"]["temp_c"], 11)
        self.ok("PUT", p, {"data": {"brix": 12.5, "sg": 1.03}}, seen=first["updated"])

    def test_tastings(self):
        s = self.ok("POST", "/api/sensory/sakes", {"name": "S"})["sake"]["id"]
        t = self.ok("POST", f"/api/sensory/sakes/{s}/tastings", {"data": {"rating": 7}})["tastings"]["rows"][0]
        p = f"/api/sensory/sakes/{s}/tastings/{t['id']}"
        self.ok("PUT", p, {"data": {"rating": 8}}, seen=t["updated"])
        self.refused("PUT", p, {"data": {"rating": 6}}, seen=t["updated"])

    def test_the_analysis_names_the_state_of_each_entry(self):
        self.start()
        data = {"measurement": {"brix": 12, "sg": 1.03}, "note": {}, "tasting": {"rating": 7},
                "addition": {"stage": "Hatsuzoe", "water_ml": 500}, "press": {"volume_l": 3},
                "analysis": {"smv": 2}, "step": {"step": "filtration"}, "dilution": {"water_ml": 100},
                "rice": {"kind": "kake", "name": "K", "input_g": 1000}}
        ids = {}
        for i, (kind, d) in enumerate(data.items()):
            r = self.ok("POST", self.path("/events"), {"kind": kind, "ts": T0 + (i + 1) * DAY, "note": "n", "data": d})
            ids[r["id"]] = (kind, r["updated"])
        found = {}

        def walk(x):
            if isinstance(x, dict):
                if isinstance(x.get("id"), int) and "updated" in x:
                    found[x["id"]] = x["updated"]
                [walk(v) for v in x.values()]
            elif isinstance(x, list):
                [walk(v) for v in x]
        walk(self.ok("GET", self.path("/analysis")))
        self.assertEqual({k: v[1] for k, v in ids.items()}, found)


class BatchParts(Base):
    def test_same_part(self):
        x, y = dict(self.b["plan"], koji_pct=30), dict(self.b["plan"], water_pct=150)
        self.ok("PUT", self.path(), {"plan": x}, seen=self.b["rev"])
        self.refused("PUT", self.path(), {"plan": y}, seen=self.b["rev"])
        self.assertEqual(self.ok("GET", self.path())["plan"]["koji_pct"], 30)

    def test_the_same_value_is_no_conflict(self):
        x = dict(self.b["plan"], koji_pct=30)
        self.ok("PUT", self.path(), {"plan": x}, seen=self.b["rev"])
        self.ok("PUT", self.path(), {"plan": x}, seen=self.b["rev"])

    def test_different_parts(self):
        rev = self.b["rev"]
        self.ok("PUT", self.path("/rice"), {"rice": {"steamed": 44}}, seen=rev)
        self.ok("PUT", self.path(), {"settings": {"brix_offset": 0.2}}, seen=rev)
        b = self.ok("PUT", self.path(), {"settings": {"abv_offset": 0.3}}, seen=rev)
        self.assertEqual((b["settings"]["brix_offset"], b["settings"]["abv_offset"]), (0.2, 0.3))

    def test_a_part_not_shown_yet_stays_refused(self):
        """Saving one part must not make the page believe it knows the others."""
        rev = self.b["rev"]
        self.ok("PUT", self.path("/rice"), {"rice": {"steamed": 44}}, seen=rev)               # somebody else
        mine = self.ok("PUT", self.path(), {"name": "B"}, seen=rev)["rev"]
        self.refused("PUT", self.path("/rice"), {"rice": {"steamed": 40}}, seen=mine)

    def test_own_change_that_moves_the_tasks(self):
        """A renamed stage renames the tasks' anchors: the next save of the tasks is no conflict."""
        plan = json.loads(json.dumps(self.b["plan"]))
        plan["stages"][1]["name"] = "Hatsu"
        b = self.ok("PUT", self.path(), {"plan": plan}, seen=self.b["rev"])
        self.assertNotEqual(b["rev"]["tasks"], self.b["rev"]["tasks"])
        self.ok("PUT", self.path("/tasks"), {"tasks": b["plan"]["tasks"][:-1]}, seen=b["rev"])


if __name__ == "__main__":
    unittest.main()
