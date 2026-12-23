"use strict";
// Batches and recipe templates.
// Views: #batches (list), #batches/<id>[/rice|stages|moromi|costs], #templates (list), #templates/<id>,
// #references (list), #references/<id>, #instruments. A started batch shows its course, forecast, additions against
// the plan, measurements and rice lots.
// All amounts are computed on the server (/api/sake/calc) by the same tested
// Python code that later evaluates the batch — there is no second formula set
// in the browser.
(() => {
  const $ = id => document.getElementById(id);
  const css = v => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
  const rgbaV = (v, a) => `rgba(${css(v)},${a})`;         // v: an "r,g,b" variable of the theme
  const esc = s => String(s ?? "").replace(/[&<>"']/g,
    c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const fx = (v, d = 0) => (v === null || v === undefined || isNaN(v)) ? "–" : Number(v).toFixed(d);
  const grams = v => (v === null || v === undefined || isNaN(v)) ? "–"
    : Math.abs(v) >= 100 ? Number(v).toFixed(0) : Math.abs(v) >= 10 ? Number(v).toFixed(1) : Number(v).toFixed(2);
  // Amounts that grow with the batch (rice, koji, kakemai, water, rice weights and tares, dilution water, kasu) are
  // stored in g and ml and entered and shown in g/ml or kg/L (System → Settings → Amounts; sake/units.py): "auto" =
  // kg/L for a batch with at least AUTO_KG of rice in its plan. U: the units of the batch (or template) shown.
  const UNITS_PREF = (window.PREFS || {}).units || "auto", AUTO_KG = 10;
  function unitsOf(rice_g) {
    const big = UNITS_PREF === "large" || (UNITS_PREF === "auto" && +rice_g >= AUTO_KG * 1000);
    const ok = v => !(v === null || v === undefined || v === "" || isNaN(v));
    const n = v => !ok(v) ? "–" : big ? Number(v / 1000).toFixed(Math.abs(v) >= 100000 ? 1 : 2) : grams(v);
    return {
      big, g: big ? "kg" : "g", ml: big ? "L" : "ml", f: big ? 1000 : 1,
      n,                                               // a mass or volume in the unit, without it
      m: v => ok(v) ? `${n(v)} ${big ? "kg" : "g"}` : "–",
      v: v => ok(v) ? `${n(v)} ${big ? "L" : "ml"}` : "–",
      inp: v => !ok(v) ? "" : big ? +(v / 1000).toFixed(4) : v,                // g / ml -> the value of an input
      read: s => s === "" || s == null || isNaN(s) ? null : big ? Math.round(+s * 1e6) / 1e3 : +s,   // and back
      step: (small = 1) => big ? String(small / 1000) : String(small),        // an input's step for "small" g / ml
      show: base => big ? { unit: base === "ml" ? "L" : "kg", f: 1000 } : null,   // for lotRows
    };
  }
  let U = unitsOf(null);
  const pad = n => ("0" + n).slice(-2);
  const g3 = v => v == null || v === "" || isNaN(v) ? "" : Number(v).toFixed(3);   // pycnometer weights
  const fmtDate = ts => { if (!ts) return "–"; const d = new Date(ts * 1000);
    return `${pad(d.getDate())}.${pad(d.getMonth() + 1)}.${d.getFullYear()} ${pad(d.getHours())}:${pad(d.getMinutes())}`; };
  const localInput = ts => { const d = new Date(ts * 1000);
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`; };

  // seen: what the record was when its form was opened (its `updated`, a batch: `rev`). If somebody else saved it in
  // between, the server refuses the change (409, conflict) and the user decides. A second click on Save while the
  // first one is on its way gets the answer of the first.
  const sending = new Map();
  function api(method, url, body, seen) {
    if (method === "GET") return send(method, url, body);
    const k = `${method} ${url} ${JSON.stringify(body)}`;
    if (!sending.has(k)) sending.set(k, send(method, url, body, seen).finally(() => sending.delete(k)));
    return sending.get(k);
  }
  async function send(method, url, body, seen) {
    const r = await fetch(url, {
      method, headers: { ...(body !== undefined ? { "Content-Type": "application/json" } : {}),
                         ...(seen != null ? { "If-Match": JSON.stringify(seen) } : {}) },
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
    const j = await r.json().catch(() => ({}));
    if (r.status === 409 && j.conflict) {
      const what = await askBox("Changed in the meantime", `${j.by || "Someone else, or another window,"} saved this on ${fmtDate(j.at)}, `
        + "after you opened it. Saving yours replaces that version; the change log keeps it.",
        [["load", "Show the newer version", "go"], ["mine", "Save mine"], ["", "Back"]]);
      if (what === "mine") return send(method, url, body);
      if (what === "load") { setDirty(false); location.reload(); return new Promise(() => {}); }
      throw Object.assign(new Error("not saved"), { quiet: true });
    }
    if (!r.ok) throw new Error(j.error || r.statusText);
    if (j && j.owners && typeof j.owners === "object") Object.entries(j.owners).forEach(([k, v]) => OWN.set(+k, v));
    return j;
  }
  const fail = e => { if (!e || !e.quiet) alert(e.message || e); };
  // who wrote each batch entry (GET batch, analysis, yield: owners); an entry not known yet is one's own
  const OWN = new Map();
  const byOf = id => OWN.has(+id) ? OWN.get(+id) : (window.ME || {}).login;
  const lockEntry = (box, id, what) => id != null && lockForm(box, byOf(id), what);

  // Exchange files (export.json of templates and batches): a trial run shows
  // what the import would create, then it is imported. Returns the result or null.
  async function importFile(file) {
    let d;
    try { d = JSON.parse(await file.text()); }
    catch (e) { alert(`${file.name} is not a JSON file.`); return null; }
    try {
      const dry = await api("POST", "/api/import?dry=1", d);
      const inUse = x => x.from ? ` (the name "${x.from}" is in use)` : "";
      const ln = [
        ...dry.templates.map(t => `• Template "${t.name}"${inUse(t)}`),
        ...dry.batches.map(b => `• Batch "${b.name}"${inUse(b)}: ${STATUS[b.status]}, ${b.events} entries`
          + (b.tracker_temps ? `, ${b.tracker_temps} tracker temperatures` : "")
          + (b.koji_runs ? `, ${b.koji_runs} koji run${b.koji_runs > 1 ? "s" : ""}` : "")),
        ...dry.references.map(r => `• Reference "${r.name}" ${r.existing ? "(already here, used as it is)" : `(new)${inUse(r)}`}`)];
      const when = dry.exported ? `, exported ${fmtDate(dry.exported)}` : "";
      if (!confirm(`Import ${file.name}${when}:\n\n${ln.join("\n")}`
        + (dry.notes.length ? "\n\n" + dry.notes.join("\n") : "")
        + "\n\nTemplates and batches already here stay as they are.")) return null;
      return await api("POST", "/api/import", d);
    } catch (e) { fail(e); return null; }
  }
  // an "Import …" button: picks a file, imports it, then after(result)
  function importButton(btn, after) {
    const inp = document.createElement("input");
    inp.type = "file"; inp.accept = ".json,application/json"; inp.hidden = true;
    btn.after(inp);
    btn.onclick = () => { inp.value = ""; inp.click(); };
    inp.onchange = async () => { const r = inp.files[0] && await importFile(inp.files[0]); if (r) after(r); };
  }

  // what an addition's target refers to (sake/plan.py ADDITION_BASES)
  const BASES = [["water_total", "per L total water"], ["water_stage", "per L water at stage"],
                 ["rice_total", "per kg total rice"], ["rice_stage", "per kg rice at stage"],
                 ["cells_rice", "cells per kg total rice"], ["fixed", "fixed amount"]];
  const STAGE_BASES = ["water_stage", "rice_stage"];
  const sci = v => { v = +v || 0; return Math.abs(v) >= 1e5 ? v.toExponential().replace("e+", "e") : String(v); };
  const parseNum = s => { const v = Number(String(s).trim().replace(",", ".")); return isFinite(v) ? v : 0; };
  const STATUS = { planned: "planned", running: "running", finished: "finished" };

  // ───────────────────────────────────────── unsaved changes guard
  let dirty = false, lastHash = location.hash;
  function setDirty(on) {
    on = !!on;
    if (on !== dirty) document.dispatchEvent(new CustomEvent("unsaved", { detail: on }));   // desktop.js
    dirty = on;
    document.querySelectorAll(".dirtyhint").forEach(el => el.hidden = !on);
  }
  // Called by app.js before it switches views (hash change).
  window.beforeRoute = () => {
    if (location.hash === lastHash) return true;
    if (dirty && !confirm("Discard unsaved changes?")) {
      history.replaceState(null, "", lastHash);   // stay where we are
      return false;
    }
    setDirty(false);
    lastHash = location.hash;
    return true;
  };
  window.addEventListener("beforeunload", e => { if (dirty) { e.preventDefault(); e.returnValue = ""; } });

  // ───────────────────────────────────────── plan editor
  // Renders a plan into `root`. opts: { readonly, onChange(plan) }.
  // the plan's end step (pressing, filtering, …): the stage of the task that logs the pressing (sake/plan.py end_name)
  const pressTask = p => ((p && p.tasks) || []).find(t => t.action === "press");
  const endName = p => { const t = pressTask(p); return t ? t.anchor : "Pressing"; };
  const isStep = s => !(+s.rice_pct || +s.koji_pct || +s.water_pct);      // a stage without rice and water
  const NO_PRESS = "No task logs the pressing: there is no pressing day for the forecast, and the steps after it "
    + "do not follow the pressing. Choose Pressing under Logs in the schedule.";
  // before saving / starting: a plan without a pressing task is allowed, but asked about
  // additions are added by tasks of the schedule (amounts "add:<id>", sake/schedule.py added_at)
  const addOf = t => t && typeof t.amounts === "string" && t.amounts.startsWith("add:") ? t.amounts.slice(4) : null;
  const firstStage = p => p.stages.length ? p.stages.reduce((a, s) => +s.day < +a.day ? s : a).name : null;
  const addedAt = (p, a) => {
    const t = (p.tasks || []).find(x => addOf(x) === a.id && p.stages.some(s => s.name === x.anchor));
    if (t) return { stage: t.anchor, offset: +t.offset, task: t.id };
    return { stage: STAGE_BASES.includes(a.basis) && p.stages.some(s => s.name === a.stage) ? a.stage : firstStage(p),
             offset: 0, task: null };
  };
  const unscheduled = p => (p.additions || []).filter(a => !addedAt(p, a).task);
  const NOT_SCHEDULED = list => `Not in the schedule: ${list.map(a => a.name || "(no name)").join(", ")} — counted as added `
    + "at its stage or the first one. Take over stages & additions in the schedule gives each a row.";
  // before saving / starting: no pressing task, additions without a task — allowed, but asked about
  const planWarnings = p => !(p.stages || []).length ? []
    : [...(pressTask(p) ? [] : [NO_PRESS]), ...(unscheduled(p).length ? [NOT_SCHEDULED(unscheduled(p))] : [])];
  const planOk = (p, what) => { const w = planWarnings(p); return !w.length || confirm(`${w.join("\n\n")}\n\n${what} anyway?`); };
  // warning limits (sake/plan.py WARN_DEFAULTS): plan process group and batch settings
  const LIMIT_FIELDS = [["stall_below", "Stall below [°Bé/day]", "0.05"], ["stall_only_above_be", "… only while Baumé above [°Bé]", "0.1"],
                        ["fast_above", "Very fast above [°Bé/day]", "0.05"],
                        ["molality_warn", "Caution above [mol/kg]", "0.1"], ["molality_limit", "Yeast's limit [mol/kg]", "0.1"]];
  // end of the fermentation (sake/plan.py COURSE_DEFAULTS)
  const END_CRIT = [["target", "Target Baumé reached"], ["done", "Fermentation done"]];
  const endCritOpts = sel => END_CRIT.map(([v, l]) => `<option value="${v}"${v === sel ? " selected" : ""}>${l}</option>`).join("");
  const courseText = (c, p) => `${c.end_criterion === "done" ? `fermentation done (drop below ${fx(c.done_below, 2)} °Bé/day)` : "target Baumé"}`
    + ` · ${esc(endName(p).toLowerCase())} ${c.end_follows_forecast ? "follows the forecast" : "as planned"}`;
  const DBE_TIP = "0 = off. Hiroshima guide (sake): 0.4–0.6 early, 0.5–0.7 at the peak, 0.2–0.5 at the end.";
  const MOL_TIP = "0 = off. Sake yeast stops at about 5.0 mol/kg (Hakutsuru, JP2021136898A); aim to end at 0.9–1.0 × that.";
  const COURSE_SUB = "Target: Baumé reaches the target SMV. Done: the forecast drop falls below the limit (brews without a target sweetness). "
    + "Follows the forecast: the stage of the end step, its tasks and the stages after it move with it (also calendar, MQTT) until logged or moved by hand.";
  const ADDITIONS_HELP = "Acids, salts, nutrients, yeast … Target: the amount per unit of Per — per L of all water or of a stage's water, "
    + "per kg of all rice or of a stage's rice, cells per kg of all rice (yeast: the pitch rate, with the yeast's cells per g or ml) "
    + "or a fixed amount. Stage: for … at stage the stage whose water or rice counts; otherwise it shows where the schedule adds the "
    + "addition — each addition gets a row there (Schedule → Amounts, or Take over stages & additions), also some days after its "
    + "stage (e.g. the yeast at Moto + 2). From the inventory: choosing a yeast copies its pitch rate (empty: the Kyokai standard "
    + "3e9 cells per kg rice), its cells per g or ml (the lot's first) and the unit. Grain: the addition counts as grain added dry "
    + "(e.g. nuruk in makgeolli) — in the dissolution and the yield like rice, without water bound in it; only with unit g or kg. "
    + "Logged additions count by the same name.";
  const PROCESS_HELP = "How a batch of this plan runs. The end step (pressing, filtering, …) is the stage whose task logs the pressing "
    + "(Schedule → Logs); its name is used in the forecast and the yield card. Forecast from moromi day: the forecast uses the measurements from this day on "
    + "(moromi day 1 = the stage marked \"Day 1\"). End of the fermentation: " + COURSE_SUB + " "
    + "End of the fermentation and warning limits are what a new batch of this plan starts with; "
    + "a batch can change them under Measurements → Settings. 0 switches a warning off.";

  // Inputs carry data-path ("size.vessel_l", "stages.2.rice_pct"); computed
  // cells carry data-out and are refreshed from the calc response.
  function planEditor(root, plan, amounts, opts) {
    let p = structuredClone(plan), a = amounts, timer = null, te = null;
    const ro = !!opts.readonly, dis = ro ? " disabled" : "";
    const PU = unitsOf(amounts ? amounts.rice_g : null);    // fixed while the editor is open (no switch while typing)
    const tab = t => opts.tabs ? ` data-tab="${t}"` : "";        // batch page: which tab shows the card
    const uid = Math.random().toString(36).slice(2, 8);

    const inp = (path, val, attrs = "") =>
      `<input data-path="${path}" value="${esc(val ?? "")}"${attrs}${dis}>`;
    const numIn = (path, val, step = "any", w = "") =>
      inp(path, val, ` type="number" step="${step}"${w ? ` style="width:${w}"` : ""}`);
    const stageOpts = sel => p.stages.map(s =>
      `<option${s.name === sel ? " selected" : ""}>${esc(s.name)}</option>`).join("");
    // inventory items (uid) the plan takes: rank > 0 = offered, higher first
    const itemsOf = want => (INV ? INV.items : []).map(it => ({ it, r: want(it) })).filter(x => x.r)
      .sort((a, b) => (b.r - a.r) || a.it.name.localeCompare(b.it.name)).map(x => x.it);
    const itemSel = (path, want, sel) => {
      const its = itemsOf(want), known = its.some(it => it.uid === sel);
      return `<select data-path="${path}"${dis}><option value="">—</option>${sel && !known
        ? `<option value="${esc(sel)}" selected>(not in this inventory)</option>` : ""}${its.map(it =>
        `<option value="${esc(it.uid)}"${it.uid === sel ? " selected" : ""}>${esc(it.name)}</option>`).join("")}</select>`;
    };
    const RICE = it => it.category === "rice" ? 1 : 0;
    const KIN = it => it.category === "micro" ? (it.data && it.data.kind === "koji_kin" ? 2 : 1) : 0;
    const hasItems = (want, ...sel) => itemsOf(want).length > 0 || sel.some(Boolean);
    // where the schedule adds an addition ("Moto + 2 d"), or that it does not
    const addAtOpt = x => {
      const w = addedAt(p, x);
      const off = w.offset ? ` ${w.offset > 0 ? "+" : "−"} ${fx(Math.abs(w.offset), w.offset % 1 ? 1 : 0)} d` : "";
      return `<option>${w.task ? esc(w.stage + off) : `⚠ ${esc(w.stage || "–")} (not in the schedule)`}</option>`;
    };
    const refreshAddAt = () => root.querySelectorAll("[data-addat]").forEach(sel => { sel.innerHTML = addAtOpt(p.additions[+sel.dataset.addat]); });
    const newAddId = () => { let n = 1; while (p.additions.some(a => a.id === "a" + n)) n++; return "a" + n; };
    let invAsked = false;

    function render() {
      if (!INV && !invAsked) { invAsked = true; loadInv().then(() => { if (document.body.contains(root)) render(); }); }
      const sizeVessel = p.size.mode !== "rice";
      const L = p.links, addInv = hasItems(ADD_CATS, ...p.additions.map(x => x.item));
      root.innerHTML = `
        <div class="problems" data-out="problems" hidden></div>
        <section class="card"${tab("stages")}>
          <div class="card-head"><h2>Size &amp; ratios</h2></div>
          <div class="mgroup sizebox">
            <div class="seg" role="radiogroup" aria-label="Batch size">${[["vessel", "From the vessel", sizeVessel], ["rice", "Fixed rice amount", !sizeVessel]].map(([k, l, on]) =>
              `<label><input type="radio" name="sm-${uid}" value="${k}" data-path="size.mode"${on ? " checked" : ""}${dis}><span>${l}</span></label>`).join("")}</div>
            <div class="fgrid">
              <label data-when="vessel"${sizeVessel ? "" : " hidden"}>Vessel volume [L]${numIn("size.vessel_l", p.size.vessel_l, "0.1")}</label>
              <label data-when="vessel"${sizeVessel ? "" : " hidden"}>Dry rice [% of the vessel volume]${numIn("size.rice_pct_of_vessel", +(+p.size.rice_pct_of_vessel || 0).toFixed(2), "0.1")}</label>
              <label data-when="rice"${sizeVessel ? " hidden" : ""}>Dry rice [${PU.g}]${inp("size.rice_g", PU.inp(p.size.rice_g), ` type="number" step="${PU.step(10)}"${PU.big ? ' data-f="1000"' : ""}`)}</label>
              <label>Koji rice [% of the rice]${numIn("koji_pct", p.koji_pct, "0.5")}</label>
              <label>Water, kumimizu [% of the rice]${numIn("water_pct", p.water_pct, "1")}</label>
            </div>
          </div>
          <div class="stats totals" data-out="totals"></div>
        </section>

        <section class="card"${tab("stages")}>
          <div class="card-head"><div class="htitle"><h2>Stages</h2>
            <span class="help" data-tip="The fixed points of the process: additions of rice, koji and water (Moto … Tomezoe, Yodan) and steps without them (Joso, Hiire, Bottling, any name). Shares of the total rice, koji rice and water per stage; each column has to add up to 100 %; a step leaves them at 0. Day = planned day after the start (day 0). The marked stage starts moromi day 1 (usually Tomezoe). In the schedule, Take over stages &amp; additions gives each stage and each addition a row, where Logs says what it logs (an addition, the pressing, a step); the stage whose task logs the pressing is the end step.">?</span></div></div>
          <div class="tablewrap"><table class="ptable cards stages">
            <thead><tr><th>Stage</th><th>Day [d]</th><th>Rice [%]</th><th>Koji [%]</th><th>Water [%]</th>
              <th>Rice [${PU.g}]</th><th>Koji [${PU.g}]</th><th>Kakemai [${PU.g}]</th><th>Water [${PU.ml}]</th>
              <th title="Koji rice in % of the stage's rice">Koji-buai [%]</th><th title="Water in % of the stage's rice">Kumimizu [%]</th>
              <th title="Moromi day 1">Day 1</th>${ro ? "" : '<th class="xcol"></th>'}</tr></thead>
            <tbody>${p.stages.map((s, i) => `<tr${isStep(s) ? ' class="steprow"' : ""}>
              <td>${inp(`stages.${i}.name`, s.name, ' class="nm"')}</td>
              <td data-l="Day">${numIn(`stages.${i}.day`, s.day, "1")}</td>
              <td data-l="Rice [%]">${numIn(`stages.${i}.rice_pct`, s.rice_pct, "0.5")}</td>
              <td data-l="Koji [%]">${numIn(`stages.${i}.koji_pct`, s.koji_pct, "0.5")}</td>
              <td data-l="Water [%]">${numIn(`stages.${i}.water_pct`, s.water_pct, "0.5")}</td>
              <td class="out" data-l="Rice [${PU.g}]" data-out="st.${i}.rice_g"></td><td class="out" data-l="Koji [${PU.g}]" data-out="st.${i}.koji_g"></td>
              <td class="out" data-l="Kakemai [${PU.g}]" data-out="st.${i}.kakemai_g"></td><td class="out" data-l="Water [${PU.ml}]" data-out="st.${i}.water_ml"></td>
              <td class="out" data-l="Koji-buai" data-out="st.${i}.koji_buai"></td><td class="out" data-l="Kumimizu" data-out="st.${i}.kumimizu"></td>
              <td class="d1" data-l="Day 1"><input type="radio" name="tome-${uid}" data-path="tome_stage" value="${esc(s.name)}"${s.name === p.tome_stage ? " checked" : ""}${dis}></td>
              ${ro ? "" : `<td class="xcol"><button class="x" data-del="stages.${i}" title="Remove stage">✕</button></td>`}
            </tr>`).join("")}</tbody>
            <tfoot><tr><th>Sum</th><th></th>
              <th data-l="Rice" data-out="sum.rice_pct"></th><th data-l="Koji" data-out="sum.koji_pct"></th><th data-l="Water" data-out="sum.water_pct"></th>
              <th data-l="Rice [${PU.g}]" data-out="tot.rice_g"></th><th data-l="Koji [${PU.g}]" data-out="tot.koji_g"></th><th data-l="Kakemai [${PU.g}]" data-out="tot.kakemai_g"></th><th data-l="Water [${PU.ml}]" data-out="tot.water_ml"></th>
              <th data-l="Koji-buai" data-out="tot.koji_buai"></th><th data-l="Kumimizu" data-out="tot.kumimizu"></th><th></th>${ro ? "" : '<th class="xcol"></th>'}</tr></tfoot>
          </table></div>
          ${ro ? "" : '<div class="btns"><button data-add="stage">+ Stage</button></div>'}
        </section>

        <section class="card"${tab("stages")}>
          <div class="card-head"><div class="htitle"><h2>Additions</h2>
            <span class="help" data-tip="${esc(ADDITIONS_HELP)}">?</span></div></div>
          <div class="tablewrap"><table class="ptable cards adds">
            <thead><tr><th>Name</th><th title="The amount per unit of Per (yeast: the pitch rate, cells per kg rice)">Target</th><th>Unit</th><th>Per</th>
              <th title="… at stage: the stage whose water or rice counts. Otherwise where the schedule adds it (Schedule → Amounts)">Stage</th>
              <th title="Counts as grain (dry mass, e.g. nuruk): in the dissolution and the yield like rice">Grain</th>
              <th>Amount</th>${addInv ? '<th title="The inventory item it is taken from: its lots are offered when the addition is logged, its price goes into the costs">From the inventory</th>' : ""}
              ${ro ? "" : '<th class="xcol"></th>'}</tr></thead>
            <tbody>${p.additions.map((x, i) => `<tr>
              <td>${inp(`additions.${i}.name`, x.name, ' class="nm wide"')}</td>
              <td data-l="Target">${x.basis === "cells_rice" ? inp(`additions.${i}.dose`, sci(x.dose), ' class="sci" data-num inputmode="decimal"')
                : numIn(`additions.${i}.dose`, x.dose, "any")}</td>
              <td data-l="Unit">${inp(`additions.${i}.unit`, x.unit, ' class="unit"')}</td>
              <td data-l="Per"><select data-path="additions.${i}.basis"${dis}>${BASES.map(([k, l]) =>
                `<option value="${k}"${k === x.basis ? " selected" : ""}>${l}</option>`).join("")}</select>
                ${x.basis === "cells_rice" ? `<div class="sub cellsper">cells per <span data-unit="${i}">${esc(x.unit || "g")}</span>
                  ${inp(`additions.${i}.cells_per_unit`, sci(x.cells_per_unit), ' class="sci" data-num inputmode="decimal"')}</div>` : ""}</td>
              <td data-l="Stage">${STAGE_BASES.includes(x.basis) ? `<select data-path="additions.${i}.stage"${dis}>${stageOpts(x.stage)}</select>`
                : `<select disabled data-addat="${i}" title="Where the schedule adds it (Schedule → Amounts)">${addAtOpt(x)}</select>`}</td>
              <td data-l="Grain"><input type="checkbox" data-path="additions.${i}.grain"${x.grain ? " checked" : ""}${dis}></td>
              <td class="out" data-l="Amount" data-out="add.${i}"></td>
              ${addInv ? `<td data-l="From the inventory">${itemSel(`additions.${i}.item`, ADD_CATS, x.item)}</td>` : ""}
              ${ro ? "" : `<td class="xcol"><button class="x" data-del="additions.${i}" title="Remove">✕</button></td>`}
            </tr>`).join("")}</tbody>
          </table></div>
          ${ro ? "" : '<div class="btns"><button data-add="addition">+ Addition</button></div>'}
          <div class="mgroups" style="margin-top:.9rem">
            <div class="mgroup"><h3>Koji-kin</h3>
              <label>Koji-kin [g per kg koji rice]${numIn("rice.kin_g_per_kg", p.rice.kin_g_per_kg, "0.01")}</label>
              ${hasItems(KIN, L.koji_kin) ? `<label>From the inventory${itemSel("links.koji_kin", KIN, L.koji_kin)}</label>` : ""}
              <div class="sub">Koji-kin: <b data-out="kin"></b></div>
            </div>
            ${hasItems(RICE, L.koji_rice, L.kakemai) ? `<div class="mgroup"><h3>Rice from the inventory</h3>
              <label>Koji rice${itemSel("links.koji_rice", RICE, L.koji_rice)}</label>
              <label>Kakemai${itemSel("links.kakemai", RICE, L.kakemai)}</label>
            </div>` : ""}
          </div>
        </section>

        ${p.water || (opts.water && !ro) ? `<section class="card"${tab("stages")}>
          <div class="card-head"><div class="htitle"><h2>Brewing water</h2>
            <span class="help" data-tip="The blend of waters this recipe is planned with, from the water calculator. Its salts are in the additions above (per L of total water); its price per litre (from the water items of the inventory) estimates the water costs until water lots are booked. Litres follow the total water of the plan.">?</span></div>
            ${opts.water && !ro ? '<div class="headbtns"><button data-water>' + ico("water") + ' Water calculator</button></div>' : ""}</div>
          ${p.water ? `<div class="tablewrap"><table class="ptable">
            <thead><tr><th>Water</th><th>Share [%]</th><th>Amount [L]</th><th>Price [per L]</th></tr></thead>
            <tbody>${p.water.sources.map((w, i) => `<tr><td>${esc(w.name)}</td><td class="out">${fx(100 * w.share, 1)}</td>
              <td class="out" data-out="w.${i}"></td><td class="out">${w.price_l == null ? "–" : fx(w.price_l, 2)}</td></tr>`).join("")}</tbody>
          </table></div>
          <p class="hint">Target profile: ${esc(p.water.profile.name || "–")} · blend ${p.water.price_l == null ? "without a complete price" : `${fx(p.water.price_l, 3)} per L`}.</p>`
          : '<p class="hint">No blend planned: the water has no price in the costs until water lots are booked.</p>'}
        </section>` : ""}

        <section class="card"${tab("moromi")}>
          <div class="card-head"><div class="htitle"><h2>Targets &amp; analysis</h2>
            <span class="help" data-tip="Used by the measurements and forecasts of a batch. Bound water: water taken up by the rice when soaking and steaming, in % of the dry rice — enters the dissolution value. Expected yield: genshu in % of water + koji × 1.2 + kakemai × 1.4 (litres, as the spreadsheet); a pressed batch shows its real value to set this. Bottling ABV: what the genshu is diluted to. Rice gains: expected weight over the dry input after each step; rice lots are compared against them (a batch has them in its rice lots card). Forecast and warning limits: see Process.">?</span></div></div>
          <div class="mgroups">
            <div class="mgroup"><h3>Targets</h3>
              <label>Target SMV (+ dry, − sweet)${numIn("targets.smv", p.targets.smv, "0.5")}</label>
              <label>Target ABV [%]${numIn("targets.abv", p.targets.abv, "0.5")}</label>
              <div class="sub">Target Baumé: <b data-out="target_be"></b></div>
              <label>Reference course<select data-path="reference" data-refsel${dis}>${refOptions(refsCache || [], p.reference)}</select></label>
            </div>
            <div class="mgroup"><h3 data-endname>${esc(endName(p))}</h3>
              <div class="sub" data-out="press_when"></div>
              <label>Expected yield [%]${numIn("yield.pct", p.yield.pct, "1")}</label>
              <label>Bottling ABV [%]${numIn("yield.bottling_abv", p.yield.bottling_abv, "0.5")}</label>
              <div class="sub">Expected genshu <b data-out="genshu"></b>.</div>
            </div>
            <div class="mgroup"><h3>Analysis</h3>
              <label>Bound water [% of dry rice]${numIn("analysis.bound_water_pct", p.analysis.bound_water_pct, "1")}</label>
            </div>
            ${opts.batch ? "" : `<div class="mgroup"><h3>Rice</h3>
              <label>Soak [h], default for lots${numIn("rice.soak_h", p.rice.soak_h, "0.5")}</label>
              <label>Steam [min], default for lots${numIn("rice.steam_min", p.rice.steam_min, "5")}</label>
              <label>Gain soaked [%]${numIn("rice.soaked", p.rice.soaked, "1")}</label>
              <label>Gain steamed [%]${numIn("rice.steamed", p.rice.steamed, "1")}</label>
              <label>Gain koji after dekoji [%]${numIn("rice.dekoji", p.rice.dekoji, "1")}</label>
              <label>Gain koji dried [%]${numIn("rice.dried", p.rice.dried, "1")}</label>
            </div>`}
          </div>
          <label class="notes">Notes<textarea data-path="notes" rows="3"${dis}>${esc(p.notes)}</textarea></label>
        </section>
        <section class="card"${tab("moromi")}>
          <div class="card-head"><div class="htitle"><h2>Process</h2>
            <span class="help" data-tip="${esc(PROCESS_HELP)}">?</span></div></div>
          <div class="mgroups">
            <div class="mgroup"><h3>Course</h3>
              <label>Forecast from moromi day${numIn("process.forecast_from_mday", p.process.forecast_from_mday, "1")}</label>
            </div>
            ${opts.batch ? `<div class="mgroup"><h3>End &amp; warning limits</h3>
              <div class="sub">This plan's end of the fermentation: ${courseText(p.process, p)}.</div>
              <div class="sub">This plan's warning limits: ${LIMIT_FIELDS.map(([k, l]) => `${esc(l.replace(/ \[.*$/, ""))} ${p.process[k] ? fx(p.process[k], 2) : "off"}`).join(" · ")}.</div></div>`
            : `<div class="mgroup"><h3>End of the fermentation</h3>
              <label>Ends when<select data-path="process.end_criterion"${dis}>${endCritOpts(p.process.end_criterion)}</select></label>
              <label>Done below [°Bé/day]${numIn("process.done_below", p.process.done_below, "0.01")}</label>
              <label class="chk"><input type="checkbox" data-path="process.end_follows_forecast"${p.process.end_follows_forecast ? " checked" : ""}${dis}>
                <span><span data-endname>${esc(endName(p))}</span> follows the forecast</span></label>
            </div>
            <div class="mgroup"><h3>ΔBé warnings <span class="help" data-tip="${esc(DBE_TIP)}">?</span></h3>
              ${LIMIT_FIELDS.slice(0, 3).map(([k, l, st]) => `<label>${l}${numIn("process." + k, p.process[k], st)}</label>`).join("")}
            </div>
            <div class="mgroup"><h3>Molality <span class="help" data-tip="${esc(MOL_TIP)}">?</span></h3>
              ${LIMIT_FIELDS.slice(3).map(([k, l, st]) => `<label>${l}${numIn("process." + k, p.process[k], st)}</label>`).join("")}
            </div>`}
          </div>
        </section>
        ${opts.batch ? "" : `<section class="card">
          <div class="card-head"><div class="htitle"><h2>Schedule</h2>
            <span class="help" data-tip="${esc(TASKS_HELP)}">?</span></div></div>
          <div data-tasks></div>
        </section>`}`;
      wire();
      const wb = root.querySelector("[data-water]");
      if (wb) wb.onclick = async () => {
        try { if (opts.beforeWater) await opts.beforeWater(); location.hash = "water/calc/" + opts.water; }
        catch (e) { fail(e); }
      };
      if (!refsCache) loadRefs().then(list => {                 // fill the reference select once loaded
        const sel = root.querySelector("[data-refsel]");
        if (sel) sel.innerHTML = refOptions(list, p.reference);
      }).catch(() => {});
      if (!opts.batch) te = tasksEditor(root.querySelector("[data-tasks]"), p.tasks, () => p,
        t => { p.tasks = t; root.querySelectorAll("[data-endname]").forEach(x => { x.textContent = endName(p); }); refreshAddAt(); changed(); }, ro);
      show(a);
    }

    function setPath(path, value) {
      const keys = path.split(".");
      let o = p;
      for (let i = 0; i < keys.length - 1; i++) o = o[isNaN(keys[i]) ? keys[i] : +keys[i]];
      o[keys[keys.length - 1]] = value;
    }

    function wire() {
      root.querySelectorAll("[data-path]").forEach(el => {
        const ev = (el.tagName === "SELECT" || el.type === "radio" || el.type === "checkbox") ? "change" : "input";
        el.addEventListener(ev, () => {
          const path = el.dataset.path;
          if (el.type === "radio" && !el.checked) return;
          let v = el.value;
          if (el.type === "number") v = v === "" ? 0 : +v;      // an empty field counts as 0
          if (el.dataset.f) v = Math.round(v * +el.dataset.f * 1000) / 1000;   // kg / L typed: kept in g / ml
          if (el.type === "checkbox") v = el.checked;
          if (el.dataset.num !== undefined) v = parseNum(v);    // also 1.2e10
          if (path === "reference") v = v === "" ? null : +v;
          if (/^links\.|^additions\.\d+\.item$/.test(path)) v = v || null;
          if (/^stages\.\d+\.name$/.test(path)) {               // keep references to the stage
            const old = p.stages[+path.split(".")[1]].name;
            setPath(path, v);
            root.querySelectorAll("[data-endname]").forEach(x => { x.textContent = endName(p); });
            if (p.tome_stage === old) p.tome_stage = v;
            p.additions.forEach(x => { if (x.stage === old) x.stage = v; });
            p.tasks.forEach(x => { if (x.anchor === old) x.anchor = v; });
            el.closest("tr").querySelector('input[type="radio"]').value = v;
            clearTimeout(el._t);                               // refresh the selects once typing pauses
            el._t = setTimeout(() => {
              root.querySelectorAll('select[data-path$=".stage"]').forEach(sel => {
                sel.innerHTML = stageOpts(p.additions[+sel.dataset.path.split(".")[1]].stage); });
              refreshAddAt();
            }, 400);
          } else {
            setPath(path, v);
          }
          const im = /^additions\.(\d+)\.item$/.exec(path);
          if (im && v && INV) {                              // the item's name; a yeast: its pitch rate and cells (the lot's first)
            const x = p.additions[+im[1]], it = INV.items.find(y => y.uid === v), d = (it && it.data) || {};
            if (it && !x.name.trim()) x.name = it.name;
            if (it && it.category === "micro" && d.kind === "yeast") {
              const lot = fefoItem(it), lt = lot && it.lots.find(l => l.id === lot), ld = (lt && lt.data) || {};
              const liquid = d.form === "liquid", cells = +(liquid ? ld.cells_ml_lot || d.cells_ml : ld.cfu_g_lot || d.cfu_g) || 0;
              Object.assign(x, { basis: "cells_rice", unit: liquid ? "ml" : "g", dose: +d.pitch_rate > 0 ? +d.pitch_rate : 3e9,
                                 cells_per_unit: cells > 0 ? cells : liquid ? 0 : 1e10 });
            }
            changed(); render(); return;
          }
          const bm = /^additions\.(\d+)\.basis$/.exec(path);
          if (bm) {                                          // at stage: a stage to refer to; cells: the cells field
            const x = p.additions[+bm[1]];
            if (STAGE_BASES.includes(v) && !p.stages.some(s => s.name === x.stage)) x.stage = addedAt(p, x).stage;
            changed(); render(); return;
          }
          const um = /^additions\.(\d+)\.unit$/.exec(path);
          if (um) root.querySelectorAll(`[data-unit="${um[1]}"]`).forEach(x => { x.textContent = v || "g"; });
          if (path === "links.koji_kin" && v && INV) {       // the dose of the koji-kin item
            const d = ((INV.items.find(x => x.uid === v) || {}).data) || {};
            if (+d.dose_g_kg > 0) p.rice.kin_g_per_kg = +d.dose_g_kg;
            changed(); render(); return;
          }
          if (/^links\./.test(path) || /\.item$/.test(path)) { changed(); render(); return; }
          if (/^stages\.\d+\.\w+_pct$/.test(path)) el.closest("tr").classList.toggle("steprow", isStep(p.stages[+path.split(".")[1]]));
          if (path === "size.mode") root.querySelectorAll("[data-when]").forEach(x => { x.hidden = x.dataset.when !== v; });
          if (te && (/^stages\./.test(path) || path === "tome_stage")) {
            clearTimeout(te._t); te._t = setTimeout(() => te.render(), 400);   // anchor names and days
          }
          changed();
        });
      });
      root.querySelectorAll("[data-del]").forEach(b => b.onclick = () => {
        const [list, i] = b.dataset.del.split(".");
        if (list === "stages") {                       // its tasks: on the start at the same day
          const st = p.stages[+i];
          (p.tasks || []).forEach(t => { if (t.anchor === st.name) Object.assign(t, { anchor: "start", offset: +t.offset + +st.day, action: "",
                                                                                     ...(addOf(t) ? { amounts: "" } : {}) }); });
        }
        if (list === "additions") {                    // its task goes when named like it, else it adds nothing
          const x = p.additions[+i], T = p.tasks || [];
          for (let k = T.length - 1; k >= 0; k--) {
            if (addOf(T[k]) !== x.id) continue;
            if (T[k].name === x.name) T.splice(k, 1); else Object.assign(T[k], { amounts: "", action: "" });
          }
        }
        p[list].splice(+i, 1);
        changed(); render();
      });
      root.querySelectorAll("[data-add]").forEach(b => b.onclick = () => {
        if (b.dataset.add === "stage") {
          const last = p.stages[p.stages.length - 1];
          p.stages.push({ name: `Stage ${p.stages.length + 1}`, day: last ? last.day + 1 : 0,
                          rice_pct: 0, koji_pct: 0, water_pct: 0 });
        } else {
          p.additions.push({ id: newAddId(), name: "", dose: 0, unit: "g", basis: "fixed", grain: false, stage: null,
                             cells_per_unit: 0, item: null });
        }
        changed(); render();
      });
    }

    function changed() {
      opts.onChange && opts.onChange(p);
      clearTimeout(timer);
      timer = setTimeout(async () => {
        try { const r = await api("POST", "/api/sake/calc", { plan: p }); a = r.amounts; show(a); }
        catch (e) { /* keep the last result */ }
      }, 250);
    }

    function out(key, text, bad) {
      root.querySelectorAll(`[data-out="${key}"]`).forEach(el => {
        el.textContent = text; el.classList.toggle("bad", !!bad);
      });
    }

    function show(am) {
      if (!am) return;
      const pr = root.querySelector('[data-out="problems"]');
      const warn = planWarnings(p);                    // a question before saving, no problem
      pr.hidden = !am.problems.length && !warn.length;
      pr.innerHTML = am.problems.concat(warn).map(x => `⚠ ${esc(x)}`).join("<br>");
      root.querySelector('[data-out="totals"]').innerHTML =
        [["Dry rice", PU.m(am.rice_g)], ["Koji rice", PU.m(am.koji_g)],
         ["Kakemai", PU.m(am.kakemai_g)], ["Water", PU.v(am.water_ml)],
         ...(am.koji_kin_g > 0 ? [["Koji-kin", fx(am.koji_kin_g, 2) + " g"]] : []),
         ...(am.grain_g > 0 ? [["Other grain", PU.m(am.grain_g)]] : [])]
          .map(([l, v]) => `<div class="stat"><div class="lbl">${l}</div><div class="val">${v}</div></div>`).join("");
      am.stages.forEach((s, i) => {
        const step = p.stages[i] && isStep(p.stages[i]), g = v => step ? "–" : PU.n(v);
        out(`st.${i}.rice_g`, g(s.rice_g)); out(`st.${i}.koji_g`, g(s.koji_g));
        out(`st.${i}.kakemai_g`, g(s.kakemai_g), s.kakemai_g < -1e-6);
        out(`st.${i}.water_ml`, g(s.water_ml));
        out(`st.${i}.koji_buai`, s.koji_buai == null ? "–" : fx(s.koji_buai, 1) + " %");
        out(`st.${i}.kumimizu`, s.kumimizu == null ? "–" : fx(s.kumimizu, 1) + " %");
      });
      const off = v => Math.abs(v - 100) > 0.001;
      out("sum.rice_pct", fx(am.sums.rice_pct, 1) + " %", off(am.sums.rice_pct));
      out("sum.koji_pct", fx(am.sums.koji_pct, 1) + " %", off(am.sums.koji_pct));
      out("sum.water_pct", fx(am.sums.water_pct, 1) + " %", off(am.sums.water_pct));
      out("tot.rice_g", PU.n(am.rice_g)); out("tot.koji_g", PU.n(am.koji_g));
      out("tot.kakemai_g", PU.n(am.kakemai_g)); out("tot.water_ml", PU.n(am.water_ml));
      out("tot.koji_buai", am.rice_g ? fx(100 * am.koji_g / am.rice_g, 1) + " %" : "–");
      out("tot.kumimizu", am.rice_g ? fx(100 * am.water_ml / am.rice_g, 1) + " %" : "–");
      am.additions.forEach((x, i) => out(`add.${i}`, x.amount == null ? "–"
        : PU.big && x.amount >= 1000 && (x.unit === "g" || x.unit === "ml") ? amountText(x.amount, x.unit) : `${grams(x.amount)} ${x.unit}`));
      out("kin", am.koji_kin_g ? `${fx(am.koji_kin_g, 2)} g` : "–");
      out("target_be", fx(am.target_baume, 2) + " Bé");
      const pw = root.querySelector('[data-out="press_when"]');           // from the stage of the pressing task
      if (pw) pw.innerHTML = am.press_day == null ? esc(NO_PRESS)
        : `${esc(endName(p))}: day <b>${fx(am.press_day, 0)}</b> after the start = moromi day <b>${am.press_mday == null ? "–" : fx(am.press_mday, 0)}</b>`;
      const base = (am.water_ml + am.koji_g * 1.2 + am.kakemai_g * 1.4) / 1000;   // sake/pressing.py
      out("genshu", `${fx(base * p.yield.pct / 100, 2)} L`);
      (p.water ? p.water.sources : []).forEach((w, i) => out(`w.${i}`, fx(w.share * am.water_ml / 1000, 2)));
    }

    render();
    // setTasks: a batch's tasks saved in its schedule card (where the additions are added, warnings)
    return { plan: () => p, setTasks: t => { p.tasks = structuredClone(t); refreshAddAt(); show(a); } };
  }

  // ───────────────────────────────────────── schedule (sake/schedule.py)
  const TASKS_HELP = "Tasks hang on the start (day 0) or a stage, with an offset in days. Take over stages & additions gives each stage "
    + "and each addition without a task a row of its own. Logs: what doing the task means — the addition of its stage, the pressing (one task; its "
    + "stage is the end step), dilution or a step (racking, filtration, pasteurisation, maturation, bottling); such a task sits on "
    + "its stage at +0 days. Amounts: the stage's rice, koji and water, or one addition (acid, salt, yeast …): that row adds it "
    + "(one row per addition), logs an addition and may sit some days after its stage, e.g. the yeast at Moto + 2. "
    + "In a batch a task that logs has a Log button that opens the form; it is done when the entry is saved, also when "
    + "the entry is made in its card, and the stage takes that date (an addition's row some days later leaves the stage's date). "
    + "The stage's Log brings the additions planned with it on the same day. A stage logged later or moved by hand shifts every later "
    + "stage and their tasks. Ticking by hand works once the batch runs.";
  const ALBL = n => n === "start" ? "Start (day 0)" : n;            // the name of an anchor
  // step kinds (sake/finishing.py STEPS); a task can log all but "other"
  const STEP_LBL = { oribiki: "Racking", filtration: "Filtration", hiire: "Pasteurisation", storage: "Maturation",
                     bottling: "Bottling", other: "Other step" };
  // actions of tasks (sake/schedule.py ACTIONS): what logging the task means
  const ACTS = [["addition", "Addition"], ["press", "Pressing"], ["dilution", "Dilution"],
    ...["oribiki", "filtration", "hiire", "storage", "bottling"].map(k => ["step:" + k, STEP_LBL[k]])];
  const actLbl = a => (ACTS.find(x => x[0] === a) || [a, a.startsWith("step:") ? STEP_LBL[a.slice(5)] || "Step" : ""])[1];
  // planned day of an anchor in a plan (no shifts)
  const anchorDay = (p, n) => {
    if (n === "start") return 0;
    const st = p.stages.find(s => s.name === n);
    return st ? +st.day : null;
  };
  // what a stage logs, by its shares and name (Take over stages); pressing only while no task logs it
  const SUGGEST = [["step:bottling", /bottl|abfüll/], ["step:hiire", /hiire|pasteur/], ["step:oribiki", /ori-?biki|rack/],
                   ["step:storage", /matur|storage|lager|\bag(e|ing)\b/], ["step:filtration", /filt/], ["dilution", /dilut|verdünn|warimizu/]];
  const suggestAct = (st, T) => {
    if (!isStep(st)) return "addition";
    const n = st.name.toLowerCase();
    if (!T.some(t => t.action === "press") && /joso|jōsō|press|shibori/.test(n)) return "press";
    return (SUGGEST.find(([, rx]) => rx.test(n)) || [""])[0];
  };

  // editable task list; getPlan() gives the stages for the anchors
  // works on the given array (the plan editor renames anchors in it)
  function tasksEditor(el, tasks, getPlan, onChange, ro) {
    let T = tasks || [], openT = null;                  // openT: the task open on the phone
    const dis = ro ? " disabled" : "";
    const dayOf = t => { const d = anchorDay(getPlan(), t.anchor), x = d + +t.offset; return d == null ? "–" : fx(x, x % 1 ? 1 : 0); };
    function render() {
      const p = getPlan(), stages = p.stages.map(x => x.name), anchors = ["start", ...stages];
      const adds = (p.additions || []).filter(a => a.id);
      const acts = t => [["", "–"], ...(stages.includes(t.anchor) ? ACTS : [])];
      // what a task lists: the stage's amounts or one addition (on a stage) — that task adds it
      const amts = t => [["", "–"], ["stage", "Stage (rice, koji, water)"],
                         ...(stages.includes(t.anchor) ? adds.map(a => ["add:" + a.id, "+ " + (a.name || "(no name)")]) : [])];
      const missing = p.stages.filter(s => !T.some(t => t.anchor === s.name));
      const loose = adds.filter(a => !T.some(t => addOf(t) === a.id && stages.includes(t.anchor)));
      const warns = planWarnings({ ...p, tasks: T });
      const sel = (k, list, cur, off, title) => `<select data-k="${k}"${off ? ` disabled title="${title}"` : dis}>${list.map(([v, l]) =>
        `<option value="${esc(v)}"${v === cur ? " selected" : ""}>${esc(l)}</option>`).join("")}</select>`;
      el.innerHTML = `<div class="tasklist">
        ${T.length ? `<div class="taskrow thd" aria-hidden="true"><span>At</span><span>+ Days</span><span>Day</span><span>Logs</span><span>Amounts</span><span>Temperature</span></div>` : ""}
        ${T.map((t, i) => `<div class="taskrow${t === openT ? " open" : ""}" data-i="${i}">
          <button type="button" class="tsum" data-open aria-expanded="${t === openT}"><span class="dim">Day <span data-day>${dayOf(t)}</span></span><span data-tname>${esc(t.name || "(no text)")}</span></button>
          <label class="tk-at"><span>At</span>${sel("anchor", anchors.map(n => [n, ALBL(n)]), t.anchor)}</label>
          <label class="tk-off"><span>+ Days</span><input type="number" step="0.5" data-k="offset" value="${t.offset}"${t.action && !addOf(t) ? ' disabled title="A task that logs something sits on its stage at +0 days (a task adding one addition may sit later)"' : dis}></label>
          <div class="tk-day" data-day>${dayOf(t)}</div>
          <label class="tk-act"><span>Logs</span>${sel("action", acts(t), t.action || "", !!addOf(t), "A task adding an addition logs an addition")}</label>
          <label class="tk-amt"><span>Amounts</span>${sel("amounts", amts(t), t.amounts || "")}</label>
          <label class="tk-tmp"><span>Temperature</span><input data-k="temp" value="${esc(t.temp)}"${dis}></label>
          ${ro ? "" : '<button type="button" class="x" data-del title="Remove task" aria-label="Remove task">✕</button>'}
          <label class="tk-name"><span>Task</span><textarea data-k="name" rows="2" placeholder="Task"${dis}>${esc(t.name)}</textarea></label>
          <label class="tk-note"><span>Note</span><textarea data-k="note" rows="2" placeholder="Note"${dis}>${esc(t.note)}</textarea></label>
        </div>`).join("")}</div>
        ${warns.map(w => `<p class="hint warn">⚠ ${esc(w)}</p>`).join("")}
        ${ro ? "" : `<div class="btns"><button data-addtask>+ Task</button>
          ${missing.length || loose.length ? `<button data-takestages title="A row for each stage and each addition without a task (${esc([...missing.map(s => s.name), ...loose.map(a => a.name || "(no name)")].join(", "))}): at +0 days; a stage's row named like it with Logs suggested, an addition's row after its stage's row">Take over stages &amp; additions</button>` : ""}
          <button data-sorttasks>Sort by day</button></div>`}`;
      el.querySelectorAll(".taskrow[data-i]").forEach(tr => {
        const t = T[+tr.dataset.i];
        tr.querySelector("[data-open]").onclick = () => {
          openT = openT === t ? null : t;
          el.querySelectorAll(".taskrow[data-i]").forEach(x => { const on = T[+x.dataset.i] === openT; x.classList.toggle("open", on);
            x.querySelector("[data-open]").setAttribute("aria-expanded", on); });
        };
        tr.querySelectorAll("[data-k]").forEach(inp => inp.addEventListener(inp.tagName === "SELECT" ? "change" : "input", () => {
          const k = inp.dataset.k, before = addOf(t);
          t[k] = k === "offset" ? (inp.value === "" ? 0 : +inp.value) : inp.value;
          if (k === "anchor" && !stages.includes(t.anchor)) { t.action = ""; if (before) t.amounts = ""; }
          if (k === "action" && t.action) t.offset = 0;                  // on its stage at +0
          if (k === "action" && t.action === "press") T.forEach(x => { if (x !== t && x.action === "press") x.action = ""; });
          if (k === "amounts") {                       // adds an addition: logs it, once (another row gives it up)
            const aid = addOf(t);
            if (aid) { t.action = "addition"; T.forEach(x => { if (x !== t && addOf(x) === aid) Object.assign(x, { amounts: "", action: "" }); }); }
            else if (before) t.action = "";
          }
          if (k === "anchor" || k === "action" || k === "amounts") { onChange(T); render(); return; }   // other rows' choices change
          if (k === "offset") tr.querySelectorAll("[data-day]").forEach(x => { x.textContent = dayOf(t); });
          if (k === "name") tr.querySelector("[data-tname]").textContent = t.name || "(no text)";
          onChange(T);
        }));
        const del = tr.querySelector("[data-del]");
        if (del) del.onclick = () => { T.splice(+tr.dataset.i, 1); onChange(T); render(); };
      });
      const add = el.querySelector("[data-addtask]");
      if (add) add.onclick = () => {
        const last = T[T.length - 1];
        T.push({ id: "t" + Date.now().toString(36), anchor: last ? last.anchor : "start", offset: last && !last.action ? last.offset : 0,
                 name: "", temp: "", amounts: "", note: "", action: "" });
        openT = T[T.length - 1];
        onChange(T); render();
        el.querySelector(".taskrow:last-child textarea").focus();
      };
      const take = el.querySelector("[data-takestages]");
      if (take) take.onclick = () => {                 // a stage's row after the tasks up to its day
        const d = t => (anchorDay(p, t.anchor) ?? 1e9) + +t.offset;
        missing.forEach((st, k) => {
          const row = { id: "t" + Date.now().toString(36) + k, anchor: st.name, offset: 0, name: st.name, temp: "",
                        amounts: isStep(st) ? "" : "stage", note: "", action: suggestAct(st, T) };
          const at = T.findIndex(t => d(t) > +st.day);
          T.splice(at < 0 ? T.length : at, 0, row);
        });
        loose.forEach((a, k) => {                      // an addition's row at its stage (… at stage) or the first one,
          const st = addedAt({ ...p, tasks: T }, a).stage;   // after the stage's own row and the addition rows after it
          if (!st) return;
          const row = { id: "t" + Date.now().toString(36) + "a" + k, anchor: st, offset: 0, name: a.name || "Addition", temp: "",
                        amounts: "add:" + a.id, note: "", action: "addition" };
          let at = T.findIndex(t => t.anchor === st && !addOf(t) && (t.amounts === "stage" || t.action === "addition"));
          if (at >= 0) { at++; while (at < T.length && T[at].anchor === st && addOf(T[at]) && !+T[at].offset) at++; }
          else { at = T.findIndex(t => d(t) > anchorDay(p, st)); if (at < 0) at = T.length; }
          T.splice(at, 0, row);
        });
        onChange(T); render();
      };
      const sort = el.querySelector("[data-sorttasks]");
      if (sort) sort.onclick = () => {
        const p2 = getPlan(), d = t => (anchorDay(p2, t.anchor) ?? 1e9) + +t.offset;
        T = T.map((t, i) => [t, i]).sort((x, y) => d(x[0]) - d(y[0]) || x[1] - y[1]).map(x => x[0]);
        onChange(T); render();
      };
    }
    render();
    return { render, tasks: () => T };
  }

  // the batch's schedule: tasks with dates, done ticks, moving stages / pressing / steps
  // forecast(): {day, source} of the pressing forecast (analysis), if any;
  // logTask(task): opens the form of a task's action (started batches); onTasks(tasks): after saving the tasks
  function scheduleCard(box, b, forecast, logTask, onTasks) {
    let S = null, showEarlier = false, moving = null, editing = false;
    const started = !!b.started;
    const when = ts => { const d = new Date(ts * 1000), t = `${pad(d.getHours())}:${pad(d.getMinutes())}`;
      return `${WD[d.getDay()]} ${pad(d.getDate())}.${pad(d.getMonth() + 1)}.${t === "00:00" ? "" : ", " + t}`; };
    const dayKey = ts => { const d = new Date(ts * 1000); return d.getFullYear() * 10000 + d.getMonth() * 100 + d.getDate(); };
    const SRC = { logged: "logged", moved: "moved", forecast: "forecast", shifted: "shifted", plan: "plan" };
    // when the forecast expects the target (pressing), rounded to the hour
    const follows = () => { const f = forecast && forecast(); return !!(f && f.follows); };
    const pressForecast = () => {
      const f = forecast && forecast();
      return f && f.source === "forecast" && f.day != null ? Math.round((b.started + f.day * 86400) / 3600) * 3600 : null;
    };

    async function load() {
      S = await api("GET", `/api/batches/${b.id}/schedule`);
      if (box.isConnected) render();
    }

    function anchorsBar() {
      const press = S.press;
      const logged = a => a.logs === "press" ? `${endName(b.plan).toLowerCase()} logged`
        : a.logs && a.logs !== "addition" ? `logged as ${actLbl(a.logs).toLowerCase()}` : "logged as an addition";
      const items = S.anchors.filter(a => a.name !== "start").map(a => {
        const shift = a.plan_day != null && Math.abs(a.day - a.plan_day) > 0.01 ? ` ${signed(a.day - a.plan_day, 1)} d` : "";
        const label = started ? when(a.ts) : `day ${fx(a.day, 0)}`;
        const can = started && a.source !== "logged" && CAN("write");
        const fc = a.name === press && a.source !== "forecast" ? pressForecast() : null;
        return `<span class="anc src-${a.source}${can ? " can" : ""}${a.step ? " step" : ""}" data-a="${esc(a.name)}" title="${a.source === "logged" ? logged(a)
          : a.source === "moved" ? "moved by hand — click to change" : a.source === "forecast" ? "follows the forecast — click to move by hand"
          : a.source === "shifted" ? "follows an earlier delay — click to move" : "as planned — click to move"}">
          <b>${esc(ALBL(a.name))}</b> <span class="when">${label}</span><small>${SRC[a.source]}${shift}</small>${fc ? `<small class="fc">· forecast ${when(fc)}</small>` : ""}</span>`;
      }).join("");
      // the forecast puts the pressing before an addition still to come (e.g. Yodan): said, not moved
      const pa = S.anchors.find(x => x.name === press);
      const late = pa && pa.source === "forecast"
        ? S.anchors.filter(x => x.name !== "start" && !x.step && x.source !== "logged" && x.day > pa.day) : [];
      const a = moving && S.anchors.find(x => x.name === moving);
      return `<div class="anchors">${items}</div>
        ${late.length ? `<p class="hint warn">⚠ The forecast puts ${esc(press)} before ${esc(late.map(x => x.name).join(", "))} (not logged yet): move one of them by hand if needed.</p>` : ""}
        ${a ? `<div class="moveform"><b>${esc(ALBL(a.name))}</b> on
          <input type="datetime-local" id="mvTs" value="${localInput(a.ts)}">
          <button class="go" id="mvSave">Move</button>
          ${a.name === press && !follows() && pressForecast() ? '<button id="mvFc">Use the forecast</button>' : ""}
          ${(b.settings.moves || {})[a.name] != null ? `<button id="mvReset">Back to the ${a.name === press && follows() ? "forecast" : "plan"}</button>` : ""}
          <button id="mvCancel">Cancel</button>
          <span class="dim">Later stages and their tasks follow.</span></div>` : ""}`;
    }

    function row(t, today) {
      const k = t.ts != null ? dayKey(t.ts) : null;
      const cls = t.done_ts ? "done" : k != null && k < today ? "past" : k === today ? "today" : "";
      const act = t.action ? actLbl(t.action) : "";
      const what = addOf(t) ? `the addition (${t.amounts_text || t.name})` : `the ${act.toLowerCase()}`;
      // a task with an action: logged by its entry (Log opens the form); ticks by hand once the batch runs
      const chk = !started ? ""
        : t.done_by === "entry"
        ? `<input type="checkbox" checked disabled title="${esc(act)} logged ${fmtDate(t.done_ts)}">`
        : act && !t.done_ts && logTask
          ? `<button class="tLog need-doc" title="Log ${esc(what)}: opens its form; the task is done when it is saved">Log</button>`
          : `<input type="checkbox" class="tDone"${t.done_ts ? " checked" : ""}${CAN("document") && (!t.done_event || MINE(byOf(t.done_event))) ? ""
              : " disabled"} title="${t.done_ts ? "done " + fmtDate(t.done_ts) + (t.done_event && byOf(t.done_event) ? " by " + esc(byOf(t.done_event)) : "") : "mark as done"}">`;
      return `<tr class="${cls}" data-t="${esc(t.id)}">
        <td class="chk">${chk}</td>
        <td class="nm">${t.ts != null ? when(t.ts) : ""}<div class="dim">day ${fx(t.day, t.day % 1 ? 1 : 0)}</div></td>
        <td class="task">${esc(t.name)}${t.amounts_text ? `<div class="amt">${esc(t.amounts_text)}</div>` : ""}${t.note ? `<div class="dim">${esc(t.note)}</div>` : ""}</td>
        <td class="temp">${esc(t.temp)}</td>
        <td class="nm"><span class="dim">${esc(ALBL(t.anchor))}${t.offset ? ` ${t.offset > 0 ? "+" : "−"}${fx(Math.abs(t.offset), t.offset % 1 ? 1 : 0)} d` : ""}</span>${act ? `<div class="tact" title="Done when this entry is logged">logs ${esc(act.toLowerCase())}</div>` : ""}</td>
      </tr>`;
    }

    function render() {
      const now = Date.now() / 1000, today = dayKey(now);
      const earlier = started ? S.tasks.filter(t => t.ts != null && dayKey(t.ts) < today) : [];
      const rest = S.tasks.filter(t => !earlier.includes(t));
      const open = earlier.filter(t => !t.done_ts).length;
      box.innerHTML = `<section class="card">
        <div class="card-head"><div class="htitle"><h2>Schedule</h2><span class="help" data-tip="${esc(TASKS_HELP)}">?</span></div>
          <div class="headbtns"><button id="sEdit" class="need-write">${editing ? "Close editor" : "Edit tasks"}</button></div></div>
        ${anchorsBar()}
        ${editing ? `<div class="tasksedit"><div id="sTasks"></div>
          <div class="btns"><button id="taskSave" class="go">Save tasks</button><button id="sCancel">Cancel</button></div></div>` : ""}
        ${S.tasks.length ? `<div class="tablewrap"><table class="list sched">
          <thead><tr><th></th><th>Date</th><th>Task</th><th>Temp</th><th>At</th></tr></thead>
          <tbody>
            ${earlier.length ? `<tr class="earlier"><td colspan="5"><button id="sEarlier">${showEarlier ? "▾" : "▸"} ${earlier.length} earlier task${earlier.length > 1 ? "s" : ""}${open ? ` · ${open} not ticked` : ""}</button></td></tr>` : ""}
            ${showEarlier ? earlier.map(t => row(t, today)).join("") : ""}
            ${rest.map(t => row(t, today)).join("")}
          </tbody></table></div>` : `<p class="hint">No tasks.${CAN("write") ? ' Add some with "Edit tasks".' : ""}</p>`}
      </section>`;
      wire();
    }

    function wire() {
      $("sEdit").onclick = () => { editing = !editing; render(); };
      if (editing) {
        const ed = tasksEditor($("sTasks"), structuredClone(b.plan.tasks), () => b.plan, () => setDirty(true), false);
        $("sCancel").onclick = () => { editing = false; setDirty(false); render(); };
        $("taskSave").onclick = async () => {
          if (!planOk({ ...b.plan, tasks: ed.tasks() }, "Save")) return;
          try {
            const nb = await api("PUT", `/api/batches/${b.id}/tasks`, { tasks: ed.tasks() }, b.rev);
            b.plan.tasks = nb.plan.tasks; b.rev = nb.rev; editing = false; setDirty(false); await load();
            if (onTasks) onTasks(b.plan.tasks);
          } catch (e) { fail(e); }
        };
      }
      if ($("sEarlier")) $("sEarlier").onclick = () => { showEarlier = !showEarlier; render(); };
      box.querySelectorAll(".anc.can").forEach(el => el.onclick = () => { moving = moving === el.dataset.a ? null : el.dataset.a; render(); });
      if (moving && $("mvSave")) {
        const setMove = async ts => {
          const moves = { ...(b.settings.moves || {}) };
          if (ts == null) delete moves[moving]; else moves[moving] = ts;
          try {
            const nb = await api("PUT", "/api/batches/" + b.id, { settings: { moves } }, b.rev);
            b.settings = nb.settings; b.rev = nb.rev; moving = null; await load();
          } catch (e) { fail(e); }
        };
        $("mvSave").onclick = () => { const ts = new Date($("mvTs").value).getTime() / 1000; if (!isNaN(ts)) setMove(ts); };
        if ($("mvReset")) $("mvReset").onclick = () => setMove(null);
        if ($("mvFc")) $("mvFc").onclick = () => { $("mvTs").value = localInput(pressForecast()); };
        $("mvCancel").onclick = () => { moving = null; render(); };
      }
      box.querySelectorAll("button.tLog").forEach(bt => bt.onclick = () => logTask(S.tasks.find(x => x.id === bt.closest("tr").dataset.t)));
      box.querySelectorAll("input.tDone").forEach(cb => cb.onchange = async () => {
        const t = S.tasks.find(x => x.id === cb.closest("tr").dataset.t);
        try {
          if (cb.checked) await api("POST", `/api/batches/${b.id}/events`, { kind: "task", data: { task: t.id }, ts: Date.now() / 1000 });
          else if (t.done_event) await api("DELETE", `/api/batches/${b.id}/events/${t.done_event}`);
          await load();
        } catch (e) { fail(e); cb.checked = !cb.checked; }
      });
    }

    return { load };
  }

  // ───────────────────────────────────────── reference courses (sake/reference.py)
  let refsCache = null;                               // list for the selects; null = reload
  async function loadRefs() { refsCache = await api("GET", "/api/references"); return refsCache; }
  const refOptions = (list, sel) => '<option value="">— none —</option>' + list.map(r =>
    `<option value="${r.id}"${r.id === sel ? " selected" : ""}>${esc(r.name)}</option>`).join("");
  const REF_CLS = { in: "", near: "warnc", out: "bad" };
  const refCls = j => j ? REF_CLS[j.level] : "";
  const refTip = (j, d, unit = "") => j ? `Reference ${fx(j.ref, d)} ± ${fx(j.sd, d)}${unit} · ${signed(j.z, 1)} SD` : "";
  const aheadText = d => d == null ? "–" : Math.abs(d) < 0.25 ? "on track" : `${fx(Math.abs(d), 1)} d ${d > 0 ? "ahead" : "behind"}`;
  const alpha = (c, a) => {                           // "#rrggbb" -> rgba()
    const m = /^#?([0-9a-f]{6})$/i.exec(String(c).trim());
    if (!m) return c;
    const n = parseInt(m[1], 16);
    return `rgba(${n >> 16},${(n >> 8) & 255},${n & 255},${a})`;
  };
  // chart layers of a reference course: ±2 SD and ±1 SD bands, the centre line
  function refLayers(pts, xKey, key, color, axis) {
    const p = pts.filter(q => q[xKey] != null && q[key] != null);
    if (!p.length) return [];
    const band = k => p.map(q => [q[xKey], q[key] - k * q[key + "_sd"], q[key] + k * q[key + "_sd"]]);
    const line = { type: "line", axis, pts: p.map(q => [q[xKey], q[key]]), color: alpha(color, 0.55), dash: [1, 3], width: 1.2 };
    if (p.some(q => q[key + "_sd"] == null)) return [line];         // no spread (dissolution, molality)
    return [{ type: "area", axis, pts: band(2), color: alpha(color, 0.08) },
            { type: "area", axis, pts: band(1), color: alpha(color, 0.14) }, line];
  }
  const REF_HELP = "A reference course is the Baumé and ABV a batch should have on each moromi day (Tomezoe = day 1), "
    + "with a spread (± SD). Between two points it is a straight line; half a day beyond its first and last point it keeps the end value. "
    + "A batch is compared with the reference its plan names: in the course chart as bands (±1 SD darker, ±2 SD lighter), "
    + "in the measurements table yellow from 1 SD off and red beyond 2 SD, plus how many days it is ahead or behind "
    + "(the moromi day on which the reference has the batch's Baumé). While a reference is chosen, the \"very fast\" ΔBé warning is off; "
    + "the stall and molality warnings stay.";

  // ───────────────────────────────────────── batches
  const vb = $("view-batches"), vt = $("view-templates"), vr = $("view-references");
  let templatesCache = [];

  async function loadTemplates() {
    templatesCache = await api("GET", "/api/templates");
    return templatesCache;
  }

  // the flasks of running batches ([data-flask] = the batch) get their progress from the forecast
  async function fillFlasks(size) {
    const els = [...vb.querySelectorAll('[data-flask]:not([data-flask=""])')];
    if (!els.length) return;
    const H = await api("GET", "/api/home").catch(() => null);
    ((H && H.batches) || []).forEach(x => els.filter(el => el.dataset.flask === String(x.id))
      .forEach(el => { el.innerHTML = flask(size, "running", batchProgress(x)); }));
  }

  async function batchList() {
    const live = pageLive();
    delete vb.dataset.tab;
    const [list, tpls] = await Promise.all([api("GET", "/api/batches"), loadTemplates()]);
    if (!live()) return;
    const tname = id => (tpls.find(t => t.id === id) || {}).name || "–";
    const now = Date.now() / 1000;
    const sub = b => [tname(b.template_id), b.status === "planned" ? `created ${fmtDate(b.created).split(" ")[0]}` : `started ${fmtDate(b.started).split(" ")[0]}`,
                      b.status === "running" ? `day ${Math.floor((now - b.started) / 86400)}` : ""].filter(x => x && x !== "–").join(" · ");
    vb.innerHTML = `
      <div class="pagehead"><h1>Batches</h1>
        <div class="headbtns"><button id="bImport" class="need-write" title="A batch exported from this or another dashboard (JSON on a batch)">Import …</button>
          <button id="nbOpen" class="go need-write" aria-expanded="false">${ico("plus")}New batch</button></div></div>
      <section class="card need-write" id="nbForm" hidden>
        <div class="proflib">
          <select id="nbTemplate">${tpls.map(t => `<option value="${t.id}">${esc(t.name)}</option>`).join("")}
            <option value="">— empty plan —</option></select>
          <input id="nbName" class="txt" placeholder="Name, e.g. ${new Date().toISOString().slice(2, 10).replace(/-/g, "")}">
          <button id="nbCreate" class="go">Create</button>
        </div>
      </section>
        ${list.length ? `<div class="blist">${list.map(b => `<a class="bcard" href="#batches/${b.id}">
            <span class="bflask" data-flask="${b.status === "running" ? b.id : ""}">${flask(60, b.status, null)}</span>
            <span class="bctxt"><b>${esc(b.name)}${b.settings && b.settings.experiment
              ? ` <span class="chip xchip" title="${esc("Experiment: " + (b.settings.experiment.what || "–"))}">${ico("exp")}</span>` : ""}</b>
              <span class="dim">${esc(sub(b))}</span></span>
            <span class="pill st-${b.status}">${STATUS[b.status] || b.status}</span></a>`).join("")}</div>`
        : `<p class="hint">No batches yet.${CAN("write") ? " Pick a template and create the first one." : ""}</p>`}`;
    fillFlasks(60);
    const showNew = on => { $("nbForm").hidden = !on; $("nbOpen").setAttribute("aria-expanded", String(on)); };
    $("nbOpen").onclick = () => { showNew($("nbForm").hidden); if (!$("nbForm").hidden) $("nbName").focus(); };
    showNew(!list.length);
    importButton($("bImport"), r => {
      templatesCache = [];
      if (r.batches.length === 1) location.hash = "batches/" + r.batches[0].id; else batchList();
    });
    $("nbCreate").onclick = async () => {
      const tid = $("nbTemplate").value;
      try {
        const b = await api("POST", "/api/batches",
          tid === "" ? { name: $("nbName").value, example: "empty" } : { name: $("nbName").value, template_id: +tid });
        location.hash = "batches/" + b.id;
      } catch (e) { fail(e); }
    };
  }

  // The batch page is split into tabs; every card carries data-tab and CSS
  // shows the cards of the active tab (#view-batches[data-tab]). The tab is
  // part of the address: #batches/<id>/<tab>.
  const PRO = (window.PREFS || {}).mode === "pro";               // System → Settings: traceability
  const LOTS_REQ = PRO && !!(window.PREFS || {}).lots_required;
  const LOTS_HINT = LOTS_REQ ? '<div class="sub warnc">Pro mode: each input needs a lot (from the inventory or its lot number).</div>' : "";
  const BTABS = [["rice", "Rice & Koji"], ["stages", "Stages"], ["moromi", "Moromi"], ["product", "Product analysis"], ["costs", "Costs"],
                 ...(PRO ? [["trace", "Trace"]] : [])];
  const batchTabs = {};                               // batch id → last tab shown
  async function batchDetail(id, want, log) {            // log: with the form for a new measurement open
    const live = pageLive();
    let b;
    try { b = await api("GET", "/api/batches/" + id); }
    catch (e) { if (live()) vb.innerHTML = `<section class="card"><p>${esc(e.message)}</p><a href="#batches">← Batches</a></section>`; return; }
    const [tpls, devices, others, cat] = await Promise.all([
      templatesCache.length ? templatesCache : loadTemplates(),
      fetch("/api/track/devices").then(r => r.json()).catch(() => []),
      api("GET", "/api/batches").catch(() => []),
      api("GET", "/api/analysis/variables").catch(() => ({ variables: [] }))]);
    if (!live()) return;
    U = unitsOf(b.amounts && b.amounts.rice_g);         // g/ml or kg/L for this batch
    const tpl = tpls.find(t => t.id === b.template_id);
    const planned = b.status === "planned", running = b.status === "running", started = !planned;
    const st = b.settings;
    if (st.tracker && !devices.includes(st.tracker)) devices.push(st.tracker);
    const on = ts => `<span title="${fmtDate(ts)}">${fmtDate(ts).split(" ")[0]}</span>`;
    let meta = `${esc(tpl ? tpl.name : "no template")}${planned ? ` · created ${on(b.created)}` : ""}`;
    if (b.started) {
      const day = (Date.now() / 1000 - b.started) / 86400;
      meta += ` · started ${on(b.started)}`;
      if (running) meta += ` · <b>day ${Math.floor(day)}</b>`;
    }
    if (b.finished) meta += ` · finished ${on(b.finished)}`;
    const X = st.experiment || {};
    if (st.experiment) meta += ` · <span class="chip xchip" title="Marked as an experiment (Batch settings)">${ico("exp")} ${esc(X.what || "experiment")}</span>`;
    const tabOk = t => BTABS.some(x => x[0] === t);
    if (want === "sake") want = "product";             // the tab's name until the steps after pressing moved to Stages
    let tab = tabOk(want) ? want : tabOk(batchTabs[id]) ? batchTabs[id]
      : planned ? "stages" : b.status === "finished" ? "product" : "moromi";
    vb.innerHTML = `
      <div class="batchhd">
        <a class="iconbtn" href="#batches" title="Batches" aria-label="Back to the batches">${ico("back")}</a>
        <span class="bflask" data-flask="${running ? b.id : ""}">${flask(56, b.status, null)}</span>
        <div class="bhtxt">
          <input id="bName" class="txt title" aria-label="Name of the batch" value="${esc(b.name)}"${CAN("write") ? "" : " disabled"}>
          <p class="hint"><span class="pill st-${b.status}">${STATUS[b.status]}</span> ${meta}</p>
        </div>
        <div class="bhact headbtns">
          <span class="dirtyhint" hidden>unsaved changes</span>
          <button id="bSave" class="need-write">Save</button>
          ${planned ? '<button id="bStart" class="go need-write">Start …</button>' : ""}
          ${running ? `<button id="bLog" class="go need-doc">${ico("plus")}Log measurement</button>` : ""}
          <details class="menu"><summary class="iconbtn" title="More" aria-label="More actions">${ico("more")}</summary>
            <div class="menubox">
              <button id="bOpenSet">Batch settings</button>
              <button id="bOpenHist">History</button>
              ${running ? '<button id="bFinish" class="need-write">Finish the batch</button>' : ""}
              ${b.status === "finished" ? '<button id="bReopen" class="need-write">Reopen</button>' : ""}
              <hr>
              <button id="bTpl" class="need-write">Save as template …</button>
              ${started ? '<button id="bRef" class="need-write" title="The measurements as a new reference course">Save as reference …</button>' : ""}
              <a href="/api/batches/${b.id}/export.xlsx" title="Plan, schedule, rice lots, additions, measurements, koji runs">Export: Excel</a>
              <a href="/api/batches/${b.id}/export.json" title="The whole batch as a file to import into this or another dashboard: plan, entries, reference, tracker temperatures, koji runs">Export: JSON</a>
              ${started ? `<a href="/api/batches/${b.id}/export.csv" title="Measurements (German Excel: ; and decimal comma)">Export: CSV</a>
              <a href="/api/batches/${b.id}/schedule.ics" title="Open tasks as calendar events">Export: calendar</a>` : ""}
              <hr class="need-write">
              <button id="bDel" class="danger need-write">Delete …</button>
            </div></details>
        </div>
      </div>
      <div id="bStartForm" class="startform" hidden>
          <label>Day 0 (start) <input type="datetime-local" id="bStartTs" value="${localInput(Date.now() / 1000)}"></label>
          <button id="bStartGo" class="go">Start batch</button>
          <button id="bStartCancel">Cancel</button>
          <p class="hint">Starting freezes the plan; amounts are kept as they are now.</p>
      </div>
      <section class="card" id="bSetCard" hidden>
        <details class="bset" id="bSet">
          <summary>Batch settings</summary>
          <div class="mgroups">
            <div class="mgroup"><h3>Moromi temperature</h3>
              <label>From tracker<select id="bTracker"><option value="">— none —</option>
                ${devices.map(d => `<option${d === st.tracker ? " selected" : ""}>${esc(d)}</option>`).join("")}</select></label>
              <div class="sub">Without a tracker, temperatures entered with the measurements are used.</div>
            </div>
            ${planned ? `<div class="mgroup"><h3>Calibration</h3>
              <label>Brix offset [°Bx] (added to each reading)<input type="number" step="0.1" id="bBrixOff" value="${st.brix_offset}"></label>
              <label>ABV offset [%] (added to the result)<input type="number" step="0.1" id="bAbvOff" value="${st.abv_offset}"></label>
            </div>` : ""}
            <div class="mgroup"><h3>Experiment</h3>
              <label>Varied<input class="txt" id="bXWhat" maxlength="120" value="${esc(X.what || "")}" placeholder="e.g. koji share 25 % instead of 20 %"></label>
              <label>Quantity<span id="bXVarP"></span></label>
              <details class="xvs"><summary>Compared with${(X.vs || []).length ? `: ${(X.vs || []).length} batch${X.vs.length === 1 ? "" : "es"}` : " …"}</summary>
                <div class="xvslist">${others.filter(o => o.id !== b.id).map(o =>
                  `<label class="chk"><input type="checkbox" data-xvs="${o.id}"${(X.vs || []).includes(o.id) ? " checked" : ""}> ${esc(o.name)}</label>`).join("")
                  || '<span class="sub">no other batch</span>'}</div></details>
            </div>
          </div>
        </details>
        <details class="bset" id="bHist">
          <summary>History</summary>
          <div id="bHistBox" class="histbox"></div>
        </details>
      </section>
      <nav class="btabs" role="tablist">${BTABS.map(([k, l]) =>
        `<button role="tab" data-btab="${k}">${l}</button>`).join("")}</nav>
      ${started ? `<div id="bAnalysis"></div>
      <details class="plandetails" data-tab="stages"><summary>Plan · frozen at the start</summary><div id="bEditor"></div></details>
      <div id="bTrace" data-tab="trace"></div>`
      : `<div id="bEditor"></div>
        <section class="card" data-tab="moromi"><p class="hint">Measurements, course, forecast, analysis and ${esc(endName(b.plan).toLowerCase())}
          follow once the batch is started (▶ Start …).</p></section>
        <section class="card" data-tab="product"><p class="hint">The yield, analyses of the finished sake and tastings
          follow once the batch is started (▶ Start …).</p></section>
        <div id="bLots" data-tab="rice"></div><div id="bKoji" data-tab="rice"></div>
        <div id="bSched" data-tab="stages"></div><div id="bStock" data-tab="costs"></div><div id="bCosts" data-tab="costs"></div>
        <div id="bTrace" data-tab="trace"></div>`}`;
    const setTab = t => {
      tab = batchTabs[id] = t;
      vb.dataset.tab = t;
      vb.querySelectorAll("[data-btab]").forEach(bt => {
        bt.classList.toggle("active", bt.dataset.btab === t);
        bt.setAttribute("aria-selected", bt.dataset.btab === t);
      });
      history.replaceState(null, "", `#batches/${id}/${t}`);    // no hashchange: the page stays as it is
      lastHash = location.hash;
      window.dispatchEvent(new Event("resize"));            // charts drawn while hidden get their size
    };
    vb.querySelectorAll("[data-btab]").forEach(bt => bt.onclick = () => {
      setTab(bt.dataset.btab);
      const nav = vb.querySelector(".btabs"), y = nav.getBoundingClientRect().top + window.scrollY;
      if (window.scrollY > y) window.scrollTo(0, y);       // start the tab at its top
    });
    setTab(tab);
    fillFlasks(56);
    // settings and history open from the menu
    const openBox = el => { $("bSetCard").hidden = false; el.open = true; $("bSetCard").scrollIntoView({ block: "center" }); };
    $("bOpenSet").onclick = () => openBox($("bSet"));
    $("bOpenHist").onclick = () => openBox($("bHist"));
    if (!CAN("write")) vb.querySelectorAll(".bset input, .bset select").forEach(el => { el.disabled = true; });
    const hist = $("bHist");
    hist.addEventListener("toggle", () => { if (hist.open && !hist.dataset.loaded) { hist.dataset.loaded = "1"; CHG.history($("bHistBox"), id); } });
    const ed = planEditor($("bEditor"), b.plan, b.amounts, { readonly: !planned || !CAN("write"), batch: true, tabs: planned,
      onChange: () => setDirty(true), water: `batch/${id}`, beforeWater: async () => { if (dirty) await save(); } });
    const av = started ? analysisView($("bAnalysis"), b) : null;
    if (PRO) traceCard($("bTrace"), b).catch(() => {});
    if ($("bXVarP")) QPick.create($("bXVarP"), { items: cat.variables, groups: cat.groups, value: X.var, none: "—", store: "an", id: "bXVar" });
    ["bName", "bTracker", "bBrixOff", "bAbvOff", "bXWhat", "bXVar"].forEach(k => $(k) && $(k).addEventListener("input", () => setDirty(true)));
    vb.querySelectorAll("[data-xvs]").forEach(cb => cb.addEventListener("change", () => setDirty(true)));
    const save = async () => {
      const experiment = { what: $("bXWhat").value, var: $("bXVar").value,
                           vs: [...vb.querySelectorAll("[data-xvs]:checked")].map(cb => +cb.dataset.xvs) };
      const body = { name: $("bName").value, settings: { tracker: $("bTracker").value, experiment } };
      if (planned) Object.assign(body.settings, { brix_offset: $("bBrixOff").value, abv_offset: $("bAbvOff").value });
      if (planned) body.plan = ed.plan();
      Object.assign(b, await api("PUT", "/api/batches/" + id, body, b.rev));   // the same object: the schedule card sees the plan
      setDirty(false);
      if (sched) await sched.load();
    };
    let sched = null;                                // planned: the schedule card (its amounts follow the saved plan)
    let refreshCosts = null;                         // planned: the costs card follows the saved plan
    $("bSave").onclick = async () => {
      try { await save(); if (!live()) return; flash($("bSave")); if (av) await av.load(); if (refreshCosts) await refreshCosts(); } catch (e) { fail(e); }
    };
    if (!started) (async () => {                       // koji is often made before day 0
      const [ins, lots0] = await Promise.all([api("GET", "/api/brewing/instruments"), api("GET", `/api/batches/${id}/lots`)]);
      if (!live()) return;
      let lots = lots0;
      const kc = kojiCard($("bKoji"), b, () => lots);
      const lc = lotsCard($("bLots"), b, ins, () => lots, async () => {
        lots = await api("GET", `/api/batches/${id}/lots`); if (!live()) return; lc.render(); await kc.load(); });
      lc.render();
      let prod = null;
      const cc = costsCard($("bCosts"), b, () => prod, async () => { await refreshCosts(); });
      const sc = stockCard($("bStock"), b);
      refreshCosts = async () => { prod = await api("GET", `/api/batches/${id}/yield`); if (!live()) return; cc.render(); await sc.load(); };
      sched = scheduleCard($("bSched"), b, null, null, t => ed.setTasks(t));
      await Promise.all([kc.load(), sched.load(), refreshCosts()]);
    })().catch(pageFail(fail));
    if (planned) {
      $("bStart").onclick = () => { $("bStartForm").hidden = false; };
      $("bStartCancel").onclick = () => { $("bStartForm").hidden = true; };
      $("bStartGo").onclick = async () => {
        const ts = new Date($("bStartTs").value).getTime() / 1000;
        if (isNaN(ts)) { alert("Pick a start date and time."); return; }
        if (!planOk({ ...ed.plan(), tasks: b.plan.tasks }, "Start")) return;
        try { await save(); await api("POST", `/api/batches/${id}/start`, { ts }); if (live()) batchDetail(id); }
        catch (e) { fail(e); }
      };
    }
    if (running) $("bFinish").onclick = async () => {
      if (!confirm(`Mark "${b.name}" as finished?`)) return;
      try { await api("POST", `/api/batches/${id}/finish`, {}); if (live()) batchDetail(id); } catch (e) { fail(e); }
    };
    if (b.status === "finished") $("bReopen").onclick = async () => {
      try { await api("POST", `/api/batches/${id}/reopen`, {}); if (live()) batchDetail(id); } catch (e) { fail(e); }
    };
    $("bTpl").onclick = async () => {
      const name = prompt("Name of the new template:", b.name);
      if (!name) return;
      try {
        if (dirty && planned) await save();
        const t = await api("POST", `/api/batches/${id}/template`, { name });
        if (confirm(`Template "${t.name}" saved. Open it?`)) location.hash = "templates/" + t.id;
      } catch (e) { fail(e); }
    };
    if ($("bRef")) $("bRef").onclick = async () => {
      const name = prompt("Name of the new reference course (from this batch's measurements):", b.name);
      if (!name) return;
      try {
        const r = await api("POST", "/api/references", { name, batch_id: id });
        refsCache = null;
        if (confirm(`Reference "${r.name}" saved with ${r.n} points. Open it to set the spread?`)) location.hash = "references/" + r.id;
      } catch (e) { fail(e); }
    };
    $("bDel").onclick = async () => {
      const warn = planned ? "" : " All its measurements will be lost.";
      if (!confirm(`Permanently delete batch "${b.name}"?${warn}`)) return;
      try { await api("DELETE", "/api/batches/" + id); setDirty(false); location.hash = "batches"; }
      catch (e) { fail(e); }
    };
    if (av) await av.load();
    if (!live()) return;
    const openLog = () => { setTab("moromi"); $("mAdd").click(); };
    if ($("bLog")) $("bLog").onclick = openLog;
    if (log && running && CAN("document")) openLog();
  }

  // "Log measurement" (Home, the + of the bar on a phone): the form of the running batch; several running: which one
  async function logMeasurement() {
    const run = (await api("GET", "/api/batches")).filter(b => b.status === "running");
    const go = id => { location.hash = `batches/${id}/moromi/log`; };
    if (run.length === 1) { go(run[0].id); return; }
    if (!run.length) { location.hash = "batches"; return; }
    const dlg = document.createElement("dialog");
    dlg.className = "sheet";
    const H = await api("GET", "/api/home").catch(() => null);   // how far each batch is, for the flasks
    const prog = b => { const x = ((H && H.batches) || []).find(y => y.id === b.id); return x ? batchProgress(x) : null; };
    dlg.innerHTML = `<div class="sheethd"><h2>Log a measurement</h2><button class="iconbtn" data-close aria-label="Close">${ico("close")}</button></div>
      ${run.map(b => `<button class="pickrow" data-id="${b.id}">${flask(40, "running", prog(b))}<b>${esc(b.name)}</b></button>`).join("")}`;
    document.body.append(dlg);
    dlg.addEventListener("close", () => dlg.remove());
    dlg.onclick = e => {
      const r = e.target.closest("[data-id]");
      if (r || e.target === dlg || e.target.closest("[data-close]")) dlg.close();
      if (r) go(r.dataset.id);
    };
    dlg.showModal();
  }
  document.addEventListener("click", e => { if (e.target.closest("[data-log]")) logMeasurement().catch(fail); });

  // ───────────────────────────────────────── batch analysis
  // Course chart, forecast, measurements (form + table), analysis charts.
  // Every number comes from /api/batches/<id>/analysis (sake/batch.py).
  const COL = () => ({ be: css("--cham"), abv: css("--rh"), t: css("--core"), tgt: css("--batt"),
                       heat: css("--heat"), press: css("--fan-i") });
  const signed = (v, d) => { if (v == null) return "–"; const r = +v.toFixed(d); return (r > 0 ? "+" : r < 0 ? "−" : "") + Math.abs(v).toFixed(d); };
  const WD = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
  const fmtDay = ts => { const d = new Date(ts * 1000); return `${WD[d.getDay()]} ${pad(d.getDate())}.${pad(d.getMonth() + 1)}.`; };
  const fmtWhen = ts => {                            // "Mon 07.12., 14:00" (to the hour)
    const d = new Date(Math.round(ts / 3600) * 3600 * 1000);
    return `${WD[d.getDay()]} ${pad(d.getDate())}.${pad(d.getMonth() + 1)}., ${pad(d.getHours())}:00`; };
  // a 90 % interval around v as "± x", or "−a / +b" when it is clearly lopsided
  const pm = (v, lo, hi, d, unit = "") => {
    if (lo == null) return "";
    if (hi == null) return `−${fx(v - lo, d)}${unit} / no upper limit`;
    const a = v - lo, c = hi - v;
    return Math.abs(a - c) > 0.25 * Math.max(a, c) ? `−${fx(a, d)} / +${fx(c, d)}${unit}` : `± ${fx((a + c) / 2, d)}${unit}`;
  };
  const pmDays = e => {                               // in hours below two days
    if (e.low == null) return "";
    const big = Math.max(e.value - e.low, e.high == null ? 99 : e.high - e.value) >= 2;
    const k = big ? 1 : 24;
    return pm(e.value * k, e.low * k, e.high == null ? null : e.high * k, big ? 1 : 0, big ? " d" : " h");
  };
  const MCOLS_KEY = "fmcff_mcols_hidden", COURSE_KEY = "fmcff_course_hidden";
  const courseHidden = () => { try { return new Set(JSON.parse(localStorage.getItem(COURSE_KEY) || "[]")); } catch (e) { return new Set(); } };
  const courseZoom = {};                              // batch id → zoomed x range, kept across reloads of the view
  document.addEventListener("click", e => {          // close the column picker on a click elsewhere
    document.querySelectorAll("details.colpick[open]").forEach(d => { if (!d.contains(e.target)) d.open = false; });
  });
  let redrawCharts = null;
  window.addEventListener("resize", () => {
    clearTimeout(window._bcT); window._bcT = setTimeout(() => redrawCharts && redrawCharts(), 150);
  });

  function analysisView(root, b) {
    let A = null, ins = null, form = null, ac = null;   // form: {ev} while the form is open

    async function load() {
      [A, ins] = await Promise.all([api("GET", `/api/batches/${b.id}/analysis`),
                                    ins ? ins : api("GET", "/api/brewing/instruments"),
                                    refsCache ? null : loadRefs().catch(() => [])]);
      if (root.isConnected) render();                  // else another page is open by now
    }

    const day = ts => (ts - A.settings.start_ts) / 86400;
    const mday = r => r.moromi_day != null && r.moromi_day >= 1 ? r.moromi_day : null;

    // what a water addition between two measurements did to ΔBé (sake/analysis.py)
    function dilutionText(r) {
      if (r.dilution_be == null) return "Addition with rice since the previous measurement: ΔBé as measured (the rice brings new sugar)";
      const dil = r.delta_be_measured - r.delta_be;
      return `Water since the previous measurement: measured ${fx(r.delta_be_measured, 2)} / day = fermentation ${fx(r.delta_be, 2)}`
        + ` + dilution ${fx(dil, 2)} (Baumé ${r.dilution_be >= 0 ? "−" : "+"}${fx(Math.abs(r.dilution_be), 2)} by the water)`;
    }

    function tipHtml(r) {
      const rate = r.rate === "stall" ? " · stall" : r.rate === "fast" ? " · fast" : "";
      const t = r.temp_mean != null ? `${fx(r.temp_mean, 1)} °C (${fx(r.temp_min, 1)}–${fx(r.temp_max, 1)})`
        : r.data.temp_c != null ? `${fx(r.data.temp_c, 1)} °C` : null;
      const note = r.note ? esc(r.note.length > 60 ? r.note.slice(0, 57) + "…" : r.note) : "";
      return `<div class="t">${fmtDate(r.ts)} · day ${fx(r.day, 1)}${mday(r) ? ` · moromi ${fx(mday(r), 1)}` : ""}</div>
        <div class="trow"><span>Baumé</span><b class="cham">${fx(r.baume, 2)}</b></div>
        <div class="trow"><span>ABV${r.abv != null && r.abv_by !== "brix_sg" ? ` (${esc(wayLabel(ins, "abv", r.abv_by, r.abv_name))})` : ""}</span><b class="rh">${r.abv == null ? "–" : fx(r.abv, 1) + " %"}</b></div>
        ${r.abv_alt != null ? `<div class="trow"><span>${esc(wayLabel(ins, "abv", r.abv_alt_by, r.abv_name))}</span><b>${fx(r.abv_alt, 1)} %</b></div>` : ""}
        ${["density", "abv"].filter(k => (r.method_change || {})[k]).map(k => `<div class="t warnc">⇄ ${k === "abv" ? "ABV" : "Density"}: ${esc(r.method_change[k].from_label)} → ${esc(r.method_change[k].to_label)}</div>`).join("")}
        ${r.ref && r.ref.baume ? `<div class="trow"><span>Reference Bé</span><b class="${refCls(r.ref.baume)}">${fx(r.ref.baume.ref, 2)} ± ${fx(r.ref.baume.sd, 2)}</b></div>` : ""}
        ${r.ref && r.ref.abv ? `<div class="trow"><span>Reference ABV</span><b class="${refCls(r.ref.abv)}">${fx(r.ref.abv.ref, 1)} ± ${fx(r.ref.abv.sd, 1)} %</b></div>` : ""}
        ${r.ref && r.ref.ahead_days != null ? `<div class="trow"><span>vs reference</span><b>${aheadText(r.ref.ahead_days)}</b></div>` : ""}
        ${r.delta_be != null ? `<div class="trow"><span>ΔBé / day${r.dilution_be != null ? " (fermentation)" : ""}</span><b>${fx(r.delta_be, 2)}${rate}</b></div>` : ""}
        ${r.diluted ? `<div class="t">${ico("water")} ${esc(dilutionText(r))}</div>` : ""}
        ${r.baume_now != null ? `<div class="trow"><span>At today's water</span><b class="cham">Bé ${fx(r.baume_now, 2)}${r.abv_now != null ? ` · ${fx(r.abv_now, 1)} %` : ""}</b></div>` : ""}
        ${t ? `<div class="trow"><span>Temp</span><b class="core">${t}</b></div>` : ""}
        ${r.excluded ? '<div class="t">excluded</div>' : ""}${note ? `<div class="t">${note}</div>` : ""}`;
    }

    // ── forecast tiles (first: where the moromi stands)
    const forecastHelp = () => {
      const f = A.forecast, dc = f.decay, n = dc ? dc.n : f.linear ? f.linear.n : 0;
      const E = f.end;
      return (E.criterion === "done"
        ? `When the fermentation is done — the forecast drop of Baumé falls below ${fx(E.done_below, 2)} °Bé per day (decay model) — and the Baumé and ABV it will have then. `
        : "When Baumé reaches the target (from the target SMV) and the ABV it will have then. ")
        + (n ? `Based on ${n} measurements since day ${fx(dc ? dc.first_day : f.from_day, 1)}` : `Uses the measurements from moromi day ${fx(f.from_mday, 0)} (plan) on`)
        + "; excluded ones are left out. ± is the 90 % confidence interval: with 90 % probability the value lies in this range. "
        + "Final Baumé: where Baumé levels out if the moromi is left to ferment (decay model, which follows a slowing fermentation). The grey dotted line in the course chart is the straight line of the spreadsheet; it tends to call the end too early. "
        + "Moromi day: days since the Moto (day 0, as the Day column) and since the Hatsuzoe (day 0) — logged additions, else the plan. "
        + "After an addition of water alone, earlier measurements are converted to the water now (SG − 1 shrinks with the total water), so the forecast speaks of the batch as it is; ΔBé counts the fermentation only.";
    };

    function forecastHtml() {
      const f = A.forecast, s0 = A.settings.start_ts;
      const tile = (lbl, val, sub) => `<div class="stat"><div class="lbl">${lbl}</div><div class="val">${val}</div><div class="sub">${sub}</div></div>`;
      const tiles = [];
      const ref = b.finished || Date.now() / 1000, m = A.moromi;
      if (ref >= s0) {
        const days = ts => Math.floor((ref - ts) / 86400);
        const h = m.hatsu && ref >= m.hatsu.ts ? m.hatsu : null;
        tiles.push(`<div class="stat"><div class="lbl">Moromi day</div>
          ${h ? `<div class="val">${days(h.ts)} <small>since ${esc(h.name)}${h.planned ? " (plan)" : ""}</small></div>` : ""}
          <div class="${h ? "val2" : "val"}">${days(s0)} <small>since ${esc(A.stages[0] ? A.stages[0].name : "start")}</small></div></div>`);
      }
      const R = A.reference;
      if (R) {
        const L = R.last, c = L && L.cmp, lv = c ? [c.baume, c.abv].filter(Boolean).map(j => j.level) : [];
        const cls = lv.includes("out") ? "bad" : lv.includes("near") ? "warnc" : "";
        const parts = c ? [c.baume && `Bé ${fx(L.baume, 2)} vs ${fx(c.baume.ref, 2)} ± ${fx(c.baume.sd, 2)}`,
                           c.abv && `ABV ${fx(L.abv, 1)} vs ${fx(c.abv.ref, 1)} ± ${fx(c.abv.sd, 1)} %`].filter(Boolean) : [];
        const val = !L ? "–" : c && c.ahead_days != null ? aheadText(c.ahead_days) : c ? "–" : "outside";
        const sub = !L ? "no measurement in the moromi yet" : parts.length ? parts.join(" · ")
          : c ? "Baumé outside the reference's range"
          : R.span ? `the reference covers moromi days ${fx(R.span[0], 0)}–${fx(R.span[1], 0)}` : "the reference has no points yet";
        tiles.push(`<div class="stat"><div class="lbl">Reference · ${esc(R.name)}</div><div class="val ${cls}">${val}</div>
          <div class="sub">${sub}${L ? ` · moromi day ${fx(L.mday, 1)}` : ""}</div></div>`);
      }
      const E = f.end, done = E.criterion === "done", lbl = done ? "Fermentation done" : "Target reached";
      tiles.push(done ? tile("End", `ΔBé &lt; ${fx(E.done_below, 2)}`, "°Bé per day: the fermentation is done")
        : tile("Target", `Bé ${fx(f.target_be, 2)}`, `SMV ${signed(-10 * f.target_be, 1)} · ABV ${fx(f.target_abv, 1)} %`));
      const dc = f.decay, pr = A.yield.pressed;
      if (pr) {
        tiles.push(tile(`${esc(endName(b.plan))} · logged`, fmtWhen(pr.ts), `day ${fx((pr.ts - s0) / 86400, 1)} · ${fx(pr.volume_l, 2)} L`));
      } else if (E.day) {
        tiles.push(tile(lbl, fmtWhen(s0 + E.day.value * 86400), pmDays(E.day)));
      } else if (dc && !done) {
        tiles.push(tile(lbl, "not at this pace", "Baumé levels out above the target"));
      } else {
        tiles.push(tile(lbl, "–", `needs 3 measurements from moromi day ${fx(f.from_mday, 0)} with a slowing drop`));
      }
      if (done && E.be != null) tiles.push(tile("Baumé at the end", `Bé ${fx(E.be, 2)}`, `SMV ${signed(-10 * E.be, 1)} · decay model`));
      if (dc) tiles.push(tile("Final Baumé", `Bé ${fx(dc.floor_be, 2)}`,
        `${pm(dc.floor_be, dc.floor_low, dc.floor_high, 2)} · SMV ${signed(-10 * dc.floor_be, 1)}`));
      if (E.abv) {
        const e = E.abv;
        tiles.push(tile(done ? "ABV at the end" : "ABV at the target", `${fx(e.value, 1)} %`, `A/B line · ${pm(e.value, e.low, e.high, 1, " %")}`));
      }
      return `<div class="stats fc">${tiles.join("")}</div>`
        + (f.converted ? `<p class="hint">${ico("water")} Water was added: the forecast uses the measurements converted to the water in the
            batch now, as if it had been in from the start (the light dots in the course chart).</p>` : "");
    }

    // ── measurement table (oldest first, notes in between). Columns left of the
    // line are what was entered, right of it what is computed; any can be hidden.
    const MCOLS = [
      { k: "day", h: "Day [d]", t: "Days since the start (Moto = day 0)", c: r => fx(r.day, 1) },
      { k: "mday", h: "M-day [d]", t: "Moromi day as in the spreadsheet: Tomezoe = day 1 (logged, else planned); basis of BMD",
        c: r => mday(r) ? fx(mday(r), 1) : "–" },
      { k: "brix", h: "Brix [°Bx]", c: r => fx(r.data.brix, 1) },
      { k: "empty", h: "Flask [g]", t: "Pycnometer, empty", c: r => g3(r.data.flask_empty_g) || "–" },
      { k: "water", h: "+ Water [g]", t: "Pycnometer filled with water", c: r => g3(r.data.flask_water_g) || "–" },
      { k: "sample", h: "+ Sample [g]", t: "Pycnometer filled with the sample", c: r => g3(r.data.flask_sample_g) || "–" },
      { k: "dby", h: "Density by", t: "How the density was measured", c: r => esc(wayLabel(ins, "density", r.density_by)) },
      { k: "aby", h: "ABV from", t: "Where the ABV comes from: Brix + SG, or measured directly",
        c: r => esc(wayLabel(ins, "abv", r.abv_by, r.abv_name)) + (r.data.abv_factor ? ` <span class="dim">×${fx(r.data.abv_factor, 1)}</span>` : "") },
      { k: "acid", h: "Acidity", t: "Acidity as san-do (ml of 0.1 N NaOH per 10 ml)", c: r => fx(r.data.acidity, 2) },
      { k: "amino", h: "Amino", t: "Amino acidity as amino-san-do (formol titration, ml of 0.1 N NaOH per 10 ml)", c: r => fx(r.data.amino, 2) },
      { k: "sg", h: "SG", t: "Specific gravity: measured, or from the pycnometer weights", c: r => r.sg == null ? "–" : r.sg.toFixed(4) },
      { k: "baume", h: "Baumé [°Bé]", out: true, c: r => `<b>${fx(r.baume, 2)}</b>`,
        cls: r => refCls(r.ref && r.ref.baume), tip: r => refTip(r.ref && r.ref.baume, 2) },
      { k: "smv", h: "SMV", t: "Sake meter value (nihonshu-do)", c: r => fx(r.smv, 1) },
      { k: "abv", h: "ABV [%]", c: r => `<b>${fx(r.abv, 1)}</b>${(r.method_change || {}).abv ? ' <span class="warnc">⇄</span>' : ""}`,
        cls: r => refCls(r.ref && r.ref.abv),
        tip: r => [r.abv != null ? wayLabel(ins, "abv", r.abv_by, r.abv_name) : "", refTip(r.ref && r.ref.abv, 1, " %"),
                   (r.method_change || {}).abv ? changeText(r.method_change.abv) : ""].filter(Boolean).join(" · ") },
      { k: "aalt", h: "ABV other way [%]", t: "The other ABV of the measurement, a comparison (measured directly, or from Brix + SG)",
        tip: r => r.abv_alt != null ? wayLabel(ins, "abv", r.abv_alt_by, r.abv_name) : "", c: r => fx(r.abv_alt, 1) },
      { k: "refd", h: "vs ref [d]", ref: true, t: "Days ahead (+) or behind (−) the reference course: the moromi day on which the reference has this Baumé, minus this one",
        c: r => r.ref && r.ref.ahead_days != null ? (Math.abs(r.ref.ahead_days) < 0.05 ? "0.0" : signed(r.ref.ahead_days, 1)) : "–" },
      { k: "dbe", h: "ΔBé [°Bé/d]", t: "Baumé drop per day by fermentation since the previous measurement; after a water addition without the part of the dilution (marked with a drop)",
        cls: r => r.rate === "stall" ? "bad" : r.rate === "fast" ? "warnc" : "",
        c: r => `${fx(r.delta_be, 2)}${r.stall_suspected ? " ⚠" : ""}${r.diluted ? ` <span title="${esc(dilutionText(r))}">${ico("water")}</span>` : ""}`
          + ((r.method_change || {}).density ? ` <span class="warnc" title="${esc(changeText(r.method_change.density) + " No stall / fast warning from this step.")}">⇄</span>` : "") },
      { k: "temp", h: "Temp [°C]", t: "Moromi temperature: tracker mean since the previous measurement, else the value entered",
        tip: r => r.temp_mean != null ? `${fx(r.temp_min, 1)} – ${fx(r.temp_max, 1)} °C` : "",
        c: r => fx(r.temp_mean != null ? r.temp_mean : r.data.temp_c, 1) },
      { k: "extract", h: "Extract [g/100 ml]", c: r => fx(r.extract, 2) },
      { k: "oe", h: "Orig. ext. [°P]", t: "Original extract", c: r => fx(r.orig_extract, 1) },
      { k: "dis", h: "Dissol. [kg/kg]", t: "Dissolved kg per kg rice (with additions marked as grain)", c: r => fx(r.dissolution, 3) },
      { k: "mol", h: "Molality [mol/kg]", t: "Estimate; yellow above the caution limit, red at the yeast's limit (Settings)",
        cls: r => r.molality == null ? "" : A.limits.molality_limit && r.molality >= A.limits.molality_limit ? "bad"
          : A.limits.molality_warn && r.molality >= A.limits.molality_warn ? "warnc" : "",
        c: r => fx(r.molality, 2) },
      { k: "bmd", h: "BMD [°Bé·d]", t: "Baumé × moromi day", c: r => fx(r.bmd, 1) },
    ];
    const MCOLS_HIDDEN = ["empty", "water", "sample", "dby", "aby", "aalt"];   // pycnometer weights, ways: hidden unless chosen
    const hiddenCols = () => {
      try {
        const v = localStorage.getItem(MCOLS_KEY), s = new Set(v == null ? MCOLS_HIDDEN : JSON.parse(v));
        if (v != null && !localStorage.getItem(MCOLS_KEY + ".ways")) {      // columns added later start hidden
          ["dby", "aby", "aalt"].forEach(k => s.add(k));
          localStorage.setItem(MCOLS_KEY, JSON.stringify([...s])); localStorage.setItem(MCOLS_KEY + ".ways", "1");
        }
        return s;
      } catch (e) { return new Set(MCOLS_HIDDEN); }
    };

    function tableHtml() {
      const items = A.rows.map(r => ({ ts: r.ts, r })).concat(A.notes.map(n => ({ ts: n.ts, n })))
        .sort((a, b2) => a.ts - b2.ts);
      if (!items.length) return '<p class="hint">No measurements yet.</p>';
      const hid = hiddenCols(), cols = MCOLS.filter(c => !hid.has(c.k) && (!c.ref || A.reference));
      const sep = cols.find(c => c.out || MCOLS.indexOf(c) > MCOLS.findIndex(x => x.out));
      const th = c => `<th${c === sep ? ' class="sep"' : ""}${c.t ? ` title="${esc(c.t)}"` : ""}>${c.h}</th>`;
      return `<div class="tablewrap"><table class="list mtable">
        <thead><tr><th>Time</th><th class="ncol" title="Notes (hover to read, click to edit)"></th>${cols.map(th).join("")}</tr></thead>
        <tbody>${items.map(({ r, n }) => {
          if (n) return `<tr data-note="${n.id}" class="noterow"><td>${fmtDate(n.ts)}</td><td class="ncol">${ico("note")}</td>
            <td colspan="${cols.length}" class="nm">${esc(n.note)}</td></tr>`;
          return `<tr data-ev="${r.id}"${r.excluded ? ' class="excl" title="excluded from ΔBé and forecast"' : ""}>
            <td>${fmtDate(r.ts)}</td><td class="ncol"${r.note ? ` title="${esc(r.note)}"` : ""}>${r.note ? ico("note") : ""}</td>
            ${cols.map(c => {
              const cl = [c === sep ? "sep" : "", c.cls ? c.cls(r) : ""].filter(Boolean).join(" ");
              const tip = c.tip ? c.tip(r) : "";
              return `<td${cl ? ` class="${cl}"` : ""}${tip ? ` title="${esc(tip)}"` : ""}>${c.c(r)}</td>`;
            }).join("")}</tr>`;
        }).join("")}</tbody></table></div>`;
    }

    function colPicker() {
      const hid = hiddenCols();
      return `<details class="colpick"><summary>Columns</summary><div class="colmenu">
        ${MCOLS.filter(c => !c.ref || A.reference).map(c => `<label class="chk"><input type="checkbox" data-col="${c.k}"${hid.has(c.k) ? "" : " checked"}> ${c.h}</label>`).join("")}
        </div></details>`;
    }

    // calibration and warning limits of this batch (sake/batch.py BATCH_SETTINGS, limits())
    const LIMITS = LIMIT_FIELDS;
    function settingsBox() {
      const st = b.settings, L = A.limits, E = A.forecast.end;
      const inp = (id, v, step) => `<input type="number" step="${step}" id="${id}" value="${v}">`;
      return `<details class="bset calib"><summary>Settings</summary>
        <div class="mgroups">
          <div class="mgroup"><h3>Calibration</h3>
            <label>Brix offset [°Bx] (added to each reading)${inp("cBrixOff", st.brix_offset, "0.1")}</label>
            <label>ABV offset [%] (added to the result)${inp("cAbvOff", st.abv_offset, "0.1")}</label>
            ${A.abv_check ? `<div class="sub">${A.abv_check.n} measurement${A.abv_check.n === 1 ? "" : "s"} with ABV measured and from Brix + SG:
              measured ${A.abv_check.diff >= 0 ? "+" : "−"}${fx(Math.abs(A.abv_check.diff), 2)} % on average.
              ${A.abv_check.offset !== A.abv_check.current ? `<button type="button" class="linkbtn" id="cAbvSug" title="Puts it into the field; Save settings keeps it">Use ABV offset ${fx(A.abv_check.offset, 1)}</button>` : "The offset matches."}</div>` : ""}
            <div class="sub">The offsets act on Brix + SG only, not on an ABV measured directly.</div>
          </div>
          <div class="mgroup"><h3>ΔBé warnings <span class="help" data-tip="${esc(DBE_TIP)}">?</span></h3>
            ${LIMITS.slice(0, 3).map(([k, l, step]) => `<label>${l}${inp("cL_" + k, L[k], step)}</label>`).join("")}
            ${A.reference ? '<div class="sub"><b>Very fast</b> is off while a reference course is chosen.</div>' : ""}
          </div>
          <div class="mgroup"><h3>Molality <span class="help" data-tip="${esc(MOL_TIP)}">?</span></h3>
            ${LIMITS.slice(3).map(([k, l, step]) => `<label>${l}${inp("cL_" + k, L[k], step)}</label>`).join("")}
          </div>
          <div class="mgroup"><h3>End of the fermentation <span class="help" data-tip="${esc(COURSE_SUB)}">?</span></h3>
            <label>Ends when<select id="cEndCrit">${endCritOpts(E.criterion)}</select></label>
            <label>Done below [°Bé/day]${inp("cDoneBelow", E.done_below, "0.01")}</label>
            <label class="chk"><input type="checkbox" id="cFollows"${E.follows ? " checked" : ""}> ${esc(endName(b.plan))} follows the forecast</label>
          </div>
        </div>
        <div class="btns need-write"><button id="cSave" class="go">Save settings</button><button id="cDefaults" title="Warning limits and end of the fermentation as this batch's plan brought them from its template">Template values</button></div>
      </details>`;
    }

    function render() {
      const has = A.rows.length > 0;
      root.innerHTML = `
        <div class="problems"${A.warnings.length ? "" : " hidden"}>${A.warnings.map(w => "⚠ " + esc(w)).join("<br>")}</div>
        <div id="lotBox" data-tab="rice"></div>
        <div id="kojiBox" data-tab="rice"></div>
        <div id="addBox" data-tab="stages"></div>
        <div id="schedBox" data-tab="stages"></div>
        <div id="finBox" data-tab="stages"></div>
        <section class="card" id="measCard" data-tab="moromi">
          <div class="card-head"><div class="htitle"><h2>Measurements</h2>
            <span class="help" data-tip="${esc(WAYS_HELP)}">?</span></div>
            <div class="headbtns">${colPicker()}<button id="mAdd" class="${b.status === "running" ? "" : "go "}need-doc">+ Measurement</button><button id="nAdd" class="need-doc">+ Note</button></div></div>
          ${settingsBox()}
          <div id="mForm"></div>
          <div id="mTable">${tableHtml()}</div>
        </section>
        <section class="card" data-tab="moromi">
          <div class="card-head"><div class="htitle"><h2>Course</h2>
            <span class="help" data-tip="Days since the start (day 0). Solid lines: logged additions; dashed: stages not logged yet and the pressing day (forecast once the target date is known, else the plan). Blue dashed: forecast (decay model); grey dotted: straight line as in the spreadsheet. The shaded range is the 90 % confidence interval for reaching the target Baumé. With a reference course: its bands (±1 SD darker, ±2 SD lighter) around a dotted centre line, Baumé and ABV in their colours. Zoom: drag across the chart (touch: pinch, trackpad: pinch); swipe sideways to move; double-click or Reset zoom shows everything. Tick the legend entries to show or hide parts. Amber dashed with ⇄: measured another way from there on; values on either side may not be comparable.">?</span></div>
            <div class="headbtns"><label class="refpick">Reference <select id="refSel">${refOptions(refsCache || [], b.plan.reference)}</select></label>
              ${A.reference ? `<a class="btnlink" href="#references/${A.reference.id}" title="Open the reference course">↗</a>` : ""}</div></div>
          ${has || A.temps.length ? `<div class="chart-wrap"><canvas id="cTime"></canvas><div class="tip" id="tTime" hidden></div></div>
          <div class="legend">${legend()}</div>` : ""}
        </section>
        <section class="card" data-tab="moromi">
          <div class="card-head"><div class="htitle"><h2>Forecast</h2>
            <span class="help" data-tip="${esc(forecastHelp())}">?</span></div></div>
          ${forecastHtml()}
        </section>
        ${has ? `<section class="card" data-tab="moromi"><div class="card-head"><h2>Analysis</h2></div>
          <div class="chartgrid">${[["cAB", "A/B line · Baumé over ABV"], ["cBMD", "BMD · Baumé × moromi day"],
            ["cDis", `Dissolution · per kg ${A.settings.grain_kg > 0 ? "rice + grain" : "rice"}`], ["cMol", "Molality (estimate)"]].map(([id, t]) =>
            `<div><div class="ctitle">${t}</div><div class="chart-wrap"><canvas id="${id}"></canvas><div class="tip" id="${id}T" hidden></div></div></div>`).join("")}
          </div>${A.reference ? `<p class="hint">Dotted: the reference course "${esc(A.reference.name)}"; BMD with ±1 / ±2 SD.</p>` : ""}</section>` : ""}
        <div id="yieldBox" data-tab="product"></div>
        <div id="anaBox" data-tab="product"></div>
        <div id="tasteBox" data-tab="product"></div>
        <div id="costBox" data-tab="costs"></div>`;
      if (!CAN("write")) root.querySelectorAll(".calib input, .calib select, #refSel").forEach(el => { el.disabled = true; });
      ac = additionsCard($("addBox"), b, A, load);
      yieldCard($("yieldBox"), b, A);
      const fc = finishCard($("finBox"), b, A, load);
      sakeAnalysesCard($("anaBox"), b, A, ins, load);
      tastingsCard($("tasteBox"), A.tastings, {
        save: (body, ev) => ev.id == null ? api("POST", `/api/batches/${b.id}/events`, body)
          : api("PUT", `/api/batches/${b.id}/events/${ev.id}`, body, ev.updated),
        del: id => api("DELETE", `/api/batches/${b.id}/events/${id}`) }, load);
      costsCard($("costBox"), b, () => A, load);
      // a task with an action: its form (addition of the stage, pressing, dilution, step), naming the task
      const logTask = t => t.action === "addition" ? ac.open(t.anchor, t.id, addOf(t))
        : fc.open({ kind: t.action.startsWith("step:") ? "step" : t.action, task: t.id,
                    data: t.action.startsWith("step:") ? { step: t.action.slice(5) } : undefined });
      scheduleCard($("schedBox"), b, () => ({ ...A.forecast.press, follows: A.forecast.end.follows }), logTask).load().catch(pageFail(fail));
      lotsCard($("lotBox"), b, ins, () => A.lots, load).render();
      kojiCard($("kojiBox"), b, () => A.lots, load).load().catch(pageFail(fail));
      $("refSel").onchange = async () => {
        const v = $("refSel").value;
        try {
          const nb = await api("PUT", `/api/batches/${b.id}/reference`, { reference: v === "" ? null : +v }, b.rev);
          b.plan = nb.plan; b.rev = nb.rev;
          await load();
        } catch (e) { fail(e); }
      };
      $("mAdd").onclick = () => openForm(null);
      $("nAdd").onclick = () => openForm({ kind: "note" });
      wireTable();
      root.querySelectorAll("[data-col]").forEach(cb => cb.onchange = () => {
        const hid = hiddenCols();
        if (cb.checked) hid.delete(cb.dataset.col); else hid.add(cb.dataset.col);
        localStorage.setItem(MCOLS_KEY, JSON.stringify([...hid]));
        $("mTable").innerHTML = tableHtml();
        wireTable();
      });
      if ($("cAbvSug")) $("cAbvSug").onclick = () => { $("cAbvOff").value = A.abv_check.offset; $("cAbvOff").focus(); };
      $("cSave").onclick = async () => {
        const settings = { brix_offset: $("cBrixOff").value, abv_offset: $("cAbvOff").value };
        LIMITS.forEach(([k]) => { settings[k] = $("cL_" + k).value; });
        Object.assign(settings, { end_criterion: $("cEndCrit").value, done_below: $("cDoneBelow").value,
                                  end_follows_forecast: $("cFollows").checked });
        try {
          const nb = await api("PUT", "/api/batches/" + b.id, { settings }, b.rev);
          b.settings = nb.settings; b.rev = nb.rev;
          setDirty(false);
          await load();
        } catch (e) { fail(e); }
      };
      $("cDefaults").onclick = () => {
        LIMITS.forEach(([k]) => { $("cL_" + k).value = A.limit_defaults[k]; });
        const cd = A.course_defaults;
        $("cEndCrit").value = cd.end_criterion; $("cDoneBelow").value = cd.done_below; $("cFollows").checked = cd.end_follows_forecast;
        setDirty(true);
      };
      root.querySelectorAll("details.calib input, details.calib select").forEach(el => {
        el.addEventListener("input", () => setDirty(true)); el.addEventListener("change", () => setDirty(true)); });
      const charts = [];
      if (has || A.temps.length) charts.push(courseChart());
      if (has) charts.push(...smallCharts());
      redrawCharts = () => { if (document.body.contains(root)) charts.forEach(c => c.redraw()); };
      if (form) openForm(form.ev);
    }

    function wireTable() {
      root.querySelectorAll("tr[data-ev]").forEach(tr => tr.onclick = () =>
        openForm({ kind: "measurement", ...A.rows.find(r => r.id === +tr.dataset.ev) }));
      root.querySelectorAll("tr[data-note]").forEach(tr => tr.onclick = () =>
        openForm({ kind: "note", ...A.notes.find(n => n.id === +tr.dataset.note) }));
    }

    // legend entries switch parts of the course chart on and off (remembered per browser)
    const courseGroups = () => {
      const c = COL();
      return [["be", c.be, "Baumé", "dot"], ["abv", c.abv, "ABV [%]", "dot"], ["tgt", c.tgt, "target", "dash"],
              ["fc", c.be, "forecast", "dash"], ["lin", css("--dim"), "straight line", "dash"],
              ...(A.reference ? [["refbe", alpha(c.be, 0.3), "reference Baumé ± SD", "band"],
                                 ["refabv", alpha(c.abv, 0.3), "reference ABV ± SD", "band"]] : []),
              ...(A.forecast.converted ? [["conv", alpha(c.be, 0.7), "Baumé at today's water", "dot"]] : []),
              ["marks", rgbaV("--fg-rgb", .6), "stages", "line"], ["dbe", css("--pt"), "ΔBé", "band"],
              ["temp", c.t, "temperature", "line"]];
    };
    function legend() {
      const hid = courseHidden();
      return courseGroups().map(([k, color, label, kind]) =>
        `<label class="lgt lgi ${kind}${hid.has(k) ? " off" : ""}"><input type="checkbox" data-cg="${k}"${hid.has(k) ? "" : " checked"}><i style="--c:${color}"></i>${label}</label>`).join("")
        + '<span class="lgi">○ excluded</span>';
    }

    // ── course: Baumé/ABV, ΔBé, temperature on one time axis
    function courseChart() {
      const spec = courseSpec();
      const chart = miniChart($("cTime"), $("tTime"), spec);
      root.querySelectorAll("[data-cg]").forEach(cb => cb.onchange = () => {
        const hid = courseHidden();
        if (cb.checked) hid.delete(cb.dataset.cg); else hid.add(cb.dataset.cg);
        localStorage.setItem(COURSE_KEY, JSON.stringify([...hid]));
        cb.parentElement.classList.toggle("off", !cb.checked);
        chart.setSpec(courseSpec());
      });
      return chart;
    }

    function courseSpec() {
      const c = COL(), f = A.forecast, s = A.settings, rows = A.rows, hid = courseHidden(), on = k => !hid.has(k);
      const valid = rows.filter(r => !r.excluded && r.baume != null);
      const now = b.status === "running" ? day(Date.now() / 1000) : null;
      const xmax = Math.ceil(Math.max(A.x_end, now != null ? now + 0.5 : 0, ...rows.map(r => r.day + 0.5)));
      const temps = A.temps.map(([t, v]) => [day(t), v]);
      const curves = f.curves;
      const rp = A.reference ? A.reference.points.filter(p => p.day != null && p.day <= xmax) : [];
      const beR = miniChart.range((on("be") ? rows.map(r => r.baume) : []).concat(on("conv") ? rows.map(r => r.baume_now) : [], on("tgt") ? [f.target_be] : [],
        on("fc") ? (curves.decay || []).map(p => p[1]) : [], on("lin") ? (curves.linear || []).map(p => p[1]) : [],
        on("refbe") ? rp.filter(p => p.baume != null).flatMap(p => [p.baume - p.baume_sd, p.baume + p.baume_sd]) : []), 0.08, 2) || [-2, 8];
      const abvMax = Math.ceil(Math.max(f.target_abv, ...rows.map(r => r.abv ?? 0),
        ...(on("refabv") ? rp.filter(p => p.abv != null).map(p => p.abv + p.abv_sd) : [])) + 1);
      const dR = on("dbe") && miniChart.range(rows.map(r => r.delta_be).concat(rows.map(r => r.delta_be_measured), [0, s.fast_above].filter(v => v != null)), 0.12, 0.6);
      const tR = on("temp") && miniChart.range(temps.map(p => p[1]).concat(rows.map(r => r.data.temp_c)), 0.12, 2);
      const end = f.end.day ? f.end.day : f.end.criterion === "target" && f.linear && f.linear.end_day ? f.linear.end_day : null;
      const panels = [{
        weight: 3,
        y: { min: beR[0], max: beR[1], fmt: v => v.toFixed(1), color: c.be, label: "Baumé [°Bé]" },
        y2: { min: 0, max: abvMax, fmt: v => v.toFixed(0), color: c.abv, label: "ABV [%]" },
        layers: [
          on("fc") && end && end.low != null && { type: "vband", x0: end.low, x1: end.high ?? xmax, color: rgbaV("--accent-rgb", .12) },
          ...(on("refabv") ? refLayers(rp, "day", "abv", c.abv, "y2") : []),
          ...(on("refbe") ? refLayers(rp, "day", "baume", c.be, "y") : []),
          on("tgt") && { type: "hline", y: f.target_be, color: c.tgt, dash: [5, 4], label: `target ${fx(f.target_be, 2)}` },
          on("lin") && curves.linear && { type: "line", pts: curves.linear, color: rgbaV("--dim-rgb", .75), dash: [2, 4], width: 1.4 },
          on("fc") && curves.decay && { type: "line", pts: curves.decay, color: c.be, dash: [6, 4], width: 1.4 },
          // measured → converted to today's water: dashed drop line and a light dot
          on("conv") && f.converted && { type: "line", pts: rows.filter(r => r.baume_now != null && !r.excluded)
            .flatMap(r => [[r.day, r.baume], [r.day, r.baume_now], [r.day, null]]), color: alpha(c.be, 0.7), dash: [2, 3], width: 1.2 },
          on("conv") && f.converted && { type: "points", pts: rows.filter(r => r.baume_now != null && !r.excluded).map(r => [r.day, r.baume_now]), color: alpha(c.be, 0.7), r: 3 },
          on("be") && { type: "line", pts: valid.map(r => [r.day, r.baume]), color: c.be },
          on("be") && { type: "points", pts: rows.filter(r => r.baume != null).map(r => [r.day, r.baume, { hollow: r.excluded }]), color: c.be },
          on("abv") && { type: "line", axis: "y2", pts: valid.filter(r => r.abv != null).map(r => [r.day, r.abv]), color: c.abv },
          on("abv") && { type: "points", axis: "y2", pts: rows.filter(r => r.abv != null).map(r => [r.day, r.abv, { hollow: r.excluded }]), color: c.abv },
        ].filter(Boolean),
      }];
      if (dR) panels.push({
        weight: 1, title: "ΔBé [°Bé/d]",
        y: { min: Math.min(dR[0], 0), max: dR[1], fmt: v => v.toFixed(1) },
        layers: [
          { type: "hline", y: s.stall_below, color: rgbaV("--bad-rgb", .55), dash: [3, 3] },
          s.fast_above != null && { type: "hline", y: s.fast_above, color: rgbaV("--heat-rgb", .55), dash: [3, 3] },
          { type: "bars", w: 1, pts: rows.filter(r => r.delta_be != null).map(r => [r.day, r.delta_be,
            r.excluded ? css("--grid2") : r.diluted && r.dilution_be == null ? css("--cham") : r.rate === "stall" ? css("--bad-fg") : r.rate === "fast" ? c.heat : css("--pt")]) },
          // on top: the part of a water addition (dilution), light blue
          { type: "bars", w: 1, pts: rows.filter(r => r.dilution_be != null && !r.excluded).map(r => [r.day, r.delta_be_measured, rgbaV("--accent-rgb", .5), r.delta_be]) },
        ].filter(Boolean),
      });
      if (tR) panels.push({
        weight: 1.3, title: A.temp_source === "tracker" ? `Temperature [°C] · ${b.settings.tracker}` : "Temperature [°C]",
        y: { min: tR[0], max: tR[1], fmt: v => v.toFixed(1), color: c.t },
        layers: [
          { type: "line", pts: temps, color: c.t, width: 1.4 },
          { type: "points", pts: rows.filter(r => r.data.temp_c != null).map(r => [r.day, r.data.temp_c]), color: c.t, r: 2.6 },
        ],
      });
      // logged additions as solid lines, stages not logged yet at their planned day
      const logged = new Map();
      A.additions.forEach(a => { if (!logged.has(a.stage)) logged.set(a.stage, a.day); });
      const markers = !on("marks") ? [] : A.stages.filter(st => !st.step || logged.has(st.name)).map(st => logged.has(st.name)
        ? { x: logged.get(st.name), label: st.name, color: rgbaV("--fg-rgb", .5), dash: [1, 0] }
        : { x: st.day, label: st.name + " (plan)" });
      if (on("marks")) {
        A.plan_vs_actual.other.forEach(a => markers.push({ x: a.day, label: a.stage, color: rgbaV("--accent-rgb", .75), dash: [1, 0] }));
        if (f.press.day != null) markers.push({ x: f.press.day, label: `${endName(b.plan).toLowerCase()} (${f.press.source})`,
          color: c.press, dash: f.press.source === "logged" ? [1, 0] : undefined });
      }
      if (now != null) markers.push({ x: now, label: "now", color: rgbaV("--fg-rgb", .6), dash: [1, 0] });
      rows.filter(r => r.method_change && !r.excluded).forEach(r => markers.push({ x: r.day, color: css("--warn-fg"), dash: [5, 3],
        label: "⇄ " + ["density", "abv"].filter(k => r.method_change[k]).map(k => `${k === "abv" ? "ABV" : "density"}: ${r.method_change[k].to_label}`).join(", ") }));
      const hover = rows.map(r => ({ x: r.day, html: tipHtml(r), prio: true }));
      const step = Math.max(1, Math.floor(temps.length / 400));
      if (tR) temps.forEach((p, i) => { if (i % step === 0) hover.push({ x: p[0],
        html: `<div class="t">${fmtDate(A.temps[i][0])} · day ${fx(p[0], 1)}</div><div class="trow"><span>Temp</span><b class="core">${fx(p[1], 2)} °C</b></div>` }); });
      return {
        height: 270 + (dR ? 80 : 0) + (tR ? 100 : 0), x: { min: 0, max: xmax, integer: true, label: "Day [d]" }, panels, markers, hover,
        zoom: { min: 0.25, view: courseZoom[b.id], onZoom: v => { courseZoom[b.id] = v; } } };
    }

    // ── A/B line, BMD, dissolution, molality
    function smallCharts() {
      const c = COL(), f = A.forecast, rows = A.rows, out = [];
      // the reference course (sake/batch.py _ref_derived): x / y of its points count for the ranges
      const rp = A.reference ? A.reference.points : [];
      const rx = key => rp.filter(p => p[key] != null).map(p => p.mday);
      const ry = (key, k = 1) => rp.filter(p => p[key] != null).flatMap(p => p[key + "_sd"] != null
        ? [p[key] - k * p[key + "_sd"], p[key] + k * p[key + "_sd"]] : [p[key]]);
      const small = (id, pts, ycfg, extra = {}) => {
        const xs = pts.map(p => p[0]).concat(extra.xs || []), ys = pts.map(p => p[1]).concat(extra.ys || []);
        const xr = miniChart.range(xs, 0.08, extra.xmin || 2), yr = miniChart.range(ys, 0.1, extra.ymin || 0.2);
        if (!xr || !pts.length) { $(id).closest(".chart-wrap").innerHTML = '<p class="hint">No values yet.</p>'; return; }
        out.push(miniChart($(id), $(id + "T"), {
          height: 230, x: { min: xr[0], max: xr[1], integer: !!extra.integer, fmt: extra.xfmt || (v => String(v)), label: extra.xlabel },
          panels: [{ y: { min: yr[0], max: yr[1], fmt: ycfg.fmt, color: ycfg.color, label: ycfg.label }, layers: (extra.layers || []).concat([
            { type: "line", pts: pts.filter(p => !p[2].hollow), color: ycfg.color, width: 1.4 },
            { type: "points", pts, color: ycfg.color }]) }],
          hover: pts.map(p => ({ x: p[0], html: tipHtml(p[3]) })),
        }));
      };
      const ab = rows.filter(r => r.abv != null && r.baume != null).map(r => [r.abv, r.baume, { hollow: r.excluded }, r]);
      const abt = f.end.abv, yEnd = f.end.be ?? f.target_be;      // the ABV at the end (target / done)
      const abRef = rp.filter(p => p.abv != null && p.baume != null).map(p => [p.abv, p.baume]);
      small("cAB", ab, { fmt: v => v.toFixed(1), color: c.be, label: "Baumé [°Bé]" }, {
        xlabel: "ABV [%]", xs: (abt ? [abt.value, abt.low, abt.high].filter(v => v != null) : []).concat(abRef.map(p => p[0])),
        ys: [f.target_be, yEnd].concat(abRef.map(p => p[1])), ymin: 2,
        layers: [
          abRef.length && { type: "line", pts: abRef, color: alpha(c.be, 0.55), dash: [1, 3], width: 1.2 },
          { type: "hline", y: f.target_be, color: c.tgt, dash: [5, 4] },
          yEnd !== f.target_be && { type: "hline", y: yEnd, color: rgbaV("--accent-rgb", .55), dash: [2, 3], label: "end" },
          abt && abt.low != null && { type: "hband", x0: abt.low, x1: abt.high ?? abt.value + 3, y: yEnd, color: rgbaV("--accent-rgb", .3) },
          f.curves.ab && { type: "line", pts: f.curves.ab, color: rgbaV("--dim-rgb", .75), dash: [2, 4], width: 1.4 },
        ].filter(Boolean) });
      const byM = key => rows.filter(r => mday(r) && r[key] != null).map(r => [r.moromi_day, r[key], { hollow: r.excluded }, r]);
      small("cBMD", byM("bmd"), { fmt: v => v.toFixed(0), color: c.be, label: "BMD [°Bé·d]" }, { integer: true, xlabel: "Moromi day [d]", ymin: 5,
        xs: rx("bmd"), ys: ry("bmd"), layers: refLayers(rp, "mday", "bmd", c.be, "y") });
      small("cDis", byM("dissolution"), { fmt: v => v.toFixed(2), color: c.abv, label: "Dissolution [kg/kg]" }, { integer: true, xlabel: "Moromi day [d]", ymin: 0.05,
        xs: rx("dissolution"), ys: ry("dissolution"), layers: refLayers(rp, "mday", "dissolution", c.abv, "y") });
      small("cMol", byM("molality"), { fmt: v => v.toFixed(1), color: c.heat, label: "Molality [mol/kg]" }, {
        integer: true, xlabel: "Moromi day [d]", ymin: 0.3,
        xs: rx("molality"), ys: [A.limits.molality_warn, A.limits.molality_limit].filter(Boolean).concat(ry("molality")),   // 0 = off
        layers: [A.limits.molality_warn && { type: "hline", y: A.limits.molality_warn, color: rgbaV("--heat-rgb", .6), dash: [3, 3], label: "caution" },
                 A.limits.molality_limit && { type: "hline", y: A.limits.molality_limit, color: rgbaV("--bad-rgb", .7), dash: [3, 3], label: "yeast's limit" },
                 ...refLayers(rp, "mday", "molality", c.heat, "y")].filter(Boolean) });
      return out;
    }

    // ── form for a measurement or a note
    const val = id => { const el = $(id); if (!el) return null; const v = el.value.trim().replace(",", "."); return v === "" || isNaN(+v) ? null : +v; };

    function openForm(ev) {
      ev = ev || { kind: "measurement" };
      form = { ev };
      const box = $("mForm");
      const isNew = ev.id == null, note = ev.kind === "note", what = note ? "note" : "measurement";
      const d = ev.data || {}, valid = [...A.rows].reverse().filter(r => !r.excluded);
      const lastFlask = [...A.rows].reverse().find(r => r.data.flask_empty_g != null);
      const lastWay = valid.find(r => r.density_by || r.abv_by);
      const flasks = ins.flasks;
      let empty = d.flask_empty_g, water = d.flask_water_g, flask = d.flask || "";
      if (isNew) {
        const src = lastFlask ? lastFlask.data : flasks[0] ? { flask: flasks[0].name, flask_empty_g: flasks[0].empty_g, flask_water_g: flasks[0].water_g } : {};
        empty = src.flask_empty_g; water = src.flask_water_g; flask = src.flask || "";
      }
      // the readings before (new measurement): shown in the empty fields, − and + start there
      const lv = get => { const r = isNew && valid.find(x => get(x) != null); return r ? get(r) : null; };
      const last = { sg: lv(r => r.sg), baume: lv(r => r.baume), smv: lv(r => r.smv), abv: lv(r => r.data.abv) };
      const w = waysStart(d, lastWay, ins, isNew), titr = titrOf(d, ins);
      const W = note ? null : waysSheet("f", isNew && lastWay && lastWay.data.abv_factor ? { ...d, abv_factor: lastWay.data.abv_factor } : d, w, ins, { flask, empty, water }, last);
      const noteField = `<label class="notes">Note<textarea id="fNote" rows="${note ? 4 : 2}">${esc(ev.note || "")}</textarea></label>`;
      const payload = () => {
        const ts = new Date($("fTs").value).getTime() / 1000;
        if (note) return { ts, kind: "note", note: $("fNote").value };
        const data = { brix: val("fBrix"), temp_c: val("fTemp"), ...waysData("f"), ...acidData("f", titr) };
        return { ts, kind: "measurement", data, note: $("fNote").value, excluded: $("fExcl").checked };
      };
      const sh = sheet(box, {
        title: `${isNew ? "New " + what : what[0].toUpperCase() + what.slice(1)}`, isNew,
        sub: `<span>${esc(b.name)}</span><input type="datetime-local" id="fTs" aria-label="Date and time" value="${localInput(ev.ts || Date.now() / 1000)}">`,
        body: note ? noteField : `${W.density}
          <div class="two">${bigNum("fBrix", "Brix", "°Bx", d.brix, "0.1", lv(r => r.data.brix))}
            ${bigNum("fTemp", "Temperature", "°C", d.temp_c, "0.1", lv(r => r.data.temp_c) ?? (isNew && A.temps.length ? +A.temps[A.temps.length - 1][1].toFixed(1) : null))}</div>
          ${W.abv}${acidsSheet("f", d, titr)}${noteField}
          <label class="chk"><input type="checkbox" id="fExcl"${ev.excluded ? " checked" : ""}> Exclude from ΔBé and forecast</label>`,
        live: note ? "" : `<div class="live" aria-live="polite">${["Baumé", "SMV", "ABV"].map((l, i) => `<div><span class="lbl">${l}</span><b id="fL${i}">–</b></div>`).join("")}</div>
          <div class="preview" id="fPrev"></div>`,
      }, {
        closed: () => { form = null; },
        save: async () => {
          const p = payload();
          if (isNaN(p.ts)) { alert("Pick a date and time."); return false; }
          if (isNew) await api("POST", `/api/batches/${b.id}/events`, p);
          else await api("PUT", `/api/batches/${b.id}/events/${ev.id}`, p, ev.updated);
          return true;
        },
        remove: async () => {
          if (!confirm(note ? "Delete this note?" : `Delete the measurement of ${fmtDate(ev.ts)}?`)) return false;
          await api("DELETE", `/api/batches/${b.id}/events/${ev.id}`);
          return true;
        },
        done: load,
      });
      if (!isNew) lockEntry(sh.dlg, ev.id, what);
      if (note) return;
      let pt = null, pn = 0;
      const preview = () => {
        clearTimeout(pt);
        pt = setTimeout(async () => {
          if (!sh.dlg.isConnected) return;              // closed meanwhile
          const p = payload(), n = ++pn;
          let r = null;
          try { r = await api("POST", `/api/batches/${b.id}/preview`, { ...p, id: ev.id }); } catch (e) { r = null; }
          if (n !== pn || !sh.dlg.isConnected) return;  // typed on: the next answer counts
          const mc = (r && r.method_change) || {}, has = r && (r.sg != null || r.abv != null);
          $("fL0").textContent = has && r.baume != null ? fx(r.baume, 2) : "–";
          $("fL1").textContent = has && r.smv != null ? signed(r.smv, 1) : "–";
          $("fL2").textContent = has && r.abv != null ? fx(r.abv, 1) + " %" : "–";
          $("fPrev").innerHTML = !has ? "" : [
            p.data.density_by !== "sg" && r.sg != null && `SG <b>${r.sg.toFixed(4)}</b>`,
            r.abv != null && (r.abv_by !== "brix_sg" || r.abv_alt != null) && `ABV: ${esc(wayLabel(ins, "abv", r.abv_by, r.abv_name))}${r.abv_alt != null
              ? ` (${esc(wayLabel(ins, "abv", r.abv_alt_by, r.abv_name))} ${fx(r.abv_alt, 1)} %)` : ""}`,
            r.delta_be != null && `ΔBé/day <b class="${r.rate === "stall" ? "bad" : r.rate === "fast" ? "warnc" : ""}">${fx(r.delta_be, 2)}</b>${r.dilution_be != null
              ? ` (fermentation; measured ${fx(r.delta_be_measured, 2)}, water ${fx(r.dilution_be, 2)} Bé)` : ""}`,
            r.ref && r.ref.baume && `reference Bé <b class="${refCls(r.ref.baume)}">${fx(r.ref.baume.ref, 2)} ± ${fx(r.ref.baume.sd, 2)}</b>${r.ref.ahead_days != null ? ` (${aheadText(r.ref.ahead_days)})` : ""}`,
            `day ${fx(r.day, 1)}`].filter(Boolean).join(" · ");
          [["fDWarn", "density"], ["fAWarn", "abv"]].forEach(([id, k]) => { $(id).hidden = !mc[k]; $(id).textContent = mc[k] ? "⇄ " + changeText(mc[k]) : ""; });
        }, 180);
      };
      wireAcids("f", titr); wireWaysSheet("f", ins, preview);
      sh.dlg.addEventListener("input", preview);
      if ($("fTitr")) $("fTitr").onclick = async () => {        // to the titration, back with the acids
        const p = payload();
        let r = null;
        try { r = await api("POST", `/api/batches/${b.id}/preview`, { ...p, id: ev.id }); } catch (e) { r = null; }
        setDirty(false); form = null;
        window.titrationLink({ batch: b.id, name: b.name, event: ev.id ?? null, updated: ev.updated, ts: isNaN(p.ts) ? Date.now() / 1000 : p.ts,
          what: "measurement", body: { ...p, ts: isNaN(p.ts) ? Date.now() / 1000 : p.ts },
          smv: r && r.smv != null ? +r.smv.toFixed(1) : null, abv: r && r.abv != null ? +r.abv.toFixed(1) : null,
          sample: r && r.day != null ? `Moromi day ${fx(r.day, 0)}` : "Moromi", lab_id: d.lab_id || null, back: location.hash.slice(1) });
      };
      preview();
    }

    return { load };
  }

  // ───────────────────────────────────────── inventory lots in the batch forms (inventory_api.py)
  // A rice lot, an extra of an addition or water can name an inventory lot (booked
  // when the event is saved) or an external lot number (nothing booked).
  const INV_KEYS = ["lots", "kin_lots", "kin_g"];     // kept when a lot is saved by a quick weighing
  const invOf = x => Object.fromEntries(INV_KEYS.filter(k => x[k] != null && x[k] !== "" && !(Array.isArray(x[k]) && !x[k].length)).map(k => [k, x[k]]));
  let INV = null;                                      // GET /api/inventory while a form is open; null = load again
  const loadInv = async () => {
    try { INV = await api("GET", "/api/inventory"); } catch (e) { INV = { items: [], categories: [] }; }
    return INV;
  };
  const invQty = (x, u) => `${+Number(x).toFixed(u === "kg" || u === "L" ? 3 : u === "g" ? (Math.abs(x) < 10 ? 2 : 1) : 0)} ${u}`;
  const dmy = s => s ? s.split("-").reverse().join(".") : "";
  // open lots (stock left, not blocked) of the items `want(item)` keeps, first-expired first;
  // items named `first` (or ranked higher by want) on top; `sel` stays even if used up
  function invChoices(want, sel, first) {
    const items = (INV ? INV.items : []).map(it => ({ it, rank: want(it) })).filter(x => x.rank)
      .sort((a, b) => ((b.it.name.toLowerCase() === (first || "").toLowerCase()) - (a.it.name.toLowerCase() === (first || "").toLowerCase()))
        || (b.rank - a.rank) || a.it.name.localeCompare(b.it.name));
    return items.map(({ it }) => ({ it, lots: it.lots.filter(l => (l.stock > 1e-9 && !l.blocked) || l.id === sel)
      .sort((a, b) => (a.best_before || "9999").localeCompare(b.best_before || "9999") || a.received - b.received) }))
      .filter(g => g.lots.length);
  }
  function lotSelect(id, groups, sel, attr = "") {
    return `<select${id ? ` id="${id}"` : ""} ${attr}><option value="">— not from the inventory —</option>${groups.map(g =>
      `<optgroup label="${esc(g.it.name)}">${g.lots.map(l => `<option value="${l.id}"${l.id === sel ? " selected" : ""}>${esc(l.code || "no lot code")} · ${invQty(l.stock, g.it.unit)} left${l.best_before ? " · bb " + dmy(l.best_before) : ""}${l.blocked ? " · blocked" : ""}</option>`).join("")}</optgroup>`).join("")}</select>`;
  }
  const fefoItem = it => { const g = invChoices(x => x.id === it.id ? 1 : 0, null)[0]; return g ? g.lots[0].id : null; };
  const itemOfUid = uid => uid && INV ? INV.items.find(x => x.uid === uid) || null : null;
  // the koji-kin dose (g per kg koji rice) of the item a lot belongs to, else 0
  const kinDose = lid => { const it = lid && INV ? INV.items.find(x => x.lots.some(l => l.id === +lid)) : null;
                           return +((it && it.data) || {}).dose_g_kg || 0; };
  const ADD_CATS = it => !["rice", "water", "pack", "cons", "product"].includes(it.category) ? 1 : 0;   // extras: chemicals, cultures, own
  const WATER = it => it.category === "water" ? 1 : 0;
  // a row of water or packaging: an external lot number only for what is not from an inventory lot
  const REF_TIP = "The lot number of what is not kept in the inventory (books nothing); several lots: one row each";
  const lockRef = row => {
    const sel = row.querySelector("select"), ref = row.querySelector("input.txt");
    if (!sel || !ref) return;
    ref.disabled = !!sel.value;
    if (sel.value) ref.value = "";
  };
  // products a batch makes (inventory category "product"): bottled sake by bottle size, sake kasu
  const sizeName = ml => ml >= 1000 ? `${+(ml / 1000).toFixed(3)} L` : `${+ml} ml`;
  const products = kind => (INV ? INV.items : []).filter(it => it.category === "product" && (!kind || (it.data || {}).kind === kind || !(it.data || {}).kind));
  // the select of the item a bottle size (or the kasu) goes into; "new": the item of newName is made on saving
  function productSelect(attr, kind, sel, newName, size) {
    const its = products(kind).sort((a, b) => ((size && +(b.data || {}).size_ml === +size) - (size && +(a.data || {}).size_ml === +size))
      || a.name.localeCompare(b.name));
    const known = its.some(it => it.name.toLowerCase() === (newName || "").toLowerCase());
    return `<select ${attr}><option value="">— not into the inventory —</option>${its.map(it =>
      `<option value="${it.id}"${it.id === sel ? " selected" : ""}>${esc(it.name)}</option>`).join("")}${newName && !known
      ? `<option value="new"${sel === "new" ? " selected" : ""}>+ new item: ${esc(newName)}</option>` : ""}</select>`;
  }
  const productFor = size => { const it = products("sake").find(x => +(x.data || {}).size_ml === +size); return it ? it.id : ""; };
  // packaging taken at a bottling: rows [{inv_lot | lot_ref, qty}]
  const PACK = it => it.category === "pack" ? 1 : 0;
  function packRows(rows) {
    const row = r => `<div class="wfrow">${lotSelect(null, invChoices(PACK, r.inv_lot), r.inv_lot, "data-plot")}
      <input type="number" step="1" min="0" data-pqty value="${r.qty ?? ""}" placeholder="qty">
      <input class="txt" data-pref maxlength="60" value="${esc(r.lot_ref || "")}" placeholder="or lot no." title="${esc(REF_TIP)}">
      <button class="x" type="button" data-pdel title="Remove">✕</button></div>`;
    return `<div class="wfrows" data-prows>${rows.map(row).join("")}</div>
      <button class="x" type="button" data-padd>+ packaging</button>
      <template data-ptpl>${row({})}</template>`;
  }
  const readPack = box => [...box.querySelectorAll(".wfrow")].map(r => ({
    inv_lot: r.querySelector("[data-plot]").value || null, lot_ref: r.querySelector("[data-pref]").value.trim(),
    qty: r.querySelector("[data-pqty]").value })).filter(r => (r.inv_lot || r.lot_ref) && +r.qty > 0);
  // proposed packaging for bottles [{size_ml, count}]: bottles / jars of that size, one closure and one label per bottle
  function proposePack(bottles) {
    const rows = [], total = bottles.reduce((s, x) => s + (+x.count || 0), 0);
    const first = want => { const g = invChoices(want, null)[0]; return g ? g.lots[0].id : null; };
    const kind = (it, ks) => ks.includes((it.data || {}).kind);
    bottles.filter(x => x.size_ml && x.count).forEach(x => {
      const lot = first(it => PACK(it) && kind(it, ["bottle", "jar"]) && +(it.data || {}).size_ml === +x.size_ml ? 1 : 0);
      if (lot) rows.push({ inv_lot: lot, qty: +x.count });
    });
    if (total) ["closure", "label"].forEach(k => {
      const lot = first(it => PACK(it) && kind(it, [k]) ? 1 : 0);
      if (lot) rows.push({ inv_lot: lot, qty: total });
    });
    return rows;
  }

  // ── lot rows: where an amount comes from [{inv_lot | lot_ref, qty}] (sake/inventory.py lot_rows)
  // The first row takes the first-expired lot of the preferred items (the plan's link, the name), the next
  // rows what a lot does not hold, from the same item first. Typed amounts stop the automatic split.
  const UF = { g: ["g", 1], kg: ["g", 1000], ml: ["ml", 1], L: ["ml", 1000] };
  function convQty(q, from, to, dens) {               // an amount in unit `from` in unit `to`; null: not convertible
    if (from === to) return q;
    const a = UF[from], c = UF[to];
    if (!a || !c) return null;
    let base = q * a[1];
    if (a[0] !== c[0]) { if (!(dens > 0)) return null; base = a[0] === "g" ? base / dens : base * dens; }
    return base / c[1];
  }
  const lotInfo = lid => {                             // {it, lot} of an inventory lot
    for (const it of INV ? INV.items : []) { const l = it.lots.find(x => x.id === +lid); if (l) return { it, lot: l }; }
    return null;
  };
  const r3 = x => Math.round(x * 1000) / 1000;
  // opt: {want(item) -> rank, prefer: [item ids], first: name, unit(), total(), rows, onChange,
  //       items(item): items chosen as a whole, without a lot and stock (tap water),
  //       sources(): [{share, item, tap}] a blend (each its share of the total, from its item's lots),
  //       fresh: automatic from the start without rows (default true), max rows, add / none / itemsLabel: texts,
  //       show: {unit, f} the amounts shown and typed in another unit (kg for g: f 1000; U.show)}
  // Automatic: the amounts follow the total and are greyed out; ✎ by hand frees them, ↺ automatically goes back.
  function lotRows(box, opt) {
    const own = {};                                    // what the saved entry booked: back in the lot while editing
    (opt.rows || []).forEach(r => { if (r.inv_lot) own[r.inv_lot] = (own[r.inv_lot] || 0) + (+r.qty || 0); });
    const mk = r => ({ inv_lot: r.inv_lot || null, inv_item: (!r.inv_lot && r.inv_item) || null, lot_ref: r.lot_ref || "",
                       ext: !!r.lot_ref && !r.inv_lot && !r.inv_item, qty: r.qty ?? null });
    let rows = (opt.rows || []).map(mk);
    const MAX = opt.max || 8, T0 = opt.total();
    const eps = () => Math.max(1e-6, (opt.total() || 0) * 1e-6);
    const avail = lid => {                             // what a lot holds, in the entry's unit (null: unknown)
      const x = lotInfo(lid);
      if (!x) return null;
      const q = convQty(x.lot.stock, x.it.unit, opt.unit(), +(x.it.data || {}).density || 0);
      return q == null ? null : q + (own[lid] || 0);
    };
    const groups = sel => invChoices(it => (opt.prefer || []).includes(it.id) ? 3 : opt.want(it), sel, opt.first);
    const srcs = () => { const S = opt.sources ? opt.sources() : null; return S && S.length ? S : null; };
    const itemOf = r => r.inv_item || (r.inv_lot && lotInfo(r.inv_lot) ? lotInfo(r.inv_lot).it.id : null);
    // the next lot for a row: the item of the row before, else a preferred item (linked, same name)
    function nextLot(taken, after) {
      const prev = after && lotInfo(after), pref = new Set(opt.prefer || []);
      (INV ? INV.items : []).forEach(it => { if (opt.first && it.name.toLowerCase() === opt.first.toLowerCase()) pref.add(it.id); });
      const cand = groups(null).flatMap(g => g.lots.map(l => ({ it: g.it, l })))
        .filter(x => !taken.includes(x.l.id) && x.l.stock > 1e-9 && (prev ? x.it.id === prev.it.id || pref.has(x.it.id) : pref.has(x.it.id)));
      cand.sort((a, b) => (prev ? (b.it.id === prev.it.id) - (a.it.id === prev.it.id) : 0));
      return cand.length ? cand[0].l.id : null;
    }
    const nextOf = (iid, taken) => {                   // the first-expired lot of an item, not taken yet
      const g = invChoices(it => it.id === iid ? 1 : 0, null)[0];
      const l = g ? g.lots.find(l => !taken.includes(l.id) && l.stock > 1e-9 && !l.blocked) : null;
      return l ? l.id : null;
    };
    const lotRow = lid => ({ inv_lot: lid, inv_item: null, lot_ref: "", ext: false });
    // automatic, without a blend: the chosen lots in order, then the next ones
    function splitRows() {
      const T = +opt.total() || 0, out = [], skipped = [];
      let rest = T, i = 0;
      while (rest > eps() && out.length < MAX) {
        let r = rows[i++];
        if (!r) {
          const lid = nextLot(out.map(x => x.inv_lot).filter(Boolean).concat(skipped), out.length ? out[out.length - 1].inv_lot : null);
          if (!lid) break;
          r = lotRow(lid);
        }
        const av = r.inv_lot ? avail(r.inv_lot) : null;
        if (r.inv_lot && av != null && av <= eps()) { skipped.push(r.inv_lot); continue; }   // used up: the next one
        const q = av == null ? rest : Math.min(av, rest);
        out.push({ ...r, qty: r3(q) });
        rest -= q;
      }
      return out;
    }
    // automatic, a blend: each source its share, a tap water item as a whole, the others from their lots
    function splitSources(S) {
      const T = +opt.total() || 0, out = [];
      S.forEach(s => {
        let rest = s.share * T;
        if (rest <= eps() || !s.item) return;
        if (s.tap) { out.push({ inv_lot: null, inv_item: s.item, lot_ref: "", ext: false, qty: r3(rest) }); return; }
        const mine = rows.filter(r => r.inv_lot && itemOf(r) === s.item), taken = [];
        let i = 0;
        while (rest > eps() && out.length < MAX) {
          let r = mine[i++];
          if (!r) { const lid = nextOf(s.item, taken); if (!lid) break; r = lotRow(lid); }
          taken.push(r.inv_lot);
          const av = avail(r.inv_lot);
          if (av != null && av <= eps()) continue;
          const q = av == null ? rest : Math.min(av, rest);
          out.push({ ...r, qty: r3(q) });
          rest -= q;
        }
      });
      return out;
    }
    const autoRows = () => { const S = srcs(); return S ? splitSources(S) : splitRows(); };
    const same = (x, y) => x.length === y.length && x.every((r, i) => r.inv_lot === y[i].inv_lot && r.inv_item === y[i].inv_item
      && r.ext === y[i].ext && Math.abs((+r.qty || 0) - (+y[i].qty || 0)) <= eps());
    let auto = !rows.length ? opt.fresh !== false
      : srcs() ? same(rows, autoRows())
      : rows.length === 1 && (rows[0].qty == null || Math.abs((+rows[0].qty || 0) - (T0 || 0)) < 1e-6);
    const asItems = r => {                             // the items chosen as a whole (and the row's own, if no longer one)
      const its = opt.items && INV ? INV.items.filter(opt.items) : [];
      if (r.inv_item && !its.some(it => it.id === r.inv_item)) {
        const it = INV && INV.items.find(x => x.id === r.inv_item);
        if (it) its.push(it);
      }
      return its;
    };
    const opts = r => {
      const g = groups(r.inv_lot), its = asItems(r);
      return `<option value="">${esc(opt.none || "— no lot —")}</option>${g.map(x => `<optgroup label="${esc(x.it.name)}">${x.lots.map(l =>
        `<option value="${l.id}"${l.id === r.inv_lot ? " selected" : ""}>${esc(l.code || "no lot code")} · ${invQty(l.stock + (own[l.id] ? convQty(own[l.id], opt.unit(), x.it.unit, +(x.it.data || {}).density || 0) || 0 : 0), x.it.unit)} left${l.best_before ? " · bb " + dmy(l.best_before) : ""}${l.blocked ? " · blocked" : ""}</option>`).join("")}</optgroup>`).join("")}
        ${its.length ? `<optgroup label="${esc(opt.itemsLabel || "Without a lot")}">${its.map(it =>
          `<option value="i${it.id}"${it.id === r.inv_item ? " selected" : ""}>${esc(it.name)}</option>`).join("")}</optgroup>` : ""}
        <option value="ext"${r.ext ? " selected" : ""}>✎ external lot number</option>`;
    };
    const SH = opt.show || null, shU = () => SH ? SH.unit : opt.unit() || "", shQ = q => SH ? r3(q / SH.f) : r3(q);
    const fmt = q => `${+shQ(q)} ${esc(shU())}`;
    const avText = r => {                              // what the row's lot holds, a warning when it holds less
      const av = r.inv_lot ? avail(r.inv_lot) : null;
      if (av == null) return "";
      const warn = (+r.qty || 0) > av + eps();
      return `<span class="${warn ? "warnc" : "dim"}">${warn ? "⚠ only " : "of "}${fmt(av)}${warn ? " left" : ""}</span>`;
    };
    const sumText = () => {
      const T = +opt.total() || 0, sum = rows.reduce((s, r) => s + (+r.qty || 0), 0);
      if (!rows.length) return "";                     // not from the inventory
      return T > 0 && sum < T - eps() ? `<span class="warnc">${fmt(T - sum)} without a lot</span>${auto && rows.length ? " (no further lot in stock)" : ""}`
        : T > 0 && sum > T + eps() ? `<span class="warnc">${fmt(sum - T)} more than the amount</span>` : rows.length > 1 ? `✓ ${rows.length} ${opt.items ? "sources" : "lots"}` : "";
    };
    function render() {
      if (auto) rows = autoRows();
      box.innerHTML = `<div class="lrows">${rows.map((r, i) => `<div class="lrow" data-i="${i}"><select data-lrsel>${opts(r)}</select>
            ${r.ext ? `<input class="txt" data-lrref maxlength="60" value="${esc(r.lot_ref)}" placeholder="lot no.">` : ""}
            <input type="number" step="any" min="0" data-lrq value="${r.qty == null ? "" : +shQ(r.qty)}"${auto ? ' disabled title="Follows the amount; ✎ by hand to change it"' : ""}><span class="dim">${esc(shU())}</span>
            <span data-lrav>${avText(r)}</span>
            <button class="x" type="button" data-lrdel title="Remove">✕</button></div>`).join("")}</div>
        <div class="lrfoot"><button class="x" type="button" data-lradd>${esc(opt.add || "+ lot")}</button>
          <button class="x" type="button" data-lrhand title="Enter the amounts yourself"${auto && rows.length ? "" : " hidden"}>✎ by hand</button>
          <button class="x" type="button" data-lrauto title="${srcs() ? "Each water of the plan's blend its share, from the first-expired lots" : "The first-expired lots, one after the other"}"${auto ? " hidden" : ""}>↺ automatically</button>
          <span class="sub" data-lrsum>${sumText()}</span></div>`;
      box.querySelectorAll(".lrow").forEach(el => {
        const r = rows[+el.dataset.i];
        el.querySelector("[data-lrsel]").onchange = e => {
          const v = e.target.value;
          r.ext = v === "ext"; r.inv_item = /^i\d+$/.test(v) ? +v.slice(1) : null; r.inv_lot = v && !r.ext && !r.inv_item ? +v : null;
          if (!r.ext) r.lot_ref = "";
          const S = srcs();                            // another water than the blend's: by hand
          if (auto && S && (r.ext || !S.some(s => s.item && s.item === itemOf(r)))) auto = false;
          changed();
        };
        const ref = el.querySelector("[data-lrref]");
        if (ref) ref.oninput = () => { r.lot_ref = ref.value; if (opt.onChange) opt.onChange(); };
        el.querySelector("[data-lrq]").oninput = e => {
          r.qty = e.target.value === "" ? null : SH ? Math.round(+e.target.value * SH.f * 1000) / 1000 : +e.target.value;
          auto = false;
          foot();
          if (opt.onChange) opt.onChange();
        };
        el.querySelector("[data-lrdel]").onclick = () => { rows.splice(+el.dataset.i, 1); auto = false; changed(); };
      });
      box.querySelector("[data-lradd]").onclick = () => {
        if (!rows.length) {                            // the first row: the split follows the lot chosen (or the blend)
          if (!srcs()) rows.push({ ...lotRow(nextLot([], null)), qty: null });
          auto = true; changed(); return;
        }
        const taken = rows.map(r => r.inv_lot).filter(Boolean);
        const lid = nextLot(taken, rows.length ? rows[rows.length - 1].inv_lot : null);
        const rest = Math.max(0, (+opt.total() || 0) - rows.reduce((s, r) => s + (+r.qty || 0), 0));
        rows.push({ ...lotRow(lid), qty: rest ? r3(lid && avail(lid) != null ? Math.min(avail(lid), rest) : rest) : null });
        auto = false; changed();
      };
      box.querySelector("[data-lrhand]").onclick = () => { auto = false; changed(); };
      box.querySelector("[data-lrauto]").onclick = () => {
        auto = true;
        rows = srcs() ? rows.filter(r => r.inv_lot) : rows.filter(r => r.inv_lot || r.inv_item || r.ext).slice(0, 1);
        changed();
      };
    }
    const foot = () => {                               // hints and the sum line, the inputs stay (focus)
      box.querySelectorAll(".lrow").forEach(el => { el.querySelector("[data-lrav]").innerHTML = avText(rows[+el.dataset.i]); });
      const s = box.querySelector("[data-lrsum]");
      if (s) s.innerHTML = sumText();
      const ab = box.querySelector("[data-lrauto]"), hb = box.querySelector("[data-lrhand]");
      if (ab) ab.hidden = auto;
      if (hb) hb.hidden = !(auto && rows.length);
    };
    const changed = () => { render(); if (opt.onChange) opt.onChange(); };
    render();
    return {
      read: () => rows.filter(r => (r.inv_lot || r.inv_item || (r.ext && r.lot_ref.trim())) && +r.qty > 0)
        .map(r => r.inv_lot ? { inv_lot: r.inv_lot, qty: +r.qty } : r.inv_item ? { inv_item: r.inv_item, qty: +r.qty }
          : { lot_ref: r.lot_ref.trim(), qty: +r.qty }),
      refresh: () => { if (auto) render(); else foot(); },
      seed: lid => { if (!rows.length && lid) { rows = [{ ...lotRow(lid), qty: null }]; auto = true; render(); } },
    };
  }

  // water from the inventory: rows [{inv_lot | lot_ref | inv_item, ml}]; inv_item: a tap water item (no stock, books
  // nothing). Automatic: by the plan's water blend (each water its share of the total), else all from the row chosen.
  const TAP = it => it.category === "water" && (it.data || {}).kind === "tap";
  function waterSources(plan) {
    const w = plan && plan.water;
    if (!w || !(w.sources || []).length || !INV) return null;
    return w.sources.map(s => {
      const it = INV.items.find(x => WATER(x) && (s.uid ? x.uid === s.uid : x.name === s.name));
      return { share: +s.share || 0, item: it ? it.id : null, tap: !!it && TAP(it) };
    });
  }
  function waterLots(box, opt) {                       // opt: {rows, total() in ml, plan, fresh, onChange}
    if (!(INV ? INV.items : []).some(WATER) && !(opt.rows || []).length) { box.innerHTML = ""; return { read: () => [], refresh() {} }; }
    box.innerHTML = `<div data-wl></div>`;
    const lr = lotRows(box.querySelector("[data-wl]"), {
      want: it => WATER(it) && !TAP(it) ? 1 : 0, items: TAP, itemsLabel: "Tap water (no stock)", unit: () => "ml",
      total: opt.total, rows: (opt.rows || []).map(({ ml, ...r }) => ({ ...r, qty: ml })),
      sources: opt.plan ? () => waterSources(opt.plan) : null, fresh: opt.fresh, max: 6, show: U.show("ml"),
      add: "+ water", none: "— not from the inventory —", onChange: opt.onChange });
    return { read: () => lr.read().map(({ qty, ...r }) => ({ ...r, ml: qty })), refresh: lr.refresh };
  }

  // a box after an entry whose amount comes from lots (titles: the lots)
  const lotMark = rows => {
    if (!rows || !rows.length) return "";
    const t = rows.map(r => { const i = r.inv_lot ? lotInfo(r.inv_lot) : null;
      return r.inv_lot ? (i ? `${i.it.name} · ${i.lot.code || "no lot code"}` : "inventory lot") : `${r.lot_ref} (external)`; }).join(", ");
    return ` <span class="dim" title="${esc(t)}">${ico("inventory")}${rows.length > 1 ? rows.length : ""}</span>`;
  };

  // after saving an event: lots booked below zero
  function invAfter(r) {
    INV = null;
    const low = r && r.inventory_low;
    if (low && low.length) alert("More was booked than these lots hold — count them in the inventory:\n"
      + low.map(l => `${l.name}, lot ${l.lot || "–"}: ${invQty(l.stock, l.unit)}`).join("\n"));
  }

  // ───────────────────────────────────────── rice lots
  // Lots of kakemai or koji: dry input, then gross weight minus tares after
  // soaking, steaming (and for koji: dekoji, drying). Gains are compared with
  // the plan's rice targets. Rendered for planned and started batches.
  const LOT_STAGES = { kakemai: ["soaked", "steamed"], koji: ["soaked", "steamed", "dekoji", "dried"] };
  let lotsHook = null;                                 // the rice lots card shown: redraw on timer changes (timers.js)
  document.addEventListener("timerschanged", e => { if (lotsHook) lotsHook(e.detail || {}); });
  const STAGE_LBL = { soaked: "Soaked", steamed: "Steamed", dekoji: "Dekoji", dried: "Dried" };

  function lotsCard(box, b, ins, getLots, reload) {
    let form = null, quick = null;                  // quick: {id, st} while a weight is entered inline
    let qtimer = null;                              // {id, k} while a soak / steam timer is set up inline
    const T = window.Timers;
    const STAGES = ["soaked", "steamed", "dekoji", "dried"];
    const KIND_LBL = { kakemai: "Kakemai", koji: "Koji" };
    const rt = () => b.plan.rice;
    const TARGETS = [["soaked", "Gain soaked [%]", "1"], ["steamed", "Gain steamed [%]", "1"],
                     ["dekoji", "Gain koji after dekoji [%]", "1"], ["dried", "Gain koji dried [%]", "1"]];
    const v = n => n == null ? "" : n;

    function help() {
      const r = rt();
      return "One lot per portion of rice you soak and steam: kakemai per stage, koji per koji run. "
        + "Net = gross − the tares you tick. Gains are compared with the targets (under Targets in this card, taken from the template); more than 5 points off is marked. "
        + "Click a weight, a time (or –) to enter it quickly, the name to edit the whole lot. "
        + `Soak and steam times are recorded per lot; new ones start with the template's guide (soak ${fx(r.soak_h, 1)} h, steam ${fx(r.steam_min, 0)} min), a shorter steaming is marked. `
        + `Targets: soaked ${signed(r.soaked, 0)} %, steamed ${signed(r.steamed, 0)} %, koji after dekoji ${signed(r.dekoji, 0)} %, dried ${signed(r.dried, 0)} %. `
        + "Added: how much of the lot went into the moromi with logged additions (From lot), out of its last weight.";
    }

    // the lot as stored (the API adds net weights and the report)
    const raw = x => ({ kind: x.kind, name: x.name, input_g: x.input_g, soak_h: x.soak_h, steam_min: x.steam_min, run: x.run,
      ...invOf(x), weights: Object.fromEntries(Object.entries(x.weights).map(([st, w]) =>
        [st, { gross_g: w.gross_g, tares: w.tares, ...(w.ts ? { ts: w.ts } : {}) }])) });

    function cell(x, st) {
      if (!LOT_STAGES[x.kind].includes(st)) return '<td class="na"></td>';
      const w = x.weights[st], r = x.report[st];
      const tip = w ? `${U.m(w.gross_g)} − ${w.tares.map(t => `${t.name} ${U.m(t.g)}`).join(" − ") || "no tare"}${w.ts ? " · " + fmtDate(w.ts) : ""}`
        : `Enter the ${STAGE_LBL[st].toLowerCase()} weight`;
      const off = r && r.diff_pct != null && Math.abs(r.diff_pct) > 5;
      const on = quick && quick.id === x.id && quick.st === st;
      return `<td class="wcell${on ? " on" : ""}" data-q="${x.id}:${st}" title="${esc(tip)}">${!w ? "–"
        : `${U.n(w.net_g)} <span class="dim${off ? " warnc" : ""}">${r ? signed(r.gain_pct, 1) + " %" : ""}</span>`}</td>`;
    }

    function timeCell(x, st) {
      const [k] = TIME[st], val = x[k], r = rt();
      const t = T && T.forLot(x.id, k);
      if (t) return `<td class="tcell run" data-tlot="${t.id}" title="${esc(t.label)}: click to stop">${ico("timer")} <span data-tdisp="${t.id}"></span></td>`;
      const short = k === "steam_min" && val != null && val < r.steam_min;
      const on = quick && quick.id === x.id && quick.st === st;
      const play = T && val == null && !x.weights[st] && MINE(byOf(x.id))
        ? ` <button class="tplay" data-tplay="${x.id}:${k}" title="Start a ${k === "soak_h" ? "soak" : "steam"} timer">▶</button>` : "";
      return `<td class="wcell${on ? " on" : ""}${short ? " warnc" : ""}" data-q="${x.id}:${st}"
        title="${short ? `shorter than the guide (${fx(r.steam_min, 0)} min)` : `Enter with the ${STAGE_LBL[st].toLowerCase()} weight`}">${val == null ? "–" : fx(val, k === "soak_h" ? (val < 1 ? 2 : 1) : val < 10 && val % 1 ? 1 : 0)}${play}</td>`;
    }

    // a soak / steam timer for a lot, set up in a row below it (timers.js runs it)
    const timerRow = x => {
      const k = qtimer.k, soak = k === "soak_h", g = rt()[k];
      return `<tr class="qrow"><td colspan="11"><div class="wrow qform tform" id="tForm">
        <div class="wlbl">${esc(x.name)} · ${soak ? "Soak" : "Steam"} timer <span class="dim">guide ${fx(g, soak ? 1 : 0)} ${soak ? "h" : "min"}</span></div>
        <label class="gross">Duration [min]<input type="number" id="tDur" min="1" step="1" value="${Math.round(soak ? g * 60 : g)}"></label>
        <label class="gross">Reminder [min before]<input type="number" id="tRem" min="0" step="1" placeholder="none"></label>
        <label class="chk"><input type="checkbox" id="tWatch"> Stopwatch (no fixed end)</label>
        <div class="qbtns"><button id="tGo" class="go">▶ Start</button><button id="tNo">Cancel</button></div>
        <div class="sub dim">Runs on the dashboard, also with the browser closed; a push when it runs out (System → Notifications).
          Stopping it records the time in the lot.</div>
      </div></td></tr>`;
    };

    // tares offered for one stage: the lot's own (ticked) + the rest of the library;
    // a stage weighed for the first time starts with the tares of the previous lot of the same kind
    function tareList(x, st) {
      const own = ((x.weights || {})[st] || {}).tares;
      const prev = !own ? [...getLots()].reverse().find(l => l.id !== x.id && l.kind === x.kind && l.weights[st]) : null;
      const ticked = own || (prev ? prev.weights[st].tares : []);
      const lib = ins.tares.filter(t => !ticked.some(o => o.name === t.name));
      return ticked.map(t => ({ ...t, on: true })).concat(lib.map(t => ({ name: t.name, g: t.g, on: false })));
    }
    const taresHtml = (x, st) => tareList(x, st).map((t, i) => `
      <label class="tare"><input type="checkbox" data-tare="${st}" data-i="${i}" data-name="${esc(t.name)}"${t.on ? " checked" : ""}>
        ${esc(t.name)} <input type="number" step="${U.step(1)}" data-tg="${st}" data-i="${i}" value="${U.inp(t.g)}"></label>`).join("")
      || '<span class="dim">no tares — add them under Instruments</span>';
    const readTares = (el, st) => [...el.querySelectorAll(`[data-tare="${st}"]:checked`)].map(cb => ({
      name: cb.dataset.name, g: U.read(el.querySelector(`[data-tg="${st}"][data-i="${cb.dataset.i}"]`).value) || 0 }));
    // soaking / steaming time, entered with the weighing after that step; a step
    // weighed for the first time starts with the template's guide value
    const TIME = { soaked: ["soak_h", "Soak [h]", "0.5"], steamed: ["steam_min", "Steam [min]", "5"] };
    const timeIn = (x, st) => {
      if (!TIME[st]) return "";
      const [k, l, step] = TIME[st];
      const val = x[k] != null ? x[k] : (x.weights || {})[st] ? "" : rt()[k];
      return `<label class="gross">${l}<input type="number" step="${step}" data-time="${k}" value="${v(val)}"></label>`;
    };
    const readTime = (el, d) => el.querySelectorAll("[data-time]").forEach(i => {
      if (i.value === "") delete d[i.dataset.time]; else d[i.dataset.time] = +i.value; });
    // "Gross − tare = net": one weighing line, used by the quick entry and the full form
    const weighLine = (x, st) => `${timeIn(x, st)}
      <label class="gross">Gross [${U.g}]<input type="number" step="${U.step(1)}" data-gross="${st}" value="${U.inp(((x.weights || {})[st] || {}).gross_g)}"></label>
      <span class="op">−</span><span class="oplbl">Tare</span>
      <div class="tares">${taresHtml(x, st)}</div>
      <span class="op">=</span><div class="wout" data-wout="${st}"><span class="dim">net</span></div>`;
    const outHtml = (w, rep) => !w ? '<span class="dim">net</span>'
      : `net <b>${U.m(w.net_g)}</b>` + (rep ? ` · <b class="${Math.abs(rep.diff_pct) > 5 ? "warnc" : ""}">${signed(rep.gain_pct, 1)} %</b> <span class="dim">(${signed(rep.diff_pct, 1)} vs. target)</span>` : "");

    function render() {
      if (!box.isConnected) return;
      const lots = getLots(), r = rt();
      box.innerHTML = `
        <section class="card">
          <div class="card-head"><div class="htitle"><h2>Rice lots</h2>
            <span class="help" data-tip="${esc(help())}">?</span></div>
            <div class="headbtns"><button id="lAdd" class="need-doc">+ Rice lot</button></div></div>
          <details class="bset calib"><summary>Targets</summary>
            <div class="mgroups"><div class="mgroup">
              ${TARGETS.map(([k, l, step]) => `<label>${l}<input type="number" step="${step}" id="rt_${k}" value="${r[k]}"></label>`).join("")}
            </div></div>
            <div class="btns need-write"><button id="rtSave" class="go">Save targets</button></div>
          </details>
          <div id="lForm"></div>
          ${lots.length ? `<div class="tablewrap"><table class="list mtable lots">
            <thead><tr><th>Lot</th><th>Kind</th><th>Date</th><th>Dry [${U.g}]</th>
              ${STAGES.map(st => (st === "soaked" ? `<th title="guide ${fx(r.soak_h, 1)} h">Soak [h]</th>` : st === "steamed" ? `<th title="guide ${fx(r.steam_min, 0)} min">Steam [min]</th>` : "")
                + `<th title="net weight and gain (target ${signed(r[st], 0)} %)">${STAGE_LBL[st]} [${U.g}]</th>`).join("")}
              <th title="Weighed into the moromi from this lot (Stages &amp; additions → From lot), out of the lot's last weight">Added [${U.g}]</th></tr></thead>
            <tbody>${lots.map(x => `<tr data-lot="${x.id}">
              <td class="nm lname">${esc(x.name)}${lotMark([...(x.lots || []), ...(x.kin_lots || [])])}</td><td>${x.kind}</td><td>${fmtDate(x.ts)}</td><td>${U.n(x.input_g)}</td>
              ${STAGES.map(st => (TIME[st] ? timeCell(x, st) : "") + cell(x, st)).join("")}
              <td${x.used_g ? ` title="${U.m(x.used_g)} of ${U.m(x.latest_g)} (${x.latest_stage || "dry"}) added · ${U.m(Math.max(0, x.latest_g - x.used_g))} left"` : ""}>${x.used_g ? U.n(x.used_g) + ` <span class="dim">/ ${U.n(x.latest_g)}</span>` : "–"}</td></tr>
              ${qtimer && qtimer.id === x.id ? timerRow(x) : ""}
              ${quick && quick.id === x.id ? `<tr class="qrow"><td colspan="11"><div class="wrow qform" id="qForm">
                <div class="wlbl">${esc(x.name)} · ${STAGE_LBL[quick.st]} <span class="dim">target ${signed(r[quick.st], 0)} %</span></div>
                ${weighLine(x, quick.st)}
                <div class="qbtns"><button id="qSave" class="go">Save</button><button id="qCancel">Cancel</button></div>
              </div></td></tr>` : ""}`).join("")}
            </tbody></table></div>` : '<p class="hint">No rice lots yet.</p>'}
        </section>`;
      $("lAdd").onclick = () => open(null);
      box.querySelectorAll("tr[data-lot] td:not(.wcell)").forEach(td => td.onclick = () =>
        open(getLots().find(x => x.id === +td.parentElement.dataset.lot)));
      if (!CAN("write")) box.querySelectorAll("details.calib input").forEach(el => { el.disabled = true; });
      box.querySelectorAll("td.wcell").forEach(td => td.onclick = () => {
        const [id, st] = td.dataset.q.split(":");
        if (!MINE(byOf(id))) { open(getLots().find(x => x.id === +id)); return; }   // another's lot: its form, read only
        quick = quick && quick.id === +id && quick.st === st ? null : { id: +id, st };
        qtimer = null;
        render();
      });
      box.querySelectorAll("[data-tplay]").forEach(bt => bt.onclick = e => {
        e.stopPropagation();
        const [id, k] = bt.dataset.tplay.split(":");
        qtimer = qtimer && qtimer.id === +id && qtimer.k === k ? null : { id: +id, k };
        quick = null;
        render();
      });
      box.querySelectorAll("td[data-tlot]").forEach(td => td.onclick = () => T.askStop(td.dataset.tlot));
      if (qtimer) wireTimer();
      $("rtSave").onclick = async () => {
        const rice = Object.fromEntries(TARGETS.map(([k]) => [k, $("rt_" + k).value]));
        try {
          const nb = await api("PUT", `/api/batches/${b.id}/rice`, { rice }, b.rev);
          b.plan.rice = nb.plan.rice; b.rev = nb.rev;
          setDirty(false);
          await reload();
        } catch (e) { fail(e); }
      };
      box.querySelectorAll("details.calib input").forEach(el => el.addEventListener("input", () => setDirty(true)));
      if (quick) wireQuick();
      if (form) open(form.lot, true);
    }

    function wireTimer() {
      const x = getLots().find(l => l.id === qtimer.id), el = $("tForm");
      if (!x || !el) { qtimer = null; return; }
      const wrap = el.closest(".tablewrap");               // keep it in view while the table scrolls sideways
      const fit = () => { el.style.width = (wrap.clientWidth - 2) + "px"; };
      fit();
      new ResizeObserver(fit).observe(wrap);
      $("tWatch").onchange = () => { $("tDur").disabled = $("tRem").disabled = $("tWatch").checked; };
      $("tNo").onclick = () => { qtimer = null; render(); };
      $("tGo").onclick = async () => {
        const watch = $("tWatch").checked, min = +$("tDur").value, r = +$("tRem").value;
        if (!watch && !(min > 0)) { alert("Enter the duration in minutes."); return; }
        try {
          await T.start({ batch_id: b.id, lot: x.id, field: qtimer.k, mode: watch ? "stopwatch" : "countdown",
                          duration_s: watch ? null : min * 60, remind_s: !watch && r > 0 ? r * 60 : null });
          qtimer = null; render();
        } catch (e) { fail(e); }
      };
      $("tDur").focus({ preventScroll: true });
    }
    // timers started / stopped (here or elsewhere): redraw; a time recorded into a lot of this batch: reload
    lotsHook = async d => {
      if (!box.isConnected) return;
      if (d.recorded && d.batch_id === b.id) { await reload(); return; }
      if (!quick && !form) render();
    };

    // quick entry of one weighing, right below the lot
    function wireQuick() {
      const el = $("qForm"), x = getLots().find(l => l.id === quick.id), st = quick.st;
      if (!el || !x) { quick = null; return; }
      const wrap = el.closest(".tablewrap");               // keep it in view while the table scrolls sideways
      const fitQ = () => { el.style.width = (wrap.clientWidth - 2) + "px"; };
      fitQ();
      new ResizeObserver(fitQ).observe(wrap);
      const draft = () => {
        const d = raw(x), g = el.querySelector(`[data-gross="${st}"]`).value;
        if (g === "") delete d.weights[st];
        else d.weights[st] = { gross_g: U.read(g), tares: readTares(el, st), ts: Date.now() / 1000 };
        readTime(el, d);
        return d;
      };
      let pt = null;
      const preview = () => {
        clearTimeout(pt);
        pt = setTimeout(async () => {
          try {
            const r = await api("POST", "/api/sake/rice", { data: draft(), plan: { rice: rt() } });
            el.querySelector(`[data-wout="${st}"]`).innerHTML = outHtml(r.weights[st], r.report[st]);
          } catch (e) { /* keep */ }
        }, 200);
      };
      el.querySelectorAll("input").forEach(i => i.addEventListener("input", () => { setDirty(true); preview(); }));
      const close = () => { quick = null; setDirty(false); render(); };
      $("qCancel").onclick = close;
      const save = async () => {
        try {
          await api("PUT", `/api/batches/${b.id}/events/${x.id}`, { data: draft() }, x.updated);
          quick = null; setDirty(false); await reload();
        } catch (e) { fail(e); }
      };
      $("qSave").onclick = save;
      const gross = el.querySelector(`[data-gross="${st}"]`);
      gross.addEventListener("keydown", e => { if (e.key === "Enter") save(); if (e.key === "Escape") close(); });
      preview();
      gross.focus({ preventScroll: true });
    }

    // a new lot: the lots of the items the plan links (first-expired first), else of the item the batch took
    // last (its next lot when that one is used up); koji-kin by the plan's dosage per kg koji rice
    const lastLot = (k, kind) => {
      const l = [...getLots()].reverse().find(l => (l[k] || []).some(r => r.inv_lot) && (!kind || l.kind === kind));
      return l ? [...l[k]].reverse().find(r => r.inv_lot).inv_lot : null;
    };
    const itemOfLot = lid => { const i = lid ? lotInfo(lid) : null; return i ? i.it.id : null; };
    const onlyItem = want => {                         // the first-expired lot when one item of the kind has stock
      const g = invChoices(it => want(it) ? 1 : 0, null).filter(x => x.lots.some(l => l.stock > 1e-9));
      return g.length === 1 ? fefoItem(g[0].it) : null;
    };
    function suggestInv(x) {
      const L = b.plan.links || {};
      const linked = itemOfUid(x.kind === "koji" ? L.koji_rice : L.kakemai);
      const prev = lastLot("lots", x.kind) || lastLot("lots");
      const lid = (linked && fefoItem(linked)) || prev || onlyItem(it => it.category === "rice");
      x.lots = lid ? [{ inv_lot: lid, qty: null }] : [];
      if (x.kind === "koji") {
        const kin = itemOfUid(L.koji_kin), kp = lastLot("kin_lots", "koji");
        const kl = (kin && fefoItem(kin)) || kp || onlyItem(it => it.category === "micro" && (it.data || {}).kind === "koji_kin");
        x.kin_lots = kl ? [{ inv_lot: kl, qty: null }] : [];
        const dose = +b.plan.rice.kin_g_per_kg || kinDose(kl);
        if (dose && x.input_g) x.kin_g = +(dose * x.input_g / 1000).toFixed(2);
      }
      delete x.suggest;
    }

    function open(lot, keep) {
      if (!INV) { loadInv().then(() => open(lot, keep)); return; }
      const count = k => getLots().filter(l => l.kind === k).length;
      const suggest = k => `${KIND_LBL[k]} ${count(k) + 1}`;
      const x = lot || { kind: "kakemai", name: suggest("kakemai"), input_g: null, weights: {}, ts: Date.now() / 1000, note: "" };
      if (x.id == null && (!lot || lot.suggest)) suggestInv(x);
      form = { lot: x };
      const fb = $("lForm"), isNew = x.id == null, L = b.plan.links || {};
      const prefer = (uid, rows) => [itemOfUid(uid), ...(rows || []).map(r => itemOfLot(r.inv_lot))]
        .map(v => v && v.id != null ? v.id : v).filter(Boolean);
      fb.innerHTML = `
        <div class="mform">
          <div class="mgroups">
            <div class="mgroup"><h3>${isNew ? "New rice lot" : "Rice lot"}</h3>
              <label class="chk"><input type="radio" name="lKind" value="kakemai"${x.kind === "kakemai" ? " checked" : ""}> Kakemai (steamed rice)</label>
              <label class="chk"><input type="radio" name="lKind" value="koji"${x.kind === "koji" ? " checked" : ""}> Koji</label>
              <label>Name<input id="lName" class="txt" value="${esc(x.name)}" placeholder="e.g. Tome kakemai, Koji 1"></label>
              <label>Date<input type="datetime-local" id="lTs" value="${localInput(x.ts)}"></label>
              <label>Dry input [${U.g}]<input type="number" step="${U.step(1)}" id="lInput" value="${U.inp(x.input_g)}"></label>
            </div>
            <div class="mgroup mlots"><h3>From the inventory</h3>
              <div class="lrlbl">Rice lots · dry input</div><div id="lRiceRows"></div>
              ${x.kind === "koji" ? `
                <label>Koji-kin [g]<input type="number" step="0.01" min="0" id="lKinG" value="${v(x.kin_g)}"></label>
                <div class="lrlbl">Koji-kin lots</div><div id="lKinRows"></div>` : ""}
              ${LOTS_HINT}
            </div>
          </div>
          <div class="wstages">${LOT_STAGES[x.kind].map(st => `
            <div class="wrow">
              <div class="wlbl">${STAGE_LBL[st]} <span class="dim">target ${signed(rt()[st], 0)} %</span></div>
              ${weighLine(x, st)}
            </div>`).join("")}
          </div>
          <label class="notes">Note<textarea id="lNote" rows="2">${esc(x.note || "")}</textarea></label>
          <div class="btns"><button id="lSave" class="go">Save</button><button id="lCancel">Cancel</button>
            ${isNew ? "" : '<button id="lDel" class="stop">Delete</button>'}</div>
        </div>`;
      const kind = () => fb.querySelector('input[name="lKind"]:checked').value;
      const riceRows = lotRows($("lRiceRows"), { want: it => it.category === "rice" ? 1 : 0,
        prefer: prefer(x.kind === "koji" ? L.koji_rice : L.kakemai, x.lots), unit: () => "g", show: U.show("g"),
        total: () => U.read($("lInput").value) || 0, rows: x.lots, onChange: () => setDirty(true) });
      $("lInput").addEventListener("input", () => riceRows.refresh());
      const kinRows = $("lKinRows") ? lotRows($("lKinRows"), {
        want: it => it.category === "micro" ? ((it.data || {}).kind === "koji_kin" ? 2 : 1) : 0,
        prefer: prefer(L.koji_kin, x.kin_lots), unit: () => "g", total: () => +$("lKinG").value || 0, rows: x.kin_lots,
        onChange: () => { setDirty(true); follow(); } }) : null;
      const data = () => {
        const weights = {};
        LOT_STAGES[kind()].forEach(st => {
          const g = fb.querySelector(`[data-gross="${st}"]`);
          if (!g || g.value === "") return;
          const old = (x.weights || {})[st];
          weights[st] = { gross_g: U.read(g.value), tares: readTares(fb, st),
                          ts: old && old.gross_g === U.read(g.value) && old.ts ? old.ts : Date.now() / 1000 };
        });
        const d = { kind: kind(), name: $("lName").value, input_g: U.read($("lInput").value), weights, run: x.run };
        d.lots = riceRows.read();
        if ($("lKinG")) Object.assign(d, { kin_g: $("lKinG").value === "" ? null : +$("lKinG").value, kin_lots: kinRows.read() });
        else if ((x.kin_lots || []).length || x.kin_g != null) Object.assign(d, { kin_lots: x.kin_lots, kin_g: x.kin_g });
        readTime(fb, d);
        return d;
      };
      let pt = null;
      const preview = () => {
        clearTimeout(pt);
        pt = setTimeout(async () => {
          try {
            const r = await api("POST", "/api/sake/rice", { data: data(), plan: { rice: rt() } });
            LOT_STAGES[kind()].forEach(st => {
              const el = fb.querySelector(`[data-wout="${st}"]`);
              if (el) el.innerHTML = outHtml(r.weights[st], r.report[st]);
            });
          } catch (e) { /* keep */ }
        }, 250);
      };
      fb.querySelectorAll("input, textarea").forEach(el => el.addEventListener("input", () => { setDirty(true); preview(); }));
      fb.querySelectorAll('input[name="lKind"]').forEach(el => el.onchange = () => {
        const name = $("lName").value === suggest(x.kind) || !$("lName").value ? suggest(kind()) : $("lName").value;
        open({ ...x, ...data(), name, ts: new Date($("lTs").value).getTime() / 1000, note: $("lNote").value,
               suggest: isNew }, true);
      });
      // koji-kin follows the dry input until typed: the plan's dose, else the dose of the koji-kin lot's item
      const dose = () => { const r = kinRows ? kinRows.read()[0] : null; return +b.plan.rice.kin_g_per_kg || kinDose(r && r.inv_lot); };
      let follow = () => {};
      if ($("lKinG")) {
        const calc = () => +(dose() * (U.read($("lInput").value) || 0) / 1000).toFixed(2) || "";
        let auto = !$("lKinG").value || Math.abs(+$("lKinG").value - (+calc() || 0)) < 0.006;
        $("lKinG").addEventListener("input", () => { auto = false; kinRows.refresh(); });
        follow = () => { if (auto && dose()) { $("lKinG").value = calc(); kinRows.refresh(); } };
        $("lInput").addEventListener("input", follow);
      }
      const close = () => { form = null; fb.innerHTML = ""; setDirty(false); };
      $("lCancel").onclick = close;
      $("lSave").onclick = async () => {
        const body = { ts: new Date($("lTs").value).getTime() / 1000, kind: "rice", data: data(), note: $("lNote").value };
        if (isNaN(body.ts)) { alert("Pick a date."); return; }
        try {
          invAfter(isNew ? await api("POST", `/api/batches/${b.id}/events`, body)
            : await api("PUT", `/api/batches/${b.id}/events/${x.id}`, body, x.updated));
          close(); await reload();
        } catch (e) { fail(e); }
      };
      if ($("lDel")) $("lDel").onclick = async () => {
        if (!confirm(`Delete rice lot "${x.name}"?`)) return;
        try { await api("DELETE", `/api/batches/${b.id}/events/${x.id}`); INV = null; close(); await reload(); } catch (e) { fail(e); }
      };
      const locked = !isNew && lockEntry(fb, x.id, "lot");
      preview();
      if (!keep) { fb.scrollIntoView({ behavior: "smooth", block: "start" }); if (!locked) setTimeout(() => $("lInput").focus({ preventScroll: true }), 300); }
    }

    return { render };
  }

  // ───────────────────────────────────────── koji runs
  // A koji lot linked to its stretch of the fermenter log (sake/koji.py):
  // chart of core / chamber / RH with the profile steps, key figures.
  const kojiCharts = [];
  window.addEventListener("resize", () => {
    clearTimeout(window._kcT);
    window._kcT = setTimeout(() => kojiCharts.forEach(c => document.body.contains(c.canvas) && c.chart.redraw()), 150);
  });

  function kojiCard(box, b, getLots, reloadAll) {
    let K = null, pick = null;                       // pick: lot id whose run is being chosen
    const when = ts => { const d = new Date(ts * 1000);
      return `${WD[d.getDay()]} ${pad(d.getDate())}.${pad(d.getMonth() + 1)}., ${pad(d.getHours())}:${pad(d.getMinutes())}`; };
    const span = r => `${when(r.t0)} → ${when(r.t1)} · ${fx((r.t1 - r.t0) / 3600, 1)} h`;
    const runLbl = r => {
      // first … last step; a run often begins with the last step of the previous profile run
      const st = r.steps.map(x => x.name), last = st[st.length - 1];
      const first = st.find(n => n !== last) || last;
      const used = r.lots.length ? ` · used by ${r.lots.map(l => `${l.lot} (${l.batch})`).join(", ")}` : "";
      return `${span(r)}${r.ongoing ? " · running" : ""}${st.length ? " · " + first + (first !== last ? " … " + last : "") : ""}${used}`;
    };
    const help = "Each koji lot can be linked to its run in the fermenter: a stretch of the fermenter log without a pause "
      + "of more than 2 hours (logging runs while a profile runs). The chart shows core and chamber temperature, "
      + "humidity and the heater, the dotted lines the profile steps. A run that is still going grows with the log.";

    async function load() {
      K = await api("GET", `/api/batches/${b.id}/koji`);
      if (box.isConnected) render();
    }

    async function setRun(lotId, run) {
      const x = getLots().find(l => l.id === lotId);
      if (!x) return;
      const data = { kind: x.kind, name: x.name, input_g: x.input_g, soak_h: x.soak_h, steam_min: x.steam_min, run, ...invOf(x),
        weights: Object.fromEntries(Object.entries(x.weights).map(([st, w]) =>
          [st, { gross_g: w.gross_g, tares: w.tares, ...(w.ts ? { ts: w.ts } : {}) }])) };
      try {
        x.updated = (await api("PUT", `/api/batches/${b.id}/events/${lotId}`, { data }, x.updated)).updated;
        pick = null;
        if (reloadAll) await reloadAll(); else await load();
      } catch (e) { fail(e); }
    }

    function chooser(k) {
      const runs = [...K.runs].reverse();
      if (!runs.length) return '<p class="hint">No fermenter runs in the log yet.</p>';
      const cur = runOf(k), adj = k.link && cur && (Math.abs(k.link.t0 - cur.t0) > 60 || (k.link.t1 != null && Math.abs(k.link.t1 - cur.t1) > 60));
      return `<div class="kpick" data-k="${k.id}">
        <div class="krow"><select class="kSel">${runs.map(r => `<option value="${r.t0}"${r === cur ? " selected" : ""}>${esc(runLbl(r))}</option>`).join("")}</select>
          <button class="go kLink">Link</button>${k.link ? '<button class="kCancel">Cancel</button>' : ""}</div>
        <details class="kadj"${adj ? " open" : ""}><summary>Start / end of the run</summary>
          <div class="kadjrow">
            <label>Start<select class="kPick" data-end="0"></select><input type="datetime-local" class="kT0"></label>
            <label>End<select class="kPick" data-end="1"></select><input type="datetime-local" class="kT1"></label>
          </div>
        </details>
      </div>`;
    }
    // the detected run a lot is linked to (or the suggested one)
    const runOf = k => k.link ? K.runs.find(r => r.t0 - 60 <= k.link.t0 && k.link.t0 <= r.t1)
      : K.runs.find(r => Math.abs(r.t0 - (k.suggest || 0)) < 1) || K.runs[K.runs.length - 1];

    // start / end pickers of one chooser: steps of the run as quick picks, exact times kept
    function wirePick(el, k) {
      const runSel = () => K.runs.find(x => Math.abs(x.t0 - +el.querySelector(".kSel").value) < 1);
      const inp = end => el.querySelector(end ? ".kT1" : ".kT0");
      const set = (end, ts) => { const i = inp(end); i.value = localInput(ts); i.dataset.exact = ts; };
      const fill = (r, keep) => {
        el.querySelectorAll(".kPick").forEach(sel => {
          const end = sel.dataset.end === "1";
          const opts = [[end ? (r.ongoing ? "End of the log (still running)" : "End of the log") : "Start of the log", end ? r.t1 : r.t0],
                        ...r.steps.map(x => [x.name, x.ts])];
          sel.innerHTML = '<option value="">pick from the log …</option>'
            + opts.map(([n, ts]) => `<option value="${ts}">${esc(n)} · ${when(ts)}</option>`).join("");
          sel.onchange = () => { if (sel.value) set(end, +sel.value); };
        });
        const l = keep && k.link;
        set(false, l ? l.t0 : r.t0);
        set(true, l && l.t1 != null ? l.t1 : r.t1);
      };
      [false, true].forEach(end => inp(end).addEventListener("input", () => {
        delete inp(end).dataset.exact; el.querySelector(`.kPick[data-end="${end ? 1 : 0}"]`).value = ""; }));
      el.querySelector(".kSel").onchange = () => fill(runSel(), false);
      const read = end => { const i = inp(end); return i.dataset.exact ? +i.dataset.exact : new Date(i.value).getTime() / 1000; };
      fill(runSel(), true);
      return () => {
        const r = runSel(), t0 = read(false), t1 = read(true);
        if (isNaN(t0) || isNaN(t1) || t1 <= t0) { alert("The end must be after the start."); return null; }
        // the end of a run that is still going follows the log
        return { t0, t1: r.ongoing && Math.abs(t1 - r.t1) < 60 ? null : t1 };
      };
    }

    const legend = () => {
      const c = COL(), it = (color, label) => `<span class="lgi"><i style="--c:${color}"></i>${label}</span>`;
      return it(c.t, "core") + it(c.be, "chamber") + it(c.abv, "humidity") + it(c.heat, "heater") + '<span class="lgi">┊ profile step</span>';
    };

    function runHtml(k) {
      const r = k.run, st = r.stats, lot = getLots().find(l => l.id === k.id);
      const dk = lot && lot.report && lot.report.dekoji;
      const tile = (lbl, val, sub = "") => `<div class="stat"><div class="lbl">${lbl}</div><div class="val">${val}</div><div class="sub">${sub}</div></div>`;
      return `<div class="stats fc">
          ${tile("Duration", `${fx(st.hours, 1)} h`, r.ongoing ? "still running" : "")}
          ${tile("Core max", st.core_max == null ? "–" : `${fx(st.core_max, 1)} °C`, st.core_max_h == null ? "" : `after ${fx(st.core_max_h, 1)} h`)}
          ${tile("Core mean", st.core_mean == null ? "–" : `${fx(st.core_mean, 1)} °C`, st.chamber_mean == null ? "" : `chamber ${fx(st.chamber_mean, 1)} °C`)}
          ${tile("Humidity", st.rh_mean == null ? "–" : `${fx(st.rh_mean, 0)} %`, "mean")}
          ${tile("Heater on", st.heater_pct == null ? "–" : `${fx(st.heater_pct, 0)} %`, "of the time")}
          ${dk ? tile("Dekoji gain", `${signed(dk.gain_pct, 1)} %`, `target ${signed(b.plan.rice.dekoji, 0)} %`) : ""}
        </div>
        ${r.series.length ? `<div class="chart-wrap"><canvas id="kc${k.id}"></canvas><div class="tip" id="kc${k.id}T" hidden></div></div>
          <div class="legend">${legend()}</div>`
          : '<p class="hint">No log values in this run.</p>'}`;
    }

    // mean per started hour, plotted at the middle of the hour
    const hourly = pts => {
      const m = new Map();
      pts.forEach(([x, v]) => { if (v == null) return; const k = Math.floor(x), a = m.get(k) || [0, 0]; a[0] += v; a[1]++; m.set(k, a); });
      return [...m].map(([k, [s, n]]) => [k + 0.5, s / n]);
    };

    function chart(k) {
      const r = k.run, c = COL(), h = t => (t - r.t0) / 3600;
      const pts = i => r.series.map(p => [h(p[0]), p[i]]);
      const tR = miniChart.range(r.series.flatMap(p => [p[1], p[2]]), 0.1, 4) || [20, 45];
      const xmax = Math.max(1, h(r.t1));
      const panels = [{
        weight: 3,
        y: { min: tR[0], max: tR[1], fmt: v => v.toFixed(0), color: c.t, label: "Temperature [°C]" },
        y2: { min: 0, max: 100, fmt: v => v.toFixed(0), color: c.abv, label: "Humidity [%]" },
        layers: [
          { type: "line", axis: "y2", pts: pts(3), color: c.abv, width: 1.2 },
          { type: "line", pts: pts(2), color: c.be, width: 1.4 },
          { type: "line", pts: pts(1), color: c.t, width: 1.8 },
        ],
      }, {
        weight: 0.7, title: "Heater on [%] · per hour",
        y: { min: 0, max: 100, fmt: v => v.toFixed(0), color: c.heat },
        layers: [{ type: "bars", w: 0.85, pts: hourly(r.series.map(p => [h(p[0]), p[4]]))
          .map(([x, v]) => [x, 100 * v, rgbaV("--heat-rgb", .6)]) }],
      }];
      const markers = r.steps.map(x => ({ x: h(x.ts), label: x.name }));
      const step = Math.max(1, Math.floor(r.series.length / 300));
      const hover = r.series.filter((p, i) => i % step === 0).map(p => ({ x: h(p[0]), html:
        `<div class="t">${fmtDate(p[0])} · ${fx(h(p[0]), 1)} h</div>
         <div class="trow"><span>Core</span><b class="core">${fx(p[1], 1)} °C</b></div>
         <div class="trow"><span>Chamber</span><b class="cham">${fx(p[2], 1)} °C</b></div>
         <div class="trow"><span>RH</span><b class="rh">${fx(p[3], 0)} %</b></div>
         <div class="trow"><span>Heater</span><b>${fx(100 * (p[4] || 0), 0)} %</b></div>` }));
      const canvas = $(`kc${k.id}`);
      kojiCharts.push({ canvas, chart: miniChart(canvas, $(`kc${k.id}T`), {
        height: 300, x: { min: 0, max: xmax, label: "Hours since the start of the run [h]" }, panels, markers, hover }) });
    }

    function render() {
      const lots = K.lots;
      if (!lots.length) { box.innerHTML = ""; return; }
      box.innerHTML = `<section class="card">
        <div class="card-head"><div class="htitle"><h2>Koji runs</h2><span class="help" data-tip="${esc(help)}">?</span></div></div>
        ${lots.map(k => `<div class="krun">
          <div class="khead"><b>${esc(k.name)}</b>
            ${k.run && k.run.imported ? `<span class="dim">${esc(span(k.run))} · copy from the import</span>`
            : k.run ? `<span class="dim">${esc(span(k.run))}</span>
              ${MINE(byOf(k.id)) ? `<span class="kbtns"><button class="kChange" data-k="${k.id}">Change</button><button class="kUnlink" data-k="${k.id}">Unlink</button></span>` : ""}`
              : `<span class="dim">no fermenter run linked${k.suggest ? " · suggestion below" : ""}</span>`}
          </div>
          ${(!k.run || pick === k.id) && MINE(byOf(k.id)) ? chooser(k) : ""}
          ${k.run ? runHtml(k) : ""}
        </div>`).join("")}
      </section>`;
      kojiCharts.length = 0;
      lots.filter(k => k.run && k.run.series.length).forEach(chart);
      box.querySelectorAll(".kpick").forEach(el => {
        const id = +el.dataset.k, get = wirePick(el, K.lots.find(k => k.id === id));
        el.querySelector(".kLink").onclick = () => { const run = get(); if (run) setRun(id, run); };
        const cancel = el.querySelector(".kCancel");
        if (cancel) cancel.onclick = () => { pick = null; render(); };
      });
      box.querySelectorAll(".kChange").forEach(bt => bt.onclick = () => { pick = +bt.dataset.k; render(); });
      box.querySelectorAll(".kUnlink").forEach(bt => bt.onclick = () => {
        if (confirm("Unlink this fermenter run from the lot? The log itself stays.")) setRun(+bt.dataset.k, null);
      });
    }

    return { load };
  }

  // ───────────────────────────────────────── stages & additions (plan vs actual)
  function additionsCard(box, b, A, reload) {
    let form = null;
    const pva = A.plan_vs_actual, names = A.stages.map(s => s.name);
    const pv0 = (act, plan, d = 0) => act == null
      ? `<span class="dim">${plan == null ? "–" : fx(plan, d)}</span>`
      : `${fx(act, d)} <span class="dim">/ ${fx(plan, d)}${plan != null && Math.abs(act - plan) >= 0.5 * 10 ** -d ? ` (${signed(act - plan, d)})` : ""}</span>`;
    const sc = v => v == null ? null : v / U.f;            // g / ml in the batch's unit
    const pv = (act, plan) => pv0(sc(act), sc(plan), U.big ? 2 : 0);

    // extras (acid, salts, yeast, …): one column each, logged / plan like the rice
    const exKey = e => e.name + "\u0000" + (e.unit || "");
    const exCols = [];
    const addCol = e => { const k = exKey(e); if (!exCols.some(c => c.k === k)) exCols.push({ k, name: e.name, unit: e.unit || "" }); };
    pva.stages.forEach(r => { r.planned.extras.forEach(addCol); if (r.actual) r.actual.extras.forEach(addCol); });
    pva.other.forEach(a => a.extras.forEach(addCol));
    const total = v => v.length ? v.reduce((x, y) => x + y, 0) : null;
    const exSum = (list, k) => total(list.filter(e => exKey(e) === k && e.amount != null).map(e => e.amount));
    const anyLogged = pva.stages.some(r => r.actual) || pva.other.length > 0;
    const totA = k => total(pva.stages.filter(r => r.actual).map(r => exSum(r.actual.extras, k))
      .concat(pva.other.map(a => exSum(a.extras, k))).filter(v => v != null));
    const totP = k => total(pva.stages.map(r => exSum(r.planned.extras, k)).filter(v => v != null));
    const dx = v => Math.abs(v) >= 100 ? 0 : Math.abs(v) >= 10 ? 1 : 2;
    const pvx = (logged, act, plan) => {
      if (!logged) return `<span class="dim">${plan == null ? "–" : fx(plan, dx(plan))}</span>`;
      if (act == null && plan == null) return "–";
      const d = dx(act ?? plan);
      return `${act == null ? "–" : fx(act, d)}${plan == null ? "" : ` <span class="dim">/ ${fx(plan, d)}</span>`}`;
    };
    // a cell with its name for the cards on the phone; nil: nothing planned or logged (left out there)
    const cell = (l, html, tag = "td", at = "") => `<${tag} data-l="${esc(l)}"${/^(<[^>]*>)*–(<[^>]*>)*$/.test(html) ? ' class="nil"' : ""}${at}>${html}</${tag}>`;
    const colL = { kak: `Kakemai [${U.g}]`, koji: `Koji [${U.g}]`, water: `Water [${U.ml}]` }, exL = c => c.name + (c.unit ? ` [${c.unit}]` : "");
    const mineral = c => {                           // dosed per litre of all water: the concentration reached
      const m = A.minerals.find(x => x.name === c.name && x.unit === c.unit);
      return m ? `Per litre of the water added: ${m.actual_per_l == null ? "–" : fx(m.actual_per_l, 3)} ${m.unit}/L (plan ${fx(m.planned_per_l, 3)})` : "";
    };

    function render() {
      if (!box.isConnected) return;
      box.innerHTML = `
        <section class="card">
          <div class="card-head"><div class="htitle"><h2>Stages &amp; additions</h2>
            <span class="help" data-tip="Logged additions against the plan. Rice and koji count as dry rice: amounts weighed from a lot are converted with the lot's own weight gain. Extras (acid, salts, yeast, …) have a column each, logged / plan. Once every stage is logged, ⓘ in the total row shows the concentration per litre of the water added. Once additions are logged, dissolution uses the amounts actually added, Tomezoe sets moromi day 1, and ΔBé over an addition is marked with a drop.">?</span></div>
            <div class="headbtns"><button id="aAdd" class="need-doc">+ Addition</button></div></div>
          <div id="aForm"></div>
          <div class="tablewrap"><table class="list mtable cards pva">
            <thead><tr><th>Stage</th><th>Plan day [d]</th><th>Logged</th><th title="dry rice, logged / plan">Kakemai [${U.g}]</th>
              <th title="dry rice, logged / plan">Koji [${U.g}]</th><th title="logged / plan">Water [${U.ml}]</th>
              ${exCols.map(c => `<th class="exh" title="logged / plan">${esc(c.name)}${c.unit ? ` [${esc(c.unit)}]` : ""}</th>`).join("")}</tr></thead>
            <tbody>${pva.stages.map(r => {
              const a = r.actual;
              return `<tr data-stage="${esc(r.name)}"${a ? ` data-add="${a.ids[0]}"` : ""}>
                <td class="nm"><b>${esc(r.name)}</b></td><td data-l="Plan day">${fx(r.day, 0)}</td>
                <td class="logd">${a ? a.ids.map(eid => { const e = A.additions.find(x => x.id === eid);
                  return e ? `<span class="evlink" data-ev="${eid}" title="Open this entry">${fmtDate(e.ts)}</span> <span class="dim">day ${fx(e.day, 1)}</span>` : ""; }).join("<br>") : ""}
                  ${!a || (a.water_ml == null && a.kakemai_g == null && a.koji_g == null && (r.planned.water_ml || r.planned.kakemai_g || r.planned.koji_g))
                    ? '<button class="x log need-doc" title="Log the rice, koji and water of this stage">log</button>' : ""}</td>
                ${cell(colL.kak, pv(a && a.kakemai_g, r.planned.kakemai_g))}${cell(colL.koji, pv(a && a.koji_g, r.planned.koji_g))}
                ${cell(colL.water, pv(a && a.water_ml, r.planned.water_ml))}
                ${exCols.map(c => cell(exL(c), pvx(!!a, a && exSum(a.extras, c.k), exSum(r.planned.extras, c.k)))).join("")}</tr>`;
            }).join("")}
            ${pva.other.map(a => `<tr data-add="${a.id}"><td class="nm">${esc(a.stage || "Other")}</td>${cell("Plan day", "–")}
              <td class="logd">${fmtDate(a.ts)} <span class="dim">day ${fx(a.day, 1)}</span></td>
              ${cell(colL.kak, U.n(a.kakemai_dry_g))}${cell(colL.koji, U.n(a.koji_dry_g))}${cell(colL.water, U.n(a.water_ml))}
              ${exCols.map(c => cell(exL(c), pvx(true, exSum(a.extras, c.k), null))).join("")}</tr>`).join("")}</tbody>
            <tfoot><tr><th class="nm">Total</th><th></th><th></th>
              ${cell(colL.kak, pv(pva.actual.kakemai_g, pva.planned.kakemai_g), "th")}${cell(colL.koji, pv(pva.actual.koji_g, pva.planned.koji_g), "th")}
              ${cell(colL.water, pv(pva.actual.water_ml, pva.planned.water_ml), "th")}
              ${exCols.map(c => { const m = mineral(c);
                return cell(exL(c), pvx(anyLogged, totA(c.k), totP(c.k)) + (m ? ' <span class="dim">ⓘ</span>' : ""), "th", m ? ` title="${esc(m)}"` : ""); }).join("")}</tr></tfoot>
          </table></div>
        </section>`;
      $("aAdd").onclick = () => open({ stage: null });
      box.querySelectorAll("tr[data-stage], tr[data-add]").forEach(tr => tr.onclick = ev => {
        const one = ev.target.closest("[data-ev]");                 // one of several entries of the stage
        if (ev.target.closest("button.log")) open({ stage: tr.dataset.stage });       // its rice and water still to log
        else if (one) open(A.additions.find(a => a.id === +one.dataset.ev));
        else if (tr.dataset.add) open(A.additions.find(a => a.id === +tr.dataset.add));
        else if (CAN("document")) open({ stage: tr.dataset.stage });
      });
      if (form) open(form.a, true);
    }

    function open(a, keep) {
      if (!INV) { loadInv().then(() => open(a, keep)); return; }
      form = { a };
      const fb = $("aForm"), isNew = a.id == null;
      const kLots = A.lots.filter(l => l.kind === "kakemai"), jLots = A.lots.filter(l => l.kind === "koji");
      const inPlan = names.includes(a.stage);
      // stage null = not chosen yet (take the next one due), "" = other
      const st = inPlan ? a.stage : isNew && a.stage == null ? nextStage() : null;
      const row = st ? pva.stages.find(r => r.name === st) || {} : {}, planned = row.planned || null;
      // a task adding one addition: just it; the stage's own: the additions planned with it (same day), not logged yet
      const only = isNew && a.add && planned ? planned.extras.filter(e => e.id === a.add) : null;
      const logged = new Set(row.actual ? row.actual.extras.map(e => e.name) : []);
      const ex = e => ({ ...e, amount: +e.amount.toFixed(2) });
      let d = a;
      if (only) {
        d = { stage: st, water_ml: null, kakemai_lot: null, kakemai_g: null, koji_lot: null, koji_g: null,
              extras: only.map(ex), note: "" };
      } else if (isNew) {                              // prefill from the plan and the lots
        const remaining = l => l.latest_g - l.used_g;
        const kl = kLots.filter(l => remaining(l) > 1).find(l => st && l.name.toLowerCase().includes(st.toLowerCase().slice(0, 4)));
        const jl = jLots.filter(l => remaining(l) > 1).pop();
        d = { stage: st || a.stage || "", water_ml: planned ? Math.round(planned.water_ml) : null,
              kakemai_lot: kl ? kl.id : null, kakemai_g: kl ? Math.round(remaining(kl)) : planned ? Math.round(planned.kakemai_g) : null,
              koji_lot: jl ? jl.id : null, koji_g: planned ? Math.round(planned.koji_g / (jl ? jl.dry_per_g : 1)) : null,
              extras: planned ? planned.extras.filter(e => !+e.offset && !logged.has(e.name)).map(ex) : [],
              note: "" };
      }
      const plannedNames = planned ? planned.extras.map(e => e.name) : [];
      const extras = d.extras.map(e => ({ ...e, on: true }))      // the other planned ones, not ticked
        .concat(planned && !only ? planned.extras.filter(e => !d.extras.some(x => x.name === e.name)).map(e => ({ ...ex(e), on: false })) : []);
      const v = n => n == null ? "" : n;
      const lotSel = (id, lots, sel) => `<select id="${id}"><option value="">— dry rice —</option>${lots.map(l =>
        `<option value="${l.id}"${l.id === sel ? " selected" : ""}>${esc(l.name)} (${l.latest_stage || "dry"})</option>`).join("")}</select>`;
      fb.innerHTML = `
        <div class="mform">
          <div class="mgroups">
            <div class="mgroup"><h3>${only ? esc(only.map(e => e.name).join(", ") || "Addition") : isNew ? "New addition" : "Addition"}</h3>
              <label>Stage<select id="aStage">${names.map(n => `<option${n === d.stage ? " selected" : ""}>${esc(n)}</option>`).join("")}
                <option value=""${names.includes(d.stage) ? "" : " selected"}>other …</option></select></label>
              <label id="aOtherL"${names.includes(d.stage) ? " hidden" : ""}>Name<input id="aOther" class="txt" value="${esc(names.includes(d.stage) ? "" : d.stage)}" placeholder="e.g. Yodan"></label>
              <label>Date &amp; time<input type="datetime-local" id="aTs" value="${localInput(a.ts || Date.now() / 1000)}"></label>
              <label>Water [${U.ml}]<input type="number" step="${U.step(1)}" id="aWater" value="${U.inp(d.water_ml)}"></label>
              <div class="sub">${planned ? `plan ${U.v(planned.water_ml)}` : ""}</div>
              <div class="sub" id="aWOut"></div>
              <div id="aWF"></div>
            </div>
            <div class="mgroup"><h3>Kakemai</h3>
              <label>From lot${lotSel("aKLot", kLots, d.kakemai_lot)}</label>
              <label>Amount [${U.g}]<input type="number" step="${U.step(1)}" id="aKG" value="${U.inp(d.kakemai_g)}"></label>
              <div class="sub" id="aKOut"></div>
            </div>
            <div class="mgroup"><h3>Koji</h3>
              <label>From lot${lotSel("aJLot", jLots, d.koji_lot)}</label>
              <label>Amount [${U.g}]<input type="number" step="${U.step(1)}" id="aJG" value="${U.inp(d.koji_g)}"></label>
              <div class="sub" id="aJOut"></div>
            </div>
            <div class="mgroup"><h3>Extras</h3>${LOTS_HINT}
              <div id="aEx">${extras.map((e, i) => exRow(e, i, plannedNames.includes(e.name))).join("")}</div>
              <button class="x" id="aExAdd" type="button">+ extra</button>
            </div>
          </div>
          <label class="notes">Note<textarea id="aNote" rows="2">${esc(a.note || "")}</textarea></label>
          <div class="btns"><button id="aSave" class="go">Save</button><button id="aCancel">Cancel</button>
            ${isNew ? "" : '<button id="aDel" class="stop">Delete</button>'}</div>
        </div>`;
      const lotOf = id => A.lots.find(l => l.id === +$(id).value);
      const hint = () => {
        // water alone: what it does right away (dilution), from the last measurement (sake/analysis.py now_basis)
        const N = A.now, w = U.read($("aWater").value) || 0, rice = (U.read($("aKG").value) || 0) + (U.read($("aJG").value) || 0);
        const at = new Date($("aTs").value).getTime() / 1000;
        let wt = "";
        if (isNew && N && N.water_l > 0 && w > 0 && !rice && !(at < N.ts)) {
          const f = N.water_l / (N.water_l + w / 1000), sg = 1 + (N.sg - 1) * f, be = (1 - 1 / sg) * 144.3;
          wt = `${ico("water")} right after mixing: Baumé <b>${fx(N.baume, 2)} → ${fx(be, 2)}</b>`
            + (N.abv != null ? ` · ABV <b>${fx(N.abv, 1)} → ${fx(N.abv * f, 1)} %</b>` : "")
            + ` · from the measurement of ${fmtDate(N.ts)}`;
        }
        $("aWOut").innerHTML = wt;
        const p = (pva.stages.find(r => r.name === $("aStage").value) || {}).planned || null;
        [["aKLot", "aKG", "aKOut", "kakemai_g"], ["aJLot", "aJG", "aJOut", "koji_g"]].forEach(([ls, gs, os, key]) => {
          const l = lotOf(ls), g = U.read($(gs).value);
          const dry = g == null ? null : g * (l ? l.dry_per_g : 1);
          let t = dry == null ? "" : `≙ <b>${U.m(dry)}</b> dry rice`;
          if (p) t += `${t ? " · " : ""}plan ${U.m(p[key])}` + (l ? ` → weigh <b>${U.m(p[key] / l.dry_per_g)}</b> of this lot` : "");
          if (l) t += ` · lot left ${U.m(l.latest_g - l.used_g + (isNew ? 0 : (d[key.replace("_g", "_lot")] === l.id ? d[key] || 0 : 0)))}`;
          $(os).innerHTML = t;
        });
      };
      fb.querySelectorAll("input, select, textarea").forEach(el => el.addEventListener("input", () => { setDirty(true); hint(); }));
      const water = waterLots($("aWF"), { rows: d.water_from || [], total: () => U.read($("aWater").value) || 0, plan: b.plan, fresh: isNew,
                                          onChange: () => setDirty(true) });
      $("aWater").addEventListener("input", () => water.refresh());
      $("aStage").onchange = () => {
        if (isNew) { open({ stage: $("aStage").value, ts: new Date($("aTs").value).getTime() / 1000 }, true); return; }
        $("aOtherL").hidden = names.includes($("aStage").value);
      };
      const exLots = new Map();                        // extra row -> its lot rows
      const mountEx = (row, e) => {
        const linked = itemOfUid(e.item), q = s => row.querySelector(s);
        const lr = lotRows(q(".exlots"), { want: ADD_CATS, prefer: linked ? [linked.id] : [], first: e.name,
          unit: () => q("[data-un]").value.trim() || "g", total: () => +q("[data-am]").value || 0, rows: e.lots || [],
          onChange: () => setDirty(true) });
        exLots.set(row, lr);
        q("[data-am]").addEventListener("input", () => lr.refresh());
        q("[data-un]").addEventListener("input", () => lr.refresh());
      };
      [...$("aEx").querySelectorAll(".exrow")].forEach((row, i) => mountEx(row, extras[i]));
      $("aExAdd").onclick = () => {
        $("aEx").insertAdjacentHTML("beforeend", exRow({ name: "", amount: null, unit: "g", on: true }, $("aEx").children.length, false));
        const row = $("aEx").lastElementChild;
        mountEx(row, { name: "", lots: [] });
        row.querySelector("[data-nm]").addEventListener("change", () => {     // a name typed: its item's lots
          const nm = row.querySelector("[data-nm]").value.trim();
          mountEx(row, { name: nm, lots: [] });
        });
      };
      const payload = () => ({
        ts: new Date($("aTs").value).getTime() / 1000, kind: "addition", note: $("aNote").value,
        data: {
          stage: $("aStage").value || $("aOther").value.trim(),
          water_ml: U.read($("aWater").value), kakemai_lot: $("aKLot").value, kakemai_g: U.read($("aKG").value),
          koji_lot: $("aJLot").value, koji_g: U.read($("aJG").value),
          extras: [...$("aEx").querySelectorAll(".exrow")].filter(r => r.querySelector("[data-on]").checked).map(r => ({
            name: r.querySelector("[data-nm]").value, amount: r.querySelector("[data-am]").value, unit: r.querySelector("[data-un]").value,
            lots: exLots.has(r) ? exLots.get(r).read() : [], item: r.querySelector("[data-item]").value || null })),
          water_from: water.read(),
          ...(a.task ? { task: a.task } : {}),
        },
      });
      const close = () => { form = null; fb.innerHTML = ""; setDirty(false); };
      $("aCancel").onclick = close;
      $("aSave").onclick = async () => {
        const p = payload();
        if (isNaN(p.ts)) { alert("Pick a date and time."); return; }
        if (!p.data.stage) { alert("Pick a stage or name the addition."); return; }
        try {
          invAfter(isNew ? await api("POST", `/api/batches/${b.id}/events`, p)
            : await api("PUT", `/api/batches/${b.id}/events/${a.id}`, p, a.updated));
          close(); await reload();
        } catch (e) { fail(e); }
      };
      if ($("aDel")) $("aDel").onclick = async () => {
        if (!confirm(`Delete the ${a.stage} addition?`)) return;
        try { await api("DELETE", `/api/batches/${b.id}/events/${a.id}`); INV = null; close(); await reload(); } catch (e) { fail(e); }
      };
      hint();
      if (!isNew) lockEntry(fb, a.id, "addition");
      if (!keep) fb.scrollIntoView({ behavior: "smooth", block: "start" });
    }

    function exRow(e, i, fromPlan) {
      return `<div class="exrow"><div class="exhead"><input type="checkbox" data-on${e.on ? " checked" : ""}><input type="hidden" data-item value="${esc(e.item || "")}">
        <input class="txt nm" data-nm value="${esc(e.name)}"${fromPlan ? " readonly" : ""} placeholder="name">
        <input type="number" step="any" data-am value="${e.amount ?? ""}"><input class="txt un" data-un value="${esc(e.unit || "g")}"></div>
        <div class="exlots"></div></div>`;
    }

    // first plan stage without a logged addition
    function nextStage() {
      const r = pva.stages.find(x => !x.actual);
      return r ? r.name : null;
    }

    render();
    // task: the schedule's task the entry does; add: the addition that task adds (the form has just it)
    return { open: (st, task, add) => open({ stage: st ?? null, ...(task ? { task } : {}), ...(add ? { add } : {}) }) };
  }

  // ───────────────────────────────────────── pressing, yield, dilution (sake/pressing.py)
  const LTR = v => v == null ? "–" : `${fx(v, 2)} L`;
  const YIELD_HELP = "Expected genshu: the plan's yield % of water + koji × 1.2 + kakemai × 1.4 in litres (the spreadsheet's reference volume), "
    + "amounts as logged, else the plan. Its ABV: the A/B line at the target Baumé, else the target ABV of the plan. "
    + "Log the pressed sake with its volume and ABV; several entries add up (e.g. free run and pressed), the ABV is averaged by volume. "
    + "The yield then shows against the plan, so you can adjust the template. "
    + "Dilution: water that brings the genshu to the bottling ABV; log it when added. Fermentation warnings end with pressing. "
    + "Pressing and dilution are logged under Stages → after pressing.";

  function yieldCard(box, b, A) {
    const Y = A.yield, P = Y.pressed, D = Y.dilution, E = Y.expected;
    const endLow = endName(b.plan).toLowerCase();
    const grainLbl = Y.grain_g > 0 ? "rice + grain" : "rice";       // additions marked as grain (nuruk …)
    const tile = (lbl, val, sub) => `<div class="stat"><div class="lbl">${lbl}</div><div class="val">${val}</div><div class="sub">${sub}</div></div>`;
    function tiles() {
      const t = [];
      if (!P) {
        t.push(tile("Genshu · expected", LTR(E.volume_l), `${fx(Y.yield_pct_plan, 0)} % of ${LTR(Y.base_l)}`));
        t.push(tile(`ABV at ${esc(endName(b.plan).toLowerCase())}`, E.abv == null ? "–" : `${fx(E.abv, 1)} %`,
          E.abv_source === "forecast" ? "forecast (A/B line)" : "target ABV of the plan"));
        t.push(tile(`Water to ${fx(Y.bottling_abv, 1)} %`, LTR(E.water_l), E.final_l == null ? "" : `→ ${LTR(E.final_l)} diluted`));
      } else {
        t.push(tile("Genshu", LTR(P.volume_l), `${fx(P.yield_pct, 0)} % yield (plan ${fx(Y.yield_pct_plan, 0)} %)`
          + (P.l_per_kg_rice != null ? ` · ${fx(P.l_per_kg_rice, 2)} L per kg ${grainLbl}` : "")));
        t.push(tile("ABV", P.abv == null ? "–" : `${fx(P.abv, 1)} %`, P.abv_source === "measured" ? `measured at ${esc(endLow)}`
          : P.abv_source ? `last measurement (none entered at ${esc(endLow)})` : `enter it with the ${esc(endLow)}`));
        if (P.kasu_g != null) t.push(tile("Sake kasu", `${fx(P.kasu_g / 1000, 2)} kg`, P.kasu_pct != null ? `${fx(P.kasu_pct, 0)} % of the ${grainLbl}` : ""));
        const tgt = `${fx(D.target_abv, 1)} %`;
        if (D.added_l > 0) t.push(tile(`Diluted to ${tgt}`, LTR(D.final_l), `${LTR(D.added_l)} water added`
          + (D.final_abv != null ? ` · ${fx(D.final_abv, 1)} % ${D.final_abv_source}` : "")
          + (D.open_l > 0.02 ? ` · ${LTR(D.open_l)} still to add` : "")));
        else t.push(tile(`Water to ${tgt}`, LTR(D.water_l), D.water_l == null ? "needs the ABV" : `→ ${LTR(P.volume_l + D.water_l)} diluted`));
      }
      return `<div class="stats">${t.join("")}</div>`;
    }

    box.innerHTML = `<section class="card">
      <div class="card-head"><div class="htitle"><h2>Yield</h2><span class="help" data-tip="${esc(YIELD_HELP)}">?</span></div></div>
      ${tiles()}
    </section>`;
  }

  // the form for a pressing or a dilution (After the pressing, sake/pressing.py); ev.task: the schedule task it does
  function pressForm(fb, b, A, ev, reload, onClose, keep) {
    const Y = A.yield, P = Y.pressed, D = Y.dilution, endLow = endName(b.plan).toLowerCase();
    const lastAbv = (() => { const r = [...A.rows].reverse().find(x => !x.excluded && x.abv != null); return r ? r.abv : null; })();
    {
      const isNew = ev.id == null, press = ev.kind === "press";
      const v = x => x == null ? "" : x;
      const x = isNew ? (press ? {} : { water_ml: D && D.open_l ? Math.round(D.open_l * 1000) : null,
                                       target_abv: D ? D.target_abv : Y.bottling_abv }) : ev.data || {};
      fb.innerHTML = `<div class="mform"><div class="mgroups"><div class="mgroup">
          <h3>${press ? esc(endName(b.plan)) : "Dilution"}</h3>
          <label>Date &amp; time<input type="datetime-local" id="yTs" value="${localInput(ev.ts || Date.now() / 1000)}"></label>
          ${press ? `<label>Pressed sake [L]<input type="number" step="0.01" id="yVol" value="${v(x.volume_l)}"></label>
            <label>ABV [%]<input type="number" step="0.1" id="yAbv" value="${v(x.abv)}"${lastAbv != null ? ` placeholder="last measured ${fx(lastAbv, 1)}"` : ""}></label>
            <label>Sake kasu [${U.g}]<input type="number" step="${U.step(1)}" id="yKasu" value="${U.inp(x.kasu_g)}"></label>
            ${products("kasu").length || x.kasu_item || INV.items.length ? `<label>Kasu into the inventory${productSelect('id="yKasuItem"', "kasu",
              isNew ? ((products("kasu")[0] || {}).id || "") : x.kasu_item, "Sake kasu")}</label>` : ""}`
          : `<label>Water added [${U.ml}]<input type="number" step="${U.step(1)}" id="yWater" value="${U.inp(x.water_ml)}"></label>
            <label>Bottling ABV [%]<input type="number" step="0.1" id="yTgt" value="${v(x.target_abv)}"></label>
            <label>ABV measured afterwards [%]<input type="number" step="0.1" id="yAbv" value="${v(x.abv)}"></label>
            <div class="sub" id="yCalc"></div>
            <div id="yWF"></div>`}
        </div></div>
        <label class="notes">Note<textarea id="yNote" rows="2">${esc(ev.note || "")}</textarea></label>
        <div class="btns"><button id="ySave" class="go">Save</button><button id="yCancel">Cancel</button>
          ${isNew ? "" : '<button id="yDel" class="stop">Delete</button>'}</div></div>`;
      const calc = () => {                              // water for the whole genshu to the chosen ABV
        if (press || !$("yCalc")) return;
        const t = +$("yTgt").value;
        $("yCalc").innerHTML = P && P.abv != null && t > 0
          ? `${fx(P.volume_l, 2)} L at ${fx(P.abv, 1)} % → ${fx(t, 1)} %: <b>${U.v(Math.max(0, P.volume_l * (P.abv / t - 1)) * 1000)}</b> water in total` : "";
      };
      fb.querySelectorAll("input, textarea").forEach(el => el.addEventListener("input", () => { setDirty(true); calc(); }));
      const water = $("yWF") ? waterLots($("yWF"), { rows: x.water_from || [], total: () => U.read($("yWater").value) || 0, fresh: isNew,
                                                     onChange: () => setDirty(true) }) : null;
      if (water) $("yWater").addEventListener("input", () => water.refresh());
      calc();
      const close = () => { fb.innerHTML = ""; setDirty(false); onClose(); };
      $("yCancel").onclick = close;
      $("ySave").onclick = async () => {
        const ts = new Date($("yTs").value).getTime() / 1000;
        if (isNaN(ts)) { alert("Pick a date and time."); return; }
        const kasuItem = $("yKasuItem") ? ($("yKasuItem").value === "new" ? "new" : +$("yKasuItem").value || null) : (x.kasu_item || null);
        const data = press ? { volume_l: $("yVol").value, abv: $("yAbv").value, kasu_g: U.read($("yKasu").value), kasu_item: kasuItem }
          : { water_ml: U.read($("yWater").value), target_abv: $("yTgt").value, abv: $("yAbv").value, water_from: water ? water.read() : [] };
        const task = ev.task || x.task;                  // the schedule task it does
        const body = { ts, kind: ev.kind, data: { ...data, ...(task ? { task } : {}) }, note: $("yNote").value };
        try {
          invAfter(isNew ? await api("POST", `/api/batches/${b.id}/events`, body)
            : await api("PUT", `/api/batches/${b.id}/events/${ev.id}`, body, ev.updated));
          close(); await reload();
        } catch (e) { fail(e); }
      };
      if ($("yDel")) $("yDel").onclick = async () => {
        if (!confirm(`Delete this ${press ? endLow : "dilution"}?`)) return;
        try { await api("DELETE", `/api/batches/${b.id}/events/${ev.id}`); INV = null; close(); await reload(); } catch (e) { fail(e); }
      };
      if (!isNew) lockEntry(fb, ev.id, press ? endLow : "dilution");
      if (!keep) fb.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }

  // ───────────────────────────────────────── after pressing (sake/finishing.py)
  const METHODS = { filtration: ["charcoal (sumi)", "paper", "cloth", "membrane"],
                    hiire: ["in the bottle", "heat exchanger", "pot / water bath"],
                    oribiki: ["siphon", "tap above the sediment"], storage: [], bottling: [], other: [] };
  const SAMPLE_LBL = { genshu: "Genshu", diluted: "Diluted", stored: "Stored", bottled: "Bottled" };
  const FIN_HELP = "What happens to the sake after the pressing, in time order: racking (ori-biki, off the sediment), "
    + "filtration, pasteurisation (hiire: temperature and how long it is held), maturation, bottling. With each step you can enter "
    + "the volume left in the tank afterwards; the table shows it along the way, with the pressing and the dilution "
    + "(logged here too; several pressings add up, e.g. free run and pressed). Tasks of the schedule that log a step are done when "
    + "it is logged, its stage takes the date and the later stages follow. Bottling takes the bottles (size × count) and an optional lot code; what is bottled leaves the tank. "
    + "With the inventory: each bottle size can go into a product item as a lot (code: the lot code, else the batch's name; "
    + "price: the batch's costs per bottle), and the bottles, closures and labels used are booked from their lots.";
  const ANA_HELP = "Analyses of the finished sake (genshu, diluted, stored or bottled), apart from the moromi measurements: "
    + "they do not enter the course or the forecast. The density and the ABV by the ways of the moromi measurements: SG, Baumé "
    + "and SMV (nihonshu-do) from one density reading; the ABV measured directly or from Brix and SG (with this batch's calibration), "
    + "with both the one chosen counts and the other is a comparison. Acidity as san-do and amino acidity as amino-san-do: "
    + "ml of 0.1 N NaOH per 10 ml sake; titrated with another sample volume or NaOH (Instruments), the ml are converted. The map places each analysis by SMV (left sweeter, right drier) and acidity "
    + "(higher = richer, lower = lighter); the cross marks SMV 0 and acidity 1.4 as an orientation only.";

  const bottlesText = bs => (bs || []).map(x => `${x.count} × ${x.size_ml >= 1000 ? fx(x.size_ml / 1000, 2) + " L" : fx(x.size_ml, 0) + " ml"}`).join(", ");

  function stepDetails(d) {
    const t = [];
    if (d.step === "bottling") {
      if (d.bottles) t.push(bottlesText(d.bottles) + (d.bottles.some(x => x.inv_item) ? " " + ico("inventory") : ""));
      if (d.lot) t.push(`lot ${esc(d.lot)}`);
    }
    if (d.temp_c != null) t.push(`${d.pu ? "peak " : ""}${fx(d.temp_c, 1)} °C`);
    if (d.pu && d.pu.result && d.pu.result.pu != null) t.push(`${fx(d.pu.result.pu, 1)} PU${d.pu.result.reached ? "" : " (below " + fx(d.pu.result.target, 0) + ")"}`);
    if (d.hold_min != null) t.push(`${fx(d.hold_min, d.hold_min < 10 && d.hold_min % 1 ? 1 : 0)} min held`);
    if (d.method) t.push(esc(d.method));
    if (d.vessel) t.push(esc(d.vessel));
    return t.join(" · ");
  }

  function finishCard(box, b, A, reload) {
    let form = null;
    const F = A.finishing, endN = endName(b.plan);
    const tile = (lbl, val, sub) => `<div class="stat"><div class="lbl">${lbl}</div><div class="val">${val}</div><div class="sub">${sub}</div></div>`;

    function tiles() {
      if (!F.steps.length) return "";
      const last = [...F.steps].reverse().find(x => x.kind === "step");
      const t = [tile("In the tank", LTR(F.tank_l), F.tank_l == null ? `enter the ${esc(endN.toLowerCase())} first` : "after the last entry")];
      if (F.bottled_l > 0) t.push(tile("Bottled", LTR(F.bottled_l), bottlesText(F.bottles)));
      if (last) t.push(tile("Last step", esc(last.label), `${fmtDate(last.ts)}${stepDetails(last.data) ? " · " + stepDetails(last.data) : ""}`));
      return `<div class="stats">${t.join("")}</div>`;
    }

    function table() {
      if (!F.steps.length) return "";
      return `<div class="tablewrap"><table class="list mtable ytable">
        <thead><tr><th>Time</th><th>Step</th><th>Details</th><th>In the tank [L]</th><th>Change [L]</th><th>Note</th></tr></thead>
        <tbody>${F.steps.map(x => {
          const d = x.data, lbl = x.kind === "press" ? esc(endN) : x.kind === "dilution" ? "Dilution" : esc(x.label);
          const det = x.kind === "press" ? `${LTR(d.volume_l)} pressed` : x.kind === "dilution" ? `${U.v(d.water_ml)} water` : stepDetails(d);
          const ch = x.change_l == null || Math.abs(x.change_l) < 0.005 ? "" : signed(x.change_l, 2);
          return `<tr data-st="${x.id}">
            <td>${fmtDate(x.ts)}</td><td class="nm">${lbl}</td><td class="nm">${det}</td>
            <td>${x.tank_l == null ? "–" : fx(x.tank_l, 2)}</td><td>${ch}</td><td class="nm">${esc(x.note)}</td></tr>`; }).join("")}</tbody></table></div>`;
    }

    function render() {
      if (!box.isConnected) return;
      const pressed = !!A.yield.pressed;
      box.innerHTML = `<section class="card">
        <div class="card-head"><div class="htitle"><h2>${esc(endN)} &amp; after</h2><span class="help" data-tip="${esc(FIN_HELP)}">?</span></div>
          <div class="headbtns need-doc"><button id="fsPress">+ ${esc(endN)}</button>${pressed ? '<button id="fsDil">+ Dilution</button>' : ""}<button id="fsAdd">+ Step</button></div></div>
        <div id="fsForm"></div>
        ${tiles()}
        ${table()}
      </section>`;
      $("fsPress").onclick = () => open({ kind: "press" });
      if ($("fsDil")) $("fsDil").onclick = () => open({ kind: "dilution" });
      if ($("fsAdd")) $("fsAdd").onclick = () => open({ kind: "step", data: { step: F.steps.some(x => x.data.step === "oribiki") ? "hiire" : "oribiki" } });
      box.querySelectorAll("tr[data-st]").forEach(tr => tr.onclick = () => {
        const x = F.steps.find(s => s.id === +tr.dataset.st);
        open({ id: x.id, ts: x.ts, kind: x.kind, data: x.data, note: x.note });
      });
      if (form) open(form.ev, true);
    }

    function open(ev, keep) {
      if (!INV) { loadInv().then(() => open(ev, keep)); return; }
      form = { ev };
      if (ev.kind === "press" || ev.kind === "dilution") {
        pressForm($("fsForm"), b, A, ev, reload, () => { form = null; }, keep);
        return;
      }
      const fb = $("fsForm"), isNew = ev.id == null, d0 = ev.data || {};
      const v = x => x == null ? "" : x;
      let bottles = (d0.bottles || []).map(x => ({ ...x }));
      if (!bottles.length) bottles = [{ size_ml: 720, count: null, inv_item: productFor(720) }];
      let pack = (d0.pack || []).map(x => ({ ...x })), packAuto = isNew && !pack.length;   // proposed until changed by hand
      const withInv = INV.items.length > 0;
      const fields = st => {
        const m = METHODS[st] || [];
        return `
          ${st === "other" ? `<label>Name<input class="txt" id="fsName" maxlength="60" value="${esc(v(d0.name))}" placeholder="e.g. Fining"></label>` : ""}
          ${st === "bottling" ? `<div class="bottles">${bottles.map((x, i) => `<div class="tdline">
              <label>Bottle [ml]<input type="number" step="1" data-bs="${i}" list="fsSizes" value="${v(x.size_ml)}"></label>
              <label>Count<input type="number" step="1" min="0" data-bc="${i}" value="${v(x.count)}"></label></div>
              ${withInv || x.inv_item ? `<label class="fsprod">Into the inventory${productSelect(`data-bi="${i}"`, "sake", x.inv_item,
                x.size_ml ? `Sake ${sizeName(x.size_ml)}` : "", x.size_ml)}</label>` : ""}`).join("")}
              <datalist id="fsSizes"><option value="180"><option value="300"><option value="500"><option value="720"><option value="1800"></datalist>
              <button id="fsMore" type="button">+ Bottle size</button></div>
            <label>Lot code<input class="txt" id="fsLot" maxlength="60" value="${esc(v(d0.lot))}" placeholder="${LOTS_REQ ? "needed without product items" : "optional"}"></label>
            ${withInv || pack.length ? `<div class="fspack"><div class="sub"><b>Packaging from the inventory</b></div>
              <div id="fsPack">${packRows(pack)}</div></div>` : ""}
            <label>Or the volume bottled [L]<input type="number" step="0.01" id="fsVol" value="${v(d0.bottles ? null : d0.volume_l)}"></label>`
          : `<label>In the tank afterwards [L]<input type="number" step="0.01" id="fsVol" value="${v(d0.volume_l)}" placeholder="optional"></label>`}
          ${st === "hiire" || st === "storage" ? `<label>Temperature [°C]<input type="number" step="0.1" id="fsTemp" value="${v(d0.temp_c)}"></label>` : ""}
          ${st === "hiire" ? `<label>Held for [min]<input type="number" step="0.5" id="fsHold" value="${v(d0.hold_min)}"></label>
            <div class="fspu">${d0.pu ? `<span><b>${fx(d0.pu.result.pu, 1)} PU</b> ${d0.pu.mode === "readings" ? "measured" : "planned"}${d0.pu.result.reached ? " ✓" : ""}
              · ${fx(d0.pu.result.minutes, 0)} min</span>` : "<span>No PU yet</span>"}
              <button type="button" id="fsPU">${d0.pu ? "Change PU …" : "Calculate PU …"}</button>${d0.pu ? '<button type="button" id="fsPUx">Remove PU</button>' : ""}</div>` : ""}
          ${st === "storage" ? `<label>Vessel<input class="txt" id="fsVessel" maxlength="60" value="${esc(v(d0.vessel))}" placeholder="e.g. glass carboy, 5 °C fridge"></label>` : ""}
          ${st !== "bottling" && st !== "storage" ? `<label>Method<input class="txt" id="fsMethod" maxlength="60" list="fsMeth" value="${esc(v(d0.method))}" placeholder="optional">
            <datalist id="fsMeth">${m.map(x => `<option value="${esc(x)}">`).join("")}</datalist></label>` : ""}`;
      };
      const draw = st => {
        fb.innerHTML = `<div class="mform"><div class="mgroups"><div class="mgroup">
            <h3>${isNew ? "New step" : "Step"}</h3>
            <label>Step<select id="fsStep">${Object.entries(STEP_LBL).filter(([k]) => k !== "other" || d0.step === "other").map(([k, l]) => `<option value="${k}"${k === st ? " selected" : ""}>${l}</option>`).join("")}</select></label>
            <label>Date &amp; time<input type="datetime-local" id="fsTs" value="${localInput(ev.ts || Date.now() / 1000)}"></label>
          </div><div class="mgroup"><h3>${STEP_LBL[st]}</h3>${fields(st)}</div></div>
          <label class="notes">Note<textarea id="fsNote" rows="2">${esc(ev.note || "")}</textarea></label>
          <div class="btns"><button id="fsSave" class="go">Save</button><button id="fsCancel">Cancel</button>
            ${isNew ? "" : '<button id="fsDel" class="stop">Delete</button>'}</div></div>`;
        const keepBottles = () => {
          fb.querySelectorAll("[data-bs]").forEach(el => {
            const i = +el.dataset.bs, sel = fb.querySelector(`[data-bi="${i}"]`);
            bottles[i] = { size_ml: el.value === "" ? null : +el.value, count: fb.querySelector(`[data-bc="${i}"]`).value === "" ? null : +fb.querySelector(`[data-bc="${i}"]`).value,
                           inv_item: sel ? (sel.value === "new" ? "new" : +sel.value || null) : bottles[i].inv_item };
          });
          if ($("fsPack")) pack = readPackAll();
        };
        const readPackAll = () => [...$("fsPack").querySelectorAll(".wfrow")].map(r => ({
          inv_lot: +r.querySelector("[data-plot]").value || null, lot_ref: r.querySelector("[data-pref]").value.trim(),
          qty: r.querySelector("[data-pqty]").value === "" ? null : +r.querySelector("[data-pqty]").value }));
        const wirePack = () => {
          const box = $("fsPack");
          if (!box) return;
          const touched = () => { packAuto = false; setDirty(true); };
          box.querySelectorAll("[data-pdel]").forEach(bt => bt.onclick = () => { bt.closest(".wfrow").remove(); touched(); });
          box.querySelectorAll("input, select").forEach(el => el.addEventListener("input", touched));
          box.querySelectorAll(".wfrow").forEach(row => { lockRef(row); row.querySelector("select").addEventListener("input", () => lockRef(row)); });
          box.querySelector("[data-padd]").onclick = () => {
            box.querySelector("[data-prows]").insertAdjacentHTML("beforeend", box.querySelector("[data-ptpl]").innerHTML); touched(); wirePack();
          };
        };
        const repropose = () => {                        // follow the bottles until the packaging is changed by hand
          if (!packAuto || !$("fsPack")) return;
          keepBottles();
          pack = proposePack(bottles);
          $("fsPack").innerHTML = packRows(pack); wirePack();
        };
        wirePack();
        fb.querySelectorAll("[data-bc]").forEach(el => el.addEventListener("input", repropose));
        fb.querySelectorAll("[data-bs]").forEach(el => el.addEventListener("change", () => {   // the size picks the item
          keepBottles();
          const i = +el.dataset.bs;
          if (!bottles[i].inv_item || bottles[i].inv_item === "new" || productFor(bottles[i].size_ml)) bottles[i].inv_item = productFor(bottles[i].size_ml) || (bottles[i].inv_item === "new" ? "new" : null);
          ev.note = $("fsNote").value; ev.ts = new Date($("fsTs").value).getTime() / 1000 || ev.ts; d0.lot = val("fsLot");
          draw(st); repropose();
        }));
        if ($("fsPU")) $("fsPU").onclick = () => {     // to the pasteurisation module, back with the PU
          const ts = new Date($("fsTs").value).getTime() / 1000;
          const data = { step: "hiire", volume_l: val("fsVol"), temp_c: val("fsTemp") === "" ? null : +val("fsTemp"),
                         hold_min: val("fsHold") === "" ? null : +val("fsHold"), method: val("fsMethod"), pu: d0.pu,
                         ...(ev.task || d0.task ? { task: ev.task || d0.task } : {}) };
          setDirty(false); form = null;
          window.pasteurLink({ batch: b.id, name: b.name, event: ev.id ?? null, updated: ev.updated, ts: isNaN(ts) ? null : ts, note: $("fsNote").value,
                               data, back: location.hash.slice(1) });
        };
        if ($("fsPUx")) $("fsPUx").onclick = () => {
          if (!confirm("Remove the PU from this step? (Saved with the step.)")) return;
          delete d0.pu; ev.note = $("fsNote").value; ev.ts = new Date($("fsTs").value).getTime() / 1000 || ev.ts;
          d0.temp_c = val("fsTemp"); d0.hold_min = val("fsHold"); d0.method = val("fsMethod"); d0.volume_l = val("fsVol");
          draw(st); setDirty(true);
        };
        $("fsStep").onchange = () => { keepBottles(); ev.ts = new Date($("fsTs").value).getTime() / 1000 || ev.ts; ev.note = $("fsNote").value; draw($("fsStep").value); };
        if ($("fsMore")) $("fsMore").onclick = () => { keepBottles(); bottles.push({ size_ml: null, count: null }); ev.note = $("fsNote").value; d0.lot = val("fsLot"); draw(st); };
        fb.querySelectorAll("input, textarea, select").forEach(el => el.addEventListener("input", () => setDirty(true)));
        const close = () => { form = null; fb.innerHTML = ""; setDirty(false); };
        $("fsCancel").onclick = close;
        const val = id => $(id) ? $(id).value : null;
        $("fsSave").onclick = async () => {
          const ts = new Date($("fsTs").value).getTime() / 1000;
          if (isNaN(ts)) { alert("Pick a date and time."); return; }
          keepBottles();
          const data = { step: st, volume_l: val("fsVol"), temp_c: val("fsTemp"), hold_min: val("fsHold"), method: val("fsMethod"),
                         vessel: val("fsVessel"), name: val("fsName"), lot: val("fsLot"),
                         bottles: st === "bottling" ? bottles.filter(x => x.size_ml && x.count) : undefined,
                         pu: st === "hiire" ? d0.pu : undefined,
                         pack: st === "bottling" && $("fsPack") ? readPack($("fsPack")) : undefined };
          const task = ev.task || d0.task;                // the schedule task it does
          const body = { ts, kind: "step", data: { ...data, ...(task ? { task } : {}) }, note: $("fsNote").value };
          try {
            invAfter(isNew ? await api("POST", `/api/batches/${b.id}/events`, body)
              : await api("PUT", `/api/batches/${b.id}/events/${ev.id}`, body, ev.updated));
            close(); await reload();
          } catch (e) { fail(e); }
        };
        if ($("fsDel")) $("fsDel").onclick = async () => {
          if (!confirm(`Delete this step (${STEP_LBL[st]})?`)) return;
          try { await api("DELETE", `/api/batches/${b.id}/events/${ev.id}`); INV = null; close(); await reload(); } catch (e) { fail(e); }
        };
      };
      draw(d0.step || "oribiki");
      if (!isNew) lockEntry(fb, ev.id, "step");
      if (!keep) fb.scrollIntoView({ behavior: "smooth", block: "start" });
    }

    render();
    return { open };
  }

  // SMV / acidity map of the analyses (svg)
  function smvMap(rows) {
    const pts = rows.filter(r => r.smv != null && r.acidity != null);
    if (!pts.length) return "";
    const W = 420, H = 260, pad = 34;
    const xs = pts.map(p => p.smv), ys = pts.map(p => p.acidity);
    const x0 = Math.min(-8, ...xs) - 1, x1 = Math.max(12, ...xs) + 1, y0 = Math.min(0.6, ...ys) - 0.1, y1 = Math.max(2.4, ...ys) + 0.1;
    const X = v => pad + (v - x0) / (x1 - x0) * (W - 2 * pad), Y = v => H - pad - (v - y0) / (y1 - y0) * (H - 2 * pad);
    const ticks = (a, b, st) => { const t = []; for (let v = Math.ceil(a / st) * st; v <= b; v += st) t.push(+v.toFixed(2)); return t; };
    const corner = (x, y, anchor, txt) => `<text x="${x}" y="${y}" text-anchor="${anchor}" class="q">${txt}</text>`;
    return `<svg class="smvmap" viewBox="0 0 ${W} ${H}" role="img" aria-label="SMV and acidity of the analyses">
      ${ticks(x0, x1, 5).map(v => `<line x1="${X(v)}" x2="${X(v)}" y1="${pad}" y2="${H - pad}" class="grid"/><text x="${X(v)}" y="${H - pad + 14}" text-anchor="middle">${v > 0 ? "+" + v : v}</text>`).join("")}
      ${ticks(y0, y1, 0.5).map(v => `<line x1="${pad}" x2="${W - pad}" y1="${Y(v)}" y2="${Y(v)}" class="grid"/><text x="${pad - 5}" y="${Y(v) + 4}" text-anchor="end">${v.toFixed(1)}</text>`).join("")}
      <line x1="${X(0)}" x2="${X(0)}" y1="${pad}" y2="${H - pad}" class="mid"/><line x1="${pad}" x2="${W - pad}" y1="${Y(1.4)}" y2="${Y(1.4)}" class="mid"/>
      ${corner(pad + 4, pad + 12, "start", "sweet · rich")}${corner(W - pad - 4, pad + 12, "end", "dry · rich")}
      ${corner(pad + 4, H - pad - 6, "start", "sweet · light")}${corner(W - pad - 4, H - pad - 6, "end", "dry · light")}
      <text x="${W / 2}" y="${H - 4}" text-anchor="middle" class="ax">SMV (nihonshu-do)</text>
      <text x="10" y="${H / 2}" text-anchor="middle" class="ax" transform="rotate(-90 10 ${H / 2})">Acidity</text>
      ${pts.map((p, i) => `<circle cx="${X(p.smv)}" cy="${Y(p.acidity)}" r="${i === pts.length - 1 ? 6 : 4}" class="${i === pts.length - 1 ? "last" : "pt"}">
        <title>${fmtDate(p.ts)}${p.sample ? " · " + SAMPLE_LBL[p.sample] : ""}: SMV ${signed(p.smv, 1)}, acidity ${fx(p.acidity, 2)}</title></circle>`).join("")}
    </svg>`;
  }

  function sakeAnalysesCard(box, b, A, ins, reload) {
    let form = null;
    const F = A.finishing, R = F.analyses, L = F.latest;
    const tile = (lbl, k, d, sub = "") => L[k] ? `<div class="stat"><div class="lbl">${lbl}</div><div class="val">${k === "smv" ? signed(L[k].value, d) : fx(L[k].value, d)}${k === "abv" ? " %" : ""}</div><div class="sub">${fmtDate(L[k].ts)}${sub}</div></div>` : "";
    const src = (r, k) => {                                // the way of the value, the other ABV as a comparison
      const t = k === "abv" ? wayLabel(ins, "abv", r.abv_by, r.abv_name)
        + (r.abv_alt != null ? ` · ${wayLabel(ins, "abv", r.abv_alt_by, r.abv_name)}: ${fx(r.abv_alt, 1)} %` : "")
        : r.density_by ? wayLabel(ins, "density", r.density_by) : "";
      return t && t !== "–" ? ` title="${esc(t)}"` : "";
    };

    function render() {
      if (!box.isConnected) return;
      box.innerHTML = `<section class="card">
        <div class="card-head"><div class="htitle"><h2>Sake analyses</h2><span class="help" data-tip="${esc(ANA_HELP)}">?</span></div>
          <div class="headbtns"><button id="saAdd" class="go need-doc">+ Analysis</button></div></div>
        <div id="saForm"></div>
        ${R.length ? `<div class="stats">${tile("ABV", "abv", 1)}${tile("SMV", "smv", 1)}${tile("Acidity", "acidity", 2)}${tile("Amino acidity", "amino", 2)}${tile("pH", "ph", 2)}${tile("Glucose", "glucose", 2, " · %")}</div>
          <div class="sakegrid">
          <div class="tablewrap"><table class="list mtable">
          <thead><tr><th>Time</th><th>Sample</th><th>ABV [%]</th><th>SMV</th><th>Baumé</th><th>Acidity</th><th>Amino</th><th>pH</th><th>Note</th></tr></thead>
          <tbody>${R.map(r => `<tr data-an="${r.id}"><td>${fmtDate(r.ts)}</td><td>${r.sample ? SAMPLE_LBL[r.sample] : "–"}</td>
            <td${src(r, "abv")}>${fx(r.abv, 1)}${r.abv_source === "calculated" ? "*" : ""}</td>
            <td${src(r, "smv")}>${r.smv == null ? "–" : signed(r.smv, 1)}${r.smv_source === "calculated" ? "*" : ""}</td>
            <td>${fx(r.baume, 2)}</td><td>${fx(r.acidity, 2)}</td><td>${fx(r.amino, 2)}</td><td>${fx(r.ph, 2)}</td>
            <td class="nm">${esc(r.note)}</td></tr>`).join("")}</tbody></table></div>${smvMap(R)}</div>
          ${R.some(r => r.abv_source === "calculated" || r.smv_source === "calculated") ? '<p class="hint">* computed: ABV from Brix + SG, SMV from the density reading (the tooltip names the way)</p>' : ""}`
        : ""}
      </section>`;
      $("saAdd").onclick = () => open({ kind: "analysis", data: { sample: F.steps.some(x => x.kind === "dilution") ? "diluted" : "genshu" } });
      box.querySelectorAll("tr[data-an]").forEach(tr => tr.onclick = () => {
        const r = R.find(x => x.id === +tr.dataset.an);
        open({ id: r.id, ts: r.ts, kind: "analysis", data: r.data, note: r.note });
      });
      if (form) open(form.ev);
    }

    function open(ev) {
      form = { ev };
      const isNew = ev.id == null, d = ev.data || {};
      const v = x => x == null ? "" : x, titr = titrOf(d, ins), prev = R[R.length - 1];
      const w = waysStart(d, prev || [...A.rows].reverse().find(r => !r.excluded && (r.density_by || r.abv_by)), ins, isNew);
      const last = isNew && prev ? { sg: prev.sg, baume: prev.baume, smv: prev.smv, abv: prev.abv } : {}, ld = isNew && prev ? prev.data : {};
      const W = waysSheet("sa", d, w, ins, { flask: d.flask, empty: d.flask_empty_g, water: d.flask_water_g }, last);
      const num = id => numIn($(id));
      const bodyOf = ts => {
        const data = { sample: $("saSample").value, temp_c: num("saTemp"), brix: num("saBrix"), ...waysData("sa"),
                       ...acidData("sa", titr), ph: num("saPh"), glucose: num("saGlc") };
        return { ts, kind: "analysis", data, note: $("saNote").value };
      };
      const sh = sheet($("saForm"), {
        title: isNew ? "New sake analysis" : "Sake analysis", isNew,
        sub: `<span>${esc(b.name)}</span><input type="datetime-local" id="saTs" aria-label="Date and time" value="${localInput(ev.ts || Date.now() / 1000)}">`,
        body: `<label>Sample<select id="saSample"><option value="">–</option>${Object.entries(SAMPLE_LBL).map(([k, l]) => `<option value="${k}"${k === d.sample ? " selected" : ""}>${l}</option>`).join("")}</select></label>
          ${W.density}
          <div class="two">${bigNum("saBrix", "Brix", "°Bx", d.brix, "0.1", ld.brix)}${bigNum("saTemp", "Temperature", "°C", d.temp_c, "0.1", ld.temp_c)}</div>
          ${W.abv}
          <div class="fieldset"><div class="flbl">Acids &amp; more</div>${acidFields("sa", d, titr)}
            <div class="two"><label>pH<input type="number" inputmode="decimal" step="any" id="saPh" value="${v(d.ph)}"></label>
              <label>Glucose [%]<input type="number" inputmode="decimal" step="any" id="saGlc" value="${v(d.glucose)}"></label></div></div>
          <label class="notes">Note<textarea id="saNote" rows="2">${esc(ev.note || "")}</textarea></label>`,
      }, {
        closed: () => { form = null; },
        save: async () => {
          const ts = new Date($("saTs").value).getTime() / 1000;
          if (isNaN(ts)) { alert("Pick a date and time."); return false; }
          if (isNew) await api("POST", `/api/batches/${b.id}/events`, bodyOf(ts));
          else await api("PUT", `/api/batches/${b.id}/events/${ev.id}`, bodyOf(ts), ev.updated);
          return true;
        },
        remove: async () => {
          if (!confirm("Delete this analysis?")) return false;
          await api("DELETE", `/api/batches/${b.id}/events/${ev.id}`);
          return true;
        },
        done: reload,
      });
      if (!isNew) lockEntry(sh.dlg, ev.id, "analysis");
      wireAcids("sa", titr);
      wireWaysSheet("sa", ins, () => {});
      $("saTitr").onclick = () => {                              // to the titration, back with the acids
        const t0 = new Date($("saTs").value).getTime() / 1000, ts = isNaN(t0) ? Date.now() / 1000 : t0;
        const body = bodyOf(ts), sample = SAMPLE_LBL[$("saSample").value] || "Sake";
        setDirty(false); form = null;
        window.titrationLink({ batch: b.id, name: b.name, event: ev.id ?? null, updated: ev.updated, ts, what: "sake analysis", body,
          smv: body.data.smv ?? null, abv: body.data.abv ?? null, sample, lab_id: d.lab_id || null,
          back: location.hash.slice(1) });
      };
    }

    render();
  }

  // ───────────────────────────────────────── entry forms as a dialog (measurement, note, sake analysis; inventory.js: lot, partner)
  // box: the form's place in the page, so a dialog goes with its page. on: {save, remove, closed}
  function sheet(box, { title, sub, body, live, isNew, wide }, on) {
    const from = document.activeElement, was = dirty;   // was: something else on the page is not saved yet
    let touched = false;
    box.innerHTML = `<dialog class="sheet entry${wide ? " wide" : ""}" aria-label="${esc(title)}"><form novalidate>
        <header class="sheethd"><div><h2>${esc(title)}</h2><div class="sheetsub">${sub}</div></div>
          <button type="button" class="iconbtn" data-close aria-label="Close" title="Close">${ico("close")}</button></header>
        <div class="sheetbody">${body}</div>
        <footer>${live || ""}<div class="btns">${isNew ? "" : '<button type="button" class="stop" data-del>Delete</button>'}<button class="go" data-save>Save</button></div></footer>
      </form></dialog>`;
    const dlg = box.firstElementChild, q = x => dlg.querySelector(x);
    const close = () => { box.innerHTML = ""; setDirty(was); on.closed(); if (from && from.isConnected) from.focus({ preventScroll: true }); };
    const leave = () => { if (!touched || confirm("Discard unsaved changes?")) close(); };
    let down = null;
    dlg.addEventListener("cancel", e => { e.preventDefault(); leave(); });
    dlg.addEventListener("close", () => { if (dlg.isConnected) close(); });
    dlg.addEventListener("pointerdown", e => { down = e.target; });
    dlg.addEventListener("click", e => {
      if (e.target.closest("[data-close]") || (e.target === dlg && down === dlg)) { leave(); return; }
      const st = e.target.closest("[data-st]");          // − and +: from the value, else from the last one
      if (st) {
        const el = st.parentElement.querySelector("input"), by = +el.dataset.by, x = numIn(el) ?? (el.dataset.last ? +el.dataset.last : null);
        if (x == null) { el.focus(); return; }
        el.value = (x + by * +st.dataset.st).toFixed((el.dataset.by.split(".")[1] || "").length);
        el.dispatchEvent(new Event("input", { bubbles: true }));
      }
    });
    dlg.addEventListener("input", () => { touched = true; setDirty(true); });
    q("form").onsubmit = async e => {
      e.preventDefault();
      const bt = q("[data-save]");
      if (bt.disabled || bt.style.display === "none") return;      // saving already, or an entry of someone else
      bt.disabled = true;
      try { if (await on.save()) close(); else bt.disabled = false; } catch (x) { bt.disabled = false; fail(x); return; }
      if (!box.innerHTML && on.done) on.done().catch(fail);
    };
    if (q("[data-del]")) q("[data-del]").onclick = async () => {
      try { if (await on.remove()) { close(); if (on.done) await on.done(); } } catch (x) { fail(x); }
    };
    dlg.showModal();
    const first = [...dlg.querySelectorAll(".sheetbody input:not([type=radio]):not([type=checkbox]), .sheetbody textarea")].find(el => el.offsetParent);
    if (first && matchMedia("(pointer:fine)").matches) first.focus({ preventScroll: true });   // touch: no keyboard over the form yet
    return { dlg, leave: () => { touched = false; } };
  }
  // a large number field with − and +; last: the reading before, shown until something is entered
  const locNum = (x, by) => x == null ? "" : "last " + Number(x).toLocaleString(undefined, { useGrouping: false,
    minimumFractionDigits: (String(by).split(".")[1] || "").length, maximumFractionDigits: (String(by).split(".")[1] || "").length });
  const bigNum = (id, label, unit, value, by, last, extra = "") => `<div class="bigf"><label for="${id}">${label}${unit ? ` <span class="dim">${unit}</span>` : ""}</label>
      <div class="stepper"><button type="button" data-st="-1" tabindex="-1" aria-label="${label}: less">−</button>
        <input type="number" inputmode="decimal" step="any" id="${id}" data-by="${by}" data-last="${last ?? ""}" value="${value ?? ""}" placeholder="${locNum(last, by)}"${extra}>
        <button type="button" data-st="1" tabindex="-1" aria-label="${label}: more">+</button></div></div>`;
  const segs = (name, opts, cur) => `<div class="seg" role="radiogroup">${opts.map(([k, l, t]) =>
    `<label${t ? ` title="${esc(t)}"` : ""}><input type="radio" name="${name}" value="${k}"${k === cur ? " checked" : ""}><span>${esc(l)}</span></label>`).join("")}</div>`;

  // the ways of measuring for the dialog: read by wireWays and waysData
  const WAY_SHORT = { sg: "SG", baume: "Baumé", smv: "SMV", flask: "Pycnometer" };
  function waysSheet(p, d, w, ins, fl, last) {
    const v = x => x == null ? "" : x, L = (ins && ins.way_labels) || {}, flasks = (ins && ins.flasks) || [], l = last || {};
    const box = (k, html) => `<div id="${p}W_${k}"${w.density === k ? "" : " hidden"}>${html}</div>`;
    const showA = w.abvBy === "measured" || d.abv != null;
    const dens = (L.density || []).map(([k, t]) => [k, WAY_SHORT[k] || t, t]);
    const order = ["sg", "baume", "smv", "flask"];
    dens.sort((a, b) => order.indexOf(a[0]) - order.indexOf(b[0]));
    return {
      density: `<div class="fieldset"><div class="flbl" id="${p}DensL">Density</div>
        ${segs(p + "DSeg", dens, w.density)}
        <select id="${p}DBy" hidden>${dens.map(([k]) => `<option value="${k}"${k === w.density ? " selected" : ""}>${k}</option>`).join("")}</select>
        ${box("sg", bigNum(p + "Sg", "SG", "", d.sg, "0.0005", l.sg).replace("<label", '<label class="vh"'))}
        ${box("baume", bigNum(p + "Be", "Baumé read", "°Bé", d.baume, "0.1", l.baume))}
        ${box("smv", bigNum(p + "SmvR", "SMV read", "", d.smv, "0.5", l.smv))}
        ${box("flask", `<div class="bigf"><label for="${p}FSample">With sample <span class="dim">g</span></label>
            <div class="stepper plain"><input type="number" inputmode="decimal" step="any" id="${p}FSample" value="${g3(d.flask_sample_g)}"></div></div>
          <div class="three"><label>Flask<select id="${p}Flask"><option value="">— weights —</option>
              ${flasks.map(x => `<option${x.name === fl.flask ? " selected" : ""}>${esc(x.name)}</option>`).join("")}</select></label>
            <label>Empty [g]<input type="number" inputmode="decimal" step="any" id="${p}Empty" value="${g3(fl.empty)}"></label>
            <label>With water [g]<input type="number" inputmode="decimal" step="any" id="${p}Water" value="${g3(fl.water)}"></label></div>`)}
        <div class="sub" id="${p}DSub"${(L.jp || []).includes(w.density) ? "" : " hidden"}>Read at 15 °C against water at 4 °C (SG 15/4, the Japanese standard).</div>
        <div class="sub warnc" id="${p}DWarn" hidden></div>
      </div>`,
      abv: `<div class="fieldset"><div class="flbl">Alcohol</div>
        ${segs(p + "ABy", [["brix_sg", "From Brix + SG"], ["measured", "Measured"]], w.abvBy === "measured" ? "measured" : "brix_sg")}
        <button type="button" class="linkbtn" id="${p}AShow"${showA ? " hidden" : ""}>+ ABV measured as a comparison</button>
        <div class="fieldset" id="${p}ABox"${showA ? "" : " hidden"}>
          <div class="bigf"><label for="${p}Abv" id="${p}ALbl">ABV read [%]</label>
            <div class="stepper"><button type="button" data-st="-1" tabindex="-1" aria-label="ABV: less">−</button>
              <input type="number" inputmode="decimal" step="any" id="${p}Abv" data-by="0.1" data-last="${l.abv ?? ""}" value="${v(d.abv)}" placeholder="${locNum(l.abv, "0.1")}">
              <button type="button" data-st="1" tabindex="-1" aria-label="ABV: more">+</button></div></div>
          <div class="two"><label>Method<select id="${p}AM">${w.method === "" ? '<option value="" selected>not noted</option>' : ""}${(L.abv || []).map(([k, t]) =>
              `<option value="${k}"${k === w.method ? " selected" : ""}>${esc(t)}</option>`).join("")}</select></label>
            <label>Dilution factor<input type="number" inputmode="decimal" step="any" min="1" id="${p}AF" value="${v(d.abv_factor)}" placeholder="1 · diluted 1:1 = 2"></label></div>
          <label id="${p}ANameL"${w.method === "other" ? "" : " hidden"}>Name of the method<input id="${p}AName" maxlength="40" value="${esc(d.abv_name || "")}"></label>
        </div>
        <div class="sub warnc" id="${p}AWarn" hidden></div>
      </div>` };
  }
  function wireWaysSheet(p, ins, onChange) {
    wireWays(p, ins, onChange);
    document.querySelectorAll(`input[name="${p}DSeg"]`).forEach(r => r.addEventListener("change", () => {
      $(p + "DBy").value = r.value; $(p + "DBy").dispatchEvent(new Event("change")); }));
  }
  const acidsSheet = (p, d, t) => { const has = d.acidity != null || d.amino != null;
    return `<details class="sheetmore"${has ? " open" : ""}><summary>Acids</summary>${acidFields(p, d, t)}</details>`; };

  // ───────────────────────────────────────── acids by titration (sake/calc.py)
  // Acidity and amino acidity are stored as san-do; typing the NaOH used [ml]
  // fills the san-do for the titration setup (Instruments, or the one stored
  // with the event), typing the san-do directly drops the ml.
  const TITR_STD = { sample_ml: 10, naoh_n: 0.1 };
  const sanDo = (ml, t) => ml * (t.naoh_n / 0.1) * (10 / t.sample_ml);
  const numIn = el => { const x = el.value.trim().replace(",", "."); return x === "" || isNaN(+x) ? null : +x; };
  function titrOf(d, ins) {
    if (d.acid_ml != null || d.amino_ml != null) return { sample_ml: d.titr_sample_ml || 10, naoh_n: d.titr_naoh_n || 0.1 };
    return (ins && ins.titration) || TITR_STD;
  }
  function acidFields(p, d, t) {
    const v = x => x == null ? "" : x, std = t.sample_ml === 10 && t.naoh_n === 0.1;
    const pair = (k, lbl, unit, ml, sd) => `<div class="acidpair"><span class="aplbl">${lbl}</span>
        <label>NaOH [ml]<input type="number" step="0.05" min="0" id="${p}${k}Ml" value="${v(ml)}"></label>
        <label>${unit}<input type="number" step="0.01" min="0" id="${p}${k}" value="${v(sd)}"></label></div>`;
    return `<div class="sub">Titration: ${fx(t.sample_ml, 0)} ml sample, ${t.naoh_n} N NaOH${std ? " (ml = san-do)" : ""}</div>`
      + pair("Acid", "Acidity", "San-do", d.acid_ml, d.acidity) + pair("Amino", "Amino acidity", "Amino-san-do", d.amino_ml, d.amino)
      + `<div class="fspu" id="${p}Lab" data-lab="${d.lab_id || ""}"><button type="button" id="${p}Titr" title="The full titration (duplicates, NaOH factor, ethanol blank): the result comes back here">Titrate …</button>
        ${d.lab_id ? `<a href="#titration/${d.lab_id}">${ico("titration")} from a titration</a>` : ""}</div>`;
  }
  function wireAcids(p, t) {
    const unlink = () => {                         // typed by hand: no longer the titration's result
      const box = $(p + "Lab");
      if (box && box.dataset.lab) { box.dataset.lab = ""; const a = box.querySelector("a"); if (a) a.remove(); }
    };
    for (const k of ["Acid", "Amino"]) {
      const ml = $(p + k + "Ml"), sd = $(p + k);
      ml.addEventListener("input", unlink); sd.addEventListener("input", unlink);
      ml.addEventListener("input", () => { const x = numIn(ml); sd.value = x == null ? "" : +sanDo(x, t).toFixed(3); });
      sd.addEventListener("input", () => { ml.value = ""; });
    }
  }
  function acidData(p, t) {
    const out = { acidity: numIn($(p + "Acid")), amino: numIn($(p + "Amino")),
                  acid_ml: numIn($(p + "AcidMl")), amino_ml: numIn($(p + "AminoMl")) };
    if (out.acid_ml != null || out.amino_ml != null) Object.assign(out, { titr_sample_ml: t.sample_ml, titr_naoh_n: t.naoh_n });
    const lab = $(p + "Lab") && +$(p + "Lab").dataset.lab;
    if (lab) out.lab_id = lab;                       // the titration record the acids came from
    return out;
  }

  // ───────────────────────────────────────── ways of measuring (sake/analysis.py)
  const WAYS_HELP = "Each measurement picks its ways. Density: pycnometer weights, an SG reading, a Baumé hydrometer or a nihonshu-do "
    + "meter (both Japanese ones read at 15 °C against water at 4 °C); SG, Baumé and SMV follow from the one reading. ABV: from Brix "
    + "and SG (with the calibration offsets) or measured directly (ebulliometer, distillation, digital meter, lab; with the dilution "
    + "factor if the sample was diluted); with both, the one chosen counts and the other is shown as a comparison, and the settings "
    + "suggest an ABV offset from them. A new measurement starts with the ways of the one before. ⇄ marks a change: values on "
    + "either side may not be comparable (a Japanese hydrometer against room-temperature readings: about 0.1 Bé / 1 SMV); "
    + "the ΔBé of that step gives no stall / fast warning. Columns: Density by, ABV from and ABV other way under Columns.";
  // The density by a pycnometer, an SG reading or a Japanese hydrometer (15 °C,
  // SG 15/4); the ABV from Brix + SG or measured directly, the other one kept as a
  // comparison. A form starts with the ways of its entry, else those of the last
  // measurement, else those set under Instruments.
  const WAYS_STD = { density_by: "flask", abv_by: "brix_sg", abv_method: "ebulliometer" };
  function wayLabel(ins, series, key, name) {
    if (!key) return "–";
    const L = (ins && ins.way_labels) || {};
    const l = series === "density" ? Object.fromEntries(L.density || []) : L.abv_by || {};
    return (l[key] || key) + (key === "other" && name ? ` (${name})` : "");
  }
  function waysStart(d, last, ins, isNew) {
    const W = (ins && ins.ways) || WAYS_STD, methods = (((ins && ins.way_labels) || {}).abv || []).map(x => x[0]);
    const read = [["sg", "sg"], ["flask_sample_g", "flask"], ["baume", "baume"], ["smv", "smv"]].find(([k]) => d[k] != null);
    const lastM = last && [last.abv_by, last.abv_alt_by].find(k => methods.includes(k));
    return {
      density: d.density_by || (read && read[1]) || (last && last.density_by) || W.density_by,
      abvBy: d.abv_by || (d.abv != null ? "measured" : !isNew ? "brix_sg"
        : last && last.abv_by ? (last.abv_by === "brix_sg" ? "brix_sg" : "measured") : W.abv_by),
      method: d.abv != null ? (d.abv_method || "") : lastM || W.abv_method,
    };
  }
  function wireWays(p, ins, onChange) {
    const L = (ins && ins.way_labels) || {}, flasks = (ins && ins.flasks) || [];
    const aby = () => (document.querySelector(`input[name="${p}ABy"]:checked`) || {}).value;
    const upd = () => {
      const by = $(p + "DBy").value;
      ["flask", "sg", "baume", "smv"].forEach(k => { const el = $(`${p}W_${k}`); if (el) el.hidden = by !== k; });
      $(p + "DSub").hidden = !(L.jp || []).includes(by);
      if (aby() === "measured") { $(p + "ABox").hidden = false; $(p + "AShow").hidden = true; }
      $(p + "ALbl").textContent = aby() === "measured" ? "ABV read [%]" : "ABV read [%] (a comparison)";
      $(p + "ANameL").hidden = $(p + "AM").value !== "other";
    };
    $(p + "DBy").addEventListener("change", () => { upd(); onChange(); });
    document.querySelectorAll(`input[name="${p}ABy"]`).forEach(r => r.addEventListener("change", () => { upd(); onChange(); }));
    $(p + "AM").addEventListener("change", () => { upd(); onChange(); });
    $(p + "AShow").onclick = () => { $(p + "ABox").hidden = false; $(p + "AShow").hidden = true; $(p + "Abv").focus(); };
    $(p + "Flask").addEventListener("change", () => {
      const x = flasks.find(f => f.name === $(p + "Flask").value);
      if (x) { $(p + "Empty").value = g3(x.empty_g); $(p + "Water").value = g3(x.water_g); }
      onChange();
    });
    upd();
  }
  function waysData(p) {
    const n = id => numIn($(p + id)), by = $(p + "DBy").value;
    const out = { density_by: by, abv_by: (document.querySelector(`input[name="${p}ABy"]:checked`) || {}).value || "brix_sg" };
    if (by === "flask") Object.assign(out, { flask: $(p + "Flask").value, flask_empty_g: n("Empty"),
                                             flask_water_g: n("Water"), flask_sample_g: n("FSample") });
    else if (by === "sg") out.sg = n("Sg");
    else if (by === "baume") out.baume = n("Be");
    else if (by === "smv") out.smv = n("SmvR");
    const a = n("Abv");
    if (a != null) {
      out.abv = a;
      if ($(p + "AM").value) out.abv_method = $(p + "AM").value;
      if (out.abv_method === "other" && $(p + "AName").value.trim()) out.abv_name = $(p + "AName").value.trim();
      if (n("AF") != null) out.abv_factor = n("AF");
    }
    return out;
  }
  // "Measured another way than before …" of a row's method_change (sake/analysis.py)
  const changeText = c => `Measured another way than before: ${c.from_label} → ${c.to_label}; values on either side may not be comparable.`
    + (c.basis ? " Different reference (15/4 °C vs. room temperature): about 0.1 Bé / 1 SMV apart." : "");

  // ───────────────────────────────────────── tastings (sake/tasting.py)
  const TASTE_HELP = "A tasting in the steps of a systematic tasting: context, appearance, nose, palate, conclusion "
    + "(own wording, comparable to the WSET Level 3 sake sheet). Scales from 0 to 5 in half steps with the level in words; "
    + "untouched sliders stay empty. Aromas in 8 nose groups ordered after the NRIB sake flavour wheel: click a term once to note it, "
    + "again to flag it as a fault, a third time to drop it (typical faults are flagged at once, e.g. sulphur; an aged aroma is not, "
    + "it belongs to a koshu). The SSI type follows from nose intensity and body (above 2.5 = aromatic / rich). "
    + "Taste the same batch several times (after pressing, after hiire, after months of storage) to follow how it develops; "
    + "click a tasting in the list to show it, the dotted line is the mean of all tastings.";
  const SERVE = [[5, "yuki-bie"], [10, "hana-bie"], [15, "suzu-bie"], [20, "room"], [35, "hitohada-kan"], [40, "nuru-kan"], [50, "atsu-kan"]];
  const lvl = (sc, v) => v == null || !sc ? "" : sc.levels[Math.min(sc.levels.length - 1, Math.floor(v * (sc.levels.length - 1) / 5 + 0.5))];
  const optLabel = (list, k) => ((list || []).find(o => o.key === k) || {}).label || "";
  const termNames = V => Object.fromEntries([...V.groups.flatMap(g => g.terms), ...V.texture].map(t => [t.key, t.label]));
  const appearance = (V, d) => [optLabel(V.clarity[d.look], d.clarity) || optLabel(V.look, d.look), optLabel(V.colour_int, d.colour_int),
    optLabel(V.colour, d.colour), ...(d.marks || []).map(k => optLabel(V.marks, k))].filter(Boolean).join(" · ");

  // palate radar (svg): series [{scores, cls, color?, title?}]; a colour comes in as --c (class cmp)
  function tasteWheel(attrs, series, size = 300) {
    const C = size / 2, R = size / 2 - 30, n = attrs.length;
    const at = (i, v) => { const a = -Math.PI / 2 + 2 * Math.PI * i / n; return [C + Math.cos(a) * R * v / 5, C + Math.sin(a) * R * v / 5]; };
    const poly = f => attrs.map((x, i) => at(i, f(x, i)).map(c => c.toFixed(1)).join(",")).join(" ");
    const lbl = (x, i) => {
      const [px, py] = at(i, 5.7), anchor = Math.abs(px - C) < 8 ? "middle" : px > C ? "start" : "end";
      return `<text x="${px.toFixed(1)}" y="${(py + 4).toFixed(1)}" text-anchor="${anchor}">${esc(x.short || x.label)}</text>`;
    };
    return `<svg class="wheel" viewBox="-86 0 ${size + 172} ${size}" role="img" aria-label="Palate profile">
      ${[1, 2, 3, 4, 5].map(r => `<polygon points="${poly(() => r)}" class="ring${r === 5 ? " outer" : ""}"/>`).join("")}
      ${attrs.map((x, i) => { const [px, py] = at(i, 5); return `<line x1="${C}" y1="${C}" x2="${px.toFixed(1)}" y2="${py.toFixed(1)}" class="spoke"/>`; }).join("")}
      ${series.filter(sr => sr.scores && attrs.some(x => sr.scores[x.key] != null)).map(sr =>
        `<polygon points="${poly(x => sr.scores[x.key] || 0)}" class="${sr.cls}"${sr.color ? ` style="--c:${sr.color}"` : ""}>${sr.title ? `<title>${esc(sr.title)}</title>` : ""}</polygon>`).join("")}
      ${attrs.map(lbl).join("")}
    </svg>`;
  }

  // aroma wheel (svg): inner ring the nose groups (numbered), outer ring their terms; noted terms coloured, faults outlined red;
  // the terms named along the rays, not on a phone (too small there: the list below the wheel names them)
  const narrow = () => matchMedia("(max-width: 600px)").matches;
  function aromaWheel(V, aromas, faults, size = 300) {
    const named = !narrow(), pad = named ? 62 : 4;
    const C = size / 2, r0 = size * .13, r1 = size * .27, r2 = size * .41, step = 2 * Math.PI / V.groups.length;
    const P = (r, a) => [C + r * Math.sin(a), C - r * Math.cos(a)], f1 = n => n.toFixed(1);
    const arc = (ri, ro, a0, a1) => {
      const [x0, y0] = P(ro, a0), [x1, y1] = P(ro, a1), [x2, y2] = P(ri, a1), [x3, y3] = P(ri, a0), l = a1 - a0 > Math.PI ? 1 : 0;
      return `M${f1(x0)},${f1(y0)}A${ro},${ro} 0 ${l} 1 ${f1(x1)},${f1(y1)}L${f1(x2)},${f1(y2)}A${ri},${ri} 0 ${l} 0 ${f1(x3)},${f1(y3)}Z`;
    };
    const on = new Set(aromas || []), bad = new Set(faults || []);
    let segs = "", labels = "";
    V.groups.forEach((g, gi) => {
      const a0 = gi * step, st = step / g.terms.length, hit = g.terms.some(t => on.has(t.key)), [tx, ty] = P((r0 + r1) / 2, a0 + step / 2);
      segs += `<path d="${arc(r0, r1, a0, a0 + step)}" class="grp${hit ? " on" : ""}"><title>${gi + 1} ${esc(g.label)}</title></path>
        <text x="${f1(tx)}" y="${f1(ty + 4)}" class="gno${hit ? " on" : ""}">${gi + 1}</text>`;
      g.terms.forEach((t, ti) => {
        const b0 = a0 + ti * st, sel = on.has(t.key), f = sel && bad.has(t.key);
        segs += `<path d="${arc(r1 + 2, r2, b0, b0 + st)}" class="term${sel ? " on" : ""}${f ? " fault" : ""}"><title>${esc(t.label)}${f ? " · fault" : ""}</title></path>`;
        if (sel && named) {                            // along the ray, never upside down
          const am = b0 + st / 2, [lx, ly] = P(r2 + 4, am), deg = am * 180 / Math.PI, right = deg < 180;
          labels += `<text x="${f1(lx)}" y="${f1(ly)}" transform="rotate(${f1(right ? deg - 90 : deg - 270)} ${f1(lx)} ${f1(ly)})"
            text-anchor="${right ? "start" : "end"}" dominant-baseline="middle" class="tl${f ? " fault" : ""}">${esc(t.label.split(/[,(]/)[0].trim())}</text>`;
        }
      });
    });
    return `<svg class="aromawheel" viewBox="${-pad} ${-pad} ${size + 2 * pad} ${size + 2 * pad}" role="img" aria-label="Aromas by nose group">${segs}${labels}</svg>`;
  }
  const groupLegend = (V, aromas, faults) => {
    const on = new Set(aromas || []), bad = new Set(faults || []);
    return `<ol class="grplegend">${V.groups.map(g => { const ts = g.terms.filter(t => on.has(t.key));
      return `<li class="${ts.length ? "on" : ""}"><b>${esc(g.label)}</b>${ts.length ? ": " + ts.map(t =>
        `<span class="${bad.has(t.key) ? "fault" : ""}">${esc(t.label)}</span>`).join(", ") : ""}</li>`; }).join("")}</ol>`;
  };

  // SSI's four types: nose intensity (up) × body (right); points [{scores, cls: pt | mean | cur | cmp, title, color?, label?}]
  function ssiQuad(V, points, size = 260) {
    const pad = 22, W = size - 2 * pad, X = v => pad + W * v / 5, Y = v => pad + W * (1 - v / 5);
    const T = Object.fromEntries(V.ssi.map(s => [s.key, s]));
    const q = (k, x, y, anchor) => `<text x="${x}" y="${y}" text-anchor="${anchor}" class="ql"><tspan class="qn">${esc(T[k].label)}</tspan><tspan x="${x}" dy="13">${esc(T[k].what)}</tspan></text>`;
    const pts = points.filter(p => p.scores && p.scores.nose != null && p.scores.body != null);
    return `<svg class="ssiquad" viewBox="0 0 ${size} ${size}" role="img" aria-label="SSI type from nose intensity and body">
      <rect x="${pad}" y="${pad}" width="${W}" height="${W}" class="qbox"/>
      <line x1="${X(2.5)}" y1="${pad}" x2="${X(2.5)}" y2="${pad + W}" class="qax"/><line x1="${pad}" y1="${Y(2.5)}" x2="${pad + W}" y2="${Y(2.5)}" class="qax"/>
      ${q("kunshu", pad + 6, pad + 16, "start")}${q("jukushu", pad + W - 6, pad + 16, "end")}
      ${q("soshu", pad + 6, pad + W - 19, "start")}${q("junshu", pad + W - 6, pad + W - 19, "end")}
      <text x="${pad + W / 2}" y="${size - 6}" text-anchor="middle" class="qa">body: light → full</text>
      <text x="10" y="${pad + W / 2}" text-anchor="middle" class="qa" transform="rotate(-90 10 ${pad + W / 2})">nose: faint → pronounced</text>
      ${pts.map(p => { const x = X(p.scores.body).toFixed(1), y = Y(p.scores.nose).toFixed(1);
        return p.cls === "cmp" ? `<g class="cmp" style="--c:${p.color}"><circle cx="${x}" cy="${y}" r="9"/><text x="${x}" y="${y}" dy="4">${esc(p.label)}</text><title>${esc(p.title || "")}</title></g>`
          : `<circle cx="${x}" cy="${y}" r="${p.cls === "cur" ? 6 : p.cls === "mean" ? 5 : 3.5}" class="${p.cls}"><title>${esc(p.title || "")}</title></circle>`; }).join("")}
    </svg>`;
  }

  // how a sake develops: one small chart per scale (and the overall rating), the tastings along the time;
  // cur = the tasting shown above (highlighted)
  function devCharts(V, R, cur) {
    const t0 = R[0].ts, t1 = R[R.length - 1].ts, span = t1 - t0;
    const W = 220, H = 74, L = 6, Rt = 6, T = 8, B = 8;
    const X = (r, i) => L + (W - L - Rt) * (span > 0 ? (r.ts - t0) / span : R.length > 1 ? i / (R.length - 1) : .5);
    const day = ts => fmtDate(ts).slice(0, 5);
    const panel = (label, max, get, fmtv, level) => {
      const pts = R.map((r, i) => ({ r, x: X(r, i), v: get(r) })).filter(p => p.v != null);
      if (!pts.length) return "";
      const Y = v => T + (H - T - B) * (1 - v / max);
      const lastp = pts[pts.length - 1];
      return `<div class="devp"><div class="devh"><span>${esc(label)}</span><b>${fmtv(lastp.v)}<small>${esc(level ? level(lastp.v) : "")}</small></b></div>
        <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(label)} over time">
          ${[0, max / 2, max].map(v => `<line x1="${L}" x2="${W - Rt}" y1="${Y(v).toFixed(1)}" y2="${Y(v).toFixed(1)}" class="grid"/>`).join("")}
          ${pts.length > 1 ? `<polyline points="${pts.map(p => `${p.x.toFixed(1)},${Y(p.v).toFixed(1)}`).join(" ")}" class="dline"/>` : ""}
          ${pts.map(p => `<g><circle cx="${p.x.toFixed(1)}" cy="${Y(p.v).toFixed(1)}" r="4" class="dot${p.r === cur ? " cur" : ""}"/>
            <circle cx="${p.x.toFixed(1)}" cy="${Y(p.v).toFixed(1)}" r="11" class="hit"/>
            <title>${esc(fmtDate(p.r.ts))}: ${fmtv(p.v)}${level ? " " + esc(level(p.v)) : ""}</title></g>`).join("")}
        </svg></div>`;
    };
    const scales = V.scales.map(s => panel(s.label, 5, r => (r.data.scores || {})[s.key], v => fx(v, 1), v => lvl(s, v))).join("");
    return `<div class="devgrid">${panel("Overall", 10, r => r.data.rating, v => fx(v, 1), null)}${scales}</div>
      <div class="devx">Each chart from ${day(t0)} (left) to ${day(t1)} (right) · ${R.length} tastings${span > 0 ? ` in ${fx(span / 86400, 0)} days` : ""}</div>`;
  }

  // the tasting in words, in its steps
  function protocol(V, r) {
    const d = r.data, sc = d.scores || {}, S = Object.fromEntries(V.scales.map(s => [s.key, s])), N = termNames(V), bad = new Set(d.faults || []);
    const chips = keys => (keys || []).map(k => `<span class="chip sm${bad.has(k) ? " fault" : " on"}">${esc(N[k] || k)}</span>`).join(" ");
    const sw = k => sc[k] == null ? "" : `${esc(S[k].label)} <b>${esc(lvl(S[k], sc[k]))}</b>`;
    const line = (lbl, html) => html ? `<div class="prow"><span>${lbl}</span><span>${html}</span></div>` : "";
    const ssi = r.ssi && V.ssi.find(s => s.key === r.ssi);
    return `<div class="protocol">
      <div class="phead"><b>${fmtDate(r.ts)}</b> ${[d.taster, d.sample && SAMPLE_LBL[d.sample], d.serve_c != null && `${fx(d.serve_c, 0)} °C`,
        d.open_days != null && `open ${d.open_days} d`].filter(Boolean).map(esc).join(" · ")}
        ${r.created_by ? `<span class="dim">by ${esc(r.created_by)}</span>` : ""}
        ${MINE(r.created_by) ? '<button type="button" class="mini" id="tsEdit">Edit</button>' : ""}</div>
      ${line("Appearance", esc(appearance(V, d)))}
      ${line("Nose", [optLabel(V.condition, d.condition), sc.nose != null && lvl(S.nose, sc.nose)].filter(Boolean).map(esc).join(" · "))}
      ${line("Aromas", chips(d.aromas))}
      ${line("Palate", ["sweet", "acid", "umami", "bitter", "astringent", "body", "alcohol", "intensity", "salty", "kime", "shigeki"].map(sw).filter(Boolean).join(" · "))}
      ${line("Mousse", esc(optLabel(V.mousse, d.mousse)))}
      ${line("Flavours", (d.flavours || []).length ? chips(d.flavours) : (d.aromas || []).length ? '<span class="dim">as on the nose</span>' : "")}
      ${line("Texture", chips(d.texture))}
      ${line("Finish", [sc.finish != null && lvl(S.finish, sc.finish), optLabel(V.finish_style, d.finish_style).split(":")[0]].filter(Boolean).map(esc).join(" · "))}
      ${line("Conclusion", [optLabel(V.quality, d.quality), d.rating != null && `${fx(d.rating, 1)} / 10`].filter(Boolean).map(esc).join(" · "))}
      ${line("SSI type", ssi ? `${esc(ssi.label)} <span class="dim">${esc(ssi.what)}</span>` : "")}
      ${line("Food", esc(d.food || ""))}
      ${r.note ? `<p class="pnote">${esc(r.note)}</p>` : ""}
    </div>`;
  }

  // T: the tasting summary (sake/tasting.py summary); io: {save(body, id | null), del(id)} for a batch or a sake
  function tastingsCard(box, T, io, reload) {
    let form = null, sel = null;
    const V = T.vocab, R = T.rows, N = termNames(V);
    const radar = V.scales.filter(s => s.radar), S = Object.fromEntries(V.scales.map(s => [s.key, s]));
    const last = R[R.length - 1];
    const radarSeries = scores => [...(R.length > 1 ? [{ scores: T.mean, cls: "mean" }] : []), { scores, cls: "cur" }];
    const tile = (lbl, val, sub) => `<div class="stat"><div class="lbl">${lbl}</div><div class="val">${val}</div><div class="sub">${sub}</div></div>`;

    function render() {
      if (!box.isConnected) return;
      const cur = R.find(r => r.id === sel) || last;
      const ssiM = T.ssi && V.ssi.find(s => s.key === T.ssi);
      const pts = cur ? [...R.filter(r => r !== cur).map(r => ({ scores: r.data.scores, cls: "pt", title: fmtDate(r.ts) })),
        ...(R.length > 1 ? [{ scores: T.mean, cls: "mean", title: "mean of all tastings" }] : []),
        { scores: cur.data.scores, cls: "cur", title: fmtDate(cur.ts) }] : [];
      box.innerHTML = `<section class="card">
        <div class="card-head"><div class="htitle"><h2>Tastings</h2><span class="help" data-tip="${esc(TASTE_HELP)}">?</span></div>
          <div class="headbtns"><button id="tsAdd" class="go need-doc">+ Tasting</button></div></div>
        <div id="tsForm"></div>
        ${R.length ? `<div class="stats">
            ${tile("Overall", T.rating == null ? "–" : `${fx(T.rating, 1)} / 10`, R.length > 1 ? `mean of ${R.length} tastings` : "one tasting")}
            ${tile("Last tasting", fmtDate(last.ts), [last.data.taster, last.data.sample && SAMPLE_LBL[last.data.sample]].filter(Boolean).map(esc).join(" · "))}
            ${ssiM ? tile("SSI type", esc(ssiM.label), esc(ssiM.what) + (R.length > 1 ? " · of the mean" : "")) : ""}
            ${T.aromas.length ? tile("Aromas noted", esc(N[T.aromas[0][0]]), T.aromas.slice(0, 5).map(([k, n]) => esc(N[k]) + (n > 1 ? ` ×${n}` : "")).join(", ")) : ""}
            ${T.faults.length ? tile("Faults", `<span class="warnc">${T.faults.length}</span>`, T.faults.map(([k, n]) => esc(N[k]) + (n > 1 ? ` ×${n}` : "")).join(", ")) : ""}
          </div>
          <div class="tastegrid">
            <div class="tbox"><h3 class="subhead">Palate</h3>${tasteWheel(radar, radarSeries(cur.data.scores))}
              <div class="legend"><span class="lgi"><i style="--c:var(--heat)"></i>${cur === last ? "latest" : "this tasting"}</span>${R.length > 1 ? '<span class="lgi dash"><i style="--c:var(--accent)"></i>mean of all</span>' : ""}</div></div>
            <div class="tbox"><h3 class="subhead">Aromas</h3>${aromaWheel(V, cur.data.aromas, cur.data.faults)}${groupLegend(V, cur.data.aromas, cur.data.faults)}</div>
            <div class="tbox"><h3 class="subhead">SSI type</h3>${ssiQuad(V, pts)}
              ${cur.ssi ? "" : '<p class="hint">Needs the nose intensity and the body.</p>'}</div>
            <div class="tbox"><h3 class="subhead">Protocol</h3>${protocol(V, cur)}</div>
            ${R.length > 1 ? `<div class="tbox tsdev"><h3 class="subhead">Over time</h3>${devCharts(V, R, cur)}</div>` : ""}
          </div>
          <div class="tablewrap"><table class="list mtable">
            <thead><tr><th>Time</th><th>Taster</th><th>Sample</th><th>Serving</th><th>Quality</th><th>Overall</th><th>SSI</th><th>Aromas</th><th>Faults</th><th>Note</th></tr></thead>
            <tbody>${R.map(r => { const d = r.data; return `<tr data-ts="${r.id}" class="${r === cur ? "sel" : ""}"><td>${fmtDate(r.ts)}</td><td class="nm">${esc(d.taster || "")}</td>
              <td>${d.sample ? SAMPLE_LBL[d.sample] : "–"}</td><td>${d.serve_c == null ? "–" : fx(d.serve_c, 0) + " °C"}</td>
              <td>${esc(optLabel(V.quality, d.quality)) || "–"}</td><td>${fx(d.rating, 1)}</td>
              <td>${esc((V.ssi.find(s => s.key === r.ssi) || {}).label || "–")}</td>
              <td class="nm">${(d.aromas || []).filter(k => !(d.faults || []).includes(k)).map(k => esc(N[k])).join(", ")}</td>
              <td class="nm warnc">${(d.faults || []).map(k => esc(N[k])).join(", ")}</td><td class="nm">${esc(r.note)}</td></tr>`; }).join("")}</tbody>
          </table></div>`
        : ""}
      </section>`;
      $("tsAdd").onclick = () => open({ kind: "tasting", data: last ? { taster: last.data.taster, sample: last.data.sample, serve_c: last.data.serve_c } : {} });
      box.querySelectorAll("tr[data-ts]").forEach(tr => tr.onclick = () => { sel = +tr.dataset.ts; render(); });
      if ($("tsEdit")) $("tsEdit").onclick = () => open({ id: cur.id, ts: cur.ts, kind: "tasting", data: cur.data, note: cur.note,
                                                           created_by: cur.created_by });
      if (form) open(form.ev, true);
    }

    function open(ev, keep) {
      form = { ev };
      const fb = $("tsForm"), isNew = ev.id == null, d = ev.data || {};
      const scores = { ...(d.scores || {}) }, marks = new Set(d.marks || []), f0 = new Set(d.faults || []);
      const st = Object.fromEntries(["aromas", "flavours", "texture"].map(k => [k, new Map((d[k] || []).map(t => [t, f0.has(t) ? 2 : 1]))]));
      let ownFlav = !!(d.flavours || []).length;
      const tasters = [...new Set(R.map(r => r.data.taster).filter(Boolean))];
      const v = x => x == null ? "" : x;
      const pick = (id, list, cur) => `<select id="${id}"><option value="">–</option>${(list || []).map(o =>
        `<option value="${o.key}"${o.key === cur ? " selected" : ""}>${esc(o.label)}</option>`).join("")}</select>`;
      const sval = (s, x) => x == null ? "–" : `${fx(x, 1)} <small>${esc(lvl(s, x))}</small>`;
      const slider = s => `<label class="slider" title="0 = ${esc(s.low)}, 5 = ${esc(s.high)}"><span>${esc(s.label)}</span>
          <input type="range" min="0" max="5" step="0.5" data-sc="${s.key}" value="${scores[s.key] != null ? scores[s.key] : 0}"${scores[s.key] == null ? ' class="unset"' : ""}>
          <b data-scv="${s.key}">${sval(s, scores[s.key])}</b></label>`;
      const chip = (kind, t) => { const s = st[kind].get(t.key) || 0;
        return `<button type="button" class="chip${s === 1 ? " on" : s === 2 ? " fault" : ""}" data-tk="${kind}" data-t="${t.key}" data-f="${t.fault ? 1 : 0}"
          title="${esc(t.label)}${t.ja ? " · " + esc(t.ja) : ""}${t.fault ? " · a fault when noted" : ""}">${esc(t.label)}</button>`; };
      const groups = kind => `<div class="chipgroups">${V.groups.map((g, gi) => `<div class="chipgroup"><span class="dim">${gi + 1} ${esc(g.label)}</span>
        ${g.terms.map(t => chip(kind, t)).join("")}</div>`).join("")}</div>`;
      const faultsOf = kind => [...st[kind]].filter(([, s]) => s === 2).map(([k]) => k);
      const more = ["salty", "kime", "shigeki"].some(k => scores[k] != null) || d.mousse || st.texture.size || ownFlav;
      fb.innerHTML = `<div class="mform tasteform">
        <div class="mgroups">
          <div class="mgroup"><h3>1 · ${isNew ? "New tasting" : "Tasting"}</h3>
            <label>Date &amp; time<input type="datetime-local" id="tsTs" value="${localInput(ev.ts || Date.now() / 1000)}"></label>
            <label>Taster<input class="txt" id="tsWho" maxlength="40" list="tsWhoL" value="${esc(v(d.taster))}" placeholder="optional">
              <datalist id="tsWhoL">${tasters.map(t => `<option value="${esc(t)}">`).join("")}</datalist></label>
            <label>Sample<select id="tsSample"><option value="">–</option>${Object.entries(SAMPLE_LBL).map(([k, l]) => `<option value="${k}"${k === d.sample ? " selected" : ""}>${l}</option>`).join("")}</select></label>
            <label>Serving temperature [°C]<input type="number" step="1" id="tsServe" list="tsServeL" value="${v(d.serve_c)}">
              <datalist id="tsServeL">${SERVE.map(([c, n]) => `<option value="${c}" label="${n}">`).join("")}</datalist></label>
            <label title="For a bottle: days since it was opened">Open since [days]<input type="number" step="1" min="0" id="tsOpen" value="${v(d.open_days)}"></label>
          </div>
          <div class="mgroup"><h3>2 · Appearance</h3>
            <label>Clear or cloudy${pick("tsLook", V.look, d.look)}</label>
            <label>Clarity<select id="tsClarity"></select></label>
            <label>Colour intensity${pick("tsColInt", V.colour_int, d.colour_int)}</label>
            <label>Colour${pick("tsColour", V.colour, d.colour)}</label>
            <div class="chipgroup">${V.marks.map(m => `<button type="button" class="chip${marks.has(m.key) ? " on" : ""}" data-mark="${m.key}">${esc(m.label)}</button>`).join("")}</div>
          </div>
        </div>
        <div class="mgroup tswide"><h3>3 · Nose</h3>
          <div class="tsplit"><div>
            <div class="tsrow"><label>Condition${pick("tsCond", V.condition, d.condition)}</label>${slider(S.nose)}</div>
            ${groups("aromas")}
            <p class="hint">Click once: noted · twice: a fault · three times: off. Faults such as sulphur or cork are flagged at once.</p>
          </div><div id="tsAroLive">${aromaWheel(V, [...st.aromas.keys()], faultsOf("aromas"), 260)}</div></div>
        </div>
        <div class="mgroup tswide"><h3>4 · Palate <button type="button" id="tsClear" class="mini" title="Empty all sliders">clear</button></h3>
          <div class="tsplit"><div>
            ${radar.map(slider).join("")}
            <label class="tsfin">Finish${pick("tsFinStyle", V.finish_style, d.finish_style)}</label>
          </div><div id="tsLive">${tasteWheel(radar, radarSeries(scores), 260)}</div></div>
          <details class="tsmore"${more ? " open" : ""}><summary>More: saltiness, fineness, prickle, mousse, texture, palate flavours</summary>
            <div class="tsplit"><div>${["salty", "kime", "shigeki"].map(k => slider(S[k])).join("")}</div>
              <div><label>Mousse (sparkling)${pick("tsMousse", V.mousse, d.mousse)}</label></div></div>
            <h3 class="subhead">Texture</h3>
            <div class="chipgroup">${V.texture.map(t => chip("texture", t)).join("")}</div>
            <label class="chk"><input type="checkbox" id="tsAsNose"${ownFlav ? "" : " checked"}> Palate flavours as on the nose</label>
            <div id="tsFlav"${ownFlav ? "" : " hidden"}>${groups("flavours")}</div>
          </details>
        </div>
        <div class="mgroups">
          <div class="mgroup"><h3>5 · Conclusion</h3>
            <label>Quality${pick("tsQuality", V.quality, d.quality)}</label>
            <label>Overall [0–10]<input type="number" step="0.5" min="0" max="10" id="tsRating" value="${v(d.rating)}"></label>
            <label>Food pairing<input class="txt" id="tsFood" maxlength="200" value="${esc(v(d.food))}" placeholder="optional"></label>
          </div>
        </div>
        <label class="notes">Tasting note<textarea id="tsNote" rows="3">${esc(ev.note || "")}</textarea></label>
        <div class="btns"><button id="tsSave" class="go">Save</button><button id="tsCancel">Cancel</button>
          ${isNew ? "" : '<button id="tsDel" class="stop">Delete</button>'}</div></div>`;
      const clarity = cur => {
        const opts = V.clarity[$("tsLook").value] || [];
        $("tsClarity").innerHTML = `<option value="">–</option>` + opts.map(o => `<option value="${o.key}"${o.key === cur ? " selected" : ""}>${esc(o.label)}</option>`).join("");
        $("tsClarity").disabled = !opts.length;
      };
      clarity(d.clarity);
      $("tsLook").onchange = () => clarity($("tsClarity").value);
      const live = () => { $("tsLive").innerHTML = tasteWheel(radar, radarSeries(scores), 260); };
      const liveAro = () => { $("tsAroLive").innerHTML = aromaWheel(V, [...st.aromas.keys()], faultsOf("aromas"), 260); };
      fb.querySelectorAll("[data-sc]").forEach(el => el.oninput = () => {
        const k = el.dataset.sc;
        scores[k] = +el.value; el.classList.remove("unset");
        fb.querySelector(`[data-scv="${k}"]`).innerHTML = sval(S[k], scores[k]);
        setDirty(true); live();
      });
      $("tsClear").onclick = () => {
        Object.keys(scores).forEach(k => delete scores[k]);
        fb.querySelectorAll("[data-sc]").forEach(el => { el.value = 0; el.classList.add("unset"); fb.querySelector(`[data-scv="${el.dataset.sc}"]`).textContent = "–"; });
        live();
      };
      fb.querySelectorAll("[data-tk]").forEach(bt => bt.onclick = () => {
        const m = st[bt.dataset.tk], k = bt.dataset.t, s = m.get(k) || 0;
        const next = bt.dataset.f === "1" ? [2, 0, 1][s] : [1, 2, 0][s];        // a typical fault: off → fault → noted → off
        next ? m.set(k, next) : m.delete(k);
        bt.classList.toggle("on", next === 1); bt.classList.toggle("fault", next === 2);
        setDirty(true);
        if (bt.dataset.tk === "aromas") liveAro();
      });
      fb.querySelectorAll("[data-mark]").forEach(bt => bt.onclick = () => {
        const k = bt.dataset.mark; marks.has(k) ? marks.delete(k) : marks.add(k); bt.classList.toggle("on"); setDirty(true);
      });
      $("tsAsNose").onchange = () => { ownFlav = !$("tsAsNose").checked; $("tsFlav").hidden = !ownFlav; setDirty(true); };
      fb.querySelectorAll("input:not([type=range]):not([type=checkbox]), textarea, select").forEach(el => el.addEventListener("input", () => setDirty(true)));
      const close = () => { form = null; fb.innerHTML = ""; setDirty(false); render(); };
      $("tsCancel").onclick = close;
      $("tsSave").onclick = async () => {
        const ts = new Date($("tsTs").value).getTime() / 1000;
        if (isNaN(ts)) { alert("Pick a date and time."); return; }
        const kinds = ownFlav ? ["aromas", "flavours", "texture"] : ["aromas", "texture"];
        const data = { taster: $("tsWho").value, sample: $("tsSample").value, serve_c: $("tsServe").value, open_days: $("tsOpen").value,
          look: $("tsLook").value, clarity: $("tsClarity").value, colour_int: $("tsColInt").value, colour: $("tsColour").value, marks: [...marks],
          condition: $("tsCond").value, scores, aromas: [...st.aromas.keys()], flavours: ownFlav ? [...st.flavours.keys()] : [],
          texture: [...st.texture.keys()], faults: [...new Set(kinds.flatMap(faultsOf))], mousse: $("tsMousse").value,
          finish_style: $("tsFinStyle").value, quality: $("tsQuality").value, rating: $("tsRating").value, food: $("tsFood").value };
        const body = { ts, kind: "tasting", data, note: $("tsNote").value };
        try {
          await io.save(body, ev);
          form = null; setDirty(false); await reload();
        } catch (e) { fail(e); }
      };
      if ($("tsDel")) $("tsDel").onclick = async () => {
        if (!confirm("Delete this tasting?")) return;
        try { await io.del(ev.id); form = null; setDirty(false); await reload(); } catch (e) { fail(e); }
      };
      if (!isNew) lockForm(fb, ev.created_by, "tasting");
      if (!keep) fb.scrollIntoView({ behavior: "smooth", block: "start" });
    }

    render();
  }

  // ───────────────────────────────────────── costs (sake/costs.py)
  const amountText = (v, unit) => v == null ? "" : unit === "g" ? (v >= 1000 ? `${fx(v / 1000, 2)} kg` : `${fx(v, v < 10 ? 2 : 0)} g`)
    : unit === "ml" ? (v >= 1000 ? `${fx(v / 1000, 2)} L` : `${fx(v, 0)} ml`) : `${fx(v, 2)} ${esc(unit)}`;

  // where a cost line's price comes from (sake/costs.py source): booked lot, estimate (item, blend) or none
  const priceSrc = l => `<span class="psrc">${l.source === "lot"
    ? `${ico("inventory")} <a href="#inventory/${l.item_id}">${l.price_from === "lot" ? "lot " + esc(l.lot || "–") : "booked, item price"}</a>`
    : l.source === "item"
    ? `≈ estimate · <a href="#inventory/${l.item_id}">${l.price_from === "lot" ? "last lot " + esc(l.lot || "–") : "item price"}</a>`
    : l.source === "blend" ? "≈ estimate · water blend"
    : l.key === "water" ? "book water lots or plan a blend (Water)"
    : l.key === "rice" ? "book rice lots (Rice &amp; Koji) or link a rice item in the plan"
    : "book a lot, or link an inventory item in the plan"}</span>`;

  // pro mode: the trace of a batch (trace_api.py): inputs with their lots, gaps, product lots and buyers, balance
  const TKIND = { rice: "Rice", "koji-kin": "Koji-kin", addition: "Addition", water: "Water", dilution: "Dilution water", packaging: "Packaging",
                  consumable: "Consumables" };
  async function traceCard(box, b) {
    const t = await api("GET", `/api/batches/${b.id}/trace`), B = t.balance;
    const q = (x, u) => x == null ? "–" : `${+Number(x).toFixed(u === "kg" || u === "L" ? 3 : Math.abs(x) < 10 ? 2 : 1)} ${u || ""}`;
    const lotTxt = (item, code) => `${esc(item)} · ${esc(code || "no lot code")}`;
    const L = v => v == null ? "–" : `${fx(v, 2)} L`;
    box.innerHTML = `<section class="card">
        <div class="card-head"><div class="htitle"><h2>Trace</h2>
          <span class="help" data-tip="One step back: every input with its lot (from the inventory, with the supplier) or its external lot number; gaps are inputs a trace cannot follow (tap water is none). One step forward: the lots the batch made (bottlings, kasu) and the buyers they went to. Balance: the sake from pressing to the bottles. 🔎 opens the trace of a lot (recall drill).">?</span></div>
          <div class="headbtns"><a class="btnlink" href="/api/batches/${b.id}/trace.xlsx">${ico("save")} Trace report</a></div></div>
        ${t.gaps.length ? `<div class="problems">${t.gaps.map(g => `⚠ ${esc(g.text)}`).join("<br>")}</div>` : '<p class="hint ok">✓ Every input has a lot.</p>'}
        <h3 class="subhead">One step back: inputs</h3>
        <div class="tablewrap"><table class="list"><thead><tr><th>Time</th><th>Input</th><th>What</th><th>Amount</th><th>Lot</th><th>Supplier</th></tr></thead>
          <tbody>${t.inputs.map(x => `<tr><td>${fmtDate(x.ts)}</td><td>${TKIND[x.kind] || x.kind}</td><td class="nm">${esc(x.what)}</td>
            <td>${q(x.amount, x.unit || (x.lot && x.lot.unit))}</td>
            <td class="nm">${x.lot ? `<a href="#inventory/trace/${x.lot.id}">🔎 ${lotTxt(x.lot.item, x.lot.code)}</a>${x.lot.blocked ? ' <span class="bad">blocked</span>' : ""}`
              : x.ref ? `${esc(x.ref)} <span class="dim">(external)</span>` : '<span class="bad">no lot</span>'}</td>
            <td class="nm">${esc((x.lot && x.lot.supplier) || "")}</td></tr>`).join("") || '<tr><td colspan="6" class="hint">No inputs logged yet.</td></tr>'}</tbody></table></div>
        <h3 class="subhead">One step forward: products and buyers</h3>
        ${t.products.length ? `<div class="tablewrap"><table class="list"><thead><tr><th>Product lot</th><th>Made</th><th>Out</th><th>Stock</th><th>Buyers</th></tr></thead>
          <tbody>${t.products.map(p => `<tr><td class="nm"><a href="#inventory/trace/${p.lot_id}">🔎 ${lotTxt(p.item, p.code)}</a>${p.blocked ? ' <span class="bad">blocked</span>' : ""}</td>
            <td>${q(p.balance.in, p.unit)}</td><td>${q(p.balance.out, p.unit)}</td><td>${q(p.balance.stock, p.unit)}</td>
            <td class="nm">${p.out.map(o => `${o.partner_id ? `<a href="#inventory/partners/${o.partner_id}">${esc(o.partner)}</a>` : "–"} ${q(o.qty, p.unit)}`).join(", ") || "–"}</td></tr>`).join("")}</tbody></table></div>`
          : '<p class="hint">No product lots yet.</p>'}
        <h3 class="subhead">Balance</h3>
        ${B.pressed_l ? `<div class="stats">
          ${[["Pressed", L(B.pressed_l), B.kasu_g ? `kasu ${fx(B.kasu_g / 1000, 2)} kg` : ""], ["Dilution water", L(B.dilution_l), ""],
             ["Bottled", L(B.bottled_l), B.bottles.map(x => `${x.count} × ${x.size_ml >= 1000 ? fx(x.size_ml / 1000, 2) + " L" : fx(x.size_ml, 0) + " ml"}`).join(", ")],
             ["In the tank", L(B.tank_l), ""], ["Rest", L(B.rest_l), "losses (ori, filtration …) or not logged"]]
            .map(([l, v, s]) => `<div class="stat"><div class="lbl">${l}</div><div class="val">${v}</div><div class="sub">${s}</div></div>`).join("")}</div>`
          : ""}
      </section>`;
  }

  // a planned batch: what its plan takes against the inventory stock (inventory_api.py batch_stock)
  function stockCard(box, b) {
    const q = (x, u) => x == null ? "–" : `${+Number(x).toFixed(u === "kg" || u === "L" ? 3 : Math.abs(x) < 10 ? 2 : Math.abs(x) < 100 ? 1 : 0)} ${u}`;
    async function load() {
      let r;
      try { r = await api("GET", `/api/batches/${b.id}/stock`); } catch (e) { return; }
      const rows = r.rows, none = rows.filter(x => !x.item).length;
      const per = {};                                        // rows on one item share its stock
      rows.forEach(x => { if (x.item) per[x.item.id] = (per[x.item.id] || 0) + 1; });
      const short = new Set(rows.filter(x => x.short > 0).map(x => x.item.id)).size;
      box.innerHTML = `<section class="card">
        <div class="card-head"><div class="htitle"><h2>Inventory check</h2>
          <span class="help" data-tip="What a batch of this plan takes against the stock of the inventory (blocked lots do not count). Items: the plan's links (Additions card: From the inventory), else an item of the same name; water by the source its item names. Rows on the same item count together. Nothing is reserved; the shopping list can count what planned batches need (Inventory → Fields &amp; categories).">?</span></div></div>
        ${rows.length ? `<div class="tablewrap"><table class="list mtable">
          <thead><tr><th>Ingredient</th><th>Need</th><th>From the inventory</th><th>In stock</th><th></th></tr></thead>
          <tbody>${rows.map(x => `<tr><td class="nm">${esc(x.what)}</td>
            <td>${x.item && x.need != null ? q(x.need, x.item.unit) : amountText(x.amount, x.unit)}</td>
            <td class="nm">${x.item ? `<a href="#inventory/${x.item.id}">${esc(x.item.name)}</a>` : '<span class="dim">–</span>'}</td>
            <td>${x.item ? q(x.stock, x.item.unit) : ""}</td>
            <td>${!x.item ? '<span class="dim">not in the inventory</span>' : x.need == null ? '<span class="warnc">unit does not match</span>'
              : x.short > 0 ? `<span class="bad">short ${q(x.short, x.item.unit)}${per[x.item.id] > 1 ? " (together)" : ""}</span>`
              : '<span class="ok">✓ enough</span>'}</td></tr>`).join("")}</tbody>
        </table></div>
        <p class="hint">${short ? `${short} item${short > 1 ? "s" : ""} short` : "Nothing short"}${none ? ` · ${none} not in the inventory` : ""}.</p>` : '<p class="hint">The plan takes nothing yet.</p>'}
      </section>`;
    }
    return { load };
  }

  // getData(): {yield, costs} (analysis or /yield); reload(): fetch again and re-render
  const CONS = it => !["rice", "water", "product"].includes(it.category) ? (it.category === "cons" ? 2 : 1) : 0;
  const COSTS_HELP = "Ingredients and consumables from the inventory. Booked: the amounts taken from lots, at the lot prices. "
    + "Not booked yet (a planned batch, an entry without a lot): ≈ an estimate at the price of the inventory item the plan links "
    + "or of the same name (its last lot received up to the start of the batch, else its default price); water at the price of "
    + "the planned blend. Without either: no price. Per litre: the genshu, and the sake diluted to the bottling ABV (its water "
    + "counted too) — expected until pressing is logged. Consumables (disinfectant, filter paper …): booked from their lots below.";
  function costsCard(box, b, getData, reload) {
    let form = null;                                   // the consumables entry being edited
    function render() {
      if (!box.isConnected) return;
      const data = getData();
      if (!data) return;
      const c = data.costs, y = data.yield, cur = esc(c.currency);
      const money = v => v == null ? "–" : `${fx(v, 2)} ${cur}`;
      const bott = y.dilution ? y.dilution.target_abv : y.bottling_abv, basis = c.volume_basis;
      const tile = (lbl, val, sub) => `<div class="stat"><div class="lbl">${lbl}</div><div class="val">${val}</div><div class="sub">${sub}</div></div>`;
      const est = c.lines.filter(l => l.estimate).length, booked = c.lines.filter(l => l.source === "lot").length;
      const price = l => l.price == null ? '<span class="warnc">no price</span>'
        : `${fx(l.price, l.price < 0.1 ? 4 : 2)} ${cur}/${esc(l.price_unit)}`;
      const consRows = c.consumables || [];
      box.innerHTML = `<section class="card">
        <div class="card-head"><div class="htitle"><h2>Costs</h2>
          <span class="help" data-tip="${esc(COSTS_HELP)}">?</span></div></div>
        <div class="stats">
          ${tile("Total", money(c.total), c.missing.length ? `<span class="warnc">${c.missing.length} without a price</span>`
            : est ? `${money(c.estimated)} of it estimated` : booked ? "all booked from lots" : "")}
          ${tile("Per litre genshu", money(c.per_l_genshu), `${LTR(c.genshu_l)} ${basis}`)}
          ${tile(`Per litre at ${fx(bott, 1)} %`, money(c.per_l_bottled), `${LTR(c.final_l)} ${basis}`)}
        </div>
        <div class="tablewrap"><table class="list mtable costs">
          <thead><tr><th>Item</th><th>Amount</th><th>Price</th><th>Cost [${cur}]</th><th>Share [%]</th></tr></thead>
          <tbody>${c.lines.map(l => `<tr${l.estimate ? ' class="estrow"' : ""}><td class="nm">${esc(l.name)}${l.consumable ? ' <span class="dim">consumable</span>' : ""}</td>
            <td>${amountText(l.amount, l.unit)}</td><td>${price(l)}${priceSrc(l)}</td>
            <td>${l.cost == null ? "–" : (l.estimate ? "≈ " : "") + fx(l.cost, 2)}</td><td>${fx(l.share_pct, 0)}</td></tr>`).join("")
            || '<tr><td colspan="5" class="hint">Nothing yet.</td></tr>'}
            ${(c.dilution_lots || []).map(l => `<tr class="dimrow"><td class="nm">${esc(l.name)} <span class="dim">dilution</span></td>
              <td>${amountText(l.amount, l.unit)}</td><td>${price(l)}${priceSrc(l)}</td><td>${l.cost == null ? "–" : (l.estimate ? "≈ " : "") + fx(l.cost, 2)}</td><td></td></tr>`).join("")}</tbody>
          <tfoot><tr><th class="nm">Total</th><th></th><th></th><th>${fx(c.total, 2)}</th><th></th></tr></tfoot>
        </table></div>
        <h3 class="subhead">Consumables</h3>
        ${consRows.length ? `<div class="tablewrap"><table class="list ccons"><thead><tr><th>Date</th><th>Used</th><th>Cost [${cur}]</th><th></th></tr></thead>
          <tbody>${consRows.map(e => `<tr><td>${fmtDate(e.ts)}</td>
            <td class="nm">${e.rows.map(r => `${r.item_id ? `<a href="#inventory/${r.item_id}">${esc(r.name)}</a>` : esc(r.lot_ref || "–")}${r.code ? ` <span class="dim">lot ${esc(r.code)}</span>` : ""} · ${fx(r.qty, r.qty < 10 ? 2 : 0)} ${esc(r.unit || "")}`).join("<br>")}${e.note ? `<div class="sub">${esc(e.note)}</div>` : ""}</td>
            <td>${fx(e.rows.reduce((s, r) => s + (r.cost || 0), 0), 2)}</td>
            <td>${MINE(byOf(e.id)) ? `<button class="x" data-cedit="${e.id}" title="Edit">✎</button>` : ""}</td></tr>`).join("")}</tbody></table></div>`
          : ""}
        <div id="cnForm"></div>
        <div class="btns need-doc"><button id="cnAdd">+ Consumables</button></div>
      </section>`;
      $("cnAdd").onclick = () => openForm({ ts: Date.now() / 1000, rows: [], note: "" });
      box.querySelectorAll("[data-cedit]").forEach(bt => bt.onclick = () => openForm(consRows.find(e => e.id === +bt.dataset.cedit)));
      if (form) openForm(form);
    }
    async function openForm(e) {
      if (!INV) await loadInv();
      form = e;
      const isNew = e.id == null, fb = $("cnForm");
      const row = r => `<div class="wfrow">${lotSelect(null, invChoices(CONS, r.inv_lot), r.inv_lot, "data-clot")}
        <input type="number" step="any" min="0" data-cqty value="${r.qty ?? ""}" placeholder="qty"><span class="dim" data-cunit></span>
        <button class="x" type="button" data-cdel title="Remove">✕</button></div>`;
      fb.innerHTML = `<div class="mform">
          <label>Date<input type="datetime-local" id="cnTs" value="${localInput(e.ts)}"></label>
          <div class="wfrows" id="cnRows">${(e.rows.length ? e.rows : [{}]).map(row).join("")}</div>
          <button class="x" type="button" id="cnRow">+ row</button>
          <label class="notes">Note<input class="txt" id="cnNote" value="${esc(e.note || "")}"></label>
          <div class="btns"><button id="cnSave" class="go">Save</button><button id="cnCancel">Cancel</button>
            ${isNew ? "" : '<button id="cnDel" class="stop">Delete</button>'}</div></div>`;
      const wire = () => fb.querySelectorAll(".wfrow").forEach(r => {
        const unit = () => { const i = lotInfo(r.querySelector("[data-clot]").value); r.querySelector("[data-cunit]").textContent = i ? i.it.unit : ""; };
        r.querySelector("[data-clot]").onchange = () => { unit(); setDirty(true); };
        r.querySelector("[data-cdel]").onclick = () => { r.remove(); setDirty(true); };
        unit();
      });
      wire();
      $("cnRow").onclick = () => { $("cnRows").insertAdjacentHTML("beforeend", row({})); wire(); };
      const close = () => { form = null; fb.innerHTML = ""; setDirty(false); };
      $("cnCancel").onclick = close;
      $("cnSave").onclick = async () => {
        const rows = [...fb.querySelectorAll(".wfrow")].map(r => ({ inv_lot: +r.querySelector("[data-clot]").value || null,
          qty: +r.querySelector("[data-cqty]").value || 0 })).filter(r => r.inv_lot && r.qty > 0);
        const body = { ts: new Date($("cnTs").value).getTime() / 1000, kind: "consume", data: { rows }, note: $("cnNote").value };
        if (isNaN(body.ts)) { alert("Pick a date."); return; }
        if (!rows.length) { alert("Choose a lot and the amount used."); return; }
        try {
          invAfter(isNew ? await api("POST", `/api/batches/${b.id}/events`, body)
            : await api("PUT", `/api/batches/${b.id}/events/${e.id}`, body, e.updated));
          close(); await reload();
        } catch (err) { fail(err); }
      };
      if ($("cnDel")) $("cnDel").onclick = async () => {
        if (!confirm("Delete these consumables? Their lots get the amounts back.")) return;
        try { await api("DELETE", `/api/batches/${b.id}/events/${e.id}`); INV = null; close(); await reload(); } catch (err) { fail(err); }
      };
    }
    render();
    return { render };
  }

  // ───────────────────────────────────────── instruments
  async function instrumentsView() {
    const vi = $("view-instruments");
    const live = pageLive();
    const ins = await api("GET", "/api/brewing/instruments");
    if (!live()) return;
    const TU = unitsOf(null);                           // the tares: kg only with "kg / L" for every batch
    const render = () => {
      vi.innerHTML = `
        <section class="card">
          <div class="card-head"><div class="htitle"><h2>Instruments</h2>
            <span class="help" data-tip="Flasks (pycnometers) fill their weights into the measurement form; tares are offered when weighing rice lots and can be changed per weighing. Calibration offsets are copied into each new batch and can be changed there. Ways of measuring: what the first measurement of a batch starts with; later ones start with the ways of the measurement before, and each measurement can pick its own (a change is marked: values on either side may not be comparable).">?</span></div>
            <span class="dirtyhint" hidden>unsaved changes</span></div>
          <div class="mgroups">
            <div class="mgroup"><h3>Calibration for new batches</h3>
              <label>Brix offset [°Bx] (added to each reading)<input type="number" step="0.1" data-k="brix_offset" value="${ins.brix_offset}"></label>
              <label>ABV offset [%] (added to the result)<input type="number" step="0.1" data-k="abv_offset" value="${ins.abv_offset}"></label>
            </div>
            <div class="mgroup"><h3>Ways of measuring</h3>
              <label>Density by<select data-w="density_by">${ins.way_labels.density.map(([k, l]) =>
                `<option value="${k}"${k === ins.ways.density_by ? " selected" : ""}>${esc(l)}</option>`).join("")}</select></label>
              <label>ABV<select data-w="abv_by">${[["brix_sg", "from Brix + SG"], ["measured", "measured"]].map(([k, l]) =>
                `<option value="${k}"${k === ins.ways.abv_by ? " selected" : ""}>${l}</option>`).join("")}</select></label>
              <label>ABV measured with<select data-w="abv_method">${ins.way_labels.abv.map(([k, l]) =>
                `<option value="${k}"${k === ins.ways.abv_method ? " selected" : ""}>${esc(l)}</option>`).join("")}</select></label>
            </div>
            <div class="mgroup"><h3>Titration (acidity, amino acidity)</h3>
              <label>Sample [ml]<input type="number" step="1" min="0" data-tt="sample_ml" value="${ins.titration.sample_ml}"></label>
              <label>NaOH [N]<input type="number" step="0.01" min="0" data-tt="naoh_n" value="${ins.titration.naoh_n}"></label>
            </div>
          </div>
          <h3 class="subhead">Pycnometer flasks</h3>
          <div class="tablewrap"><table class="ptable">
            <thead><tr><th>Name</th><th>Empty [g]</th><th>With water [g]</th><th>Water [g]</th><th></th></tr></thead>
            <tbody>${ins.flasks.map((f, i) => `<tr>
              <td><input class="nm wide" data-f="${i}.name" value="${esc(f.name)}"></td>
              <td><input type="number" step="0.001" data-f="${i}.empty_g" value="${g3(f.empty_g)}" style="width:90px"></td>
              <td><input type="number" step="0.001" data-f="${i}.water_g" value="${g3(f.water_g)}" style="width:90px"></td>
              <td class="out">${f.empty_g != null && f.water_g != null ? (f.water_g - f.empty_g).toFixed(3) : "–"}</td>
              <td><button class="x" data-del="${i}" title="Remove">✕</button></td></tr>`).join("")
              || '<tr><td colspan="5" class="hint">No flasks yet.</td></tr>'}</tbody>
          </table></div>
          <div class="btns"><button id="iAdd">+ Flask</button></div>
          <h3 class="subhead">Tares for weighing rice</h3>
          <div class="tablewrap"><table class="ptable">
            <thead><tr><th>Name</th><th>Weight [${TU.g}]</th><th></th></tr></thead>
            <tbody>${ins.tares.map((t, i) => `<tr>
              <td><input class="nm wide" data-t="${i}.name" value="${esc(t.name)}"></td>
              <td><input type="number" step="${TU.step(1)}" data-t="${i}.g" value="${TU.inp(t.g)}" style="width:90px"></td>
              <td><button class="x" data-tdel="${i}" title="Remove">✕</button></td></tr>`).join("")
              || '<tr><td colspan="3" class="hint">No tares yet.</td></tr>'}</tbody>
          </table></div>
          <div class="btns"><button id="iTAdd">+ Tare</button><button id="iSave" class="go">Save</button></div>
        </section>`;
      lockView(vi);
      vi.querySelectorAll("[data-k]").forEach(el => el.oninput = () => { ins[el.dataset.k] = el.value; setDirty(true); });
      vi.querySelectorAll("[data-tt]").forEach(el => el.oninput = () => { ins.titration[el.dataset.tt] = el.value; setDirty(true); });
      vi.querySelectorAll("[data-w]").forEach(el => el.onchange = () => { ins.ways[el.dataset.w] = el.value; setDirty(true); });
      vi.querySelectorAll("[data-f]").forEach(el => el.oninput = () => {
        const [i, k] = el.dataset.f.split(".");
        ins.flasks[+i][k] = k === "name" ? el.value : (el.value === "" ? null : +el.value);
        setDirty(true);
      });
      vi.querySelectorAll("[data-del]").forEach(bt => bt.onclick = () => { ins.flasks.splice(+bt.dataset.del, 1); setDirty(true); render(); });
      vi.querySelectorAll("[data-t]").forEach(el => el.oninput = () => {
        const [i, k] = el.dataset.t.split(".");
        ins.tares[+i][k] = k === "name" ? el.value : TU.read(el.value);       // kept in g
        setDirty(true);
      });
      vi.querySelectorAll("[data-tdel]").forEach(bt => bt.onclick = () => { ins.tares.splice(+bt.dataset.tdel, 1); setDirty(true); render(); });
      $("iTAdd").onclick = () => { ins.tares.push({ name: `Tare ${ins.tares.length + 1}`, g: null }); setDirty(true); render(); };
      $("iAdd").onclick = () => { ins.flasks.push({ name: `Flask ${ins.flasks.length + 1}`, empty_g: null, water_g: null }); setDirty(true); render(); };
      $("iSave").onclick = async () => {
        try { Object.assign(ins, await api("PUT", "/api/brewing/instruments", ins, ins.updated)); setDirty(false); render(); flash($("iSave")); }
        catch (e) { fail(e); }
      };
      setDirty(dirty);
    };
    render();
  }

  // ───────────────────────────────────────── templates
  async function templateList() {
    const live = pageLive();
    const [tpls, exs] = await Promise.all([loadTemplates(), api("GET", "/api/templates/examples").catch(() => [])]);
    if (!live()) return;
    vt.innerHTML = `
      <section class="card">
        <div class="card-head"><div class="htitle"><h2>Templates</h2>
          <span class="help" data-tip="A template holds shares in percent and the batch size; a new batch starts as a copy of it. A batch can be saved back as a template. A new template starts empty (no stages, additions or tasks) or as a copy of an example; Duplicate on a template copies it. Export all / JSON on a template: a file to import into this or another dashboard, with the reference course a template names.">?</span></div>
          <div class="headbtns">${tpls.length ? '<a class="btnlink" href="/api/templates/export.json">' + ico("save") + ' Export all</a>' : ""}
            <button id="tImport" class="need-write">Import …</button></div></div>
        <div class="proflib need-write">
          <label class="refpick">Start from <select id="ntFrom">${exs.map(e => `<option value="${esc(e.key)}" data-name="${esc(e.name)}">${esc(e.label)}</option>`).join("")}</select></label>
          <input id="ntName" class="txt" placeholder="Name of a new template">
          <button id="ntCreate">+ New template</button>
        </div>
        ${tpls.length ? `<div class="tablewrap"><table class="list">
          <thead><tr><th>Name</th><th>Last change</th></tr></thead>
          <tbody>${tpls.map(t => `<tr data-href="#templates/${t.id}">
            <td class="nm">${esc(t.name)}</td><td>${fmtDate(t.updated)}</td></tr>`).join("")}</tbody>
        </table></div>` : '<p class="hint">No templates.</p>'}
      </section>`;
    vt.querySelectorAll("tr[data-href]").forEach(tr => tr.onclick = () => location.hash = tr.dataset.href);
    importButton($("tImport"), r => {
      if (r.templates.length === 1 && !r.batches.length) location.hash = "templates/" + r.templates[0].id;
      else if (r.batches.length === 1) location.hash = "batches/" + r.batches[0].id;
      else templateList();
    });
    const fromName = () => { const o = $("ntFrom") && $("ntFrom").selectedOptions[0]; return o ? o.dataset.name : ""; };
    if ($("ntFrom")) $("ntFrom").onchange = () => { $("ntName").placeholder = fromName() || "Name of a new template"; };
    $("ntCreate").onclick = async () => {
      const name = $("ntName").value.trim() || fromName();
      if (!name) { $("ntName").focus(); return; }
      const body = $("ntFrom") ? { name, example: $("ntFrom").value } : { name };
      try { const t = await api("POST", "/api/templates", body); location.hash = "templates/" + t.id; }
      catch (e) { fail(e); }
    };
  }

  async function templateDetail(id) {
    const live = pageLive();
    let t;
    try { t = await api("GET", "/api/templates/" + id); }
    catch (e) { if (live()) vt.innerHTML = `<section class="card"><p>${esc(e.message)}</p><a href="#templates">← Templates</a></section>`; return; }
    if (!live()) return;
    vt.innerHTML = `
      ${pageHead(`<input id="tName" class="txt title" aria-label="Name of the template" value="${esc(t.name)}"${CAN("write") ? "" : " disabled"}>`,
        { to: "templates", name: "Templates", edit: true, sub: `Last change ${fmtDate(t.updated)}`,
          btns: `<span class="dirtyhint" hidden>unsaved changes</span><button id="tSave" class="need-write">Save</button>
            <button id="tBatch" class="go need-write" title="A new batch from this template">${ico("plus")}New batch</button>
            ${moreMenu(`<button id="tDup" class="need-write">Duplicate …</button>
              <a href="/api/templates/${id}/export.json" title="A file to import into this or another dashboard (with the reference course it names); saved changes only">Export: JSON</a>
              <hr class="need-write"><button id="tDel" class="danger need-write">Delete …</button>`)}` })}
      <div id="tEditor"></div>`;
    const ed = planEditor($("tEditor"), t.plan, t.amounts, { readonly: !CAN("write"), onChange: () => setDirty(true),
      water: `template/${id}`, beforeWater: async () => { if (dirty) await save(); } });
    $("tName").oninput = () => setDirty(true);
    const save = async () => { t.updated = (await api("PUT", "/api/templates/" + id, { name: $("tName").value, plan: ed.plan() }, t.updated)).updated; setDirty(false); };
    $("tSave").onclick = async () => {
      if (!planOk(ed.plan(), "Save")) return;
      try { await save(); if (live()) flash($("tSave")); } catch (e) { fail(e); }
    };
    $("tBatch").onclick = async () => {
      try {
        if (dirty) await save();
        const b = await api("POST", "/api/batches", { template_id: id });
        location.hash = "batches/" + b.id;
      } catch (e) { fail(e); }
    };
    $("tDup").onclick = async () => {
      const name = prompt("Name of the copy:", t.name + " (copy)");
      if (!name) return;
      try { const n = await api("POST", "/api/templates", { name, plan: ed.plan() }); setDirty(false); location.hash = "templates/" + n.id; }
      catch (e) { fail(e); }
    };
    $("tDel").onclick = async () => {
      if (!confirm(`Delete template "${t.name}"? Batches made from it keep their plan.`)) return;
      try { await api("DELETE", "/api/templates/" + id); setDirty(false); location.hash = "templates"; }
      catch (e) { fail(e); }
    };
  }

  // ───────────────────────────────────────── reference courses (library)
  const usedText = u => [...u.templates.map(t => `<a href="#templates/${t.id}">${ico("templates")} ${esc(t.name)}</a>`),
                         ...u.batches.map(x => `<a href="#batches/${x.id}">${ico("batches")} ${esc(x.name)}</a>`)].join(", ") || "–";

  async function referenceList() {
    const live = pageLive();
    const [list, batches] = await Promise.all([loadRefs(), api("GET", "/api/batches")]);
    if (!live()) return;
    const started = batches.filter(x => x.status !== "planned");
    vr.innerHTML = `
      <section class="card">
        <div class="card-head"><div class="htitle"><h2>Reference courses</h2>
          <span class="help" data-tip="${esc(REF_HELP)}">?</span></div></div>
        <div class="proflib need-write">
          <input id="nrName" class="txt" placeholder="Name of a new reference">
          <button id="nrCreate">+ New reference</button>
        </div>
        ${started.length ? `<div class="proflib need-write">
          <select id="nrBatch">${started.map(x => `<option value="${x.id}">${esc(x.name)}</option>`).join("")}</select>
          <button id="nrFrom" title="Its measurements become the points; set the spread afterwards">+ From a batch</button>
        </div>` : ""}
        ${list.length ? `<div class="tablewrap"><table class="list">
          <thead><tr><th>Name</th><th>Points</th><th>Moromi days</th><th>Used by</th><th>Last change</th></tr></thead>
          <tbody>${list.map(r => `<tr data-href="#references/${r.id}">
            <td class="nm">${esc(r.name)}</td><td>${r.n}</td>
            <td>${r.span ? `${fx(r.span[0], 1)} – ${fx(r.span[1], 1)}` : "–"}</td>
            <td>${usedText(r.used_by)}</td><td>${fmtDate(r.updated)}</td></tr>`).join("")}</tbody>
        </table></div>` : '<p class="hint">No reference courses yet.</p>'}
      </section>`;
    vr.querySelectorAll("tr[data-href]").forEach(tr => tr.onclick = e => {
      if (!e.target.closest("a")) location.hash = tr.dataset.href; });
    $("nrCreate").onclick = async () => {
      const name = $("nrName").value.trim();
      if (!name) { $("nrName").focus(); return; }
      try { const r = await api("POST", "/api/references", { name }); refsCache = null; location.hash = "references/" + r.id; }
      catch (e) { fail(e); }
    };
    if ($("nrFrom")) $("nrFrom").onclick = async () => {
      const bt = started.find(x => x.id === +$("nrBatch").value);
      const name = prompt("Name of the new reference course:", bt ? bt.name : "");
      if (!name) return;
      try { const r = await api("POST", "/api/references", { name, batch_id: bt.id }); refsCache = null; location.hash = "references/" + r.id; }
      catch (e) { fail(e); }
    };
  }

  async function referenceDetail(id) {
    const live = pageLive();
    let R, batches;
    try { [R, batches] = await Promise.all([api("GET", "/api/references/" + id), api("GET", "/api/batches")]); }
    catch (e) { if (live()) vr.innerHTML = `<section class="card"><p>${esc(e.message)}</p><a href="#references">← References</a></section>`; return; }
    if (!live()) return;
    const started = batches.filter(x => x.status !== "planned");
    let cmp = null, chart = null;                     // cmp: analysis rows of the batch shown for comparison
    const num = v => { const t = String(v).trim().replace(",", "."); return t === "" || isNaN(+t) ? null : +t; };
    const v = x => x == null ? "" : x;
    const COLS = [["mday", "Moromi day [d]", "0.5"], ["baume", "Baumé [°Bé]", "0.1"], ["baume_sd", "± SD", "0.05"],
                  ["abv", "ABV [%]", "0.1"], ["abv_sd", "± SD", "0.1"]];

    vr.innerHTML = `
      ${pageHead(`<input id="rName" class="txt title" aria-label="Name of the reference" value="${esc(R.name)}"${CAN("write") ? "" : " disabled"}>`,
        { to: "references", name: "References", edit: true, help: REF_HELP, sub: `Last change ${fmtDate(R.updated)} · used by ${usedText(R.used_by)}`,
          btns: `<span class="dirtyhint" hidden>unsaved changes</span><button id="rSave" class="go need-write">Save</button>
            ${moreMenu('<button id="rDup">Duplicate …</button><hr><button id="rDel" class="danger">Delete …</button>', "need-write")}` })}
      <section class="card">
        <div class="mgroups">
          <div class="mgroup"><h3>Spread (default)</h3>
            <label>Baumé ± SD [°Bé]<input type="number" step="0.05" min="0" id="rBsd" value="${R.baume_sd}"${CAN("write") ? "" : " disabled"}></label>
            <label>ABV ± SD [%]<input type="number" step="0.1" min="0" id="rAsd" value="${R.abv_sd}"${CAN("write") ? "" : " disabled"}></label>
          </div>
        </div>
        <label class="notes">Note<textarea id="rNote" rows="2" placeholder="Source, rice, yeast, temperature …"${CAN("write") ? "" : " disabled"}>${esc(R.note)}</textarea></label>
      </section>
      <section class="card">
        <div class="card-head"><div class="htitle"><h2>Course</h2>
          <span class="help" data-tip="Zoom: drag across the chart (touch, trackpad: pinch); swipe sideways to move; double-click or Reset zoom shows everything.">?</span></div>
          <div class="headbtns"><label class="refpick">Compare with<select id="rCmp"><option value="">— no batch —</option>
            ${started.map(x => `<option value="${x.id}">${esc(x.name)}</option>`).join("")}</select></label></div></div>
        <div class="chart-wrap"><canvas id="rChart"></canvas><div class="tip" id="rChartT" hidden></div></div>
        <div class="legend" id="rLegend"></div>
      </section>
      <section class="card">
        <div class="card-head"><div class="htitle"><h2>Points</h2>
          <span class="help" data-tip="Moromi day: Tomezoe = day 1, as the M-day column of a batch; days before it are below 1 and may be fractional. A point needs Baumé or ABV (or both). Empty SD = the default spread above. Rows are sorted by day when saving; the same day twice keeps the lower row.">?</span></div>
          <div class="headbtns"><button id="rAdd" class="need-write">+ Point</button></div></div>
        <div class="tablewrap"><table class="ptable" id="rTable"></table></div>
      </section>`;

    const sd = (q, k) => q[k + "_sd"] != null ? q[k + "_sd"] : (k === "baume" ? num($("rBsd").value) : num($("rAsd").value)) || 0;
    function table() {
      $("rTable").innerHTML = `<thead><tr>${COLS.map(([, h]) => `<th>${h}</th>`).join("")}<th></th></tr></thead>
        <tbody>${R.points.map((q, i) => `<tr>${COLS.map(([k, , step]) =>
          `<td><input type="number" step="${step}" data-i="${i}" data-k="${k}" value="${v(q[k])}"${k.endsWith("_sd") ? ` placeholder="${k === "baume_sd" ? $("rBsd").value : $("rAsd").value}"` : ""}${CAN("write") ? "" : " disabled"}></td>`).join("")}
          <td><button class="x need-write" data-del="${i}" title="Remove the point">✕</button></td></tr>`).join("")}</tbody>`;
      $("rTable").querySelectorAll("input").forEach(el => el.oninput = () => {
        R.points[+el.dataset.i][el.dataset.k] = num(el.value);
        setDirty(true); redraw();
      });
      $("rTable").querySelectorAll("[data-del]").forEach(bt => bt.onclick = () => {
        R.points.splice(+bt.dataset.del, 1); setDirty(true); table(); redraw();
      });
    }

    function draw() {
      const c = COL();
      const pts = R.points.filter(q => q.mday != null).map(q => ({ ...q,
        baume_sd: q.baume == null ? null : sd(q, "baume"), abv_sd: q.abv == null ? null : sd(q, "abv") }))
        .sort((a, b2) => a.mday - b2.mday);
      const rows = (cmp || []).filter(r => !r.excluded && r.moromi_day != null);
      const xs = pts.map(q => q.mday).concat(rows.map(r => r.moromi_day));
      const xr = xs.length ? [Math.floor(Math.min(1, ...xs)) - 0.5, Math.ceil(Math.max(...xs)) + 0.5] : [0, 20];
      const beR = miniChart.range(pts.filter(q => q.baume != null).flatMap(q => [q.baume - 2 * q.baume_sd, q.baume + 2 * q.baume_sd])
        .concat(rows.map(r => r.baume)), 0.06, 2) || [-1, 8];
      const abR = miniChart.range(pts.filter(q => q.abv != null).flatMap(q => [q.abv - 2 * q.abv_sd, q.abv + 2 * q.abv_sd])
        .concat(rows.map(r => r.abv)), 0.06, 4) || [0, 20];
      const name = cmp ? $("rCmp").selectedOptions[0].textContent : "";
      const hover = pts.map(q => ({ x: q.mday, prio: true, html: `<div class="t">Moromi day ${fx(q.mday, 1)} · reference</div>
          ${q.baume != null ? `<div class="trow"><span>Baumé</span><b class="cham">${fx(q.baume, 2)} ± ${fx(q.baume_sd, 2)}</b></div>` : ""}
          ${q.abv != null ? `<div class="trow"><span>ABV</span><b class="rh">${fx(q.abv, 1)} ± ${fx(q.abv_sd, 1)} %</b></div>` : ""}` }))
        .concat(rows.map(r => ({ x: r.moromi_day, html: `<div class="t">Moromi day ${fx(r.moromi_day, 1)} · ${esc(name)}</div>
          <div class="trow"><span>Baumé</span><b class="cham">${fx(r.baume, 2)}</b></div>
          <div class="trow"><span>ABV</span><b class="rh">${r.abv == null ? "–" : fx(r.abv, 1) + " %"}</b></div>` })));
      const spec = {
        height: 330, x: { min: xr[0], max: xr[1], integer: true, label: "Moromi day [d] (Tomezoe = 1)" }, zoom: { min: 1 },
        panels: [{
          y: { min: beR[0], max: beR[1], fmt: x => x.toFixed(1), color: c.be, label: "Baumé [°Bé]" },
          y2: { min: Math.max(0, abR[0]), max: abR[1], fmt: x => x.toFixed(0), color: c.abv, label: "ABV [%]" },
          layers: [
            ...refLayers(pts, "mday", "abv", c.abv, "y2"),
            ...refLayers(pts, "mday", "baume", c.be, "y"),
            { type: "points", pts: pts.filter(q => q.baume != null).map(q => [q.mday, q.baume, { hollow: true }]), color: c.be, r: 2.6 },
            { type: "points", axis: "y2", pts: pts.filter(q => q.abv != null).map(q => [q.mday, q.abv, { hollow: true }]), color: c.abv, r: 2.6 },
            { type: "line", pts: rows.filter(r => r.baume != null).map(r => [r.moromi_day, r.baume]), color: c.be },
            { type: "points", pts: rows.filter(r => r.baume != null).map(r => [r.moromi_day, r.baume]), color: c.be },
            { type: "line", axis: "y2", pts: rows.filter(r => r.abv != null).map(r => [r.moromi_day, r.abv]), color: c.abv },
            { type: "points", axis: "y2", pts: rows.filter(r => r.abv != null).map(r => [r.moromi_day, r.abv]), color: c.abv },
          ],
        }],
        markers: [{ x: 1, label: "Tomezoe" }],
        hover,
      };
      if (chart && document.body.contains(chart.canvas)) chart.setSpec(spec);
      else { chart = miniChart($("rChart"), $("rChartT"), spec); chart.canvas = $("rChart"); }
      const it = (color, label, kind = "dot") => `<span class="lgi ${kind}"><i style="--c:${color}"></i>${label}</span>`;
      $("rLegend").innerHTML = [it(alpha(c.be, 0.3), "Baumé ±1 / ±2 SD", "band"), it(alpha(c.abv, 0.3), "ABV ±1 / ±2 SD", "band"),
        ...(cmp ? [it(c.be, `${esc(name)}: Baumé`), it(c.abv, `${esc(name)}: ABV`)] : [])].join("");
    }
    let rt = null;
    const redraw = () => { clearTimeout(rt); rt = setTimeout(draw, 150); };
    redrawCharts = () => { if (chart && document.body.contains(chart.canvas)) chart.redraw(); };

    const body = () => ({ name: $("rName").value, note: $("rNote").value, baume_sd: num($("rBsd").value),
                          abv_sd: num($("rAsd").value), points: R.points });
    ["rName", "rNote"].forEach(k => $(k).addEventListener("input", () => setDirty(true)));
    ["rBsd", "rAsd"].forEach(k => $(k).addEventListener("input", () => {
      setDirty(true); redraw();
      $("rTable").querySelectorAll(`input[data-k="${k === "rBsd" ? "baume_sd" : "abv_sd"}"]`).forEach(el => el.placeholder = $(k).value);
    }));
    $("rAdd").onclick = () => {
      const last = R.points[R.points.length - 1];
      R.points.push({ mday: last && last.mday != null ? last.mday + 1 : 1, baume: null, baume_sd: null, abv: null, abv_sd: null });
      setDirty(true); table();
      const ins = $("rTable").querySelectorAll('input[data-k="baume"]');
      if (ins.length) ins[ins.length - 1].focus();
    };
    $("rSave").onclick = async () => {
      try {
        R = await api("PUT", "/api/references/" + id, body(), R.updated);
        refsCache = null; setDirty(false);
        if (!live()) return;
        $("rBsd").value = R.baume_sd; $("rAsd").value = R.abv_sd;
        table(); draw(); flash($("rSave"));
      } catch (e) { fail(e); }
    };
    $("rDup").onclick = async () => {
      const name = prompt("Name of the copy:", R.name + " (copy)");
      if (!name) return;
      try { const n = await api("POST", "/api/references", { ...body(), name }); refsCache = null; setDirty(false); location.hash = "references/" + n.id; }
      catch (e) { fail(e); }
    };
    $("rDel").onclick = async () => {
      const n = R.used_by.templates.length + R.used_by.batches.length;
      if (!confirm(`Delete reference "${R.name}"?${n ? ` ${n} template(s) / batch(es) using it will have no reference.` : ""}`)) return;
      try { await api("DELETE", "/api/references/" + id); refsCache = null; setDirty(false); location.hash = "references"; }
      catch (e) { fail(e); }
    };
    $("rCmp").onchange = async () => {
      const bid = $("rCmp").value;
      try { cmp = bid ? (await api("GET", `/api/batches/${bid}/analysis`)).rows : null; draw(); }
      catch (e) { fail(e); }
    };
    table();
    draw();
  }

  // ───────────────────────────────────────── calculators (sake/calc.py)
  const QUICK_HELP = "A sample without a batch, nothing is stored. SG from the pycnometer, measured directly, or from a known SMV; "
    + "ABV from Brix and SG as for the moromi (with the calibration below), or as measured. Extract: dissolved solids without the alcohol; "
    + "original extract: extract plus what has been fermented. Acids: the NaOH used in the titration, converted to san-do for the sample volume and NaOH strength.";
  const BLEND_HELP = "Mix sake from tanks or batches, and water. Each row: volume and what was measured. Leave up to two volumes empty and set as many targets: "
    + "the empty volumes are solved so the blend meets them (e.g. the water to dilute a genshu to 15.5 %, or two sake to a target SMV and a total volume). "
    + "ABV, acidity and amino acidity mix by volume; the SMV through the specific gravity. Volumes are taken as additive "
    + "(alcohol and water shrink a little when mixed, so the real ABV ends slightly higher). Water counts as 0 for all values.";
  const BLEND_KEY = "fermenti.blend";
  const BLEND_COLS = [["abv", "ABV [%]", 0.1], ["smv", "SMV", 0.5], ["acidity", "Acidity", 0.05], ["amino", "Amino", 0.05]];

  async function calcView() {
    const vc = $("view-calc");
    const live = pageLive();
    const [ins, sources] = await Promise.all([api("GET", "/api/brewing/instruments"), api("GET", "/api/calc/sources")]);
    if (!live()) return;
    const t = ins.titration;
    vc.innerHTML = `
      <section class="card">
        <div class="card-head"><div class="htitle"><h2>Quick analysis</h2><span class="help" data-tip="${esc(QUICK_HELP)}">?</span></div></div>
        <div class="mform"><div class="mgroups">
          <div class="mgroup"><h3>Sample</h3>
            <label>Brix [°Bx] (refractometer)<input type="number" step="0.1" id="qBrix"></label>
            <label class="chk"><input type="radio" name="qMode" value="sg" checked> SG measured directly</label>
            <label class="chk"><input type="radio" name="qMode" value="flask"> Pycnometer</label>
            <label class="chk"><input type="radio" name="qMode" value="smv"> SMV known</label>
            <div id="qSgBox"><label>SG<input type="number" step="0.0001" id="qSg"></label></div>
            <div id="qFlaskBox" hidden>
              <label>Flask<select id="qFlask"><option value="">— weights below —</option>
                ${ins.flasks.map(x => `<option>${esc(x.name)}</option>`).join("")}</select></label>
              <label>Empty [g]<input type="number" step="0.001" id="qEmpty"></label>
              <label>With water [g]<input type="number" step="0.001" id="qWater"></label>
              <label>With sample [g]<input type="number" step="0.001" id="qSample"></label>
            </div>
            <div id="qSmvBox" hidden><label>SMV (nihonshu-do)<input type="number" step="0.5" id="qSmv"></label></div>
            <label>ABV measured [%] (optional)<input type="number" step="0.1" id="qAbv"></label>
          </div>
          <div class="mgroup"><h3>Calibration</h3>
            <label>Brix offset [°Bx]<input type="number" step="0.1" id="qBo" value="${ins.brix_offset}"></label>
            <label>ABV offset [%]<input type="number" step="0.1" id="qAo" value="${ins.abv_offset}"></label>
            <div class="sub">From Instruments; changes here are not stored.</div>
          </div>
          <div class="mgroup"><h3>Acids by titration</h3>
            <label>Sample [ml]<input type="number" step="1" min="0" id="qTs" value="${t.sample_ml}"></label>
            <label>NaOH [N]<input type="number" step="0.01" min="0" id="qTn" value="${t.naoh_n}"></label>
            <label>Acidity: NaOH used [ml]<input type="number" step="0.05" min="0" id="qAcidMl"></label>
            <label>Amino acidity: NaOH used [ml]<input type="number" step="0.05" min="0" id="qAminoMl"></label>
          </div>
        </div></div>
        <div class="stats" id="qOut"></div>
      </section>
      <section class="card">
        <div class="card-head"><div class="htitle"><h2>Blending</h2><span class="help" data-tip="${esc(BLEND_HELP)}">?</span></div>
          <div class="headbtns"><button id="bdAdd">+ Sake</button><button id="bdWater">+ Water</button>
            ${sources.length ? `<select id="bdSrc"><option value="">+ From a batch …</option>
              ${sources.map(x => `<option value="${x.batch_id}">${esc(x.name)}</option>`).join("")}</select>` : ""}
            <button id="bdClear">Clear</button></div></div>
        <div class="tablewrap"><table class="ptable blend">
          <thead><tr><th>Name</th><th>Volume [L]</th>${BLEND_COLS.map(c => `<th>${c[1]}</th>`).join("")}<th>Share</th><th></th></tr></thead>
          <tbody id="bdRows"></tbody>
          <tfoot>
            <tr class="target"><td>Target</td><td><input type="number" step="0.1" min="0" data-tg="volume_l" placeholder="–"></td>
              ${BLEND_COLS.map(c => `<td><input type="number" step="${c[2]}" data-tg="${c[0]}" placeholder="–"></td>`).join("")}<td></td><td></td></tr>
            <tr class="mix"><td>Blend</td><td id="bdMixV">–</td>${BLEND_COLS.map(c => `<td id="bdMix_${c[0]}">–</td>`).join("")}<td></td><td></td></tr>
          </tfoot>
        </table></div>
        <div id="bdMsg" class="hint"></div>
      </section>`;

    // quick analysis
    const qmode = () => vc.querySelector('input[name="qMode"]:checked').value;
    const tile = (lbl, val, sub) => `<div class="stat"><div class="lbl">${lbl}</div><div class="val">${val}</div><div class="sub">${sub || ""}</div></div>`;
    let qt = null, qno = 0;                            // qno: only the answer to the last input counts
    const quick = () => {
      clearTimeout(qt);
      qt = setTimeout(async () => {
        if (!live()) return;                           // another page is open by now
        const n = id => numIn($(id)), m = qmode();
        const body = { brix: n("qBrix"), abv: n("qAbv"), brix_offset: n("qBo"), abv_offset: n("qAo"),
                       acid_ml: n("qAcidMl"), amino_ml: n("qAminoMl"), titr_sample_ml: n("qTs"), titr_naoh_n: n("qTn") };
        if (m === "sg") body.sg = n("qSg");
        if (m === "smv") body.smv = n("qSmv");
        if (m === "flask") Object.assign(body, { flask_empty_g: n("qEmpty"), flask_water_g: n("qWater"), flask_sample_g: n("qSample") });
        try {
          const my = ++qno, r = await api("POST", "/api/calc/quick", body);
          if (!live() || my !== qno) return;
          const has = [r.sg, r.acidity, r.amino].some(x => x != null);
          $("qOut").innerHTML = !has ? `<p class="hint">${esc(r.hints.join(" "))}</p>` : [
            r.sg != null && tile("SG", r.sg.toFixed(4), r.sg_source),
            r.sg != null && tile("Baumé", fx(r.baume, 2), "°Bé"),
            r.sg != null && tile("SMV", signed(r.smv, 1), r.smv > 0 ? "drier" : r.smv < 0 ? "sweeter" : ""),
            r.abv != null && tile("ABV", `${fx(r.abv, 1)} %`, r.abv_source),
            r.extract != null && tile("Extract", fx(r.extract, 2), "g / 100 ml"),
            r.orig_extract != null && tile("Original extract", fx(r.orig_extract, 1), "°P"),
            r.alcohol_ww != null && tile("Alcohol", `${fx(r.alcohol_ww, 1)} %`, "by weight"),
            r.acidity != null && tile("Acidity", fx(r.acidity, 2), "san-do"),
            r.amino != null && tile("Amino acidity", fx(r.amino, 2), "amino-san-do"),
          ].filter(Boolean).join("") + (r.hints.length ? `<p class="hint">${esc(r.hints.join(" "))}</p>` : "");
        } catch (e) { fail(e); }
      }, 250);
    };
    vc.querySelectorAll('input[name="qMode"]').forEach(el => el.onchange = () => {
      $("qSgBox").hidden = qmode() !== "sg"; $("qFlaskBox").hidden = qmode() !== "flask"; $("qSmvBox").hidden = qmode() !== "smv"; quick();
    });
    $("qFlask").onchange = () => {
      const x = ins.flasks.find(f => f.name === $("qFlask").value);
      if (x) { $("qEmpty").value = g3(x.empty_g); $("qWater").value = g3(x.water_g); }
      quick();
    };
    vc.querySelectorAll(".mform input").forEach(el => el.addEventListener("input", quick));
    quick();

    // blending
    let st;
    try { st = JSON.parse(localStorage.getItem(BLEND_KEY)); } catch (e) { st = null; }
    if (!st || !Array.isArray(st.components)) st = { components: [{ name: "Sake 1" }, { name: "Water", water: true }], targets: {} };
    const save = () => { try { localStorage.setItem(BLEND_KEY, JSON.stringify(st)); } catch (e) { /* private mode */ } };
    const v = x => x == null ? "" : x;
    const rows = () => {
      $("bdRows").innerHTML = st.components.map((c, i) => `<tr data-i="${i}"${c.water ? ' class="water"' : ""}>
        <td><input class="nm" data-c="name" value="${esc(c.name || "")}"${c.from ? ` title="${esc(c.from)}"` : ""}></td>
        <td><input type="number" step="0.01" min="0" data-c="volume_l" value="${v(c.volume_l)}" placeholder="solve"><span class="solved" id="bdS${i}"></span></td>
        ${BLEND_COLS.map(([k, , step]) => c.water ? '<td class="dim">0</td>'
          : `<td><input type="number" step="${step}" data-c="${k}" value="${v(c[k])}"></td>`).join("")}
        <td class="out" id="bdP${i}"></td>
        <td><button class="x" data-del="${i}" title="Remove">✕</button></td></tr>`).join("")
        || `<tr><td colspan="${BLEND_COLS.length + 4}" class="hint">Add sake and water.</td></tr>`;
      $("bdRows").querySelectorAll("input[data-c]").forEach(el => el.oninput = () => {
        const c = st.components[+el.closest("tr").dataset.i], k = el.dataset.c;
        c[k] = k === "name" ? el.value : numIn(el);
        save(); blend();
      });
      $("bdRows").querySelectorAll("[data-del]").forEach(bt => bt.onclick = () => { st.components.splice(+bt.dataset.del, 1); save(); rows(); blend(); });
    };
    vc.querySelectorAll("[data-tg]").forEach(el => {
      el.value = v(st.targets[el.dataset.tg]);
      el.oninput = () => { st.targets[el.dataset.tg] = numIn(el); save(); blend(); };
    });
    let bt = null, bno = 0;
    const blend = () => {
      clearTimeout(bt);
      bt = setTimeout(async () => {
        try {
          const my = ++bno, r = await api("POST", "/api/calc/blend", { components: st.components, targets: st.targets });
          if (!live() || my !== bno) return;
          const tot = r.mix.volume_l;
          r.components.forEach((c, i) => {
            const s = $("bdS" + i), p = $("bdP" + i);
            if (s) s.textContent = r.solved.includes(i) ? `→ ${fx(c.volume_l, 3)}` : "";
            if (p) p.textContent = tot && c.volume_l != null ? `${fx(100 * c.volume_l / tot, 1)} %` : "";
          });
          $("bdMixV").textContent = tot ? fx(tot, 3) : "–";
          for (const [k] of BLEND_COLS) {
            const x = r.mix[k];
            $("bdMix_" + k).textContent = !tot || x == null ? "–" : k === "smv" ? signed(x, 1) : fx(x, 2);
          }
          const open = st.components.filter(c => c.volume_l == null).length;
          $("bdMsg").innerHTML = r.problems.length ? `<span class="warnc">${esc(r.problems.join(" "))}</span>`
            : !open && Object.values(st.targets).some(x => x != null) ? "Leave a volume empty to solve it for a target." : "";
        } catch (e) { fail(e); }
      }, 250);
    };
    $("bdAdd").onclick = () => { st.components.push({ name: `Sake ${st.components.filter(c => !c.water).length + 1}` }); save(); rows(); blend(); };
    $("bdWater").onclick = () => { st.components.push({ name: "Water", water: true }); save(); rows(); blend(); };
    $("bdClear").onclick = () => { st = { components: [{ name: "Sake 1" }, { name: "Water", water: true }], targets: {} };
      vc.querySelectorAll("[data-tg]").forEach(el => el.value = ""); save(); rows(); blend(); };
    if ($("bdSrc")) $("bdSrc").onchange = () => {
      const x = sources.find(s => s.batch_id === +$("bdSrc").value);
      $("bdSrc").value = "";
      if (!x) return;
      const L = x.latest, last = Math.max(0, ...Object.values(L).map(o => o.ts));
      const c = { name: x.name, batch_id: x.batch_id, volume_l: x.tank_l == null ? null : +x.tank_l.toFixed(3),
                  from: last ? `Values from the sake analyses up to ${fmtDate(last)}` : "No sake analysis yet" };
      for (const [k] of BLEND_COLS) c[k] = L[k] ? L[k].value : null;
      st.components.push(c); save(); rows(); blend();
    };
    rows();
    blend();
  }

  // helpers shared with water.js (loaded after this file)
  window.brewingKit = { $, esc, fx, api, fail, fmtDate, setDirty, flash, sheet, segs, bigNum,
    tastings: { card: tastingsCard, radar: tasteWheel, aromaWheel, ssiQuad, termNames, lvl, devCharts } };

  // ───────────────────────────────────────── routing
  document.addEventListener("viewshown", e => {
    const { view, sub } = e.detail;
    const id = sub && sub[0] ? +sub[0] : null;
    if (view === "batches") (id ? batchDetail(id, sub[1], sub[2] === "log") : batchList()).catch(pageFail(fail));
    if (view === "templates") (id ? templateDetail(id) : templateList()).catch(pageFail(fail));
    if (view === "references") (id ? referenceDetail(id) : referenceList()).catch(pageFail(fail));
    if (view === "instruments") instrumentsView().catch(pageFail(fail));
    if (view === "calc") calcView().catch(pageFail(fail));
  });
})();
