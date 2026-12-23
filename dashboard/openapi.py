"""Description of the HTTP API: /api/openapi.json (OpenAPI 3.1) and /api/docs.

Generated from the routes of the running app, so every endpoint is listed;
the one-line summaries come from SUMMARY below (method-specific where an
endpoint does several things), else from the view's docstring.
"""

import html
import os
import re

from flask import Blueprint, current_app, jsonify

import auth

bp = Blueprint("openapi", __name__)

HERE = os.path.dirname(os.path.abspath(__file__))
STYLE = os.path.join(HERE, "static", "style.css")
TITLE = "FermentiMcFermentiFace API"
VERSION = "1"

S = SUMMARY = {
    # fermenter
    "poll": "ESP32: telemetry in, setpoints and time out (device, no token)",
    "status": "Fermenter now: last telemetry, running profile, active setpoints",
    "log": "Fermenter log rows since ?since=<unix time>",
    "api_manual": {"GET": "Manual setpoints (used when no profile runs)", "POST": "Set the manual setpoints"},
    "api_manual_reset": "Manual setpoints back to the factory defaults",
    "profiles_list": "Names in the profile library",
    "profiles_item": {"GET": "A profile from the library", "POST": "Save a profile to the library",
                      "DELETE": "Delete a profile from the library"},
    "api_profile": {"GET": "The current profile (points, run state)", "POST": "Set the current profile's points"},
    "profile_action": "Start or stop the profile run (start | stop)",
    "events": "Fermenter events (profile start/stop, logging on/off)",
    "logging_ctl": "Logging on or off (start | stop)",
    "log_reset": "Delete the fermenter log",
    "export_csv": "Fermenter log as CSV",
    "version_info": "Version running here: {version, label, commit, release: a published release or a copy in between}",
    "power_info": "Whether the power buttons work on this host",
    "power": "Shut down or reboot the host (shutdown | reboot; needs a sudo rule)",
    # tracker
    "track": "Tracker node: a temperature reading (device, no token)",
    "track_ping": "Tracker node: heartbeat (device, no token)",
    "track_config": {"GET": "Settings of a tracker (?device=)", "POST": "Change a tracker's settings"},
    "track_measure": "Ask a tracker to measure at its next contact",
    "track_reset": "Delete a tracker's readings",
    "track_latest": "Latest reading of every tracker",
    "track_devices": "Known tracker ids",
    "track_log": "Readings of a tracker (?device=, ?since=)",
    "track_export_csv": "Readings of a tracker as CSV (?device=)",
    # brewing
    "brewing.status": "Schema version of brewing.db, read-only state",
    "brewing.audit": "Raw change log, newest first (?table=&id=, ?batch=, ?limit=); readable: /api/changes",
    "brewing.instruments": {"GET": "Instruments: calibration defaults, pycnometer flasks, tares, titration setup, ways of measuring (defaults and labels)",
                            "PUT": "Change the instruments"},
    "brewing.calc": "Plan -> amounts in g / ml (computes only)",
    "brewing.rice_preview": "Draft rice lot -> net weights and gains (computes only)",
    "brewing.template_examples": "Starting points for a new template or batch (empty, examples)",
    "brewing.templates": {"GET": "Recipe templates", "POST": "Create a template {name, plan} or {name?, example}"},
    "brewing.template_item": {"GET": "A template with its amounts", "PUT": "Change a template",
                              "DELETE": "Delete a template"},
    "brewing.references": {"GET": "Reference courses", "POST": "Create a reference {name, points} or {name, batch_id}"},
    "brewing.reference_item": {"GET": "A reference course", "PUT": "Change a reference course",
                               "DELETE": "Delete a reference course"},
    "brewing.batches": {"GET": "All batches", "POST": "Create a batch {template_id, name} or {example, name}"},
    "brewing.batch_item": {"GET": "A batch: plan, amounts, settings", "PUT": "Change name, settings, plan (planned)",
                           "DELETE": "Delete a batch"},
    "brewing.batch_action": "start {ts} | finish | reopen | template {name}",
    "brewing.events": {"GET": "Events of a batch (measurements, notes, additions, rice lots, tasks, pressing, dilution, steps after pressing, sake analyses, tastings, consumables)",
                       "POST": "Log an event {kind, ts, data, note}; amounts from inventory lots as lot rows "
                               "[{inv_lot | lot_ref, qty}]: rice data.lots / kin_lots, addition extras[].lots, "
                               "kind consume data.rows (qty in the item's unit)"},
    "brewing.event_item": {"PUT": "Change an event", "DELETE": "Delete an event"},
    "brewing.analysis": "Evaluated measurements, forecast, reference, temperatures, plan vs. actual, warnings",
    "brewing.batch_yield": "Expected / pressed yield, dilution, costs",
    "brewing.preview": "Draft measurement -> computed values (computes only)",
    "brewing.batch_lots": "Rice lots with net weights and gains",
    "brewing.batch_rice": "Rice guide values and gain targets",
    "brewing.batch_reference": "The reference course of a batch {reference}",
    "brewing.batch_koji": "Koji lots with their fermenter run",
    "brewing.links": "Which batch a tracker or a fermenter run belongs to",
    "brewing.batch_schedule": "Tasks with dates on the stages of the plan (additions and steps such as pressing); "
                              "logged or moved stages shift what follows. A task's action (addition, press, dilution, "
                              "step:<step>) is done by its entry (done_by entry; an entry names it with data.task), "
                              "else by a tick once the batch runs. A task with amounts add:<id> adds that addition "
                              "(also days after its stage)",
    "brewing.batch_tasks": "Change the tasks of a batch",
    "brewing.batch_export": "Export: xlsx (workbook), csv (measurements) or json (exchange file to import elsewhere)",
    "brewing.templates_export": "All templates (?ids=1,2: these) as an exchange file",
    "brewing.template_export": "A template as an exchange file",
    "brewing.import_file": "Import an exchange file: new templates / batches (?dry=1: only report)",
    "brewing.import_sheet": {"GET": "The last imports of spreadsheet data that can be taken back",
                             "POST": "Import spreadsheet data {recipes, batches, partners, items, sakes} "
                                     "(?dry=1: only check; the fields: MCP tool import_guide)"},
    "brewing.import_undo": "Take an import of spreadsheet data back",
    "prefs.prefs": {"GET": "Dashboard settings: {devices, brewing, sensory, mode: normal | pro, lots_required, theme}",
                    "PUT": "Change the dashboard settings (parts on / off, mode, lots required in pro mode, colours)"},
    "home.home": "Home page: what needs attention, running batches, tasks of the next days, timers, devices, "
                 "latest tastings, sake cellar (by the parts switched on)",
    "brewing.batch_trace_route": "Trace of a batch (pro mode): inputs with their lots, gaps, product lots and buyers, balance",
    "brewing.batch_trace_xlsx": "Trace report of a batch (Excel)",
    "brewing.lot_trace_route": "Trace of a lot: balance, batches that used it, product lots, buyers (a product lot: its batch's inputs)",
    "brewing.lot_trace_xlsx": "Recall report of a lot (Excel)",
    "brewing.lot_recall": "Recall: block the lot and every product lot made from it",
    "brewing.trace_search": "Search lots (code, item), external lot numbers in batch events and batches: ?q=",
    "brewing.moves_csv": "All inventory movements as CSV for an ERP (?from=YYYY-MM-DD&to=…; ?point=1: decimal point)",
    "brewing.stock_csv": "Stock per lot as CSV for an ERP (?point=1: decimal point)",
    "brewing.batch_stock": "What the batch's plan takes against the inventory stock",
    "brewing.inventory": "Inventory: categories, items with lots and stock, warnings, shopping list, partners",
    "brewing.inv_currency": "Change the currency of all prices: {currency, mode: convert | clear | keep, factor}",
    "brewing.inv_settings": {"GET": "Inventory settings: extra fields, own categories, best-before warning days",
                             "PUT": "Change the inventory settings"},
    "brewing.inv_item_new": "New inventory item",
    "brewing.inv_item": {"GET": "An item with its lots and movements", "PUT": "Change an item", "DELETE": "Delete (hide) an item"},
    "brewing.inv_lot_new": "Receipt: a new lot of the item {code, supplier_id, received, best_before, qty, price | price_total, data}",
    "brewing.inv_lot": {"PUT": "Change a lot (qty = quantity received; blocked)", "DELETE": "Delete a lot no batch has used"},
    "brewing.inv_move_new": "Stock movement of a lot: {kind: out, qty, partner_id} (to a buyer) · {kind: correct, qty} · "
                            "{kind: discard, qty} · {kind: count, counted}",
    "brewing.inv_move": "Delete a delivery, correction or discard",
    "brewing.partners": {"GET": "Partners: manufacturers, suppliers, buyers", "POST": "New partner"},
    "brewing.partner": {"GET": "A partner with what went out to them (deliveries)", "PUT": "Change a partner",
                        "DELETE": "Delete a partner nothing names"},
    "brewing.sensory": "Sensory view: every sake with tastings (own batches and other sakes) with its tasting summary",
    "brewing.sake_new": "New sake not brewed here {name, data: {brewery, region, grade, traits, rice, polish, abv, smv, …}, note}",
    "brewing.sake_item": {"GET": "A sake with its tastings", "PUT": "Change a sake", "DELETE": "Delete (hide) a sake"},
    "brewing.sake_tasting_new": "Log a tasting of the sake {ts, data, note} (format as the batch tastings)",
    "brewing.sake_tasting": {"PUT": "Change a tasting of the sake", "DELETE": "Delete a tasting of the sake"},
    "brewing.sensory_batch": "An own batch for the Sensory view: its tastings and the latest sake analysis",
    "brewing.sensory_compare": "Up to 3 sakes side by side (?ids=s1,b4: s = a sake, b = an own batch): values, figures, tastings",
    "brewing.sake_cellar": "Bottles of a sake bought (sake cellar): date, shop, price per bottle, bottles, drink by",
    "brewing.sake_drink": "Bottles of a sake opened (sake cellar): from the purchase with the earliest drink-by",
    "brewing.sake_drink_undo": "Undo a bottle booked as drunk (read & document: one's own)",
    "brewing.analysis_batches": "Started batches to analyse: template, start, status, moromi days, measurements, origin",
    "brewing.analysis_view": "Several batches side by side (?ids=1,4&axis=mday|day): courses with the spread per day, key figures",
    "brewing.analysis_csv": "Key figures of several batches as CSV (?ids=…; ?point=1: decimal point)",
    "brewing.analysis_reference": "A new reference course from the Baumé and ABV spread of several batches {ids, name}",
    "brewing.analysis_variables": "One value per batch for every quantity of the correlation (?ids=…)",
    "brewing.analysis_variables_csv": "The quantities of the correlation as CSV, a row per batch (?ids=…; ?point=1)",
    "brewing.analysis_correlation": "Two quantities over the batches (?ids=…&x=…&y=…&method=spearman|pearson&control=…): "
                                    "coefficient, 95 % interval, permutation p",
    "brewing.analysis_matrix": "Every pair of up to 15 quantities (?ids=…&vars=a,b,…&method=…): r, n, p, q (Benjamini-Hochberg)",
    "brewing.analysis_days": "Two day values within the batches (?ids=…&x=…&y=…&xmode=value|change&ymode=…&lag=0..3&method=…): "
                             "each batch centred, r with the effective n from the autocorrelation",
    "brewing.lab_pasteur_model": {"GET": "Pasteurisation: the PU model (t_ref, T_ref, z, target PU, lower bound)",
                                  "PUT": "Change the PU model ({reset: true}: the defaults)"},
    "brewing.lab_pasteur_calc": "PU of planned phases or measured readings, the estimate (hold needed at the peak), the table 50–70 °C",
    "brewing.lab_titration_model": {"GET": "Titration: the constants (sample, NaOH, molar masses, limits, amakara)",
                                    "PUT": "Change the constants ({reset: true}: the defaults)"},
    "brewing.lab_titration": "Titration: constants, the chemicals' lots, the NaOH factors, ethanol blanks and titrations",
    "brewing.lab_titration_calc": "Result of a NaOH factor, an ethanol blank or a titration {kind, ts, data} without saving",
    "brewing.lab_records": {"GET": "Lab records (?kind=pasteurisation|naoh_factor|ethanol_blank|titration&batch=…), newest first",
                            "POST": "Save a lab record {kind, ts, name, batch_id?, data, note}"},
    "brewing.lab_record": {"GET": "A lab record with its data", "PUT": "Change a lab record", "DELETE": "Delete a lab record"},
    "brewing.calc_quick": "Quick analysis of a sample without a batch: SG, Baumé, SMV, ABV, extract, san-do",
    "brewing.calc_blend": "Blend sake and water; open volumes are solved for the targets (ABV, SMV, acidity, amino, volume)",
    "brewing.calc_sources": "Pressed or analysed batches for blending: tank volume and the latest sake analysis",
    "brewing.batch_ics": "Open tasks as calendar (iCalendar)",
    "brewing.all_ics": "Open tasks of all running batches as one calendar (iCalendar; ?token= for subscriptions)",
    "brewing.water": "Water: values, waters (the inventory's water items), profiles, salts with their items, settings",
    "brewing.water_profiles": "Create a target profile ({name, from} copies one)",
    "brewing.water_profile_item": {"GET": "A target profile", "PUT": "Change a target profile",
                                   "DELETE": "Delete a target profile"},
    "brewing.water_settings": "Salts selected, last used profile, priority order and strength",
    "brewing.water_calc": "Best and cheapest blend, or a manual blend evaluated (computes only)",
    "brewing.water_apply": "Write a blend into a template or planned batch",
    # backup
    "backup.get_status": "Backup state, USB stick, reminder, restore result",
    "backup.download": "The backup as a ZIP",
    "backup.usb_now": "Back up to the USB stick now",
    "backup.put_settings": "Backup settings {remind, remind_hours, usb_hour, usb_keep}",
    "backup.post_restore": {"POST": "Upload a backup (multipart file); applied at the next start",
                            "DELETE": "Drop a waiting restore"},
    # access
    "auth.status": "Accounts set up, protection on, logged in, this account",
    "auth.whoami": "How this request is authorised (account, role, token name and scope)",
    "auth.setup": "Set up accounts: the first account, an admin {login, name, password} (browser only)",
    "auth.login": "Browser login {login, password} (before accounts: {password})",
    "auth.logout": "Browser logout",
    "auth.password": "Change one's own password {current, new} (browser only)",
    "auth.settings": "Before accounts: the old protection on / off {protect} (browser only)",
    "auth.tokens": {"GET": "API tokens: one's own, an admin all (browser only)",
                    "POST": "Create a token {name, scope: a role up to one's own} (browser only)"},
    "auth.token_item": "Delete a token: one's own, an admin any (browser only)",
    "accounts.users": {"GET": "User accounts (admin, browser only)",
                       "POST": "Create an account {login, name, role: read | document | write | admin, password} "
                               "(admin, browser only)"},
    "accounts.user_item": "Change an account {name, role, active, password} (admin, browser only)",
    "activity.activity": "Activity log: every action with who, when, what (admin); ?who=&since=&until=&q=&before=&limit=",
    "changelog.changes_list": "Change log: every record added, changed or deleted, with who and the changed fields (admin); "
                              "?who=&since=&until=&area=&table=&id=&batch=&q=&before=&limit=",
    "changelog.changes_file": "The change log as Excel or CSV, one row per changed field (admin; filters of /api/changes)",
    "changelog.activity_file": "The activity log as Excel or CSV (admin; filters of /api/activity)",
    "brewing.batch_history": "History of a batch: the changes of the batch, its entries, lab records and product lots; ?before=&limit=",
    "openapi.spec": "This description (OpenAPI 3.1)",
    "openapi.docs": "This description as a page",
    "mcp.endpoint": "MCP (Streamable HTTP) for Claude Code and the Claude Desktop extension; "
                    "write tools with a read + write token only",
    "mcp.extension": "The Claude Desktop extension (.mcpb) with this dashboard's address filled in",
    # integrations
    "integrations.settings": {"GET": "MQTT / InfluxDB settings (secrets masked) and send state",
                              "PUT": "Change the MQTT / InfluxDB settings"},
    "integrations.send_now": "Send to MQTT or InfluxDB now (mqtt | influx)",
    "integrations.history": "Send the stored history to InfluxDB once (runs in the background)",
    "integrations.prometheus": "Current values in the Prometheus text format",
    "integrations.grafana_json": "Grafana dashboard (Infinity plugin) for this dashboard",
    # Home Assistant as a data source
    "ha_source.settings": {"GET": "Home Assistant as a data source: settings (token masked) and read state",
                           "PUT": "Change the Home Assistant source: URL, token, trackers and koji entities"},
    "ha_source.test": "Reach Home Assistant and read the mapped entities ({url?, token?})",
    "ha_source.entities": "Temperature and humidity sensors of Home Assistant",
    "ha_source.fetch_history": "Fetch a time span from Home Assistant's recorder into the log ({target, since, until})",
    "ha_source.koji": "Record the koji values from Home Assistant or stop ({record})",
    # notifications
    "notify.settings": {"GET": "Notification settings (secrets masked), channel state, last messages",
                        "PUT": "Change the notification settings (ntfy, Home Assistant, events, daily overview hour)"},
    "notify.test": "Send a test message ({channel: ntfy | ha})",
    # timers
    "timers.timers": {"GET": "Running timers (elapsed / remaining s) and the server time",
                      "POST": "Start a timer: countdown or stopwatch, optionally for a rice lot (soak_h | steam_min)"},
    "timers.timer_item": {"PUT": "Change a timer: label, duration, reminder", "DELETE": "Cancel a timer (nothing recorded)"},
    "timers.stop": "Stop a timer; {record: true} writes its time into the rice lot",
}
TAGS = [("Home", "home"), ("Fermenter", ""), ("Tracker", "track"), ("Batches", "batches"), ("Recipes", ""), ("Water", "water"), ("Inventory", "inventory"),
        ("System", "prefs"),
        ("Backup", "backup"), ("Access", "auth"), ("Integrations", "integrations"), ("API", "")]


