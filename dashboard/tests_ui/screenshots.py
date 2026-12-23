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
import json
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


def waters(browser, url, demo, ids):
    """Chapter 9: the water calculator for a template, a target profile."""
    c, api = Camera(browser, url, demo, ids), demo.api
    for i in api("GET", "/api/inventory")["items"]:              # two waters of the example and the distilled one
        if i["category"] == "water" and i["name"].startswith("Distilled"):
            api("PUT", f"/api/inventory/items/{i['id']}", {**i, "price": .25})
        elif i["category"] == "water":
            api("DELETE", f"/api/inventory/items/{i['id']}")
    known = {"NO3": 2, "Fe": .005, "Mn": .002, "Si": 8}
    made = []
    for name, kind, price, vals in (
            ("Example tap water", "tap", .003, {"Ca": 62, "Mg": 7, "Na": 21, "K": 2.4, "Cl": 34, "SO4": 41, "HCO3": 172, "pH": 7.6}),
            ("Example soft water", "bottled", .35, {"Ca": 6, "Mg": 1.4, "Na": 4, "K": .7, "Cl": 5, "SO4": 7, "HCO3": 16, "pH": 6.8})):
        made.append(api("POST", "/api/inventory/items", {"category": "water", "name": name, "unit": "L", "price": price,
                                                          "data": {"kind": kind, "analysis": "Example", **known, **vals}})["id"])
    for key, formula, name, price in (("epsom", "MgSO4·7H2O", "Epsom salt MgSO4·7H2O", 9), ("k2so4", "K2SO4", "Potassium sulfate K2SO4", 24),
                                      ("gypsum", "CaSO4·2H2O", "Gypsum CaSO4·2H2O", 8), ("nacl", "NaCl", "Table salt NaCl", 2)):
        made.append(api("POST", "/api/inventory/items", {"category": "chem", "name": name, "unit": "g", "price": price,
                                                          "data": {"kind": "salt", "formula": formula, "water_salt": key}})["id"])
    api("PUT", "/api/water/settings", {"salts": ["epsom", "k2so4", "gypsum", "nacl"]})
    c.open(f"water/calc/template/{ids['template']}")
    c.w.settle(quiet=900)
    c.shot("water_input", card("Water calculator"))
    c.shot("water_result", card("Suggestions"))
    c.open("water/profile/okuda2022")
    c.shot("water_profile", card("Limits"))
    for i in made:
        api("DELETE", f"/api/inventory/items/{i}")
    c.close()


def stock(browser, url, demo, ids):
    """Chapter 10: the inventory, a lot, the costs of a batch, the trace of a lot (pro mode)."""
    c, api = Camera(browser, url, demo, ids), demo.api
    items = {i["name"]: i for i in api("GET", "/api/inventory")["items"]}
    lot = lambda name, k=-1: items[name]["lots"][k]["id"]
    c.open("inventory")
    c.shot("stock_list", "#view-inventory", height=900)
    c.open(f"inventory/{ids['rice']}")
    c.shot("stock_item", "#view-inventory")
    c.click("#ivRec")
    c.fill(lCode="R-103", lQty="25", lTotal="185")
    c.shot("stock_receipt", "dialog[open]")
    b = demo.batch("Junmai No. 6", start=36, days=16)
    p, t0 = f"/api/batches/{b}", demo.now - 36 * DAY
    ev = lambda kind, day, **data: api("POST", p + "/events", {"kind": kind, "ts": t0 + day * DAY, "data": data})
    for e in api("GET", p + "/events"):                         # what went in, from lots
        d = e["data"]
        if e["kind"] == "rice":
            d.update(inv_lot=lot("Yamada Nishiki 60 %"), **({"kin_g": 1.8, "kin_lot": lot("Koji-kin white")} if d["kind"] == "koji" else {}))
        elif e["kind"] == "addition":
            d["water_from"] = [{"inv_lot": lot("Example spring"), "ml": d["water_ml"]}]
            if d["stage"] == "Moto":
                d["extras"] = [{"name": "Lactic acid", "amount": 2.8, "unit": "g", "inv_lot": lot("Lactic acid 80 %")},
                               {"name": "Yeast", "amount": 4.2, "unit": "g", "inv_lot": lot("Sake yeast No. 7 dry")}]
        else:
            continue
        api("PUT", f"{p}/events/{e['id']}", {"kind": e["kind"], "ts": e["ts"], "data": d, "note": e.get("note") or ""})
    ev("press", 33, volume_l=5, abv=16.8, kasu_g=1450)
    ev("dilution", 34, water_ml=250, target_abv=16, water_from=[{"inv_lot": lot("Example spring"), "ml": 250}])
    ev("consume", 34.5, rows=[{"inv_lot": lot("Filter paper"), "qty": 2}])
    st = ev("step", 35, step="bottling", lot="L-6", pack=[{"inv_lot": lot("Bottle 720 ml clear"), "qty": 7}],
            bottles=[{"size_ml": 720, "count": 7, "inv_item": "new"}])
    sake = api("GET", f"/api/inventory/items/{st['data']['bottles'][0]['inv_item']}")["lots"][0]["id"]
    api("POST", f"/api/inventory/lots/{sake}/moves", {"kind": "out", "qty": 4, "partner_id": ids["buyer"], "note": "DN 2"})
    c.open(f"batches/{b}/costs")
    c.shot("stock_costs", card("Costs"))
    api("PUT", "/api/prefs", {"mode": "pro"})
    c.open(f"inventory/trace/{lot('Yamada Nishiki 60 %')}")
    c.shot("stock_trace", "#view-inventory")
    c.open(f"batches/{b}/trace")
    c.shot("stock_batch_trace", card("Trace"))
    api("PUT", "/api/prefs", {"mode": "normal"})
    c.close()


