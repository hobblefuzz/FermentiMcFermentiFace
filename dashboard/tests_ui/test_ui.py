"""The pages in a real browser, on a server of their own with example data:
every page loads without a fault on a wide and a narrow screen, and the ways
through the dashboard that matter most work.

  pip install -r tests_ui/requirements.txt && playwright install chromium
  python -m unittest discover -s tests_ui          (FMCFF_CHROME=1: the installed Chrome instead)
"""

import json
import os
import sys
import time
import unittest
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from playwright.sync_api import expect, sync_playwright  # noqa: E402

from browser import PHONE, WIDE, Pages, Server, launch  # noqa: E402
from demo import Demo  # noqa: E402

TABS = ("rice", "stages", "moromi", "product", "costs")
# same id twice in the document: a page would find the element of another one
TWICE = """() => { const n = {}; document.querySelectorAll('[id]').forEach(e => { if (!(e instanceof SVGElement)) n[e.id] = (n[e.id] || 0) + 1; });
  return Object.keys(n).filter(k => n[k] > 1); }"""
# fields that still look like the browser's own: a style is missing
PLAIN = """() => [...document.querySelectorAll('input, select, textarea')].filter(e => e.offsetParent
  && !['radio', 'checkbox', 'file', 'range', 'color'].includes(e.type) && (getComputedStyle(e).borderStyle.includes('inset')
  || e.tagName === 'SELECT' && getComputedStyle(e).borderRadius === '0px')).map(e => e.id || e.className || JSON.stringify(e.dataset))"""
S = play = browser = ids = None


def setUpModule():
    global S, play, browser, ids
    S = Server()
    ids = Demo(S.url).fill()
    play = sync_playwright().start()
    browser = launch(play)


def tearDownModule():
    browser.close()
    play.stop()
    S.close()


def pages() -> list[str]:
    i = ids
    return ["home", "fermenter", "tracker", "batches", *(f"batches/{i['running']}/{t}" for t in TABS), f"batches/{i['young']}",
            *(f"batches/{i['planned']}/{t}" for t in ("stages", "costs")), *(f"batches/{i['finished']}/{t}" for t in ("product", "stages", "costs")),
            "templates", f"templates/{i['template']}", "references", f"references/{i['reference']}",
            "water", f"water/calc/batch/{i['planned']}", f"water/profile/{i['profile']}", "water/profile/okuda2022",
            "calc", "instruments", "pasteur", "titration", "analysis", "analysis/1,2,3,4,5,6",
            "inventory", f"inventory/{i['rice']}", f"inventory/{i['spring']}", f"inventory/{i['cellar']}", "inventory/new/rice",
            "inventory/partners", f"inventory/partners/{i['partner']}", "inventory/fields", "inventory/prices", "inventory/trace",
            "sensory", "sensory/new", f"sensory/{i['sake']}", f"sensory/batch/{i['finished']}",
            f"sensory/compare/s{i['sake']},b{i['finished']}", "system"]


class Case(unittest.TestCase):
    def window(self, size=WIDE, url=None, **kw) -> Pages:
        w = Pages(browser, url or S.url, size, **kw)
        self.addCleanup(w.close)
        return w

    def clean(self, w):
        self.assertEqual(w.faults, [])


class EveryPage(Case):
    def look(self, size, **kw):
        w = self.window(size, **kw)
        for h in pages():
            with self.subTest(page=h):
                w.faults.clear()
                w.open(h)
                self.clean(w)
                self.assertGreater(len(w.shown()), 40, "the page is empty")
                self.assertLessEqual(w.overflow(), 0, f"the page is wider than the window: {w.too_wide()}")
                self.assertEqual(w.page.evaluate(TWICE), [])
                self.assertEqual(w.page.evaluate(PLAIN), [], "fields without a style")

    def test_wide(self):
        self.look(WIDE)

    def test_phone(self):
        self.look(PHONE, has_touch=True)

    def test_left_while_loading(self):
        """A page left before it is loaded writes nothing into the next one and reports nothing."""
        w = self.window()
        for wait in (0, 60, 150):
            for h in pages():
                with self.subTest(page=h, wait=wait):
                    w.faults.clear()
                    w.open(h, wait=False)
                    w.page.wait_for_timeout(wait)
                    w.open("sensory" if h == "home" else "home")
                    self.clean(w)


