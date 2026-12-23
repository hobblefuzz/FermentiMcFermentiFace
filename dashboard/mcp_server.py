"""MCP endpoint of the dashboard: /mcp (Streamable HTTP, JSON replies).

Lets Claude read the sake batches, the fermenter and the trackers and - with
a read + write token - log measurements, notes, additions and finished tasks.

  Claude Code     claude mcp add --scope user --transport http fermenter \
                    http://<host>:8080/mcp --header "Authorization: Bearer fmc_..."
  Claude Desktop  the extension from /api/mcp/fermentimcfermentiface.mcpb (System ->
                  Accounts & access): a small Node program (mcpb/index.js) that passes
                  the messages between Claude and this endpoint

The tools call the dashboard's own REST endpoints (Flask test client) with
the caller's token, so the token's scope and the "token:<name>" in the
change log apply exactly as for any other API call.  The write tools are
offered only to tokens that may use them.  Requests from a foreign web page (Origin
header of another host) are refused.

Own spreadsheets: import_guide explains the way to a Claude that knows
nothing of this dashboard, check_import tries, import_data writes and
undo_import takes back (sheet_api.py).
"""

from __future__ import annotations

import datetime
import io
import json
import os
import time
import urllib.parse
import zipfile

from flask import Blueprint, Response, current_app, g, jsonify, request

import import_guide
import version
from sake.schedule import added_at

bp = Blueprint("mcp", __name__)

NAME, TITLE = "fermentimcfermentiface", "FermentiMcFermentiFace"
PROTOCOLS = ("2025-06-18", "2025-03-26", "2024-11-05")       # newest first
DAY = 86400
HERE = os.path.dirname(os.path.abspath(__file__))
MCPB_DIR = os.path.join(HERE, "mcpb")
MCPB_FILE = "fermentimcfermentiface.mcpb"
MCPB_VERSION = "1.0.0"                   # the extension (bridge); the tools live here
REPO = "https://github.com/hobblefuzz/FermentiMcFermentiFace"

INSTRUCTIONS = """Sake brewing dashboard (FermentiMcFermentiFace): koji fermenter, moromi temperature trackers,
recipes and batches. A batch starts with the Moto (day 0); the rice, koji and water go in at stages
(Hatsuzoe, Nakazoe, Tomezoe; Odori = a pause); moromi day 1 is the Tomezoe. Measurements: Brix and the
specific gravity give Baume (falls as the sugar ferments), SMV (nihonshu-do, about -10 x Baume) and ABV.
delta_baume_per_day is the drop by fermentation; after water was added the part of the dilution is given
apart (baume_drop_by_water), since water lowers Baume and ABV at once.
The forecast says when Baume reaches the target. Times are local times of the dashboard
(YYYY-MM-DD HH:MM). Without a batch argument the tools use the only running batch.
To bring in recipes, batches, inventory or tasting notes from the user's own files (Excel, CSV, notes),
call import_guide first: it explains the whole way."""


class ToolError(Exception):
    pass


def api(method: str, path: str, body=None):
    """A call to the dashboard's own API with the caller's credentials."""
    headers = {"Accept": "application/json"}
    for h in ("Authorization", "Cookie"):
        if request.headers.get(h):
            headers[h] = request.headers[h]
    resp = current_app.test_client(use_cookies=False).open(path, method=method, headers=headers, json=body)
    try:
        data = resp.get_json(silent=True)
    finally:
        resp.close()
    if resp.status_code >= 400:
        msg = data.get("error") if isinstance(data, dict) else None
        raise ToolError(f"dashboard: {msg or resp.status} (HTTP {resp.status_code})")
    return data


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
                  "density_by": x.get("density_by"), "abv_by": x.get("abv_by"),
                  "abv_other_way": r(x.get("abv_alt"), 1), "abv_other_way_by": x.get("abv_alt_by"),
                  "measured_another_way": sorted((x.get("method_change") or {}).keys()) or None,
                  "delta_baume_per_day": r(x.get("delta_be")), "rate": x.get("rate"),
                  "delta_baume_measured": r(x.get("delta_be_measured")) if x.get("dilution_be") is not None else None,
                  "baume_drop_by_water": r(x.get("dilution_be")),
                  "temp_c": r(x.get("temp_mean") if x.get("temp_mean") is not None else d.get("temp_c"), 1),
                  "acidity_san_do": d.get("acidity"), "amino_san_do": d.get("amino"), "bmd": r(x.get("bmd"), 1),
                  "molality": r(x.get("molality")), "excluded": x.get("excluded") or None,
                  "note": x.get("note")})


