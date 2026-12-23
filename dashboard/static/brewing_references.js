"use strict";
// Reference courses (sake/reference.py): layers of the charts, #references (list), #references/<id>.
(() => {
  const kit = window.brewingKit;
  const { $, esc, fx, fmtDate, api, fail, setDirty, COL, signed } = kit;

  // ───────────────────────────────────────── reference courses (sake/reference.py)
  kit.refsCache = null;                               // list for the selects; null = reload
  async function loadRefs() { kit.refsCache = await api("GET", "/api/references"); return kit.refsCache; }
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
  const vr = $("view-references");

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
      try { const r = await api("POST", "/api/references", { name }); kit.refsCache = null; location.hash = "references/" + r.id; }
      catch (e) { fail(e); }
    };
    if ($("nrFrom")) $("nrFrom").onclick = async () => {
      const bt = started.find(x => x.id === +$("nrBatch").value);
      const name = prompt("Name of the new reference course:", bt ? bt.name : "");
      if (!name) return;
      try { const r = await api("POST", "/api/references", { name, batch_id: bt.id }); kit.refsCache = null; location.hash = "references/" + r.id; }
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
    kit.redrawCharts = () => { if (chart && document.body.contains(chart.canvas)) chart.redraw(); };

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
        kit.refsCache = null; setDirty(false);
        if (!live()) return;
        $("rBsd").value = R.baume_sd; $("rAsd").value = R.abv_sd;
        table(); draw(); flash($("rSave"));
      } catch (e) { fail(e); }
    };
    $("rDup").onclick = async () => {
      const name = prompt("Name of the copy:", R.name + " (copy)");
      if (!name) return;
      try { const n = await api("POST", "/api/references", { ...body(), name }); kit.refsCache = null; setDirty(false); location.hash = "references/" + n.id; }
      catch (e) { fail(e); }
    };
    $("rDel").onclick = async () => {
      const n = R.used_by.templates.length + R.used_by.batches.length;
      if (!confirm(`Delete reference "${R.name}"?${n ? ` ${n} template(s) / batch(es) using it will have no reference.` : ""}`)) return;
      try { await api("DELETE", "/api/references/" + id); kit.refsCache = null; setDirty(false); location.hash = "references"; }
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

  Object.assign(kit, { loadRefs, refOptions, refCls, refTip, aheadText, alpha, refLayers, referenceList,
    referenceDetail });
})();