class Batch(Case):
    def test_from_the_template_to_a_measurement(self):
        w = self.window()
        p = w.page
        w.open("batches")
        p.click("#nbOpen")
        p.fill("#nbName", "Test batch")
        p.click("#nbCreate")
        p.wait_for_selector("#bStart")
        w.settle()
        p.fill('[data-path="koji_pct"]', "24")
        p.click("#bSave")
        w.settle()
        bid = int(p.url.split("#batches/")[1].split("/")[0])
        self.assertEqual(w.ctx.request.get(f"{S.url}/api/batches/{bid}").json()["plan"]["koji_pct"], 24)
        p.click("#bStart")
        p.fill("#bStartTs", time.strftime("%Y-%m-%dT%H:%M", time.localtime(time.time() - 12 * 86400)))
        p.click("#bStartGo")
        p.wait_for_selector("#bLog")
        w.settle()
        p.click("#bLog")
        dlg = p.locator("dialog.sheet")
        dlg.locator('input[name="fDSeg"][value="sg"]').check(force=True)
        dlg.locator("#fSg").fill("1.0391")
        dlg.locator("#fBrix").fill("14.2")
        dlg.locator("[data-save]").click()
        expect(dlg).to_have_count(0)
        row = p.locator("tr[data-ev]")
        expect(row).to_have_count(1)
        w.settle()
        row.first.click()
        dlg.locator("#fBrix").fill("14.4")
        dlg.locator("[data-save]").click()
        expect(dlg).to_have_count(0)
        w.settle()
        self.assertEqual(w.ctx.request.get(f"{S.url}/api/batches/{bid}/events").json()[0]["data"]["brix"], 14.4)
        row.first.click()
        dlg.locator("[data-del]").click()
        expect(row).to_have_count(0)
        self.clean(w)

    def test_unsaved_plan_asks_before_leaving(self):
        w = self.window()
        w.open(f"batches/{ids['planned']}")
        w.page.fill('[data-path="koji_pct"]', "33")
        w.answer = False
        w.page.click('.navbtn[data-view="templates"]')
        w.settle()
        self.assertIn("Discard unsaved changes?", w.boxes)
        self.assertEqual(w.page.input_value('[data-path="koji_pct"]'), "33")
        w.answer = True
        w.page.click('.navbtn[data-view="templates"]')
        w.settle()
        self.assertIn("#templates", w.page.url)
        self.clean(w)

    def test_addition_books_the_lot(self):
        w = self.window()
        stock = lambda: w.ctx.request.get(f"{S.url}/api/inventory/items/{ids['spring']}").json()["state"]["stock"]
        before = stock()
        w.open(f"batches/{ids['young']}/stages")
        p = w.page
        p.click("#aAdd")
        p.fill("#aWater", "2000")
        p.click("#aWF [data-lradd]")
        sel = p.locator("#aWF select[data-lrsel]").first
        sel.select_option(sel.locator("option", has_text="30 L left").first.get_attribute("value"))
        p.click("#aSave")
        w.settle()
        self.clean(w)
        self.assertAlmostEqual(before - stock(), 2)


class TwoPeople(Case):
    """Two windows with the same form open."""

    def setUp(self):
        self.bid = ids["running"]
        self.a, self.b = self.window(), self.window()
        for w in (self.a, self.b):
            w.expect = ("409",)
            w.open(f"batches/{self.bid}/moromi")
            w.page.locator("tr[data-ev]").nth(2).click()
            w.dlg = w.page.locator("dialog.entry")
        self.eid = int(self.a.page.locator("tr[data-ev]").nth(2).get_attribute("data-ev"))

    def stored(self):
        ev = self.a.ctx.request.get(f"{S.url}/api/batches/{self.bid}/events").json()
        return next(e for e in ev if e["id"] == self.eid)["data"]

    def save(self, w, brix):
        w.dlg.locator("#fBrix").fill(brix)
        w.dlg.locator("[data-save]").click()

    def test_the_second_one_is_asked(self):
        self.save(self.a, "11.1")
        expect(self.a.dlg).to_have_count(0)
        self.save(self.b, "12.2")
        ask = self.b.page.locator("dialog.ask")
        expect(ask).to_contain_text("Changed in the meantime")
        ask.get_by_role("button", name="Back").click()                      # the entries are still there
        expect(ask).to_have_count(0)
        self.assertEqual(self.b.dlg.locator("#fBrix").input_value(), "12.2")
        self.assertEqual(self.stored()["brix"], 11.1)
        self.b.dlg.locator("[data-save]").click()
        ask.get_by_role("button", name="Save mine").click()
        expect(self.b.dlg).to_have_count(0)
        self.b.settle()
        self.assertEqual(self.stored()["brix"], 12.2)
        self.clean(self.a)
        self.clean(self.b)

    def test_show_the_newer_version(self):
        self.save(self.a, "10.3")
        expect(self.a.dlg).to_have_count(0)
        self.save(self.b, "9.9")
        self.b.page.locator("dialog.ask").get_by_role("button", name="Show the newer version").click()
        self.b.page.wait_for_load_state()
        self.b.settle()
        self.b.page.locator("tr[data-ev]").nth(2).click()
        self.assertEqual(self.b.dlg.locator("#fBrix").input_value(), "10.3")
        self.clean(self.b)


