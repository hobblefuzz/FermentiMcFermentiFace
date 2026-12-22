"""Exports of a batch: workbook (.xlsx), measurements (.csv), schedule (.ics).

Input is what the API already computes: the batch, its analysis (None before
the start), rice lots, schedule and koji runs.
"""

from __future__ import annotations

import csv
import datetime as dt
import io

from . import analysis as A
from . import plan as P
from . import schedule as S
from . import rice as RICE
from . import tasting as TS
from . import units as UN
from . import xlsx

STAGE_LBL = {"soaked": "Soaked", "steamed": "Steamed", "dekoji": "Dekoji", "dried": "Dried"}


def _dt(ts):
    return None if ts is None else dt.datetime.fromtimestamp(ts)


def _r(v, d):
    return None if v is None else round(v, d)


def measurement_rows(an: dict | None) -> list[list]:
    head = ["Time", "Day [d]", "Moromi day [d]", "Brix [°Bx]", "Flask [g]", "+ Water [g]", "+ Sample [g]",
            "Density by", "Baumé read [°Bé]", "SMV read", "ABV read [%]", "Dilution factor", "ABV from", "ABV other way [%]",
            "Acidity [san-do]", "Amino [amino-san-do]", "SG", "Baumé [°Bé]", "SMV", "ABV [%]", "ΔBé fermentation [°Bé/d]", "ΔBé measured [°Bé/d]",
            "Dilution by water [°Bé]", "Temp [°C]",
            "Extract [g/100 ml]", "Orig. extract [°P]", "Dissolution [kg/kg]", "Molality [mol/kg]",
            "BMD [°Bé·d]", "Excluded", "Note"]
    ref = (an or {}).get("reference")
    if ref:                                   # reference course (sake/reference.py)
        head += ["Reference Baumé [°Bé]", "± SD", "Reference ABV [%]", "± SD", "Ahead of the reference [d]"]
    rows = [head]
    for r in (an or {}).get("rows", []):
        d = r.get("data") or {}
        md = r.get("moromi_day")
        temp = r.get("temp_mean") if r.get("temp_mean") is not None else d.get("temp_c")
        rows.append([_dt(r["ts"]), _r(r["day"], 2), _r(md, 2) if md is not None and md >= 1 else None,
                     d.get("brix"), d.get("flask_empty_g"), d.get("flask_water_g"), d.get("flask_sample_g"),
                     A.way_label("density", r.get("density_by")) if r.get("density_by") else "",
                     d.get("baume"), d.get("smv"), d.get("abv"), d.get("abv_factor"),
                     A.way_label("abv", r.get("abv_by"), r.get("abv_name") or "") if r.get("abv_by") else "",
                     _r(r.get("abv_alt"), 2),
                     d.get("acidity"), d.get("amino"), _r(r.get("sg"), 4), _r(r.get("baume"), 2),
                     _r(r.get("smv"), 1), _r(r.get("abv"), 2), _r(r.get("delta_be"), 3),
                     _r(r.get("delta_be_measured"), 3), _r(r.get("dilution_be"), 2), _r(temp, 2),
                     _r(r.get("extract"), 2), _r(r.get("orig_extract"), 2), _r(r.get("dissolution"), 3),
                     _r(r.get("molality"), 3), _r(r.get("bmd"), 1), bool(r.get("excluded")), r.get("note") or ""])
        if ref:
            c = r.get("ref") or {}
            b, a = c.get("baume") or {}, c.get("abv") or {}
            rows[-1] += [_r(b.get("ref"), 2), _r(b.get("sd"), 2), _r(a.get("ref"), 1), _r(a.get("sd"), 1),
                         _r(c.get("ahead_days"), 1)]
    return rows


def schedule_rows(sched: dict) -> list[list]:
    rows = [["Date", "Day [d]", "Anchor", "Task", "Temperature", "Amounts", "Note", "Done"]]
    for t in sched["tasks"]:
        anchor = "Start" if t["anchor"] == "start" else t["anchor"]
        rows.append([_dt(t["ts"]), _r(t["day"], 2), anchor + (f" {t['offset']:+g} d" if t["offset"] else ""),
                     t["name"], t["temp"], t["amounts_text"], t["note"], _dt(t["done_ts"])])
    return rows


