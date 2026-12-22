"""Tests for prefs.py: dashboard-wide view settings (Devices on / off, mode)."""

import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

try:
    import flask
except ImportError:
    flask = None


@unittest.skipIf(flask is None, "Flask not installed")
class Prefs(unittest.TestCase):
    def test_devices_switch(self):
        import prefs
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        prefs.init(tmp.name)
        app = flask.Flask(__name__)
        app.register_blueprint(prefs.bp)
        c = app.test_client()
        d = {"devices": True, "brewing": True, "sensory": True, "mode": "normal", "lots_required": False, "theme": "dark",
             "units": "auto"}
        self.assertEqual(c.get("/api/prefs").get_json(), d)
        self.assertEqual(c.put("/api/prefs", json={"devices": False, "other": 1, "mode": "boss"}).get_json(),
                         {**d, "devices": False})
        self.assertEqual(prefs.load(), {**d, "devices": False})
        c.put("/api/prefs", json={"lots_required": True})
        self.assertFalse(prefs.lots_required())                        # only in pro mode
        c.put("/api/prefs", json={"mode": "pro"})
        self.assertTrue(prefs.lots_required())
        self.assertEqual(c.put("/api/prefs", json={"theme": "auto"}).get_json()["theme"], "auto")
        self.assertEqual(c.put("/api/prefs", json={"theme": "pink"}).get_json()["theme"], "auto")   # unknown: kept
        self.assertEqual(c.put("/api/prefs", json={"units": "large"}).get_json()["units"], "large")  # sake/units.py
        self.assertEqual(c.put("/api/prefs", json={"units": "tons"}).get_json()["units"], "large")
        # usage: sensory only; never all three parts off
        r = c.put("/api/prefs", json={"brewing": False}).get_json()
        self.assertEqual((r["devices"], r["brewing"], r["sensory"]), (False, False, True))
        self.assertEqual(c.put("/api/prefs", json={"sensory": False}).status_code, 400)
        self.assertTrue(prefs.load()["sensory"])
        self.assertEqual(c.put("/api/prefs", json={"sensory": False, "brewing": True}).get_json()["sensory"], False)
        with open(os.path.join(tmp.name, "prefs.json"), "w") as f:
            f.write("{broken")
        self.assertEqual(prefs.load(), d)
        with open(os.path.join(tmp.name, "prefs.json"), "w") as f:
            f.write("[1]")
        self.assertEqual(prefs.load(), d)


if __name__ == "__main__":
    unittest.main()
