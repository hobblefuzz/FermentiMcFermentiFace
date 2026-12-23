"use strict";
// Entry forms as a dialog, the ways a density and an ABV are measured, acids by titration.
(() => {
  const kit = window.brewingKit;
  const { $, esc, fx, g3, fail, setDirty } = kit;

  // ───────────────────────────────────────── entry forms as a dialog (measurement, note, sake analysis; inventory.js: lot, partner)
  // box: the form's place in the page, so a dialog goes with its page. on: {save, remove, closed}
  function sheet(box, { title, sub, body, live, isNew, wide }, on) {
    const from = document.activeElement, was = kit.dirty;   // was: something else on the page is not saved yet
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

  Object.assign(kit, { sheet, bigNum, segs, waysSheet, wireWaysSheet, acidsSheet, numIn, titrOf, acidFields,
    wireAcids, acidData, WAYS_HELP, wayLabel, waysStart, waysData, changeText });
})();
