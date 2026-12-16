"""Tests for prefs.py: dashboard-wide view settings (Devices on / off)."""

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
        self.assertEqual(c.get("/api/prefs").get_json(), {"devices": True})
        self.assertEqual(c.put("/api/prefs", json={"devices": False, "other": 1}).get_json(), {"devices": False})
        self.assertEqual(prefs.load(), {"devices": False})
        with open(os.path.join(tmp.name, "prefs.json"), "w") as f:
            f.write("{broken")
        self.assertEqual(prefs.load(), {"devices": True})


if __name__ == "__main__":
    unittest.main()