def yield_rows(prod: dict | None, end_name: str = "Pressing", big: bool = False) -> list[list]:
    """Sheet "Yield & costs": expected and pressed yield, dilution, cost lines.
    end_name: the plan's name of the end step (pressing, filtering, …); big:
    the kasu in kg."""
    if not prod:
        return []
    y, c = prod["yield"], prod["costs"]
    e, p, d = y["expected"], y["pressed"], y["dilution"]
    cur = c["currency"]
    rows = [["Field", "Expected", "Actual"],
            ["Reference volume [L] (water + koji × 1.2 + kakemai × 1.4)", _r(y["base_l"], 2), None],
            ["Yield [%]", y["yield_pct_plan"], _r(p and p["yield_pct"], 1)],
            ["Genshu [L]", _r(e["volume_l"], 2), _r(p and p["volume_l"], 2)],
            ["Genshu ABV [%]", _r(e["abv"], 1), _r(p and p["abv"], 1)],
            [f"{end_name} date", None, _dt(p and p["ts"])],
            [f"Sake kasu [{UN.label('g', big)}]", None, UN.scale(p and p["kasu_g"], big)],
            ["Litres per kg rice", None, _r(p and p["l_per_kg_rice"], 2)],
            ["Bottling ABV [%]", y["bottling_abv"], d and d["target_abv"]],
            ["Water to the bottling ABV [L]", _r(e["water_l"], 2), _r(d and d["water_l"], 2)],
            ["Water added [L]", None, _r(d and d["added_l"], 2)],
            ["Diluted sake [L]", _r(e["final_l"], 2), _r(d and d["final_l"], 2)],
            ["ABV after dilution [%]", None, _r(d and d["final_abv"], 1)],
            [],
            ["Cost item", "Amount", "Unit", f"Price [{cur}]", "per", f"Cost [{cur}]", "Share [%]"]]
    for ln in c["lines"]:
        rows.append([ln["name"], _r(ln["amount"], 2), ln["unit"], ln["price"], ln["price_unit"],
                     _r(ln["cost"], 2), _r(ln["share_pct"], 1)])
    rows += [["Total", None, None, None, None, _r(c["total"], 2)],
             [f"Per litre genshu ({c['volume_basis']}) [{cur}/L]", None, None, None, None, _r(c["per_l_genshu"], 2)],
             [f"Per litre diluted ({c['volume_basis']}) [{cur}/L]", None, None, None, None, _r(c["per_l_bottled"], 2)]]
    return rows


