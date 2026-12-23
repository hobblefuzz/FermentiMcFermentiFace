"""The pictures of the dashboard for the README and the manual, from example data.

  python tests_ui/screenshots.py [name ...]      all, or those named (README pictures and chapters of the manual)

README: whole pages in a dark and a light version, docs/img/<name>_<theme>.png.
Manual: cards and forms, dark only, docs/manual/img/<name>.png; each chapter is
a function that goes through the pages like a reader (MANUAL).

A server of its own with an empty data folder is started for them (browser.py);
the batches are those of demo.py, the course of the fermenter is computed here
(koji_run). Needs what the tests of the pages need, and Pillow.
"""

import io
import math
import os
import sqlite3
import sys
import time
import urllib.request

from browser import DASH, PHONE, Pages, Server, launch
from demo import Demo

DOCS = os.path.join(os.path.dirname(DASH), "docs")
DAY = 86400
SIZE = {"width": 1280, "height": 820}
# name: page (with the ids of demo.py), height of the picture, what to click before
PICTURES = {
    "home": ("home", 860, None),
    "moromi": ("batches/{running}/moromi", 1130, None),
    "fermenter": ("fermenter", 740, "#view-fermenter button:text-is('24 h')"),
}


def koji_run(db: str, now: float, hours: float = 26):
    """A computed koji run in the log of the fermenter: a box with a heating mat, the rice follows its air slowly;
    controlled like the firmware (target of the core, brake of the chamber)."""
    core, air, rh, heat, brake, rows, dt = 27.0, 25.0, 88.0, False, False, [], 10
    for i in range(int(hours * 3600 / dt)):
        h = i * dt / 3600
        target = 32 if h < 10 else 36 if h < 18 else 40
        if air >= target + 3:
            brake = True
        elif air <= target:
            brake = False
        if core <= target - .3 or air <= target - 4:
            heat = True
        elif core >= target:
            heat = False
        on = heat and not brake
        fan = 35 if core > target + .4 else 0
        own = .00016 * min(1, h / 12)                           # the koji's own heat
        air += dt * ((.011 if on else 0) - (air - 21) * (.00035 + fan * .00002) + (core - air) * .0006)
        core += dt * ((air - core) * .00055 + own)
        rh += dt * ((90 - 1.1 * h - rh) * .0012 - fan * .0012) + (.12 if i % 7 == 0 else -.02)
        if i % 6 == 0:
            rows.append((now - hours * 3600 + i * dt, round(core, 2), round(air, 2), round(min(99, rh), 1), int(on), fan, fan,
                         "-T-" if fan else "OFF"))
    tank = lambda d: (9.3 + 1.1 * min(d, 5) if d < 6 else 14.8 - .7 * (d - 6)) + .12 * math.sin(6.3 * d)      # the moromi since Tomezoe
    c = sqlite3.connect(db)
    c.executemany("INSERT INTO telemetry (ts,core,chamber,rh,heater,fan1,fan2,fan) VALUES (?,?,?,?,?,?,?,?)", rows)
    c.executemany("INSERT INTO tracker (ts,device,temp,batt) VALUES (?,?,?,?)",
                  [(now - 8.9 * DAY + k * 1800, "moromi", round(tank(k / 48), 2), 3.95) for k in range(int(8.9 * 48))])
    c.commit()
    c.close()
    return rows[-1]


def prepare(srv: Server) -> tuple[Demo, dict]:
    now = time.time()
    demo = Demo(srv.url, now)
    ids = demo.fill()
    for b in (ids["running"], ids["young"]):                    # what is over is ticked off
        for t in demo.api("GET", f"/api/batches/{b}/schedule")["tasks"]:
            if t.get("ts") and t["ts"] < now and not t.get("done_ts"):
                demo.api("POST", f"/api/batches/{b}/events", {"kind": "task", "ts": t["ts"], "data": {"task": t["id"]}})
    _, core, air, rh, heat, f1, f2, fan = koji_run(os.path.join(srv.tmp.name, "data", "telemetry.db"), now)
    demo.api("POST", "/api/poll", {"core": core, "chamber": air, "rh": rh, "heater": heat, "fan1": f1, "fan2": f2, "fan": fan})
    urllib.request.urlopen(srv.url + "/api/backup/download", timeout=60).read()      # no reminder above the pages
    return demo, ids


