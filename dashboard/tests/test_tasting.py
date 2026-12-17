"""Tests for sake/tasting.py: cleaning (scales in half steps 0–5, known
terms only, faults only on noted terms, clarity by the look), older tastings
read the new way, levels in words, the SSI type, the summary, the API and the
Excel sheet."""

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
        d = B.clean_data("tasting", {"scores": {"sweet": 2.3, "acid": 9, "bitter": -1, "nope": 3, "umami": "", "kime": 4},
                                     "aromas": ["apple", "apple", "unicorn", "koji", "sulphur"], "flavours": ["pear"],
                                     "texture": ["silky", "rough", "x"], "faults": ["sulphur", "rough", "melon"],
                                     "look": "clear", "clarity": "thick", "colour": "gold", "marks": ["bubbles", "z"],
                                     "condition": "unclean", "quality": "good", "finish_style": "kire", "mousse": "?",
                                     "rating": 7.74, "taster": "  R  ", "sample": "bottled", "serve_c": 99,
                                     "open_days": 3.4, "food": " sashimi "})
        self.assertEqual(d, {"taster": "R", "sample": "bottled", "serve_c": 70.0, "open_days": 3, "look": "clear",
                             "colour": "gold", "condition": "unclean", "finish_style": "kire", "quality": "good",
                             "marks": ["bubbles"], "scores": {"sweet": 2.5, "acid": 5.0, "bitter": 0.0, "kime": 4.0},
                             "aromas": ["apple", "koji", "sulphur"], "flavours": ["pear"], "texture": ["silky", "rough"],
                             "faults": ["sulphur", "rough"], "rating": 7.5, "food": "sashimi"})
        self.assertEqual(TS.clean({"look": "cloudy", "clarity": "thick"}), {"look": "cloudy", "clarity": "thick"})
        self.assertEqual(B.check_event("tasting", B.clean_data("tasting", {"taster": "R"}), ""),
                         "enter a score, an aroma, a rating or a note")
        self.assertIsNone(B.check_event("tasting", {}, "smooth, a bit sharp"))
        self.assertIsNone(B.check_event("tasting", {"rating": 0.0}, ""))
        self.assertIsNone(B.check_event("tasting", {"look": "clear"}, ""))

    def test_older_tastings(self):
        old = {"scores": {"aroma": 3, "sweet": 2}, "aromas": ["apple"], "off": ["hineka", "sulphur", "sour"]}
        up = TS.upgrade(old)
        self.assertEqual(up, {"scores": {"nose": 3, "sweet": 2}, "aromas": ["apple", "aged", "sulphur", "spoiled"],
                              "faults": ["aged", "sulphur", "spoiled"]})
        self.assertEqual(TS.upgrade(up), up)                            # idempotent
        self.assertEqual(TS.clean(old)["faults"], ["aged", "sulphur", "spoiled"])
        self.assertEqual(TS.upgrade({"off": "x"}), {"aromas": [], "faults": []})

    def test_levels_and_ssi(self):
        self.assertEqual([TS.level("acid", v) for v in (0, 1, 2.5, 3.5, 5)],
                         ["low", "medium(−)", "medium", "medium(+)", "high"])
        self.assertEqual([TS.level("sweet", v) for v in (0, 0.5, 2, 3, 5)],
                         ["dry", "off-dry", "medium-dry", "medium-sweet", "luscious"])
        self.assertEqual([TS.level("alcohol", v) for v in (1, 2.5, 4)], ["low", "medium", "high"])
        self.assertEqual(TS.level("nope", 2), "")
        self.assertEqual([TS.ssi_type(s) for s in ({"nose": 4, "body": 2}, {"nose": 4, "body": 3}, {"nose": 2.5, "body": 2.5},
                                                   {"nose": 1, "body": 4}, {"nose": 3})],
                         ["kunshu", "jukushu", "soshu", "junshu", None])

    def test_vocab(self):
        v = TS.vocab()
        keys = [t["key"] for g in v["groups"] for t in g["terms"]]
        self.assertEqual(len(v["groups"]), 8)
        self.assertEqual(len(keys), len(set(keys)))                     # every term once
        self.assertEqual(len([s for s in v["scales"] if s["radar"]]), 9)
        faults = {t["key"] for g in v["groups"] for t in g["terms"] if t["fault"]}
        self.assertIn("sulphur", faults)
        self.assertNotIn("aged", faults)                                 # style in a koshu
        self.assertTrue(all(t["ja"] for g in v["groups"] for t in g["terms"]))

    def test_summary(self):
        ev = lambda i, ts, data, note="": {"id": i, "ts": ts, "kind": "tasting", "data": B.clean_data("tasting", data), "note": note}
        s = TS.summary([ev(2, 20, {"scores": {"sweet": 3, "body": 4, "nose": 4}, "aromas": ["apple", "melon"], "rating": 8}),
                        ev(1, 10, {"scores": {"sweet": 2, "nose": 1}, "aromas": ["apple", "diacetyl"],
                                   "faults": ["diacetyl"], "rating": 6}),
                        {"id": 4, "ts": 3, "kind": "tasting", "data": {"scores": {"aroma": 2}, "off": ["musty"]}, "note": ""},
                        {"id": 3, "ts": 5, "kind": "note", "data": {}, "note": "x"}])
        self.assertEqual([r["id"] for r in s["rows"]], [4, 1, 2])
        self.assertEqual([r["ssi"] for r in s["rows"]], [None, None, "jukushu"])
        self.assertEqual(s["mean"], {"nose": 2.33, "sweet": 2.5, "body": 4.0})
        self.assertEqual((s["aromas"], s["faults"], s["rating"], s["ssi"]),
                         ([("apple", 2), ("diacetyl", 1), ("melon", 1), ("musty", 1)], [("diacetyl", 1), ("musty", 1)],
                          7.0, "junshu"))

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
                "data": {"scores": {"sweet": 2, "acid": 3.5, "nose": 4, "body": 2}, "aromas": ["pear", "musty"],
                         "faults": ["musty"], "look": "clear", "clarity": "bright", "rating": 8, "taster": "R",
                         "quality": "very_good", "finish_style": "kire"},
                "note": "clean, pear"}
        self.assertEqual(c.post(f"/api/batches/{bid}/events", json=body).status_code, 409)   # not before the start
        c.post(f"/api/batches/{bid}/start", json={"ts": 1_000_000})
        self.assertEqual(c.post(f"/api/batches/{bid}/events", json=body).status_code, 200)
        a = c.get(f"/api/batches/{bid}/analysis").get_json()
        t = a["tastings"]
        self.assertEqual((len(t["rows"]), t["rows"][0]["note"], t["mean"]["acid"], t["rating"], t["ssi"]),
                         (1, "clean, pear", 3.5, 8.0, "kunshu"))
        sh = dict(X.sheets(c.get(f"/api/batches/{bid}").get_json(), a, [], {"tasks": [], "anchors": []}, []))
        rows = sh["Tastings"]
        h = rows[0]
        col = lambda name: rows[1][h.index(name)]
        self.assertEqual((col("Taster"), col("Appearance"), col("Nose intensity"), col("Sweetness"), col("Acidity")),
                         ("R", "bright", 4.0, 2.0, 3.5))
        self.assertEqual((col("Aromas"), col("Palate flavours"), col("Faults"), col("Finish"), col("Quality"),
                          col("Overall [0–10]"), col("SSI type"), col("Note")),
                         ("pear; musty, mouldy, cork", "as on the nose", "musty, mouldy, cork", "kire", "very good", 8.0,
                          "Kunshu", "clean, pear"))


if __name__ == "__main__":
    unittest.main()