def sheets(batch: dict, an: dict | None, lots: list[dict], sched: dict, koji: list[dict],
           prod: dict | None = None, units: str = "auto") -> list:
    """units: the amounts in g/ml or kg/L (sake/units.py)."""
    plan, am, st = batch["plan"], batch["amounts"], batch["settings"]
    big = UN.big(units, am.get("rice_g"))
    g, ml = f"[{UN.label('g', big)}]", f"[{UN.label('ml', big)}]"
    sc = lambda v, d=0: UN.scale(v, big, d)
    info = [["Batch", batch["name"]], ["Status", batch["status"]], ["Start (day 0)", _dt(batch["started"])],
            ["Finished", _dt(batch["finished"])], ["Target SMV", plan["targets"]["smv"]],
            ["Target ABV [%]", plan["targets"]["abv"]],
            [f"{P.end_name(plan)} on moromi day", _r(P.press_mday(plan), 1)],
            ["Forecast from moromi day", plan["process"]["forecast_from_mday"]],
            ["Tracker", st.get("tracker") or ""], ["Brix offset [°Bx]", st["brix_offset"]],
            ["ABV offset [%]", st["abv_offset"]], ["Notes", plan.get("notes") or ""]]
    e = an["forecast"]["end"] if an else {"criterion": plan["process"]["end_criterion"],
                                           "done_below": plan["process"]["done_below"],
                                           "follows": plan["process"]["end_follows_forecast"]}
    info.insert(8, ["End of the fermentation", (f"fermentation done (drop below {e['done_below']:g} °Bé/day)"
                                                if e["criterion"] == "done" else "target Baumé")
                    + (f"; {P.end_name(plan).lower()} follows the forecast" if e["follows"] else "")])
    if an:
        f = an["forecast"]
        if an.get("reference"):
            info.append(["Reference course", an["reference"]["name"]])
        info += [[f"Forecast: {P.end_name(plan).lower()} day", _r((f.get("press") or {}).get("day"), 1)],
                 ["Warnings", "\n".join(an.get("warnings") or [])]]
    out = [("Batch", [["Field", "Value"]] + info)]

    pl = [["Stage", "Day [d]", "Rice [%]", "Koji [%]", "Water [%]", f"Rice {g}", f"Koji {g}", f"Kakemai {g}", f"Water {ml}"]]
    for s in plan["stages"]:
        a = P.stage_amounts(am, s["name"])
        pl.append([s["name"], s["day"], s["rice_pct"], s["koji_pct"], s["water_pct"],
                   sc(a["rice_g"]), sc(a["koji_g"]), sc(a["kakemai_g"]), sc(a["water_ml"])])
    pl += [[], ["Addition", "Amount", "Unit", "Added at", "Days after the stage", "Counts as grain"]]
    at = S.added_at(plan)
    for a in am.get("additions", []):
        grain = any(x["grain"] and x["name"] == a["name"] for x in plan["additions"])
        w = at.get(S.addition_id(plan, a)) or {}
        pl.append([a["name"], _r(a.get("amount"), 2), a.get("unit"), w.get("stage") or a.get("stage"),
                   w.get("offset") or 0, "yes" if grain else ""])
    w = plan.get("water")
    if w:
        total_l = (am.get("water_ml") or 0) / 1000
        pl += [[], ["Brewing water", "Share [%]", "Amount [L]", "Price [per L]"]]
        for x in w["sources"]:
            pl.append([x["name"], _r(100 * x["share"], 1), _r(x["share"] * total_l, 2), x["price_l"]])
        pl.append(["Target profile", w["profile"]["name"]])
    out.append(("Plan", pl))
    out.append(("Schedule", schedule_rows(sched)))

    lr = [["Lot", "Kind", "Date", f"Dry {g}", "Soak [h]", "Steam [min]"]
          + [f"{STAGE_LBL[s]} {x}" for s in RICE.STAGES for x in (g, "gain [%]", "vs. target")] + [f"Added to the moromi {g}", "Note"]]
    for x in lots:
        row = [x["name"], x["kind"], _dt(x["ts"]), sc(x["input_g"], 1), x.get("soak_h"), x.get("steam_min")]
        for s in RICE.STAGES:
            w, rep = x["weights"].get(s), x["report"].get(s) or {}
            row += [sc(w["net_g"], 1) if w else None, rep.get("gain_pct"), rep.get("diff_pct")]
        lr.append(row + [sc(x.get("used_g")), x.get("note") or ""])
    out.append(("Rice lots", lr))

    if an:
        ad = [["Time", "Day [d]", "Stage", f"Water {ml}", f"Kakemai {g}", f"Koji {g}", f"Kakemai dry {g}", f"Koji dry {g}", "Extras", "Note"]]
        for a in an.get("additions", []):
            ad.append([_dt(a["ts"]), _r(a["day"], 2), a["stage"], sc(a["water_ml"], 1), sc(a["kakemai_g"], 1), sc(a["koji_g"], 1),
                       sc(a["kakemai_dry_g"]), sc(a["koji_dry_g"]),
                       ", ".join(f"{e['name']} {e['amount']:g} {e.get('unit') or ''}".strip()
                                 for e in a["extras"] if e.get("amount") is not None), a["note"]])
        out.append(("Additions", ad))
        out.append(("Measurements", measurement_rows(an)))
        notes = [["Time", "Note"]] + [[_dt(n["ts"]), n["note"]] for n in an.get("notes", [])]
        if len(notes) > 1:
            out.append(("Notes", notes))

    kr = [["Lot", "Start", "End", "Hours", "Core max [°C]", "… after [h]", "Core mean [°C]", "Chamber mean [°C]",
           "Humidity mean [%]", "Heater on [%]"]]
    for k in koji:
        r = k.get("run")
        if r:
            s = r["stats"]
            kr.append([k["name"], _dt(r["t0"]), _dt(r["t1"]), s["hours"], s["core_max"], s["core_max_h"],
                       s["core_mean"], s["chamber_mean"], s["rh_mean"], s["heater_pct"]])
    if len(kr) > 1:
        out.append(("Koji runs", kr))
    if an and (an["finishing"]["steps"] or an["finishing"]["analyses"]):
        out.append(("After pressing", finishing_rows(an["finishing"], P.end_name(plan))))
    if an and an["tastings"]["rows"]:
        out.append(("Tastings", tasting_rows(an["tastings"])))
    if prod:
        out.append(("Yield & costs", yield_rows(prod, P.end_name(plan), big)))
    return out


