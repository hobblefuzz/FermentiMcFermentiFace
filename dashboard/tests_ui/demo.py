"""Example data for a dashboard: batches in every state, inventory, sakes,
references, lab records, trackers. Used by the tests of the pages (test_ui.py)
and for screenshots; everything goes through the REST API.

  python tests_ui/demo.py http://localhost:8080      an EMPTY dashboard, never one in use
"""

import datetime
import json
import random
import sys
import time
import urllib.error
import urllib.request

DAY = 86400


class Demo:
    def __init__(self, base: str, now: float | None = None):
        self.base, self.now, self.rnd, self.id = base.rstrip("/"), now or time.time(), random.Random(4), {}

    def api(self, method, path, body=None):
        r = urllib.request.Request(self.base + path, None if body is None else json.dumps(body).encode(),
                                   {"Content-Type": "application/json"}, method=method)
        try:
            with urllib.request.urlopen(r, timeout=60) as f:
                return json.loads(f.read() or b"null")
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"{method} {path}: {e.code} {e.read()[:300].decode()}") from None

    def day(self, n):
        return (datetime.date.today() + datetime.timedelta(days=n)).isoformat()

    # ------------------------------------------------------------ inventory
    def inventory(self):
        api = self.api
        partner = lambda name, roles, **contact: api("POST", "/api/partners", {"name": name, "roles": roles, "contact": contact})["id"]
        mill = partner("Example Rice Mill", ["manufacturer", "supplier"], city="Kobe", country="Japan", email="mill@example.com")
        lab = partner("Example Lab Supply", ["supplier"], city="Berlin", person="A. Example")
        bar = partner("Example Bar", ["buyer"], city="Berlin", zip="10115")

        def item(cat, name, unit, price=None, data=None, low=None, sup=None):
            return api("POST", "/api/inventory/items", {"category": cat, "name": name, "unit": unit, "price": price,
                                                        "data": data or {}, "min_stock": low, "supplier_id": sup})["id"]

        def lot(i, code, qty, price, received=-20, best_before=None, sup=None):
            return api("POST", f"/api/inventory/items/{i}/lots", {
                "code": code, "qty": qty, "price": price, "received": self.now + received * DAY, "supplier_id": sup,
                "best_before": None if best_before is None else self.day(best_before)})["lots"][-1]["id"]

        rice = item("rice", "Yamada Nishiki 60 %", "kg", 7.5, {"variety": "Yamada Nishiki", "polish_pct": 60}, 10, mill)
        old, new = lot(rice, "R-101", 10, 7.2, -90, 12, mill), lot(rice, "R-102", 20, 7.5, -10, 300, mill)
        api("POST", f"/api/inventory/lots/{old}/moves", {"kind": "count", "counted": 8.4, "note": "after cleaning"})
        api("POST", f"/api/inventory/lots/{new}/moves", {"kind": "out", "qty": 2, "partner_id": bar, "ts": self.now - DAY, "note": "DN 1"})
        koji = item("micro", "Koji-kin white", "g", None, {}, 50, lab)
        lot(koji, "KIN-7", 60, 900, -200, 40, lab)
        yeast = item("micro", "Sake yeast No. 7 dry", "g", 400, {"form": "dry", "cfu_g": 1e10})
        lot(yeast, "Y-1", 25, 400, -60, 200)
        acid = item("chem", "Lactic acid 80 %", "g", 25, {"purity_pct": 80}, 100)
        lot(acid, "LA-3", 500, 25, -40, 400)
        bottle = item("pack", "Bottle 720 ml clear", "pcs", .9, {"colour": "clear", "size_ml": 720}, 48)
        lot(bottle, "B1", 60, .9, -30)
        filt = item("cons", "Filter paper", "pcs", .2)
        lot(filt, "", 50, .2, -100)
        spring = item("water", "Example spring", "L", .3, {"Ca": 40, "Mg": 6, "Na": 9, "K": 1.5, "Cl": 12, "SO4": 20,
                                                            "HCO3": 120, "NO3": 2, "pH": 7.4})
        lot(spring, "", 30, .3, -5)
        cellar = item("cellar", "Example Junmai", "pcs")
        lot(cellar, "", 2, 18, -15, 90)
        self.id.update(rice=rice, rice_lot=new, koji_kin=koji, acid=acid, spring=spring, cellar=cellar, partner=mill, buyer=bar)

    # ------------------------------------------------------------ batches
    def batch(self, name, start=None, days=0, be0=8.4, warm=0.0, plan=None, settings=None):
        """A batch started `start` days ago (None: planned) with `days` daily measurements."""
        api, tid = self.api, self.id["template"]
        b = api("POST", "/api/batches", {"name": name, "template_id": tid})
        p = f"/api/batches/{b['id']}"
        if plan or settings:
            api("PUT", p, {"plan": {**b["plan"], **(plan or {})}, "settings": settings or {}})
        if start is None:
            return b["id"]
        t0 = self.now - start * DAY
        ev = lambda kind, day, /, note="", **data: api("POST", p + "/events", {
            "kind": kind, "ts": min(t0 + day * DAY, self.now - 60), "data": data, "note": note})
        api("POST", p + "/start", {"ts": t0})
        am = api("GET", p)["amounts"]
        lots = {}
        for kind, day in (("koji", 5), ("kake", 7)):
            if day < start:
                dry = 900 if kind == "koji" else 2600
                w = {"soaked": dry * 1.28, "steamed": dry * 1.38, **({"dekoji": dry * 1.16} if kind == "koji" else {})}
                lots[kind] = ev("rice", day, kind=kind, name=f"{kind.capitalize()} 1", input_g=dry, soak_h=8, steam_min=50,
                                weights={k: {"gross_g": round(v + 250), "tares": [{"name": "Bowl", "g": 250}]} for k, v in w.items()})
        stages = [s for s in am["stages"] if s["name"] in ("Moto", "Hatsuzoe", "Nakazoe", "Tomezoe")]
        for s in stages:
            if s["day"] < start:
                ev("addition", s["day"] + .4, stage=s["name"], kakemai_g=round(s["kakemai_g"]), koji_g=round(s["koji_g"]),
                   water_ml=round(s["water_ml"]))
        for d in range(days):
            be = be0 * (.89 ** max(0, d - 1)) - .1 * d
            sg, abv = 144.3 / (144.3 - be), min(17.5, 1.5 + (.95 + warm / 20) * d)
            brix = (abv + 1.794 + 2.703 * (145 - 145 / sg)) / 1.646
            ev("measurement", 11.5 + d, brix=round(brix, 1), sg=round(sg, 4), temp_c=round(9 + warm + min(d, 5) + self.rnd.random(), 1),
               note="foam falls" if d == 5 else "")
        for t in api("GET", p + "/schedule")["tasks"]:
            if t.get("ts") and t["ts"] < self.now - .6 * DAY and not t.get("done_ts") and not t.get("action"):
                api("POST", p + "/events", {"kind": "task", "ts": t["ts"], "data": {"task": t["id"]}})
        return b["id"]

    def finish(self, bid, start, k=0):
        """Pressing, pasteurisation, bottling, an analysis and two tastings; the batch is finished."""
        t0, p = self.now - start * DAY, f"/api/batches/{bid}"
        ev = lambda kind, day, /, **data: self.api("POST", p + "/events", {"kind": kind, "ts": t0 + day * DAY, "data": data})
        ev("press", 33, volume_l=5 + .2 * k, abv=16.8, kasu_g=1450)
        ev("dilution", 34, water_ml=250, target_abv=16)
        ev("step", 35, step="oribiki", volume_l=5.1 + .2 * k)
        ev("step", 36, step="hiire", temp_c=65, hold_min=5)
        ev("step", 60, step="bottling", bottles=[{"size_ml": 720, "count": 7}], lot=f"L-{bid}")
        ev("analysis", 40, sample="genshu", density_by="sg", sg=round(.996 + .002 * k, 4), abv_by="measured",
           abv_method="ebulliometer", abv=round(16.1 + .2 * k, 1), acidity=round(1.5 + .15 * k, 2), amino=1.3, ph=4.3)
        nose = 3.5 - .4 * k                                             # from aromatic to restrained
        for d, r, old in ((61, 7, 0), (90, 7.5 + .25 * k, .5)):
            if d < start:
                ev("tasting", d, taster="Example", sample="bottled", serve_c=10, look="clear", clarity="bright", colour_int="pale",
                   colour="yellow", condition="clean", quality="good", finish_style="kire", rating=r,
                   aromas=[["banana", "melon", "steamed_rice"], ["pear", "steamed_rice", "koji"], ["cereal", "nuts", "caramel"]][k % 3],
                   scores={"nose": nose - old, "sweet": 2.5 - old, "acid": 2 + .2 * k, "umami": 2.5 + old, "bitter": 1.5 - old,
                           "astringent": 1.5 - old, "body": 2 + .25 * k, "alcohol": 2.5, "intensity": 3, "finish": 2.5 + old})
        self.api("POST", p + "/finish", {"ts": t0 + 62 * DAY})

    # ------------------------------------------------------------ the rest
    def rest(self):
        api, now = self.api, self.now
        s = api("POST", "/api/sensory/sakes", {"name": "Example Daiginjo", "data": {
            "brewery": "Example Brewery", "region": "Hyogo", "polish_pct": 45, "abv": 16, "smv": 3, "acidity": 1.4,
            "size_ml": 720, "price": 32, "source": "Example Shop"}, "note": "Bought on a trip."})["sake"]["id"]
        api("POST", f"/api/sensory/sakes/{s}/tastings", {"ts": now - 2 * DAY, "data": {
            "rating": 8, "aromas": ["melon", "pear"], "scores": {"nose": 4, "sweet": 2, "acid": 1.5, "umami": 2, "bitter": 1, "astringent": .5,
                                                                   "body": 2, "alcohol": 2.5, "intensity": 3, "finish": 2}}})
        ref = api("POST", "/api/references", {"name": "Example course", "points": [
            {"mday": 1, "baume": 8, "abv": 1.5}, {"mday": 10, "baume": 3, "abv": 11}, {"mday": 20, "baume": .5, "abv": 16}]})["id"]
        api("PUT", f"/api/batches/{self.id['running']}/reference", {"reference": ref})
        prof = api("POST", "/api/water/profiles", {"name": "Example profile", "from": "okuda2022"})["id"]
        api("PUT", "/api/brewing/instruments", {"tares": [{"name": "Bowl", "g": 250}, {"name": "Cloth", "g": 58}],
                                                "flasks": [{"name": "Pycnometer 10 ml", "empty_g": 16.84, "water_g": 27.15}]})
        run = api("POST", "/api/lab/records", {"kind": "pasteurisation", "name": "Example run", "ts": now - 40 * DAY, "data": {
            "mode": "phases", "phases": [{"t_start": 20, "t_end": 65, "rate": 1.5}, {"t_start": 65, "hold": 5}]}})["id"]
        for t in (12.6, 12.8):
            api("POST", "/api/track", {"id": "moromi", "temp": t, "batt": 3.9})
        api("POST", "/api/poll", {"core": 36.8, "chamber": 34.4, "rh": 78, "heater": 1, "fan1": 20, "fan2": 0})
        self.id.update(sake=s, reference=ref, profile=prof, run=run)

    def fill(self) -> dict:
        self.id["template"] = self.api("GET", "/api/templates")[0]["id"]
        self.inventory()
        for k in range(6):
            st = 120 + 25 * k
            b = self.batch(f"Example {chr(65 + k)}", st, 14 + k % 4, 7.6 + .3 * k, (k * 3 % 6) * .8,
                           {"koji_pct": 20 + 1.5 * k, "water_pct": 125 + 4 * (k * 2 % 5)})
            self.finish(b, st, k)
            self.id.setdefault("finished", b)
            self.id["finished2"] = b
        self.id["running"] = self.batch("Junmai No. 3", 20.4, 8, settings={"tracker": "moromi"})
        self.id["young"] = self.batch("Junmai No. 4", 2.3)
        self.id["planned"] = self.batch("Kimoto No. 5")
        self.rest()
        return self.id


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    print(Demo(sys.argv[1]).fill())
