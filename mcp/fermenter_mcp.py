#!/usr/bin/env python3
"""MCP server for the FermentiMcFermentiFace dashboard.

Lets an MCP client (Claude Desktop, Claude Code, ...) read the sake batches,
the fermenter and the trackers, and - with a write token - log measurements,
notes, additions and finished tasks.  Runs on the computer the client runs
on and talks to the dashboard over HTTP.  Python 3.9+, standard library only.

  FERMENTER_URL     dashboard address, e.g. http://<host>:8080
  FERMENTER_TOKEN   API token (dashboard: System -> API & access); a read
                    token offers the reading tools only
  FERMENTER_READONLY=1  reading tools only, whatever the token may do

Claude Code:
  claude mcp add fermenter -e FERMENTER_URL=http://<host>:8080 \\
      -e FERMENTER_TOKEN=fmc_... -- python3 /path/to/fermenter_mcp.py

Transport: MCP over stdio (JSON-RPC 2.0, one message per line).
"""

from __future__ import annotations

import datetime
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

NAME, TITLE, VERSION = "fermentimcfermentiface", "FermentiMcFermentiFace", "1.0"
PROTOCOLS = ("2025-06-18", "2025-03-26", "2024-11-05")       # newest first
URL = os.environ.get("FERMENTER_URL", "http://localhost:8080").rstrip("/")
TOKEN = os.environ.get("FERMENTER_TOKEN", "").strip()
READONLY = os.environ.get("FERMENTER_READONLY", "") not in ("", "0", "false", "no")
DAY = 86400

INSTRUCTIONS = """Sake brewing dashboard (FermentiMcFermentiFace): koji fermenter, moromi temperature trackers,
recipes and batches. A batch starts with the Moto (day 0); the rice, koji and water go in at stages
(Hatsuzoe, Nakazoe, Tomezoe; Odori = a pause); moromi day 1 is the Tomezoe. Measurements: Brix and the
specific gravity give Baume (falls as the sugar ferments), SMV (nihonshu-do, about -10 x Baume) and ABV.
The forecast says when Baume reaches the target. Times are local times of this computer
(YYYY-MM-DD HH:MM). Without a batch argument the tools use the only running batch."""


class ToolError(Exception):
    pass


# ------------------------------------------------------------------ HTTP
def api(method: str, path: str, body=None, timeout: float = 30):
    headers = {"Accept": "application/json"}
    data = None
    if TOKEN:
        headers["Authorization"] = "Bearer " + TOKEN
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(URL + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode() or "null")
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read().decode()).get("error")
        except Exception:                              # noqa: BLE001
            msg = None
        if e.code == 401:
            msg = (msg or "unauthorised") + " - check FERMENTER_TOKEN"
        raise ToolError(f"dashboard: {msg or e.reason} (HTTP {e.code})")
    except (urllib.error.URLError, OSError) as e:
        raise ToolError(f"dashboard not reachable at {URL}: {getattr(e, 'reason', e)}")


# ------------------------------------------------------------------ helpers
def fmt_ts(ts):
    if ts is None:
        return None
    return datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")


def parse_time(v) -> float:
    """'YYYY-MM-DD HH:MM' (local) or None / 'now' -> unix time."""
    if v in (None, "", "now"):
        return time.time()
    try:
        return datetime.datetime.fromisoformat(str(v).strip().replace("T", " ")).timestamp()
    except ValueError:
        raise ToolError(f'time "{v}": use YYYY-MM-DD HH:MM (local time)')


def r(v, d=2):
    return None if v is None else round(v, d)


def clean(o):
    """Drop None values and empty lists / dicts, recursively, for short replies."""
    if isinstance(o, dict):
        out = {k: clean(v) for k, v in o.items()}
        return {k: v for k, v in out.items() if v not in (None, [], {}, "")}
    if isinstance(o, list):
        return [clean(v) for v in o]
    return o