def tasting_rows(t: dict) -> list[list]:
    """Sheet "Tastings": one row per tasting in the steps of the tasting,
    scores 0–5, terms by name, faults apart (sake/tasting.py)."""
    v = t["vocab"]
    name = {x["key"]: x["label"] for g in v["groups"] for x in g["terms"]} | {x["key"]: x["label"] for x in v["texture"]}
    opt = lambda key, k: next((o["label"] for o in v[key] if o["key"] == k), "")
    ssi = {x["key"]: x["label"] for x in v["ssi"]}
    terms = lambda keys: "; ".join(name.get(k, k) for k in keys or [])
    rows = [["Time", "Taster", "Sample", "Serving [°C]", "Open [d]", "Appearance", "Nose"]
            + [s["label"] for s in v["scales"]]
            + ["Aromas", "Palate flavours", "Texture", "Faults", "Mousse", "Finish", "Quality", "Overall [0–10]",
               "SSI type", "Food", "Note"]]
    for r in t["rows"]:
        d, sc = r["data"], r["data"].get("scores") or {}
        rows.append([_dt(r["ts"]), d.get("taster") or "", d.get("sample") or "", d.get("serve_c"), d.get("open_days"),
                     TS.appearance_text(d), opt("condition", d.get("condition"))]
                    + [sc.get(s["key"]) for s in v["scales"]]
                    + [terms(d.get("aromas")), terms(d.get("flavours")) if d.get("flavours") else "as on the nose",
                       terms(d.get("texture")), terms(d.get("faults")), opt("mousse", d.get("mousse")),
                       opt("finish_style", d.get("finish_style")).split(":")[0], opt("quality", d.get("quality")),
                       d.get("rating"), ssi.get(r["ssi"], ""), d.get("food") or "", r["note"]])
    if len(t["rows"]) > 1:
        rows.append(["Mean", None, None, None, None, None, None] + [t["mean"].get(s["key"]) for s in v["scales"]]
                    + [None, None, None, None, None, None, None, t["rating"], ssi.get(t["ssi"], "")])
    return rows


def finishing_rows(f: dict, end_name: str = "Pressing") -> list[list]:
    """Sheet "After pressing": the steps with the volume along the way, then
    the analyses of the sake (sake/finishing.py)."""
    rows = [["Time", "Step", "In the tank [L]", "Change [L]", "Temp [°C]", "Held [min]", "Method / vessel",
             "Bottles", "Lot", "Note"]]
    for x in f["steps"]:
        d = x["data"]
        label = end_name if x["kind"] == "press" else "Dilution" if x["kind"] == "dilution" else x["label"]
        bottles = ", ".join(f"{b['count']} × {b['size_ml']:g} ml" for b in d.get("bottles") or [])
        rows.append([_dt(x["ts"]), label, _r(x["tank_l"], 2), _r(x["change_l"], 2), d.get("temp_c"),
                     d.get("hold_min"), " · ".join(v for v in (d.get("method"), d.get("vessel")) if v),
                     bottles, d.get("lot") or "", x["note"]])
    rows += [["Bottled [L]", None, _r(f["bottled_l"], 2)], [],
             ["Analysis", "Sample", "ABV [%]", "ABV from", "ABV other way [%]", "SMV", "SMV from", "Density by",
              "Baumé [°Bé]", "SG", "Brix [°Bx]", "Acidity [san-do]", "Amino [amino-san-do]", "pH", "Glucose [%]",
              "Temp [°C]", "Note"]]
    for r in f["analyses"]:
        rows.append([_dt(r["ts"]), r["sample"] or "", r["abv"],
                     A.way_label("abv", r["abv_by"], r.get("abv_name") or "") if r["abv_by"] else "", _r(r.get("abv_alt"), 2),
                     r["smv"], r["smv_source"] or "",
                     A.way_label("density", r["density_by"]) if r["density_by"] else "",
                     r["baume"], _r(r["sg"], 4), r["brix"], r["acidity"], r["amino"], r["ph"], r["glucose"],
                     r["temp_c"], r["note"]])
    return rows