def forecast_out(f, start) -> dict:
    dc, ab, fe = f.get("decay") or {}, f.get("ab") or {}, f.get("end") or {}
    out = {"target_baume": r(f.get("target_be")), "target_smv": r(-10 * f["target_be"], 1) if f.get("target_be") is not None else None,
           "target_abv": f.get("target_abv")}
    done = fe.get("criterion") == "done"
    key = "fermentation_done" if done else "target_reached"
    if done:
        out["end_criterion"] = f"fermentation done: the drop falls below {fe.get('done_below')} Baume per day"
    end = (fe.get("day") if fe else dc.get("end_day")) or {}
    if end.get("value") is not None and start:
        out[key] = fmt_ts(start + end["value"] * DAY)
        if end.get("low") is not None and end.get("high") is not None:
            out[key + "_90pct"] = [fmt_ts(start + end["low"] * DAY), fmt_ts(start + end["high"] * DAY)]
    elif dc and not done:
        out["target_reached"] = "not at this pace: Baume levels out above the target"
    if done and fe.get("be") is not None:
        out["baume_at_the_end"] = r(fe["be"])
    if f.get("converted"):
        out["basis"] = "measurements converted to the water in the batch now (water was added)"
    if dc.get("floor_be") is not None:
        out["final_baume"] = r(dc["floor_be"])
    at = (fe.get("abv") if fe else ab.get("abv_at_target")) or {}
    if at.get("value") is not None:
        out["abv_at_the_end" if done else "abv_at_target"] = r(at["value"], 1)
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
                  "logs": t.get("action") or None, "done": fmt_ts(t.get("done_ts")),
                  "done_by": t.get("done_by") if t.get("done_ts") else None})


def t_batch_schedule(a):
    b = find_batch(a.get("batch"))
    s = api("GET", f"/api/batches/{b['id']}/schedule")
    tasks = [task_out(t) for t in s["tasks"] if a.get("include_done") or not t.get("done_ts")]
    return {"batch": b["name"], "tasks": tasks}


