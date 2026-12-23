"use strict";
// #templates (list), #templates/<id>, #instruments.
(() => {
  const kit = window.brewingKit;
  const { $, esc, unitsOf, g3, fmtDate, api, fail, importButton, setDirty, planOk, planEditor } = kit;

  const vt = $("view-templates");
  kit.templatesCache = [];

  async function loadTemplates() {
    kit.templatesCache = await api("GET", "/api/templates");
    return kit.templatesCache;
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
      setDirty(kit.dirty);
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
      water: `template/${id}`, beforeWater: async () => { if (kit.dirty) await save(); } });
    $("tName").oninput = () => setDirty(true);
    const save = async () => { t.updated = (await api("PUT", "/api/templates/" + id, { name: $("tName").value, plan: ed.plan() }, t.updated)).updated; setDirty(false); };
    $("tSave").onclick = async () => {
      if (!planOk(ed.plan(), "Save")) return;
      try { await save(); if (live()) flash($("tSave")); } catch (e) { fail(e); }
    };
    $("tBatch").onclick = async () => {
      try {
        if (kit.dirty) await save();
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

  Object.assign(kit, { loadTemplates, instrumentsView, templateList, templateDetail });
})();
