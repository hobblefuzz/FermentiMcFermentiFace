"""Records from somebody's own spreadsheets -> what the import of brewing.py and
the inventory take (written by sheet_api.py, offered over MCP by mcp_server.py).

The exchange format of the dashboard is made for dashboards: unix times,
uids, plans in shares. Here everything is as a brewer writes it down:

  recipes   stages with amounts (g, ml) or shares (%), additions, schedule
  batches   a recipe, start and end, and lists of what was measured and done
  partners  manufacturers, suppliers, buyers
  items     inventory: items of a category with their lots
  sakes     sakes not brewed here, with their tastings

FIELDS holds every field with its type and meaning: the reader takes no
other, and import_guide.py writes the guide from it, so the two cannot
drift apart. A list may be given as objects or, shorter, as a table
{"columns": [...], "rows": [[...]]}.

Nothing is guessed silently: a field nobody knows, a value of the wrong kind
or an amount that does not add up is a problem (all of them are collected,
each with its place); whatever had to be assumed is a warning.
"""

from __future__ import annotations

import datetime
import difflib
import unicodedata
import uuid
from dataclasses import dataclass, field

from . import analysis as A
from . import batch as B
from . import finishing as FN
from . import inventory as I
from . import plan as P
from . import reference as RF
from . import schedule as S
from . import sensory as SN
from . import tasting as TS

DAY = 86400.0
KINDS = ("recipes", "batches", "partners", "items", "sakes")
MAX_ROWS = 20000                      # of one list
SHARE_SLIP = 1.0                      # shares may miss 100 % by this much (rounding): they are scaled


@dataclass
class F:
    """A field: its type, what it means, whether it is needed, its limits or options."""
    type: str
    what: str = ""
    need: bool = False
    lo: float | None = None
    hi: float | None = None
    options: dict = field(default_factory=dict)      # word -> stored key


def _num(what="", lo=None, hi=None, need=False):
    return F("number", what, need, lo, hi)


def _text(what="", need=False):
    return F("text", what, need)


def _list(what=""):
    return F("list", what)


def _pick(what, options, need=False):
    return F("choice", what, need, options=options if isinstance(options, dict) else {k: k for k in options})


G = lambda what="", need=False: _num(what, 0, 1e7, need)                       # an amount
WHEN = {"time": F("time", "when (or day, or moromi_day)"),
        "day": _num("instead of time: days after the start (start = 0)", -400, 4000),
        "moromi_day": _num("instead of time: moromi day (the Tomezoe is day 1)", -400, 4000)}
NOTE = {"note": _text("remark")}
STEP_WORDS = {"racking": "oribiki", "filtration": "filtration", "pasteurisation": "hiire", "maturation": "storage",
              "bottling": "bottling", "other": "other"}
LOGS = {"pressing": "press", "dilution": "dilution", **{k: "step:" + v for k, v in STEP_WORDS.items() if v != "other"}}
SAMPLES = {k: k for k in FN.SAMPLES}
ALSO = {"hiire": "pasteurisation", "pasteurization": "pasteurisation", "joso": "pressing", "press": "pressing",
        "oribiki": "racking", "ori_biki": "racking", "storage": "maturation", "aging": "maturation", "ageing": "maturation",
        "muroka": "filtration", "warimizu": "dilution"}              # taken too, not listed
WAYS = {
    "sg": _num("specific gravity, e.g. 1.0123 (not 1012, not °Oe)"),
    "baume": _num("Baumé, if it was read on a hydrometer"),
    "smv": _num("SMV / nihonshu-do, if it was read on a hydrometer"),
    "brix": _num("Brix of the refractometer, as read"),
    "flask_empty_g": _num("pycnometer: empty", 0, 1e5), "flask_water_g": _num("pycnometer: with water", 0, 1e5),
    "flask_sample_g": _num("pycnometer: with the sample", 0, 1e5),
    "abv": _num("ABV in %, only if it was measured directly (not one the sheet computes from Brix and SG)"),
    "abv_method": _pick("how the ABV was measured", list(A.ABV_METHODS)),
    "temp_c": _num("temperature in °C"),
    "acidity": _num("acidity as san-do: ml of 0.1 N NaOH per 10 ml sample", 0, 100),
    "amino": _num("amino acidity as amino-san-do, same unit", 0, 100)}

