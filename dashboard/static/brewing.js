"use strict";
// Batches and recipe templates.
// Views: #batches (list), #batches/<id>, #templates (list), #templates/<id>,
// #instruments. A started batch shows its course, forecast and measurements.
// All amounts are computed on the server (/api/sake/calc) by the same tested
// Python code that later evaluates the batch — there is no second formula set
// in the browser.
(() => {
  const $ = id => document.getElementById(id);
  const css = v => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
  const esc = s => String(s ?? "").replace(/[&<>"']/g,
    c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const fx = (v, d = 0) => (v === null || v === undefined || isNaN(v)) ? "–" : Number(v).toFixed(d);
  const grams = v => (v === null || v === undefined || isNaN(v)) ? "–"
    : Math.abs(v) >= 100 ? Number(v).toFixed(0) : Math.abs(v) >= 10 ? Number(v).toFixed(1) : Number(v).toFixed(2);
  const pad = n => ("0" + n).slice(-2);
  const fmtDate = ts => { if (!ts) return "–"; const d = new Date(ts * 1000);
    return `${pad(d.getDate())}.${pad(d.getMonth() + 1)}.${d.getFullYear()} ${pad(d.getHours())}:${pad(d.getMinutes())}`; };
  const localInput = ts => { const d = new Date(ts * 1000);
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`; };

  async function api(method, url, body) {
    const r = await fetch(url, {
      method, headers: body !== undefined ? { "Content-Type": "application/json" } : {},
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.error || r.statusText);
    return j;
  }
  const fail = e => alert(e.message || e);

  const BASES = [["water_total", "per L total water"], ["water_stage", "per L water of the stage"],
                 ["rice_total", "per kg rice"], ["fixed", "fixed amount"]];
  const STATUS = { planned: "planned", running: "running", finished: "finished" };

  // ───────────────────────────────────────── unsaved changes guard
  let dirty = false, lastHash = location.hash;
  function setDirty(on) {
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
  // Inputs carry data-path ("size.vessel_l", "stages.2.rice_pct"); computed
  // cells carry data-out and are refreshed from the calc response.
  function planEditor(root, plan, amounts, opts) {
    let p = structuredClone(plan), a = amounts, timer = null;
    const ro = !!opts.readonly, dis = ro ? " disabled" : "";
    const uid = Math.random().toString(36).slice(2, 8);

    const inp = (path, val, attrs = "") =>
      `<input data-path="${path}" value="${esc(val ?? "")}"${attrs}${dis}>`;
    const numIn = (path, val, step = "any", w = "") =>
      inp(path, val, ` type="number" step="${step}"${w ? ` style="width:${w}"` : ""}`);
    const stageOpts = sel => p.stages.map(s =>
      `<option${s.name === sel ? " selected" : ""}>${esc(s.name)}</option>`).join("");

    function render() {
      const sizeVessel = p.size.mode !== "rice";
      root.innerHTML = `
        <div class="problems" data-out="problems" hidden></div>
        <section class="card">
          <div class="card-head"><h2>Size &amp; ratios</h2></div>
          <div class="mgroups">
            <div class="mgroup"><h3>Batch size</h3>
              <label class="chk"><input type="radio" name="sm-${uid}" value="vessel" data-path="size.mode"${sizeVessel ? " checked" : ""}${dis}> From the vessel</label>
              <label>Vessel volume L${numIn("size.vessel_l", p.size.vessel_l, "0.1")}</label>
              <label>Dry rice in % of the vessel volume${numIn("size.rice_pct_of_vessel", +(+p.size.rice_pct_of_vessel || 0).toFixed(2), "0.1")}</label>
              <label class="chk"><input type="radio" name="sm-${uid}" value="rice" data-path="size.mode"${sizeVessel ? "" : " checked"}${dis}> Fixed rice amount</label>
              <label>Dry rice g${numIn("size.rice_g", p.size.rice_g, "10")}</label>
            </div>
            <div class="mgroup"><h3>Ratios</h3>
              <label>Koji rice in % of the rice${numIn("koji_pct", p.koji_pct, "0.5")}</label>
              <label>Water in % of the rice (kumimizu)${numIn("water_pct", p.water_pct, "1")}</label>
            </div>
          </div>
          <div class="stats totals" data-out="totals"></div>
        </section>

        <section class="card">
          <div class="card-head"><div class="htitle"><h2>Stages</h2>
            <span class="help" data-tip="Shares of the total rice, koji rice and water per stage; each column has to add up to 100 %. Day = planned day after the start (day 0). The marked stage starts moromi day 1 (usually Tomezoe).">?</span></div></div>
          <div class="tablewrap"><table class="ptable">
            <thead><tr><th>Stage</th><th>Day</th><th>Rice %</th><th>Koji %</th><th>Water %</th>
              <th>Rice g</th><th>Koji g</th><th>Kakemai g</th><th>Water ml</th>
              <th title="Koji rice in % of the stage's rice">Koji-buai</th><th title="Water in % of the stage's rice">Kumimizu</th>
              <th title="Moromi day 1">Day 1</th>${ro ? "" : "<th></th>"}</tr></thead>
            <tbody>${p.stages.map((s, i) => `<tr>
              <td>${inp(`stages.${i}.name`, s.name, ' class="nm"')}</td>
              <td>${numIn(`stages.${i}.day`, s.day, "1")}</td>
              <td>${numIn(`stages.${i}.rice_pct`, s.rice_pct, "0.5")}</td>
              <td>${numIn(`stages.${i}.koji_pct`, s.koji_pct, "0.5")}</td>
              <td>${numIn(`stages.${i}.water_pct`, s.water_pct, "0.5")}</td>
              <td class="out" data-out="st.${i}.rice_g"></td><td class="out" data-out="st.${i}.koji_g"></td>
              <td class="out" data-out="st.${i}.kakemai_g"></td><td class="out" data-out="st.${i}.water_ml"></td>
              <td class="out" data-out="st.${i}.koji_buai"></td><td class="out" data-out="st.${i}.kumimizu"></td>
              <td><input type="radio" name="tome-${uid}" data-path="tome_stage" value="${esc(s.name)}"${s.name === p.tome_stage ? " checked" : ""}${dis}></td>
              ${ro ? "" : `<td><button class="x" data-del="stages.${i}" title="Remove stage">✕</button></td>`}
            </tr>`).join("")}</tbody>
            <tfoot><tr><th>Sum</th><th></th>
              <th data-out="sum.rice_pct"></th><th data-out="sum.koji_pct"></th><th data-out="sum.water_pct"></th>
              <th data-out="tot.rice_g"></th><th data-out="tot.koji_g"></th><th data-out="tot.kakemai_g"></th><th data-out="tot.water_ml"></th>
              <th data-out="tot.koji_buai"></th><th data-out="tot.kumimizu"></th><th></th>${ro ? "" : "<th></th>"}</tr></tfoot>
          </table></div>
          ${ro ? "" : '<div class="btns"><button data-add="stage">+ Stage</button></div>'}
        </section>

        <section class="card">
          <div class="card-head"><h2>Additions</h2></div>
          <div class="tablewrap"><table class="ptable">
            <thead><tr><th>Name</th><th>Dose</th><th>Unit</th><th>Per</th><th>Added at</th><th>Amount</th>${ro ? "" : "<th></th>"}</tr></thead>
            <tbody>${p.additions.map((x, i) => `<tr>
              <td>${inp(`additions.${i}.name`, x.name, ' class="nm wide"')}</td>
              <td>${numIn(`additions.${i}.dose`, x.dose, "any")}</td>
              <td>${inp(`additions.${i}.unit`, x.unit, ' class="unit"')}</td>
              <td><select data-path="additions.${i}.basis"${dis}>${BASES.map(([k, l]) =>
                `<option value="${k}"${k === x.basis ? " selected" : ""}>${l}</option>`).join("")}</select></td>
              <td><select data-path="additions.${i}.stage"${dis}>${stageOpts(x.stage)}</select></td>
              <td class="out" data-out="add.${i}"></td>
              ${ro ? "" : `<td><button class="x" data-del="additions.${i}" title="Remove">✕</button></td>`}
            </tr>`).join("")}</tbody>
          </table></div>
          ${ro ? "" : '<div class="btns"><button data-add="addition">+ Addition</button></div>'}
          <div class="mgroups" style="margin-top:.9rem">
            <div class="mgroup"><h3>Yeast (dry)</h3>
              <label>Pitch factor ×${numIn("yeast.factor", p.yeast.factor, "0.5")}</label>
              <label>Cells per g${numIn("yeast.cells_per_g", p.yeast.cells_per_g, "any")}</label>
              <label>Added at<select data-path="yeast.stage"${dis}>${stageOpts(p.yeast.stage)}</select></label>
              <div class="sub">Dry yeast: <b data-out="yeast"></b></div>
            </div>
          </div>
        </section>

        <section class="card">
          <div class="card-head"><div class="htitle"><h2>Targets &amp; analysis</h2>
            <span class="help" data-tip="Used by the measurements and forecasts of a batch. Bound water: water taken up by the rice when soaking and steaming, in % of the dry rice — enters the dissolution value.">?</span></div></div>
          <div class="mgroups">
            <div class="mgroup"><h3>Targets</h3>
              <label>Target SMV (+ dry, − sweet)${numIn("targets.smv", p.targets.smv, "0.5")}</label>
              <label>Target ABV %${numIn("targets.abv", p.targets.abv, "0.5")}</label>
              <label>Pressing on day${numIn("targets.press_day", p.targets.press_day, "1")}</label>
              <div class="sub">Target Baumé: <b data-out="target_be"></b></div>
            </div>
            <div class="mgroup"><h3>Analysis</h3>
              <label>Bound water % of dry rice${numIn("analysis.bound_water_pct", p.analysis.bound_water_pct, "1")}</label>
              <label>Forecast from day${numIn("analysis.regression_from_day", p.analysis.regression_from_day, "1")}</label>
            </div>
            <div class="mgroup"><h3>ΔBé warnings</h3>
              <label>Stall below Bé/day${numIn("analysis.stall_below", p.analysis.stall_below, "0.05")}</label>
              <label>… only while Baumé above${numIn("analysis.stall_only_above_be", p.analysis.stall_only_above_be, "0.1")}</label>
              <label>Very fast above Bé/day${numIn("analysis.fast_above", p.analysis.fast_above, "0.05")}</label>
            </div>
          </div>
          <label class="notes">Notes<textarea data-path="notes" rows="3"${dis}>${esc(p.notes)}</textarea></label>
        </section>`;
      wire();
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
        const ev = (el.tagName === "SELECT" || el.type === "radio") ? "change" : "input";
        el.addEventListener(ev, () => {
          const path = el.dataset.path;
          if (el.type === "radio" && !el.checked) return;
          let v = el.value;
          if (el.type === "number") v = v === "" ? 0 : +v;      // an empty field counts as 0
          if (/^stages\.\d+\.name$/.test(path)) {               // keep references to the stage
            const old = p.stages[+path.split(".")[1]].name;
            setPath(path, v);
            if (p.tome_stage === old) p.tome_stage = v;
            if (p.yeast.stage === old) p.yeast.stage = v;
            p.additions.forEach(x => { if (x.stage === old) x.stage = v; });
            el.closest("tr").querySelector('input[type="radio"]').value = v;
            clearTimeout(el._t);                               // refresh the selects once typing pauses
            el._t = setTimeout(() => root.querySelectorAll('select[data-path$=".stage"]').forEach(sel => {
              const sp = sel.dataset.path;
              sel.innerHTML = stageOpts(sp === "yeast.stage" ? p.yeast.stage : p.additions[+sp.split(".")[1]].stage);
            }), 400);
          } else {
            setPath(path, v);
          }
          changed();
        });
      });
      root.querySelectorAll("[data-del]").forEach(b => b.onclick = () => {
        const [list, i] = b.dataset.del.split(".");
        p[list].splice(+i, 1);
        changed(); render();
      });
      root.querySelectorAll("[data-add]").forEach(b => b.onclick = () => {
        if (b.dataset.add === "stage") {
          const last = p.stages[p.stages.length - 1];
          p.stages.push({ name: `Stage ${p.stages.length + 1}`, day: last ? last.day + 1 : 0,
                          rice_pct: 0, koji_pct: 0, water_pct: 0 });
        } else {
          p.additions.push({ name: "", dose: 0, unit: "g", basis: "fixed",
                             stage: p.stages[0] ? p.stages[0].name : null });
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
      pr.hidden = !am.problems.length;
      pr.innerHTML = am.problems.map(x => `⚠ ${esc(x)}`).join("<br>");
      root.querySelector('[data-out="totals"]').innerHTML =
        [["Dry rice", grams(am.rice_g) + " g"], ["Koji rice", grams(am.koji_g) + " g"],
         ["Kakemai", grams(am.kakemai_g) + " g"], ["Water", grams(am.water_ml) + " ml"],
         ["Dry yeast", grams(am.yeast.dry_g) + " g"]]
          .map(([l, v]) => `<div class="stat"><div class="lbl">${l}</div><div class="val">${v}</div></div>`).join("");
      am.stages.forEach((s, i) => {
        out(`st.${i}.rice_g`, grams(s.rice_g)); out(`st.${i}.koji_g`, grams(s.koji_g));
        out(`st.${i}.kakemai_g`, grams(s.kakemai_g), s.kakemai_g < -1e-6);
        out(`st.${i}.water_ml`, grams(s.water_ml));
        out(`st.${i}.koji_buai`, s.koji_buai == null ? "–" : fx(s.koji_buai, 1) + " %");
        out(`st.${i}.kumimizu`, s.kumimizu == null ? "–" : fx(s.kumimizu, 1) + " %");
      });
      const off = v => Math.abs(v - 100) > 0.001;
      out("sum.rice_pct", fx(am.sums.rice_pct, 1) + " %", off(am.sums.rice_pct));
      out("sum.koji_pct", fx(am.sums.koji_pct, 1) + " %", off(am.sums.koji_pct));
      out("sum.water_pct", fx(am.sums.water_pct, 1) + " %", off(am.sums.water_pct));
      out("tot.rice_g", grams(am.rice_g)); out("tot.koji_g", grams(am.koji_g));
      out("tot.kakemai_g", grams(am.kakemai_g)); out("tot.water_ml", grams(am.water_ml));
      out("tot.koji_buai", am.rice_g ? fx(100 * am.koji_g / am.rice_g, 1) + " %" : "–");
      out("tot.kumimizu", am.rice_g ? fx(100 * am.water_ml / am.rice_g, 1) + " %" : "–");
      am.additions.forEach((x, i) => out(`add.${i}`, x.amount == null ? "–" : `${grams(x.amount)} ${x.unit}`));
      out("yeast", grams(am.yeast.dry_g) + " g");
      out("target_be", fx(am.target_baume, 2) + " Bé");
    }

    render();
    return { plan: () => p };
  }

  // ───────────────────────────────────────── batches
  const vb = $("view-batches"), vt = $("view-templates");
  let templatesCache = [];

  async function loadTemplates() {
    templatesCache = await api("GET", "/api/templates");
    return templatesCache;
  }

  async function batchList() {
    const [list, tpls] = await Promise.all([api("GET", "/api/batches"), loadTemplates()]);
    const tname = id => (tpls.find(t => t.id === id) || {}).name || "–";
    const now = Date.now() / 1000;
    vb.innerHTML = `
      <section class="card">
        <div class="card-head"><h2>Batches</h2></div>
        <div class="proflib">
          <select id="nbTemplate">${tpls.map(t => `<option value="${t.id}">${esc(t.name)}</option>`).join("")}
            <option value="">— empty plan —</option></select>
          <input id="nbName" class="txt" placeholder="Name, e.g. ${new Date().toISOString().slice(2, 10).replace(/-/g, "")}">
          <button id="nbCreate">+ New batch</button>
        </div>
        ${list.length ? `<div class="tablewrap"><table class="list">
          <thead><tr><th>Name</th><th>Status</th><th>Template</th><th>Start</th><th>Day</th></tr></thead>
          <tbody>${list.map(b => `<tr data-href="#batches/${b.id}">
            <td class="nm">${esc(b.name)}</td>
            <td><span class="pill st-${b.status}">${STATUS[b.status] || b.status}</span></td>
            <td>${esc(tname(b.template_id))}</td>
            <td>${b.started ? fmtDate(b.started) : "–"}</td>
            <td>${b.status === "running" ? Math.floor((now - b.started) / 86400) : "–"}</td>
          </tr>`).join("")}</tbody></table></div>`
        : '<p class="hint">No batches yet. Pick a template and create the first one.</p>'}
      </section>`;
    vb.querySelectorAll("tr[data-href]").forEach(tr => tr.onclick = () => location.hash = tr.dataset.href);
    $("nbCreate").onclick = async () => {
      const tid = $("nbTemplate").value;
      try {
        const b = await api("POST", "/api/batches",
          { name: $("nbName").value, template_id: tid === "" ? null : +tid });
        location.hash = "batches/" + b.id;
      } catch (e) { fail(e); }
    };
  }

  async function batchDetail(id) {
    let b;
    try { b = await api("GET", "/api/batches/" + id); }
    catch (e) { vb.innerHTML = `<section class="card"><p>${esc(e.message)}</p><a href="#batches">← Batches</a></section>`; return; }
    const [tpls, devices] = await Promise.all([
      templatesCache.length ? templatesCache : loadTemplates(),
      fetch("/api/track/devices").then(r => r.json()).catch(() => [])]);
    const tpl = tpls.find(t => t.id === b.template_id);
    const planned = b.status === "planned", running = b.status === "running", started = !planned;
    const st = b.settings;
    if (st.tracker && !devices.includes(st.tracker)) devices.push(st.tracker);
    let meta = `Template: ${esc(tpl ? tpl.name : "–")} · created ${fmtDate(b.created)}`;
    if (b.started) {
      const day = (Date.now() / 1000 - b.started) / 86400;
      const tome = b.plan.stages.find(s => s.name === b.plan.tome_stage);
      meta += ` · started ${fmtDate(b.started)}`;
      if (running) {
        meta += ` · <b>day ${Math.floor(day)}</b>`;
        if (tome && day >= tome.day) meta += ` · moromi day ${Math.floor(day - tome.day) + 1} (planned Tomezoe)`;
      }
    }
    if (b.finished) meta += ` · finished ${fmtDate(b.finished)}`;
    vb.innerHTML = `
      <section class="card">
        <div class="card-head">
          <div class="htitle"><a class="back" href="#batches">← Batches</a></div>
          <span class="pill st-${b.status}">${STATUS[b.status]}</span>
        </div>
        <div class="bhead">
          <input id="bName" class="txt title" value="${esc(b.name)}">
          <span class="dirtyhint" hidden>unsaved changes</span>
        </div>
        <p class="hint">${meta}</p>
        <div class="btns">
          ${started ? '<button id="bMeas" class="go">+ Measurement</button>' : ""}
          <button id="bSave">Save</button>
          ${planned ? '<button id="bStart" class="go">▶ Start …</button>' : ""}
          ${running ? '<button id="bFinish">■ Finish</button>' : ""}
          ${b.status === "finished" ? '<button id="bReopen">Reopen</button>' : ""}
          <button id="bTpl">Save as template …</button>
          <button id="bDel" class="stop">Delete</button>
        </div>
        <div id="bStartForm" class="startform" hidden>
          <label>Day 0 (start) <input type="datetime-local" id="bStartTs" value="${localInput(Date.now() / 1000)}"></label>
          <button id="bStartGo" class="go">Start batch</button>
          <button id="bStartCancel">Cancel</button>
          <p class="hint">Starting freezes the plan; amounts are kept as they are now.</p>
        </div>
        <details class="bset">
          <summary>Batch settings</summary>
          <div class="mgroups">
            <div class="mgroup"><h3>Moromi temperature</h3>
              <label>From tracker<select id="bTracker"><option value="">— none —</option>
                ${devices.map(d => `<option${d === st.tracker ? " selected" : ""}>${esc(d)}</option>`).join("")}</select></label>
              <div class="sub">Without a tracker, temperatures entered with the measurements are used.</div>
            </div>
            <div class="mgroup"><h3>Calibration</h3>
              <label>Brix offset (added to each reading)<input type="number" step="0.1" id="bBrixOff" value="${st.brix_offset}"></label>
              <label>ABV offset % (added to the result)<input type="number" step="0.1" id="bAbvOff" value="${st.abv_offset}"></label>
            </div>
          </div>
        </details>
      </section>
      ${started ? `<div id="bAnalysis"></div>
      <details class="plandetails"><summary>Plan · frozen at the start</summary><div id="bEditor"></div></details>`
      : '<div id="bEditor"></div>'}`;
    const ed = planEditor($("bEditor"), b.plan, b.amounts, { readonly: !planned, onChange: () => setDirty(true) });
    const av = started ? analysisView($("bAnalysis"), b) : null;
    ["bName", "bTracker", "bBrixOff", "bAbvOff"].forEach(k => $(k).addEventListener("input", () => setDirty(true)));
    const save = async () => {
      const body = { name: $("bName").value, settings: {
        tracker: $("bTracker").value, brix_offset: $("bBrixOff").value, abv_offset: $("bAbvOff").value } };
      if (planned) body.plan = ed.plan();
      b = await api("PUT", "/api/batches/" + id, body);
      setDirty(false);
    };
    $("bSave").onclick = async () => {
      try { await save(); flash($("bSave")); if (av) await av.load(); } catch (e) { fail(e); }
    };
    if (started) $("bMeas").onclick = () => av.openForm(null);
    if (planned) {
      $("bStart").onclick = () => { $("bStartForm").hidden = false; };
      $("bStartCancel").onclick = () => { $("bStartForm").hidden = true; };
      $("bStartGo").onclick = async () => {
        const ts = new Date($("bStartTs").value).getTime() / 1000;
        if (isNaN(ts)) { alert("Pick a start date and time."); return; }
        try { await save(); await api("POST", `/api/batches/${id}/start`, { ts }); batchDetail(id); }
        catch (e) { fail(e); }
      };
    }
    if (running) $("bFinish").onclick = async () => {
      if (!confirm(`Mark "${b.name}" as finished?`)) return;
      try { await api("POST", `/api/batches/${id}/finish`, {}); batchDetail(id); } catch (e) { fail(e); }
    };
    if (b.status === "finished") $("bReopen").onclick = async () => {
      try { await api("POST", `/api/batches/${id}/reopen`, {}); batchDetail(id); } catch (e) { fail(e); }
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
    $("bDel").onclick = async () => {
      const warn = planned ? "" : " All its measurements will be lost.";
      if (!confirm(`Permanently delete batch "${b.name}"?${warn}`)) return;
      try { await api("DELETE", "/api/batches/" + id); setDirty(false); location.hash = "batches"; }
      catch (e) { fail(e); }
    };
    if (av) await av.load();
  }

  // ───────────────────────────────────────── batch analysis
  // Course chart, forecast, measurements (form + table), analysis charts.
  // Every number comes from /api/batches/<id>/analysis (sake/batch.py).
  const COL = () => ({ be: css("--cham"), abv: css("--rh"), t: css("--core"), tgt: css("--batt"),
                       heat: css("--heat"), press: css("--fan-i") });
  const signed = (v, d) => v == null ? "–" : (v > 0 ? "+" : v < 0 ? "−" : "") + Math.abs(v).toFixed(d);
  const WD = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
  const fmtDay = ts => { const d = new Date(ts * 1000); return `${WD[d.getDay()]} ${pad(d.getDate())}.${pad(d.getMonth() + 1)}.`; };
  const span = (lo, hi, d) => lo == null ? "–" : `${fx(lo, d)} – ${hi == null ? "open" : fx(hi, d)}`;
  let redrawCharts = null;
  window.addEventListener("resize", () => {
    clearTimeout(window._bcT); window._bcT = setTimeout(() => redrawCharts && redrawCharts(), 150);
  });

  function analysisView(root, b) {
    let A = null, ins = null, form = null;   // form: {ev} while the form is open

    async function load() {
      [A, ins] = await Promise.all([api("GET", `/api/batches/${b.id}/analysis`),
                                    ins ? ins : api("GET", "/api/brewing/instruments")]);
      render();
    }

    const day = ts => (ts - A.settings.start_ts) / 86400;
    const mday = r => r.moromi_day != null && r.moromi_day >= 1 ? r.moromi_day : null;

    function tipHtml(r) {
      const rate = r.rate === "stall" ? " · stall" : r.rate === "fast" ? " · fast" : "";
      const t = r.temp_mean != null ? `${fx(r.temp_mean, 1)} °C (${fx(r.temp_min, 1)}–${fx(r.temp_max, 1)})`
        : r.data.temp_c != null ? `${fx(r.data.temp_c, 1)} °C` : null;
      const note = r.note ? esc(r.note.length > 60 ? r.note.slice(0, 57) + "…" : r.note) : "";
      return `<div class="t">${fmtDate(r.ts)} · day ${fx(r.day, 1)}${mday(r) ? ` · moromi ${fx(mday(r), 1)}` : ""}</div>
        <div class="trow"><span>Baumé</span><b class="cham">${fx(r.baume, 2)}</b></div>
        <div class="trow"><span>ABV</span><b class="rh">${r.abv == null ? "–" : fx(r.abv, 1) + " %"}</b></div>
        ${r.delta_be != null ? `<div class="trow"><span>ΔBé / day</span><b>${fx(r.delta_be, 2)}${rate}</b></div>` : ""}
        ${t ? `<div class="trow"><span>Temp</span><b class="core">${t}</b></div>` : ""}
        ${r.excluded ? '<div class="t">excluded</div>' : ""}${note ? `<div class="t">${note}</div>` : ""}`;
    }

    // ── forecast tiles
    function forecastHtml() {
      const f = A.forecast, s0 = A.settings.start_ts;
      const tile = (lbl, val, sub) => `<div class="stat"><div class="lbl">${lbl}</div><div class="val">${val}</div><div class="sub">${sub}</div></div>`;
      const tiles = [tile("Target", `Bé ${fx(f.target_be, 2)}`, `SMV ${signed(-10 * f.target_be, 1)} · ABV ${fx(f.target_abv, 1)} %`)];
      const dc = f.decay, ln = f.linear, ab = f.ab;
      if (dc && dc.end_day) {
        const e = dc.end_day;
        tiles.push(tile("Target reached", fmtDay(s0 + e.value * 86400),
          `day ${fx(e.value, 1)} · 90 %: day ${span(e.low, e.high, 1)}`));
      } else if (dc) {
        tiles.push(tile("Target reached", "not at this pace", "Baumé levels out above the target"));
      } else {
        tiles.push(tile("Target reached", "–", `needs 3 measurements from day ${fx(f.from_day, 0)} with a slowing drop`));
      }
      if (dc) tiles.push(tile("Levels out at", `Bé ${fx(dc.floor_be, 2)}`, `90 %: ${span(dc.floor_low, dc.floor_high, 2)}`));
      if (ab && ab.abv_at_target) {
        const e = ab.abv_at_target;
        tiles.push(tile("ABV at the target", `${fx(e.value, 1)} %`, `A/B line · 90 %: ${span(e.low, e.high, 1)} %`));
      }
      if (ln && ln.end_day) {
        const e = ln.end_day;
        tiles.push(tile("Straight line", `day ${fx(e.value, 1)}`,
          `90 %: ${span(e.low, e.high, 1)} · ${signed(f.deviation_vs_plan, 1)} d vs. pressing day ${fx(f.press_day, 0)}`));
      }
      const n = dc ? dc.n : ln ? ln.n : 0;
      return `<div class="stats fc">${tiles.join("")}</div>
        <p class="hint">${n ? `From ${n} measurements since day ${fx(dc ? dc.first_day : f.from_day, 1)}. ` : ""}Ranges are 90 % intervals.
        The decay model follows a slowing fermentation; the straight line (as in the spreadsheet) tends to call the end too early.</p>`;
    }

    // ── measurement table (newest first, notes in between)
    function tableHtml() {
      const items = A.rows.map(r => ({ ts: r.ts, r })).concat(A.notes.map(n => ({ ts: n.ts, n })))
        .sort((a, b2) => b2.ts - a.ts);
      if (!items.length) return '<p class="hint">No measurements yet.</p>';
      const cols = 18;
      return `<div class="tablewrap"><table class="list mtable">
        <thead><tr><th>When</th><th>Day</th><th title="Moromi day (planned Tomezoe = 1)">M-day</th><th>Brix</th><th>SG</th>
          <th>Baumé</th><th>SMV</th><th>ABV %</th><th>ΔBé/d</th><th>Temp °C</th>
          <th title="Extract g/100 ml">Extract</th><th title="Original extract °P">Orig. ext.</th>
          <th title="Dissolved kg per kg rice">Dissol.</th><th title="mol/kg">Molality</th><th>BMD</th>
          <th title="Acidity ml">Acid</th><th title="Amino acidity ml">Amino</th><th>Note</th></tr></thead>
        <tbody>${items.map(({ r, n }) => {
          if (n) return `<tr data-note="${n.id}" class="noterow"><td>${fmtDate(n.ts)}</td><td>${fx(day(n.ts), 1)}</td>
            <td colspan="${cols - 2}" class="nm">📝 ${esc(n.note)}</td></tr>`;
          const d = r.data;
          const rate = r.rate === "stall" ? "bad" : r.rate === "fast" ? "warnc" : "";
          const temp = r.temp_mean != null
            ? `${fx(r.temp_mean, 1)} <span class="dim">${fx(r.temp_min, 1)}–${fx(r.temp_max, 1)}</span>`
            : fx(d.temp_c, 1);
          return `<tr data-ev="${r.id}"${r.excluded ? ' class="excl" title="excluded from ΔBé and forecast"' : ""}>
            <td>${fmtDate(r.ts)}</td><td>${fx(r.day, 1)}</td><td>${mday(r) ? fx(mday(r), 1) : "–"}</td>
            <td>${fx(d.brix, 1)}</td><td>${r.sg == null ? "–" : r.sg.toFixed(4)}</td>
            <td><b>${fx(r.baume, 2)}</b></td><td>${fx(r.smv, 1)}</td><td><b>${fx(r.abv, 1)}</b></td>
            <td class="${rate}">${fx(r.delta_be, 2)}${r.stall_suspected ? " ⚠" : ""}</td><td>${temp}</td>
            <td>${fx(r.extract, 2)}</td><td>${fx(r.orig_extract, 1)}</td><td>${fx(r.dissolution, 3)}</td>
            <td>${fx(r.molality, 2)}</td><td>${fx(r.bmd, 1)}</td><td>${fx(d.acidity, 1)}</td><td>${fx(d.amino, 1)}</td>
            <td class="nm">${esc(r.note)}</td></tr>`;
        }).join("")}</tbody></table></div>`;
    }

    function render() {
      const has = A.rows.length > 0;
      root.innerHTML = `
        <div class="problems"${A.warnings.length ? "" : " hidden"}>${A.warnings.map(w => "⚠ " + esc(w)).join("<br>")}</div>
        <section class="card">
          <div class="card-head"><div class="htitle"><h2>Course</h2>
            <span class="help" data-tip="Days since the start (day 0). Dashed lines: planned stages and pressing day. The shaded range is the 90 % interval for the day the target Baumé is reached.">?</span></div></div>
          ${has || A.temps.length ? `<div class="chart-wrap"><canvas id="cTime"></canvas><div class="tip" id="tTime" hidden></div></div>
          <div class="legend">${legend()}</div>` : '<p class="hint">The chart starts with the first measurement.</p>'}
        </section>
        <section class="card">
          <div class="card-head"><div class="htitle"><h2>Forecast</h2>
            <span class="help" data-tip="When Baumé reaches the target (from the target SMV), and the ABV it will have then. Uses the measurements from the 'forecast from day' of the plan on; excluded measurements are left out.">?</span></div></div>
          ${forecastHtml()}
        </section>
        <section class="card" id="measCard">
          <div class="card-head"><h2>Measurements</h2>
            <div class="headbtns"><button id="mAdd" class="go">+ Measurement</button><button id="nAdd">+ Note</button></div></div>
          <div id="mForm"></div>
          ${tableHtml()}
        </section>
        ${has ? `<section class="card"><div class="card-head"><h2>Analysis</h2></div>
          <div class="chartgrid">${[["cAB", "A/B line · Baumé over ABV"], ["cBMD", "BMD · Baumé × moromi day"],
            ["cDis", "Dissolution · kg per kg rice"], ["cMol", "Molality · mol/kg (estimate)"]].map(([id, t]) =>
            `<div><div class="ctitle">${t}</div><div class="chart-wrap"><canvas id="${id}"></canvas><div class="tip" id="${id}T" hidden></div></div></div>`).join("")}
          </div></section>` : ""}`;
      $("mAdd").onclick = () => openForm(null);
      $("nAdd").onclick = () => openForm({ kind: "note" });
      root.querySelectorAll("tr[data-ev]").forEach(tr => tr.onclick = () =>
        openForm({ kind: "measurement", ...A.rows.find(r => r.id === +tr.dataset.ev) }));
      root.querySelectorAll("tr[data-note]").forEach(tr => tr.onclick = () =>
        openForm({ kind: "note", ...A.notes.find(n => n.id === +tr.dataset.note) }));
      const charts = [];
      if (has || A.temps.length) charts.push(courseChart());
      if (has) charts.push(...smallCharts());
      redrawCharts = () => { if (document.body.contains(root)) charts.forEach(c => c.redraw()); };
      if (form) openForm(form.ev, true);
    }

    function legend() {
      const c = COL(), it = (color, label, kind = "dot") => `<span class="lgi ${kind}"><i style="--c:${color}"></i>${label}</span>`;
      return [it(c.be, "Baumé"), it(c.abv, "ABV %"), it(c.tgt, "target", "dash"), it(c.be, "forecast", "dash"),
              it("#8b97a6", "straight line", "dash"), it(c.t, "temperature", "line"),
              '<span class="lgi">○ excluded</span>'].join("");
    }

    // ── course: Baumé/ABV, ΔBé, temperature on one time axis
    function courseChart() {
      const c = COL(), f = A.forecast, s = A.settings, rows = A.rows;
      const valid = rows.filter(r => !r.excluded && r.baume != null);
      const now = b.status === "running" ? day(Date.now() / 1000) : null;
      const xmax = Math.ceil(Math.max(A.x_end, now != null ? now + 0.5 : 0, ...rows.map(r => r.day + 0.5)));
      const temps = A.temps.map(([t, v]) => [day(t), v]);
      const curves = f.curves;
      const beR = miniChart.range(rows.map(r => r.baume).concat([f.target_be],
        (curves.decay || []).map(p => p[1]), (curves.linear || []).map(p => p[1])), 0.08, 2) || [-2, 8];
      const abvMax = Math.ceil(Math.max(f.target_abv, ...rows.map(r => r.abv ?? 0)) + 1);
      const dR = miniChart.range(rows.map(r => r.delta_be).concat([0, s.fast_above]), 0.12, 0.6);
      const tR = miniChart.range(temps.map(p => p[1]).concat(rows.map(r => r.data.temp_c)), 0.12, 2);
      const end = f.decay && f.decay.end_day ? f.decay.end_day : f.linear && f.linear.end_day ? f.linear.end_day : null;
      const panels = [{
        weight: 3,
        y: { min: beR[0], max: beR[1], fmt: v => v.toFixed(1), color: c.be },
        y2: { min: 0, max: abvMax, fmt: v => v.toFixed(0), color: c.abv },
        layers: [
          end && end.low != null && { type: "vband", x0: end.low, x1: end.high ?? xmax, color: "rgba(90,169,255,.12)" },
          { type: "hline", y: f.target_be, color: c.tgt, dash: [5, 4], label: `target ${fx(f.target_be, 2)}` },
          curves.linear && { type: "line", pts: curves.linear, color: "rgba(139,151,166,.75)", dash: [2, 4], width: 1.4 },
          curves.decay && { type: "line", pts: curves.decay, color: c.be, dash: [6, 4], width: 1.4 },
          { type: "line", pts: valid.map(r => [r.day, r.baume]), color: c.be },
          { type: "points", pts: rows.filter(r => r.baume != null).map(r => [r.day, r.baume, { hollow: r.excluded }]), color: c.be },
          { type: "line", axis: "y2", pts: valid.filter(r => r.abv != null).map(r => [r.day, r.abv]), color: c.abv },
          { type: "points", axis: "y2", pts: rows.filter(r => r.abv != null).map(r => [r.day, r.abv, { hollow: r.excluded }]), color: c.abv },
        ].filter(Boolean),
      }];
      if (dR) panels.push({
        weight: 1, title: "ΔBé / day",
        y: { min: Math.min(dR[0], 0), max: dR[1], fmt: v => v.toFixed(1) },
        layers: [
          { type: "hline", y: s.stall_below, color: "rgba(255,138,128,.55)", dash: [3, 3] },
          { type: "hline", y: s.fast_above, color: "rgba(255,179,71,.55)", dash: [3, 3] },
          { type: "bars", w: 1, pts: rows.filter(r => r.delta_be != null).map(r => [r.day, r.delta_be,
            r.excluded ? "#3a444f" : r.rate === "stall" ? "#ff8a80" : r.rate === "fast" ? c.heat : "#6b7785"]) },
        ],
      });
      if (tR) panels.push({
        weight: 1.3, title: A.temp_source === "tracker" ? `Temperature °C · ${b.settings.tracker}` : "Temperature °C",
        y: { min: tR[0], max: tR[1], fmt: v => v.toFixed(1), color: c.t },
        layers: [
          { type: "line", pts: temps, color: c.t, width: 1.4 },
          { type: "points", pts: rows.filter(r => r.data.temp_c != null).map(r => [r.day, r.data.temp_c]), color: c.t, r: 2.6 },
        ],
      });
      const markers = A.stages.map(st => ({ x: st.day, label: st.name }));
      markers.push({ x: f.press_day, label: "pressing (plan)", color: c.press });
      if (now != null) markers.push({ x: now, label: "now", color: "rgba(230,233,238,.6)", dash: [1, 0] });
      const hover = rows.map(r => ({ x: r.day, html: tipHtml(r), prio: true }));
      const step = Math.max(1, Math.floor(temps.length / 400));
      temps.forEach((p, i) => { if (i % step === 0) hover.push({ x: p[0],
        html: `<div class="t">${fmtDate(A.temps[i][0])} · day ${fx(p[0], 1)}</div><div class="trow"><span>Temp</span><b class="core">${fx(p[1], 2)} °C</b></div>` }); });
      return miniChart($("cTime"), $("tTime"), {
        height: tR ? 430 : 340, x: { min: 0, max: xmax, integer: true, label: "day" }, panels, markers, hover });
    }

    // ── A/B line, BMD, dissolution, molality
    function smallCharts() {
      const c = COL(), f = A.forecast, rows = A.rows, out = [];
      const small = (id, pts, ycfg, extra = {}) => {
        const xs = pts.map(p => p[0]).concat(extra.xs || []), ys = pts.map(p => p[1]).concat(extra.ys || []);
        const xr = miniChart.range(xs, 0.08, extra.xmin || 2), yr = miniChart.range(ys, 0.1, extra.ymin || 0.2);
        if (!xr || !pts.length) { $(id).closest(".chart-wrap").innerHTML = '<p class="hint">No values yet.</p>'; return; }
        out.push(miniChart($(id), $(id + "T"), {
          height: 210, x: { min: xr[0], max: xr[1], integer: !!extra.integer, fmt: extra.xfmt || (v => String(v)), label: extra.xlabel },
          panels: [{ y: { min: yr[0], max: yr[1], fmt: ycfg.fmt, color: ycfg.color }, layers: (extra.layers || []).concat([
            { type: "line", pts: pts.filter(p => !p[2].hollow), color: ycfg.color, width: 1.4 },
            { type: "points", pts, color: ycfg.color }]) }],
          hover: pts.map(p => ({ x: p[0], html: tipHtml(p[3]) })),
        }));
      };
      const ab = rows.filter(r => r.abv != null && r.baume != null).map(r => [r.abv, r.baume, { hollow: r.excluded }, r]);
      const abt = f.ab && f.ab.abv_at_target;
      small("cAB", ab, { fmt: v => v.toFixed(1), color: c.be }, {
        xlabel: "ABV %", xs: abt ? [abt.value, abt.low, abt.high].filter(v => v != null) : [], ys: [f.target_be], ymin: 2,
        layers: [
          { type: "hline", y: f.target_be, color: c.tgt, dash: [5, 4] },
          abt && abt.low != null && { type: "hband", x0: abt.low, x1: abt.high ?? abt.value + 3, y: f.target_be, color: "rgba(90,169,255,.3)" },
          f.curves.ab && { type: "line", pts: f.curves.ab, color: "rgba(139,151,166,.75)", dash: [2, 4], width: 1.4 },
        ].filter(Boolean) });
      const byM = key => rows.filter(r => mday(r) && r[key] != null).map(r => [r.moromi_day, r[key], { hollow: r.excluded }, r]);
      small("cBMD", byM("bmd"), { fmt: v => v.toFixed(0), color: c.be }, { integer: true, xlabel: "moromi day", ymin: 5 });
      small("cDis", byM("dissolution"), { fmt: v => v.toFixed(2), color: c.abv }, { integer: true, xlabel: "moromi day", ymin: 0.05 });
      small("cMol", byM("molality"), { fmt: v => v.toFixed(1), color: c.heat }, { integer: true, xlabel: "moromi day", ymin: 0.3 });
      return out;
    }

    // ── form for a measurement or a note
    const val = id => { const el = $(id); if (!el) return null; const v = el.value.trim().replace(",", "."); return v === "" || isNaN(+v) ? null : +v; };

    function openForm(ev, keep) {
      ev = ev || { kind: "measurement" };
      form = { ev };
      const box = $("mForm");
      const isNew = ev.id == null, note = ev.kind === "note";
      const d = ev.data || {};
      const lastFlask = [...A.rows].reverse().find(r => r.data.flask_empty_g != null);
      const lastDirect = [...A.rows].reverse().find(r => r.data.sg != null || r.data.flask_sample_g != null);
      const flasks = ins.flasks;
      let empty = d.flask_empty_g, water = d.flask_water_g, flask = d.flask || "";
      if (isNew) {
        const src = lastFlask ? lastFlask.data : flasks[0] ? { flask: flasks[0].name, flask_empty_g: flasks[0].empty_g, flask_water_g: flasks[0].water_g } : {};
        empty = src.flask_empty_g; water = src.flask_water_g; flask = src.flask || "";
      }
      const direct = isNew ? !!(lastDirect && lastDirect.data.sg != null) : d.sg != null;
      const v = x => x == null ? "" : x;
      box.innerHTML = note ? `
        <div class="mform">
          <div class="mgroups"><div class="mgroup"><h3>${isNew ? "New note" : "Note"}</h3>
            <label>Date &amp; time<input type="datetime-local" id="fTs" value="${localInput(ev.ts || Date.now() / 1000)}"></label>
          </div></div>
          <label class="notes">Note<textarea id="fNote" rows="2">${esc(ev.note || "")}</textarea></label>
          <div class="btns"><button id="fSave" class="go">Save</button><button id="fCancel">Cancel</button>
            ${isNew ? "" : '<button id="fDel" class="stop">Delete</button>'}</div>
        </div>` : `
        <div class="mform">
          <div class="mgroups">
            <div class="mgroup"><h3>${isNew ? "New measurement" : "Measurement"}</h3>
              <label>Date &amp; time<input type="datetime-local" id="fTs" value="${localInput(ev.ts || Date.now() / 1000)}"></label>
              <label>Brix °Bx (refractometer)<input type="number" step="0.1" id="fBrix" value="${v(d.brix)}"></label>
              <label>Temperature °C (optional)<input type="number" step="0.1" id="fTemp" value="${v(d.temp_c)}"></label>
            </div>
            <div class="mgroup"><h3>Specific gravity</h3>
              <label class="chk"><input type="radio" name="fMode" value="flask"${direct ? "" : " checked"}> Pycnometer</label>
              <label class="chk"><input type="radio" name="fMode" value="sg"${direct ? " checked" : ""}> SG measured directly</label>
              <div id="fFlaskBox"${direct ? " hidden" : ""}>
                <label>Flask<select id="fFlask"><option value="">— weights below —</option>
                  ${flasks.map(x => `<option${x.name === flask ? " selected" : ""}>${esc(x.name)}</option>`).join("")}</select></label>
                <label>Empty g<input type="number" step="0.001" id="fEmpty" value="${v(empty)}"></label>
                <label>With water g<input type="number" step="0.001" id="fWater" value="${v(water)}"></label>
                <label>With sample g<input type="number" step="0.001" id="fSample" value="${v(d.flask_sample_g)}"></label>
              </div>
              <div id="fSgBox"${direct ? "" : " hidden"}><label>SG<input type="number" step="0.0001" id="fSg" value="${v(d.sg)}"></label></div>
            </div>
            <div class="mgroup"><h3>Optional</h3>
              <label>Acidity ml<input type="number" step="0.1" id="fAcid" value="${v(d.acidity)}"></label>
              <label>Amino acidity ml<input type="number" step="0.1" id="fAmino" value="${v(d.amino)}"></label>
              <label class="chk"><input type="checkbox" id="fExcl"${ev.excluded ? " checked" : ""}> Exclude from ΔBé and forecast</label>
            </div>
          </div>
          <label class="notes">Note<textarea id="fNote" rows="2">${esc(ev.note || "")}</textarea></label>
          <div class="preview" id="fPrev"></div>
          <div class="btns"><button id="fSave" class="go">Save</button><button id="fCancel">Cancel</button>
            ${isNew ? "" : '<button id="fDel" class="stop">Delete</button>'}</div>
        </div>`;
      const mode = () => (box.querySelector('input[name="fMode"]:checked') || {}).value;
      const payload = () => {
        const ts = new Date($("fTs").value).getTime() / 1000;
        if (note) return { ts, kind: "note", note: $("fNote").value };
        const data = { brix: val("fBrix"), temp_c: val("fTemp"), acidity: val("fAcid"), amino: val("fAmino") };
        if (mode() === "sg") data.sg = val("fSg");
        else Object.assign(data, { flask: $("fFlask").value, flask_empty_g: val("fEmpty"),
                                   flask_water_g: val("fWater"), flask_sample_g: val("fSample") });
        return { ts, kind: "measurement", data, note: $("fNote").value, excluded: $("fExcl").checked };
      };
      let pt = null;
      const preview = () => {
        if (note) return;
        clearTimeout(pt);
        pt = setTimeout(async () => {
          const p = payload();
          try {
            const r = await api("POST", `/api/batches/${b.id}/preview`, { ...p, id: ev.id });
            $("fPrev").innerHTML = !r || r.sg == null ? "Enter the flask weights or the SG."
              : `SG <b>${r.sg.toFixed(4)}</b> · Baumé <b>${fx(r.baume, 2)}</b> · SMV <b>${fx(r.smv, 1)}</b> · ABV <b>${r.abv == null ? "–" : fx(r.abv, 1) + " %"}</b>`
                + (r.delta_be != null ? ` · ΔBé/day <b class="${r.rate === "stall" ? "bad" : r.rate === "fast" ? "warnc" : ""}">${fx(r.delta_be, 2)}</b>` : "")
                + ` · day ${fx(r.day, 1)}`;
          } catch (e) { $("fPrev").textContent = ""; }
        }, 300);
      };
      box.querySelectorAll("input, select, textarea").forEach(el => el.addEventListener("input", () => { setDirty(true); preview(); }));
      box.querySelectorAll('input[name="fMode"]').forEach(el => el.onchange = () => {
        $("fFlaskBox").hidden = mode() === "sg"; $("fSgBox").hidden = mode() !== "sg"; preview();
      });
      if ($("fFlask")) $("fFlask").onchange = () => {
        const x = flasks.find(f => f.name === $("fFlask").value);
        if (x) { $("fEmpty").value = v(x.empty_g); $("fWater").value = v(x.water_g); }
        preview();
      };
      const close = () => { form = null; box.innerHTML = ""; setDirty(false); };
      $("fCancel").onclick = close;
      $("fSave").onclick = async () => {
        const p = payload();
        if (isNaN(p.ts)) { alert("Pick a date and time."); return; }
        try {
          if (isNew) await api("POST", `/api/batches/${b.id}/events`, p);
          else await api("PUT", `/api/batches/${b.id}/events/${ev.id}`, p);
          close(); await load();
        } catch (e) { fail(e); }
      };
      if ($("fDel")) $("fDel").onclick = async () => {
        if (!confirm(note ? "Delete this note?" : `Delete the measurement of ${fmtDate(ev.ts)}?`)) return;
        try { await api("DELETE", `/api/batches/${b.id}/events/${ev.id}`); close(); await load(); }
        catch (e) { fail(e); }
      };
      preview();
      if (!keep) box.scrollIntoView({ behavior: "smooth", block: "start" });
      const first = note ? $("fNote") : $("fBrix");
      if (!keep && first) setTimeout(() => first.focus({ preventScroll: true }), 300);
    }

    return { load, openForm: ev => openForm(ev) };
  }

  // ───────────────────────────────────────── instruments
  async function instrumentsView() {
    const vi = $("view-instruments");
    const ins = await api("GET", "/api/brewing/instruments");
    const render = () => {
      vi.innerHTML = `
        <section class="card">
          <div class="card-head"><div class="htitle"><h2>Instruments</h2>
            <span class="help" data-tip="Flasks (pycnometers) fill their weights into the measurement form. Calibration offsets are copied into each new batch and can be changed there.">?</span></div>
            <span class="dirtyhint" hidden>unsaved changes</span></div>
          <div class="mgroups">
            <div class="mgroup"><h3>Calibration for new batches</h3>
              <label>Brix offset (added to each reading)<input type="number" step="0.1" data-k="brix_offset" value="${ins.brix_offset}"></label>
              <label>ABV offset % (added to the result)<input type="number" step="0.1" data-k="abv_offset" value="${ins.abv_offset}"></label>
            </div>
          </div>
          <h3 class="subhead">Pycnometer flasks</h3>
          <div class="tablewrap"><table class="ptable">
            <thead><tr><th>Name</th><th>Empty g</th><th>With water g</th><th>Water g</th><th></th></tr></thead>
            <tbody>${ins.flasks.map((f, i) => `<tr>
              <td><input class="nm wide" data-f="${i}.name" value="${esc(f.name)}"></td>
              <td><input type="number" step="0.001" data-f="${i}.empty_g" value="${f.empty_g ?? ""}" style="width:90px"></td>
              <td><input type="number" step="0.001" data-f="${i}.water_g" value="${f.water_g ?? ""}" style="width:90px"></td>
              <td class="out">${f.empty_g != null && f.water_g != null ? (f.water_g - f.empty_g).toFixed(3) : "–"}</td>
              <td><button class="x" data-del="${i}" title="Remove">✕</button></td></tr>`).join("")
              || '<tr><td colspan="5" class="hint">No flasks yet.</td></tr>'}</tbody>
          </table></div>
          <div class="btns"><button id="iAdd">+ Flask</button><button id="iSave" class="go">Save</button></div>
        </section>`;
      vi.querySelectorAll("[data-k]").forEach(el => el.oninput = () => { ins[el.dataset.k] = el.value; setDirty(true); });
      vi.querySelectorAll("[data-f]").forEach(el => el.oninput = () => {
        const [i, k] = el.dataset.f.split(".");
        ins.flasks[+i][k] = k === "name" ? el.value : (el.value === "" ? null : +el.value);
        setDirty(true);
      });
      vi.querySelectorAll("[data-del]").forEach(bt => bt.onclick = () => { ins.flasks.splice(+bt.dataset.del, 1); setDirty(true); render(); });
      $("iAdd").onclick = () => { ins.flasks.push({ name: `Flask ${ins.flasks.length + 1}`, empty_g: null, water_g: null }); setDirty(true); render(); };
      $("iSave").onclick = async () => {
        try { Object.assign(ins, await api("PUT", "/api/brewing/instruments", ins)); setDirty(false); render(); flash($("iSave")); }
        catch (e) { fail(e); }
      };
      setDirty(dirty);
    };
    render();
  }

  // ───────────────────────────────────────── templates
  async function templateList() {
    const tpls = await loadTemplates();
    vt.innerHTML = `
      <section class="card">
        <div class="card-head"><div class="htitle"><h2>Templates</h2>
          <span class="help" data-tip="A template holds shares in percent and the batch size; a new batch starts as a copy of it. A batch can be saved back as a template.">?</span></div></div>
        <div class="proflib">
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
    $("ntCreate").onclick = async () => {
      const name = $("ntName").value.trim();
      if (!name) { $("ntName").focus(); return; }
      try { const t = await api("POST", "/api/templates", { name }); location.hash = "templates/" + t.id; }
      catch (e) { fail(e); }
    };
  }

  async function templateDetail(id) {
    let t;
    try { t = await api("GET", "/api/templates/" + id); }
    catch (e) { vt.innerHTML = `<section class="card"><p>${esc(e.message)}</p><a href="#templates">← Templates</a></section>`; return; }
    vt.innerHTML = `
      <section class="card">
        <div class="card-head"><div class="htitle"><a class="back" href="#templates">← Templates</a></div></div>
        <div class="bhead">
          <input id="tName" class="txt title" value="${esc(t.name)}">
          <span class="dirtyhint" hidden>unsaved changes</span>
        </div>
        <p class="hint">Last change ${fmtDate(t.updated)}</p>
        <div class="btns">
          <button id="tSave">Save</button>
          <button id="tBatch" class="go">+ New batch from this template</button>
          <button id="tDup">Duplicate</button>
          <button id="tDel" class="stop">Delete</button>
        </div>
      </section>
      <div id="tEditor"></div>`;
    const ed = planEditor($("tEditor"), t.plan, t.amounts, { onChange: () => setDirty(true) });
    $("tName").oninput = () => setDirty(true);
    const save = async () => { await api("PUT", "/api/templates/" + id, { name: $("tName").value, plan: ed.plan() }); setDirty(false); };
    $("tSave").onclick = async () => { try { await save(); flash($("tSave")); } catch (e) { fail(e); } };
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

  // ───────────────────────────────────────── routing
  document.addEventListener("viewshown", e => {
    const { view, sub } = e.detail;
    const id = sub && sub[0] ? +sub[0] : null;
    if (view === "batches") (id ? batchDetail(id) : batchList()).catch(fail);
    if (view === "templates") (id ? templateDetail(id) : templateList()).catch(fail);
    if (view === "instruments") instrumentsView().catch(fail);
  });
})();
