"use strict";
// Analysis (sake/multi.py, analysis_api.py): several started batches side by side — their courses with the spread
// per day (mean ± SD or min–max), the key figures with their spread, a reference course from the spread, and the
// correlation of two quantities over the batches (sake/correlation.py): scatter, coefficient, matrix.
// Views: #analysis (pick batches), #analysis/<id>,<id>,… (the analysis of these batches).
(() => {
  const { $, esc, fx, api, fail, fmtDate } = window.brewingKit;
  const va = $("view-analysis");
  const HELP = "Several batches side by side: own ones and imported ones (Batches → Import, a batch exported from another "
    + "dashboard). Courses: each batch's valid measurements over the moromi day (Tomezoe = day 1) or the day since the start; "
    + "per whole day the spread over the batches (values between two measurements on a straight line, nothing beyond a batch's "
    + "first and last measurement). Key figures: plan, course, finished sake and tastings per batch, with mean ± SD and min–max. "
    + "Save as reference: per moromi day with values of at least two batches the mean Baumé and ABV with their SD.";
  // the theme's colours (style.css), read anew at each render: highlighted batches in three colours told apart
  // safely on the surface, each also with its number; grey batches, mean, band, reference; the diverging matrix
  const cssv = v => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
  const hexRgb = h => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16));
  let CMP, GREY, MEAN, BAND, BANDL, REF, NEUTRAL, NEG, POS, MID;
  const pal = () => {
    CMP = ["--cmp1", "--cmp2", "--cmp3"].map(cssv);
    const fg = cssv("--fg-rgb");
    GREY = `rgba(${cssv("--dim-rgb")},.5)`; MEAN = cssv("--fg"); BAND = `rgba(${fg},.11)`; BANDL = `rgba(${fg},.35)`;
    REF = cssv("--ref"); NEUTRAL = cssv("--dim");
    NEG = hexRgb(cssv("--div-neg")); POS = hexRgb(cssv("--div-pos")); MID = hexRgb(cssv("--div-mid"));
  };
  pal();
  const filter = { status: "", origin: "", tpl: "", q: "", exp: false };
  const st = { key: "baume", axis: "mday", spread: "sd", ref: "", hi: null };
  let list = null, chart = null;

  const day = ts => ts ? fmtDate(ts).slice(0, 10) : "–";
  const idsOf = s => (s || "").split(",").map(x => +x).filter(x => x > 0);

  async function view(ids) {
    const live = pageLive();
    list = list || await api("GET", "/api/analysis/batches");
    if (!live()) return;
    const picked = new Set(ids.filter(id => list.some(b => b.id === id)));
    const tpls = [...new Set(list.map(b => b.template).filter(Boolean))].sort();
    va.innerHTML = `<section class="card">
        <div class="card-head"><div class="htitle"><h2>Analysis</h2><span class="help" data-tip="${esc(HELP)}">?</span></div>
          <div class="headbtns"><button id="anGo" class="go">Analyse</button></div></div>
        ${list.length < 2 ? '<p class="hint">At least two started batches are needed.</p>' : ""}
        <details class="bset" id="anPick"${picked.size < 2 ? " open" : ""}><summary id="anSum"></summary>
          <div class="ivfilter">
            ${[["", "All"], ["running", "Running"], ["finished", "Finished"]].map(([k, l]) =>
              `<button class="chip${filter.status === k ? " on" : ""}" data-st="${k}">${l}</button>`).join("")}
            ${[["", "Own & imported"], ["own", "Own"], ["import", "Imported"]].map(([k, l]) =>
              `<button class="chip${filter.origin === k ? " on" : ""}" data-or="${k}">${l}</button>`).join("")}
            <button class="chip${filter.exp ? " on" : ""}" id="anExp" title="Batches marked as an experiment (Batch settings)">⚗ Experiments</button>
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
        && (!filter.origin || (filter.origin === "import") === !!b.origin) && (!q || b.name.toLowerCase().includes(q))
        && (!filter.exp || !!b.experiment));
      $("anList").innerHTML = R.length ? `<div class="tablewrap"><table class="list sntable">
        <thead><tr><th class="pick"><input type="checkbox" id="anAll" title="All shown"></th><th>Batch</th><th class="wide">Template</th><th>Started</th>
          <th class="wide">Status</th><th>Moromi days</th><th class="wide">Measurements</th><th class="wide">Origin</th></tr></thead>
        <tbody>${R.map(b => `<tr data-id="${b.id}"><td class="pick"><input type="checkbox" data-pick="${b.id}"${picked.has(b.id) ? " checked" : ""}></td>
          <td class="nm"><b>${esc(b.name)}</b>${b.experiment ? ` <span class="chip xchip" title="${esc("Experiment — varied: " + (b.experiment.what || "–"))}">⚗ ${esc(b.experiment.what || "experiment")}</span>`
            + ((b.experiment.vs || []).length ? ` <button class="chip" data-xpick="${b.id}" title="Pick this batch with the ${b.experiment.vs.length} it is compared with">+ compared</button>` : "") : ""}</td>
          <td class="nm wide">${esc(b.template || "–")}</td><td>${day(b.started)}</td>
          <td class="wide">${esc(b.status)}</td><td>${b.moromi_days == null ? "–" : fx(b.moromi_days, 1)}</td><td class="wide">${b.measurements}</td>
          <td class="wide"${b.origin ? ` title="${esc(`from ${b.origin.app || "another dashboard"}, exported ${day(b.origin.exported)}, imported ${day(b.origin.imported)}`)}"` : ""}>
            ${b.origin ? "imported" : "own"}</td></tr>`).join("")}</tbody></table></div>`
        : '<p class="hint">No batch matches the filter.</p>';
      $("anList").querySelectorAll("input[data-pick]").forEach(cb => cb.onchange = () => {
        cb.checked ? picked.add(+cb.dataset.pick) : picked.delete(+cb.dataset.pick); sum();
      });
      $("anList").querySelectorAll("[data-xpick]").forEach(bt => bt.onclick = () => {
        const b = list.find(x => x.id === +bt.dataset.xpick);
        [b.id, ...b.experiment.vs].filter(id => list.some(x => x.id === id)).forEach(id => picked.add(id));
        rows(); sum();
      });
      $("anList").querySelectorAll("tr[data-id]").forEach(tr => tr.onclick = e => {
        if (e.target.closest("input, button")) return;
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
    $("anExp").onclick = () => { filter.exp = !filter.exp; view(ids); };
    $("anQ").oninput = () => { filter.q = $("anQ").value; rows(); };
    $("anGo").onclick = () => {
      const keep = list.filter(b => picked.has(b.id)).sort((a, b) => a.started - b.started).map(b => b.id);   // oldest first
      const h = "#analysis/" + keep.join(",");
      if (location.hash === h) results(keep).catch(fail); else location.hash = h;
    };
    if (picked.size >= 2) await results([...picked]);
  }

  // batches measured in different ways (sake/multi.py ways): their values may not be comparable
  function waysHint(B, key) {
    const series = key === "abv" ? "abv" : ["baume", "smv", "bmd", "delta_be"].includes(key) ? "density" : null;
    if (!series) return "";
    const by = {};
    B.forEach(b => ((b.ways || {})[series] || []).forEach(l => (by[l] = by[l] || []).push(b.name)));
    const ls = Object.keys(by);
    return ls.length < 2 ? "" : `<p class="hint warnc">⚠ ${series === "abv" ? "ABV" : "Density"} measured in different ways:
      ${ls.map(l => `${esc(l)} (${by[l].map(esc).join(", ")})`).join("; ")}. Their values may not be comparable.</p>`;
  }

  // ───────── the analysis of the picked batches
  let D = null, Dkey = "";
  async function results(ids) {
    const key = ids.join(",") + "|" + st.axis;
    const live = pageLive();
    if (Dkey !== key) {
      const d = await api("GET", `/api/analysis?ids=${ids.join(",")}&axis=${st.axis}`);
      if (!live()) return;
      D = d; Dkey = key;
    }
    if (!st.hi || st.hi.some(id => !D.batches.some(b => b.id === id)) || st.hiFor !== ids.join(","))
      { st.hi = D.batches.length <= CMP.length ? D.batches.map(b => b.id) : []; st.hiFor = ids.join(","); }
    const B = D.batches, C = D.courses[st.key];
    const colour = id => { const i = st.hi.indexOf(id); return i < 0 ? null : CMP[i]; };
    const no = id => { const i = st.hi.indexOf(id); return i < 0 ? "" : `<span class="cmpno" style="--c:${CMP[i]}">${i + 1}</span>`; };
    const refOk = st.axis === "mday" && (st.key === "baume" || st.key === "abv");
    const n2 = C.band.filter(p => p.n >= D.min_n).length;
    $("anOut").innerHTML = `<section class="card">
        <div class="card-head"><div class="htitle"><h2>Courses</h2></div>
          <div class="headbtns"><button id="anRef" class="need-write" title="Per moromi day with values of at least ${D.min_n} batches: the mean Baumé and ABV with their SD">Save as reference …</button></div></div>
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
          <span class="lgi"><i style="--c:${BANDL}"></i>${st.spread === "sd" ? "± SD" : "min–max"} (days with ${D.min_n}+ batches)</span>
          ${B.length > st.hi.length ? `<span class="lgi"><i style="--c:${GREY}"></i>other batches</span>` : ""}
          ${st.hi.map(id => `<span class="lgi">${no(id)} ${esc(B.find(b => b.id === id).name)}</span>`).join("")}
          ${refOk && st.ref ? `<span class="lgi dash"><i style="--c:${REF}"></i>reference</span>` : ""}</div>
        <p class="hint">${n2 ? `${n2} day${n2 === 1 ? "" : "s"} with values of ${D.min_n} or more batches.` : `No day with values of ${D.min_n} batches yet.`}</p>
        ${waysHint(B, st.key)}`
        : '<p class="hint">None of these batches has values for this yet.</p>'}
      </section>
      <section class="card">
        <div class="card-head"><div class="htitle"><h2>Key figures</h2></div>
          <div class="headbtns"><a class="btnlink" href="/api/analysis/figures.csv?ids=${B.map(b => b.id).join(",")}" title="German Excel: ; and a decimal comma">${ico("save")} CSV</a>
            <a class="btnlink" href="/api/analysis/figures.csv?ids=${B.map(b => b.id).join(",")}&point=1" title="Comma-separated, decimal point">${ico("save")} CSV (point)</a></div></div>
        <div class="tablewrap">${figTable(no)}</div>
      </section>
      <section class="card" id="anCorrBox"></section>`;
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
    if (!live()) return;
    await corr(ids, colour, no);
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
      const live = pageLive();
      try { ref = await api("GET", `/api/references/${st.ref}`); } catch (e) { ref = null; }
      if (!live()) return;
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
      const unit = r.key.startsWith("cost_") ? `${cur}/L` : r.unit, s = r.stats, d = r.decimals;
      return head + `<tr><td>${esc(r.label)}${unit ? ` <span class="dim">[${esc(unit)}]</span>` : ""}</td>
        ${B.map(b => `<td>${v(r.values[b.id], d)}</td>`).join("")}
        <td>${s.n >= 2 ? `${fx(s.mean, d)} ± ${fx(s.sd, d)}` : s.n ? fx(s.mean, d) : "–"}</td>
        <td>${s.n >= 2 ? `${fx(s.min, d)} – ${fx(s.max, d)}` : "–"}</td><td class="dim">${s.n}</td></tr>`;
    }).join("");
    const ssi = `<tr><td>SSI type</td>${B.map(b => `<td>${esc(D.ssi[b.id] ? D.ssi[b.id][0].toUpperCase() + D.ssi[b.id].slice(1) : "–")}</td>`).join("")}<td></td><td></td><td></td></tr>`;
    return `<table class="list cmptable"><thead><tr><th></th>${B.map(b => `<th>${no(b.id)} <a href="#batches/${b.id}">${esc(b.name)}</a></th>`).join("")}
      <th>Mean ± SD</th><th>Min–max</th><th>n</th></tr></thead><tbody>${body}${ssi}</tbody></table>`;
  }

  // ───────── correlation of two quantities over the picked batches (one value per batch)
  const divRgb = r => (r < 0 ? NEG : POS).map((v, i) => Math.round(MID[i] + (v - MID[i]) * Math.min(1, Math.abs(r))));
  const darkText = c => (0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]) / 255 > 0.45;
  const CORR_HELP = "Two quantities over the picked batches, one value per batch: is the one higher where the other is "
    + "higher (positive) or lower (negative)? Spearman ρ looks only at the order of the values and is robust with few batches "
    + "and outliers; Pearson r at a straight line. The 95 % interval shows how sure that is; p how likely such a coefficient "
    + "would be by chance (the values of the one shuffled against the other). The more pairs you look at, the more show up by "
    + "chance: q is p corrected for every pair looked at in this session (Benjamini-Hochberg). Control: the relation with a "
    + "third quantity taken out of both (partial correlation). Exploratory: a relation over batches says nothing about cause.";
  const cs = { x: null, y: null, z: "", method: "spearman", mat: "", pick: null, mode: "batches", col: "", ry: null, rscope: "core", rall: false };
  const RANK_HELP = "One quantity against every other one over the picked batches, the clearest first. p from the t-distribution "
    + "(as in the matrix); q is p corrected for all the quantities tested here (Benjamini-Hochberg): the more are tested, the clearer "
    + "a relation has to be to hold up — with all quantities more than with the core ones. Left out: fewer than five batches with both "
    + "values, or the same value in all. Linked by construction: computed from the same values (the parts of the costs, the ions of "
    + "the same water blend, the Baumé course, the shares of the stages …) or a straight line of each other: such a relation is no "
    + "finding, so these are listed apart and not counted for q. Click a row for its scatter. Exploratory: what goes along over "
    + "batches can come from anything that changed with it — it says nothing about cause.";
  const ds = { x: "temp_mean", y: "delta_be", xmode: "value", ymode: "value", lag: 0, off: new Set() };
  let DY = {};
  const DAY_HELP = "Two day values within the batches: the measurements on their moromi day (several on one day: their mean; "
    + "nothing made up between measurements; the moromi temperature: its mean or highest value since the measurement before). "
    + "Level quantities like Baumé or ABV mostly just move with the time, so by default "
    + "their change per day counts (since the day with a value before, at most 2 days back). Lag: x on a day against y that many "
    + "days later. Several batches: each around its own mean, so only what goes along within a batch counts, not differences "
    + "between the batches. Days follow each other and are not independent: the interval and p use the effective number of "
    + "points from the autocorrelation of both (Bretherton et al. 1999), and one degree of freedom less for each further batch. "
    + "Exploratory: a relation over the days says nothing about cause.";
  const modeBar = () => `<div class="ivfilter corrmode">${[["batches", "Over batches"], ["rank", "What goes with …"], ["days", "Days within batches"]].map(([k, l]) =>
    `<button class="chip${cs.mode === k ? " on" : ""}" data-cmode="${k}">${l}</button>`).join("")}</div>`;
  const wireMode = (box, again) => box.querySelectorAll("[data-cmode]").forEach(b => b.onclick = () => { cs.mode = b.dataset.cmode; again(); });
  let V = null, Vkey = "", P = {}, MX = {}, RK = {};
  const isNum = k => /^[a-z_]+:[a-z_]+:-?\d+(\.\d+)?$/.test(k || "");     // a family with a number (sake/catalogue.py)
  const sign = (r, d = 2) => (r > 0 ? "+" : r < 0 ? "−" : "±") + fx(Math.abs(r), d);
  const pfmt = p => p == null ? "–" : p < 0.001 ? "< 0.001" : fx(p, p < 0.01 ? 3 : 2);
  const seenKey = ids => "anSeen:" + ids;
  const seenGet = ids => { try { return JSON.parse(sessionStorage.getItem(seenKey(ids)) || "{}"); } catch (e) { return {}; } };
  const bhQ = (ps, i) => {                                  // Benjamini-Hochberg q of ps[i]
    const order = ps.map((p, k) => [p, k]).sort((a, b) => a[0] - b[0]), m = ps.length;
    let prev = 1; const q = new Array(m);
    for (let k = m - 1; k >= 0; k--) { prev = Math.min(prev, order[k][0] * m / (k + 1)); q[order[k][1]] = Math.min(1, prev); }
    return q[i];
  };

  async function corr(ids, colour, no) {
    const box = $("anCorrBox");
    if (!box) return;
    const key = ids.join(",");
    // families with a number in use (e.g. at_day:baume:10): computed when asked for
    const extra = [...new Set([cs.x, cs.y, cs.z, cs.ry, ...(cs.pick || [])].filter(isNum))].sort().join(",");
    if (Vkey !== key + "|" + extra) {
      if (!Vkey.startsWith(key + "|")) { P = {}; MX = {}; DY = {}; RK = {}; }
      const nv = await api("GET", `/api/analysis/variables?ids=${key}${extra ? "&keys=" + encodeURIComponent(extra) : ""}`);
      if (!box.isConnected) return;                  // another page or selection by now
      V = nv;
      Vkey = key + "|" + extra;
    }
    if (cs.mode === "days") return dayCorr(ids, colour, no);
    const vars = V.variables, byKey = Object.fromEntries(vars.filter(v => !v.param).map(v => [v.key, v]));
    const qOf = k => byKey[k] || (p => p ? { ...p.item, key: k, label: p.label, unit: p.item.unit, param: undefined } : null)(QPick.param(vars, k));
    const vals = k => Object.values(V.values[k] || {}).filter(v => v != null);
    const nOf = k => vals(k).length;
    const varies = k => { const a = vals(k); return a.length >= 2 && Math.max(...a) - Math.min(...a) > 1e-9; };
    const ok = k => nOf(k) >= V.min_n && varies(k);
    const unitOf = v => v.key.startsWith("cost_") ? `${D.currency}/L` : v.unit;
    const numIn = k => {                                   // the number of a family in a chip
      const f = QPick.param(vars, k), p = f && f.item.param;
      return p ? `<input type="number" class="qpnum" data-renum="${esc(k)}" value="${f.x}" min="${p.min}" max="${p.max}" step="${p.step}" title="${esc(p.label)}">` : "";
    };
    const lab = k => { const v = qOf(k); return v ? v.label + (unitOf(v) ? ` [${unitOf(v)}]` : "") : k; };
    if (!qOf(cs.x) || !qOf(cs.y) || cs.x === cs.y) {
      const pref = [["temp_max", "acidity"], ["temp_mean", "drop_max"], ["koji_pct", "amino"], ["temp_max", "moromi_days"]];
      const good = vars.filter(v => ok(v.key)).map(v => v.key);
      const p = pref.find(([a, b]) => good.includes(a) && good.includes(b)) || (good.length >= 2 ? good.slice(0, 2) : [vars[0].key, vars[1].key]);
      [cs.x, cs.y] = p;
    }
    if (cs.z && (!qOf(cs.z) || cs.z === cs.x || cs.z === cs.y)) cs.z = "";
    const items = vars.map(v => v.param ? v : { ...v, n: nOf(v.key), ok: ok(v.key) });     // for the pickers (qpick.js)
    const groups0 = [...new Set([...(V.groups || []), ...vars.map(v => v.group)])].filter(g => vars.some(v => v.group === g));
    if (cs.mode === "rank") return rankView({ ids, key, extra, vars, items, groups: groups0, qOf, lab, unitOf, ok, nOf, colour, no });
    if (cs.col && !(V.categories || []).some(c => c.key === cs.col)) cs.col = "";
    const groups = [...new Set([...(V.groups || []), ...vars.map(v => v.group)])].filter(g => vars.some(v => v.group === g));
    if (!cs.pick) {                                        // across the groups: what was done, how it went, what came out
      const pre = ["koji_pct", "water_ratio", "temp_max", "temp_mean", "drop_max", "moromi_days", "acidity", "amino", "smv",
        "t_acid", "t_umami", "t_body", "rating"].filter(ok);
      cs.pick = pre.length >= 3 ? pre : [cs.x, cs.y];
    }
    if (!cs.mat) cs.mat = cs.pick.length >= 3 ? "_pick" : groups.find(g => vars.filter(v => v.group === g && ok(v.key)).length >= 3) || groups[0];
    const pk = `${cs.x}|${cs.y}|${cs.z}|${cs.method}`;
    const enc = encodeURIComponent;
    if (!P[pk]) P[pk] = await api("GET", `/api/analysis/correlation?ids=${key}&x=${enc(cs.x)}&y=${enc(cs.y)}&method=${cs.method}${cs.z ? `&control=${enc(cs.z)}` : ""}`);
    if (!box.isConnected) return;
    const R = P[pk];
    const CC = catColours(R.points.map(p => p.id));
    // every pair looked at in this session (these batches): q by Benjamini-Hochberg over them
    const seen = seenGet(key), sk = `${[cs.x, cs.y].sort().join("~")}|${cs.z}|${cs.method}`;
    if (R.p != null) { seen[sk] = R.p; sessionStorage.setItem(seenKey(key), JSON.stringify(seen)); }
    const sks = Object.keys(seen), q = R.p != null ? bhQ(sks.map(k => seen[k]), sks.indexOf(sk)) : null;
    const sym = cs.method === "spearman" ? "ρ" : "r", mname = cs.method === "spearman" ? "Spearman" : "Pearson";
    const missing = R.points.filter(p => !R.ids.includes(p.id)).map(p => p.name);
    let stats;
    if (R.flat) stats = `<p class="hint">${esc(lab(R.flat === "x" ? cs.x : R.flat === "y" ? cs.y : cs.z))} has the same value in every batch with values: nothing to relate.</p>`;
    else if (R.too_few) stats = `<p class="hint">${R.n} batch${R.n === 1 ? "" : "es"} with both values. A coefficient from ${V.min_n} on — below that one batch decides it.</p>`;
    else stats = `<div class="corrhero"><span class="dim">${cs.z ? "partial " : ""}${mname} ${sym}</span><b>${R.r == null ? "–" : sign(R.r)}</b>
        <span>${R.words ? esc(R.words) + (R.words === "no" ? " relation" : " relation") : ""}</span></div>
      <div class="corrrows">
        <div class="trow"><span>95 % interval</span><b>${R.ci ? `${sign(R.ci[0])} … ${sign(R.ci[1])}` : "–"}</b></div>
        <div class="trow"><span>p <small class="dim">(${R.n <= 8 ? "every order" : "10 000 random orders"})</small></span><b>${pfmt(R.p)}</b></div>
        <div class="trow"><span>q <small class="dim">(over ${sks.length} pair${sks.length === 1 ? "" : "s"} looked at <a href="#" id="anSeenReset" title="Start counting anew">reset</a>)</small></span><b>${pfmt(q)}</b></div>
        <div class="trow"><span>Batches with both values</span><b>${R.n} of ${R.points.length}</b></div>
      </div>
      ${R.few || cs.z ? `<p class="hint">${R.few ? `With ${V.min_n}–${V.few_n - 1} batches the interval is wide: one batch more or less can change a lot. ` : ""}${cs.z ? `With ${esc(lab(cs.z))} taken out of both.` : ""}</p>` : ""}`;
    // the matrix: a group or picked quantities
    const mKeys = cs.mat === "_pick" ? cs.pick.filter(k => qOf(k)) : vars.filter(v => v.group === cs.mat && ok(v.key)).map(v => v.key).slice(0, V.max_vars);
    const left = cs.mat === "_pick" ? [] : vars.filter(v => v.group === cs.mat && !ok(v.key)).map(v => v.label);
    box.innerHTML = `<div class="card-head"><div class="htitle"><h2>Correlation</h2><span class="help" data-tip="${esc(CORR_HELP)}">?</span></div>
        <div class="headbtns"><a class="btnlink" href="/api/analysis/variables.csv?ids=${key}" title="The core quantities, a row per batch — German Excel: ; and a decimal comma">${ico("save")} CSV</a>
          <a class="btnlink" href="/api/analysis/variables.csv?ids=${key}&point=1" title="The core quantities, a row per batch — comma-separated, decimal point">${ico("save")} CSV (point)</a>
          <a class="btnlink" href="/api/analysis/variables.csv?ids=${key}&long=1" title="Every quantity with a value, a row per batch and quantity (long format, for R, Python or a pivot table) — German Excel">${ico("save")} All (long)</a></div></div>
      ${modeBar()}
      <div class="corrsel">
        <label>X <span id="anX"></span></label>
        <label>Y <span id="anY"></span></label>
        <label>Control <span id="anZ"></span></label>
        <span class="ivfilter">${[["spearman", "Spearman ρ"], ["pearson", "Pearson r"]].map(([k, l]) =>
          `<button class="chip${cs.method === k ? " on" : ""}" data-method="${k}">${l}</button>`).join("")}
          <button class="chip" id="anSwap" title="Swap X and Y">⇄</button></span>
        ${(V.categories || []).length ? `<label>Colour <select id="anCol"><option value="">highlighted batches</option>${V.categories.map(c =>
          `<option value="${esc(c.key)}"${cs.col === c.key ? " selected" : ""}>${esc(c.label)}</option>`).join("")}</select></label>` : ""}
      </div>
      <div class="corrgrid">
        <div class="chart-wrap" id="anScW">${scatter(R, colour, lab, CC)}<div class="tip" id="anScT" hidden></div></div>
        <div class="corrstats">${stats}</div>
      </div>
      <div class="legend">${CC ? CC.legend.map(([c, l, n]) => `<span class="lgi dot"><i style="--c:${c}"></i>${esc(l)} <small class="dim">${n}</small></span>`).join("")
          : R.points.some(p => !colour(p.id)) ? `<span class="lgi dot"><i style="--c:${NEUTRAL}"></i>batch</span>` : ""}
        ${R.points.some(p => p.imported) ? `<span class="lgi"><i class="ring" style="--c:${NEUTRAL}"></i>imported</span>` : ""}
        ${R.points.some(p => p.experiment) ? `<span class="lgi"><i class="ring xr" style="--c:${MEAN}"></i>⚗ experiment</span>` : ""}
        ${D.batches.filter(b => colour(b.id)).map(b => `<span class="lgi">${no(b.id)} ${esc(b.name)}</span>`).join("")}
        ${cs.method === "pearson" && R.r != null && !cs.z ? `<span class="lgi dash"><i style="--c:${MEAN}"></i>straight line (least squares)</span>` : ""}</div>
      ${missing.length ? `<p class="hint">Without both values: ${missing.map(esc).join(", ")}.</p>` : ""}
      <h3 class="corrh">Matrix</h3>
      <div class="ivfilter">${groups.map(g => `<button class="chip${cs.mat === g ? " on" : ""}" data-mat="${esc(g)}">${esc(g)}</button>`).join("")}
        <button class="chip${cs.mat === "_pick" ? " on" : ""}" data-mat="_pick">Own pick …</button></div>
      ${cs.mat === "_pick" ? `<div class="corrpicked">${cs.pick.filter(k => qOf(k)).map(k => `<span class="chip on" title="${esc(qOf(k).help || "")}">${esc(lab(k))}${numIn(k)}<button type="button" data-unpick="${esc(k)}" title="Take it out">✕</button></span>`).join("")}
        ${cs.pick.length < V.max_vars ? '<span id="anPickAdd"></span>' : ""}<span class="dim">${cs.pick.length} of at most ${V.max_vars}</span></div>` : ""}
      <div id="anMx"></div>
      ${left.length ? `<p class="hint">Left out (fewer than ${V.min_n} batches with values, or the same in all): ${left.map(esc).join(", ")}.</p>` : ""}`;
    const again = () => corr(ids, colour, no).catch(fail);
    wireMode(box, again);
    const qp = { items, groups, store: "an", unitOf, count: k => V.values[k] ? nOf(k) : null };
    QPick.create($("anX"), { ...qp, value: cs.x, onChange: k => { cs.x = k; if (cs.x === cs.y) cs.y = vars.find(v => v.key !== cs.x && ok(v.key))?.key || cs.y; again(); } });
    QPick.create($("anY"), { ...qp, value: cs.y, onChange: k => { cs.y = k; if (cs.x === cs.y) cs.x = vars.find(v => v.key !== cs.y && ok(v.key))?.key || cs.x; again(); } });
    QPick.create($("anZ"), { ...qp, value: cs.z, none: "none", exclude: [cs.x, cs.y], onChange: k => { cs.z = k; again(); } });
    if ($("anPickAdd")) QPick.create($("anPickAdd"), { ...qp, button: "+ quantity", strict: true, exclude: cs.pick,
      onChange: k => { if (k && !cs.pick.includes(k) && cs.pick.length < V.max_vars) { cs.pick = [...cs.pick, k]; again(); } } });
    $("anSwap").onclick = () => { [cs.x, cs.y] = [cs.y, cs.x]; again(); };
    if ($("anCol")) $("anCol").onchange = () => { cs.col = $("anCol").value; again(); };
    box.querySelectorAll("[data-method]").forEach(b => b.onclick = () => { cs.method = b.dataset.method; again(); });
    box.querySelectorAll("[data-mat]").forEach(b => b.onclick = () => { cs.mat = b.dataset.mat; again(); });
    box.querySelectorAll("[data-unpick]").forEach(b => b.onclick = () => { cs.pick = cs.pick.filter(x => x !== b.dataset.unpick); again(); });
    box.querySelectorAll("[data-renum]").forEach(n => n.onchange = () => {      // a family's number in the own pick
      const f = QPick.param(vars, n.dataset.renum), x = +n.value, p = f && f.item.param;
      if (!f || n.value === "" || !(x >= p.min && x <= p.max)) { n.value = f ? f.x : ""; return; }
      const k = `${f.item.key}:${+x.toFixed(4)}`;
      cs.pick = [...new Set(cs.pick.map(y => y === n.dataset.renum ? k : y))];
      again();
    });
    if ($("anSeenReset")) $("anSeenReset").onclick = e => { e.preventDefault(); sessionStorage.removeItem(seenKey(key)); again(); };
    scatterHover(R, lab, CC);
    await matrix(key, mKeys, lab, again);
  }

  // categories (Colour): the three most frequent values in the three highlight colours (they stay apart for every
  // colour vision on both themes), the rest as "other", no value grey: {of(id) -> colour, name(id), legend}
  function catColours(ids) {
    const cat = cs.col && (V.categories || []).find(c => c.key === cs.col);
    if (!cat) return null;
    const cnt = {};
    ids.forEach(id => { const v = cat.values[id]; if (v != null) cnt[v] = (cnt[v] || 0) + 1; });
    const top = Object.keys(cnt).sort((a, b) => cnt[b] - cnt[a] || a.localeCompare(b)).slice(0, 3);
    const rest = Object.keys(cnt).filter(v => !top.includes(v)), none = ids.filter(id => cat.values[id] == null).length;
    const of = id => { const v = cat.values[id]; return v == null ? GREY : top.includes(v) ? CMP[top.indexOf(v)] : NEUTRAL; };
    const legend = top.map((v, i) => [CMP[i], v, cnt[v]]);
    if (rest.length) legend.push([NEUTRAL, `other (${rest.join(", ")})`, rest.reduce((s, v) => s + cnt[v], 0)]);
    if (none) legend.push([GREY, "no value", none]);
    return { of, name: id => cat.values[id] ?? "no value", label: cat.label, legend };
  }

  // ───────── what goes with Y: one quantity against all the others (sake/correlation.py rank)
  async function rankView(o) {
    const box = $("anCorrBox"), { key, extra, vars, items, groups, qOf, lab, ok } = o;
    if (!qOf(cs.ry)) cs.ry = qOf(cs.y) ? cs.y : (vars.find(v => ok(v.key)) || vars[0]).key;
    const rk = `${cs.ry}|${cs.method}|${cs.rscope}|${extra}`, enc = encodeURIComponent;
    if (!RK[rk]) RK[rk] = await api("GET", `/api/analysis/ranking?ids=${key}&y=${enc(cs.ry)}&method=${cs.method}&scope=${cs.rscope}`
      + (extra ? `&keys=${enc(extra)}` : ""));
    if (!box.isConnected) return;
    const K = RK[rk], sym = cs.method === "spearman" ? "ρ" : "r";
    const free = K.rows.filter(r => !r.linked), linked = K.rows.filter(r => r.linked);
    const shown = cs.rall || free.length <= 20 ? free : free.slice(0, 15);
    const grp = k => (qOf(k) || {}).group || "";
    const bar = r => {                                   // the coefficient as a bar from the middle, in the matrix colours
      const w = Math.abs(r) * 50, rgb = divRgb(r);
      return `<span class="rbar"><i style="left:${r < 0 ? 50 - w : 50}%;width:${w}%;background:rgb(${rgb})"></i></span>`;
    };
    const row = (r, i) => `<tr data-rk="${esc(r.key)}" title="${esc(`${r.words || "no"} relation — click for the scatter`)}">
        <td class="dim">${i + 1}</td><td>${esc(lab(r.key))} <span class="dim">· ${esc(grp(r.key))}</span></td>
        <td class="num">${bar(r.r)} ${sign(r.r)}</td><td class="num dim">${r.ci ? `${sign(r.ci[0])} … ${sign(r.ci[1])}` : "–"}</td>
        <td class="num">${r.n}</td><td class="num${r.q != null && r.q < 0.05 ? " qhit" : ""}">${pfmt(r.q)}${r.q != null && r.q < 0.05 ? "*" : ""}</td></tr>`;
    const why = r => r.linked === "same" ? "a straight line of it (computed from it)" : `the same source: ${K.sources[r.linked] || r.linked}`;
    const anyHit = free.some(r => r.q != null && r.q < 0.05);
    box.innerHTML = `<div class="card-head"><div class="htitle"><h2>Correlation</h2><span class="help" data-tip="${esc(RANK_HELP)}">?</span></div></div>
      ${modeBar()}
      <div class="corrsel">
        <label>What goes with <span id="anRY"></span></label>
        <span class="ivfilter">${[["spearman", "Spearman ρ"], ["pearson", "Pearson r"]].map(([k, l]) =>
          `<button class="chip${cs.method === k ? " on" : ""}" data-method="${k}">${l}</button>`).join("")}</span>
        <span class="ivfilter">${[["core", "Core quantities"], ["all", "All quantities"]].map(([k, l]) =>
          `<button class="chip${cs.rscope === k ? " on" : ""}" data-rscope="${k}">${l}</button>`).join("")}</span>
      </div>
      ${free.length ? `<div class="tablewrap"><table class="list rank"><thead><tr><th></th><th>Quantity</th><th class="num">${sym}</th>
          <th class="num">95 % interval</th><th class="num">n</th><th class="num">q</th></tr></thead>
        <tbody>${shown.map(row).join("")}</tbody></table></div>
        ${free.length > shown.length ? `<button class="chip" id="anRAll">Show all ${free.length}</button>` : ""}`
        : `<p class="hint">No other quantity has values of at least ${K.min_n} batches together with it.</p>`}
      <p class="hint">${K.tests} quantit${K.tests === 1 ? "y" : "ies"} tested${K.too_few ? `, ${K.too_few} left out with fewer than ${K.min_n} batches` : ""}${
        K.flat ? `, ${K.flat} the same in all` : ""}. * q below 5 %: holds up after the correction for the ${K.tests} tests${
        free.length && !anyHit ? ` — none yet: with ${K.tests} tests and ${K.batches} batches only a very clear relation holds up` : ""}.${
        K.batches < K.few_n ? ` With fewer than ${K.few_n} batches the intervals are wide.` : ""}</p>
      ${linked.length ? `<details class="rlinked"><summary>Linked by construction (${linked.length}) — not counted for q</summary>
        <table class="list rank"><tbody>${linked.map(r => `<tr data-rk="${esc(r.key)}"><td>${esc(lab(r.key))}</td>
          <td class="num">${bar(r.r)} ${sign(r.r)}</td><td class="num">${r.n}</td><td class="dim">${esc(why(r))}</td></tr>`).join("")}</tbody></table></details>` : ""}`;
    const again = () => corr(o.ids, o.colour, o.no).catch(fail);
    wireMode(box, again);
    QPick.create($("anRY"), { items, groups, store: "an", unitOf: o.unitOf, value: cs.ry,
      count: k => V.values[k] ? o.nOf(k) : null, onChange: k => { cs.ry = k; cs.rall = false; again(); } });
    box.querySelectorAll("[data-method]").forEach(b => b.onclick = () => { cs.method = b.dataset.method; again(); });
    box.querySelectorAll("[data-rscope]").forEach(b => b.onclick = () => { cs.rscope = b.dataset.rscope; cs.rall = false; again(); });
    if ($("anRAll")) $("anRAll").onclick = () => { cs.rall = true; again(); };
    box.querySelectorAll("tr[data-rk]").forEach(t => t.onclick = () => {
      cs.x = t.dataset.rk; cs.y = cs.ry; cs.z = ""; cs.mode = "batches";
      again().then(() => box.scrollIntoView({ behavior: "smooth", block: "start" }));
    });
  }

  // ───────── days within the batches (sake/correlation.py within)
  async function dayCorr(ids, colour, no) {
    const box = $("anCorrBox"), key = ids.join(","), DV = V.day_variables, byK = Object.fromEntries(DV.map(v => [v.key, v]));
    const on = D.batches.filter(b => !ds.off.has(b.id));
    const dk = `${on.map(b => b.id).join(",")}|${ds.x}|${ds.xmode}|${ds.y}|${ds.ymode}|${ds.lag}|${cs.method}`;
    let R = DY[dk], err = "";
    if (!R && on.length) {
      try { R = DY[dk] = await api("GET", `/api/analysis/days?ids=${on.map(b => b.id).join(",")}&x=${ds.x}&y=${ds.y}&xmode=${ds.xmode}`
        + `&ymode=${ds.ymode}&lag=${ds.lag}&method=${cs.method}`); }
      catch (e) { err = e.message; }
      if (!box.isConnected) return;
    }
    const unit = (v, mode) => mode === "change" ? (v.unit ? `${v.unit}/d` : "per day") : v.unit;
    const lab = (k, mode, lag) => { const v = byK[k]; return `${v.label}${mode === "change" ? ", change per day" : ""}${unit(v, mode) ? ` [${unit(v, mode)}]` : ""}${lag ? ` · ${lag} day${lag === 1 ? "" : "s"} later` : ""}`; };
    const msel = (id, m) => `<select id="${id}">${[["value", "value"], ["change", "change per day"]].map(([k, l]) => `<option value="${k}"${k === m ? " selected" : ""}>${l}</option>`).join("")}</select>`;
    const sym = cs.method === "spearman" ? "ρ" : "r", mname = cs.method === "spearman" ? "Spearman" : "Pearson";
    let stats = "";
    if (err) stats = `<p class="hint">${esc(err)}</p>`;
    else if (!R) stats = '<p class="hint">Switch at least one batch on.</p>';
    else if (R.flat) stats = `<p class="hint">${esc(R.flat === "x" ? byK[ds.x].label : byK[ds.y].label)} does not vary within the batches: nothing to relate.</p>`;
    else {
      const neff = R.n_eff == null ? "–" : fx(R.n_eff, 1);
      stats = (R.r == null ? `<p class="hint">${R.n} day${R.n === 1 ? "" : "s"} with both values${R.n_eff != null ? `, but only about ${neff} independent ones`
          : ""}${R.batches > 1 ? ` in ${R.batches} batches` : ""}. A coefficient from ${R.min_n} effective points on${R.batches > 1 ? " (after one for each further batch)" : ""}.</p>`
        : `<div class="corrhero"><span class="dim">${mname} ${sym} within ${R.batches > 1 ? "the batches" : "the batch"}</span><b>${sign(R.r)}</b>
          <span>${esc(R.words)} relation</span></div>`)
        + `<div class="corrrows">
          ${R.r != null ? `<div class="trow"><span>95 % interval</span><b>${R.ci ? `${sign(R.ci[0])} … ${sign(R.ci[1])}` : "–"}</b></div>
          <div class="trow"><span>p <small class="dim">(t, effective n)</small></span><b>${pfmt(R.p)}</b></div>` : ""}
          <div class="trow"><span>Days with both values</span><b>${R.n}</b></div>
          <div class="trow"><span>… as independent points</span><b>${neff}</b></div>
          <div class="trow"><span>Day to next day <small class="dim">(x · y)</small></span><b>${R.r1x == null ? "–" : sign(R.r1x)} · ${R.r1y == null ? "–" : sign(R.r1y)}</b></div>
          <div class="trow"><span>Batches</span><b>${R.batches} of ${on.length}</b></div>
        </div>
        ${R.few || R.batches > 1 ? `<p class="hint">${R.few ? "Few independent points: the interval is wide. " : ""}${R.batches > 1 ? "Each batch around its own mean: differences between the batches do not count." : ""}</p>` : ""}`;
    }
    box.innerHTML = `<div class="card-head"><div class="htitle"><h2>Correlation</h2><span class="help" data-tip="${esc(DAY_HELP)}">?</span></div></div>
      ${modeBar()}
      <div class="corrsel">
        <label>X <span id="dyX"></span></label><label>as ${msel("dyXm", ds.xmode)}</label>
        <label>Y <span id="dyY"></span></label><label>as ${msel("dyYm", ds.ymode)}</label>
        <label>Y later by <select id="dyLag">${Array.from({ length: V.max_lag + 1 }, (_, i) => `<option value="${i}"${i === ds.lag ? " selected" : ""}>${i} day${i === 1 ? "" : "s"}</option>`).join("")}</select></label>
        <span class="ivfilter">${[["spearman", "Spearman ρ"], ["pearson", "Pearson r"]].map(([k, l]) =>
          `<button class="chip${cs.method === k ? " on" : ""}" data-method="${k}">${l}</button>`).join("")}</span>
      </div>
      <div class="ivfilter"><span class="dim">Batches:</span>${D.batches.map(b => {
        const n = R && R.per_batch ? (R.per_batch.find(x => x.id === b.id) || {}).n : null;
        return `<button class="chip${ds.off.has(b.id) ? "" : " on"}" data-dyb="${b.id}">${no(b.id)} ${esc(b.name)}${n != null ? ` <small>${n}</small>` : ""}</button>`;
      }).join("")}</div>
      <div class="corrgrid">
        <div class="chart-wrap" id="anScW">${R && !err ? dayScatter(R, colour, lab) : ""}<div class="tip" id="anScT" hidden></div></div>
        <div class="corrstats">${stats}</div>
      </div>
      ${R && R.points.length ? `<div class="legend">${R.points.some(p => !colour(p.id)) ? `<span class="lgi dot"><i style="--c:${NEUTRAL}"></i>a day of a batch</span>` : ""}
        ${R.points.some(p => p.imported && !colour(p.id)) ? `<span class="lgi"><i class="ring" style="--c:${NEUTRAL}"></i>imported</span>` : ""}
        ${D.batches.filter(b => colour(b.id) && R.points.some(p => p.id === b.id)).map(b => `<span class="lgi dot"><i style="--c:${colour(b.id)}"></i>${esc(b.name)}</span>`).join("")}
        ${R.batches > 1 ? "<span>each batch around its own mean</span>" : ""}</div>` : ""}`;
    const again = () => corr(ids, colour, no).catch(fail);
    wireMode(box, again);
    const setVar = (axis, k) => { ds[axis] = k; ds[axis + "mode"] = byK[k].level ? "change" : "value"; };
    QPick.create($("dyX"), { items: DV, store: "anday", value: ds.x, onChange: k => { setVar("x", k); again(); } });
    QPick.create($("dyY"), { items: DV, store: "anday", value: ds.y, onChange: k => { setVar("y", k); again(); } });
    $("dyXm").onchange = () => { ds.xmode = $("dyXm").value; again(); };
    $("dyYm").onchange = () => { ds.ymode = $("dyYm").value; again(); };
    $("dyLag").onchange = () => { ds.lag = +$("dyLag").value; again(); };
    box.querySelectorAll("[data-method]").forEach(b => b.onclick = () => { cs.method = b.dataset.method; again(); });
    box.querySelectorAll("[data-dyb]").forEach(b => b.onclick = () => {
      const id = +b.dataset.dyb; ds.off.has(id) ? ds.off.delete(id) : ds.off.add(id); again();
    });
    if (R && !err) dayHover(R, lab);
  }

  // the day values: one batch as they are; several each around its own mean (what the coefficient looks at)
  function dayPts(R) {
    const by = {};
    R.points.forEach(p => (by[p.id] = by[p.id] || []).push(p));
    const many = R.batches > 1;
    return R.points.map(p => {
      const g = by[p.id], mx = g.reduce((s, q) => s + q.x, 0) / g.length, my = g.reduce((s, q) => s + q.y, 0) / g.length;
      return { ...p, px: many ? p.x - mx : p.x, py: many ? p.y - my : p.y };
    });
  }

  function dayScatter(R, colour, lab) {
    const pts = dayPts(R);
    [W, H] = ($("anCorrBox").clientWidth || 800) < 560 ? [370, 300] : [560, 340];
    if (!pts.length) return '<p class="hint">No day has both values.</p>';
    const pad = (a, b) => { const s = (b - a) || Math.abs(a) * 0.1 || 1; return [a - s * 0.06, b + s * 0.06]; };
    const tx = ticks(...pad(Math.min(...pts.map(p => p.px)), Math.max(...pts.map(p => p.px))));
    const ty = ticks(...pad(Math.min(...pts.map(p => p.py)), Math.max(...pts.map(p => p.py))));
    const X = v => ML + (v - tx.lo) / (tx.hi - tx.lo) * (W - ML - MR), Y = v => MT + (1 - (v - ty.lo) / (ty.hi - ty.lo)) * (H - MT - MB);
    const dx = Math.max(0, -Math.floor(Math.log10(tx.step) + 1e-9)), dy = Math.max(0, -Math.floor(Math.log10(ty.step) + 1e-9));
    const many = R.batches > 1, lx = lab(R.x, R.xmode, 0) + (many ? " − batch mean" : ""), ly = lab(R.y, R.ymode, R.lag) + (many ? " − batch mean" : "");
    const order = pts.map((p, i) => [p, i]).sort((a, b) => (colour(a[0].id) ? 1 : 0) - (colour(b[0].id) ? 1 : 0));
    const marks = order.map(([p]) => {
      const c = colour(p.id);
      return c ? `<circle class="dpt" style="--c:${c}" cx="${X(p.px)}" cy="${Y(p.py)}" r="5"/>`
        : `<circle class="pt${p.imported ? " imp" : ""}" cx="${X(p.px)}" cy="${Y(p.py)}" r="4.5"/>`;
    }).join("");
    const hits = pts.map((p, i) => `<circle class="hit" data-i="${i}" cx="${X(p.px)}" cy="${Y(p.py)}" r="10"/>`).join("");
    return `<svg class="scatter" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(ly)} over ${esc(lx)}, one point per day">
      <rect class="sbg" x="${ML}" y="${MT}" width="${W - ML - MR}" height="${H - MT - MB}" rx="4"/>
      ${tx.ticks.map(v => `<line class="g" x1="${X(v)}" x2="${X(v)}" y1="${MT}" y2="${H - MB}"/><text class="tk" x="${X(v)}" y="${H - MB + 15}" text-anchor="middle">${fx(v, dx)}</text>`).join("")}
      ${ty.ticks.map(v => `<line class="g" x1="${ML}" x2="${W - MR}" y1="${Y(v)}" y2="${Y(v)}"/><text class="tk" x="${ML - 6}" y="${Y(v) + 3.5}" text-anchor="end">${fx(v, dy)}</text>`).join("")}
      <text class="al" x="${(ML + W - MR) / 2}" y="${H - 6}" text-anchor="middle">${esc(lx)}</text>
      <text class="al" transform="translate(13 ${(MT + H - MB) / 2}) rotate(-90)" text-anchor="middle">${esc(ly)}</text>
      ${marks}${hits}</svg>`;
  }

  function dayHover(R, lab) {
    const wrap = $("anScW"), tip = $("anScT"), svg = wrap && wrap.querySelector("svg");
    if (!svg) return;
    const pts = dayPts(R), dec = k => (V.day_variables.find(v => v.key === k) || {}).decimals ?? 2;
    const show = el => {
      const p = pts[+el.dataset.i];
      tip.innerHTML = `<div class="t">${esc(p.name)} · moromi day ${p.day}</div>
        <div class="trow"><span>${esc(lab(R.x, R.xmode, 0))}</span><b>${fx(p.x, dec(R.x) + (R.xmode === "change" ? 1 : 0))}</b></div>
        <div class="trow"><span>${esc(lab(R.y, R.ymode, 0))}${R.lag ? `, day ${p.day + R.lag}` : ""}</span><b>${fx(p.y, dec(R.y) + (R.ymode === "change" ? 1 : 0))}</b></div>`;
      const b = svg.getBoundingClientRect(), w = wrap.getBoundingClientRect(), k = b.width / W;
      tip.hidden = false;
      const left = b.left - w.left + (+el.getAttribute("cx")) * k, top = b.top - w.top + (+el.getAttribute("cy")) * k;
      tip.style.left = Math.max(tip.offsetWidth / 2 + 2, Math.min(w.width - tip.offsetWidth / 2 - 2, left)) + "px";
      tip.style.top = (top > tip.offsetHeight + 24 ? top - tip.offsetHeight - 14 : top + 16) + "px";
    };
    svg.querySelectorAll("circle.hit").forEach(c => {
      c.onmouseenter = () => show(c); c.onclick = () => show(c);
      c.onmouseleave = () => { tip.hidden = true; };
    });
  }

  function ticks(lo, hi, n = 5) {
    if (!(hi - lo > 1e-9)) { lo -= 1; hi += 1; }
    const raw = (hi - lo) / n, mag = 10 ** Math.floor(Math.log10(raw)), f = raw / mag;
    const step = (f < 1.5 ? 1 : f < 3 ? 2 : f < 7 ? 5 : 10) * mag;
    const a = Math.floor(lo / step) * step, b = Math.ceil(hi / step) * step, out = [];
    for (let v = a; v <= b + step / 2; v += step) out.push(+v.toPrecision(12));
    return { lo: a, hi: b, step, ticks: out };
  }
  let W = 560, H = 340;                                     // a smaller frame on a phone: the text stays legible
  const ML = 50, MR = 14, MT = 12, MB = 44;

  function scatter(R, colour, lab, CC) {
    const pts = R.points.filter(p => p.x != null && p.y != null);
    [W, H] = ($("anCorrBox").clientWidth || 800) < 560 ? [370, 300] : [560, 340];
    if (!pts.length) return '<p class="hint">No batch has both values.</p>';
    const pad = (a, b) => { const s = (b - a) || Math.abs(a) * 0.1 || 1; return [a - s * 0.06, b + s * 0.06]; };
    const tx = ticks(...pad(Math.min(...pts.map(p => p.x)), Math.max(...pts.map(p => p.x))));
    const ty = ticks(...pad(Math.min(...pts.map(p => p.y)), Math.max(...pts.map(p => p.y))));
    const X = v => ML + (v - tx.lo) / (tx.hi - tx.lo) * (W - ML - MR), Y = v => MT + (1 - (v - ty.lo) / (ty.hi - ty.lo)) * (H - MT - MB);
    const dx = Math.max(0, -Math.floor(Math.log10(tx.step) + 1e-9)), dy = Math.max(0, -Math.floor(Math.log10(ty.step) + 1e-9));
    let line = "";
    if (cs.method === "pearson" && R.r != null && !cs.z) {           // least squares over the batches with both values
      const u = pts.filter(p => R.ids.includes(p.id)), mx = u.reduce((s, p) => s + p.x, 0) / u.length, my = u.reduce((s, p) => s + p.y, 0) / u.length;
      const sxx = u.reduce((s, p) => s + (p.x - mx) ** 2, 0), b = u.reduce((s, p) => s + (p.x - mx) * (p.y - my), 0) / sxx;
      const x0 = Math.min(...u.map(p => p.x)), x1 = Math.max(...u.map(p => p.x));
      line = `<line class="fit" x1="${X(x0)}" y1="${Y(my + b * (x0 - mx))}" x2="${X(x1)}" y2="${Y(my + b * (x1 - mx))}"/>`;
    }
    const order = [...pts].sort((a, b) => (colour(a.id) ? 1 : 0) - (colour(b.id) ? 1 : 0));   // highlighted on top
    const marks = order.map(p => {
      const c = colour(p.id), x = X(p.x), y = Y(p.y), xr = p.experiment ? `<circle class="xring" cx="${x}" cy="${y}" r="${c ? 13 : 9.5}"/>` : "";
      if (CC) {                                        // colour = category; a highlighted batch keeps its number
        const i = c ? st.hi.indexOf(p.id) + 1 : 0;
        return `${xr}<g class="hpt cpt${p.imported ? " imp" : ""}" style="--c:${CC.of(p.id)}"><circle cx="${x}" cy="${y}" r="${i ? 9 : 6}"/>${i ? `<text x="${x}" y="${y + 3.6}">${i}</text>` : ""}</g>`;
      }
      if (!c) return `${xr}<circle class="pt${p.imported ? " imp" : ""}" cx="${x}" cy="${y}" r="5.5"/>`;
      const i = D.batches.length ? st.hi.indexOf(p.id) + 1 : 0;
      return `${xr}<g class="hpt${p.imported ? " imp" : ""}" style="--c:${c}"><circle cx="${x}" cy="${y}" r="9"/><text x="${x}" y="${y + 3.6}">${i}</text></g>`;
    }).join("");
    const hits = pts.map(p => `<circle class="hit" data-id="${p.id}" cx="${X(p.x)}" cy="${Y(p.y)}" r="14"/>`).join("");
    return `<svg class="scatter" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(lab(cs.y))} over ${esc(lab(cs.x))}, one point per batch">
      <rect class="sbg" x="${ML}" y="${MT}" width="${W - ML - MR}" height="${H - MT - MB}" rx="4"/>
      ${tx.ticks.map(v => `<line class="g" x1="${X(v)}" x2="${X(v)}" y1="${MT}" y2="${H - MB}"/><text class="tk" x="${X(v)}" y="${H - MB + 15}" text-anchor="middle">${fx(v, dx)}</text>`).join("")}
      ${ty.ticks.map(v => `<line class="g" x1="${ML}" x2="${W - MR}" y1="${Y(v)}" y2="${Y(v)}"/><text class="tk" x="${ML - 6}" y="${Y(v) + 3.5}" text-anchor="end">${fx(v, dy)}</text>`).join("")}
      <text class="al" x="${(ML + W - MR) / 2}" y="${H - 6}" text-anchor="middle">${esc(lab(cs.x))}</text>
      <text class="al" transform="translate(13 ${(MT + H - MB) / 2}) rotate(-90)" text-anchor="middle">${esc(lab(cs.y))}</text>
      ${line}${marks}${hits}</svg>`;
  }

  function scatterHover(R, lab, CC) {
    const wrap = $("anScW"), tip = $("anScT"), svg = wrap && wrap.querySelector("svg");
    if (!svg) return;
    const show = el => {
      const p = R.points.find(q => q.id === +el.dataset.id), dec = k => (V.variables.find(v => v.key === k) || {}).decimals ?? 2;
      tip.innerHTML = `<div class="t">${esc(p.name)}${p.imported ? " · imported" : ""}</div>
        ${CC ? `<div class="trow"><span>${esc(CC.label)}</span><b>${esc(CC.name(p.id))}</b></div>` : ""}
        ${p.experiment ? `<div class="trow"><span>⚗ varied</span><b>${esc(p.experiment.what || "–")}</b></div>` : ""}
        <div class="trow"><span>${esc(lab(cs.x))}</span><b>${fx(p.x, dec(cs.x))}</b></div>
        <div class="trow"><span>${esc(lab(cs.y))}</span><b>${fx(p.y, dec(cs.y))}</b></div>
        ${cs.z ? `<div class="trow"><span>${esc(lab(cs.z))}</span><b>${p.z == null ? "–" : fx(p.z, dec(cs.z))}</b></div>` : ""}`;
      const b = svg.getBoundingClientRect(), w = wrap.getBoundingClientRect(), k = b.width / W;
      tip.hidden = false;
      const left = b.left - w.left + (+el.getAttribute("cx")) * k, top = b.top - w.top + (+el.getAttribute("cy")) * k;
      tip.style.left = Math.max(tip.offsetWidth / 2 + 2, Math.min(w.width - tip.offsetWidth / 2 - 2, left)) + "px";
      tip.style.top = (top > tip.offsetHeight + 24 ? top - tip.offsetHeight - 14 : top + 16) + "px";
    };
    svg.querySelectorAll("circle.hit").forEach(c => {
      c.onmouseenter = () => show(c); c.onclick = () => show(c);
      c.onmouseleave = () => { tip.hidden = true; };
    });
  }

  async function matrix(key, keys, lab, again) {
    const box = $("anMx");
    if (keys.length < 2) { box.innerHTML = '<p class="hint">At least two quantities with values of enough batches are needed for a matrix.</p>'; return; }
    const mk = keys.join(",") + "|" + cs.method;
    if (!MX[mk]) MX[mk] = await api("GET", `/api/analysis/matrix?ids=${key}&vars=${keys.map(encodeURIComponent).join(",")}&method=${cs.method}`);
    if (!box.isConnected) return;
    const M = MX[mk], cell = {};
    M.cells.forEach(c => { cell[c.x + "|" + c.y] = c; cell[c.y + "|" + c.x] = c; });
    const total = D.batches.length, sym = cs.method === "spearman" ? "ρ" : "r";
    const td = (a, b) => {
      const c = cell[a + "|" + b];
      if (c.r == null) return `<td class="mx none" data-x="${a}" data-y="${b}" title="${esc(c.flat ? "the same value in every batch" : `${c.n} batches with both values: fewer than ${M.min_n}`)}">·</td>`;
      const rgb = divRgb(c.r), star = c.q != null && c.q < 0.05;
      return `<td class="mx" data-x="${a}" data-y="${b}" style="background:rgb(${rgb});color:${darkText(rgb) ? "#0c0f13" : "var(--fg)"}"
        title="${esc(`${lab(a)} × ${lab(b)}: ${sym} ${sign(c.r)}, n ${c.n}, p ${pfmt(c.p)}, q ${pfmt(c.q)}`)}">${sign(c.r)}${star ? "*" : ""}${c.n < total ? `<small>${c.n}</small>` : ""}</td>`;
    };
    box.innerHTML = `<div class="tablewrap"><table class="cormat"><thead><tr><th></th>${keys.slice(0, -1).map((k, j) => `<th title="${esc(lab(k))}">${j + 1}</th>`).join("")}</tr></thead>
      <tbody>${keys.map((a, i) => `<tr><th class="rl"><span class="dim">${i + 1}</span> ${esc(lab(a))}</th>${keys.slice(0, -1).map((b, j) =>
        j < i ? td(a, b) : `<td class="mx void"></td>`).join("")}</tr>`).join("")}</tbody></table></div>
      <div class="legend"><span class="lgi"><span class="divbar"></span></span><span>−1 negative · 0 none · +1 positive (${cs.method === "spearman" ? "Spearman ρ" : "Pearson r"})</span>
        <span>* p below 5 % still after the correction for the ${M.cells.length} pairs of the matrix (Benjamini-Hochberg; p here from the t-distribution)${
          M.cells.some(c => c.q != null && c.q < 0.05) ? "" : ` — none yet: with ${M.cells.length} pairs and ${total} batches only a very clear relation holds up`}</span>
        <span>small number: batches with both values, if not all ${total}</span></div>
      <p class="hint">Click a cell for its scatter.</p>`;
    box.querySelectorAll("td.mx[data-x]").forEach(t => t.onclick = () => {
      cs.x = t.dataset.y; cs.y = t.dataset.x; cs.z = "";            // the column across, the row up
      again().then(() => $("anCorrBox").scrollIntoView({ behavior: "smooth", block: "start" }));
    });
  }

  window.addEventListener("resize", () => { if (chart && !va.hidden) chart.redraw(); });
  document.addEventListener("viewshown", e => {
    if (e.detail.view !== "analysis") return;
    list = null; Dkey = ""; Vkey = ""; pal();               // fresh data (and the theme's colours) each time
    view(idsOf(e.detail.sub[0])).catch(pageFail(fail));
  });
})();