def t_batch_plan(a):
    b = find_batch(a.get("batch"))
    full = api("GET", f"/api/batches/{b['id']}")
    p, am = full["plan"], full["amounts"]
    at = added_at(p)

    def adds_at(stage):                 # where the schedule adds them (days after the stage)
        out = []
        for x in am.get("additions", []):
            w = at.get(x.get("id") or next((a["id"] for a in p["additions"] if a["name"] == x["name"]), None)) or {}
            if w.get("stage") == stage and x.get("amount"):
                off = w.get("offset") or 0
                out.append(f'{x["name"]} {r(x["amount"], 2)} {x.get("unit") or "g"}' + (f" (+{off:g} d)" if off else ""))
        return out
    stages = [clean({"stage": st["name"], "day": st["day"], "kakemai_g": r(sa.get("kakemai_g"), 0),
                     "koji_g": r(sa.get("koji_g"), 0), "water_ml": r(sa.get("water_ml"), 0),
                     "additions": adds_at(st["name"])})
              for st in p["stages"] for sa in [next((x for x in am["stages"] if x["name"] == st["name"]), {})]]
    out = {"batch": b["name"], "status": b["status"], "frozen": b["status"] != "planned",
           "total": {"rice_g": r(am.get("rice_g"), 0), "koji_g": r(am.get("koji_g"), 0),
                     "kakemai_g": r(am.get("kakemai_g"), 0), "water_ml": r(am.get("water_ml"), 0)},
           "stages": stages, "targets": p.get("targets"), "tome_stage": p.get("tome_stage")}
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
                  "without_price": c.get("missing"), "estimated": r(c.get("estimated")),
                  "lines": [clean({"item": x["name"], "amount": r(x.get("amount"), 1), "unit": x.get("unit"),
                                   "cost": r(x.get("cost")), "price_from": x.get("source"),
                                   "estimate": x.get("estimate") or None})
                            for x in c.get("lines", [])]})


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
            raise ToolError("no matching water. Waters (inventory): " + ", ".join(s["name"] for s in w["sources"]))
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
    out = {"profile": prof["name"], "volume_l": vol, "salts_selected": [salt_names[k] for k in salts],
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
    keys = ("brix", "sg", "baume", "smv", "abv", "temp_c", "acidity", "amino", "flask_empty_g", "flask_water_g",
            "flask_sample_g")
    data = {k: a[k] for k in keys if a.get(k) is not None}
    if not data:
        raise ToolError("give at least one reading (e.g. brix and sg)")
    data.update({k: a[k] for k in ("abv_method", "abv_by", "abv_factor") if a.get(k) is not None})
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


# ------------------------------------------------------------------ own spreadsheets
def t_import_guide(a):
    if a.get("topic") == "tasting":
        return import_guide.tasting_words()
    inv = api("GET", "/api/inventory")
    have = {"recipes": [t["name"] for t in api("GET", "/api/templates")],
            "batches": [b["name"] for b in api("GET", "/api/batches")],
            "partners": [p["name"] for p in inv["partners"]],
            "items": [f'{i["name"]} ({i["category"]})' for i in inv["items"]],
            "sakes": [s["name"] for s in api("GET", "/api/sensory")["rows"] if s["kind"] == "sake"]}
    return import_guide.guide({c["key"]: c for c in inv["categories"]}, inv["currency"], have, may("write"))


def _parts(a) -> dict:
    out = {k: a[k] for k in SHEET_KINDS if a.get(k) not in (None, "")}
    for k, v in out.items():
        if isinstance(v, str):                         # some clients send lists as JSON text
            try:
                out[k] = json.loads(v)
            except ValueError:
                raise ToolError(f"{k}: a list is expected, not a text")
    return out


def _report(d) -> dict:
    return clean({k: v for k, v in d.items() if k not in ("dry", "ok")})


def t_check_import(a):
    d = api("POST", "/api/import/sheet?dry=1", _parts(a))
    if d["problems"]:
        return {"can_be_imported": False, "problems": d["problems"][:60], "more_problems": max(0, len(d["problems"]) - 60),
                "warnings": d["warnings"][:60], "next": "Correct these and check again. Nothing was written."}
    return {"can_be_imported": True, **_report(d),
            "next": "Nothing was written. Compare the amounts and the computed values with the sheet's own numbers, show the "
                    "person what would be created with the warnings, and call import_data with the same content after their yes."}


def t_import_data(a):
    d = api("POST", "/api/import/sheet", _parts(a))
    out = {"imported": bool(d.get("import_id")), **_report(d)}
    if d.get("import_id"):
        out["next"] = f'To take it back: undo_import with import_id {d["import_id"]}.'
    return out


def t_undo_import(a):
    want = str(a.get("import_id") or "").strip()
    if not want:
        rows = api("GET", "/api/import/sheet")
        return {"imports": [{"import_id": i["id"], "time": fmt_ts(i["ts"]), "records": i["records"]} for i in rows]}
    d = api("DELETE", "/api/import/sheet/" + urllib.parse.quote(want, safe=""))
    return clean({"taken_back": d["removed"], "kept": d["kept"]})


# ------------------------------------------------------------------ tool table
BATCH = {"batch": {"type": "string", "description": "Batch name or id; empty = the only running batch"}}
TIME = {"time": {"type": "string", "description": "Local time YYYY-MM-DD HH:MM; empty = now"}}
NUM = {"type": "number"}
SHEET_KINDS = {"recipes": "Recipes", "batches": "Batches with recipe, start, end, measurements, notes, additions, pressing …",
               "partners": "Manufacturers, suppliers, buyers", "items": "Inventory items with their lots",
               "sakes": "Sakes not brewed here, with tastings"}
SHEET = {k: {"anyOf": [{"type": "array", "items": {"type": "object"}}, {"type": "object"}],
             "description": f'{v}: a list of objects, or a table {{"columns": [], "rows": [[]]}} (fields: import_guide)'}
         for k, v in SHEET_KINDS.items()}


RANK = {"read": 0, "document": 1, "write": 2, "admin": 3}      # what a token may do (auth.py ROLES)


def tool(name, title, desc, props=None, required=(), need="read", fn=None, changes=None, destroys=False):
    """need: what the token must be allowed to do; changes: whether it changes data (unless said: if it needs more than read)."""
    changes = need != "read" if changes is None else changes
    return {"name": name, "title": title, "description": desc, "fn": fn, "need": need,
            "inputSchema": {"type": "object", "properties": props or {}, "required": list(required),
                            "additionalProperties": False},
            "annotations": {"title": title, "readOnlyHint": not changes, "destructiveHint": destroys,
                            "idempotentHint": not changes, "openWorldHint": False}}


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
    tool("batch_schedule", "Batch schedule", "Tasks of a batch with their dates (open ones; include_done for all). "
         "anchor: the stage the task hangs on (stages are additions of rice and water and steps such as pressing or "
         "bottling). logs: what logging the task means (addition of its stage, press, dilution, step:<oribiki = "
         "racking, hiire = pasteurisation, storage = maturation, filtration, bottling>); such a task is done when that "
         "entry is logged (done_by entry), else it can be ticked once the batch runs (done_by tick).",
         {**BATCH, "include_done": {"type": "boolean"}}, fn=t_batch_schedule),
    tool("batch_plan", "Batch plan",
         "The recipe of a batch: stages with day, kakemai, koji and water, the additions the schedule adds at each "
         "(acid, salts, yeast; days after the stage), targets, brewing "
         "water blend; for a started batch also what was logged per stage vs. the plan.", BATCH, fn=t_batch_plan),
    tool("batch_costs", "Batch costs", "Cost lines, total and price per litre of a batch, from the inventory: "
         "price_from lot = booked from a lot; item / blend = estimated (not booked yet) at the inventory item's price or "
         "the planned water blend; none = no price.", BATCH, fn=t_batch_costs),
    tool("fermenter_status", "Fermenter status",
         "The koji fermenter now: core and chamber temperature, humidity, heater and fans, running profile, setpoints.",
         fn=t_fermenter_status),
    tool("tracker_status", "Tracker temperatures",
         "Moromi temperature trackers: latest readings; for one tracker also min / max / mean and the course "
         "over the last hours.",
         {"device": {"type": "string", "description": "Tracker id; empty = all (or the only one)"},
          "hours": {"type": "number", "description": "Span for the course, default 24"}}, fn=t_tracker_status),
    tool("water_blend", "Brewing water blend",
         "Water calculator: best and cheapest blend of the waters (inventory) with the selected salts for a volume and "
         "target profile; values off target are listed.",
         {"volume_l": {"type": "number", "description": "Litres of brewing water"},
          "sources": {"type": "array", "items": {"type": "string"}, "description": "Water names (inventory items of category Water); empty = all"},
          "profile": {"type": "string", "description": "Target profile name; empty = the last used"}},
         ("volume_l",), fn=t_water_blend),
    tool("add_measurement", "Log a measurement",
         "Log a measurement of a started batch. Brix (refractometer) and the density: sg directly, the three "
         "pycnometer weights, or a reading of a Japanese Baume hydrometer (baume) or nihonshu-do meter (smv). "
         "ABV comes from Brix and SG, or give abv measured directly (with abv_method). Returns the computed "
         "Baume, SMV and ABV and the ways they were measured.",
         {**BATCH, **TIME, "brix": NUM, "sg": NUM, "temp_c": NUM,
          "baume": {"type": "number", "description": "Baume read on a Baume hydrometer (15 °C) instead of sg"},
          "smv": {"type": "number", "description": "SMV read on a nihonshu-do meter (15 °C) instead of sg"},
          "abv": {"type": "number", "description": "ABV measured directly (% vol, as read)"},
          "abv_method": {"type": "string", "enum": ["ebulliometer", "distillation", "meter", "lab", "other"]},
          "abv_factor": {"type": "number", "description": "Dilution factor of the abv reading (1:1 diluted = 2)"},
          "abv_by": {"type": "string", "enum": ["brix_sg", "measured"],
                     "description": "Which ABV counts when both are there (default: measured)"},
          "acidity": {"type": "number", "description": "Acidity as san-do (ml of 0.1 N NaOH per 10 ml sample)"},
          "amino": {"type": "number", "description": "Amino acidity as amino-san-do (formol titration, ml of 0.1 N NaOH per 10 ml)"},
          "flask_empty_g": NUM, "flask_water_g": NUM, "flask_sample_g": NUM, "note": {"type": "string"}},
         need="document", fn=t_add_measurement),
    tool("add_note", "Add a note", "A note in the batch log (observation, smell, foam, ...).",
         {**BATCH, **TIME, "text": {"type": "string"}}, ("text",), need="document", fn=t_add_note),
    tool("complete_task", "Mark a task done", "Mark a task of the batch schedule as done (task id or part of its text).",
         {**BATCH, **TIME, "task": {"type": "string"}}, ("task",), need="document", fn=t_complete_task),
    tool("log_addition", "Log an addition",
         "Log what went into the batch at a stage: water ml, kakemai and koji in g (dry rice; with a rice lot "
         "named: the weight as added from that lot), extras like lactic acid or salts.",
         {**BATCH, **TIME, "stage": {"type": "string", "description": "Stage name of the plan"},
          "water_ml": NUM, "kakemai_g": NUM, "koji_g": NUM,
          "kakemai_lot": {"type": "string"}, "koji_lot": {"type": "string"},
          "extras": {"type": "array", "items": {"type": "object", "properties": {
              "name": {"type": "string"}, "amount": NUM, "unit": {"type": "string"}}, "required": ["name", "amount"]}},
          "note": {"type": "string"}},
         ("stage",), need="document", fn=t_log_addition),
    tool("import_guide", "Guide: import own spreadsheets",
         "Read this first when the user wants to bring recipes, batches, measurements, inventory or tasting notes from "
         "their own files (Excel, CSV, text) into the dashboard: how to go about it, units, every field, what is there "
         "already. Topic tasting: the words of a tasting.",
         {"topic": {"type": "string", "enum": ["import", "tasting"], "description": "Empty = import"}}, fn=t_import_guide),
    tool("check_import", "Check an import",
         "Try an import without writing anything: lists every problem with its place, and what the dashboard computes, to "
         "compare with the spreadsheet. The fields are in import_guide.", SHEET, need="write", changes=False, fn=t_check_import),
    tool("import_data", "Import data",
         "Create recipes, batches with their history, partners, inventory and sakes. Only after check_import found no "
         "problems and the user has seen what will be created and said yes. Existing records are not changed.",
         SHEET, need="write", fn=t_import_data),
    tool("undo_import", "Take an import back",
         "Take back what an import created (except what was changed or used since). Only when the user asks for it. "
         "Without import_id: the last imports.",
         {"import_id": {"type": "string"}}, need="write", destroys=True, fn=t_undo_import),
]
BY_NAME = {t["name"]: t for t in TOOLS}


