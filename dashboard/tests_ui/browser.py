"""What the tests of the pages share: a real server with its own empty data
folder and a browser that notes every fault of a page.

Needs playwright (tests_ui/requirements.txt) and a browser: Chromium from
"playwright install chromium", or the installed Chrome (FMCFF_CHROME=1).
"""

import contextlib
import os
import socket
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
DASH = os.path.dirname(HERE)
WIDE, PHONE = {"width": 1320, "height": 900}, {"width": 375, "height": 812}


class Server:
    """The dashboard as a process on a free port of this computer."""

    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory()
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        self.url = f"http://127.0.0.1:{port}"
        self.log = open(os.path.join(self.tmp.name, "server.log"), "w+")
        data = os.path.join(self.tmp.name, "data")
        self.p = subprocess.Popen([sys.executable, "-c", f"import server; server.serve('127.0.0.1', {port})"], cwd=DASH,
                                  env={**os.environ, "FMCFF_DATA": data}, stdout=self.log, stderr=subprocess.STDOUT)
        for _ in range(150):
            with contextlib.suppress(OSError):
                socket.create_connection(("127.0.0.1", port), 1).close()
                return
            time.sleep(0.1)
        raise RuntimeError("the server did not start:\n" + self.output())

    def output(self) -> str:
        self.log.flush()
        self.log.seek(0)
        return self.log.read()

    def close(self):
        self.p.terminate()
        self.p.wait(10)
        self.log.close()
        self.tmp.cleanup()


class Pages:
    """A browser window (its own cookies and storage) that collects faults:
    errors of scripts, requests answered with an error, message boxes."""

    def __init__(self, browser, url, size=WIDE, **kw):
        self.url, self.faults, self.expect, self.answer = url, [], (), True
        self.ctx = browser.new_context(viewport=size, locale="en-GB", **kw)
        self.ctx.set_default_timeout(8000)
        self.page = p = self.ctx.new_page()
        p.on("pageerror", lambda e: self.note(f"script error: {e}"))
        p.on("console", lambda m: self.note(f"console: {m.text}") if m.type == "error" else None)
        p.on("response", lambda r: self.note(f"{r.status} {r.request.method} {r.url[len(url):]}") if r.status >= 400 else None)
        p.on("dialog", self._dialog)
        self.running = set()
        p.on("request", self.running.add)
        p.on("requestfinished", self.running.discard)
        p.on("requestfailed", self.running.discard)
        self.boxes = []

    def note(self, text):
        if not any(x in text for x in self.expect):
            self.faults.append(text)

    def _dialog(self, d):
        """alert = a fault; confirm / prompt: answered with self.answer (True, False, or the text to enter)."""
        self.boxes.append(d.message)
        if d.type == "alert":
            self.note(f"alert: {d.message}")
            d.accept()
        elif self.answer is False:
            d.dismiss()
        else:
            d.accept(*([self.answer] if isinstance(self.answer, str) else []))

    def open(self, hash_, wait=True):
        """A page by its address (#…); waits until its requests are answered."""
        self.page.goto(f"{self.url}/#{hash_}")
        if wait:
            self.settle()

    def settle(self, quiet=120, limit=10_000):
        """Until no request has been on its way for `quiet` ms (a page loads in steps)."""
        still = passed = 0
        while still < quiet:
            self.page.wait_for_timeout(30)
            still, passed = (0 if self.running else still + 30), passed + 30
            if passed > limit:
                raise TimeoutError(f"still loading: {[r.url for r in self.running]}")

    def overflow(self):
        """How far the page is wider than the window [px]."""
        return self.page.evaluate("document.scrollingElement.scrollWidth - innerWidth")

    def too_wide(self) -> list[str]:
        """What sticks out of the window on the right (for the message of a test)."""
        return self.page.evaluate("""() => [...document.querySelectorAll('body *')].filter(e => e.offsetParent && !e.closest('.tablewrap')
            && getComputedStyle(e).overflowX === 'visible' && e.getBoundingClientRect().left + e.scrollWidth > innerWidth + 0.5).slice(0, 6).map(e =>
            `${e.tagName.toLowerCase()}#${e.id}.${e.className.baseVal ?? e.className} "${(e.innerText || '').slice(0, 40)}"`)""")

    def shown(self) -> str:
        return self.page.evaluate("(document.querySelector('.view:not([hidden])') || {}).innerText || ''")

    def close(self):
        self.ctx.close()


def launch(play):
    chrome = os.environ.get("FMCFF_CHROME") == "1"
    return play.chromium.launch(**({"channel": "chrome"} if chrome else {}))
