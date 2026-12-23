"""The pictures of the dashboard for the documentation, from example data.

  python tests_ui/screenshots.py [name ...]      all pictures, or those named (PICTURES)

Each in a dark and a light version, written to docs/img/. A server of its own
with an empty data folder is started for them (browser.py); the batches are
those of demo.py, the course of the fermenter is computed here (koji_run).
Needs what the tests of the pages need, and Pillow.
"""

import io
import os
import sqlite3
import sys
import time
import urllib.request

from browser import DASH, Pages, Server, launch
from demo import Demo

OUT = os.path.join(os.path.dirname(DASH), "docs", "img")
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
    c = sqlite3.connect(db)
    c.executemany("INSERT INTO telemetry (ts,core,chamber,rh,heater,fan1,fan2,fan) VALUES (?,?,?,?,?,?,?,?)", rows)
    c.executemany("INSERT INTO tracker (ts,device,temp,batt) VALUES (?,?,?,?)",
                  [(now - 86400 + k * 1800, "moromi", round(12.4 + .5 * k / 48 + .1 * (k % 3), 2), 3.95) for k in range(48)])
    c.commit()
    c.close()
    return rows[-1]


def prepare(srv: Server) -> dict:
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
    return ids


def save(png: bytes, name: str) -> int:
    from PIL import Image
    im = Image.open(io.BytesIO(png)).convert("RGB").quantize(256, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    path = os.path.join(OUT, name + ".png")
    im.save(path, optimize=True)
    return os.path.getsize(path)


def main(names):
    from playwright.sync_api import sync_playwright
    srv = Server()
    try:
        ids = prepare(srv)
        with sync_playwright() as play:
            b = launch(play)
            for theme in ("dark", "light"):
                p = Pages(b, srv.url, SIZE, device_scale_factor=1.5)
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
                    print(f"{n}_{theme}.png", save(p.page.screenshot(), f"{n}_{theme}") // 1024, "KB")
                if p.faults:
                    print("faults:", p.faults)
                p.close()
            b.close()
    finally:
        srv.close()


if __name__ == "__main__":
    wrong = [n for n in sys.argv[1:] if n not in PICTURES]
    if wrong:
        sys.exit(f"unknown: {', '.join(wrong)}\n{__doc__}\n{', '.join(PICTURES)}")
    main(sys.argv[1:] or list(PICTURES))