def _tag(path: str) -> str:
    p = path[len("/api/"):] if path.startswith("/api/") else path
    first = p.split("/")[0]
    if first.startswith("track"):
        return "Tracker"
    if first in ("batches", "schedule.ics", "timers"):
        return "Batches"
    if first in ("integrations", "notify", "ha") or path == "/metrics":
        return "Integrations"
    if first in ("templates", "references", "sake", "brewing", "import", "calc"):
        return "Recipes"
    if first == "water":
        return "Water"
    if first in ("inventory", "partners", "trace"):
        return "Inventory"
    if first == "home":
        return "Home"
    if first in ("prefs", "power"):
        return "System"
    if first == "backup":
        return "Backup"
    if first.split(".")[0] in ("auth", "users", "activity", "changes"):
        return "Access"
    if first in ("openapi.json", "docs", "mcp") or path == "/mcp":
        return "API"
    return "Fermenter"


def _summary(endpoint, method, view):
    s = SUMMARY.get(endpoint)
    if isinstance(s, dict):
        s = s.get(method)
    if s:
        return s
    doc = (view.__doc__ or "").strip().splitlines()
    return doc[0] if doc else endpoint.split(".")[-1].replace("_", " ")


def _security(method, path, endpoint):
    if (method, path) in auth.DEVICE or path in auth.PUBLIC:
        return []                                   # no token needed
    return [{"token": []}]