def workbook(batch, an, lots, sched, koji, prod=None, units: str = "auto") -> bytes:
    return xlsx.write(sheets(batch, an, lots, sched, koji, prod, units))


def measurements_csv(an: dict | None) -> str:
    """German-Excel friendly, like the fermenter log: ';' and decimal comma."""
    def de(v):
        if v is None or v is False:
            return ""
        if v is True:
            return "yes"
        if isinstance(v, dt.datetime):
            return v.strftime("%Y-%m-%d %H:%M")
        if isinstance(v, float):
            return repr(v).replace(".", ",")
        return str(v)
    buf = io.StringIO()
    buf.write("sep=;\r\n")
    w = csv.writer(buf, delimiter=";")
    for r in measurement_rows(an):
        w.writerow([de(v) for v in r])
    return buf.getvalue()


def _ics_esc(s: str) -> str:
    return str(s).replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _fold(line: str) -> str:
    """RFC 5545: lines longer than 75 octets continue with a leading space."""
    b = line.encode()
    if len(b) <= 75:
        return line
    parts, cur = [], b""
    for ch in line:
        e = ch.encode()
        if len(cur) + len(e) > (75 if not parts else 74):
            parts.append(cur.decode())
            cur = b""
        cur += e
    parts.append(cur.decode())
    return "\r\n ".join(parts)


def _title(name: str) -> str:
    """A short calendar title: up to the first ":" (a named step), else the
    first clause, else the words that fit in 60 characters."""
    if ":" in name[:40]:
        return name.split(":")[0]
    for sep in (";", ". "):
        if sep in name[:70]:
            return name.split(sep)[0].rstrip(".")
    if len(name) <= 70:
        return name.rstrip(".")
    return name[:60].rsplit(" ", 1)[0].rstrip(",;") + " …"


def ics(batch: dict, sched: dict, now: float, uid_host: str = "fermentimcfermentiface") -> str:
    """The open tasks of a started batch from today on as calendar events: at
    the task's time, or all-day when it has no time of day (midnight)."""
    return ics_calendar("Sake " + batch["name"], [(batch, sched)], now, uid_host)


def ics_calendar(name: str, batches: list[tuple[dict, dict]], now: float,
                 uid_host: str = "fermentimcfermentiface") -> str:
    """One calendar with the open tasks of several batches [(batch, schedule)]."""
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//FermentiMcFermentiFace//schedule//EN",
             "CALSCALE:GREGORIAN", f"X-WR-CALNAME:{_ics_esc(name)}"]
    for batch, sched in batches:
        lines += _ics_events(batch, sched, now, uid_host)
    lines.append("END:VCALENDAR")
    return "\r\n".join(_fold(x) for x in lines) + "\r\n"


def _ics_events(batch: dict, sched: dict, now: float, uid_host: str) -> list[str]:
    utc = lambda ts: dt.datetime.fromtimestamp(ts, dt.timezone.utc)
    stamp = utc(now).strftime("%Y%m%dT%H%M%SZ")
    lines = []
    today = dt.datetime.fromtimestamp(now).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    for t in sched["tasks"]:
        if t["ts"] is None or t["done_ts"] or t["ts"] < today:      # open tasks from today on
            continue
        loc = dt.datetime.fromtimestamp(t["ts"])
        desc = "\n".join(x for x in (t["temp"] and "Temperature: " + t["temp"], t["amounts_text"], t["note"]) if x)
        title = _title(t["name"])
        lines += ["BEGIN:VEVENT", f"UID:batch{batch['id']}-{t['id']}@{uid_host}", f"DTSTAMP:{stamp}"]
        if loc.hour == 0 and loc.minute == 0:
            lines += [f"DTSTART;VALUE=DATE:{loc:%Y%m%d}",
                      f"DTEND;VALUE=DATE:{loc + dt.timedelta(days=1):%Y%m%d}"]
        else:
            u = utc(t["ts"])
            lines += [f"DTSTART:{u:%Y%m%dT%H%M%SZ}", f"DTEND:{u + dt.timedelta(minutes=30):%Y%m%dT%H%M%SZ}"]
        lines += [f"SUMMARY:{_ics_esc(batch['name'] + ': ' + title)}",
                  f"DESCRIPTION:{_ics_esc(t['name'] + (chr(10) + desc if desc else ''))}", "END:VEVENT"]
    return lines