class Others(Case):
    def test_tasting_right_after_a_batch(self):
        """The batch page has a form of the same name: the click must reach the sake's own."""
        w = self.window()
        w.open(f"batches/{ids['running']}/product")
        w.open(f"sensory/{ids['sake']}")
        w.page.click("#tsAdd")
        w.page.fill("#tsWho", "Tester")
        w.page.fill("#tsNote", "Melon")
        w.page.click("#tsSave")
        w.settle()
        rows = w.ctx.request.get(f"{S.url}/api/sensory/sakes/{ids['sake']}").json()["tastings"]["rows"]
        self.assertIn("Tester", [r["data"].get("taster") for r in rows])
        self.clean(w)

    def test_new_item_with_a_lot(self):
        w = self.window()
        p = w.page
        w.open("inventory/new/rice")
        p.fill("#iName", "Test rice")
        p.click("#itemSave")
        p.wait_for_selector("#ivRec")
        w.settle()
        p.click("#ivRec")
        dlg = p.locator("dialog.sheet")
        dlg.locator("#lCode").fill("T-1")
        dlg.locator("#lQty").fill("12")
        dlg.locator("#lPrice").fill("5")
        dlg.locator("[data-save]").click()
        expect(dlg).to_have_count(0)
        expect(p.locator("tr[data-lot]")).to_contain_text("T-1")
        self.clean(w)


class Devices(Case):
    def test_a_refused_setpoint_is_not_reported_as_saved(self):
        w = self.window()
        w.expect = ("400",)
        w.open("fermenter")
        box = w.page.locator('#manualForm [data-k="target"]')
        old = box.input_value()
        box.fill("295")
        w.page.click("#saveManual")
        w.settle()
        self.assertEqual(w.boxes, ["Target T: 0 to 80 °C"])
        self.assertNotIn("saved", w.page.locator("#saveManual").inner_text())
        self.assertEqual(w.ctx.request.get(S.url + "/api/manual").json()["target"], float(old))
        box.fill("30.5")
        w.page.click("#saveManual")
        expect(w.page.locator("#saveManual")).to_contain_text("saved")
        self.assertEqual(w.ctx.request.get(S.url + "/api/manual").json()["target"], 30.5)

    def test_names_are_text(self):
        """Names of trackers, profiles and steps never become part of the page (a device needs no login)."""
        w = self.window()
        bad, r = "<img src=x onerror=window.hit=1>", w.ctx.request
        r.post(S.url + "/api/track", data={"id": bad, "temp": 12, "power": bad})
        r.post(S.url + "/api/profile", data={"points": [{"t": 0, "name": bad, "setpoints": {"target": 30}}]})
        r.post(S.url + "/api/profiles/" + "%3C%2Foption%3E%3C%2Fselect%3E%3Cimg%20src%3Dx%20onerror%3Dwindow.hit%3D1%3E", data={"points": []})
        r.post(S.url + "/api/profile/start")
        r.post(S.url + "/api/poll", data={"core": 30, "chamber": 31, "rh": 80, "fan": bad})
        for h in ("fermenter", "tracker", "home", "system"):
            w.open(h)
            w.page.wait_for_timeout(200)
            self.assertIsNone(w.page.evaluate("window.hit || null"), h)
            self.assertEqual(w.page.locator('img[src="x"]').count(), 0, h)
        self.clean(w)


class Accounts(Case):
    """With accounts: what a role may not do is not offered, and its pages load without a refused request."""

    @classmethod
    def setUpClass(cls):
        cls.s = Server()
        cls.addClassCleanup(cls.s.close)
        Demo(cls.s.url).fill()
        cls.pw = os.urandom(9).hex()
        jar = urllib.request.build_opener(urllib.request.HTTPCookieProcessor())

        def post(path, body):
            jar.open(urllib.request.Request(cls.s.url + path, json.dumps(body).encode(), {"Content-Type": "application/json"})).close()
        post("/api/auth/setup", {"login": "admin", "name": "Admin", "password": cls.pw})
        for role in ("read", "document", "write"):
            post("/api/users", {"login": role, "name": role, "role": role, "password": cls.pw})

    def role(self, login):
        w = self.window(url=self.s.url)
        w.expect = ("401",)                                                  # the login page itself
        w.page.goto(self.s.url)
        w.page.fill("#lg", login)
        w.page.fill("#pw", self.pw)
        w.page.keyboard.press("Enter")
        w.page.wait_for_selector("#view-home:not([hidden])")
        w.settle()
        w.expect = ()
        for h in pages():
            with self.subTest(role=login, page=h):
                w.faults.clear()
                w.open(h)
                self.clean(w)
                self.assertEqual(w.page.evaluate(PLAIN), [], "fields without a style")
                if login in ("read", "document"):
                    self.assertEqual(w.page.locator(".need-write:visible").count(), 0)
                if login == "read":
                    self.assertEqual(w.page.locator(".need-doc:visible").count(), 0)
        return w

    def test_read(self):
        self.role("read")

    def test_document(self):
        self.role("document")

    def test_write(self):
        self.role("write")

    def test_admin(self):
        self.role("admin")


if __name__ == "__main__":
    unittest.main()