def may(need: str) -> bool:
    """Whether the request's token may do this; without a token only reading."""
    return RANK[need] <= (RANK.get(g.get("scope"), 0) if g.get("via") == "token" else 0)


def tools():
    return [t for t in TOOLS if may(t["need"])]


# ------------------------------------------------------------------ JSON-RPC
def ok(mid, result):
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def error(mid, code, message):
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}}


def call(t, args):
    try:
        res = t["fn"](args if isinstance(args, dict) else {})
        text = res if isinstance(res, str) else json.dumps(res, ensure_ascii=False)
        return {"content": [{"type": "text", "text": text}], "isError": False}
    except ToolError as e:
        return {"content": [{"type": "text", "text": str(e)}], "isError": True}


def handle(msg):
    """One JSON-RPC message -> the reply, None for notifications and responses."""
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or "method" not in msg:
        if isinstance(msg, dict) and "id" in msg and "method" not in msg:
            return None                                # a response to us: none expected
        return error(msg.get("id") if isinstance(msg, dict) else None, -32600, "invalid request")
    if "id" not in msg:                                # notification
        return None
    mid, method, params = msg["id"], msg["method"], msg.get("params") or {}
    try:
        if method == "initialize":
            want = params.get("protocolVersion")
            return ok(mid, {"protocolVersion": want if want in PROTOCOLS else PROTOCOLS[0],
                            "capabilities": {"tools": {"listChanged": False}},
                            "serverInfo": {"name": NAME, "title": TITLE, "version": version.VERSION},
                            "instructions": INSTRUCTIONS})
        if method == "ping":
            return ok(mid, {})
        if method == "tools/list":
            return ok(mid, {"tools": [{k: t[k] for k in ("name", "title", "description", "inputSchema",
                                                         "annotations")} for t in tools()]})
        if method == "tools/call":
            name = params.get("name")
            t = BY_NAME.get(name)
            if not t:
                return error(mid, -32602, f"unknown tool: {name}")
            if t not in tools():
                return error(mid, -32602, f"{name} needs a token that may {'log entries' if t['need'] == 'document' else 'read and write'}")
            return ok(mid, call(t, params.get("arguments") or {}))
        return error(mid, -32601, f"method not found: {method}")
    except Exception as e:                             # noqa: BLE001 - one broken call must not end the session
        return error(mid, -32603, f"internal error: {e}")