def lab(browser, url, demo, ids):
    """Chapter 11: pasteurisation, titration, the calculators."""
    c, api = Camera(browser, url, demo, ids), demo.api
    c.open("pasteur")
    c.shot("lab_pasteur", card("Pasteurisation"))
    c.shot("lab_hold", card("Hold at the peak"))
    lot = lambda name, unit, code, qty: api("POST", "/api/inventory/items/%d/lots" % api("POST", "/api/inventory/items", {
        "category": "chem", "name": name, "unit": unit, "data": {"kind": "reagent"}})["id"], {
        "code": code, "qty": qty, "received": demo.now - 20 * DAY})["lots"][-1]["id"]
    naoh, etoh = lot("NaOH solution 0.1 mol/L", "ml", "N-4", 1000), lot("Ethanol 96 %", "ml", "E-2", 1000)
    khp = lot("KHP", "g", "K-1", 50)
    rec = lambda kind, day, **data: api("POST", "/api/lab/records", {"kind": kind, "ts": demo.now - day * DAY, "data": data})
    rec("naoh_factor", 9, naoh_lot=naoh, khp_lot=khp, rows=[{"mg": 172.4, "ml": 8.41}, {"mg": 171.0, "ml": 8.36}])
    rec("ethanol_blank", 9, etoh_lot=etoh, naoh_lot=naoh, etoh_pct=96, rows=[.03, .04])
    c.open("titration")
    c.click("#tiNew")
    c.fill(tfSample="Genshu", tfSmv="3", tfAbv="16", tfB1="1.52", tfB2="1.50", tfA1="1.36", tfA2="1.40")
    c.w.settle(quiet=900)
    c.shot("lab_titration", card("Titration"))
    c.open("calc")
    c.page.locator("input[name='qMode'][value='flask']").check()
    c.page.select_option("#qFlask", "Pycnometer 10 ml")
    c.fill(qBrix="13.8", qSample="27.33")
    c.w.settle(quiet=900)
    c.shot("lab_quick", card("Quick analysis"))
    row = lambda i, **kw: [c.page.fill(f"#bdRows tr[data-i='{i}'] [data-c='{k}']", str(v)) for k, v in kw.items()]
    row(0, name="Genshu", volume_l=5, abv=17.2, smv=2, acidity=1.7)
    c.page.fill("[data-tg='abv']", "15.5")
    c.w.settle(quiet=900)
    c.shot("lab_blend", card("Blending"))
    c.close()


def yeast(browser, url, demo, ids):
    """Chapter 13: the fields of a yeast, the row of the additions."""
    c, api = Camera(browser, url, demo, ids), demo.api
    item = next(i for i in api("GET", "/api/inventory")["items"] if i["name"] == "Sake yeast No. 7 dry")
    api("PUT", f"/api/inventory/items/{item['id']}", {**item, "data": {"kind": "yeast", "species": "Saccharomyces cerevisiae", "strain": "Kyokai No. 7",
                                                                        "form": "dry", "cfu_g": 1e10, "pitch_rate": 3e9}})
    c.open(f"inventory/{item['id']}")
    c.click("#ivEdit")
    c.shot("yeast_item", "#ivHead")
    c.close()