FIELDS = {
    "recipe": {
        "name": _text("name of the recipe", need=True),
        "stages": _list("the additions of rice, koji and water in order, then steps such as pressing; see stage"),
        "rice_g": G("total rice, dry, koji rice included; needed with shares, with amounts only a cross-check"),
        "koji_pct": _num("with shares: koji rice in % of the total rice", 0, 100),
        "water_pct": _num("with shares: water in % of the total rice", 0, 2000),
        "moromi_day_1": _text("name of the stage that starts moromi day 1 (empty: the one named Tome…, else the last addition)"),
        "additions": _list("acid, salts, yeast, enzymes; see addition"),
        "schedule": _list("instructions with their day; see task"),
        "target_smv": _num("SMV aimed at", -200, 100), "target_abv": _num("ABV aimed at", 0, 30),
        "yield_pct": _num("genshu expected, in % of water + koji × 1.2 + kakemai × 1.4", 0, 100),
        "bottling_abv": _num("ABV it is diluted to for bottling", 0, 30),
        "course": _list("Baumé / ABV the recipe should have per moromi day; see course"),
        "notes": _text("everything about the recipe that has no field: source, rice, polish, yeast, water …")},
    "stage": {
        "name": _text("e.g. Moto, Hatsuzoe, Nakazoe, Tomezoe, Yodan, Pressing, Bottling", need=True),
        "day": _num("planned day after the start (first stage 0); if the sheet has no days, ask", 0, 4000, need=True),
        "kakemai_g": G("amount: steamed rice, as DRY rice"), "koji_g": G("amount: koji, as DRY rice"),
        "water_ml": G("amount: water"),
        "rice_pct": _num("share: % of the total rice (koji rice included)", 0, 100),
        "koji_pct": _num("share: % of the total koji rice", 0, 100),
        "water_pct": _num("share: % of the total water", 0, 100),
        "logs": _pick("for a stage without rice and water: what it is", LOGS),
        "text": _text("what to do"), "temp": _text("temperature to aim at, as text, e.g. 10–12 °C"), **NOTE},
    "addition": {
        "name": _text("e.g. Lactic acid 88 %", need=True),
        "amount": G("total for this recipe's size"),
        "dose": G("instead of amount: per kg of rice or per L of water, see per"),
        "per": _pick("what it grows with when the recipe is made in another size (empty: rice)",
                     {"rice": "rice_total", "water": "water_total", "nothing": "fixed"}),
        "unit": _text("g, ml, pcs … (empty: g)"),
        "stage": _text("the stage it goes in at (empty: the first)"),
        "after_days": _num("days after that stage", 0, 400),
        "grain": F("flag", "true: counts as grain (nuruk)")},
    "task": {
        "stage": _text("the stage it hangs on (empty: the start)"),
        "after_days": _num("days after it, negative = before", -400, 400),
        "text": _text("what to do", need=True), "temp": _text("temperature, as text"), **NOTE},
    "course": {
        "moromi_day": _num("moromi day (the Tomezoe is day 1)", *RF.MDAY_RANGE, need=True),
        "baume": _num("Baumé", *RF.VALUE_RANGE["baume"]), "smv": _num("or SMV instead of Baumé", -400, 300),
        "abv": _num("ABV in %", *RF.VALUE_RANGE["abv"])},
    "batch": {
        "name": _text("name or number of the batch", need=True),
        "recipe": F("any", "name of a recipe (of this import or already in the dashboard), or a recipe of its own as an object"),
        "rice_g": G("total rice of this batch, dry, if the recipe was made in another size"),
        "status": _pick("empty: finished with an end, planned without a start", ("planned", "running", "finished")),
        "started": F("time", "day 0, the first addition"), "finished": F("time", "when it was finished"),
        "measurements": _list("see measurement"), "notes": _list("observations; see entry_note"),
        "rice": _list("rice handled: washed, steamed, made into koji; see rice"),
        "additions": _list("what really went in; see logged_addition"),
        "press": _list("see press"), "dilutions": _list("see dilution"), "steps": _list("steps after pressing; see step"),
        "analyses": _list("analyses of the finished sake; see analysis"),
        "tastings": _list("see tasting"),
        "temperatures": _list("a temperature log of the moromi: columns time (or day, moromi_day) and temp_c"),
        "brix_offset": _num("correction added to every Brix reading", -5, 5),
        "abv_offset": _num("correction added to every computed ABV", -5, 5), **NOTE},
    "measurement": {**WHEN, **WAYS, "excluded": F("flag", "true: an outlier, not used"), **NOTE},
    "entry_note": {**WHEN, "text": _text("the observation", need=True)},
    "rice": {
        **WHEN, "name": _text("name of this portion, e.g. Koji 1", need=True),
        "kind": _pick("koji or kakemai", ("koji", "kakemai"), need=True),
        "input_g": G("dry rice", need=True),
        "soaked_g": G("net weight after soaking"), "steamed_g": G("net weight after steaming"),
        "dekoji_g": G("koji: net weight when it was finished"), "dried_g": G("koji: net weight after drying"),
        "soak_h": _num("hours soaked", 0, 200), "steam_min": _num("minutes steamed", 0, 1000),
        "kin_g": G("koji spores used"), "rice_lot": _text("lot number of the rice"), "kin_lot": _text("lot number of the spores"),
        "koji_log": _list("koji: temperatures while it was made: columns time, core_c, chamber_c, humidity"), **NOTE},
    "logged_addition": {
        **WHEN, "stage": _text("the recipe's stage", need=True), "water_ml": G("water"),
        "kakemai_g": G("steamed rice: dry weight, or with kakemai_portion the weight as it went in"),
        "koji_g": G("koji: dry weight, or with koji_portion the weight as it went in"),
        "kakemai_portion": _text("name of the portion in rice it came from"),
        "koji_portion": _text("name of the portion in rice it came from"),
        "extras": _list("acid, salts, yeast: name, amount, unit"), **NOTE},
    "extra": {"name": _text("as in the recipe", need=True), "amount": G("", need=True), "unit": _text("empty: g")},
    "press": {**WHEN, "volume_l": _num("sake pressed in L", 0, 1e6, need=True),
              "abv": _num("ABV in %", 0, 30), "kasu_g": G("kasu left"), **NOTE},
    "dilution": {**WHEN, "water_ml": G("water added", need=True), "target_abv": _num("ABV aimed at", 0, 30),
                 "abv": _num("ABV measured afterwards", 0, 30), **NOTE},
    "step": {**WHEN, "step": _pick("what was done", STEP_WORDS, need=True), "name": _text("for other: what"),
             "volume_l": _num("L", 0, 1e6), "temp_c": _num("°C", -30, 150), "hold_min": _num("minutes held", 0, 1e6),
             "method": _text(), "vessel": _text(), "lot": _text("lot number given to the bottles"),
             "bottles": _list("bottling: size_ml, count"), **NOTE},
    "bottle": {"size_ml": _num("ml", 1, 1e5, need=True), "count": _num("bottles", 1, 1e6, need=True)},
    "analysis": {**WHEN, "sample": _pick("what was analysed", SAMPLES),
                 **WAYS, "ph": _num("pH"), "glucose": _num("glucose in %", 0, 100), **NOTE},
    "tasting": {
        **WHEN, "taster": _text("who tasted"), "rating": _num("0–10", 0, 10),
        "scores": F("object", "0–5 each: " + ", ".join(k[0] for k in TS.SCALES)),
        "aromas": F("words", "smelled"), "flavours": F("words", "tasted"), "texture": F("words"),
        "faults": F("words", "those of the noted words that are a fault"),
        "look": _text(), "clarity": _text(), "colour": _text(), "colour_int": _text(), "condition": _text(),
        "mousse": _text(), "finish_style": _text(), "quality": _text(), "marks": F("words"),
        "sample": _text(), "serve_c": _num("served at °C", -5, 70),
        "open_days": _num("days since the bottle was opened", 0, 3650), "food": _text("tasted with"),
        "note": _text("the tasting note in words")},
    "temperature": {**WHEN, "temp_c": _num("°C", -30, 100, need=True)},
    "koji_temperature": {"time": F("time", "", True), "core_c": _num("°C in the koji", -30, 100),
                         "chamber_c": _num("°C around it", -30, 100), "humidity": _num("%", 0, 100)},
    "partner": {
        "name": _text(need=True), "roles": F("words", "supplier, manufacturer, buyer"),
        **{k: _text() for k in I.CONTACT}, **NOTE},
    "item": {
        "category": _text("see categories", need=True), "name": _text(need=True),
        "unit": _pick("the unit its stock is kept in (empty: as the category)", I.UNITS),
        "min_stock": _num("minimum stock", 0, 1e9),
        "price": _num("usual price per kg (stock in g or kg), per L (ml or L), else per piece", 0, 1e9),
        "manufacturer": _text("name of a partner"), "supplier": _text("name of a partner"),
        "fields": F("object", "the fields of its category, see categories"), "lots": _list("deliveries; see lot"), **NOTE},
    "lot": {
        "code": _text("lot number"), "supplier": _text("name of a partner"), "received": F("time", "date received", True),
        "qty": _num("quantity received, in the item's unit", 0, 1e9, need=True),
        "left": _num("quantity still there today (empty: all of it)", 0, 1e9),
        "price": _num("price per kg, L or piece", 0, 1e9), "price_total": _num("or the price of the whole lot", 0, 1e9),
        "best_before": F("date", "best before"), "blocked": F("flag", "true: not to be used"),
        "fields": F("object", "the lot fields of its category"), **NOTE},
    "sake": {
        "name": _text(need=True), **{k: _text() for k in SN.TEXT},
        "grade": _pick("", [k for k, _ in SN.GRADES]), "traits": F("words", ", ".join(k for k, _ in SN.TRAITS)),
        **{k: _num("", lo, hi) for k, (lo, hi) in SN.NUMS.items()}, "bottled": _text("YYYY-MM or YYYY-MM-DD"),
        "tastings": _list("see tasting"), **NOTE},
}
TASTING_WORDS = ("aromas", "flavours", "texture", "marks", "faults")
TASTING_PICKS = ("look", "clarity", "colour", "colour_int", "condition", "mousse", "finish_style", "quality", "sample")


