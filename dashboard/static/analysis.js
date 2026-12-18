"use strict";
// Analysis (sake/multi.py, analysis_api.py): several started batches side by side — their courses with the spread
// per day (mean ± SD or min–max), the key figures with their spread, and a reference course from the spread.
// Views: #analysis (pick batches), #analysis/<id>,<id>,… (the analysis of these batches).
(() => {
  const { $, esc, fx, api, fail, fmtDate } = window.brewingKit;
  const va = $("view-analysis");
  const HELP = "Several batches side by side: own ones and imported ones (Batches → Import, a batch exported from another "
    + "dashboard). Courses: each batch's valid measurements over the moromi day (Tomezoe = day 1) or the day since the start; "
    + "per whole day the spread over the batches (values between two measurements on a straight line, nothing beyond a batch's "
    + "first and last measurement). Key figures: plan, course, finished sake and tastings per batch, with mean ± SD and min–max. "
    + "Save as reference: per moromi day with values of at least two batches the mean Baumé and ABV with their SD.";
  // highlighted batches: three colours told apart safely on this background, each also with its number
  const CMP = ["#338ced", "#e76624", "#00a888"];
  const GREY = "rgba(139,151,166,.5)", MEAN = "#e6e9ee", BAND = "rgba(230,233,238,.11)", REF = "#c9b27a";
  const filter = { status: "", origin: "", tpl: "", q: "" };
  const st = { key: "baume", axis: "mday", spread: "sd", ref: "", hi: null };
  let list = null, chart = null;

  const day = ts => ts ? fmtDate(ts).slice(0, 10) : "–";
  const idsOf = s => (s || "").split(",").map(x => +x).filter(x => x > 0);

  async function view(ids) {
    list = list || await api("GET", "/api/analysis/batches");
    const picked = new Set(ids.filter(id => list.some(b => b.id === id)));
    const tpls = [...new Set(list.map(b => b.template).filter(Boolean))].sort();
    va.innerHTML = `<section class="card">
        <div class="card-head"><div class="htitle"><h2>Analysis</h2><span class="help" data-tip="${esc(HELP)}">?</span></div>
          <div class="headbtns"><button id="anGo" class="go">Analyse</button></div></div>
        ${list.length < 2 ? '<p class="hint">At least two started batches are needed (own ones, or imported under Batches → Import).</p>' : ""}
        <details class="bset" id="anPick"${picked.size < 2 ? " open" : ""}><summary id="anSum"></summary>
          <div class="ivfilter">
            ${[["", "All"], ["running", "Running"], ["finished", "Finished"]].map(([k, l]) =>
              `<button class="chip${filter.status === k ? " on" : ""}" data-st="${k}">${l}</button>`).join("")}
            ${[["", "Own & imported"], ["own", "Own"], ["import", "Imported"]].map(([k, l]) =>
              `<button class="chip${filter.origin === k ? " on" : ""}" data-or="${k}">${l}</button>`).join("")}
            <select id="anTpl"><option value="">every template</option>${tpls.map(t =>
              `<option${filter.tpl === t ? " selected" : ""}>${esc(t)}</option>`).join("")}</select>
            <input class="txt" id="anQ" placeholder="Search name …" value="${esc(filter.q)}">
          </div>
          <div id="anList"></div>
        </details>
      </section>
      <div id="anOut"></div>`;
    const sum = () => {
      const names = list.filter(b => picked.has(b.id)).map(b => esc(b.name));
      $("anSum").innerHTML = picked.size ? `${picked.size} batch${picked.size === 1 ? "" : "es"} picked: ${names.join(", ")}` : "Pick the batches";
      $("anGo").disabled = picked.size < 2;
      $("anGo").title = picked.size < 2 ? "Tick at least two batches" : "";
    };
    const rows = () => {
      const q = filter.q.trim().toLowerCase();
      const R = list.filter(b => (!filter.status || b.status === filter.status) && (!filter.tpl || b.template === filter.tpl)
        && (!filter.origin || (filter.origin === "import") === !!b.origin) && (!q || b.name.toLowerCase().includes(q)));
      $("anList").innerHTML = R.length ? `<div class="tablewrap"><table class="list sntable">
        <thead><tr><th class="pick"><input type="checkbox" id="anAll" title="All shown"></th><th>Batch</th><th class="wide">Template</th><th>Started</th>
          <th class="wide">Status</th><th>Moromi days</th><th class="wide">Measurements</th><th class="wide">Origin</th></tr></thead>
        <tbody>${R.map(b => `<tr data-id="${b.id}"><td class="pick"><input type="checkbox" data-pick="${b.id}"${picked.has(b.id) ? " checked" : ""}></td>
          <td class="nm"><b>${esc(b.name)}</b></td><td class="nm wide">${esc(b.template || "–")}</td><td>${day(b.started)}</td>
          <td class="wide">${esc(b.status)}</td><td>${b.moromi_days == null ? "–" : fx(b.moromi_days, 1)}</td><td class="wide">${b.measurements}</td>
          <td class="wide"${b.origin ? ` title="${esc(`from ${b.origin.app || "another dashboard"}, exported ${day(b.origin.exported)}, imported ${day(b.origin.imported)}`)}"` : ""}>
            ${b.origin ? "imported" : "own"}</td></tr>`).join("")}</tbody></table></div>`
        : '<p class="hint">No batch matches the filter.</p>';
      $("anList").querySelectorAll("input[data-pick]").forEach(cb => cb.onchange = () => {
        cb.checked ? picked.add(+cb.dataset.pick) : picked.delete(+cb.dataset.pick); sum();
      });
      $("anList").querySelectorAll("tr[data-id]").forEach(tr => tr.onclick = e => {
        if (e.target.closest("input")) return;
        const cb = tr.querySelector("input"); cb.checked = !cb.checked; cb.onchange();
      });
      if ($("anAll")) $("anAll").onchange = () => {
        R.forEach(b => $("anAll").checked ? picked.add(b.id) : picked.delete(b.id)); rows(); sum();
      };
    };
    rows(); sum();
    va.querySelectorAll("[data-st]").forEach(b => b.onclick = () => { filter.status = b.dataset.st; view(ids); });
    va.querySelectorAll("[data-or]").forEach(b => b.onclick = () => { filter.origin = b.dataset.or; view(ids); });
    $("anTpl").onchange = () => { filter.tpl = $("anTpl").value; rows(); };
    $("anQ").oninput = () => { filter.q = $("anQ").value; rows(); };
    $("anGo").onclick = () => {
      const keep = list.filter(b => picked.has(b.id)).sort((a, b) => a.started - b.started).map(b => b.id);   // oldest first
      const h = "#analysis/" + keep.join(",");
      if (location.hash === h) results(keep).catch(fail); else location.hash = h;
    };
    if (picked.size >= 2) await results([...picked]);
  }

  // ───────── the analysis of the picked batches
  let D = null, Dkey = "";
  async function results(ids) {
    const key = ids.join(",") + "|" + st.axis;
    if (Dkey !== key) { D = await api("GET", `/api/analysis?ids=${ids.join(",")}&axis=${st.axis}`); Dkey = key; }
    if (!st.hi || st.hi.some(id => !D.batches.some(b => b.id === id)) || st.hiFor !== ids.join(","))
      { st.hi = D.batches.length <= CMP.length ? D.batches.map(b => b.id) : []; st.hiFor = ids.join(","); }
    const B = D.batches, C = D.courses[st.key];
    const colour = id => { const i = st.hi.indexOf(id); return i < 0 ? null : CMP[i]; };
    const no = id => { const i = st.hi.indexOf(id); return i < 0 ? "" : `<span class="cmpno" style="--c:${CMP[i]}">${i + 1}</span>`; };
    const refOk = st.axis === "mday" && (st.key === "baume" || st.key === "abv");
    const n2 = C.band.filter(p => p.n >= D.min_n).length;
    $("anOut").innerHTML = `<section class="card">
        <div class="card-head"><div class="htitle"><h2>Courses</h2></div>
          <div class="headbtns"><button id="anRef" title="Per moromi day with values of at least ${D.min_n} batches: the mean Baumé and ABV with their SD">Save as reference …</button></div></div>
        <div class="ivfilter">${["baume", "abv", "smv", "bmd", "delta_be", "temp"].filter(k => D.courses[k]).map(k => [k, D.courses[k]]).map(([k, c]) =>
          `<button class="chip${st.key === k ? " on" : ""}" data-key="${k}">${esc(c.label)}</button>`).join("")}</div>
        <div class="ivfilter">
          ${[["mday", "Moromi day"], ["day", "Day since start"]].map(([k, l]) => `<button class="chip${st.axis === k ? " on" : ""}" data-axis="${k}">${l}</button>`).join("")}
          ${[["sd", "Mean ± SD"], ["range", "Min–max"]].map(([k, l]) => `<button class="chip${st.spread === k ? " on" : ""}" data-spread="${k}">${l}</button>`).join("")}
          ${refOk && D.references.length ? `<select id="anRefSel"><option value="">no reference</option>${D.references.map(r =>
            `<option value="${r.id}"${String(r.id) === st.ref ? " selected" : ""}>${esc(r.name)}</option>`).join("")}</select>` : ""}
        </div>
        <div class="ivfilter anhi"><span class="dim">Highlight (up to ${CMP.length}):</span>${B.map(b =>
          `<button class="chip${st.hi.includes(b.id) ? " on" : ""}" data-hi="${b.id}">${no(b.id)} ${esc(b.name)}</button>`).join("")}</div>
        ${C.band.length || Object.values(C.series).some(s => s.length) ? `<div class="chart-wrap"><canvas id="anChart"></canvas><div class="tip" id="anChartT" hidden></div></div>
        <div class="legend"><span class="lgi"><i style="--c:${MEAN}"></i>mean of the batches</span>
          <span class="lgi"><i style="--c:rgba(230,233,238,.35)"></i>${st.spread === "sd" ? "± SD" : "min–max"} (days with ${D.min_n}+ batches)</span>
          ${B.length > st.hi.length ? `<span class="lgi"><i style="--c:${GREY}"></i>other batches</span>` : ""}
          ${st.hi.map(id => `<span class="lgi">${no(id)} ${esc(B.find(b => b.id === id).name)}</span>`).join("")}
          ${refOk && st.ref ? `<span class="lgi dash"><i style="--c:${REF}"></i>reference</span>` : ""}</div>
        <p class="hint">${n2 ? `${n2} day${n2 === 1 ? "" : "s"} with values of ${D.min_n} or more batches.` : `No day with values of ${D.min_n} batches yet.`}
          Between two measurements a straight line; nothing beyond a batch's first and last measurement. Hover the chart for the values of a day.</p>`
        : '<p class="hint">None of these batches has values for this yet.</p>'}
      </section>
      <section class="card">
        <div class="card-head"><div class="htitle"><h2>Key figures</h2></div>
          <div class="headbtns"><a class="btnlink" href="/api/analysis/figures.csv?ids=${B.map(b => b.id).join(",")}" title="German Excel: ; and a decimal comma">⬇ CSV</a>
            <a class="btnlink" href="/api/analysis/figures.csv?ids=${B.map(b => b.id).join(",")}&point=1" title="Comma-separated, decimal point">⬇ CSV (point)</a></div></div>
        <div class="tablewrap">${figTable(no)}</div>
      </section>`;
    $("anOut").querySelectorAll("[data-key]").forEach(b => b.onclick = () => { st.key = b.dataset.key; results(ids).catch(fail); });
    $("anOut").querySelectorAll("[data-axis]").forEach(b => b.onclick = () => { st.axis = b.dataset.axis; results(ids).catch(fail); });
    $("anOut").querySelectorAll("[data-spread]").forEach(b => b.onclick = () => { st.spread = b.dataset.spread; results(ids).catch(fail); });
    $("anOut").querySelectorAll("[data-hi]").forEach(b => b.onclick = () => {
      const id = +b.dataset.hi, i = st.hi.indexOf(id);
      if (i >= 0) st.hi.splice(i, 1); else if (st.hi.length < CMP.length) st.hi.push(id);
      else { st.hi.shift(); st.hi.push(id); }
      results(ids).catch(fail);
    });
    if ($("anRefSel")) $("anRefSel").onchange = () => { st.ref = $("anRefSel").value; results(ids).catch(fail); };
    $("anRef").onclick = async () => {
      const name = prompt(`Name of the new reference course (Baumé and ABV of these ${B.length} batches, per moromi day):`,
        `Mean of ${B.length} batches`);
      if (!name) return;
      try {
        const r = await api("POST", "/api/analysis/reference", { ids: B.map(b => b.id), name });
        if (confirm(`Reference “${r.name}” saved with ${r.points} moromi days. Open it?`)) location.hash = "#references/" + r.id;
        else { Dkey = ""; await results(ids); }
      } catch (e) { fail(e); }
    };
    if ($("anChart")) await draw(C, colour, refOk);
  }

  // linear between two points, nothing outside the series
  const at = (pts, x) => {
    if (!pts.length || x < pts[0][0] - 1e-9 || x > pts[pts.length - 1][0] + 1e-9) return null;
    for (let i = 0; i < pts.length; i++) {
      if (Math.abs(pts[i][0] - x) < 1e-9) return pts[i][1];
      if (i + 1 < pts.length && pts[i][0] < x && x < pts[i + 1][0])
        return pts[i][1] + (pts[i + 1][1] - pts[i][1]) * (x - pts[i][0]) / (pts[i + 1][0] - pts[i][0]);
    }
    return null;
  };

  async function draw(C, colour, refOk) {
    const B = D.batches, unit = C.unit ? ` [${C.unit}]` : "";
    const dec = { baume: 1, abv: 1, smv: 1, bmd: 0, delta_be: 2, temp: 1 }[st.key];
    const full = C.band.filter(p => p.n >= D.min_n);
    const lo = p => st.spread === "sd" ? p.mean - p.sd : p.min, hi = p => st.spread === "sd" ? p.mean + p.sd : p.max;
    let ref = null;
    if (refOk && st.ref) {
      try { ref = await api("GET", `/api/references/${st.ref}`); } catch (e) { ref = null; }
    }
    const refPts = ref ? ref.points.filter(p => p[st.key] != null).map(p => [p.mday, p[st.key]]) : [];
    const ser = Object.fromEntries(B.map(b => [b.id, C.series[b.id] || []]));
    const xs = [...Object.values(ser).flat().map(p => p[0]), ...refPts.map(p => p[0])];
    const ys = [...Object.values(ser).flat().map(p => p[1]), ...full.flatMap(p => [lo(p), hi(p)]), ...refPts.map(p => p[1])];
    const xr = miniChart.range(xs, 0.03, 2), yr = miniChart.range(ys, 0.08, 0.5);
    const layers = [
      full.length && { type: "area", pts: full.map(p => [p.x, lo(p), hi(p)]), color: BAND },
      ...B.filter(b => !colour(b.id)).map(b => ({ type: "line", pts: ser[b.id], color: GREY, width: 1 })),
      full.length && { type: "line", pts: full.map(p => [p.x, p.mean]), color: MEAN, width: 2 },
      refPts.length && { type: "line", pts: refPts, color: REF, dash: [6, 4], width: 1.6 },
      ...B.filter(b => colour(b.id)).flatMap(b => [{ type: "line", pts: ser[b.id], color: colour(b.id), width: 2 },
        { type: "points", pts: ser[b.id], color: colour(b.id), r: 2.5 }]),
    ].filter(Boolean);
    const hover = C.band.map(p => ({ x: p.x, html: `<div class="t">${st.axis === "mday" ? "Moromi day" : "Day"} ${p.x}</div>`
      + `<div class="trow"><span>Batches with a value</span><b>${p.n}</b></div>`
      + (p.n >= D.min_n ? `<div class="trow"><span>Mean ± SD</span><b>${fx(p.mean, dec)} ± ${fx(p.sd, dec)}</b></div>`
        + `<div class="trow"><span>Min–max</span><b>${fx(p.min, dec)} – ${fx(p.max, dec)}</b></div>` : "")
      + B.filter(b => colour(b.id)).map(b => { const v = at(ser[b.id], p.x);
        return v == null ? "" : `<div class="trow"><span>${esc(b.name)}</span><b>${fx(v, dec)}</b></div>`; }).join("") }));
    const spec = {
      height: 320, x: { min: xr[0], max: xr[1], integer: true, label: st.axis === "mday" ? "Moromi day [d]" : "Day since start [d]" },
      panels: [{ y: { min: yr[0], max: yr[1], fmt: v => v.toFixed(dec === 0 ? 0 : 1), label: C.label + unit }, layers }],
      markers: st.axis === "mday" && xr[0] < 1 ? [{ x: 1, label: "Tomezoe" }] : [],
      hover,
    };
    chart = miniChart($("anChart"), $("anChartT"), spec);
  }

  function figTable(no) {
    const B = D.batches, cur = esc(D.currency);
    let group = "";
    const v = (x, d) => x == null ? "–" : fx(x, d);
    const body = D.figures.map(r => {
      const head = r.group !== group ? (group = r.group, `<tr class="grp"><td colspan="${B.length + 4}">${esc(r.group)}</td></tr>`) : "";
      const unit = r.key === "cost_l" ? `${cur}/L` : r.unit, s = r.stats, d = r.decimals;
      return head + `<tr><td>${esc(r.label)}${unit ? ` <span class="dim">[${esc(unit)}]</span>` : ""}</td>
        ${B.map(b => `<td>${v(r.values[b.id], d)}</td>`).join("")}
        <td>${s.n >= 2 ? `${fx(s.mean, d)} ± ${fx(s.sd, d)}` : s.n ? fx(s.mean, d) : "–"}</td>
        <td>${s.n >= 2 ? `${fx(s.min, d)} – ${fx(s.max, d)}` : "–"}</td><td class="dim">${s.n}</td></tr>`;
    }).join("");
    const ssi = `<tr><td>SSI type</td>${B.map(b => `<td>${esc(D.ssi[b.id] ? D.ssi[b.id][0].toUpperCase() + D.ssi[b.id].slice(1) : "–")}</td>`).join("")}<td></td><td></td><td></td></tr>`;
    return `<table class="list cmptable"><thead><tr><th></th>${B.map(b => `<th>${no(b.id)} <a href="#batches/${b.id}">${esc(b.name)}</a></th>`).join("")}
      <th>Mean ± SD</th><th>Min–max</th><th>n</th></tr></thead><tbody>${body}${ssi}</tbody></table>`;
  }

  window.addEventListener("resize", () => { if (chart && !va.hidden) chart.redraw(); });
  document.addEventListener("viewshown", e => {
    if (e.detail.view !== "analysis") return;
    list = null; Dkey = "";                                 // fresh data each time the view opens
    view(idsOf(e.detail.sub[0])).catch(fail);
  });
})();
