"""Input no page could work with (guard.py): refused with a sentence, nothing
half stored, errors as JSON; a sensor always gets its answer."""

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from flask import Flask  # noqa: E402

import brewing  # noqa: E402
import guard  # noqa: E402
import setpoints as SP  # noqa: E402
from sake import analysis as A  # noqa: E402
from sake.numeric import xround  # noqa: E402

DASH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
T0 = 1_750_000_000


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        brewing.init(self.dir.name)
        self.app = Flask(__name__)
        guard.init(self.app)
        self.app.register_blueprint(brewing.bp)
        self.app.add_url_rule("/api/broken", "broken", lambda: 1 / 0)
        self.app.add_url_rule("/api/half", "half", self.half, methods=["POST"])
        self.b = self.call("POST", "/api/batches", {"name": "A"})[1]["id"]
        self.call("POST", f"/api/batches/{self.b}/start", {"ts": T0})

    @staticmethod
    def half():
        """Writes, then refuses."""
        with brewing._conn() as c:
            brewing._insert(c, "templates", name="half", plan="{}")
            return brewing._err("no")

    def call(self, method, path, body=None, raw=None):
        r = self.app.test_client().open(path, method=method, data=raw if raw is not None else None if body is None else json.dumps(body))
        return r.status_code, r.get_json()

    def event(self, kind="measurement", ts=T0 + 86400, **data):
        return self.call("POST", f"/api/batches/{self.b}/events", {"kind": kind, "ts": ts, "data": data})

    def refused(self, answer, text, code=400):
        self.assertEqual(answer[0], code, answer)
        self.assertIn(text, answer[1]["error"])


class Input(Base):
    def test_numbers(self):
        self.refused(self.event(brix=float("nan")), "not a number")
        self.refused(self.event(brix=float("inf")), "not a number")
        self.refused(self.event(brix=1e300), "brix: the number is too large")
        self.refused(self.event(acidity=10 ** 30), "acidity: the number is too large")
        self.assertEqual(self.event(brix=14.2)[0], 200)

    def test_dates(self):
        for ts in (1e11, -5, "1e11"):
            self.refused(self.event(ts=ts, brix=14), "ts: the date is out of range")

    def test_body(self):
        for raw in ("3", '"x"', "[]", "[1]"):
            self.refused(self.call("POST", "/api/batches", raw=raw), "must be a JSON object")
        self.refused(self.call("POST", "/api/batches", raw="{"), "not valid JSON")
        self.refused(self.call("POST", "/api/batches", raw="[" * 100_000), "")
        self.refused(self.call("PUT", "/api/brewing/instruments", {"tares": json.loads("[" * 60 + "]" * 60)}), "nested too deeply")

    def test_addresses(self):
        big = "9" * 25
        self.refused(self.call("GET", f"/api/batches/{big}"), "not found", 404)
        self.refused(self.call("GET", f"/api/analysis?ids={big}"), "too large")
        self.refused(self.call("GET", "/api/no-such-thing"), "not found", 404)
        self.refused(self.call("DELETE", "/api/batches"), "not possible", 405)

    def test_wrong_kind_of_value(self):
        self.refused(self.call("POST", "/api/batches", {"name": "B", "template_id": ["a"]}), "no such template", 404)
        self.refused(self.event("step", step={"a": 1}), "name the step")
        self.refused(self.call("POST", "/api/inventory/items", {"name": "x", "category": {}}), "unknown category")
        for body in ({"flasks": True}, {"tares": 5}):
            self.assertEqual(self.call("PUT", "/api/brewing/instruments", body)[0], 200)

    def test_an_error_of_the_server_is_json(self):
        self.app.logger.disabled = True
        self.refused(self.call("GET", "/api/broken"), "ran into an error", 500)

    def test_a_refusal_keeps_nothing(self):
        self.refused(self.call("POST", "/api/half", {}), "no")
        self.assertNotIn("half", [t["name"] for t in self.call("GET", "/api/templates")[1]])


