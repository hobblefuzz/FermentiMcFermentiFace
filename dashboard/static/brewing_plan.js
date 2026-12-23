"use strict";
// The plan editor of templates and batches.
(() => {
  const kit = window.brewingKit;
  const { esc, fx, grams, unitsOf, api, fail, BASES, STAGE_BASES, sci, parseNum, amountText, loadInv, fefoItem,
    ADD_CATS, endName, isStep, NO_PRESS, addOf, addedAt, planWarnings, TASKS_HELP, tasksEditor, loadRefs, refOptions } = kit;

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

  // Renders a plan into `root`. opts: { readonly, onChange(plan) }.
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
    const itemsOf = want => (kit.INV ? kit.INV.items : []).map(it => ({ it, r: want(it) })).filter(x => x.r)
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
      if (!kit.INV && !invAsked) { invAsked = true; loadInv().then(() => { if (document.body.contains(root)) render(); }); }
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
              <label>Reference course<select data-path="reference" data-refsel${dis}>${refOptions(kit.refsCache || [], p.reference)}</select></label>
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
      if (!kit.refsCache) loadRefs().then(list => {                 // fill the reference select once loaded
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
          if (im && v && kit.INV) {                              // the item's name; a yeast: its pitch rate and cells (the lot's first)
            const x = p.additions[+im[1]], it = kit.INV.items.find(y => y.uid === v), d = (it && it.data) || {};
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
          if (path === "links.koji_kin" && v && kit.INV) {       // the dose of the koji-kin item
            const d = ((kit.INV.items.find(x => x.uid === v) || {}).data) || {};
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

  Object.assign(kit, { LIMIT_FIELDS, endCritOpts, DBE_TIP, MOL_TIP, COURSE_SUB, planEditor });
})();