def connect(browser, url, demo, ids):
    """Chapter 15: Claude, notifications, sensors of Home Assistant, other systems. Nothing is saved: only typed in."""
    c = Camera(browser, url, demo, ids)
    c.w.expect = ("/api/ha",)
    home = "http://192.168.1.50:8080"
    # the address of the example network instead of this test server's
    named = lambda: c.page.evaluate("""([a, b]) => { const w = document.createTreeWalker(document.querySelector('#view-system'), 4);
        while (w.nextNode()) w.currentNode.data = w.currentNode.data.replaceAll(a, b).replaceAll(a.slice(7), b.slice(7)); }""", [url, home])
    c.open("system")
    named()
    c.shot("conn_claude", "#accessCard .mgroups:last-of-type")
    c.page.check("#ntOn")
    c.fill(ntTopic="fermenti-example-k7m2x9qd4w")
    c.shot("conn_notify", "#notifyCard .card")
    c.page.check("#hsOn")
    c.click("#haAdd")
    c.fill(hsUrl="http://homeassistant.local:8123", hkCore="sensor.koji_core_temperature", hkCham="sensor.koji_box_temperature", hkRh="sensor.koji_box_humidity")
    c.page.fill("#haCard .htDev", "ha-moromi")
    c.page.fill("#haCard .htTemp", "sensor.moromi_temperature")
    c.shot("conn_ha", "#haCard .card")
    c.shot("conn_other", "#intCard .card")
    c.close()


def people(browser, url, demo, ids):
    """Chapter 14: accounts, rights, change log, backup. The last one: from here on this server wants a login."""
    c = Camera(browser, url, demo, ids)
    c.open("system")
    c.shot("people_setup", "#accessCard .mgroup")
    c.shot("people_backup", "#backupCard .card")
    rice = next(i for i in demo.api("GET", "/api/inventory")["items"] if i["id"] == ids["rice"])
    pw = os.urandom(9).hex()                                         # of the test server only, gone with it

    def login(name):
        jar = urllib.request.build_opener(urllib.request.HTTPCookieProcessor())

        def send(path, body, method="POST"):
            r = urllib.request.Request(url + path, json.dumps(body).encode(), {"Content-Type": "application/json"}, method=method)
            with jar.open(r, timeout=60) as f:
                return json.loads(f.read() or b"null")
        if name != "anna":
            send("/api/auth/login", {"login": name, "password": pw})
        return send
    anna = login("anna")
    anna("/api/auth/setup", {"login": "anna", "name": "Anna", "password": pw})
    for who, name, role in (("ben", "Ben", "write"), ("chris", "Chris", "document"), ("dana", "Dana", "read")):
        anna("/api/users", {"login": who, "name": name, "role": role, "password": pw})
    ben, chris = login("ben"), login("chris")
    login("dana")
    b = f"/api/batches/{ids['running']}/events"
    m = chris(b, {"kind": "measurement", "ts": demo.now - 3000, "data": {"brix": 13.4, "sg": 1.014, "temp_c": 12.1}})
    chris(b, {"kind": "note", "ts": demo.now - 2400, "note": "Foam is going down", "data": {}})
    chris(f"{b}/{m['id']}", {"ts": demo.now - 3000, "data": {"brix": 13.6, "sg": 1.014, "temp_c": 12.1}}, "PUT")
    ben(f"/api/inventory/items/{ids['rice']}", {**rice, "min_stock": 15}, "PUT")
    c.w.expect = ("401",)
    c.page.goto("about:blank")
    c.page.goto(url)
    c.page.fill("#lg", "anna")
    c.page.fill("#pw", pw)
    c.page.keyboard.press("Enter")
    c.page.wait_for_selector("#view-home:not([hidden])")
    c.open("system")
    c.shot("people_users", "#usersCard .card")
    c.shot("people_changes", "#changesCard .card", height=560)
    c.close()


MANUAL = {"tour": tour, "first": first_batch, "planning": planning, "rice": rice, "moromi_ch": moromi, "after": after,
          "tasting": tasting, "waters": waters, "stock": stock, "lab": lab, "yeast": yeast,
          "connect": connect, "people": people}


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