def operations():
    """[(tag, method, openapi path, summary, endpoint, needs token, read token ok)]"""
    out = []
    for r in current_app.url_map.iter_rules():
        if not (r.rule.startswith("/api/") or r.rule in ("/mcp", "/metrics")):
            continue
        view = current_app.view_functions[r.endpoint]
        path = re.sub(r"<(?:[^:<>]+:)?([^<>]+)>", r"{\1}", r.rule)
        for m in sorted(r.methods - {"HEAD", "OPTIONS"}):
            read_ok = m == "GET" or r.endpoint in auth.COMPUTE
            if r.rule.startswith("/api/auth/") and r.rule not in auth.TOKEN_OK:
                read_ok = None                      # browser only
            out.append((_tag(r.rule), m, path, _summary(r.endpoint, m, view), r.endpoint, r.rule,
                        bool(_security(m, r.rule, r.endpoint)), read_ok))
    order = {t: i for i, (t, _) in enumerate(TAGS)}
    out.sort(key=lambda o: (order.get(o[0], 99), o[2], o[1]))
    return out


@bp.route("/api/openapi.json")
def spec():
    paths = {}
    for tag, m, path, summ, ep, rule, needs, read_ok in operations():
        op = {"summary": summ, "operationId": f"{ep.replace('.', '_')}_{m.lower()}", "tags": [tag],
              "responses": {"200": {"description": "JSON (exports: the file)"},
                            "4XX": {"description": "{error: message}"}}}
        params = [{"name": n, "in": "path", "required": True,
                   "schema": {"type": "integer" if f"<int:{n}>" in rule else "string"}}
                  for n in re.findall(r"{([^}]+)}", path)]
        if params:
            op["parameters"] = params
        if not needs:
            op["security"] = []
        if read_ok is not None:
            op["x-token-scope"] = "read" if read_ok else "write"
        else:
            op["x-token-scope"] = "none (browser only)"
        if m in ("POST", "PUT") and ep != "backup.post_restore":
            op["requestBody"] = {"content": {"application/json": {"schema": {"type": "object"}}}}
        paths.setdefault(path, {})[m.lower()] = op
    return jsonify({
        "openapi": "3.1.0",
        "info": {"title": TITLE, "version": VERSION, "description":
                 "Token: Authorization: Bearer <token> (System page -> Accounts & access). Needed once the "
                 "dashboard is protected; a token that is sent is always checked. x-token-scope: the "
                 "scope a token needs. GET requests also take ?token=. "
                 "Several people at once: a record carries when it was last changed (updated; a batch: rev). Sent back "
                 "as the header If-Match, a change is refused with 409 {conflict: true, by, at} if somebody else has "
                 "changed the record since; without the header the last change counts."},
        "servers": [{"url": "/"}],
        "components": {"securitySchemes": {"token": {"type": "http", "scheme": "bearer"}}},
        "security": [{"token": []}],
        "tags": [{"name": t} for t, _ in TAGS],
        "paths": paths})