def save(png: bytes, path: str) -> str:
    from PIL import Image
    im = Image.open(io.BytesIO(png)).convert("RGB").quantize(256, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    path = os.path.join(DOCS, path + ".png")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    im.save(path, optimize=True)
    return f"{os.path.relpath(path, DOCS)} {os.path.getsize(path) // 1024} KB"


# ───────────────────────────────────────── the manual
class Camera:
    """Goes through the pages and takes pictures of parts of them."""

    def __init__(self, browser, url, demo, ids, size=SIZE):
        self.w, self.demo, self.ids = Pages(browser, url, size, device_scale_factor=1.5), demo, ids
        self.page = self.w.page

    def open(self, hash_):
        self.page.goto("about:blank")
        self.w.open(hash_)

    def click(self, sel):
        self.page.locator(sel).first.click()
        self.w.settle()

    def fill(self, **fields):
        for k, v in fields.items():
            self.page.fill("#" + k, str(v))

    def shot(self, name, sel=None, height=None, pad=8):
        """The window, or the part `sel` (its first `height` px) with a margin."""
        self.page.wait_for_timeout(350)
        if not sel:
            return print(save(self.page.screenshot(), "manual/img/" + name))
        full = self.page.evaluate("document.documentElement.scrollHeight")             # nothing pinned lies over the part
        self.page.set_viewport_size({"width": SIZE["width"], "height": max(2600, full + 200)})
        self.page.add_style_tag(content="#timerDock { visibility: hidden !important }")
        self.page.evaluate("scrollTo(0, 0)")
        self.page.wait_for_timeout(350)
        b = self.page.locator(sel).first.bounding_box()
        clip = {"x": max(0, b["x"] - pad), "y": max(0, b["y"] - pad), "width": b["width"] + 2 * pad,
                "height": height or b["height"] + 2 * pad}
        print(save(self.page.screenshot(clip=clip), "manual/img/" + name))
        self.page.set_viewport_size(SIZE)

    def close(self):
        if self.w.faults:
            print("faults:", self.w.faults)
        self.w.close()


card = lambda title: f"section.card:has(h2:text-is('{title}')):visible"


def first_batch(browser, url, demo, ids):
    """Chapter 2: one batch from the template to the tasting, shown at several ages."""
    c, name, api = Camera(browser, url, demo, ids), "My first batch", demo.api
    age = lambda **kw: demo.batch(name, **kw)
    c.open(f"templates/{ids['template']}")
    c.shot("first_size", card("Size & ratios"))
    c.shot("first_template", card("Stages"))
    b = age()
    c.open(f"batches/{b}/stages")
    c.click("#bStart")
    c.shot("first_start", ".batchhd", height=165)
    c.click("#bStartGo")
    c.shot("first_schedule", card("Schedule"), height=520)
    c.click("main button:text-is('Log'):visible")
    c.shot("first_addition", card("Stages & additions"), height=585)
    c.open(f"batches/{b}/rice")
    c.click("main button:text-is('+ Rice lot')")
    c.fill(lInput="227")
    c.shot("first_rice", card("Rice lots"), height=590)
    api("DELETE", f"/api/batches/{b}")

    b = age(start=20.4, days=8)
    api("PUT", f"/api/batches/{b}/reference", {"reference": ids["reference"]})
    c.open(f"batches/{b}/moromi")
    c.click("#bLog")
    c.fill(fSg="1.0204", fBrix="11.3", fTemp="14.6")
    c.w.settle(quiet=700)
    c.shot("first_measurement", "dialog[open]")
    c.page.keyboard.press("Escape")
    c.open(f"batches/{b}/moromi")
    c.shot("first_course", card("Course"))
    c.shot("first_forecast", card("Forecast"))
    c.open(f"batches/{b}/stages")
    c.click("main button:text-is('+ Pressing')")
    c.fill(yVol="4.6", yAbv="16.4", yKasu="1450")
    c.shot("first_pressing", card("Pressing & after"), height=505)
    api("DELETE", f"/api/batches/{b}")

    b = age(start=130, days=16)
    demo.finish(b, 130)
    c.open(f"batches/{b}/stages")
    c.shot("first_after", card("Pressing & after"))
    c.open(f"batches/{b}/product")
    c.shot("first_yield", card("Yield"))
    c.shot("first_tasting", card("Tastings"), height=560)
    api("DELETE", f"/api/batches/{b}")
    c.close()


def tour(browser, url, demo, ids):
    """Chapter 1: how the pages are built."""
    c = Camera(browser, url, demo, ids)
    c.open(f"batches/{ids['running']}/moromi")
    c.click(".batchhd details.menu summary")
    c.shot("tour_batch", ".batchhd", height=400)
    c.open("system")
    c.shot("tour_settings", card("Settings"))
    c.close()
    c = Camera(browser, url, demo, ids, PHONE)
    c.open("home")
    c.shot("tour_phone")
    c.close()


def planning(browser, url, demo, ids):
    """Chapter 4: the rest of the template, the schedule and its shifts, the check of the stock."""
    c, api = Camera(browser, url, demo, ids), demo.api
    t = f"templates/{ids['template']}"
    c.open(t)
    c.shot("plan_additions", card("Additions"))
    c.shot("plan_targets", card("Targets & analysis"))
    c.shot("plan_process", card("Process"))
    c.shot("plan_tasks", card("Schedule"), height=470)
    b = demo.batch("Junmai No. 6", start=9.2)
    c.open(f"batches/{b}/stages")
    c.click(".anc[data-a='Tomezoe']")
    c.shot("plan_shift", card("Schedule"), height=480)
    api("DELETE", f"/api/batches/{b}")
    uid = {i["name"]: i["uid"] for i in api("GET", "/api/inventory")["items"]}
    adds = api("GET", f"/api/templates/{ids['template']}")["plan"]["additions"]
    for x in adds:
        x["item"] = {"lactic": uid["Lactic acid 80 %"], "yeast": uid["Sake yeast No. 7 dry"]}.get(x["id"])
    stock = uid["Yamada Nishiki 60 %"]
    b = demo.batch("Junmai No. 6", plan={"additions": adds, "links": {"koji_rice": stock, "kakemai": stock, "koji_kin": uid["Koji-kin white"]},
                                         "size": {"mode": "rice", "rice_g": 40000}})
    c.open(f"batches/{b}/costs")
    c.shot("plan_stock", card("Inventory check"))
    api("DELETE", f"/api/batches/{b}")
    c.close()


def rice(browser, url, demo, ids):
    """Chapter 5: weights of the rice, the koji run of the fermenter."""
    c, api = Camera(browser, url, demo, ids), demo.api
    b = demo.batch("Junmai No. 6", start=6.1)
    weigh = lambda g: {"gross_g": g + 250, "tares": [{"name": "Bowl", "g": 250}]}
    api("POST", f"/api/batches/{b}/events", {"kind": "rice", "ts": demo.now - 6 * DAY, "data": {
        "kind": "kakemai", "name": "Moto", "input_g": 227, "soak_h": 5, "steam_min": 50, "weights": {"soaked": weigh(294), "steamed": weigh(329)}}})
    c.open(f"batches/{b}/rice")
    c.click("tr[data-lot] td.wcell[data-q$=':dried']")
    c.page.locator("#qForm [data-tare]").first.check()
    c.page.fill("#qForm [data-gross]", "1312")
    c.w.settle(quiet=700)
    c.shot("rice_weigh", card("Rice lots"))
    c.click("#qCancel")
    if c.page.locator(".kLink").count():
        c.click(".kLink")
    c.shot("rice_koji", card("Koji runs"))
    api("DELETE", f"/api/batches/{b}")
    c.close()


def moromi(browser, url, demo, ids):
    """Chapter 6: table, settings and charts of the measurements, a reference course."""
    c = Camera(browser, url, demo, ids)
    c.open(f"batches/{ids['running']}/moromi")
    c.shot("moromi_table", card("Measurements"))
    c.click("#measCard details.calib summary")
    c.shot("moromi_settings", card("Measurements"), height=420)
    c.shot("moromi_charts", card("Analysis"))
    c.open(f"references/{ids['reference']}")
    c.shot("moromi_reference", card("Course"))
    c.close()


def after(browser, url, demo, ids):
    """Chapter 7: dilution, pasteurisation and bottling."""
    c, api = Camera(browser, url, demo, ids), demo.api
    b = demo.batch("Junmai No. 6", start=36, days=16)
    t0 = demo.now - 36 * DAY
    api("POST", f"/api/batches/{b}/events", {"kind": "press", "ts": t0 + 33 * DAY, "data": {"volume_l": 5, "abv": 16.8, "kasu_g": 1450}})
    c.open(f"batches/{b}/stages")
    c.click("#fsDil")
    c.fill(yWater="250", yTgt="16")
    c.shot("after_dilution", card("Pressing & after"), height=560)
    c.click("#yCancel")
    c.click("#fsAdd")
    c.page.select_option("#fsStep", "hiire")
    c.fill(fsTemp="65", fsHold="5", fsVol="5.1")
    c.shot("after_pasteurisation", card("Pressing & after"), height=640)
    c.page.select_option("#fsStep", "bottling")
    c.page.fill("[data-bc='0']", "7")
    c.fill(fsLot="L-6")
    c.shot("after_bottling", card("Pressing & after"), height=800)
    api("DELETE", f"/api/batches/{b}")
    c.close()


def tasting(browser, url, demo, ids):
    """Chapter 8: analyses and tastings, sakes side by side, batches side by side."""
    c = Camera(browser, url, demo, ids)
    c.open(f"batches/{ids['finished']}/product")
    c.shot("taste_analyses", card("Sake analyses"))
    c.shot("taste_result", card("Tastings"))
    c.click("#tsAdd")
    c.shot("taste_form", card("Tastings"), height=900)
    c.open("sensory")
    c.shot("taste_sakes", card("Sakes & tastings"))
    for name in ("Example Daiginjo", "Example A", "Example F"):
        c.page.locator(f"tr:has(td.nm b:text-is('{name}')) input[type=checkbox]").check()
    c.click("#snCmp")
    c.shot("taste_compare", "main section.card:visible", height=900)
    done = [b["id"] for b in demo.api("GET", "/api/batches") if b["status"] == "finished"][:4]
    c.open("analysis/" + ",".join(map(str, done)))
    for k in (0, 2):
        c.page.locator("[data-hi]").nth(k).click()
        c.w.settle()
    c.shot("taste_courses", card("Courses"))
    c.shot("taste_figures", card("Key figures"), height=520)
    c.close()


MANUAL = {"tour": tour, "first": first_batch, "planning": planning, "rice": rice, "moromi_ch": moromi, "after": after,
          "tasting": tasting}


def readme(browser, url, ids, names):
    for theme in ("dark", "light"):
        p = Pages(browser, url, SIZE, device_scale_factor=1.5)
        p.ctx.add_init_script(f"if (location.protocol !== 'about:') localStorage.setItem('fmcff_theme', '{theme}')")
        for n in names:
            page, height, click = PICTURES[n]
            p.page.set_viewport_size({**SIZE, "height": height})
            p.page.goto("about:blank")
            p.open(page.format(**ids))
            if click:
                p.page.click(click)
                p.settle()
            p.page.wait_for_timeout(300)
            print(save(p.page.screenshot(), f"img/{n}_{theme}"))
        if p.faults:
            print("faults:", p.faults)
        p.close()


def main(names):
    from playwright.sync_api import sync_playwright
    srv = Server()
    try:
        demo, ids = prepare(srv)
        with sync_playwright() as play:
            b = launch(play)
            readme(b, srv.url, ids, [n for n in names if n in PICTURES])
            for n in names:
                if n in MANUAL:
                    MANUAL[n](b, srv.url, demo, ids)
            b.close()
    finally:
        srv.close()


if __name__ == "__main__":
    known = [*PICTURES, *MANUAL]
    wrong = [n for n in sys.argv[1:] if n not in known]
    if wrong:
        sys.exit(f"unknown: {', '.join(wrong)}\n{__doc__}\n{', '.join(known)}")
    main(sys.argv[1:] or known)
