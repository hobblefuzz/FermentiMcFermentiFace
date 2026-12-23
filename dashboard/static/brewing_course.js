"use strict";
// The course of a batch: chart, forecast, measurements.
// Every number comes from /api/batches/<id>/analysis (sake/batch.py).
(() => {
  const kit = window.brewingKit;
  const { $, css, rgbaV, esc, fx, g3, fmtDate, localInput, api, fail, lockEntry, setDirty, COL, signed, fmtWhen,
    sheet, bigNum, waysSheet, wireWaysSheet, acidsSheet, titrOf, wireAcids, acidData, WAYS_HELP, wayLabel,
    waysStart, waysData, changeText, endName, addOf, scheduleCard, loadRefs, refOptions, refCls, refTip, aheadText,
    alpha, refLayers, LIMIT_FIELDS, endCritOpts, DBE_TIP, MOL_TIP, COURSE_SUB, lotsCard, kojiCard, additionsCard,
    yieldCard, finishCard, sakeAnalysesCard, costsCard, tastings: { card: tastingsCard } } = kit;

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

  function analysisView(root, b) {
    let A = null, ins = null, form = null, ac = null;   // form: {ev} while the form is open

    async function load() {
      [A, ins] = await Promise.all([api("GET", `/api/batches/${b.id}/analysis`),
                                    ins ? ins : api("GET", "/api/brewing/instruments"),
                                    kit.refsCache ? null : loadRefs().catch(() => [])]);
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
            <div class="headbtns"><label class="refpick">Reference <select id="refSel">${refOptions(kit.refsCache || [], b.plan.reference)}</select></label>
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
      kit.redrawCharts = () => { if (document.body.contains(root)) charts.forEach(c => c.redraw()); };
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

  Object.assign(kit, { analysisView });
})();
