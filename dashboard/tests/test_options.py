"""The options of "python server.py" (options.py)."""

import contextlib
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request

DASH = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, DASH)

import options  # noqa: E402

try:
    import flask  # noqa: F401
except ImportError:
    flask = None


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Options(unittest.TestCase):
    def refused(self, *argv):
        err = io.StringIO()
        with self.assertRaises(SystemExit) as e, contextlib.redirect_stderr(err):
            options.read(list(argv))
        return f"{e.exception.code} {err.getvalue()}"

    def test_read(self):
        p = free_port()
        self.assertEqual(options.read(["--port", str(p)]), ("0.0.0.0", p))
        self.assertEqual(options.read(["--port", str(p), "--local"]), ("127.0.0.1", p))
        self.assertEqual(options.read(["--port", str(p)], local=True), ("127.0.0.1", p))
        for wrong in ("0", "65536", "-1", "80a", "", "²"):
            self.assertIn("a number from 1 to 65535", self.refused(f"--port={wrong}"), wrong)
        self.assertIn("unrecognized arguments", self.refused("--prot", "1"))

    def test_port_in_use(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            s.listen()
            p = s.getsockname()[1]
            for more in ((), ("--local",)):
                self.assertIn(f"port {p} cannot be used: another program uses it", self.refused("--port", str(p), *more))
        self.assertEqual(options.problem("127.0.0.1", p), "")                  # given back: free again

    def test_address(self):
        self.assertEqual(options.address("127.0.0.1", 81), "http://localhost:81 (this computer only)")
        self.assertIn("from other devices", options.address("0.0.0.0", 81))


@unittest.skipUnless(flask, "needs Flask")
class Started(unittest.TestCase):
    def test_server(self):
        """The program itself: answers on its port; a second one ends at once and leaves its data folder alone."""
        port = free_port()
        with tempfile.TemporaryDirectory() as tmp:
            data, other = os.path.join(tmp, "a"), os.path.join(tmp, "b")
            cmd = [sys.executable, "server.py", "--local", "--port", str(port)]
            run = lambda d: subprocess.Popen(cmd, cwd=DASH, env={**os.environ, "FMCFF_DATA": d}, text=True,
                                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            first = run(data)
            try:
                for _ in range(100):
                    with contextlib.suppress(OSError):
                        r = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/api/version", timeout=5))
                        break
                    time.sleep(0.1)
                self.assertIn("version", r)
                second = run(other)
                out = second.communicate(timeout=20)[0]
                self.assertEqual(second.returncode, 1, out)
                self.assertIn("another program uses it", out)
                self.assertFalse(os.path.exists(other))
            finally:
                first.terminate()
                out = first.communicate(timeout=10)[0]
            self.assertIn(f"http://localhost:{port} (this computer only)", out)


if __name__ == "__main__":
    unittest.main()
