"use strict";
// Batches and recipe templates.
// Views: #batches (list), #batches/<id>, #templates (list), #templates/<id>.
// All amounts are computed on the server (/api/sake/calc) by the same tested
// Python code that later evaluates the batch — there is no second formula set
// in the browser.
(() => {
  const $ = id => document.getElementById(id);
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
    const tpl = templatesCache.find(t => t.id === b.template_id) || (await loadTemplates()).find(t => t.id === b.template_id);
    const planned = b.status === "planned", running = b.status === "running";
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
        ${planned ? "" : '<p class="hint">The plan is frozen since the start.</p>'}
        <div class="btns">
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
      </section>
      <div id="bEditor"></div>`;
    const ed = planEditor($("bEditor"), b.plan, b.amounts, { readonly: !planned, onChange: () => setDirty(true) });
    $("bName").oninput = () => setDirty(true);
    const save = async () => {
      const body = { name: $("bName").value };
      if (planned) body.plan = ed.plan();
      await api("PUT", "/api/batches/" + id, body);
      setDirty(false);
    };
    $("bSave").onclick = async () => { try { await save(); flash($("bSave")); } catch (e) { fail(e); } };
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
      const warn = planned ? "" : " All its data will be lost.";
      if (!confirm(`Permanently delete batch "${b.name}"?${warn}`)) return;
      try { await api("DELETE", "/api/batches/" + id); setDirty(false); location.hash = "batches"; }
      catch (e) { fail(e); }
    };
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
  });
})();
