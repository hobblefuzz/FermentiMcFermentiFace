"use strict";
// Shared by the batch and recipe pages (brewing_*.js, brewing.js) and, as window.brewingKit, by water.js,
// inventory.js, sensory.js, home.js, analysis.js, lab.js and titration.js: formats and units, requests with the
// check for changes by others, exchange files, the guard for unsaved changes.
(() => {
  // What the other files take from here and add to it. Values that change are read and set as kit.<name>.
  const kit = window.brewingKit = { flash };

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
  kit.U = unitsOf(null);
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
  kit.dirty = false;
  kit.lastHash = location.hash;
  function setDirty(on) {
    on = !!on;
    if (on !== kit.dirty) document.dispatchEvent(new CustomEvent("unsaved", { detail: on }));   // desktop.js
    kit.dirty = on;
    document.querySelectorAll(".dirtyhint").forEach(el => el.hidden = !on);
  }
  // Called by app.js before it switches views (hash change).
  window.beforeRoute = () => {
    if (location.hash === kit.lastHash) return true;
    if (kit.dirty && !confirm("Discard unsaved changes?")) {
      history.replaceState(null, "", kit.lastHash);   // stay where we are
      return false;
    }
    setDirty(false);
    kit.lastHash = location.hash;
    return true;
  };
  window.addEventListener("beforeunload", e => { if (kit.dirty) { e.preventDefault(); e.returnValue = ""; } });

  // ───────────────────────────────────────── pro mode, colours, days and amounts
  const PRO = (window.PREFS || {}).mode === "pro";               // System → Settings: traceability
  const LOTS_REQ = PRO && !!(window.PREFS || {}).lots_required;
  const LOTS_HINT = LOTS_REQ ? '<div class="sub warnc">Pro mode: each input needs a lot (from the inventory or its lot number).</div>' : "";

  const COL = () => ({ be: css("--cham"), abv: css("--rh"), t: css("--core"), tgt: css("--batt"),
                       heat: css("--heat"), press: css("--fan-i") });
  const signed = (v, d) => { if (v == null) return "–"; const r = +v.toFixed(d); return (r > 0 ? "+" : r < 0 ? "−" : "") + Math.abs(v).toFixed(d); };
  const WD = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
  const fmtDay = ts => { const d = new Date(ts * 1000); return `${WD[d.getDay()]} ${pad(d.getDate())}.${pad(d.getMonth() + 1)}.`; };
  const fmtWhen = ts => {                            // "Mon 07.12., 14:00" (to the hour)
    const d = new Date(Math.round(ts / 3600) * 3600 * 1000);
    return `${WD[d.getDay()]} ${pad(d.getDate())}.${pad(d.getMonth() + 1)}., ${pad(d.getHours())}:00`; };

  const amountText = (v, unit) => v == null ? "" : unit === "g" ? (v >= 1000 ? `${fx(v / 1000, 2)} kg` : `${fx(v, v < 10 ? 2 : 0)} g`)
    : unit === "ml" ? (v >= 1000 ? `${fx(v / 1000, 2)} L` : `${fx(v, 0)} ml`) : `${fx(v, 2)} ${esc(unit)}`;

  kit.redrawCharts = null;                            // of the page shown: draws its charts anew
  window.addEventListener("resize", () => {
    clearTimeout(window._bcT); window._bcT = setTimeout(() => kit.redrawCharts && kit.redrawCharts(), 150);
  });

  Object.assign(kit, { $, css, rgbaV, esc, fx, grams, unitsOf, pad, g3, fmtDate, localInput, api, fail, byOf,
    lockEntry, importButton, BASES, STAGE_BASES, sci, parseNum, STATUS, setDirty, PRO, LOTS_REQ, LOTS_HINT, COL,
    signed, WD, fmtWhen, amountText });
})();
