"""Version number (version.py), settings files (jsonfile.py) and the real
server as the devices talk to it (server.serve)."""

import contextlib
import io
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
DASH = os.path.join(HERE, "..")
sys.path.insert(0, DASH)

import jsonfile   # noqa: E402
import version    # noqa: E402


class Version(unittest.TestCase):
    def test_number(self):
        self.assertRegex(version.VERSION, r"^\d+\.\d+\.\d+(-beta\.\d+)?$")
        self.assertEqual(version.label("1.2.3"), "1.2.3")
        self.assertEqual(version.label("0.9.0-beta.12"), "0.9.0 beta 12")

    def test_changelog_starts_with_it(self):
        with open(os.path.join(DASH, "..", "CHANGELOG.md"), encoding="utf-8") as f:
            self.assertEqual(re.search(r"^## (\S+)", f.read(), re.M).group(1), version.VERSION)


class SettingsFiles(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.p = os.path.join(self.tmp.name, "profiles.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_save_and_load(self):
        self.assertEqual(jsonfile.load(self.p, {"x": 1}), {"x": 1})        # no file yet
        jsonfile.save(self.p, {"Käse": [1]})
        self.assertEqual(jsonfile.load(self.p, {}), {"Käse": [1]})
        self.assertEqual(os.listdir(self.tmp.name), ["profiles.json"])

    def test_damaged_file_is_kept(self):
        for text in ('{"a": [1, 2', "", "[1]"):                             # cut off, empty, another type
            with open(self.p, "w") as f:
                f.write(text)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(jsonfile.load(self.p, {}), {})
            aside = [n for n in os.listdir(self.tmp.name) if ".damaged-" in n]
            self.assertEqual(len(aside), 1)
            with open(os.path.join(self.tmp.name, aside[0])) as f:
                self.assertEqual(f.read(), text)
            os.remove(os.path.join(self.tmp.name, aside[0]))


class RealServer(unittest.TestCase):
    """The server as a process with its web server, asked the way the ESP32
    (firmware/netclient.py) and the tracker do: HTTP/1.0, one read until the
    server closes the connection."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            cls.port = s.getsockname()[1]
        cls.p = subprocess.Popen([sys.executable, "-c", f"import server; server.serve('127.0.0.1', {cls.port})"], cwd=DASH,
                                 env={**os.environ, "FMCFF_DATA": cls.tmp.name}, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT)
        for _ in range(100):
            with contextlib.suppress(OSError):
                socket.create_connection(("127.0.0.1", cls.port), 1).close()
                return
            time.sleep(0.1)
        raise RuntimeError("the server did not start")

    @classmethod
    def tearDownClass(cls):
        cls.p.terminate()
        cls.p.communicate(timeout=10)
        cls.tmp.cleanup()

    def device(self, path, body):
        body = json.dumps(body)
        with socket.create_connection(("127.0.0.1", self.port), 5) as s:
            s.sendall((f"POST {path} HTTP/1.0\r\nHost: 127.0.0.1\r\nContent-Type: application/json\r\n"
                       f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n{body}").encode())
            raw = b""
            while chunk := s.recv(512):
                raw += chunk
        head, _, rest = raw.partition(b"\r\n\r\n")
        self.assertIn(b" 200 ", head.split(b"\r\n")[0])
        self.assertNotIn(b"chunked", head.lower())                          # the devices read plain bodies only
        return json.loads(rest)

    def test_devices(self):
        r = self.device("/api/poll", {"core": 30.1, "chamber": 31.2, "rh": 80, "heater": 1, "fan1": 0, "fan2": 0})
        self.assertIn("setpoints", r)
        self.assertEqual(self.device("/api/track", {"id": "t1", "temp": 12.5})["ok"], True)

    def test_browser(self):
        for path, what in (("/", b"FermentiMcFermentiFace"), ("/api/version", version.VERSION.encode()),
                           ("/static/style.css", b"--bg")):
            with urllib.request.urlopen(f"http://127.0.0.1:{self.port}{path}", timeout=10) as r:
                self.assertIn(what, r.read())


if __name__ == "__main__":
    unittest.main()
