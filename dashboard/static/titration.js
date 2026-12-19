"use strict";
// Titration (sake/titration.py, lab_api.py): acidity (san-do) and amino acidity with 0.1 mol/L NaOH; the NaOH's
// factor F against KHP per NaOH lot, the ethanol blank per ethanol lot; reagents as inventory lots (chemicals),
// what is used booked from them. A measurement or analysis of a batch opens it with "Titrate …" and takes the
// result back. Views: #titration, #titration/<id> (a record).
(() => {
  const { $, esc, fx, api, fail, fmtDate } = window.brewingKit;
  const vt = $("view-titration");
  const LINK = "fmcff_titr_link";     // a measurement / analysis waiting for its acids (this tab)
  const HELP = "Acidity (san-do) and amino acidity (amino-san-do) by titration with 0.1 mol/L NaOH: two titrations of each "
    + "(duplicate). Acidity: the sample to pH 7 with bromothymol blue (BTB). Amino acidity: a new sample neutralised with "
    + "phenolphthalein, then ethanol (or neutral formalin: the official formol method) added and titrated again to the same pink. "
    + "The NaOH's real strength is its factor F, "
    + "found against potassium hydrogen phthalate (KHP) for each NaOH lot; the NaOH the ethanol alone takes is its blank, "
    + "found for each ethanol lot. A titration takes the newest F of its NaOH lot and the newest blank of its ethanol lot "
    + "up to its time (or values entered); the formol method needs no blank. With the inventory: NaOH, KHP, ethanol and formalin "
    + "are chemicals (type lab reagent), "
    + "picked per lot; what a record uses is booked from the lots (not as costs of a batch). The procedure and the constants are below.";
  const RATING = { ok: "uncritical", border: "borderline: run the comparison test", high: "too high: take another ethanol" };
  const KINDS = { titration: "Titration", naoh_factor: "NaOH factor", ethanol_blank: "Ethanol blank" };
  let D = null, batches = [], form = null, link = null, seq = 0;
  const num = v => { const s = String(v ?? "").trim().replace(",", "."); return s === "" || isNaN(+s) ? null : +s; };
  const f2 = v => v == null ? "–" : fx(v, 2);
  const sgn = (v, d) => v == null ? "–" : (v > 0 ? "+" : "") + fx(v, d);
  const localInput = ts => { const d = new Date(ts * 1000), p = n => String(n).padStart(2, "0");
    return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`; };
  const day = ts => ts ? fmtDate(ts).slice(0, 10) : "–";
  const ageDays = ts => Math.floor((Date.now() / 1000 - ts) / 86400);

  // ───────────────────────────────────────── lots of the chemicals
  const ROLE = { naoh: /naoh|hydroxid|natronlauge|lauge/i, khp: /khp|phthal/i, etoh: /ethanol|spirit|sprit|alkohol|alcohol/i,
                 formol: /formal|formaldehyd|formol|methanal/i };
  const lotOf = id => D.lots.find(l => l.lot === id);
  const lotName = id => { const l = lotOf(id); return l ? `${l.item}${l.code ? " · " + l.code : ""}` : null; };
  function lotLabel(l) {
    const st = l.blocked ? "blocked" : l.status === "expired" ? "expired" : l.status === "soon" ? `best before ${l.best_before}`
      : l.status === "empty" ? "empty" : l.status === "negative" ? "below 0" : "";
    return `${l.item}${l.code ? " · " + l.code : ""} (${fx(l.stock, l.unit === "L" || l.unit === "kg" ? 3 : 1)} ${l.unit}${st ? ", " + st : ""})`;
  }
  function lotSelect(id, role, value) {
    const L = D.lots.filter(l => !l.blocked || l.lot === value);
    const fit = L.filter(l => ROLE[role].test(l.item)), rest = L.filter(l => !ROLE[role].test(l.item));
    const opt = l => `<option value="${l.lot}"${l.lot === value ? " selected" : ""}>${esc(lotLabel(l))}</option>`;
    return `<select id="${id}"><option value="">— none (not booked) —</option>
      ${fit.length ? fit.map(opt).join("") : ""}${rest.length ? `<optgroup label="Other chemicals">${rest.map(opt).join("")}</optgroup>` : ""}</select>`;
  }
  // the lot used last for this role (newest record), else the first lot that fits by name and has stock
  function defLot(role) {
    const key = role === "khp" ? "khp_lot" : role + "_lot";
    for (const r of [...D.titrations, ...D.factors, ...D.blanks].sort((a, b) => b.ts - a.ts)) {
      const v = r.summary[key] ?? (r.data || {})[key];
      if (v && lotOf(v) && !lotOf(v).blocked) return v;
    }
    const l = D.lots.find(x => ROLE[role].test(x.item) && !x.blocked && x.stock > 0);
    return l ? l.lot : null;
  }

  // ───────────────────────────────────────── the view
  async function view(sub) {
    [D, batches] = await Promise.all([api("GET", "/api/lab/titration"), api("GET", "/api/batches")]);
    try { link = JSON.parse(sessionStorage.getItem(LINK) || "null"); } catch (e) { link = null; }
    const K = D.model, fNow = D.factors[0], bNow = D.blanks[0];
    const warnLots = D.lots.filter(l => l.reagent && l.stock > 0 && (l.status === "expired" || l.status === "soon" || l.low));
    const tile = (lbl, val, sub, cls) => `<div class="stat${cls ? " " + cls : ""}"><div class="lbl">${lbl}</div><div class="val">${val}</div><div class="sub">${sub}</div></div>`;
    const fOld = fNow && ageDays(fNow.ts) > K.f_age_days, fBad = fNow && fNow.summary.f != null && (fNow.summary.f < K.f_min || fNow.summary.f > K.f_max);
    vt.innerHTML = `<section class="card">
        <div class="card-head"><div class="htitle"><h2>Titration</h2><span class="help" data-tip="${esc(HELP)}">?</span></div>
          <div class="headbtns need-doc"><button id="tiNew" class="go">+ Titration</button><button id="tiNewF">+ NaOH factor</button><button id="tiNewB">+ Ethanol blank</button></div></div>
        <div class="stats">
          ${tile("NaOH factor F", fNow ? fx(fNow.summary.f, 4) : "–", fNow ? `${esc(fNow.summary.lot || "no lot")} · ${day(fNow.ts)}${fOld ? ` · ${ageDays(fNow.ts)} days old` : ""}`
            : "not standardised yet: F = 1", fOld || fBad || !fNow ? "warn" : "")}
          ${tile("Ethanol blank", bNow ? `${fx(bNow.summary.blank, 2)} ml` : "–", bNow ? `${esc(bNow.summary.lot || "no lot")} · ${RATING[bNow.summary.rating] || ""}`
            : "none yet: 0 is used", !bNow || bNow.summary.rating !== "ok" ? "warn" : "")}
          ${tile("Titrations", D.titrations.length, D.titrations[0] ? `last ${day(D.titrations[0].ts)}` : "none yet")}
          ${warnLots.length ? tile("Reagents", `${warnLots.length} to check`, warnLots.map(l => esc(`${l.item}${l.code ? " · " + l.code : ""}: ${l.status === "expired" ? "expired" : l.status === "soon" ? "best before " + l.best_before : "below the minimum"}`)).join("<br>"), "warn") : ""}
        </div>
        ${D.lots.length ? "" : `<p class="hint">No chemicals in the inventory: the titration works without, but books nothing. Add NaOH 0.1 mol/L (ml or L),
          KHP (g, with its purity), ethanol (ml or L, its % as pure substance) and, for the formol method, formaldehyde solution (ml)
          as Chemicals &amp; additives, type lab reagent.</p>`}
        <div id="tiForm"></div>
      </section>
      <section class="card"><div class="card-head"><h2>Titrations</h2></div><div id="tiList"></div></section>
      <section class="card"><div class="card-head"><h2>NaOH factor</h2></div><div id="tiFList"></div></section>
      <section class="card"><div class="card-head"><h2>Ethanol blank</h2></div><div id="tiBList"></div></section>
      <section class="card"><div class="card-head"><h2>Procedure &amp; constants</h2></div>${procedure()}<div id="tiModel"></div></section>`;
    $("tiNew").onclick = () => open({ kind: "titration" });
    $("tiNewF").onclick = () => open({ kind: "naoh_factor" });
    $("tiNewB").onclick = () => open({ kind: "ethanol_blank" });
    lists(); model();
    if (link && !link.taken) {                               // from a measurement / analysis
      link.taken = true; sessionStorage.setItem(LINK, JSON.stringify(link));
      if (link.lab_id && D.titrations.some(r => r.id === link.lab_id)) await openId(link.lab_id);
      else open({ kind: "titration", ts: link.ts, batch_id: link.batch, name: "",
                  data: { smv: link.smv, abv: link.abv, sample: link.sample } });
    } else if (link) {
      open(form && form.kind === "titration" ? form : { kind: "titration", ts: link.ts, batch_id: link.batch,
           data: { smv: link.smv, abv: link.abv, sample: link.sample } });
    } else if (sub && +sub > 0) await openId(+sub);
    else if (form) open(form);
  }

  async function openId(id) {
    try { const r = await api("GET", `/api/lab/records/${id}`); open({ id: r.id, kind: r.kind, ts: r.ts, batch_id: r.batch_id, name: r.name, note: r.note, data: r.data,
                                                                    created_by: r.created_by }); }
    catch (e) { fail(e); }
  }

  function lists() {
    const chk = cs => cs && cs.length ? `<span class="tiwarn" title="${esc(cs.join("\n"))}">⚠ ${cs.length}</span>` : "";
    const T = D.titrations;
    $("tiList").innerHTML = T.length ? `<div class="tablewrap"><table class="list mtable">
      <thead><tr><th>Time</th><th>Batch</th><th>Sample</th><th>San-do</th><th>Amino</th><th class="wide">Amakara</th><th class="wide">F</th><th class="wide">Blank [ml]</th><th>Checks</th></tr></thead>
      <tbody>${T.map(r => { const s = r.summary; return `<tr data-id="${r.id}"><td>${fmtDate(r.ts)}</td>
        <td class="nm">${r.batch ? esc(r.batch) : "–"}</td><td class="nm">${esc(s.sample || "–")}</td>
        <td><b>${f2(s.san_do)}</b></td><td><b>${f2(s.amino)}</b>${s.method === "formol" && s.amino != null ? ' <span class="sub">formol</span>' : ""}</td><td class="wide">${sgn(s.amakara, 2)}</td>
        <td class="wide">${s.f == null ? "–" : fx(s.f, 4)}${s.f_source === "nominal" ? "*" : ""}</td><td class="wide">${s.amino == null ? "–" : f2(s.blank)}</td>
        <td>${chk(s.checks)}</td></tr>`; }).join("")}</tbody></table></div>
      ${T.some(r => r.summary.f_source === "nominal") ? '<p class="hint">* F = 1: no standardisation of the NaOH at that time.</p>' : ""}`
      : '<p class="hint">No titration yet. + Titration, or "Titrate …" in a measurement or a sake analysis of a batch.</p>';
    const F = D.factors;
    $("tiFList").innerHTML = F.length ? `<div class="tablewrap"><table class="list mtable">
      <thead><tr><th>Date</th><th>NaOH</th><th>F</th><th>Weighings</th><th>Spread</th><th>Checks</th><th class="wide">Note</th></tr></thead>
      <tbody>${F.map(r => { const s = r.summary; return `<tr data-id="${r.id}"><td>${fmtDate(r.ts)}</td><td class="nm">${esc(s.lot || "–")}</td>
        <td><b>${s.f == null ? "–" : fx(s.f, 4)}</b></td><td>${s.n}</td><td>${s.spread_pct == null ? "–" : fx(s.spread_pct, 2) + " %"}</td>
        <td>${chk(s.checks)}</td><td class="nm wide">${esc(r.note || "")}</td></tr>`; }).join("")}</tbody></table></div>`
      : '<p class="hint">Not standardised yet: the titrations use F = 1. Standardise each new NaOH lot (+ NaOH factor).</p>';
    const B = D.blanks;
    $("tiBList").innerHTML = B.length ? `<div class="tablewrap"><table class="list mtable">
      <thead><tr><th>Date</th><th>Ethanol</th><th>Blank [ml]</th><th>Rating</th><th class="wide">Comparison</th><th class="wide">Note</th></tr></thead>
      <tbody>${B.map(r => { const s = r.summary, cp = s.compare || {}; return `<tr data-id="${r.id}"><td>${fmtDate(r.ts)}</td>
        <td class="nm">${esc(s.lot || "–")}${s.etoh_pct ? ` <span class="sub">${fx(s.etoh_pct, 1)} %</span>` : ""}</td>
        <td><b>${f2(s.blank)}</b></td><td class="${s.rating === "ok" ? "okc" : "warnc"}">${RATING[s.rating] || "–"}</td>
        <td class="wide">${cp.diff == null ? "–" : `${sgn(cp.diff, 2)} ${cp.ok ? "✓ usable" : "✗ take pure ethanol"}`}</td>
        <td class="nm wide">${esc(r.note || "")}</td></tr>`; }).join("")}</tbody></table></div>`
      : '<p class="hint">No blank yet: the amino titrations use 0. Determine it for each new ethanol lot (+ Ethanol blank).</p>';
    vt.querySelectorAll("#tiList tr[data-id], #tiFList tr[data-id], #tiBList tr[data-id]").forEach(tr => tr.onclick = () => openId(+tr.dataset.id));
  }

  // ───────────────────────────────────────── forms
  function open(rec) {
    form = rec;
    const box = $("tiForm"), d = rec.data || {}, isNew = rec.id == null, K = D.model;
    const v = x => x == null ? "" : x;
    const inp = (id, lbl, val, ph, step = "0.01") => `<label>${lbl}<input type="number" step="${step}" id="${id}" value="${v(val)}" placeholder="${ph ?? ""}"></label>`;
    let body = "";
    if (rec.kind === "titration") {
      const meth = d.method || (isNew && D.titrations[0] ? D.titrations[0].summary.method : null) || "ethanol", fo = meth === "formol";
      const lotOr = (key, role) => key in d ? d[key] : isNew ? defLot(role) : null;
      const bsel = `<select id="tfBatch"><option value="">— no batch —</option>${batches.filter(b => b.status !== "planned" || b.id === rec.batch_id)
        .map(b => `<option value="${b.id}"${b.id === rec.batch_id ? " selected" : ""}>${esc(b.name)}</option>`).join("")}</select>`;
      body = `<div class="mgroups">
        <div class="mgroup"><h3>Sample</h3>
          <label>Date &amp; time<input type="datetime-local" id="tfTs" value="${localInput(rec.ts || Date.now() / 1000)}"></label>
          <label>Batch${link ? ` <span class="sub">(${esc(link.name)})</span>` : ""}${link ? `<input type="hidden" id="tfBatch" value="${link.batch}">` : bsel}</label>
          <label>Sample / stage<input class="txt" id="tfSample" maxlength="80" value="${esc(v(d.sample))}" placeholder="e.g. Moromi day 12, Genshu"></label>
          <div class="pzgrid">${inp("tfSmv", "SMV (optional)", d.smv, "", "0.5")}${inp("tfAbv", "ABV [%] (optional)", d.abv, K.abv, "0.1")}</div>
          ${inp("tfV", "Sample [ml]", d.sample_ml, K.sample_ml, "0.1")}
        </div>
        <div class="mgroup"><h3>Acidity <span class="sub">BTB to pH 7</span></h3>
          <div class="pzgrid">${inp("tfB1", "b1 [ml NaOH]", d.b1)}${inp("tfB2", "b2 [ml NaOH]", d.b2)}</div>
          <h3>Amino acidity <span class="sub">phenolphthalein + ${fo ? "neutral formalin" : "ethanol"}</span></h3>
          <div class="ivfilter timeth">${[["ethanol", "Ethanol"], ["formol", "Formol"]].map(([m, l]) =>
            `<button type="button" class="chip${meth === m ? " on" : ""}" data-meth="${m}">${l}</button>`).join("")}</div>
          <div class="pzgrid">${inp("tfPre", "Pre-neutralised [ml]", d.pre_ml, "optional")}${fo
              ? inp("tfFo", "Formalin [ml]", d.formol_ml, K.formol_ml, "0.5") : inp("tfEt", "Ethanol [ml]", d.etoh_ml, K.etoh_ml, "1")}
            ${inp("tfA1", "a1 [ml NaOH]", d.a1)}${inp("tfA2", "a2 [ml NaOH]", d.a2)}</div>
        </div>
        <div class="mgroup"><h3>Reagents</h3>
          <label>NaOH lot${lotSelect("tfNaoh", "naoh", isNew ? defLot("naoh") : d.naoh_lot)}</label>
          ${fo ? `<label>Formalin lot${lotSelect("tfFol", "formol", lotOr("formol_lot", "formol"))}</label>`
               : `<label>Ethanol lot${lotSelect("tfEtoh", "etoh", lotOr("etoh_lot", "etoh"))}</label>`}
          <div class="pzgrid">${inp("tfF", "F entered", d.f, "from the lot", "0.0001")}${inp("tfBl", "Blank entered [ml]", d.blank, fo ? "0 (none)" : "from the lot")}</div>
          <div class="sub">Entered values win over the records; leave empty normally.</div>
        </div></div>`;
    } else if (rec.kind === "naoh_factor") {
      const rows = (d.rows && d.rows.length ? d.rows : [{}, {}, {}]);
      body = `<div class="mgroups">
        <div class="mgroup"><h3>NaOH factor</h3>
          <label>Date &amp; time<input type="datetime-local" id="tfTs" value="${localInput(rec.ts || Date.now() / 1000)}"></label>
          <label>NaOH lot${lotSelect("tfNaoh", "naoh", isNew ? defLot("naoh") : d.naoh_lot)}</label>
          <label>Or a label<input class="txt" id="tfLabel" maxlength="60" value="${esc(v(d.label))}" placeholder="without inventory: bottle / batch of NaOH"></label>
          <label>KHP lot${lotSelect("tfKhp", "khp", isNew ? defLot("khp") : d.khp_lot)}</label>
          <div class="pzgrid">${inp("tfPur", "KHP purity [%]", d.purity, "", "0.01")}${inp("tfBur", "Burette [ml]", d.burette_ml, K.burette_ml, "1")}</div>
          <div class="sub" id="tfAim"></div>
        </div>
        <div class="mgroup"><h3>Weighings <span class="sub">same day, 2–3</span></h3>
          <table class="list tirows"><thead><tr><th>KHP [mg]</th><th>NaOH [ml]</th><th>F</th><th>Dev.</th></tr></thead>
          <tbody>${rows.map((r, i) => `<tr><td><input type="number" step="1" data-mg="${i}" value="${v(r.mg)}"></td>
            <td><input type="number" step="0.01" data-ml="${i}" value="${v(r.ml)}"></td><td data-f="${i}">–</td><td data-dev="${i}">–</td></tr>`).join("")}</tbody></table>
          <button type="button" id="tfMoreRow">+ Weighing</button>
        </div></div>`;
    } else {
      const rows = (d.rows && d.rows.length ? d.rows : [null, null]), cp = d.compare || {};
      body = `<div class="mgroups">
        <div class="mgroup"><h3>Ethanol blank</h3>
          <label>Date &amp; time<input type="datetime-local" id="tfTs" value="${localInput(rec.ts || Date.now() / 1000)}"></label>
          <label>Ethanol lot${lotSelect("tfEtoh", "etoh", isNew ? defLot("etoh") : d.etoh_lot)}</label>
          <label>Or a label<input class="txt" id="tfLabel" maxlength="60" value="${esc(v(d.label))}" placeholder="without inventory: product / bottle"></label>
          <div class="pzgrid">${inp("tfPct", "Ethanol [% vol]", d.etoh_pct, "", "0.1")}${inp("tfEt", "Ethanol [ml]", d.etoh_ml, K.etoh_ml, "1")}
            ${inp("tfW", "Water [ml]", d.water_ml, K.sample_ml, "1")}</div>
          <label>NaOH lot${lotSelect("tfNaoh", "naoh", isNew ? defLot("naoh") : d.naoh_lot)}</label>
        </div>
        <div class="mgroup"><h3>Blank <span class="sub">ml NaOH after the ethanol</span></h3>
          <div class="pzgrid" id="tfRows">${rows.map((x, i) => inp(`tfR${i}`, `Titration ${i + 1} [ml]`, x)).join("")}</div>
          <button type="button" id="tfMoreRow">+ Titration</button>
          <h3>Comparison test <span class="sub">optional</span></h3>
          <div class="sub">One sake sample, amino acidity with a reference (pure ethanol, or the formol method) and with this ethanol:
            within ${fx(K.compare_tol, 2)} the ethanol is usable.</div>
          <div class="pzgrid">${inp("tfCp", "Amino, reference", cp.pure)}${inp("tfCl", "Amino, this ethanol", cp.lot)}</div>
        </div></div>`;
    }
    box.innerHTML = `<div class="mform tiform">
      ${link && rec.kind === "titration" ? `<div class="pzlink">For the ${esc(link.what)} of <b>${esc(link.name)}</b> (${link.event ? fmtDate(link.ts) : "new"}):
        save, and the acids go into it. <span class="btns"><button id="tfUnlink">Back without</button></span></div>` : ""}
      <h3 class="tihead">${isNew ? "New" : ""} ${KINDS[rec.kind]}${isNew ? "" : " · " + fmtDate(rec.ts)}</h3>
      ${body}
      <div id="tfOut"></div>
      <label class="notes">Note<textarea id="tfNote" rows="2">${esc(rec.note || "")}</textarea></label>
      <div class="btns"><button id="tfSave" class="go">${link && rec.kind === "titration" ? "Save and apply" : "Save"}</button><button id="tfCancel">Cancel</button>
        ${isNew ? "" : '<button id="tfDel" class="stop">Delete</button>'}</div></div>`;
    box.querySelectorAll("input, select, textarea").forEach(el => el.addEventListener("input", calc));
    box.querySelectorAll("select").forEach(el => el.addEventListener("change", calc));
    if ($("tfMoreRow")) $("tfMoreRow").onclick = () => {
      form = { ...rec, ts: tsOf(), note: $("tfNote").value, data: read(rec.kind) };
      form.data.rows = [...(form.data.rows || []), rec.kind === "naoh_factor" ? {} : null];
      open(form);
    };
    vt.querySelectorAll("[data-meth]").forEach(b => b.onclick = () => {     // ethanol ↔ formol: the form again, inputs kept
      const data = read("titration");
      if (data.method === b.dataset.meth) return;
      data.method = b.dataset.meth;
      if (data.method === "formol") data.formol_lot = defLot("formol"); else data.etoh_lot = defLot("etoh");
      form = { ...rec, ts: tsOf(), note: $("tfNote").value, batch_id: sel("tfBatch") ?? rec.batch_id, data };
      open(form);
    });
    $("tfCancel").onclick = () => { form = null; box.innerHTML = ""; };
    if ($("tfUnlink")) $("tfUnlink").onclick = () => { const back = link.back; sessionStorage.removeItem(LINK); link = null; form = null; location.hash = back; };
    $("tfSave").onclick = () => save(rec);
    if ($("tfDel")) $("tfDel").onclick = async () => {
      if (!confirm(`Delete this ${KINDS[rec.kind].toLowerCase()}? What it booked from the lots goes back.`)) return;
      try { await api("DELETE", `/api/lab/records/${rec.id}`); form = null; await view(); } catch (e) { fail(e); }
    };
    calc();
    if (!isNew) lockForm(box, rec.created_by, "record");
    box.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  const tsOf = () => { const t = new Date($("tfTs").value).getTime() / 1000; return isNaN(t) ? null : t; };
  const sel = id => $(id) && $(id).value ? +$(id).value : null;
  function read(kind) {
    const n = id => $(id) ? num($(id).value) : null;
    if (kind === "titration") {
      const m = (vt.querySelector("[data-meth].on") || {}).dataset?.meth || "ethanol";
      return { sample: $("tfSample").value, smv: n("tfSmv"), abv: n("tfAbv"), sample_ml: n("tfV"), method: m,
        b1: n("tfB1"), b2: n("tfB2"), pre_ml: n("tfPre"), a1: n("tfA1"), a2: n("tfA2"), naoh_lot: sel("tfNaoh"), f: n("tfF"), blank: n("tfBl"),
        ...(m === "formol" ? { formol_ml: n("tfFo"), formol_lot: sel("tfFol") } : { etoh_ml: n("tfEt"), etoh_lot: sel("tfEtoh") }) };
    }
    if (kind === "naoh_factor") return { naoh_lot: sel("tfNaoh"), khp_lot: sel("tfKhp"), label: $("tfLabel").value,
      purity: n("tfPur"), burette_ml: n("tfBur"),
      rows: [...vt.querySelectorAll("[data-mg]")].map(el => ({ mg: num(el.value), ml: num(vt.querySelector(`[data-ml="${el.dataset.mg}"]`).value) })) };
    return { etoh_lot: sel("tfEtoh"), naoh_lot: sel("tfNaoh"), label: $("tfLabel").value, etoh_pct: n("tfPct"), etoh_ml: n("tfEt"),
      water_ml: n("tfW"), rows: [...vt.querySelectorAll("#tfRows input")].map(el => num(el.value)),
      compare: { pure: n("tfCp"), lot: n("tfCl") } };
  }

  async function calc() {
    if (!form) return;
    const my = ++seq, kind = form.kind;
    let r;
    try { r = await api("POST", "/api/lab/titration/calc", { kind, ts: tsOf() || Date.now() / 1000, data: read(kind) }); } catch (e) { return; }
    if (my !== seq || !$("tfOut")) return;
    const K = D.model, out = $("tfOut");
    const tile = (lbl, val, sub, cls) => `<div class="stat${cls ? " " + cls : ""}"><div class="lbl">${lbl}</div><div class="val">${val}</div><div class="sub">${sub}</div></div>`;
    const checks = cs => cs && cs.length ? `<ul class="tichecks">${cs.map(c => `<li>⚠ ${esc(c)}</li>`).join("")}</ul>` : '<p class="sub okc">✓ no remarks</p>';
    if (kind === "titration") {
      const src = (s, rid) => s === "record" ? `from the record of ${day((D.factors.concat(D.blanks).find(x => x.id === rid) || {}).ts)}` : s === "entered" ? "entered" : s === "nominal" ? "nominal" : "none";
      out.innerHTML = `<div class="stats tistats">
        ${tile("Acidity (san-do)", f2(r.san_do), r.san_do == null ? "enter b1 / b2" : `${fx(r.mmol_l, 1)} mmol/L · succinic ${fx(r.succinic_g_l, 3)} g/L · lactic ${fx(r.lactic_g_l, 3)} g/L`)}
        ${tile("Amino acidity", f2(r.amino), r.amino == null ? "enter a1 / a2" : `glycine ${fx(r.glycine_g_l, 3)} g/L · α-amino-N ${fx(r.alpha_n_mg_l, 0)} mg/L`)}
        ${tile("Amakara index", sgn(r.amakara, 2), r.amakara == null ? "needs the SMV and the acidity" : r.amakara < 0 ? "dry side" : "sweet side")}
        ${r.method === "formol" ? tile("Method", "Formol", `${fx(r.formol_ml, 1)} ml neutral formalin per titration · no blank, no ethanol`)
          : tile("Ethanol at the end", r.etoh_final == null ? "–" : fx(r.etoh_final, 1) + " %", `target ${fx(K.etoh_min, 0)}–${fx(K.etoh_max, 0)} % · ethanol ${r.etoh_pct ? fx(r.etoh_pct, 1) + " %" : "–"}`,
          r.etoh_final != null && (r.etoh_final < K.etoh_min || r.etoh_final > K.etoh_max) ? "warn" : "")}
      </div>
      <p class="tiused">F ${fx(r.f, 4)} (${src(r.f_source, r.f_record)}) · blank ${f2(r.blank)} ml (${src(r.blank_source, r.blank_record)}) ·
        NaOH used ${fx(r.naoh_ml, 2)} ml${r.etoh_used_ml ? ` · ethanol ${fx(r.etoh_used_ml, 0)} ml` : ""}${r.formol_used_ml
          ? ` · neutral formalin ${fx(r.formol_used_ml, 1)} ml (stock ${fx(r.formol_stock_ml, 1)} ml)` : ""}</p>${checks(r.checks)}`;
    } else if (kind === "naoh_factor") {
      vt.querySelectorAll("[data-f]").forEach(td => { const x = r.rows[+td.dataset.f]; td.textContent = x && x.f != null ? fx(x.f, 4) : "–"; });
      vt.querySelectorAll("[data-dev]").forEach(td => { const x = r.rows[+td.dataset.dev]; td.textContent = x && x.dev_pct != null ? sgn(x.dev_pct, 2) + " %" : "–"; });
      $("tfAim").innerHTML = `Weigh about <b>${fx(r.khp_mg_aim, 0)} mg</b> KHP (85 % of the burette). Purity ${fx(r.purity, 2)} %${sel("tfKhp") && lotOf(sel("tfKhp")) && lotOf(sel("tfKhp")).purity ? " (from the item)" : ""}.`;
      out.innerHTML = `<div class="stats tistats">
        ${tile("F", r.f == null ? "–" : fx(r.f, 4), `${r.n} weighing${r.n === 1 ? "" : "s"}`, r.f != null && (r.f < K.f_min || r.f > K.f_max) ? "warn" : "")}
        ${tile("Spread", r.spread_pct == null ? "–" : fx(r.spread_pct, 2) + " %", `target below ${fx(K.spread_pct, 1)} %`, r.spread_pct > K.spread_pct ? "warn" : "")}
        ${tile("Used", `${fx(r.naoh_ml, 2)} ml`, `NaOH · ${fx(r.khp_mg, 0)} mg KHP`)}</div>${checks(r.checks)}`;
    } else {
      out.innerHTML = `<div class="stats tistats">
        ${tile("Blank", r.blank == null ? "–" : `${f2(r.blank)} ml`, `${r.n} titration${r.n === 1 ? "" : "s"}`, r.rating && r.rating !== "ok" ? "warn" : "")}
        ${tile("Rating", r.rating ? RATING[r.rating].split(":")[0] : "–", r.rating && r.rating !== "ok" ? RATING[r.rating].split(": ")[1] : `up to ${fx(K.blank_ok, 2)} ml uncritical`, r.rating && r.rating !== "ok" ? "warn" : "")}
        ${tile("Comparison", r.compare.diff == null ? "–" : sgn(r.compare.diff, 2), r.compare.diff == null ? "optional" : r.compare.ok ? "✓ the ethanol is usable" : "✗ take pure ethanol", r.compare.ok === false ? "warn" : "")}
        ${tile("Used", `${fx(r.etoh_used_ml, 0)} ml`, `ethanol (${fx(r.etoh_pct, 1)} %) · ${fx(r.naoh_ml, 2)} ml NaOH`)}</div>`;
    }
  }

  async function save(rec) {
    const ts = tsOf();
    if (ts == null) { alert("Pick a date and time."); return; }
    const data = read(rec.kind), linked = link && rec.kind === "titration";
    const bid = rec.kind === "titration" ? (linked ? link.batch : sel("tfBatch")) : null;
    const body = { kind: rec.kind, ts, data, note: $("tfNote").value, batch_id: bid };
    let r;
    try {
      r = rec.id == null ? await api("POST", "/api/lab/records", body) : await api("PUT", `/api/lab/records/${rec.id}`, body);
    } catch (e) { fail(e); return; }
    if (r.low && r.low.length) alert("Below zero now: " + r.low.map(x => `${x.name} ${x.lot || ""} (${fx(x.stock, 3)} ${x.unit})`).join(", ")
      + ". Book the delivery or a count in the inventory.");
    if (linked) {
      const res = r.data.result, ev = JSON.parse(JSON.stringify(link.body));
      ev.data = ev.data || {};
      for (const k of ["acid_ml", "amino_ml", "titr_sample_ml", "titr_naoh_n"]) delete ev.data[k];
      if (res.san_do != null) ev.data.acidity = +res.san_do.toFixed(3);
      if (res.amino != null) ev.data.amino = +res.amino.toFixed(3);
      ev.data.lab_id = r.id;
      try {
        if (link.event) await api("PUT", `/api/batches/${link.batch}/events/${link.event}`, ev);
        else await api("POST", `/api/batches/${link.batch}/events`, ev);
      } catch (e) { fail(e); return; }
      const back = link.back;
      sessionStorage.removeItem(LINK); link = null; form = null;
      location.hash = back;
      return;
    }
    form = null;
    await view();
  }

  // ───────────────────────────────────────── procedure and constants
  function procedure() {
    const K = D.model;
    return `<details class="bset"><summary>Procedure (house lab, without a pH electrode)</summary><div class="tiproc">
      <p>Two separate titrations with 0.1 mol/L NaOH on 10 ml of sample each, both as duplicates. The first titration of the amino
        acidity (neutralising to the phenolphthalein point) is <b>not</b> the acidity.</p>
      <h4>Reagents and tools</h4>
      <ul><li>NaOH 0.1 mol/L, best as a ready standard solution; tightly closed, protected from CO₂ (it takes it up and weakens).</li>
        <li>Phenolphthalein indicator (about 1 % in ethanol); bromothymol blue (BTB) solution 0.04–0.1 %; pH 7.00 buffer for the reference vial.</li>
        <li>Ethanol: officially 99.5 % p. a.; 96 % spirit or denatured ethanol only after the blank test.</li>
        <li>Or, for the formol method: formaldehyde solution (about 37 %), made into neutral formalin on the day.</li>
        <li>Potassium hydrogen phthalate (KHP) as primary standard, dried 1–2 h at 110–120 °C; distilled water low in CO₂ (boiled, cooled).</li>
        <li>10 ml volumetric pipette, burette (reading 0.02–0.05 ml), 100 ml flasks.</li></ul>
      <h4>A · NaOH factor F (each new NaOH lot, before a series)</h4>
      <ol><li>Weigh KHP to 1 mg so that about 85 % of the burette is used (≈ ${fx(Math.round(0.85 * K.burette_ml * D.khp_mg_ml / 10) * 10, 0)} mg for ${fx(K.burette_ml, 0)} ml).</li>
        <li>Dissolve in about 50 ml water low in CO₂, 2 drops phenolphthalein.</li>
        <li>Titrate to a faint pink that holds 30 s; note the ml.</li>
        <li>Two or three weighings the same day, within ${fx(K.spread_pct, 1)} % of each other. F = mg × purity / (${fx(D.khp_mg_ml, 2)} × ml).
          With a 0.01 g balance F is good to 1–2 % only: weigh more, use a larger burette.</li></ol>
      <h4>B · Sample</h4>
      <ol><li>Filter or centrifuge the sake or moromi.</li><li>Degas well (shake, stir, a little vacuum): dissolved CO₂ titrates as acid.</li><li>Bring to room temperature.</li></ol>
      <h4>C · Ethanol blank (each new ethanol lot)</h4>
      <ol><li>10 ml distilled water instead of the sample, 3–5 drops phenolphthalein, NaOH to a faint pink.</li>
        <li>Add ${fx(K.etoh_ml, 0)} ml ethanol and titrate again to faint pink: this second volume is the blank.</li>
        <li>Up to ${fx(K.blank_ok, 2)} ml uncritical; up to ${fx(K.blank_border, 2)} ml run the comparison test; above, take another ethanol.</li>
        <li>Comparison test (once, for spirit): the same sake with pure ethanol and with the spirit; amino acidities within ${fx(K.compare_tol, 2)}: the spirit is usable.</li></ol>
      <p class="sub">The official method knows no blank: it uses 99.5 % ethanol p. a. The correction mainly takes out traces of acid in spirit; with pure ethanol it is about zero.</p>
      <h4>D · Acidity (san-do)</h4>
      <ol><li>Pipette 10.0 ml sample, dilute to about 50 ml with water low in CO₂ (its own colour disturbs less).</li>
        <li>Reference vial: about 50 ml pH 7.00 buffer with the same number of BTB drops.</li>
        <li>5 drops BTB into the sample, titrate while swirling, drop by drop near the end, until the colour matches the vial. Fix the point once and titrate it the same way each time.</li>
        <li>Note b; a second sample the same way (within ${fx(K.tol_ml, 2)} ml).</li></ol>
      <p class="sub">San-do = mean b × F × ${fx(K.v_ref, 0)} / sample ml. Matching pH 7.00 ends about 0.05 san-do below the official end point pH 7.2: irrelevant between batches;
        to compare with label values set a correction (constants).</p>
      <h4>E · Amino acidity, ethanol method</h4>
      <ol><li>New sample of 10.0 ml, <b>not</b> diluted: else the ethanol at the end drops below the ~70 % needed.</li>
        <li>3–5 drops phenolphthalein; neutralise with NaOH to a faint pink (optionally note it: it only enters the ethanol concentration).</li>
        <li>Add ${fx(K.etoh_ml, 0)} ml ethanol: the solution turns colourless, a slight haze is normal.</li>
        <li>Titrate again to the same faint pink (holds 30 s); note a. Second sample the same way.</li></ol>
      <p class="sub">Amino = (mean a − blank) × F × ${fx(K.v_ref, 0)} / sample ml. The NRIB ethanol method is made to give the values of the formol titration;
        not for samples with a very unusual amino acid profile. Ethanol is flammable (no open flame); NaOH hurts the eyes (goggles).</p>
      <h4>F · Amino acidity, formol method (the official one)</h4>
      <ol><li>Neutral formalin, fresh on the day: formaldehyde solution and water 1 : 1 (officially 50 ml made up to 100 ml), a few drops
          phenolphthalein, NaOH until it just turns faint pink.</li>
        <li>10.0 ml sample, a few drops phenolphthalein, neutralise with NaOH to faint pink (pre-neutralisation, optionally noted).</li>
        <li>Add ${fx(K.formol_ml, 1)} ml neutral formalin: the formaldehyde binds the amino groups and sets their acid free, the pink goes.</li>
        <li>Titrate again to the same faint pink; note a. Second sample the same way.</li></ol>
      <p class="sub">Shorter: go on in the flask of the acidity (D) with a few drops of phenolphthalein, then as above; the end point is then a red violet.
        With a pH meter: neutralise to pH 8.2, add the formalin, titrate back to pH 8.2. Amino = (mean a − blank) × F × ${fx(K.v_ref, 0)} / sample ml,
        no blank (the formalin is neutral), no ethanol; the sample's ABV plays no part. Booked from the formalin lot: ${fx(K.formol_stock_pct, 0)} % of the
        neutral formalin (constants). Formaldehyde is toxic, can cause cancer and allergies: fume hood or good ventilation, gloves and goggles;
        the remains as hazardous waste, not down the drain.</p>
      <h4>Conversions</h4>
      <ul><li>Acidity 1.0 = 10 mmol/L titratable acid; as succinic acid × 0.590 g/L, as lactic acid × 0.901 g/L.</li>
        <li>Amino acidity 1.0 = 10 mmol/L amino groups; as glycine × 0.751 g/L; α-amino nitrogen × 140 mg/L.</li>
        <li>Amakara index (1974) = ${fx(K.ak_a, 0)} / (${fx(K.ak_b, 0)} + SMV) − ${fx(K.ak_c, 2)} × acidity − ${fx(K.ak_d, 2)}: below 0 drier, above sweeter.</li>
        <li>Ethanol at the end ≈ (sample × ABV + ethanol ml × ethanol %) / (sample + pre-neutralisation + ethanol ml), without contraction; target ${fx(K.etoh_min, 0)}–${fx(K.etoh_max, 0)} %.</li>
        <li>Usual for sake: acidity about 1.0–2.0 (junmai often 1.3–1.8), amino acidity about 0.8–2.0; rough guides, not norms.</li></ul>
      <h4>Sources</h4>
      <ul class="tisrc"><li>National Tax Agency, official analysis methods (国税庁所定分析法), chapter 3 seishu, 3-5 total acid, 3-6 amino acids
          (formol titration, 3-6-2):
          <a href="https://www.nta.go.jp/law/tsutatsu/kobetsu/sonota/070622/pdf/03.pdf" target="_blank" rel="noopener">nta.go.jp</a></li>
        <li>NRIB standard method 3-6 B, ethanol method (酒類総合研究所標準分析法): <a href="https://www.nta.go.jp/taxes/sake/sonota/sokuteihoho/pdf/10.pdf" target="_blank" rel="noopener">nta.go.jp</a></li>
        <li>Fujita A. et al. (2015), amino acidity of sake with ethanol, NRIB: <a href="https://cir.nii.ac.jp/crid/1390282681104354176" target="_blank" rel="noopener">cir.nii.ac.jp</a></li>
        <li>Amakara index (1974): <a href="https://sakestreet.com/en/media/what-is-sake-meter-value" target="_blank" rel="noopener">sakestreet.com</a></li></ul>
    </div></details>`;
  }

  function model() {
    const K = D.model, DF = K.defaults;
    const G = [["Sample & NaOH", [["sample_ml", "Sample [ml]"], ["v_ref", "Reference volume [ml]"], ["c_naoh", "NaOH nominal [mol/L]"],
                 ["m_khp", "KHP molar mass [g/mol]"], ["khp_purity", "KHP purity [%]"], ["burette_ml", "Burette [ml]"], ["korr_sando", "San-do correction"]]],
               ["Ethanol & formol", [["etoh_ml", "Ethanol [ml]"], ["etoh_pct", "Ethanol [% vol]"], ["abv", "ABV of a sample [%]"],
                 ["formol_ml", "Neutral formalin [ml]"], ["formol_stock_pct", "Formalin stock in it [%]"],
                 ["etoh_min", "End concentration min [%]"], ["etoh_max", "End concentration max [%]"]]],
               ["Limits", [["tol_ml", "Duplicates within [ml]"], ["f_min", "F min"], ["f_max", "F max"], ["f_age_days", "F older than [days]"],
                 ["spread_pct", "F spread below [%]"], ["blank_ok", "Blank uncritical to [ml]"], ["blank_border", "Blank borderline to [ml]"],
                 ["compare_tol", "Comparison within"]]],
               ["Molar masses & amakara", [["m_succinic", "Succinic acid"], ["m_lactic", "Lactic acid"], ["m_glycine", "Glycine"], ["m_n", "Nitrogen"],
                 ["ak_a", "Amakara a"], ["ak_b", "Amakara b"], ["ak_c", "Amakara c"], ["ak_d", "Amakara d"]]]];
    const changed = Object.keys(DF).filter(k => Math.abs(K[k] - DF[k]) > 1e-12);
    $("tiModel").innerHTML = `<details class="bset"${changed.length ? " open" : ""}><summary>Constants${changed.length ? ` · ${changed.length} changed` : ": as the official method"}</summary>
      <div class="mgroups">${G.map(([h, rows]) => `<div class="mgroup"><h3>${h}</h3>${rows.map(([k, l]) =>
        `<label>${l}<input type="number" step="any" data-k="${k}" value="${K[k]}" placeholder="${DF[k]}"${CAN("write") ? "" : " disabled"}></label>`).join("")}</div>`).join("")}</div>
      <div class="btns need-write"><button id="tmSave" class="go">Save</button><button id="tmDef">Defaults</button></div>
      <p class="hint">A change applies to new calculations; saved titrations keep the result they were saved with.</p></details>`;
    $("tmSave").onclick = async () => {
      const body = {};
      vt.querySelectorAll("#tiModel [data-k]").forEach(el => { body[el.dataset.k] = num(el.value); });
      try { await api("PUT", "/api/lab/titration/model", body); await view(); } catch (e) { fail(e); }
    };
    $("tmDef").onclick = async () => {
      if (!confirm("Back to the default constants?")) return;
      try { await api("PUT", "/api/lab/titration/model", { reset: true }); await view(); } catch (e) { fail(e); }
    };
  }

  document.addEventListener("viewshown", e => {
    if (e.detail.view !== "titration") return;
    view(e.detail.sub && e.detail.sub[0]).catch(fail);
  });

  // a measurement or a sake analysis asks for its acids (brewing.js)
  window.titrationLink = l => { sessionStorage.setItem(LINK, JSON.stringify(l)); location.hash = "titration"; };
})();