class Plans(Base):
    """A plan of the wrong shape (an import, a script) is refused; completed from the defaults it would be another plan."""

    def test_shape(self):
        for plan, text in (("x", "plan: an object"), ({"stages": "abc"}, "plan.stages: a list"), ({"stages": [["Moto"]]}, "plan.stages: a list"),
                           ({"yield": 3}, "plan.yield: an object"), ({"additions": True}, "plan.additions: a list")):
            with self.subTest(plan=plan):
                self.refused(self.call("POST", "/api/templates", {"name": "x", "plan": plan}), text)
                self.refused(self.call("PUT", f"/api/batches/{self.b}", {"plan": plan}), text)
                self.refused(self.call("POST", "/api/sake/calc", {"plan": plan}), text)
        self.refused(self.call("PUT", f"/api/batches/{self.b}/rice", {"rice": "x"}), "plan.rice: an object")
        self.refused(self.call("PUT", f"/api/batches/{self.b}/tasks", {"tasks": 5}), "plan.tasks: a list")
        self.assertEqual(self.call("POST", "/api/templates", {"name": "x", "plan": {"koji_pct": 22}})[0], 200)

    def test_import_names_the_part(self):
        d = json.loads(self.app.test_client().get(f"/api/batches/{self.b}/export.json").get_data())
        d["batches"][0]["plan"]["stages"] = "none"
        self.refused(self.call("POST", "/api/import?dry=1", d), "batches[0] A: plan.stages: a list of objects")
        self.refused(self.call("POST", "/api/import", {**d, "batches": "x"}), "a list expected")

    def test_text_that_is_no_number(self):
        p = brewing.P.normalize({"koji_pct": "nan", "water_pct": "1e999", "stages": [{"name": "Moto", "day": "inf", "rice_pct": 5}, 7], "rice": 3})
        self.assertEqual((p["koji_pct"], p["water_pct"]), (brewing.P.DEFAULT_PLAN["koji_pct"], brewing.P.DEFAULT_PLAN["water_pct"]))
        self.assertEqual([(s["name"], s["day"]) for s in p["stages"]][:1], [("Moto", 0.0)])
        json.dumps(p, allow_nan=False)


class Readings(Base):
    def test_slips(self):
        self.refused(self.event(sg=0), "SG is out of range")
        self.refused(self.event(sg=1039), "SG is out of range")
        self.refused(self.event(brix=142), "Brix reading is out of range")
        self.refused(self.event(brix=14, temp_c=1200), "temperature is out of range")
        self.refused(self.event(flask_empty_g=16.8, flask_water_g=27.1, flask_sample_g=16.8), "weighings do not fit")
        self.refused(self.event(flask_empty_g=27.1, flask_water_g=16.8, flask_sample_g=28), "weighings do not fit")
        self.assertEqual(self.event(flask_empty_g=16.8, flask_water_g=27.1, flask_sample_g=27.5)[0], 200)

    def test_stored_before_the_check(self):
        """A database of an older version may hold them: the pages load, the reading counts as missing."""
        with brewing._conn() as c:
            for i, d in enumerate(({"sg": 0}, {"sg": 1e200, "brix": 1e200}, {"flask_empty_g": 1, "flask_water_g": 2, "flask_sample_g": 1},
                                   {"brix": 14, "sg": 1.04})):
                brewing._insert(c, "batch_events", batch_id=self.b, ts=T0 + 86400 * (i + 1), kind="measurement", data=json.dumps(d), note="", excluded=0)
        code, a = self.call("GET", f"/api/batches/{self.b}/analysis")
        self.assertEqual(code, 200)
        self.assertEqual([r["sg"] for r in a["rows"]], [None, None, None, 1.04])
        self.assertEqual(self.call("GET", f"/api/analysis?ids={self.b}")[0], 200)

    def test_rounding_a_huge_number(self):
        self.assertEqual(xround(1e40, 2), 1e40)
        self.assertIsNone(A.Measurement.of(0, {"sg": 0}).specific_gravity())


