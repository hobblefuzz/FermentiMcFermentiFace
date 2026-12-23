"use strict";
// Batches: #batches (list), #batches/<id>[/rice|stages|moromi|product|costs|trace], and the routing of the views in
// brewing_*.js. The files are loaded in the order of index.html; each takes what it needs from those before it
// (window.brewingKit, brewing_base.js). A started batch shows its course, forecast, additions against the plan,
// measurements and rice lots.
// All amounts are computed on the server (/api/sake/calc) by the same tested
// Python code that later evaluates the batch — there is no second formula set
// in the browser.
(() => {
  const kit = window.brewingKit;
  const { $, esc, unitsOf, fmtDate, localInput, api, fail, importButton, STATUS, setDirty, PRO, endName, planOk,
    scheduleCard, referenceList, referenceDetail, planEditor, lotsCard, kojiCard, traceCard, stockCard, costsCard,
    analysisView, loadTemplates, instrumentsView, templateList, templateDetail, calcView } = kit;

  // ───────────────────────────────────────── batches
  const vb = $("view-batches");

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
      kit.templatesCache = [];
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
  const BTABS = [["rice", "Rice & Koji"], ["stages", "Stages"], ["moromi", "Moromi"], ["product", "Product analysis"], ["costs", "Costs"],
                 ...(PRO ? [["trace", "Trace"]] : [])];
  const batchTabs = {};                               // batch id → last tab shown
  async function batchDetail(id, want, log) {            // log: with the form for a new measurement open
    const live = pageLive();
    let b;
    try { b = await api("GET", "/api/batches/" + id); }
    catch (e) { if (live()) vb.innerHTML = `<section class="card"><p>${esc(e.message)}</p><a href="#batches">← Batches</a></section>`; return; }
    const [tpls, devices, others, cat] = await Promise.all([
      kit.templatesCache.length ? kit.templatesCache : loadTemplates(),
      fetch("/api/track/devices").then(r => r.json()).catch(() => []),
      api("GET", "/api/batches").catch(() => []),
      api("GET", "/api/analysis/variables").catch(() => ({ variables: [] }))]);
    if (!live()) return;
    kit.U = unitsOf(b.amounts && b.amounts.rice_g);         // g/ml or kg/L for this batch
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
      kit.lastHash = location.hash;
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
      onChange: () => setDirty(true), water: `batch/${id}`, beforeWater: async () => { if (kit.dirty) await save(); } });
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
        if (kit.dirty && planned) await save();
        const t = await api("POST", `/api/batches/${id}/template`, { name });
        if (confirm(`Template "${t.name}" saved. Open it?`)) location.hash = "templates/" + t.id;
      } catch (e) { fail(e); }
    };
    if ($("bRef")) $("bRef").onclick = async () => {
      const name = prompt("Name of the new reference course (from this batch's measurements):", b.name);
      if (!name) return;
      try {
        const r = await api("POST", "/api/references", { name, batch_id: id });
        kit.refsCache = null;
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