def find_batch(ref) -> dict:
    items = api("GET", "/api/batches")
    if ref in (None, ""):
        run = [b for b in items if b["status"] == "running"]
        if len(run) == 1:
            return run[0]
        names = ", ".join(f'{b["name"]} ({b["status"]})' for b in items) or "none"
        raise ToolError(f"{len(run)} batches running - name one. Batches: {names}")
    s = str(ref).strip()
    if s.isdigit():
        for b in items:
            if b["id"] == int(s):
                return b
    exact = [b for b in items if b["name"].lower() == s.lower()]
    if len(exact) == 1:
        return exact[0]
    part = [b for b in items if s.lower() in b["name"].lower()]
    if len(part) == 1:
        return part[0]
    raise ToolError(f'no single batch "{s}". Batches: ' + ", ".join(b["name"] for b in items))


def batch_line(b) -> dict:
    out = {"id": b["id"], "name": b["name"], "status": b["status"], "started": fmt_ts(b.get("started")),
           "finished": fmt_ts(b.get("finished"))}
    if b["status"] == "running" and b.get("started"):
        out["day"] = int((time.time() - b["started"]) // DAY)
    return out


def row_out(x) -> dict:
    d = x.get("data") or {}
    return clean({"id": x.get("id"), "time": fmt_ts(x["ts"]), "day": r(x.get("day"), 1),
                  "moromi_day": r(x.get("moromi_day"), 1), "brix": d.get("brix"), "sg": r(x.get("sg"), 4),
                  "baume": r(x.get("baume")), "smv": r(x.get("smv"), 1), "abv": r(x.get("abv"), 1),
                  "delta_baume_per_day": r(x.get("delta_be")), "rate": x.get("rate"),
                  "temp_c": r(x.get("temp_mean") if x.get("temp_mean") is not None else d.get("temp_c"), 1),
                  "acidity_ml": d.get("acidity"), "amino_ml": d.get("amino"), "bmd": r(x.get("bmd"), 1),
                  "molality": r(x.get("molality")), "excluded": x.get("excluded") or None,
                  "note": x.get("note")})


def forecast_out(f, start) -> dict:
    dc, ab = f.get("decay") or {}, f.get("ab") or {}
    end = dc.get("end_day") or {}
    out = {"target_baume": r(f.get("target_be")), "target_smv": r(-10 * f["target_be"], 1) if f.get("target_be") is not None else None,
           "target_abv": f.get("target_abv")}
    if end.get("value") is not None and start:
        out["target_reached"] = fmt_ts(start + end["value"] * DAY)
        if end.get("low") is not None and end.get("high") is not None:
            out["target_reached_90pct"] = [fmt_ts(start + end["low"] * DAY), fmt_ts(start + end["high"] * DAY)]
    elif dc:
        out["target_reached"] = "not at this pace: Baume levels out above the target"
    if dc.get("floor_be") is not None:
        out["final_baume"] = r(dc["floor_be"])
    at = ab.get("abv_at_target") or {}
    if at.get("value") is not None:
        out["abv_at_target"] = r(at["value"], 1)
    return clean(out)


# ------------------------------------------------------------------ reading tools
def t_list_batches(a):
    return [batch_line(b) for b in api("GET", "/api/batches")]


def t_batch_status(a):
    b = find_batch(a.get("batch"))
    out = batch_line(b)
    if b["status"] == "planned":
        out["note"] = "planned, not started: see batch_plan and batch_schedule"
        return out
    A = api("GET", f"/api/batches/{b['id']}/analysis")
    start = A["settings"]["start_ts"]
    m = A.get("moromi") or {}
    now = b.get("finished") or time.time()
    if m.get("tome") and now >= m["tome"]["ts"]:
        out["moromi_day"] = int((now - m["tome"]["ts"]) // DAY) + 1
    rows = [x for x in A["rows"] if not x.get("excluded")]
    if rows:
        out["last_measurement"] = row_out(rows[-1])
    out["measurements"] = len(A["rows"])
    out["forecast"] = forecast_out(A["forecast"], start)
    ref = A.get("reference")
    if ref:
        last = ref.get("last") or {}
        cmp_ = last.get("cmp") or {}
        out["reference"] = clean({"name": ref["name"], "days_ahead": r(cmp_.get("ahead_days"), 1),
                                  "baume": cmp_.get("baume") and {"ref": r(cmp_["baume"]["ref"]), "level": cmp_["baume"]["level"]},
                                  "abv": cmp_.get("abv") and {"ref": r(cmp_["abv"]["ref"], 1), "level": cmp_["abv"]["level"]}})
    pva = A.get("plan_vs_actual") or {}
    out["stages_logged"] = [s["name"] for s in pva.get("stages", []) if s.get("actual")]
    out["stages_open"] = [s["name"] for s in pva.get("stages", []) if not s.get("actual")]
    y = A.get("yield") or {}
    if y.get("pressed"):
        pr = y["pressed"]
        out["pressed"] = clean({"time": fmt_ts(pr.get("ts")), "genshu_l": r(pr.get("volume_l")),
                                "abv": r(pr.get("abv"), 1)})
    elif (y.get("expected") or {}).get("volume_l") is not None:
        out["expected_genshu_l"] = r(y["expected"]["volume_l"])
    out["warnings"] = A.get("warnings") or []
    sched = api("GET", f"/api/batches/{b['id']}/schedule")
    open_ = [t for t in sched["tasks"] if not t.get("done_ts")]
    soon = time.time() - DAY / 2                      # today's tasks still count as next
    out["next_tasks"] = [task_out(t) for t in open_ if t.get("ts") is None or t["ts"] >= soon][:3]
    past = sum(1 for t in open_ if t.get("ts") is not None and t["ts"] < soon)
    if past:
        out["past_tasks_not_ticked"] = past
    return clean(out)


def t_batch_measurements(a):
    b = find_batch(a.get("batch"))
    if b["status"] == "planned":
        return {"batch": b["name"], "measurements": [], "note": "not started"}
    A = api("GET", f"/api/batches/{b['id']}/analysis")
    rows = [row_out(x) for x in A["rows"]]
    n = a.get("last")
    if n:
        rows = rows[-int(n):]
    notes = [{"time": fmt_ts(x["ts"]), "note": x["note"]} for x in A.get("notes") or []]
    return clean({"batch": b["name"], "measurements": rows, "notes": notes[-int(n):] if n else notes})


def task_out(t) -> dict:
    return clean({"id": t["id"], "time": fmt_ts(t.get("ts")), "day": r(t.get("day"), 1), "task": t["name"],
                  "anchor": t["anchor"], "temp": t.get("temp"), "amounts": t.get("amounts_text"),
                  "done": fmt_ts(t.get("done_ts"))})


def t_batch_schedule(a):
    b = find_batch(a.get("batch"))
    s = api("GET", f"/api/batches/{b['id']}/schedule")
    tasks = [task_out(t) for t in s["tasks"] if a.get("include_done") or not t.get("done_ts")]
    return {"batch": b["name"], "tasks": tasks}


def t_batch_plan(a):
    b = find_batch(a.get("batch"))
    full = api("GET", f"/api/batches/{b['id']}")
    p, am = full["plan"], full["amounts"]
    stages = [clean({"stage": st["name"], "day": st["day"], "kakemai_g": r(sa.get("kakemai_g"), 0),
                     "koji_g": r(sa.get("koji_g"), 0), "water_ml": r(sa.get("water_ml"), 0),
                     "additions": [f'{x["name"]} {r(x["amount"], 2)} {x.get("unit") or "g"}'
                                   for x in am.get("additions", []) if x.get("stage") == st["name"] and x.get("amount")]})
              for st, sa in zip(p["stages"], am["stages"])]
    out = {"batch": b["name"], "status": b["status"], "frozen": b["status"] != "planned",
           "total": {"rice_g": r(am.get("rice_g"), 0), "koji_g": r(am.get("koji_g"), 0),
                     "kakemai_g": r(am.get("kakemai_g"), 0), "water_ml": r(am.get("water_ml"), 0)},
           "stages": stages, "yeast": clean({"stage": p["yeast"].get("stage"), "dry_g": r((am.get("yeast") or {}).get("dry_g"), 1)}),
           "targets": p.get("targets"), "tome_stage": p.get("tome_stage")}
    w = p.get("water")
    if w:
        out["brewing_water"] = {"profile": w["profile"].get("name"), "price_per_l": r(w.get("price_l"), 3),
                                "sources": [f'{s["name"]} {r(100 * s["share"], 1)} %' for s in w["sources"]]}
    if b["status"] != "planned":
        A = api("GET", f"/api/batches/{b['id']}/analysis")
        out["logged"] = [clean({"stage": s["name"],
                                "time": fmt_ts(s["actual"]["ts"]) if s.get("actual") else "not yet",
                                "diff_vs_plan": s.get("diff")}) for s in A["plan_vs_actual"]["stages"]]
    return clean(out)


def t_batch_costs(a):
    b = find_batch(a.get("batch"))
    y = api("GET", f"/api/batches/{b['id']}/yield")
    c = y.get("costs") or {}
    return clean({"batch": b["name"], "currency": c.get("currency"), "total": r(c.get("total")),
                  "per_l_genshu": r(c.get("per_l_genshu")), "per_l_bottled": r(c.get("per_l_bottled")),
                  "basis": c.get("volume_basis"), "genshu_l": r(c.get("genshu_l")),
                  "without_price": c.get("missing"),
                  "lines": [clean({"item": x["name"], "amount": r(x.get("amount"), 1), "unit": x.get("unit"),
                                   "cost": r(x.get("cost"))}) for x in c.get("lines", [])]})


def t_fermenter_status(a):
    s = api("GET", "/api/status")
    t = s.get("telemetry") or s.get("last") or {}
    out = {"reading": t, "profile": s.get("profile"), "setpoints": s.get("setpoints")}
    if isinstance(t, dict) and t.get("ts"):
        out["reading_time"] = fmt_ts(t["ts"])
    return clean(out)


def t_tracker_status(a):
    latest = api("GET", "/api/track/latest")
    devs = {d: clean({"temp_c": r(e.get("temp"), 2), "time": fmt_ts(e.get("ts")), "last_contact": fmt_ts(e.get("seen")),
                      "battery_v": r(e.get("batt"), 2), "power": e.get("power")}) for d, e in latest.items()}
    dev = a.get("device")
    if not dev:
        if len(devs) != 1:
            return {"trackers": devs}
        dev = next(iter(devs))
    hours = float(a.get("hours") or 24)
    q = urllib.parse.urlencode({"device": dev, "since": time.time() - hours * 3600})
    pts = [p for p in api("GET", "/api/track/log?" + q) if p.get("temp") is not None]
    out = {"device": dev, "now": devs.get(dev), "hours": hours, "readings": len(pts)}
    if pts:
        temps = [p["temp"] for p in pts]
        out.update(min_c=r(min(temps)), max_c=r(max(temps)), mean_c=r(sum(temps) / len(temps)))
        step = max(1, len(pts) // 24)                # about 24 points over the span
        out["course"] = [[fmt_ts(p["ts"]), r(p["temp"], 1)] for p in pts[::step]]
    return clean(out)


def t_water_blend(a):
    w = api("GET", "/api/water")
    srcs = w["sources"]
    if a.get("sources"):
        want = [str(x).lower() for x in a["sources"]]
        srcs = [s for s in srcs if any(x in s["name"].lower() for x in want)]
        if not srcs:
            raise ToolError("no matching water source. Sources: " + ", ".join(s["name"] for s in w["sources"]))
    profs = w["profiles"]
    prof = None
    if a.get("profile"):
        prof = next((p for p in profs if str(a["profile"]).lower() in p["name"].lower()), None)
        if not prof:
            raise ToolError("no such profile. Profiles: " + ", ".join(p["name"] for p in profs))
    else:
        ref = str(w["settings"]["profile"])
        prof = next((p for p in profs if str(p["key"] if p.get("builtin") else p["id"]) == ref), profs[0])
    salts = [s["key"] for s in w["salts"] if s["available"]]
    vol = float(a.get("volume_l") or 0)
    if vol <= 0:
        raise ToolError("volume_l missing")
    res = api("POST", "/api/water/calc", {"sources": [s["id"] for s in srcs], "salts": salts, "profile": prof,
                                          "volume_l": vol})
    names = {s["id"]: s["name"] for s in srcs}
    salt_names = {s["key"]: s["name"] for s in w["salts"]}

    def one(x):
        return clean({"water_l": {names[i]: L for i, L in zip(res["sources"], x["litres"]) if L},
                      "salts_g": {salt_names[k]: g for k, g in x["grams"].items()},
                      "off_target": {k: clean({"value": r(x["values"][k]), "status": e["status"],
                                               "note": x["notes"].get(k)})
                                     for k, e in x["eval"].items() if e["status"] in ("tol", "bad")},
                      "not_in_every_analysis": [k for k, e in x["eval"].items() if e["status"] == "unknown"],
                      "cost": r(x["cost"]["total"]), "without_price": x["cost"]["missing"],
                      "currency": w.get("currency")})
    out = {"profile": prof["name"], "volume_l": vol, "salts_on_hand": [salt_names[k] for k in salts],
           "best_values": one(res["best"])}
    if not res.get("same"):
        out["cheapest"] = one(res["cheapest"])
    out["legend"] = ("mg/L. tol = a should limit missed within its tolerance, bad = a must limit broken; "
                     "not_in_every_analysis = a selected water has no value for it")
    return out


# ------------------------------------------------------------------ writing tools
def _post_event(b, kind, data, note="", ts=None):
    return api("POST", f"/api/batches/{b['id']}/events",
               {"kind": kind, "ts": ts or time.time(), "data": data, "note": note or ""})


def t_add_measurement(a):
    b = find_batch(a.get("batch"))
    keys = ("brix", "sg", "temp_c", "acidity", "amino", "flask_empty_g", "flask_water_g", "flask_sample_g")
    data = {k: a[k] for k in keys if a.get(k) is not None}
    if not data:
        raise ToolError("give at least one reading (e.g. brix and sg)")
    ev = _post_event(b, "measurement", data, a.get("note"), parse_time(a.get("time")))
    A = api("GET", f"/api/batches/{b['id']}/analysis")
    row = next((x for x in A["rows"] if x.get("id") == ev["id"]), None)
    return clean({"logged": True, "batch": b["name"], "event_id": ev["id"],
                  "computed": row_out(row) if row else None, "warnings": A.get("warnings")})


def t_add_note(a):
    b = find_batch(a.get("batch"))
    text = str(a.get("text") or "").strip()
    if not text:
        raise ToolError("the note is empty")
    ev = _post_event(b, "note", {}, text, parse_time(a.get("time")))
    return {"logged": True, "batch": b["name"], "event_id": ev["id"], "time": fmt_ts(ev["ts"])}


def t_complete_task(a):
    b = find_batch(a.get("batch"))
    s = api("GET", f"/api/batches/{b['id']}/schedule")
    q = str(a.get("task") or "").strip().lower()
    hit = [t for t in s["tasks"] if t["id"].lower() == q] or \
          [t for t in s["tasks"] if q and q in t["name"].lower() and not t.get("done_ts")]
    if len(hit) != 1:
        open_ = "; ".join(f'{t["id"]}: {t["name"][:50]}' for t in s["tasks"] if not t.get("done_ts"))
        raise ToolError(f'{"no" if not hit else "more than one"} task matches "{q}". Open tasks: {open_}')
    t = hit[0]
    if t.get("done_ts"):
        return {"already_done": fmt_ts(t["done_ts"]), "task": t["name"]}
    ev = _post_event(b, "task", {"task": t["id"]}, "", parse_time(a.get("time")))
    return {"done": True, "batch": b["name"], "task": t["name"], "event_id": ev["id"]}


def t_log_addition(a):
    b = find_batch(a.get("batch"))
    stage = str(a.get("stage") or "").strip()
    full = api("GET", f"/api/batches/{b['id']}")
    names = [st["name"] for st in full["plan"]["stages"]]
    match = [n for n in names if n.lower() == stage.lower()]
    if not match:
        raise ToolError(f'stage "{stage}" is not in the plan. Stages: ' + ", ".join(names))
    data = {"stage": match[0]}
    for k in ("water_ml", "kakemai_g", "koji_g"):
        if a.get(k) is not None:
            data[k] = a[k]
    if a.get("kakemai_lot") or a.get("koji_lot"):
        lots = api("GET", f"/api/batches/{b['id']}/lots")
        for k in ("kakemai_lot", "koji_lot"):
            if a.get(k):
                hit = [x for x in lots if x["name"].lower() == str(a[k]).lower()]
                if not hit:
                    raise ToolError(f'no rice lot "{a[k]}". Lots: ' + ", ".join(x["name"] for x in lots))
                data[k] = hit[0]["id"]
    data["extras"] = [x for x in a.get("extras") or [] if isinstance(x, dict)]
    ev = _post_event(b, "addition", data, a.get("note"), parse_time(a.get("time")))
    return {"logged": True, "batch": b["name"], "stage": match[0], "event_id": ev["id"], "time": fmt_ts(ev["ts"])}


# ------------------------------------------------------------------ tool table
BATCH = {"batch": {"type": "string", "description": "Batch name or id; empty = the only running batch"}}
TIME = {"time": {"type": "string", "description": "Local time YYYY-MM-DD HH:MM; empty = now"}}
NUM = {"type": "number"}


def tool(name, title, desc, props=None, required=(), write=False, fn=None):
    return {"name": name, "title": title, "description": desc, "fn": fn, "write": write,
            "inputSchema": {"type": "object", "properties": props or {}, "required": list(required),
                            "additionalProperties": False},
            "annotations": {"title": title, "readOnlyHint": not write, "destructiveHint": False,
                            "idempotentHint": not write, "openWorldHint": False}}


TOOLS = [
    tool("list_batches", "List batches", "All sake batches with status (planned / running / finished), start and day.",
         fn=t_list_batches),
    tool("batch_status", "Batch status",
         "Where a batch stands: moromi day, last measurement (Baume, SMV, ABV, temperature), forecast "
         "(when the target Baume is reached, final Baume, ABV), reference course, logged and open stages, "
         "warnings, next tasks.", BATCH, fn=t_batch_status),
    tool("batch_measurements", "Batch measurements",
         "The measurements of a batch with the computed values (Baume, SMV, ABV, change per day, BMD, molality) "
         "and the notes.", {**BATCH, "last": {"type": "integer", "description": "Only the last n"}},
         fn=t_batch_measurements),
    tool("batch_schedule", "Batch schedule", "Tasks of a batch with their dates (open ones; include_done for all).",
         {**BATCH, "include_done": {"type": "boolean"}}, fn=t_batch_schedule),
    tool("batch_plan", "Batch plan",
         "The recipe of a batch: stages with day, kakemai, koji and water, additions, yeast, targets, brewing "
         "water blend; for a started batch also what was logged per stage vs. the plan.", BATCH, fn=t_batch_plan),
    tool("batch_costs", "Batch costs", "Cost lines, total and price per litre of a batch.", BATCH, fn=t_batch_costs),
    tool("fermenter_status", "Fermenter status",
         "The koji fermenter now: core and chamber temperature, humidity, heater and fans, running profile, setpoints.",
         fn=t_fermenter_status),
    tool("tracker_status", "Tracker temperatures",
         "Moromi temperature trackers: latest readings; for one tracker also min / max / mean and the course "
         "over the last hours.",
         {"device": {"type": "string", "description": "Tracker id; empty = all (or the only one)"},
          "hours": {"type": "number", "description": "Span for the course, default 24"}}, fn=t_tracker_status),
    tool("water_blend", "Brewing water blend",
         "Water calculator: best and cheapest blend of the water sources with the salts on hand for a volume and "
         "target profile; values off target are listed.",
         {"volume_l": {"type": "number", "description": "Litres of brewing water"},
          "sources": {"type": "array", "items": {"type": "string"}, "description": "Water source names; empty = all"},
          "profile": {"type": "string", "description": "Target profile name; empty = the last used"}},
         ("volume_l",), fn=t_water_blend),
    tool("add_measurement", "Log a measurement",
         "Log a measurement of a started batch. Brix (refractometer) and the specific gravity: sg directly, or "
         "the three pycnometer weights. Returns the computed Baume, SMV and ABV.",
         {**BATCH, **TIME, "brix": NUM, "sg": NUM, "temp_c": NUM,
          "acidity": {"type": "number", "description": "Acidity, titration ml"},
          "amino": {"type": "number", "description": "Amino acidity, titration ml"},
          "flask_empty_g": NUM, "flask_water_g": NUM, "flask_sample_g": NUM, "note": {"type": "string"}},
         write=True, fn=t_add_measurement),
    tool("add_note", "Add a note", "A note in the batch log (observation, smell, foam, ...).",
         {**BATCH, **TIME, "text": {"type": "string"}}, ("text",), write=True, fn=t_add_note),
    tool("complete_task", "Mark a task done", "Mark a task of the batch schedule as done (task id or part of its text).",
         {**BATCH, **TIME, "task": {"type": "string"}}, ("task",), write=True, fn=t_complete_task),
    tool("log_addition", "Log an addition",
         "Log what went into the batch at a stage: water ml, kakemai and koji in g (dry rice; with a rice lot "
         "named: the weight as added from that lot), extras like lactic acid or salts.",
         {**BATCH, **TIME, "stage": {"type": "string", "description": "Stage name of the plan"},
          "water_ml": NUM, "kakemai_g": NUM, "koji_g": NUM,
          "kakemai_lot": {"type": "string"}, "koji_lot": {"type": "string"},
          "extras": {"type": "array", "items": {"type": "object", "properties": {
              "name": {"type": "string"}, "amount": NUM, "unit": {"type": "string"}}, "required": ["name", "amount"]}},
          "note": {"type": "string"}},
         ("stage",), write=True, fn=t_log_addition),
]
BY_NAME = {t["name"]: t for t in TOOLS}


def may_write():
    """Writing tools only with a write token (and not FERMENTER_READONLY);
    None: the dashboard did not answer, ask again next time."""
    if READONLY or not TOKEN:
        return False
    try:
        w = api("GET", "/api/auth/whoami", timeout=10)
    except ToolError:
        return None
    return w.get("via") == "token" and w.get("scope") == "write"


# ------------------------------------------------------------------ MCP over stdio
class Server:
    def __init__(self):
        self.write = None                              # decided once the dashboard answers

    def tools(self):
        if self.write is None:
            self.write = may_write()
        return [t for t in TOOLS if self.write or not t["write"]]

    def handle(self, msg):
        if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or "method" not in msg:
            if isinstance(msg, dict) and "id" in msg and "method" not in msg:
                return None                            # a response to us: none expected
            return self.error(msg.get("id") if isinstance(msg, dict) else None, -32600, "invalid request")
        mid, method, params = msg.get("id"), msg["method"], msg.get("params") or {}
        if "id" not in msg:                            # notification
            return None
        try:
            if method == "initialize":
                want = params.get("protocolVersion")
                return self.ok(mid, {"protocolVersion": want if want in PROTOCOLS else PROTOCOLS[0],
                                     "capabilities": {"tools": {"listChanged": False}},
                                     "serverInfo": {"name": NAME, "title": TITLE, "version": VERSION},
                                     "instructions": INSTRUCTIONS})
            if method == "ping":
                return self.ok(mid, {})
            if method == "tools/list":
                return self.ok(mid, {"tools": [{k: t[k] for k in ("name", "title", "description", "inputSchema",
                                                                  "annotations")} for t in self.tools()]})
            if method == "tools/call":
                name = params.get("name")
                t = BY_NAME.get(name)
                if not t or t not in self.tools():
                    return self.error(mid, -32602, f"unknown tool: {name}")
                return self.ok(mid, self.call(t, params.get("arguments") or {}))
            return self.error(mid, -32601, f"method not found: {method}")
        except Exception as e:                         # noqa: BLE001 - never kill the server
            return self.error(mid, -32603, f"internal error: {e}")

    @staticmethod
    def call(t, args):
        try:
            res = t["fn"](args)
            return {"content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False)}],
                    "isError": False}
        except ToolError as e:
            return {"content": [{"type": "text", "text": str(e)}], "isError": True}

    @staticmethod
    def ok(mid, result):
        return {"jsonrpc": "2.0", "id": mid, "result": result}

    @staticmethod
    def error(mid, code, message):
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}}


def main():
    srv = Server()
    out = sys.stdout
    for raw in sys.stdin.buffer:
        line = raw.decode("utf-8", "replace").strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            reply = srv.error(None, -32700, "parse error")
        else:
            if isinstance(msg, list):                  # a batch (older protocol versions)
                reply = [x for x in (srv.handle(m) for m in msg) if x is not None] or None
            else:
                reply = srv.handle(msg)
        if reply is not None:
            out.write(json.dumps(reply, ensure_ascii=False) + "\n")
            out.flush()


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    main()
