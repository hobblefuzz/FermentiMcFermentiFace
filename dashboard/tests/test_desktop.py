"""Tests for the desktop app's mode (desktop_mode.py, server.py with
FMCFF_DESKTOP=1): 127.0.0.1 only, the app's cookie from /?app_key=, tokens
on to auth.py, the key kept; the server with its data folder from
FMCFF_DATA, the Devices part off at first, no shutdown / reboot, the page
with desktop.js; a restore restarts the app; the pages report unsaved
entries, so the app can ask before it quits."""

import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
DASH = os.path.join(HERE, "..")
sys.path.insert(0, DASH)
sys.path.insert(0, HERE)

try:
    import flask
except ImportError:
    flask = None

HOST = {"base_url": "http://127.0.0.1:18080"}


@unittest.skipIf(flask is None, "Flask not installed")
class Gate(unittest.TestCase):
    def setUp(self):
        import auth
        import brewing
        import desktop_mode
        self.tmp = tempfile.TemporaryDirectory()
        self.dm = desktop_mode
        brewing.init(self.tmp.name)
        self.app = flask.Flask("dash")
        desktop_mode.init(self.app, self.tmp.name)
        auth.init(self.app, self.tmp.name)
        self.app.register_blueprint(brewing.bp)
        self.key = desktop_mode.key(self.tmp.name)
        desktop_mode._unsaved.clear()

    def tearDown(self):
        self.tmp.cleanup()

    def test_key_cookie_host(self):
        self.assertGreaterEqual(len(self.key), 32)
        self.assertEqual(self.dm.key(self.tmp.name), self.key)                  # kept
        self.assertEqual(os.stat(os.path.join(self.tmp.name, self.dm.FILE)).st_mode & 0o777, 0o600)
        c = self.app.test_client()
        r = c.get("/api/templates", **HOST)
        self.assertEqual(r.status_code, 403)
        self.assertIn("Open in browser", r.get_data(as_text=True))
        self.assertEqual(c.get("/?app_key=wrong", **HOST).status_code, 403)
        r = c.get(f"/api/templates?app_key={self.key}", **HOST)
        self.assertEqual((r.status_code, r.headers["Location"]), (302, "/api/templates"))
        sc = r.headers["Set-Cookie"]
        self.assertIn("HttpOnly", sc)
        self.assertIn("SameSite=Strict", sc)
        self.assertEqual(c.get("/api/templates", **HOST).status_code, 200)              # the cookie
        lh = {"base_url": "http://localhost:18080"}                              # a cookie per host name
        self.assertEqual(c.get("/api/templates", **lh).status_code, 403)
        self.assertEqual(c.get(f"/?app_key={self.key}", **lh).status_code, 302)
        self.assertEqual(c.get("/api/templates", **lh).status_code, 200)
        # another name for this computer (DNS rebinding): no, also with the cookie
        self.assertEqual(c.get("/api/templates", base_url="http://evil.example:18080").status_code, 403)
        self.assertEqual(c.get(f"/?app_key={self.key}", base_url="http://192.168.1.5:18080").status_code, 403)

    def test_tokens_and_own_reads_go_on_to_auth(self):
        import auth
        c = self.app.test_client(use_cookies=False)
        self.assertEqual(c.get("/api/templates", environ_base={auth.INTERNAL: True}).status_code, 200)   # Home page
        self.assertEqual(c.get("/api/templates", headers={auth.INTERNAL: "1"}, **HOST).status_code, 403)  # not by a header
        self.assertEqual(c.post("/api/templates", json={}, environ_base={auth.INTERNAL: True}).status_code, 403)
        r = c.get("/api/templates", headers={"Authorization": "Bearer nonsense"}, **HOST)
        self.assertEqual(r.status_code, 401)                                    # auth.py checked it
        self.assertEqual(c.get("/api/templates?token=nonsense", **HOST).status_code, 401)

    def test_unsaved_pages(self):
        u, dm = "/api/desktop/unsaved", self.dm
        c = self.app.test_client()
        self.assertEqual(c.post(u, json={"page": "w", "on": True}, **HOST).status_code, 403)   # not without the app
        self.assertFalse(dm.unsaved())
        c.get(f"/?app_key={self.key}", **HOST)
        self.assertEqual(c.post(u, json={"page": "w", "on": True}, **HOST).status_code, 204)   # the window
        c.post(u, json={"page": "tab", "on": True}, **HOST)                                   # a browser tab
        self.assertTrue(dm.unsaved())
        c.post(u, json={"page": "w", "on": False}, **HOST)
        self.assertTrue(dm.unsaved())                                                         # the tab still has
        c.post(u, json={"page": "tab", "on": False}, **HOST)
        c.post(u, json={"page": "gone", "on": False}, **HOST)                                 # never reported: fine
        self.assertFalse(dm.unsaved())
        self.assertEqual(c.post(u, json={"on": True}, **HOST).status_code, 400)
        self.assertEqual(c.post(u, data="x", **HOST).status_code, 400)
        self.assertEqual(c.get(u, **HOST).status_code, 404)                                   # only POST
        self.assertFalse(dm.unsaved())
        t = self.app.test_client(use_cookies=False)                                         # a token is no page
        self.assertEqual(t.post(u, json={"page": "x", "on": True}, headers={"Authorization": "Bearer nonsense"},
                                **HOST).status_code, 401)
        self.assertFalse(dm.unsaved())


