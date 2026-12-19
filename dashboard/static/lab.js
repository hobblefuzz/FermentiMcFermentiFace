"use strict";
// Lab: pasteurisation (sake/pasteur.py, lab_api.py) — pasteurisation units (PU) of planned phases or of measured
// core temperatures, the hold needed at a peak, the table 50–70 °C. Runs without a batch are saved as lab records;
// the run of a batch goes into its hiire step (Batches → Stages → after pressing → Pasteurisation → Calculate PU …).
// View: #pasteur
(() => {
  const { $, esc, fx, api, fail, fmtDate } = window.brewingKit;
  const vp = $("view-pasteur");
  const KEY = "fmcff_pasteur";           // the inputs, kept in this browser
  const LINK = "fmcff_pasteur_link";     // a hiire step waiting for its PU (this tab)
  const HELP = "Pasteurisation units (PU): one PU is the effect of one minute at the reference temperature (60 °C). "
    + "Each z degrees warmer (6.94 °C) the effect is ten times as high, each z degrees cooler a tenth. "
    + "Rate at T: 10^((T − T_ref) / z) / t_ref PU per minute; a straight ramp from T0 to T1 at v °C per minute gives "
    + "z / (ln 10 · v) · (rate(T1) − rate(T0)). Plan: phases of heating, holding and cooling, each from its start to its end "
    + "temperature at a rate, or held for some minutes. Measured: core temperatures over the minutes (a stopwatch from 50 °C, "
    + "or the tracker's log), on a straight line in between. Below the lower bound (50 °C) the PU hardly count. "
    + "The PU hold for the temperature measured: in a bottle the core lags the water bath, so measure in a bottle of the same "
    + "size and fill. Constants fitted to the PU table of brewsake.org; each can be changed under Model.";
  const EST_HELP = "From the lower bound to the peak at the heating rate, then back at the cooling rate: the PU of the two ramps, "
    + "and how long the peak must be held for the target on top. \"As phases\" takes it into the plan.";
  const DEF = () => ({
    mode: "phases",
    phases: [{ name: "Heat", t_start: 50, t_end: 65, rate: 1 }, { name: "Hold", t_start: 65, hold: 2 },
             { name: "Cool", t_start: 65, t_end: 50, rate: 1.5 }],
    readings: [], source: null, estimate: { target: null, peak: 65, heat_rate: 1, cool_rate: 1.5 } });
  let S = (() => { try { return { ...DEF(), ...JSON.parse(localStorage.getItem(KEY) || "{}") }; } catch (e) { return DEF(); } })();
  let M = null, R = null, rec = null, link = null, runs = [], seq = 0;
  const keep = () => localStorage.setItem(KEY, JSON.stringify(S));
  const num = v => v === "" || v == null || isNaN(+v) ? null : +v;
  // "2:30" = 2.5 minutes; "2,5" = 2.5
  const minutes = v => {
    const s = String(v ?? "").trim().replace(",", ".");
    if (!s) return null;
    const m = s.match(/^(\d+):(\d{1,2}(?:\.\d+)?)$/);
    return m ? +m[1] + +m[2] / 60 : isNaN(+s) ? null : +s;
  };
  const rate = t => 10 ** ((t - M.t_ref_c) / M.z) / M.t_ref;                       // PU per minute at t
  const ramp = (a, b, min) => min <= 0 ? 0 : Math.abs(b - a) < 1e-9 ? rate(a) * min
    : Math.abs(M.z / (Math.LN10 * Math.abs(b - a) / min) * (rate(b) - rate(a)));
  const f1 = v => v == null ? "–" : fx(v, 1);
  const fPU = v => v == null ? "–" : fx(v, v < 10 ? 2 : 1);
  const localInput = ts => { const d = new Date(ts * 1000), p = n => String(n).padStart(2, "0");
    return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`; };

  // ───────────────────────────────────────── the view
  async function view() {
    M = await api("GET", "/api/lab/pasteur/model");
    try { link = JSON.parse(sessionStorage.getItem(LINK) || "null"); } catch (e) { link = null; }
    if (link && !link.taken) {                     // the step's run, else its temperature as a plan
      const pu = link.data && link.data.pu;
      if (pu) Object.assign(S, { mode: pu.mode, phases: pu.phases || S.phases, readings: pu.readings || [], source: pu.source || null });
      else if (link.data && link.data.temp_c != null) {
        const t = link.data.temp_c, lo = M.lower_c;
        S.mode = "phases";
        S.phases = [{ name: "Heat", t_start: lo, t_end: t, rate: 1 },
                    ...(link.data.hold_min ? [{ name: "Hold", t_start: t, hold: link.data.hold_min }] : []),
                    { name: "Cool", t_start: t, t_end: lo, rate: 1.5 }];
      }
      link.taken = true;
      sessionStorage.setItem(LINK, JSON.stringify(link));
      rec = null;
      keep();
    }
    vp.innerHTML = `<section class="card">
        <div class="card-head"><div class="htitle"><h2>Pasteurisation</h2><span class="help" data-tip="${esc(HELP)}">?</span></div>
          <div class="headbtns"><button id="pzNew">New</button>${link ? "" : '<button id="pzSave" class="go need-doc">Save run …</button>'}</div></div>
        ${link ? `<div class="pzlink">For the pasteurisation step of <b>${esc(link.name)}</b>${link.event ? ` (${fmtDate(link.ts)})` : " (new step)"}
            <span class="btns"><button id="pzApply" class="go">Apply to the step</button><button id="pzUnlink">Back without</button></span></div>` : ""}
        <div id="pzSaveBox"></div>
        <div class="ivfilter">${[["phases", "Plan (phases)"], ["readings", "Measured"]].map(([k, l]) =>
          `<button class="chip${S.mode === k ? " on" : ""}" data-mode="${k}">${l}</button>`).join("")}
          ${rec ? `<span class="sub">Run <b>${esc(rec.name || "unnamed")}</b> · ${fmtDate(rec.ts)}</span>` : ""}</div>
        <div id="pzIn"></div>
        <div id="pzRes"></div>
      </section>
      <section class="card">
        <div class="card-head"><div class="htitle"><h2>Hold at the peak</h2><span class="help" data-tip="${esc(EST_HELP)}">?</span></div>
          <div class="headbtns"><button id="pzEstUse">As phases</button></div></div>
        <div class="mgroup pzest"><div class="pzgrid">
          ${[["target", "Target [PU]", M.target_pu], ["peak", "Peak [°C]", ""], ["heat_rate", "Heating [°C/min]", ""], ["cool_rate", "Cooling [°C/min]", ""]].map(([k, l, ph]) =>
            `<label>${l}<input type="number" step="0.1" data-est="${k}" value="${S.estimate[k] ?? ""}" placeholder="${ph}"></label>`).join("")}
        </div></div>
        <div id="pzEOut"></div>
      </section>
      <section class="card">
        <div class="card-head"><h2>Saved runs</h2></div>
        <div id="pzRuns"></div>
      </section>
      <section class="card">
        <div class="card-head"><h2>Model</h2></div>
        <div id="pzModel"></div>
      </section>`;
    vp.querySelectorAll("[data-mode]").forEach(b => b.onclick = () => {
      S.mode = b.dataset.mode; keep();
      vp.querySelectorAll("[data-mode]").forEach(x => x.classList.toggle("on", x === b));
      inputs(); calc();
    });
    $("pzNew").onclick = () => {
      if (!confirm("Start from the default plan? The inputs here are replaced.")) return;
      const est = S.estimate; S = { ...DEF(), estimate: est }; rec = null; keep(); view().catch(fail);
    };
    if ($("pzSave")) $("pzSave").onclick = saveBox;
    if (link) {
      $("pzApply").onclick = apply;
      $("pzUnlink").onclick = () => { const back = link.back; sessionStorage.removeItem(LINK); link = null; location.hash = back || "batches"; };
    }
    vp.querySelectorAll("[data-est]").forEach(el => el.oninput = () => { S.estimate[el.dataset.est] = num(el.value); keep(); calc(); });
    $("pzEstUse").onclick = () => {
      const e = R && R.estimate;
      if (!e || e.problem) { alert(e ? e.problem : "Enter the peak and both rates."); return; }
      S.mode = "phases";
      S.phases = [{ name: "Heat", t_start: e.lower, t_end: e.peak, rate: e.heat_rate },
                  ...(e.hold > 0 ? [{ name: "Hold", t_start: e.peak, hold: +e.hold.toFixed(2) }] : []),
                  { name: "Cool", t_start: e.peak, t_end: e.lower, rate: e.cool_rate }];
      keep();
      vp.querySelectorAll("[data-mode]").forEach(x => x.classList.toggle("on", x.dataset.mode === "phases"));
      inputs(); await0(calc());
      vp.scrollIntoView({ behavior: "smooth", block: "start" });
    };
    inputs(); model(); runsList();
    await calc();
  }
  const await0 = p => p && p.catch && p.catch(fail);
  const endOf = p => p.hold > 0 || p.t_end == null ? p.t_start : p.t_end;
  // a hold at the peak: after the phase that ends highest; one already there grows
  function addHold(min) {
    let at = -1, top = -Infinity;
    S.phases.forEach((p, i) => { if (endOf(p) != null && endOf(p) > top) { top = endOf(p); at = i; } });
    if (at < 0) { S.phases.push({ name: "Hold", t_start: M.lower_c, hold: min }); return; }
    const p = S.phases[at];
    if (p.hold > 0) { p.hold = +(p.hold + min).toFixed(1); return; }
    const nx = S.phases[at + 1];
    if (nx && nx.hold > 0 && nx.t_start === top) { nx.hold = +(nx.hold + min).toFixed(1); return; }
    S.phases.splice(at + 1, 0, { name: "Hold", t_start: top, hold: min });
  }

  // ───────────────────────────────────────── inputs: phases or readings
  function inputs() {
    const box = $("pzIn");
    if (S.mode === "phases") {
      box.innerHTML = `<div class="tablewrap"><table class="list pztable">
          <thead><tr><th>Phase</th><th>Start [°C]</th><th>End [°C]</th><th>Rate [°C/min]</th><th>Hold [min]</th><th>Minutes</th><th>PU</th><th></th></tr></thead>
          <tbody>${S.phases.map((p, i) => `<tr data-i="${i}">
            <td><input class="txt" data-f="name" maxlength="40" value="${esc(p.name || "")}" placeholder="${i + 1}"></td>
            ${["t_start", "t_end", "rate", "hold"].map(k => `<td><input type="number" step="${k === "rate" ? 0.05 : 0.1}" data-f="${k}" value="${p[k] ?? ""}"></td>`).join("")}
            <td class="pzm" data-o="min">–</td><td class="pzm" data-o="pu">–</td>
            <td><button class="x" data-del="${i}" title="Remove this phase">×</button></td></tr>`).join("")}</tbody></table></div>
        <div class="btns"><button data-add="heat">+ Heat</button><button data-add="hold">+ Hold</button><button data-add="cool">+ Cool</button></div>
        <p class="hint">A ramp: start, end and its rate. A hold: start and the minutes (end = start). Each phase starts where you say, so a
          drop between two phases (bottle out of the bath) is fine.</p>`;
      box.querySelectorAll("tr[data-i] input").forEach(el => el.oninput = () => {
        const p = S.phases[+el.closest("tr").dataset.i], k = el.dataset.f;
        p[k] = k === "name" ? el.value : num(el.value);
        keep(); calc();
      });
      box.querySelectorAll("[data-del]").forEach(b => b.onclick = () => { S.phases.splice(+b.dataset.del, 1); keep(); inputs(); calc(); });
      box.querySelectorAll("[data-add]").forEach(b => b.onclick = () => {
        const last = S.phases[S.phases.length - 1], t = last ? endOf(last) : M.lower_c, k = b.dataset.add;
        if (k === "hold") addHold(2);
        else S.phases.push(k === "heat" ? { name: "Heat", t_start: t, t_end: (t ?? M.lower_c) + 10, rate: 1 }
          : { name: "Cool", t_start: t, t_end: M.lower_c, rate: 1.5 });
        keep(); inputs(); calc();
      });
      return;
    }
    const src = S.source && S.source.kind === "tracker"
      ? `<p class="sub">From the tracker <b>${esc(S.source.device)}</b>: ${fmtDate(S.source.t0)} – ${fmtDate(S.source.t1)}, minute 0 = the first reading.</p>` : "";
    box.innerHTML = `${src}<div class="tablewrap pzrtab"><table class="list pztable">
        <thead><tr><th>Minute</th><th>Core [°C]</th><th>PU so far</th><th></th></tr></thead>
        <tbody>${S.readings.map((r, i) => `<tr data-i="${i}">
          <td><input class="txt" inputmode="decimal" data-f="0" value="${r[0] ?? ""}"></td>
          <td><input type="number" step="0.1" data-f="1" value="${r[1] ?? ""}"></td>
          <td class="pzm" data-o="pu">–</td><td><button class="x" data-del="${i}" title="Remove this reading">×</button></td></tr>`).join("")}</tbody></table></div>
      ${S.readings.length ? "" : '<p class="hint">No readings yet: add them one by one, paste a list, or take them from a tracker.</p>'}
      <div class="btns"><button id="pzAddR">+ Reading</button><button id="pzPaste">Paste …</button>
        ${window.PREFS && window.PREFS.devices === false ? "" : '<button id="pzTrk">From a tracker …</button>'}
        ${S.readings.length ? '<button id="pzClr">Clear</button>' : ""}</div>
      <div id="pzMore"></div>
      <p class="hint">Minutes as 2.5 or 2:30 (min:s). Start the stopwatch when the core passes ${f1(M.lower_c)} °C, then read the
        thermometer every minute or two, more often near the peak.</p>`;
    box.querySelectorAll("tr[data-i] input").forEach(el => el.oninput = () => {
      const r = S.readings[+el.closest("tr").dataset.i];
      r[+el.dataset.f] = el.dataset.f === "0" ? minutes(el.value) : num(el.value);
      S.source = null; keep(); calc();
    });
    box.querySelectorAll("[data-del]").forEach(b => b.onclick = () => { S.readings.splice(+b.dataset.del, 1); keep(); inputs(); calc(); });
    $("pzAddR").onclick = () => {
      const last = S.readings[S.readings.length - 1];
      S.readings.push([last ? +(last[0] + 1).toFixed(2) : 0, last ? last[1] : M.lower_c]);
      keep(); inputs(); calc();
      const ins = box.querySelectorAll("tr[data-i] input"); if (ins.length) ins[ins.length - 1].focus();
    };
    if ($("pzClr")) $("pzClr").onclick = () => { if (confirm("Remove all readings?")) { S.readings = []; S.source = null; keep(); inputs(); calc(); } };
    $("pzPaste").onclick = () => {
      $("pzMore").innerHTML = `<div class="pzbox"><label class="notes">One reading per line: the minute and °C, e.g. "0 50" or "2:30; 53,1"
          <textarea id="pzPasteT" rows="6"></textarea></label>
        <div class="btns"><button id="pzPasteGo" class="go">Take</button><button id="pzPasteX">Cancel</button></div></div>`;
      $("pzPasteX").onclick = () => { $("pzMore").innerHTML = ""; };
      $("pzPasteGo").onclick = () => {
        const rows = $("pzPasteT").value.split(/\n/).map(l => l.trim()).filter(Boolean).map(l => {
          const p = l.split(/[\s;\t]+|,(?=\s)/).filter(Boolean);
          return p.length >= 2 ? [minutes(p[0]), num(p[1].replace(",", "."))] : null;
        }).filter(r => r && r[0] != null && r[1] != null);
        if (!rows.length) { alert("No line with a minute and a temperature."); return; }
        S.readings = rows; S.source = null; keep(); inputs(); calc();
      };
    };
    if ($("pzTrk")) $("pzTrk").onclick = trackerBox;
  }

  async function trackerBox() {
    const devs = await api("GET", "/api/track/devices");
    if (!devs.length) { $("pzMore").innerHTML = '<p class="hint">No tracker has reported yet.</p>'; return; }
    const now = Date.now() / 1000;
    $("pzMore").innerHTML = `<div class="pzbox"><div class="mgroups">
        <div class="mgroup"><label>Tracker<select id="pzTDev">${devs.map(d => `<option>${esc(d)}</option>`).join("")}</select></label></div>
        <div class="mgroup"><label>From<input type="datetime-local" id="pzTFrom" value="${localInput(now - 3600)}"></label></div>
        <div class="mgroup"><label>To<input type="datetime-local" id="pzTTo" value="${localInput(now)}"></label></div></div>
        <p class="sub" id="pzTInt"></p>
        <div class="btns"><button id="pzTGo" class="go">Take the readings</button><button id="pzTX">Cancel</button></div></div>`;
    const interval = async () => {
      try {
        const c = await api("GET", `/api/track/config?device=${encodeURIComponent($("pzTDev").value)}`);
        $("pzTInt").innerHTML = c.interval_s > 90 ? `This tracker reports every ${fx(c.interval_s / 60, c.interval_s % 60 ? 1 : 0)} min:
          too coarse for a pasteurisation. Set it to 60 s beforehand (Tracker → Settings), and back afterwards.`
          : `This tracker reports every ${c.interval_s} s.`;
      } catch (e) { $("pzTInt").textContent = ""; }
    };
    $("pzTDev").onchange = interval; interval();
    $("pzTX").onclick = () => { $("pzMore").innerHTML = ""; };
    $("pzTGo").onclick = async () => {
      const t0 = new Date($("pzTFrom").value).getTime() / 1000, t1 = new Date($("pzTTo").value).getTime() / 1000, dev = $("pzTDev").value;
      if (!(t1 > t0)) { alert("Pick a range: from before to."); return; }
      try {
        const log = (await api("GET", `/api/track/log?device=${encodeURIComponent(dev)}&since=${t0}&until=${t1}&limit=5000`)).filter(r => r.temp != null);
        if (log.length < 2) { alert("Fewer than two readings of this tracker in that range."); return; }
        S.readings = log.map(r => [+((r.ts - log[0].ts) / 60).toFixed(2), +r.temp.toFixed(2)]);
        S.source = { kind: "tracker", device: dev, t0: log[0].ts, t1: log[log.length - 1].ts };
        keep(); inputs(); calc();
      } catch (e) { fail(e); }
    };
  }

  // ───────────────────────────────────────── calculation and results
  async function calc() {
    const my = ++seq;
    const body = { mode: S.mode, phases: S.phases, readings: S.readings, source: S.source, estimate: S.estimate };
    let r;
    try { r = await api("POST", "/api/lab/pasteur/calc", body); } catch (e) { fail(e); return; }
    if (my !== seq) return;                         // a newer input is on its way
    R = r;
    rowsOut(); results(); estimate();
    const tb = vp.querySelector(".pztab tbody");
    if (tb && !tb.children.length) tb.innerHTML = pairs(R.table);
  }

  function rowsOut() {
    const box = $("pzIn");
    if (S.mode === "phases") {
      R.run.rows && box.querySelectorAll("tr[data-i]").forEach((tr, i) => {
        const x = R.run.rows[i] || {};
        tr.querySelector('[data-o="min"]').textContent = x.minutes == null ? "–" : fx(x.minutes, 1);
        const pu = tr.querySelector('[data-o="pu"]');
        pu.textContent = x.pu == null ? "–" : fPU(x.pu);
        tr.classList.toggle("bad", !!x.problem);
        tr.title = x.problem || "";
      });
      return;
    }
    // PU so far at each reading (from the curve, which is in the readings' order by time)
    const at = new Map((R.run.curve || []).map(c => [c[0] + "|" + c[1], c[2]]));
    box.querySelectorAll("tr[data-i]").forEach(tr => {
      const r = S.readings[+tr.dataset.i], v = r && at.get(r[0] + "|" + r[1]);
      tr.querySelector('[data-o="pu"]').textContent = v == null ? "–" : fPU(v);
    });
  }

  function results() {
    const run = R.run, box = $("pzRes"), tgt = M.target_pu;
    if (run.pu == null) { box.innerHTML = `<p class="hint">${esc(run.problem || (S.mode === "phases" ? "Enter at least one complete phase." : "At least two readings."))}</p>`; return; }
    const short = tgt - run.pu, more = short > 0 && run.peak != null ? short / rate(run.peak) : 0;
    const holds = S.mode === "phases" ? (R.run.rows || []).filter(x => x.hold > 0 && x.pu != null).reduce((a, x) => a + x.hold, 0) : null;
    const tile = (lbl, val, sub, cls) => `<div class="stat${cls ? " " + cls : ""}"><div class="lbl">${lbl}</div><div class="val">${val}</div><div class="sub">${sub}</div></div>`;
    box.innerHTML = `<div class="stats pzstats">
        ${tile("PU in total", `${fPU(run.pu)} PU`, R.reached ? `✓ target ${fx(tgt, 0)} PU reached` : `✗ ${fPU(short)} PU short of ${fx(tgt, 0)}`, R.reached ? "ok" : "warn")}
        ${tile("Peak", `${f1(run.peak)} °C`, `${fx(1 / rate(run.peak), 2)} min per PU there`)}
        ${tile("Duration", `${fx(run.minutes, 1)} min`, S.mode === "readings" ? `${fx(run.above_lower, 1)} min at ${f1(M.lower_c)} °C or more`
          : holds ? `${fx(holds, 1)} min held` : "no hold")}
        ${more > 0 ? tile("For the target", `+ ${fx(more, 1)} min`, `held at ${f1(run.peak)} °C${S.mode === "phases"
          ? ' <button id="pzAddMore" class="mini">Add as hold</button>' : ""}`) : ""}
      </div>
      <div class="chart-wrap pzchartw" id="pzChW">${chart(run)}<div class="tip" id="pzChT" hidden></div></div>`;
    hover(run);
    if ($("pzAddMore")) $("pzAddMore").onclick = () => { addHold(Math.ceil(more * 10) / 10); keep(); inputs(); calc(); };
  }

  function estimate() {
    const e = R.estimate, box = $("pzEOut");
    if (e.problem) { box.innerHTML = `<p class="hint">${esc(e.problem)}.</p>`; return; }
    const tile = (lbl, val, sub) => `<div class="stat"><div class="lbl">${lbl}</div><div class="val">${val}</div><div class="sub">${sub}</div></div>`;
    box.innerHTML = `<div class="stats">
      ${tile("Heating", `${fPU(e.pu_heat)} PU`, `${f1(e.lower)} → ${f1(e.peak)} °C in ${fx((e.peak - e.lower) / e.heat_rate, 1)} min`)}
      ${tile("Cooling", `${fPU(e.pu_cool)} PU`, `${f1(e.peak)} → ${f1(e.lower)} °C in ${fx((e.peak - e.lower) / e.cool_rate, 1)} min`)}
      ${tile(`Hold at ${f1(e.peak)} °C`, `${fx(e.hold, 1)} min`, e.hold > 0 ? `for ${fx(e.target, 0)} PU, after ${fPU(e.pu_ramps)} PU of the ramps` : `the ramps alone give ${fPU(e.pu_ramps)} PU`)}
      ${tile("In total", `${fx(e.minutes, 1)} min`, `${fPU(e.pu_ramps + e.hold * rate(e.peak))} PU`)}</div>`;
  }

  // two panels on one time axis: core temperature, PU so far
  function ticks(lo, hi, n) {
    if (!(hi - lo > 1e-9)) { lo -= 1; hi += 1; }
    const raw = (hi - lo) / n, mag = 10 ** Math.floor(Math.log10(raw)), f = raw / mag;
    const step = (f < 1.5 ? 1 : f < 3 ? 2 : f < 7 ? 5 : 10) * mag;
    const a = Math.floor(lo / step) * step, b = Math.ceil(hi / step) * step, out = [];
    for (let v = a; v <= b + step / 2; v += step) out.push(+v.toPrecision(12));
    return { lo: a, hi: b, ticks: out };
  }
  let G = null;
  function chart(run) {
    const c = run.curve || [];
    if (c.length < 2) return "";
    const narrow = ($("pzRes").clientWidth || 800) < 560;
    const W = narrow ? 380 : 680, ML = 44, MR = 12, MT = 10, H1 = narrow ? 150 : 180, GAP = 24, H2 = narrow ? 100 : 120, MB = 36;
    const H = MT + H1 + GAP + H2 + MB, x0 = c[0][0], x1 = c[c.length - 1][0];
    const tx = ticks(x0, x1, narrow ? 5 : 8);
    const temps = c.map(p => p[1]), tT = ticks(Math.min(M.lower_c - 2, ...temps), Math.max(...temps) + 1, 4);
    const pmax = Math.max(M.target_pu * 1.1, run.pu), tP = ticks(0, pmax, 3);
    const X = v => ML + (v - tx.lo) / (tx.hi - tx.lo) * (W - ML - MR);
    const Y1 = v => MT + H1 - (v - tT.lo) / (tT.hi - tT.lo) * H1;
    const top2 = MT + H1 + GAP, Y2 = v => top2 + H2 - (v - tP.lo) / (tP.hi - tP.lo) * H2;
    const path = (Y, k) => c.map((p, i) => `${i ? "L" : "M"}${X(p[0]).toFixed(1)},${Y(p[k]).toFixed(1)}`).join("");
    G = { W, X, Y1, Y2, x0, x1, top: MT, bottom: top2 + H2, xl: tx.lo, xh: tx.hi, ML, MR };
    const grid = (t, Y, d, skip0) => t.ticks.map((v, i) => `<line class="g" x1="${ML}" x2="${W - MR}" y1="${Y(v)}" y2="${Y(v)}"/>
      ${skip0 && !i ? "" : `<text class="tk" x="${ML - 5}" y="${Y(v) + 3.5}" text-anchor="end">${fx(v, d)}</text>`}`).join("");
    const lowY = Y1(M.lower_c), tgtY = Y2(M.target_pu);
    const dots = S.mode === "readings" && c.length <= 120 ? c.map(p => `<circle class="pzdot" cx="${X(p[0]).toFixed(1)}" cy="${Y1(p[1]).toFixed(1)}" r="3"/>`).join("") : "";
    return `<svg class="pzchart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Core temperature and PU so far over the minutes">
      <rect class="sbg" x="${ML}" y="${MT}" width="${W - ML - MR}" height="${H1}" rx="4"/>
      <rect class="sbg" x="${ML}" y="${top2}" width="${W - ML - MR}" height="${H2}" rx="4"/>
      ${tx.ticks.map(v => `<line class="g" x1="${X(v)}" x2="${X(v)}" y1="${MT}" y2="${MT + H1}"/><line class="g" x1="${X(v)}" x2="${X(v)}" y1="${top2}" y2="${top2 + H2}"/>
        <text class="tk" x="${X(v)}" y="${top2 + H2 + 14}" text-anchor="middle">${fx(v, 0)}</text>`).join("")}
      ${grid(tT, Y1, 0, true)}${grid(tP, Y2, 0)}
      ${lowY > MT && lowY < MT + H1 ? `<line class="ref" x1="${ML}" x2="${W - MR}" y1="${lowY}" y2="${lowY}"/>
        <text class="rl" x="${(ML + W - MR) / 2}" y="${lowY - 4}" text-anchor="middle">lower bound ${f1(M.lower_c)} °C</text>` : ""}
      <line class="ref" x1="${ML}" x2="${W - MR}" y1="${tgtY}" y2="${tgtY}"/>
      <text class="rl" x="${ML + 6}" y="${tgtY - 4}">target ${fx(M.target_pu, 0)} PU</text>
      <path class="pzt" d="${path(Y1, 1)}"/>${dots}
      <path class="pzp" d="${path(Y2, 2)}"/>
      <text class="al" transform="translate(11 ${MT + H1 / 2}) rotate(-90)" text-anchor="middle">core [°C]</text>
      <text class="al" transform="translate(11 ${top2 + H2 / 2}) rotate(-90)" text-anchor="middle">PU so far</text>
      <text class="al" x="${(ML + W - MR) / 2}" y="${H - 5}" text-anchor="middle">minutes</text>
      <g id="pzCross" visibility="hidden"><line class="cross" y1="${MT}" y2="${top2 + H2}"/>
        <circle class="pzhT" r="4.5"/><circle class="pzhP" r="4.5"/></g>
      <rect class="hitarea" x="${ML}" y="${MT}" width="${W - ML - MR}" height="${top2 + H2 - MT}" fill="transparent"/>
    </svg>`;
  }

  function hover(run) {
    const wrap = $("pzChW"), tip = $("pzChT"), svg = wrap && wrap.querySelector("svg");
    if (!svg || !G) return;
    const c = run.curve, cross = svg.querySelector("#pzCross");
    const at = t => {                                  // °C and PU at minute t (exact along each straight piece)
      let i = c.findIndex(p => p[0] >= t);
      if (i <= 0) return { t: c[Math.max(i, 0)][0], T: c[Math.max(i, 0)][1], P: c[Math.max(i, 0)][2] };
      const a = c[i - 1], b = c[i], f = b[0] > a[0] ? (t - a[0]) / (b[0] - a[0]) : 1, T = a[1] + (b[1] - a[1]) * f;
      return { t, T, P: a[2] + ramp(a[1], T, t - a[0]) };
    };
    const move = ev => {
      const b = svg.getBoundingClientRect(), k = b.width / G.W, x = (ev.clientX - b.left) / k;
      const t = Math.max(G.x0, Math.min(G.x1, G.xl + (x - G.ML) / (G.W - G.ML - G.MR) * (G.xh - G.xl)));
      const p = at(t), X = G.X(p.t);
      cross.setAttribute("visibility", "visible");
      cross.querySelector("line").setAttribute("x1", X); cross.querySelector("line").setAttribute("x2", X);
      const cT = cross.querySelector(".pzhT"), cP = cross.querySelector(".pzhP");
      cT.setAttribute("cx", X); cT.setAttribute("cy", G.Y1(p.T)); cP.setAttribute("cx", X); cP.setAttribute("cy", G.Y2(p.P));
      tip.innerHTML = `<div class="t">minute ${fx(p.t, 1)}</div>
        <div class="trow"><span>core</span><b>${fx(p.T, 1)} °C</b></div>
        <div class="trow"><span>PU so far</span><b>${fPU(p.P)}</b></div>
        <div class="trow"><span>rate</span><b>${fPU(rate(p.T))} PU/min</b></div>`;
      tip.hidden = false;
      const w = wrap.getBoundingClientRect(), left = b.left - w.left + X * k;
      tip.style.left = Math.max(tip.offsetWidth / 2 + 2, Math.min(w.width - tip.offsetWidth / 2 - 2, left + (left > w.width / 2 ? -tip.offsetWidth / 2 - 12 : tip.offsetWidth / 2 + 12))) + "px";
      tip.style.top = "8px";
    };
    const area = svg.querySelector(".hitarea");
    area.onmousemove = move; area.onclick = move;
    area.onmouseleave = () => { tip.hidden = true; cross.setAttribute("visibility", "hidden"); };
  }

  // ───────────────────────────────────────── save, apply to a hiire step
  function current() {
    return { mode: S.mode, phases: S.phases, readings: S.readings, source: S.source, model: M };
  }

  function saveBox() {
    if (!R || R.run.pu == null) { alert("Nothing to save yet: no phase or reading gives PU."); return; }
    const box = $("pzSaveBox"), edit = rec && MINE(rec.created_by);   // another's run: saved as a new one
    box.innerHTML = `<div class="mform"><div class="mgroups">
        <div class="mgroup"><label>Name<input class="txt" id="pzSName" maxlength="80" value="${esc(rec ? rec.name : "")}" placeholder="e.g. 720 ml in the pot, 65 °C"></label></div>
        <div class="mgroup"><label>Date &amp; time<input type="datetime-local" id="pzSTs" value="${localInput(rec ? rec.ts : Date.now() / 1000)}"></label></div></div>
        <label class="notes">Note<textarea id="pzSNote" rows="2">${esc(rec ? rec.note : "")}</textarea></label>
        <div class="btns"><button id="pzSGo" class="go">${edit ? "Save" : "Save run"}</button>${edit ? '<button id="pzSNew">Save as new run</button>' : ""}
          <button id="pzSX">Cancel</button>${edit ? '<button id="pzSDel" class="stop">Delete run</button>' : ""}</div></div>`;
    const body = () => ({ kind: "pasteurisation", name: $("pzSName").value, ts: new Date($("pzSTs").value).getTime() / 1000 || Date.now() / 1000,
                          note: $("pzSNote").value, data: current() });
    const done = async r => { rec = { id: r.id, name: r.name, ts: r.ts, note: r.note, created_by: r.created_by }; box.innerHTML = ""; await view(); };
    $("pzSGo").onclick = async () => {
      try { await done(edit ? await api("PUT", `/api/lab/records/${rec.id}`, body()) : await api("POST", "/api/lab/records", body())); } catch (e) { fail(e); }
    };
    if ($("pzSNew")) $("pzSNew").onclick = async () => { try { await done(await api("POST", "/api/lab/records", body())); } catch (e) { fail(e); } };
    if ($("pzSDel")) $("pzSDel").onclick = async () => {
      if (!confirm(`Delete the run "${rec.name || "unnamed"}"?`)) return;
      try { await api("DELETE", `/api/lab/records/${rec.id}`); rec = null; await view(); } catch (e) { fail(e); }
    };
    $("pzSX").onclick = () => { box.innerHTML = ""; };
    $("pzSName").focus();
  }

  async function apply() {
    if (!R || R.run.pu == null) { alert("No PU yet: enter the phases or the readings."); return; }
    const run = R.clean, d = { ...(link.data || {}), step: "hiire", pu: run };
    if (run.result.peak != null) d.temp_c = +run.result.peak.toFixed(1);
    const holds = S.mode === "phases" ? (R.run.rows || []).filter(x => x.hold > 0 && x.pu != null).reduce((a, x) => a + x.hold, 0) : 0;
    if (holds) d.hold_min = +holds.toFixed(1);
    const body = { ts: link.ts || Date.now() / 1000, kind: "step", data: d, note: link.note || "" };
    try {
      if (link.event) await api("PUT", `/api/batches/${link.batch}/events/${link.event}`, body);
      else await api("POST", `/api/batches/${link.batch}/events`, body);
    } catch (e) { fail(e); return; }
    const back = link.back || `batches/${link.batch}`;
    sessionStorage.removeItem(LINK); link = null;
    location.hash = back;
  }

  // ───────────────────────────────────────── saved runs, model, table
  async function runsList() {
    runs = await api("GET", "/api/lab/records?kind=pasteurisation");
    const box = $("pzRuns");
    if (!runs.length) {
      box.innerHTML = `<p class="hint">Runs without a batch are kept here (Save run …). A batch's run goes into its pasteurisation step:
        Batches → the batch → Stages → after pressing → Pasteurisation → Calculate PU …</p>`;
      return;
    }
    box.innerHTML = `<div class="tablewrap"><table class="list mtable">
      <thead><tr><th>Date</th><th>Name</th><th>Kind</th><th>Peak [°C]</th><th>PU</th><th>Minutes</th><th class="wide">Note</th></tr></thead>
      <tbody>${runs.map(r => { const s = r.summary; return `<tr data-id="${r.id}"${rec && rec.id === r.id ? ' class="sel"' : ""}>
        <td>${fmtDate(r.ts)}</td><td class="nm"><b>${esc(r.name || "–")}</b>${r.batch ? ` <span class="sub">${esc(r.batch)}</span>` : ""}</td>
        <td>${s.mode === "readings" ? "measured" : "plan"}</td><td>${f1(s.peak)}</td>
        <td>${s.pu == null ? "–" : `${fPU(s.pu)} ${s.reached ? "✓" : "✗"}`}</td><td>${s.minutes == null ? "–" : fx(s.minutes, 1)}</td>
        <td class="nm wide">${esc(r.note || "")}</td></tr>`; }).join("")}</tbody></table></div>
      <p class="hint">Click a run to load it. ✓ / ✗: target reached with the model of that time.</p>`;
    box.querySelectorAll("tr[data-id]").forEach(tr => tr.onclick = async () => {
      try {
        const r = await api("GET", `/api/lab/records/${tr.dataset.id}`), d = r.data;
        Object.assign(S, { mode: d.mode, phases: d.phases || [], readings: d.readings || [], source: d.source || null });
        rec = { id: r.id, name: r.name, ts: r.ts, note: r.note, created_by: r.created_by };
        keep(); await view();
        window.scrollTo({ top: 0, behavior: "smooth" });
      } catch (e) { fail(e); }
    });
  }

  function model() {
    const box = $("pzModel"), D = M.defaults;
    const rows = [["t_ref", "t_ref: minutes for 1 PU at T_ref", 0.0001], ["t_ref_c", "T_ref [°C]", 0.1], ["z", "z [°C]: ten times per z", 0.0001],
                  ["target_pu", "Target [PU]", 1], ["lower_c", "Lower bound [°C]", 0.5]];
    const changed = rows.some(([k]) => Math.abs(M[k] - D[k]) > 1e-9);
    box.innerHTML = `<details class="bset"${changed ? " open" : ""}><summary>Constants · ${fx(M.t_ref, 4)} min per PU at ${f1(M.t_ref_c)} °C,
        z ${fx(M.z, 2)} °C, target ${fx(M.target_pu, 0)} PU, from ${f1(M.lower_c)} °C${changed ? " · changed" : ""}</summary>
        <div class="mgroup"><div class="pzgrid">${rows.map(([k, l, st]) => `<label>${l}<input type="number" step="${st}" data-m="${k}" value="${M[k]}" placeholder="${D[k]}"${CAN("write") ? "" : " disabled"}></label>`).join("")}</div></div>
        <div class="btns need-write"><button id="pzMSave" class="go">Save</button><button id="pzMDef">Defaults</button></div>
        <p class="hint">The defaults (t_ref ${D.t_ref} min, T_ref ${D.t_ref_c} °C, z ${D.z} °C) reproduce the PU table of brewsake.org.
          Rule of thumb: ${fx(D.z, 1)} °C more = ten times the PU per minute; 1 °C more ≈ ${fx(10 ** (1 / M.z), 2)} times.
          A change applies to every calculation here; saved runs keep the constants they were made with.</p></details>
      <details class="bset"><summary>Table ${TABLE_LO}–${TABLE_HI} °C: minutes per PU, PU per minute</summary>
        <div class="tablewrap"><table class="list mtable pztab"><thead><tr><th>°C</th><th>min per PU</th><th>PU per min</th><th>°C</th><th>min per PU</th><th>PU per min</th></tr></thead>
        <tbody>${pairs(R ? R.table : [])}</tbody></table></div></details>`;
    $("pzMSave").onclick = async () => {
      const body = {};
      box.querySelectorAll("[data-m]").forEach(el => { body[el.dataset.m] = num(el.value); });
      try { M = await api("PUT", "/api/lab/pasteur/model", body); await view(); } catch (e) { fail(e); }
    };
    $("pzMDef").onclick = async () => {
      if (!confirm("Back to the default constants?")) return;
      try { M = await api("PUT", "/api/lab/pasteur/model", { reset: true }); await view(); } catch (e) { fail(e); }
    };
  }
  const TABLE_LO = 50, TABLE_HI = 70;
  function pairs(t) {
    if (!t.length) return "";
    const h = Math.ceil(t.length / 2), cell = r => r ? `<td><b>${r.t}</b></td><td>${fx(r.min_per_pu, r.min_per_pu < 1 ? 3 : r.min_per_pu < 10 ? 2 : 1)}</td>
      <td>${fx(r.pu_per_min, r.pu_per_min < 1 ? 3 : r.pu_per_min < 10 ? 2 : 1)}</td>` : "<td></td><td></td><td></td>";
    return t.slice(0, h).map((r, i) => `<tr>${cell(r)}${cell(t[h + i])}</tr>`).join("");
  }

  document.addEventListener("viewshown", e => { if (e.detail.view === "pasteur") view().catch(fail); });
  let rz = null;
  window.addEventListener("resize", () => {
    clearTimeout(rz);
    rz = setTimeout(() => { if (!vp.hidden && R && R.run.pu != null) results(); }, 150);
  });

  // a hiire step asks for its PU (brewing.js, form of a step after pressing)
  window.pasteurLink = l => { sessionStorage.setItem(LINK, JSON.stringify(l)); location.hash = "pasteur"; };
})();