@bp.route("/api/docs")
def docs():
    rows, last = [], None
    for tag, m, path, summ, ep, rule, needs, read_ok in operations():
        if tag != last:
            rows.append(f'<tr class="sec"><td colspan="4">{tag}</td></tr>')
            last = tag
        scope = "–" if not needs else ("browser only" if read_ok is None else "read" if read_ok else "write")
        rows.append(f"<tr><td><b>{m}</b></td><td><code>{html.escape(path)}</code></td>"
                    f"<td>{html.escape(summ)}</td><td>{scope}</td></tr>")
    v = int(os.path.getmtime(STYLE))
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{TITLE}</title>
<link rel="stylesheet" href="/static/style.css?v={v}"></head><body>
<header><h1><img class="logo" src="/static/logo.svg" alt="">API</h1></header>
<section class="card"><div class="card-head"><h2>{TITLE}</h2></div>
<p class="hint">JSON over HTTP. With a token: <code>Authorization: Bearer fmc_…</code> (tokens: dashboard → System →
Accounts &amp; access). Without protection the API is open in the network; a token that is sent is always checked.
Token column: the scope a token needs (– = none, devices). Machine-readable: <a href="/api/openapi.json">openapi.json</a>.
Example: <code>curl -H "Authorization: Bearer fmc_…" http://&lt;host&gt;:8080/api/batches</code></p>
<div class="tablewrap"><table class="apitable"><thead><tr><th>Method</th><th>Path</th><th>What</th><th>Token</th></tr></thead>
<tbody>{"".join(rows)}</tbody></table></div></section></body></html>"""