@unittest.skipIf(flask is None, "Flask not installed")
class Server(unittest.TestCase):
    """server.py in its own process: it reads the environment on import."""

    def test_desktop_server(self):
        code = r'''
import json, os, sys
sys.path.insert(0, os.environ["DASH"])
import server, backup, desktop_mode
c = server.app.test_client()
h = {"base_url": "http://127.0.0.1:18080"}
key = desktop_mode.key(os.environ["FMCFF_DATA"])
c.get("/?app_key=" + key, **h)
page = c.get("/", **h).get_data(as_text=True)
backup.RESTART = lambda: "restarting"
out = {"data": server.DATA, "power": c.get("/api/power", **h).get_json(),
       "prefs": c.get("/api/prefs", **h).get_json(), "desktop_js": "/static/desktop.js" in page,
       "restart": backup._restart_later(), "managed": backup.status()["managed"]}
print(json.dumps(out))
'''
        with tempfile.TemporaryDirectory() as tmp:
            env = {**os.environ, "DASH": DASH, "FMCFF_DATA": tmp, "FMCFF_DESKTOP": "1"}
            env.pop("INVOCATION_ID", None)
            p = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=120)
            self.assertEqual(p.returncode, 0, p.stderr)
            out = json.loads(p.stdout.strip().splitlines()[-1])
            self.assertEqual(out["data"], tmp)
            self.assertTrue(os.path.exists(os.path.join(tmp, "brewing.db")))
            self.assertEqual(out["power"], {"available": False})
            self.assertFalse(out["prefs"]["devices"])
            self.assertTrue(out["desktop_js"])
            self.assertEqual((out["restart"], out["managed"]), ("restarting", True))
        # without FMCFF_DESKTOP: the page has no desktop.js, the devices are on
        code2 = r'''
import json, os, sys
sys.path.insert(0, os.environ["DASH"])
import server
c = server.app.test_client()
print(json.dumps({"js": "/static/desktop.js" in c.get("/").get_data(as_text=True),
                  "devices": c.get("/api/prefs").get_json()["devices"]}))
'''
        with tempfile.TemporaryDirectory() as tmp:
            env = {**os.environ, "DASH": DASH, "FMCFF_DATA": tmp}
            env.pop("FMCFF_DESKTOP", None)
            p = subprocess.run([sys.executable, "-c", code2], env=env, capture_output=True, text=True, timeout=120)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(json.loads(p.stdout.strip().splitlines()[-1]), {"js": False, "devices": True})


if __name__ == "__main__":
    unittest.main()