@bp.route("/mcp", methods=["POST"])
def endpoint():
    """MCP (Streamable HTTP, JSON replies) for Claude Code and the Claude Desktop extension."""
    origin = request.headers.get("Origin")
    if origin and urllib.parse.urlsplit(origin).netloc != request.host:
        return jsonify({"error": "requests from other web pages are not allowed"}), 403
    msg = request.get_json(silent=True)
    if msg is None:
        return jsonify(error(None, -32700, "parse error")), 400
    if isinstance(msg, list):                          # a batch (protocol 2025-03-26)
        out = [x for x in (handle(m) for m in msg) if x is not None]
        return jsonify(out) if out else Response(status=202)
    reply = handle(msg)
    return jsonify(reply) if reply is not None else Response(status=202)


# ------------------------------------------------------------------ Claude Desktop extension
def manifest(url: str) -> dict:
    """manifest.json of the extension (MCPB 0.3); url: this dashboard, as default."""
    return {
        "manifest_version": "0.3",
        "name": NAME,
        "display_name": TITLE,
        "version": MCPB_VERSION,
        "description": "Sake batches, koji fermenter and moromi trackers of your FermentiMcFermentiFace dashboard.",
        "long_description": "Claude reads the batches (status, forecast, measurements, plan, schedule, costs), the "
                            "koji fermenter, the moromi trackers and the water calculator. With a read + write "
                            "token it can also log measurements, notes, additions and finished tasks, and bring "
                            "in recipes, batches, inventory and tasting notes from your own spreadsheets. Talks "
                            "to the dashboard in your network.",
        "author": {"name": TITLE, "url": REPO},
        "repository": {"type": "git", "url": REPO},
        "homepage": REPO,
        "icon": "icon.png",
        "server": {"type": "node", "entry_point": "server/index.js",
                   "mcp_config": {"command": "node", "args": ["${__dirname}/server/index.js"],
                                  "env": {"FERMENTER_URL": "${user_config.url}",
                                          "FERMENTER_TOKEN": "${user_config.token}"}}},
        "tools": [{"name": t["name"], "description": t["description"]} for t in TOOLS],
        "keywords": ["sake", "koji", "fermentation", "brewing"],
        "license": "MIT",
        "compatibility": {"platforms": ["darwin", "win32"], "runtimes": {"node": ">=16.0.0"}},
        "user_config": {
            "url": {"type": "string", "title": "Dashboard address",
                    "description": "Address of the FermentiMcFermentiFace dashboard in your network",
                    "default": url, "required": True},
            "token": {"type": "string", "title": "API token",
                      "description": "Dashboard: System, Accounts & access, + New token (starts with fmc_). "
                                     "read + write lets Claude also log measurements and notes.",
                      "sensitive": True, "required": True},
        },
    }


def bundle(url: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", json.dumps(manifest(url), indent=2, ensure_ascii=False) + "\n")
        z.write(os.path.join(MCPB_DIR, "index.js"), "server/index.js")
        z.write(os.path.join(MCPB_DIR, "icon.png"), "icon.png")
    return buf.getvalue()


@bp.route("/api/mcp/" + MCPB_FILE)
def extension():
    """The Claude Desktop extension, with this dashboard's address filled in."""
    return Response(bundle(request.host_url.rstrip("/")), mimetype="application/zip",
                    headers={"Content-Disposition": f"attachment; filename={MCPB_FILE}"})