def fold(s) -> str:
    """How names are compared: without case and outer spaces."""
    return " ".join(str(s or "").split()).casefold()


def word(s) -> str:
    """How words of a choice are compared: also without accents, spaces and hyphens as _."""
    s = unicodedata.normalize("NFKD", fold(s))
    return "".join("_" if ch in " -" else ch for ch in s if not unicodedata.combining(ch))


def parse_time(v) -> float | None:
    """A local date or time -> unix time, or None. 'YYYY-MM-DD[ HH:MM[:SS]]', or
    the day number a spreadsheet keeps a date as (46349.5). A date without a
    time is 12:00, so that days between dates stay whole."""
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        if not 20000 <= v <= 80000:
            return None
        t = datetime.datetime(1899, 12, 30) + datetime.timedelta(days=v)
        t = (t + datetime.timedelta(seconds=0.5)).replace(microsecond=0)
        bare = v == int(v)
    else:
        s = str(v).strip().replace("T", " ")
        try:
            t = datetime.datetime.fromisoformat(s)
        except ValueError:
            return None
        bare = len(s) <= 10
    if not 1950 <= t.year <= 2150:
        return None
    return (t.replace(hour=12) if bare else t).timestamp()


def _g(v) -> str:
    return f"{v:.6g}"


class Sheet:
    """Reads one import. cats: the inventory's categories (key -> category);
    templates: folded name -> {uid, name, plan} of those in the dashboard (the
    plan's reference course by uid)."""

    def __init__(self, cats: dict, templates: dict | None = None, now: float = 0.0):
        self.cats, self.templates, self.now = cats, templates or {}, now
        self.problems: list[str] = []
        self.warnings: list[str] = []

    # -------------------------------------------------------------- reading
    def bad(self, path: str, what: str):
        self.problems.append(f"{path}: {what}")

    def fine(self, path: str) -> bool:
        """Whether nothing was found at this place yet: a check that only follows from another problem is left out."""
        return not any(p.startswith(path) for p in self.problems)

    def warn(self, path: str, what: str):
        self.warnings.append(f"{path}: {what}")

    def rows(self, v, path: str) -> list[tuple[str, dict]]:
        """[(place, object)] of a list of objects or a table."""
        if v is None or v == "":
            return []
        if isinstance(v, dict) and set(v) <= {"columns", "rows"} and v:
            cols, rows = v.get("columns"), v.get("rows")
            if not (isinstance(cols, list) and all(isinstance(k, str) for k in cols) and isinstance(rows, list)):
                self.bad(path, 'a table is {"columns": [names], "rows": [[values], …]}')
                return []
            out = []
            for i, row in enumerate(rows):
                if not isinstance(row, list) or len(row) != len(cols):
                    n = len(row) if isinstance(row, list) else 0
                    self.bad(f"{path}.rows[{i}]", f"{len(cols)} values expected (one per column), not {n}")
                else:
                    out.append((f"{path}.rows[{i}]", dict(zip(cols, row))))
        elif isinstance(v, list):
            out = []
            for i, x in enumerate(v):
                if isinstance(x, dict):
                    out.append((f"{path}[{i}]", x))
                else:
                    self.bad(f"{path}[{i}]", "an object with fields is expected")
        else:
            self.bad(path, "a list is expected")
            return []
        if len(out) > MAX_ROWS:
            self.bad(path, f"at most {MAX_ROWS} rows")
            return []
        return out

    def take(self, x: dict, kind: str, path: str) -> dict:
        """The typed fields of an object; empty ones are left out."""
        spec, out = FIELDS[kind], {}
        for k, v in x.items():
            f = spec.get(k)
            if f is None:
                if v is None or v == "":
                    continue
                near = difflib.get_close_matches(str(k), spec, 1)
                self.bad(path, f'unknown field "{k}"' + (f', is it "{near[0]}"?' if near else ".") + f" Fields: {', '.join(spec)}")
                continue
            if v is None or (isinstance(v, str) and not v.strip()):
                continue
            got = self.value(f, v, f"{path}.{k}")
            if got is not None:
                out[k] = got
        for k, f in spec.items():
            if f.need and k not in out and x.get(k) in (None, ""):
                self.bad(path, f'"{k}" is missing')
        return out

    def value(self, f: F, v, path: str):
        if f.type == "number":
            x = B.num(v)
            if x is None:
                self.bad(path, f"a number is expected (decimal point, no unit), not {v!r}")
            elif (f.lo is not None and x < f.lo) or (f.hi is not None and x > f.hi):
                self.bad(path, f"{_g(x)} is outside {_g(f.lo)} to {_g(f.hi)}")
                return None
            return x
        if f.type == "text":
            if isinstance(v, (dict, list)):
                return self.bad(path, "a text is expected")
            return str(int(v) if isinstance(v, float) and v.is_integer() else v).strip()
        if f.type == "time":
            x = parse_time(v)
            if x is None:
                self.bad(path, f"a local date or time is expected (YYYY-MM-DD or YYYY-MM-DD HH:MM), not {v!r}")
            return x
        if f.type == "date":
            x = parse_time(v)
            if x is None:
                self.bad(path, f"a date is expected (YYYY-MM-DD), not {v!r}")
                return None
            return datetime.datetime.fromtimestamp(x).strftime("%Y-%m-%d")
        if f.type == "flag":
            if not isinstance(v, bool):
                return self.bad(path, "true or false is expected")
            return v
        if f.type == "choice":
            by = {word(k): s for k, s in f.options.items()}
            hit = by.get(word(v), by.get(ALSO.get(word(v)))) if isinstance(v, str) else None
            if hit is None:
                self.bad(path, f"{v!r} is not one of: {', '.join(f.options)}")
            return hit
        if f.type == "words":
            if not (isinstance(v, list) and all(isinstance(w, str) for w in v)):
                return self.bad(path, "a list of words is expected")
            return [w.strip() for w in v if w.strip()]
        if f.type == "object" and not isinstance(v, dict):
            return self.bad(path, "an object is expected")
        return v                                          # lists are read by rows()

    def read(self, d) -> dict:
        """The whole import: {templates, references, batches (exchange format),
        partners, items, sakes}. With problems the result is incomplete."""
        out = {"templates": [], "references": [], "batches": [], "partners": [], "items": [], "sakes": []}
        if not isinstance(d, dict):
            self.bad("import", "an object with " + ", ".join(KINDS) + " is expected")
            return out
        for k in d:
            if k not in KINDS:
                self.bad("import", f'unknown part "{k}". Parts: {", ".join(KINDS)}')
        self.recipes = {}
        for path, x in self.rows(d.get("recipes"), "recipes"):
            t = self.recipe(x, path, out["references"])
            if t and self.once(self.recipes, t["name"], path):
                self.recipes[fold(t["name"])] = t
                out["templates"].append(t)
        seen = {}
        for path, x in self.rows(d.get("batches"), "batches"):
            b = self.batch(x, path, out["references"])
            if b and self.once(seen, b["name"], path):
                seen[fold(b["name"])] = True
                out["batches"].append(b)
        for kind, fn in (("partners", self.partner), ("sakes", self.sake)):
            seen = {}
            for path, x in self.rows(d.get(kind), kind):
                r = fn(x, path)
                if r and self.once(seen, r["name"], path):
                    seen[fold(r["name"])] = True
                    out[kind].append(r)
        seen = {}
        for path, x in self.rows(d.get("items"), "items"):
            r = self.item(x, path)
            if r and self.once(seen, f"{r['category']} {r['name']}", path):
                seen[fold(f"{r['category']} {r['name']}")] = True
                out["items"].append(r)
        if not any(d.get(k) for k in KINDS):
            self.bad("import", "nothing to import: give at least one of " + ", ".join(KINDS))
        return out

    def once(self, seen: dict, name: str, path: str) -> bool:
        if fold(name) in seen:
            self.bad(path, f'the name "{name}" is given twice')
            return False
        return True

    # -------------------------------------------------------------- recipes
    def recipe(self, x: dict, path: str, refs: list, named: str | None = None) -> dict | None:
        """An exchange template of a recipe; its course goes to refs."""
        r = self.take({**x, "name": named} if named else x, "recipe", path)
        stages, texts = self.stages(r, path)
        if not stages and self.fine(path):
            self.bad(path, "stages are missing")
        if not r.get("name") or not stages:
            return None
        names = [s["name"] for s in stages]
        plan = {"size": {"mode": "rice", "rice_g": r["rice_g"]}, "koji_pct": r["koji_pct"], "water_pct": r["water_pct"],
                "stages": stages, "notes": r.get("notes", "")}
        tome = self.stage_of(r.get("moromi_day_1"), names, f"{path}.moromi_day_1") if r.get("moromi_day_1") else (
            next((n for n in names if fold(n).startswith("tome")), None)
            or next((s["name"] for s in reversed(stages) if not S.is_step(s)), names[-1]))
        plan["tome_stage"] = tome

        adds, places = [], {}
        for p, a in self.rows(r.get("additions"), f"{path}.additions"):
            a = self.take(a, "addition", p)
            if ("amount" in a) == ("dose" in a):
                if self.fine(p):
                    self.bad(p, 'give either "amount" (for this size) or "dose" (per kg of rice or L of water)')
                continue
            basis, dose = a.get("per", "rice_total"), a.get("dose", 0.0)
            if "amount" in a:
                per = {"rice_total": r["rice_g"] / 1000, "water_total": r["rice_g"] * r["water_pct"] / 1e5}.get(basis, 1)
                if not per:
                    basis, per = "fixed", 1
                dose = float(f"{a['amount'] / per:.8g}")
            aid = f"a{len(adds) + 1}"
            adds.append({"id": aid, "name": a.get("name", ""), "dose": dose, "basis": basis, "unit": a.get("unit", "g"),
                         "grain": a.get("grain", False)})
            places[aid] = (self.stage_of(a["stage"], names, f"{p}.stage") if a.get("stage") else names[0], a.get("after_days", 0.0))
        plan["additions"] = adds
        plan["tasks"] = self.tasks(r, path, stages, texts, adds, places)

        missing = [w for k, w in (("target_smv", "SMV +5"), ("target_abv", "ABV 17 %")) if k not in r]
        plan["targets"] = {k: r["target_" + k] for k in ("smv", "abv") if "target_" + k in r}
        if missing:
            self.warn(path, f"no target given: {' and '.join(missing)} (the dashboard's defaults) are set")
        plan["yield"] = {k: r[f] for k, f in (("pct", "yield_pct"), ("bottling_abv", "bottling_abv")) if f in r}
        plan["reference"] = self.course(r, path, refs)
        done = P.compute(plan)
        for w in done["problems"]:
            self.bad(path, w)
        for w in done["warnings"]:
            self.warn(path, w)
        return {"uid": str(uuid.uuid4()), "name": r["name"][:100], "plan": plan}

    def stages(self, r: dict, path: str) -> tuple[list, list]:
        """Stages in shares and [(logs, text, temp, note)]; amounts are turned
        into shares, r gets rice_g, koji_pct and water_pct."""
        rows, seen = [], set()
        for p, s in self.rows(r.get("stages"), f"{path}.stages"):
            s = self.take(s, "stage", p)
            if s.get("name") and fold(s["name"]) in seen:
                self.bad(p, f'the stage "{s["name"]}" is given twice')
            seen.add(fold(s.get("name")))
            rows.append((p, s))
        amounts = [k for k in ("kakemai_g", "koji_g", "water_ml") if any(k in s for _, s in rows)]
        shares = [k for k in S.SHARES if any(k in s for _, s in rows)]
        for p, s in rows:
            if s.get("logs") and any(s.get(k) for k in amounts + shares):
                self.bad(p, '"logs" is for stages without rice, koji and water')
        for (_, a), (p, b) in zip(rows, rows[1:]):
            if a.get("day", 0) > b.get("day", 0):
                self.bad(p, f'day {_g(b.get("day", 0))} is before the stage above it (day {_g(a.get("day", 0))}): stages in order, '
                            "days counted from the start")
        texts = [(s.get("logs"), s.get("text"), s.get("temp"), s.get("note")) for _, s in rows]
        out = [{"name": s.get("name") or "?", "day": s.get("day", 0.0), **{k: s.get(k, 0.0) for k in S.SHARES}} for _, s in rows]
        given = {k: r.get(k) for k in ("rice_g", "koji_pct", "water_pct")}
        if amounts and shares:
            self.bad(f"{path}.stages", "give either amounts (kakemai_g, koji_g, water_ml) or shares (rice_pct, koji_pct, "
                                       "water_pct), not both")
        if amounts:
            koji = sum(s.get("koji_g", 0) for _, s in rows)
            rice = koji + sum(s.get("kakemai_g", 0) for _, s in rows)
            water = sum(s.get("water_ml", 0) for _, s in rows)
            r.update(rice_g=rice, koji_pct=100 * koji / rice if rice else 0.0, water_pct=100 * water / rice if rice else 0.0)
            for k, v in given.items():                    # the sheet's own totals: a check of what was read
                if v is not None and abs(v - r[k]) > 0.02 * max(abs(v), 1e-9):
                    self.bad(f"{path}.{k}", f"{_g(v)} given, but the stages add up to {_g(r[k])}")
            for s, (_, a) in zip(out, rows):
                part = a.get("koji_g", 0) + a.get("kakemai_g", 0)
                s.update(rice_pct=100 * part / rice if rice else 0.0, koji_pct=100 * a.get("koji_g", 0) / koji if koji else 0.0,
                         water_pct=100 * a.get("water_ml", 0) / water if water else 0.0)
        else:
            for k in ("koji_pct", "water_pct"):
                if given[k] is None and shares:
                    self.bad(path, f'"{k}" is missing: the stages give shares, so the total is needed (% of the total rice)')
            r.update(koji_pct=given["koji_pct"] or 0.0, water_pct=given["water_pct"] or 0.0, rice_g=given["rice_g"] or 1000.0)
            if given["rice_g"] is None and shares:
                self.warn(path, "no rice_g: the recipe is set to 1000 g of rice")
        for k, total in (("koji_pct", r["koji_pct"]), ("water_pct", r["water_pct"])):
            if not total and not sum(s[k] for s in out):  # none of it at all (e.g. nuruk instead of koji)
                for s in out:
                    s[k] = s["rice_pct"]
        for k in S.SHARES if shares and not amounts else ():
            total = sum(s[k] for s in out)
            if total and 1e-9 < abs(total - 100) <= SHARE_SLIP:
                for s in out:
                    s[k] *= 100 / total
                if abs(total - 100) > 0.05:
                    self.warn(f"{path}.stages", f"{k} adds up to {_g(total)} %: scaled to 100 %")
        if out and 0 < r["rice_g"] < 100:
            self.warn(path, f"only {_g(r['rice_g'])} g of rice in all: are the amounts in kg?")
        if out and r["water_pct"] and not 50 <= r["water_pct"] <= 400:
            self.warn(path, f"water is {_g(r['water_pct'])} % of the rice (usual are 110 to 160 %): check the units")
        for x, keys in [(r, ("koji_pct", "water_pct")), *((s, S.SHARES) for s in out)]:
            x.update({k: round(x[k], 4) for k in keys})   # readable in the recipe, exact to some mg per kg
        return out, texts

    def stage_of(self, name, names: list, path: str):
        hit = next((n for n in names if fold(n) == fold(name)), None)
        if hit is None:
            self.bad(path, f'no stage "{name}". Stages: {", ".join(names) or "none"}')
        return hit or (names[0] if names else None)

    def tasks(self, r, path, stages, texts, adds, places) -> list:
        """The schedule: a task per stage and addition, then the recipe's own instructions, by day."""
        names, out = [s["name"] for s in stages], []
        for s, (logs, text, temp, note) in zip(stages, texts):
            out.append({"id": f"s{len(out) + 1}", "anchor": s["name"], "offset": 0.0, "name": text or s["name"], "temp": temp or "",
                        "note": note or "", "amounts": "" if S.is_step(s) else "stage",
                        "action": logs or ("" if S.is_step(s) else "addition")})
        for a in adds:
            stage, off = places[a["id"]]
            out.append({"id": a["id"], "anchor": stage, "offset": off, "name": a["name"], "temp": "", "note": "",
                        "amounts": S.ADD + a["id"], "action": "addition"})
        for p, t in self.rows(r.get("schedule"), f"{path}.schedule"):
            t = self.take(t, "task", p)
            start = not t.get("stage") or fold(t["stage"]) == S.ANCHOR_START and not any(fold(n) == S.ANCHOR_START for n in names)
            out.append({"id": f"t{len(out) + 1}", "anchor": S.ANCHOR_START if start else self.stage_of(t["stage"], names, f"{p}.stage"),
                        "offset": t.get("after_days", 0.0), "name": t.get("text", ""), "temp": t.get("temp", ""),
                        "note": t.get("note", ""), "amounts": "", "action": ""})
        day = {s["name"]: s["day"] for s in stages}
        return sorted(out, key=lambda t: day.get(t["anchor"], 0.0) + t["offset"])

    def course(self, r, path, refs) -> str | None:
        pts = []
        for p, x in self.rows(r.get("course"), f"{path}.course"):
            x = self.take(x, "course", p)
            be = x.get("baume", -x["smv"] / 10 if "smv" in x else None)
            if be is None and "abv" not in x:
                self.bad(p, "Baumé, SMV or ABV is missing")
            elif "moromi_day" in x:
                pts.append({"mday": x["moromi_day"], "baume": be, "abv": x.get("abv")})
        if not pts:
            return None
        refs.append({"uid": str(uuid.uuid4()), "name": r["name"][:60], "points": pts})
        return refs[-1]["uid"]

    # -------------------------------------------------------------- batches
    def batch(self, x: dict, path: str, refs: list) -> dict | None:
        b = self.take(x, "batch", path)
        if not b.get("name"):
            return None
        plan, tpl = self.batch_plan(b, path, refs)
        start, end = b.get("started"), b.get("finished")
        status = b.get("status") or ("finished" if end else None if start else "planned")
        if status is None:
            self.bad(path, 'started, but neither "finished" nor "status": running or finished?')
        elif status != "planned" and start is None:
            self.bad(path, f'{status}, but "started" is missing')
        elif status == "planned" and (start or end):
            self.bad(path, "planned, but with a start or an end")
        elif status == "running" and end:
            self.bad(path, "running, but with an end")
        if start and start > self.now:
            self.bad(path, "the start is in the future: leave it out for a planned batch")
        if start and end and end < start:
            self.bad(path, "finished before it was started")

        self.start, self.tome, self.portions = start, None, {}
        names = [s["name"] for s in plan["stages"]]
        events = self.rice_rows(b, path)
        logs = {"koji": {e["uid"]: e.pop("log") for e in events if "log" in e}}
        adds = [e for p, a in self.rows(b.get("additions"), f"{path}.additions") if (e := self.logged(p, a, plan, names))]
        events += adds
        if start:                                         # moromi day 1: the Tomezoe as logged, else as planned
            tome = [e["ts"] for e in adds if e["data"]["stage"] == plan["tome_stage"]]
            self.tome = min(tome) if tome else start + (B.tome_day(plan) or 0) * DAY
        for key, kind, fn in (("measurements", "measurement", self.plain), ("notes", "note", self.plain),
                              ("press", "press", self.plain), ("dilutions", "dilution", self.plain),
                              ("steps", "step", self.step), ("analyses", "analysis", self.plain),
                              ("tastings", "tasting", self.tasted)):
            for p, e in self.rows(b.get(key), f"{path}.{key}"):
                events.append(fn(p, e, kind))
        events = [e for e in events if e]
        if b.get("note"):
            if start:
                events.append({"ts": start, "kind": "note", "data": {}, "note": b["note"]})
            else:
                plan["notes"] = "\n".join(t for t in (plan.get("notes"), b["note"]) if t)
        temps = []
        for p, t in self.rows(b.get("temperatures"), f"{path}.temperatures"):
            t = self.take(t, "temperature", p)
            ts = self.when(t, p)
            if ts is not None and "temp_c" in t:
                temps.append([ts, t["temp_c"]])
        if temps:
            logs["tracker"] = {"device": "imported", "temps": temps}

        if status == "planned" and (temps or any(e["kind"] not in B.EVENT_KINDS_BEFORE_START for e in events)):
            self.bad(path, "planned, but with entries of a batch that ran: give its start")
        if status == "finished" and end is None:
            last = [e["ts"] for e in events if e["kind"] not in ("tasting", "analysis")] + [t[0] for t in temps]
            end = max(last + [start or 0])
            self.warn(path, "no end given: the last entry counts as the end")
        done = {e["data"]["stage"] for e in adds}
        open_ = [s["name"] for s in plan["stages"] if not S.is_step(s) and s["name"] not in done]
        if done and open_ and status == "finished":
            self.warn(path, f"additions are given for {', '.join(n for n in names if n in done)}, but not for {', '.join(open_)}: "
                            "the dashboard then counts only the rice and water given. Give all of them or none")
        early = [e for e in events if start and e["ts"] < start - DAY and e["kind"] not in B.EVENT_KINDS_BEFORE_START]
        if early:
            self.warn(path, f"{len(early)} entries are more than a day before the start: check the dates")
        late = [e for e in events if e["ts"] > self.now + DAY]
        if late:
            self.warn(path, f"{len(late)} entries are in the future: check the dates")
        hot = [e for e in events if e["kind"] == "measurement" and e["data"].get("temp_c", 0) > 45]
        if hot:
            self.warn(path, f"{len(hot)} moromi temperatures above 45 °C: is it °F?")
        return {"uid": str(uuid.uuid4()), "name": b["name"][:100], "status": status or "finished", "started": start,
                "finished": end, "plan": plan, "template": {"uid": tpl} if tpl else None,
                "settings": {k: b[k] for k in ("brix_offset", "abv_offset") if k in b}, "events": events, "logs": logs}

    def batch_plan(self, b, path, refs) -> tuple[dict, str | None]:
        """The batch's own copy of its recipe, at its size, and the template's uid."""
        rec, tpl, plan = b.get("recipe"), None, None
        if isinstance(rec, dict):
            t = self.recipe(rec, f"{path}.recipe", refs, named=None if rec.get("name") else b["name"])
            plan = t and t["plan"]
        elif isinstance(rec, str) and rec.strip():
            t = self.recipes.get(fold(rec)) or self.templates.get(fold(rec))
            if t:
                plan, tpl = dict(t["plan"]), t["uid"]
            else:
                have = [x["name"] for x in (*self.recipes.values(), *self.templates.values())]
                self.bad(f"{path}.recipe", f'no recipe "{rec}". Recipes: {", ".join(have[:40]) or "none"}')
        elif rec is not None:
            self.bad(f"{path}.recipe", "the name of a recipe or a recipe as an object is expected")
        else:
            self.warn(path, "no recipe: without rice and water the dashboard shows the measurements, but no amounts and no "
                            "dissolution")
        if plan is None:
            return P.normalize({"stages": [], "additions": [], "tasks": []}), None
        plan = P.normalize({**plan, "reference": None}) | {"reference": plan.get("reference")}
        if b.get("rice_g"):
            plan["size"] = {**plan["size"], "mode": "rice", "rice_g": b["rice_g"]}
        return plan, tpl

    def when(self, x: dict, path: str) -> float | None:
        given = [k for k in WHEN if k in x]
        if len(given) != 1:
            self.bad(path, "give one of time, day or moromi_day" if not given else f"only one of {', '.join(given)}")
            return None
        if "time" in x:
            return x["time"]
        base = self.start if "day" in x else self.tome
        if base is None:
            self.bad(path, f"{given[0]} counts from the start of the batch, which is missing: give the time")
            return None
        return base + (x["day"] if "day" in x else x["moromi_day"] - 1) * DAY

    def event(self, path, x, kind, data, note="") -> dict | None:
        """An entry of the batch, checked as the dashboard checks it."""
        ts = self.when(x, path)
        data = B.clean_data(kind, data)
        why = B.check_event(kind, data, note)
        if why and self.fine(path):
            self.bad(path, why)
        if ts is None or why:
            return None
        return {"ts": ts, "kind": kind, "data": data, "note": note, "excluded": bool(x.get("excluded"))}

    def plain(self, path, x, kind):
        spec = "entry_note" if kind == "note" else kind
        x = self.take(x, spec, path)
        data = {k: v for k, v in x.items() if k not in WHEN and k not in ("note", "text", "excluded")}
        for k in ("acidity", "amino"):
            if data.get(k, 0) > 12:
                self.warn(path, f"{k} {_g(data[k])} is very high for ml of 0.1 N NaOH per 10 ml: is it g/L or another unit?")
        return self.event(path, x, kind, data, x.get("text") or x.get("note", ""))

    def step(self, path, x, kind):
        x = self.take(x, "step", path)
        bottles = [self.take(r, "bottle", p) for p, r in self.rows(x.pop("bottles", None), f"{path}.bottles")]
        if len(bottles) > FN.MAX_BOTTLE_ROWS:
            self.bad(path, f"at most {FN.MAX_BOTTLE_ROWS} bottle sizes in one bottling")
        return self.event(path, x, kind, {**{k: v for k, v in x.items() if k not in WHEN}, "bottles": bottles}, x.get("note", ""))

    def tasting(self, x: dict, path: str) -> tuple[dict, dict]:
        """(the fields given, the data to store); a word the tasting does not know is a problem."""
        x = self.take(x, "tasting", path)
        data = {k: v for k, v in x.items() if k not in WHEN and k != "note"}
        for k, v in list((data.get("scores") or {}).items()):
            n = B.num(v)
            if k not in TS.SCALE_KEYS or n is None or not 0 <= n <= 5:
                self.bad(f"{path}.scores", f"{k}: {v!r} is not a score of 0 to 5 of: {', '.join(TS.SCALE_KEYS)}")
        done = TS.clean(data)
        for k in TASTING_WORDS:
            miss = [w for w in data.get(k, []) if w not in done.get(k, [])]
            if miss:
                self.bad(f"{path}.{k}", f"unknown: {', '.join(miss)} (words: import_guide with topic tasting; anything else "
                                        "belongs in the note)")
        for k in TASTING_PICKS:
            if k in data and k not in done:
                self.bad(f"{path}.{k}", f"unknown: {data[k]} (words: import_guide with topic tasting)")
        return x, done

    def tasted(self, path, x, kind):
        x, data = self.tasting(x, path)
        return self.event(path, x, kind, data, x.get("note", ""))

    def rice_rows(self, b, path) -> list:
        out = []
        for p, x in self.rows(b.get("rice"), f"{path}.rice"):
            x = self.take(x, "rice", p)
            koji = x.get("kind") == "koji"
            for k in ("dekoji_g", "dried_g", "kin_g", "koji_log"):
                if k in x and not koji:
                    self.bad(p, f'"{k}" is for koji')
            weights = {k: {"gross_g": x[k + "_g"], "tares": []} for k in B.RICE_STAGES["koji"] if x.get(k + "_g")}
            data = {"kind": x.get("kind"), "name": x.get("name"), "input_g": x.get("input_g"), "weights": weights,
                    **{k: x[k] for k in ("soak_h", "steam_min", "kin_g") if k in x}}
            if x.get("rice_lot") and x.get("input_g"):
                data["lots"] = [{"lot_ref": x["rice_lot"], "qty": x["input_g"]}]
            if x.get("kin_lot") and x.get("kin_g"):
                data["kin_lots"] = [{"lot_ref": x["kin_lot"], "qty": x["kin_g"]}]
            log = self.koji_log(x, p) if koji else None
            if log:
                data["run"] = {"t0": log["t0"], "t1": log["t1"]}
                if not any(k in x for k in WHEN):
                    x["time"] = log["t0"]
            e = self.event(p, x, "rice", data, x.get("note", ""))
            if not e or "kind" not in x:
                continue
            if fold(x["name"]) in self.portions:
                self.bad(p, f'the portion "{x["name"]}" is given twice')
            e["uid"] = str(uuid.uuid4())
            self.portions[fold(x["name"])] = (e["uid"], x["kind"], x["name"])
            if log:
                e["log"] = log
            out.append(e)
        return out

    def koji_log(self, x, path) -> dict | None:
        pts = []
        for p, r in self.rows(x.get("koji_log"), f"{path}.koji_log"):
            r = self.take(r, "koji_temperature", p)
            if "time" in r:
                pts.append([r["time"], r.get("core_c"), r.get("chamber_c"), r.get("humidity"), None])
        pts.sort(key=lambda q: q[0])
        if not pts:
            return None
        if pts[-1][0] <= pts[0][0]:
            self.bad(f"{path}.koji_log", "at least two times are needed")
            return None
        return {"t0": pts[0][0], "t1": pts[-1][0], "steps": [], "series": pts}

    def logged(self, path, x, plan, names):
        x = self.take(x, "logged_addition", path)
        if x.get("stage"):
            x["stage"] = self.stage_of(x["stage"], names, f"{path}.stage")
        data = {k: x[k] for k in ("stage", "water_ml", "kakemai_g", "koji_g") if k in x}
        for kind in B.RICE_KINDS:
            name = x.get(kind + "_portion")
            if name:
                hit = self.portions.get(fold(name))
                if not hit or hit[1] != kind:
                    have = [v[2] for v in self.portions.values() if v[1] == kind]
                    self.bad(path, f'no {kind} portion "{name}" in rice. There: {", ".join(have) or "none"}')
                elif kind + "_g" not in x:
                    self.bad(path, f"{kind}_g is missing: how much of {name} went in")
        known = {fold(a["name"]): a["name"] for a in plan["additions"]}
        extras = []
        for p, e in self.rows(x.get("extras"), f"{path}.extras"):
            e = self.take(e, "extra", p)
            if "name" in e and "amount" in e:
                extras.append({"name": known.get(fold(e["name"]), e["name"]), "amount": e["amount"], "unit": e.get("unit", "g")})
        ev = self.event(path, x, "addition", {**data, "extras": extras}, x.get("note", ""))
        for kind in B.RICE_KINDS if ev else ():           # by the portion's uid, as in an exchange file
            hit = self.portions.get(fold(x.get(kind + "_portion")))
            if hit and hit[1] == kind:
                ev["data"][kind + "_lot"] = hit[0]
        return ev

    # ---------------------------------------------------- inventory, sakes
    def partner(self, x, path):
        x = self.take(x, "partner", path)
        roles = [fold(r) for r in x.get("roles", [])]
        for r in roles:
            if r not in I.ROLES:
                self.bad(f"{path}.roles", f"{r!r} is not one of: {', '.join(I.ROLES)}")
        if not x.get("name"):
            return None
        return I.clean_partner({"name": x["name"], "roles": roles, "contact": {k: x[k] for k in I.CONTACT if k in x},
                                "note": x.get("note", "")})

    def category_fields(self, given, cat, level, path) -> dict:
        """The category's fields of an item or a lot; one it does not have, or
        a value it does not take, is a problem."""
        spec = {f["key"]: f for f in cat["fields"] if f["level"] == level and f["type"] != "sake"}
        by = {fold(n): k for k, f in spec.items() for n in (f["label"], k)}
        out = {}
        for k, v in (given or {}).items():
            if v is None or v == "":
                continue
            key = by.get(fold(k))
            if key is None:
                self.bad(path, f'{cat["label"]} has no {level} field "{k}". Fields: {", ".join(spec) or "none"}; anything else '
                               "belongs in the note")
                continue
            f = spec[key]
            if f["type"] == "select" and isinstance(v, str):
                v = {fold(n): o for o, label in f["options"] for n in (label, o)}.get(fold(v), v)
            got = I.clean_fields({key: v}, cat, level).get(key)
            if got is None:
                opts = f" one of: {', '.join(o[0] for o in f['options'])}" if f["type"] == "select" else f" a {f['type']}"
                self.bad(path, f"{key}: {v!r} is not{opts}")
            else:
                out[key] = got
        return out

    def item(self, x, path):
        x = self.take(x, "item", path)
        cat = next((c for c in self.cats.values() if fold(x.get("category")) in (fold(c["key"]), fold(c["label"]))), None)
        if x.get("category") and cat is None:
            self.bad(f"{path}.category", f'no category "{x["category"]}". Categories: {", ".join(self.cats)}')
        if cat is None or not x.get("name"):
            return None
        it = {"category": cat["key"], "name": x["name"][:80], "unit": x.get("unit") or cat["unit"],
              "min_stock": x.get("min_stock"), "price": x.get("price"), "manufacturer": x.get("manufacturer"),
              "supplier": x.get("supplier"), "note": x.get("note", "")[:2000],
              "data": self.category_fields(x.get("fields"), cat, "item", f"{path}.fields"), "lots": []}
        for p, l in self.rows(x.get("lots"), f"{path}.lots"):
            l = self.take(l, "lot", p)
            if not l.get("qty") or "received" not in l:
                if l.get("qty") == 0:
                    self.bad(p, "the quantity received is 0")
                continue
            if l.get("left", 0) > l["qty"]:
                self.bad(p, f"{_g(l['left'])} left, but only {_g(l['qty'])} received")
            price = l.get("price")
            if price is None and "price_total" in l:
                price = l["price_total"] / l["qty"] * I.per(it["unit"])
            if l.get("best_before") and not cat.get("perishable", True):
                self.bad(p, f"{cat['label']}: no best-before date in this category")
            it["lots"].append({"code": l.get("code", "")[:60], "supplier": l.get("supplier"), "received": l["received"],
                               "best_before": l.get("best_before"), "price": price, "blocked": int(l.get("blocked", False)),
                               "data": self.category_fields(l.get("fields"), cat, "lot", f"{p}.fields"),
                               "note": l.get("note", "")[:2000], "qty": l["qty"], "left": l.get("left")})
        return it

    def sake(self, x, path):
        x = self.take(x, "sake", path)
        unknown = [t for t in x.get("traits", []) if t not in dict(SN.TRAITS)]
        if unknown:
            self.bad(f"{path}.traits", f"unknown: {', '.join(unknown)}. Traits: {', '.join(k for k, _ in SN.TRAITS)}")
        data = {k: v for k, v in x.items() if k not in ("name", "note", "tastings")}
        done, _ = SN.clean({"name": x.get("name"), "data": data, "note": x.get("note", "")})
        if done is None:
            return None
        if "bottled" in data and "bottled" not in done["data"]:
            self.bad(f"{path}.bottled", "YYYY-MM or YYYY-MM-DD is expected")
        done["tastings"] = []
        for p, t in self.rows(x.get("tastings"), f"{path}.tastings"):
            t, d = self.tasting(t, p)
            why = TS.check(d, t.get("note", ""))
            if why and self.fine(p):
                self.bad(p, why)
            if "time" not in t:
                self.bad(p, '"time" is missing')
            elif not why:
                done["tastings"].append({"ts": t["time"], "data": d, "note": t.get("note", "")})
        return done