class Devices(unittest.TestCase):
    """The real server in a process of its own: its module starts everything."""

    def test_a_sensor_gets_its_answer(self):
        code = """
import json, server
c = server.app.test_client()
out = {}
for name, raw in (("nan", '{"id": "t", "temp": NaN}'), ("text", '{"id": "t", "temp": "1e999"}'), ("list", "[1]"), ("broken", "{"), ("good", '{"id": "t", "temp": 12.5}')):
    out[name] = c.post("/api/track", data=raw).status_code
out["poll"] = [c.post("/api/poll", data=x).status_code for x in ('{"chamber": NaN, "fan1": "1e999"}', "3", "", '{"chamber": 30.5}')]
c.post("/api/poll", json={"core": 30.1, "fan1": 40, "fan": "RT-", "heater": True})
c.post("/api/poll", json={"core": 30.2, "fan": "<img src=x>"})
out["fan"] = [r["fan"] for r in c.get("/api/log").get_json()][-2:]
for x in ("track", "track/ping"): c.post("/api/" + x, json={"id": "<b>'t2\\"</b>", "power": "<i>", "temp": 11})
out["devices"] = c.get("/api/track/devices").get_json()
out["manual"] = [(r.status_code, r.get_json().get("error") or r.get_json()["target"]) for r in (c.post("/api/manual", json=b) for b in
    ({"target": 31.5}, {"target": 295}, {"target": "x"}, {"target": None, "unknown": 1}, {"target": ""}))]
out["profile"] = [(r.status_code, r.get_json().get("error")) for r in (c.post("/api/profile", json={"points": b}) for b in
    ([{"t": 0, "name": "A", "setpoints": {"target": 30}}], [{"t": 0}, {"t": -5}], [{"t": 0, "setpoints": {"rh_upper": 300}}], "x", [3]))]
out["points"] = c.get("/api/profile").get_json()["points"]
out["library"] = [c.post("/api/profiles/p", json={"points": b}).status_code for b in ([], [{"t": 0, "setpoints": {"target": 900}}])]
out["latest"] = c.get("/api/track/latest").get_data(as_text=True)
out["log"] = c.get("/api/log").get_data(as_text=True)
out["since"] = [c.get("/api/events?since=abc").status_code, c.get("/api/track/log?since=").status_code]
print("RESULT" + json.dumps(out))
"""
        with tempfile.TemporaryDirectory() as d:
            r = subprocess.run([sys.executable, "-c", code], cwd=DASH, env={**os.environ, "FMCFF_DATA": d}, capture_output=True, text=True, timeout=60)
        self.assertIn("RESULT", r.stdout, r.stderr)
        o = json.loads(r.stdout.split("RESULT")[1])
        self.assertEqual({k: o[k] for k in ("nan", "text", "list", "broken", "good")}, dict.fromkeys(("nan", "text", "list", "broken", "good"), 200))
        self.assertEqual(o["poll"], [200] * 4)
        self.assertEqual(o["since"], [400, 200])
        self.assertEqual(o["fan"], ["RT-", "img src=x"])                       # a text: which control runs the fans
        self.assertEqual(sorted(o["devices"]), ["bt2/b", "t", "tracker"])            # nothing a page could take for markup
        self.assertEqual(o["manual"], [[200, 31.5], [400, "Target T: 0 to 80 °C"], [400, "Target T: 0 to 80 °C"], [200, 31.5], [200, 31.5]])
        self.assertEqual([p[0] for p in o["profile"]], [200, 400, 400, 400, 400])
        self.assertEqual(o["profile"][1][1], "Step 2: time from 0 to 2160 h")
        self.assertEqual(o["profile"][2][1], "Step 1: RH high: 0 to 100 %")
        self.assertEqual(o["points"], [{"t": 0, "name": "A", "setpoints": {"target": 30}}])
        self.assertEqual(o["library"], [200, 400])
        for k in ("latest", "log"):
            self.assertNotIn("NaN", o[k])
            self.assertNotIn("Infinity", o[k])


class Setpoints(unittest.TestCase):
    def test_a_damaged_file_does_not_reach_the_device(self):
        """What a file holds is read leniently: the usable part counts."""
        self.assertEqual(SP.clean({"target": 900, "rh_upper": 90, "heat_enabled": True, "dt_lower": "abc", "x": 1}, strict=False),
                         {"rh_upper": 90, "heat_enabled": 1})
        pts = [{"t": 7200, "setpoints": {"target": 32}}, 5, {"t": "x"}, {"t": 0, "name": "A", "setpoints": {"target": 1e9, "rh_lower": 60}}]
        self.assertEqual(SP.points(pts, strict=False), [{"t": 0, "name": "A", "setpoints": {"rh_lower": 60}},
                                                        {"t": 7200, "name": "", "setpoints": {"target": 32}}])
        self.assertEqual(SP.points(None, strict=False), [])

    def test_ranges_are_those_of_the_device(self):
        """The menu of the firmware (gui.py) and FIELDS name the same limits."""
        with open(os.path.join(DASH, "..", "firmware", "gui.py"), encoding="utf-8") as f:
            menu = {m[0]: (int(m[1]), int(m[2])) for m in re.findall(r'"(\w+)",\s+"int",\s+(\d+),\s*(\d+)', f.read())}
        for k, ((lo, hi), _, _) in SP.FIELDS.items():
            with self.subTest(field=k):
                a, b = menu.get(k + "_x10", (None, None))
                self.assertEqual((lo, hi), (a / 10, b / 10) if a is not None else menu[k])


if __name__ == "__main__":
    unittest.main()
