"""Tests for sake/tasting.py: cleaning (scores in half steps 0–5, known
aromas / off-flavours only, rating 0–10), the summary (mean profile, counts),
the API and the Excel sheet."""

import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

from sake import batch as B            # noqa: E402
from sake import tasting as TS         # noqa: E402

try:
    import flask
except ImportError:
    flask = None


class Tasting(unittest.TestCase):
    def test_clean_and_check(self):
        d = B.clean_data("tasting", {"scores": {"sweet": 2.3, "acid": 9, "bitter": -1, "nope": 3, "umami": ""},
                                     "aromas": ["apple", "apple", "unicorn", "koji"], "off": ["hineka", 5],
                                     "rating": 7.74, "taster": "  R  ", "sample": "bottled", "serve_c": 99})
        self.assertEqual(d, {"scores": {"sweet": 2.5, "acid": 5.0, "bitter": 0.0}, "aromas": ["apple", "koji"],
                             "off": ["hineka"], "rating": 7.5, "taster": "R", "sample": "bottled", "serve_c": 70.0})
        self.assertEqual(B.check_event("tasting", B.clean_data("tasting", {"taster": "R"}), ""),
                         "enter a score, an aroma, a rating or a note")
        self.assertIsNone(B.check_event("tasting", {}, "smooth, a bit sharp"))
        self.assertIsNone(B.check_event("tasting", {"rating": 0.0}, ""))

    def test_summary(self):
        ev = lambda i, ts, data, note="": {"id": i, "ts": ts, "kind": "tasting", "data": B.clean_data("tasting", data), "note": note}
        s = TS.summary([ev(2, 20, {"scores": {"sweet": 3, "body": 4}, "aromas": ["apple", "melon"], "rating": 8}),
                        ev(1, 10, {"scores": {"sweet": 2}, "aromas": ["apple"], "off": ["diacetyl"], "rating": 6}),
                        {"id": 3, "ts": 5, "kind": "note", "data": {}, "note": "x"}])
        self.assertEqual([r["id"] for r in s["rows"]], [1, 2])
        self.assertEqual(s["mean"], {"sweet": 2.5, "body": 4.0})
        self.assertEqual((s["aromas"], s["off"], s["rating"]), ([("apple", 2), ("melon", 1)], [("diacetyl", 1)], 7.0))
        self.assertEqual(len(s["vocab"]["attrs"]), 9)
        keys = [i["key"] for g in s["vocab"]["aromas"] for i in g["items"]]
        self.assertEqual(len(keys), len(set(keys)))                    # every aroma once

    @unittest.skipIf(flask is None, "Flask not installed")
    def test_api_and_sheet(self):
        import brewing
        from sake import export as X
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        brewing.init(tmp.name)
        app = flask.Flask(__name__)
        app.register_blueprint(brewing.bp)
        c = app.test_client()
        bid = c.post("/api/batches", json={"name": "b", "template_id": 1}).get_json()["id"]
        body = {"ts": 1_000_000 + 40 * 86400, "kind": "tasting",
                "data": {"scores": {"sweet": 2, "acid": 3.5}, "aromas": ["pear"], "rating": 8, "taster": "R"},
                "note": "clean, pear"}
        self.assertEqual(c.post(f"/api/batches/{bid}/events", json=body).status_code, 409)   # not before the start
        c.post(f"/api/batches/{bid}/start", json={"ts": 1_000_000})
        self.assertEqual(c.post(f"/api/batches/{bid}/events", json=body).status_code, 200)
        a = c.get(f"/api/batches/{bid}/analysis").get_json()
        t = a["tastings"]
        self.assertEqual((len(t["rows"]), t["rows"][0]["note"], t["mean"]["acid"], t["rating"]), (1, "clean, pear", 3.5, 8.0))
        sh = dict(X.sheets(c.get(f"/api/batches/{bid}").get_json(), a, [], {"tasks": [], "anchors": []}, []))
        rows = sh["Tastings"]
        self.assertEqual(rows[1][1:5], ["R", "", None, 8.0])
        self.assertEqual(rows[1][5:7], [2.0, 3.5])
        self.assertEqual(rows[1][-3:], ["pear", "", "clean, pear"])


if __name__ == "__main__":
    unittest.main()
