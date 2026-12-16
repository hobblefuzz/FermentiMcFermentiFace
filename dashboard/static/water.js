"use strict";
// Brewing water (sake/water.py): calculator, water sources, target profiles, salts.
// Views: #water, #water/calc/<template|batch>/<id> (calculator for a plan),
// #water/source/<id>, #water/profile/<id | built-in key>.
// The suggestions are computed on the server (/api/water/calc).
(() => {
  const { $, esc, fx, api, fail, fmtDate, setDirty } = window.brewingKit;
  const vw = $("view-water");
  let D = null;                                       // GET /api/water
  const load = async () => (D = await api("GET", "/api/water"));
  const VOL_KEY = "fmcff_water_vol";

  const PRIOS = [["must", "Must"], ["should", "Should"], ["ignore", "Ignore"]];
  const STAT = { ok: "✓", tol: "~", bad: "✕", unknown: "?", none: "" };
  const STAT_TIP = { ok: "within the limits", tol: "should limit missed, within the tolerance",
                     bad: "must limit (or tolerance) broken", unknown: "not known for every water used", none: "no limit" };
  const dec = k => (k === "Fe" || k === "Mn") ? 3 : k === "hardness" ? 2 : 1;
  const val = (k, v) => v == null ? "–" : fx(v, dec(k));
  const param = k => D.params.find(p => p.key === k);
  const head = k => `${param(k).label} [${param(k).unit}]`;
  const ref = p => p.builtin ? p.key : p.id;
  const findProf = r => D.profiles.find(p => String(ref(p)) === String(r));
  const money = v => v == null ? "–" : `${fx(v, 2)} ${esc(D.currency)}`;
  const num = v => { const t = String(v ?? "").trim().replace(",", "."); return t === "" || isNaN(+t) ? null : +t; };

  const HELP_CALC = "Picks the shares of the selected waters and the doses of the salts on hand for the target profile. "
    + "Best values: first every must limit (and every tolerance), then as close as possible to the should limits "
    + "(misses in % of the limit × weight), then the cheapest of those. Cheapest: only the must limits, then the lowest price. "
    + "Amounts are rounded to 10 ml and 0.01 g and evaluated as rounded. ✓ within the limits · ~ a should limit missed "
    + "within its tolerance · ✕ a must limit or tolerance broken · ? a value not known for a water used (an empty value "
    + "in an analysis is unknown, not 0). By hand: start from a suggestion and change the amounts.";
  const HELP_PROF = "Each value has a lower and an upper side. Must: the limit has to hold. Should: the limit should hold; "
    + "a tolerance in % caps how far it may be missed (empty: any amount), every % beyond the limit counts against the "
    + "result, times the weight. Ignore: shown, not considered. Example: hardness lower side ignore, upper side should "
    + "4.5 °dH with 30 % tolerance = ideally up to 4.5, never above 5.85.";

  function limitText(k, lim) {
    const parts = [];
    for (const sd of ["low", "high"]) {
      const s = lim[sd];
      if (s.prio === "ignore") continue;
      const op = sd === "low" ? "≥" : "≤";
      let t = `${s.prio} ${op} ${val(k, s.value)}`;
      if (s.prio === "should" && s.tol != null) {
        const cap = sd === "low" ? s.value * (1 - s.tol / 100) : s.value * (1 + s.tol / 100);
        t += ` (max. ${fx(s.tol, 0)} %: ${val(k, cap)})`;
      }
      parts.push(t);
    }
    return parts.join(" · ") || "–";
  }

  // ───────────────────────────────────────── main page
  async function waterMain(target) {
    await load();
    let obj = null, editable = false;
    if (target) {
      try { obj = await api("GET", `/api/${target.kind === "template" ? "templates" : "batches"}/${target.id}`); }
      catch (e) { target = null; }
      editable = !!obj && (target.kind === "template" || obj.status === "planned");
    }
    const pw = obj && obj.plan.water;
    let volume = obj ? +(obj.amounts.water_ml / 1000).toFixed(3) : (+localStorage.getItem(VOL_KEY) || 4.55);
    let profRef = pw && pw.profile.ref != null && findProf(pw.profile.ref) ? pw.profile.ref : D.settings.profile;
    if (!findProf(profRef)) profRef = ref(D.profiles[0]);
    const ids = D.sources.map(s => s.id);
    let selected = pw ? pw.sources.map(s => s.id).filter(i => ids.includes(i)) : [];
    if (!selected.length) selected = ids.slice();
    const onHand = () => D.salts.filter(s => s.available);
    let R = null, manual = null, M = null, timer = null, mtimer = null;

    const back = target && obj ? `<a href="#${target.kind === "template" ? "templates" : "batches"}/${target.id}">${target.kind === "template" ? "📋" : "🍶"} ${esc(obj.name)}</a>` : "";
    vw.innerHTML = `
      <section class="card">
        <div class="card-head"><div class="htitle"><h2>Water calculator</h2>
          <span class="help" data-tip="${esc(HELP_CALC)}">?</span></div></div>
        ${target && obj ? `<p class="hint">For ${back}: its total water (kumimizu) is ${fx(obj.amounts.water_ml / 1000, 2)} L.
          ${editable ? "Apply writes the blend and its salts into the plan." : "The batch has started: its plan is frozen, the calculator only shows."}</p>` : ""}
        <div class="mgroups">
          <div class="mgroup"><h3>Amount</h3>
            <label>Water [L]<input type="number" step="0.05" min="0" id="wVol" value="${volume}"></label>
            <div class="sub">The water of all stages, without soaking water.</div>
          </div>
          <div class="mgroup"><h3>Target profile</h3>
            <label>Profile<select id="wProf">${D.profiles.map(p => `<option value="${esc(ref(p))}"${String(ref(p)) === String(profRef) ? " selected" : ""}>${esc(p.name)}${p.builtin ? " (built-in)" : ""}</option>`).join("")}</select></label>
            <div class="sub"><a id="wProfLink" href="#water/profile/${esc(profRef)}">Show the limits</a></div>
          </div>
          <div class="mgroup"><h3>Waters</h3>
            ${D.sources.map(s => `<label class="chk"><input type="checkbox" data-src="${s.id}"${selected.includes(s.id) ? " checked" : ""}> ${esc(s.name)}${s.price_l == null ? "" : ` · ${fx(s.price_l, 2)}/L`}</label>`).join("") || '<div class="sub">No water sources yet: add one below.</div>'}
          </div>
          <div class="mgroup"><h3>Salts on hand</h3>
            <div class="sub">${onHand().map(s => esc(s.name)).join(", ") || "none"}</div>
            <div class="sub">Tick them under Salts below.</div>
          </div>
        </div>
      </section>
      <section class="card" id="wResult"><p class="hint">Select at least one water.</p></section>
      ${sourcesCard()}
      ${profilesCard()}
      ${saltsCard()}`;

    const profile = () => findProf(profRef);
    async function calc() {
      if (!selected.length || !(volume > 0)) { R = null; renderResult(); return; }
      try {
        R = await api("POST", "/api/water/calc", { sources: selected, salts: onHand().map(s => s.key),
                                                   profile: profile(), volume_l: volume });
        R.error = null;
      } catch (e) { R = { error: e.message }; }
      if (manual) await calcManual();
      renderResult();
    }
    const recalc = () => { clearTimeout(timer); timer = setTimeout(calc, 300); };
    async function calcManual() {
      try {
        M = (await api("POST", "/api/water/calc", { sources: R.sources, profile: profile(),
          manual: { litres: Object.fromEntries(R.sources.map(i => [i, manual.litres[i] || 0])), grams: manual.grams } })).manual;
      } catch (e) { M = null; }
    }

    function renderResult() {
      const box = $("wResult");
      if (!R) { box.innerHTML = '<p class="hint">Select at least one water and set the amount.</p>'; return; }
      if (R.error) { box.innerHTML = `<p class="bad">${esc(R.error)}</p>`; return; }
      const prof = profile();
      const srcs = R.sources.map(i => D.sources.find(s => s.id === i));
      const cols = R.same ? [["best", "Best values = cheapest", R.best]] : [["best", "Best values", R.best], ["cheapest", "Cheapest", R.cheapest]];
      if (manual) cols.push(["manual", "By hand", M]);
      const salts = onHand().map(s => s.key);
      const saltKeys = [...new Set(salts.concat(...cols.map(c => Object.keys((c[2] || {}).grams || {}))))];
      const cell = (html, cls = "") => `<td class="out ${cls}">${html}</td>`;
      const amountRow = (label, sub, fn) => `<tr><td class="nm">${label}</td><td class="lim">${sub}</td>${cols.map(c => fn(c)).join("")}</tr>`;
      const tot = c => c[2] ? `${money(c[2].cost.total)}<div class="sub">${money(c[2].cost.per_l)}/L${c[2].cost.missing.length ? ` · <span class="warnc" title="${esc(c[2].cost.missing.join(", "))}">${c[2].cost.missing.length} without price</span>` : ""}</div>` : "–";
      box.innerHTML = `
        <div class="card-head"><div class="htitle"><h2>Suggestions</h2>
          <span class="help" data-tip="${esc(HELP_CALC)}">?</span></div>
          <div class="headbtns">${manual ? '<button id="wManOff">Close by hand</button>' : '<button id="wManOn">✎ Adjust by hand</button>'}</div></div>
        <div class="tablewrap"><table class="ptable wtable">
          <thead><tr><th>Value</th><th>Target</th>${cols.map(c => `<th>${c[1]}</th>`).join("")}</tr></thead>
          <tbody>
            <tr class="wsec"><td colspan="${2 + cols.length}">Amounts for ${fx(volume, 2)} L</td></tr>
            ${srcs.map((s, j) => amountRow(esc(s.name), s.price_l == null ? '<span class="warnc">no price</span>' : `${fx(s.price_l, 2)}/L`, c => {
              if (c[0] === "manual") return `<td><input type="number" step="0.01" min="0" data-ml="${s.id}" value="${manual.litres[s.id] ?? ""}"> L</td>`;
              const r = c[2], L = r.litres[j], it = r.items.find(x => x.kind === "water" && x.id === s.id);
              return cell(L ? `${fx(L, 2)} L<div class="sub">${fx(100 * L / r.volume_l, 0)} %${it && it.bottles ? ` · ${it.bottles} bottle${it.bottles > 1 ? "s" : ""}` : ""}</div>` : "–");
            })).join("")}
            ${saltKeys.map(k => { const sl = D.salts.find(x => x.key === k); return amountRow(`${esc(sl.name)} <span class="dim">${esc(sl.formula)}</span>`,
              sl.price_kg == null ? '<span class="warnc">no price</span>' : `${fx(sl.price_kg, 2)}/kg`, c => {
              if (c[0] === "manual") return `<td><input type="number" step="0.01" min="0" data-mg="${k}" value="${manual.grams[k] ?? ""}"> g</td>`;
              const g = c[2].grams[k];
              return cell(g ? `${fx(g, 2)} g<div class="sub">${fx(g / c[2].volume_l, 3)} g/L</div>` : "–");
            }); }).join("")}
            <tr class="wsec"><td colspan="${2 + cols.length}">Result</td></tr>
            ${D.params.map(p => `<tr><td class="nm">${esc(p.label)} <span class="dim">[${esc(p.unit)}]</span></td>
              <td class="lim">${limitText(p.key, prof.limits[p.key])}</td>
              ${cols.map(c => { const r = c[2]; if (!r) return cell("…"); const e = r.eval[p.key];
                const tip = [STAT_TIP[e.status], e.dev_pct != null ? `${fx(e.dev_pct, 0)} % ${e.side === "low" ? "below" : "above"} the limit` : "", r.notes[p.key] || ""].filter(Boolean).join(" · ");
                return `<td class="out wst-${e.status}" data-mv="${c[0]}:${p.key}" title="${esc(tip)}">${val(p.key, r.values[p.key])} <b>${STAT[e.status]}</b></td>`; }).join("")}</tr>`).join("")}
            <tr class="wsum"><td class="nm">Score</td><td class="lim">✓ ok · ~ tolerance · ✕ broken</td>
              ${cols.map(c => cell(c[2] ? `✓ ${c[2].count.ok} · ~ ${c[2].count.tol} · ✕ ${c[2].count.bad}${c[2].count.unknown ? ` · ? ${c[2].count.unknown}` : ""}` : "…")).join("")}</tr>
            <tr class="wsum"><td class="nm">Cost</td><td class="lim"></td>${cols.map(c => cell(tot(c))).join("")}</tr>
            ${target && editable ? `<tr><td></td><td></td>${cols.map(c => `<td>${c[2] ? `<button class="go" data-apply="${c[0]}">Apply to ${esc(obj.name)}</button>` : ""}</td>`).join("")}</tr>` : ""}
          </tbody>
        </table></div>
        ${cols.map(c => c[2] && Object.keys(c[2].notes).length ? `<p class="hint"><b>${c[1]}:</b> ${Object.entries(c[2].notes).map(([k, t]) => `${esc(param(k).label)} – ${esc(t)}`).join("; ")}.</p>` : "").join("")}`;
      if ($("wManOn")) $("wManOn").onclick = async () => {
        const r = R.best;
        manual = { litres: Object.fromEntries(R.sources.map((i, j) => [i, r.litres[j]])), grams: { ...r.grams } };
        await calcManual(); renderResult();
      };
      if ($("wManOff")) $("wManOff").onclick = () => { manual = null; M = null; renderResult(); };
      box.querySelectorAll("[data-ml], [data-mg]").forEach(el => el.oninput = () => {
        const v = num(el.value);
        if (el.dataset.ml) manual.litres[+el.dataset.ml] = v || 0;
        else if (v) manual.grams[el.dataset.mg] = v; else delete manual.grams[el.dataset.mg];
        clearTimeout(mtimer);
        mtimer = setTimeout(async () => { await calcManual(); updateManual(); }, 300);
      });
      box.querySelectorAll("[data-apply]").forEach(bt => bt.onclick = () => apply(bt.dataset.apply));
    }

    function updateManual() {                         // refresh the "by hand" cells, keep the inputs (focus)
      if (!M) return;
      const box = $("wResult");
      D.params.forEach(p => {
        const td = box.querySelector(`[data-mv="manual:${p.key}"]`);
        if (!td) return;
        const e = M.eval[p.key];
        td.className = `out wst-${e.status}`;
        td.title = [STAT_TIP[e.status], M.notes[p.key] || ""].filter(Boolean).join(" · ");
        td.innerHTML = `${val(p.key, M.values[p.key])} <b>${STAT[e.status]}</b>`;
      });
      const rows = box.querySelectorAll("tr.wsum");
      if (rows[0]) rows[0].lastElementChild.innerHTML = `✓ ${M.count.ok} · ~ ${M.count.tol} · ✕ ${M.count.bad}${M.count.unknown ? ` · ? ${M.count.unknown}` : ""}`;
      if (rows[1]) rows[1].lastElementChild.innerHTML = `${money(M.cost.total)}<div class="sub">${money(M.cost.per_l)}/L</div>`;
    }

    async function apply(col) {
      const r = col === "manual" ? M : R[col];
      if (!r) return;
      const kind = target.kind === "template" ? "template" : "batch";
      if (!confirm(`Write this blend into the plan of ${kind} "${obj.name}"? Its salt additions are replaced by the salts of the blend.`)) return;
      const litres = col === "manual" ? Object.fromEntries(R.sources.map(i => [i, manual.litres[i] || 0]))
        : Object.fromEntries(R.sources.map((i, j) => [i, r.litres[j]]));
      const prof = profile();
      try {
        await api("POST", "/api/water/apply", { [`${kind}_id`]: target.id, sources: R.sources, litres,
          grams: col === "manual" ? manual.grams : r.grams, profile: { ref: ref(prof), name: prof.name } });
        location.hash = kind === "template" ? `templates/${target.id}` : `batches/${target.id}/stages`;
      } catch (e) { fail(e); }
    }

    $("wVol").oninput = () => { volume = num($("wVol").value) || 0; if (!target) localStorage.setItem(VOL_KEY, volume); recalc(); };
    $("wProf").onchange = () => {
      profRef = $("wProf").value;
      const p = D.profiles.find(x => String(ref(x)) === profRef);
      if (p && !p.builtin) profRef = p.id;
      $("wProfLink").href = "#water/profile/" + profRef;
      api("PUT", "/api/water/settings", { profile: profRef }).catch(() => {});
      recalc();
    };
    vw.querySelectorAll("[data-src]").forEach(cb => cb.onchange = () => {
      selected = [...vw.querySelectorAll("[data-src]:checked")].map(x => +x.dataset.src);
      manual = null; M = null; recalc();
    });
    wireLists(() => { manual = null; M = null; recalc(); });
    calc();
  }

  // ───────────────────────────────────────── library cards (on the main page)
  const SRC_COLS = ["Ca", "Mg", "Na", "K", "Cl", "SO4", "HCO3", "hardness", "Fe", "Mn"];
  function sourcesCard() {
    const hard = s => s.values.Ca == null || s.values.Mg == null ? null : (s.values.Ca / 40.078 + s.values.Mg / 24.305) * 5.6;
    return `<section class="card">
      <div class="card-head"><div class="htitle"><h2>Water sources</h2>
        <span class="help" data-tip="Analyses of the waters you can use: tap water, bottled water, distilled. Values in mg/L; an empty value is unknown, not 0. Price per litre for the costs, bottle size for the shopping list.">?</span></div></div>
      <div class="proflib"><input id="wsName" class="txt" placeholder="Name of a new water source"><button id="wsNew">+ New source</button></div>
      ${D.sources.length ? `<div class="tablewrap"><table class="list mtable">
        <thead><tr><th>Name</th>${SRC_COLS.map(k => `<th>${k === "hardness" ? "Hardness" : k} [${esc(param(k).unit)}]</th>`).join("")}<th>Price [per L]</th><th>Analysis</th></tr></thead>
        <tbody>${D.sources.map(s => `<tr data-href="#water/source/${s.id}"><td class="nm">${esc(s.name)}</td>
          ${SRC_COLS.map(k => `<td>${val(k, k === "hardness" ? hard(s) : s.values[k])}</td>`).join("")}
          <td>${s.price_l == null ? "–" : fx(s.price_l, 2)}</td><td>${esc(s.date || "–")}</td></tr>`).join("")}</tbody>
      </table></div>` : '<p class="hint">No water sources yet.</p>'}
    </section>`;
  }

  function profilesCard() {
    return `<section class="card">
      <div class="card-head"><div class="htitle"><h2>Target profiles</h2>
        <span class="help" data-tip="${esc(HELP_PROF)} Built-in profiles are read-only: duplicate one to change it.">?</span></div></div>
      <div class="proflib"><input id="wpName" class="txt" placeholder="Name of a new profile">
        <select id="wpFrom">${D.profiles.map(p => `<option value="${esc(ref(p))}">copy of ${esc(p.name)}</option>`).join("")}</select>
        <button id="wpNew">+ New profile</button></div>
      <div class="tablewrap"><table class="list">
        <thead><tr><th>Name</th><th>Kind</th><th>Limits set</th><th>Last change</th></tr></thead>
        <tbody>${D.profiles.map(p => `<tr data-href="#water/profile/${esc(ref(p))}"><td class="nm">${esc(p.name)}${String(ref(p)) === String(D.settings.profile) ? " ★" : ""}</td>
          <td>${p.builtin ? "built-in" : "own"}</td>
          <td>${Object.values(p.limits).reduce((n, l) => n + (l.low.prio !== "ignore") + (l.high.prio !== "ignore"), 0)}</td>
          <td>${p.updated ? fmtDate(p.updated) : "–"}</td></tr>`).join("")}</tbody>
      </table></div>
      <p class="hint">★ last used in the calculator.</p>
    </section>`;
  }

  function saltsCard() {
    const adds = s => Object.entries(s.fractions).map(([ion, f]) => `${ion} ${fx(f * 1000, 0)}`).join(" · ");
    return `<section class="card">
      <div class="card-head"><div class="htitle"><h2>Salts</h2>
        <span class="help" data-tip="Tick the salts you have: only those are used by the calculator. Mass fractions refer to the form as sold (hydrates). Prices: a chemicals item of the inventory linked to the salt (its last lot price, else its default price), else the price list (📦 Inventory → Prices) by name: the same name is used for the additions of a plan.">?</span></div></div>
      <div class="tablewrap"><table class="ptable">
        <thead><tr><th>On hand</th><th>Salt</th><th>Adds per 1 g/L [mg/L]</th><th>Price [${esc(D.currency)}/kg]</th><th>Note</th></tr></thead>
        <tbody>${D.salts.map(s => `<tr><td><input type="checkbox" data-salt="${s.key}"${s.available ? " checked" : ""} style="width:auto"></td>
          <td>${esc(s.name)} <span class="dim">${esc(s.formula)}</span></td><td class="out">${adds(s)}</td>
          <td>${s.item ? `${s.price_kg == null ? "–" : fx(s.price_kg, 2)} <a href="#inventory/${s.item.id}" title="${esc(s.item.name)}">📦</a>`
            : `<input type="number" step="0.01" min="0" data-sprice="${s.key}" value="${s.price_kg ?? ""}" style="width:80px">`}</td>
          <td class="wnote">${esc(s.note)}</td></tr>`).join("")}</tbody>
      </table></div>
      <div class="btns"><button id="wsPrices">Save prices</button></div>
    </section>`;
  }

  function wireLists(onSalts) {
    vw.querySelectorAll("tr[data-href]").forEach(tr => tr.onclick = () => location.hash = tr.dataset.href);
    $("wsNew").onclick = async () => {
      const name = $("wsName").value.trim();
      if (!name) { $("wsName").focus(); return; }
      try { const s = await api("POST", "/api/water/sources", { name }); location.hash = "water/source/" + s.id; }
      catch (e) { fail(e); }
    };
    $("wpNew").onclick = async () => {
      const name = $("wpName").value.trim();
      if (!name) { $("wpName").focus(); return; }
      const from = $("wpFrom").value;
      try {
        const p = await api("POST", "/api/water/profiles", { name, from: isNaN(+from) ? from : +from });
        location.hash = "water/profile/" + p.id;
      } catch (e) { fail(e); }
    };
    vw.querySelectorAll("[data-salt]").forEach(cb => cb.onchange = async () => {
      const salts = [...vw.querySelectorAll("[data-salt]:checked")].map(x => x.dataset.salt);
      try {
        D.settings = await api("PUT", "/api/water/settings", { salts });
        D.salts.forEach(s => { s.available = D.settings.salts.includes(s.key); });
        const box = [...vw.querySelectorAll(".mgroup")].find(g => g.querySelector("h3").textContent === "Salts on hand");
        if (box) box.querySelector(".sub").textContent = D.salts.filter(s => s.available).map(s => s.name).join(", ") || "none";
        onSalts();
      } catch (e) { fail(e); }
    });
    $("wsPrices").onclick = async () => {
      try {
        const P = await api("GET", "/api/brewing/prices");
        vw.querySelectorAll("[data-sprice]").forEach(el => {
          const s = D.salts.find(x => x.key === el.dataset.sprice), v = num(el.value);
          const it = P.items.find(x => x.name === s.addition);
          if (it) it.price = v;
          else if (v != null) P.items.push({ name: s.addition, price: v });
          s.price_kg = v;
        });
        await api("PUT", "/api/brewing/prices", P);
        flash($("wsPrices"));
        onSalts();
      } catch (e) { fail(e); }
    };
  }

  // ───────────────────────────────────────── water source
  async function sourceEditor(id) {
    await load();
    let s;
    try { s = await api("GET", "/api/water/sources/" + id); }
    catch (e) { vw.innerHTML = `<section class="card"><p>${esc(e.message)}</p><a href="#water">← Water</a></section>`; return; }
    const keys = D.params.filter(p => p.key !== "hardness").map(p => [p.key, p.label, p.unit]).concat([["pH", "pH", "–"]]);
    vw.innerHTML = `
      <section class="card">
        <div class="card-head"><div class="htitle"><a class="back" href="#water">← Water</a></div></div>
        <div class="bhead"><input id="sName" class="txt title" value="${esc(s.name)}"><span class="dirtyhint" hidden>unsaved changes</span></div>
        <p class="hint">Last change ${fmtDate(s.updated)}</p>
        <div class="btns"><button id="sSave" class="go">Save</button><button id="sDup">Duplicate</button><button id="sDel" class="stop">Delete</button></div>
        <div class="mgroups">
          <div class="mgroup"><h3>Analysis</h3>
            <label>Date / year<input id="sDate" value="${esc(s.date)}" placeholder="e.g. 2025"></label>
            <div class="sub">Total hardness: <b id="sHard"></b></div>
          </div>
          <div class="mgroup"><h3>Purchase</h3>
            <label>Price [${esc(D.currency)} per L]<input type="number" step="0.01" min="0" id="sPrice" value="${s.price_l ?? ""}"></label>
            <label class="chk"><input type="checkbox" id="sTap"${s.tap ? " checked" : ""}> Tap water (no bottles)</label>
            <label>Bottle / canister [L]<input type="number" step="0.1" min="0" id="sBottle" value="${s.bottle_l ?? ""}"${s.tap ? " disabled" : ""}></label>
          </div>
        </div>
      </section>
      <section class="card">
        <div class="card-head"><div class="htitle"><h2>Values</h2>
          <span class="help" data-tip="From the analysis of the water works, the bottle label or a lab. Leave a value empty when it is not known: the calculator then marks it as unknown instead of counting it as 0. Hydrogen carbonate from the acid capacity: K_S4.3 [mmol/L] × 61.02.">?</span></div></div>
        <div class="tablewrap"><table class="ptable">
          <thead><tr><th>Value</th><th>Amount</th><th>Unit</th></tr></thead>
          <tbody>${keys.map(([k, l, u]) => `<tr><td>${esc(l)}</td>
            <td><input type="number" step="any" min="0" data-v="${k}" value="${s.values[k] ?? ""}" style="width:90px"></td><td>${esc(u)}</td></tr>`).join("")}</tbody>
        </table></div>
        <label class="notes">Note<textarea id="sNote" rows="3" placeholder="Source of the analysis, sampling point …">${esc(s.note)}</textarea></label>
      </section>`;
    const hard = () => {
      const ca = num(vw.querySelector('[data-v="Ca"]').value), mg = num(vw.querySelector('[data-v="Mg"]').value);
      $("sHard").textContent = ca == null || mg == null ? "unknown (Ca and Mg needed)"
        : `${fx((ca / 40.078 + mg / 24.305) * 5.6, 2)} °dH · ${fx((ca / 40.078 + mg / 24.305) * 5.6 * 17.848, 0)} mg/L CaCO3`;
    };
    hard();
    vw.querySelectorAll("input, textarea").forEach(el => el.addEventListener("input", () => { setDirty(true); hard(); }));
    $("sTap").onchange = () => { $("sBottle").disabled = $("sTap").checked; setDirty(true); };
    const body = () => ({ name: $("sName").value, date: $("sDate").value, note: $("sNote").value,
      price_l: num($("sPrice").value), tap: $("sTap").checked, bottle_l: num($("sBottle").value),
      values: Object.fromEntries([...vw.querySelectorAll("[data-v]")].map(el => [el.dataset.v, num(el.value)])) });
    $("sSave").onclick = async () => {
      try { s = await api("PUT", "/api/water/sources/" + id, body()); setDirty(false); flash($("sSave")); }
      catch (e) { fail(e); }
    };
    $("sDup").onclick = async () => {
      const name = prompt("Name of the copy:", s.name + " (copy)");
      if (!name) return;
      try { const n = await api("POST", "/api/water/sources", { ...body(), name }); setDirty(false); location.hash = "water/source/" + n.id; }
      catch (e) { fail(e); }
    };
    $("sDel").onclick = async () => {
      if (!confirm(`Delete water source "${s.name}"? Plans keep the blend they were planned with.`)) return;
      try { await api("DELETE", "/api/water/sources/" + id); setDirty(false); location.hash = "water"; }
      catch (e) { fail(e); }
    };
  }

  // ───────────────────────────────────────── target profile
  async function profileEditor(r) {
    await load();
    let p = findProf(r);
    if (!p) { vw.innerHTML = '<section class="card"><p>No such profile.</p><a href="#water">← Water</a></section>'; return; }
    p = structuredClone(p);
    const ro = p.builtin, dis = ro ? " disabled" : "";
    const sideIn = (k, sd) => {
      const s = p.limits[k][sd];
      return `<td><select data-l="${k}.${sd}.prio"${dis}>${PRIOS.map(([v, l]) => `<option value="${v}"${v === s.prio ? " selected" : ""}>${l}</option>`).join("")}</select></td>
        <td><input type="number" step="any" min="0" data-l="${k}.${sd}.value" value="${s.value ?? ""}" style="width:70px"${dis}></td>
        <td><input type="number" step="1" min="0" data-l="${k}.${sd}.tol" value="${s.tol ?? ""}" style="width:55px"${s.prio === "should" ? dis : " disabled"}></td>`;
    };
    vw.innerHTML = `
      <section class="card">
        <div class="card-head"><div class="htitle"><a class="back" href="#water">← Water</a>
          <span class="help" data-tip="${esc(HELP_PROF)}">?</span></div></div>
        <div class="bhead"><input id="pName" class="txt title" value="${esc(p.name)}"${dis}><span class="dirtyhint" hidden>unsaved changes</span></div>
        <p class="hint">${ro ? "Built-in and read-only: duplicate it to change the limits." : `Last change ${fmtDate(p.updated)}`}</p>
        <div class="btns">${ro ? "" : '<button id="pSave" class="go">Save</button>'}<button id="pDup">Duplicate</button>${ro ? "" : '<button id="pDel" class="stop">Delete</button>'}</div>
        <label class="notes">Note<textarea id="pNote" rows="3"${dis}>${esc(p.note)}</textarea></label>
      </section>
      <section class="card">
        <div class="card-head"><div class="htitle"><h2>Limits</h2>
          <span class="help" data-tip="${esc(HELP_PROF)} Weight: how much a should limit counts against the others (1 = normal).">?</span></div></div>
        <div class="tablewrap"><table class="ptable wlim">
          <thead><tr><th>Value</th><th>Lower side</th><th>Lower limit</th><th>Tolerance [%]</th>
            <th>Upper side</th><th>Upper limit</th><th>Tolerance [%]</th><th>Weight</th><th>In words</th></tr></thead>
          <tbody>${D.params.map(x => `<tr><td>${esc(head(x.key))}</td>${sideIn(x.key, "low")}${sideIn(x.key, "high")}
            <td><input type="number" step="0.5" min="0" data-l="${x.key}.weight" value="${p.limits[x.key].weight}" style="width:55px"${dis}></td>
            <td class="lim" data-words="${x.key}">${limitText(x.key, p.limits[x.key])}</td></tr>`).join("")}</tbody>
        </table></div>
      </section>`;
    vw.querySelectorAll("[data-l]").forEach(el => el.addEventListener(el.tagName === "SELECT" ? "change" : "input", () => {
      const [k, sd, f] = el.dataset.l.split(".");
      if (sd === "weight") p.limits[k].weight = num(el.value) ?? 1;
      else {
        p.limits[k][sd][f] = f === "prio" ? el.value : num(el.value);
        if (f === "prio") vw.querySelector(`[data-l="${k}.${sd}.tol"]`).disabled = el.value !== "should";
      }
      vw.querySelector(`[data-words="${k}"]`).textContent = limitText(k, p.limits[k]);
      setDirty(true);
    }));
    ["pName", "pNote"].forEach(k => $(k).addEventListener("input", () => setDirty(true)));
    const body = () => ({ name: $("pName").value, note: $("pNote").value, limits: p.limits });
    if ($("pSave")) $("pSave").onclick = async () => {
      try { await api("PUT", "/api/water/profiles/" + p.id, body()); setDirty(false); flash($("pSave")); }
      catch (e) { fail(e); }
    };
    $("pDup").onclick = async () => {
      const name = prompt("Name of the copy:", p.name + " (copy)");
      if (!name) return;
      try { const n = await api("POST", "/api/water/profiles", { ...body(), name }); setDirty(false); location.hash = "water/profile/" + n.id; }
      catch (e) { fail(e); }
    };
    if ($("pDel")) $("pDel").onclick = async () => {
      if (!confirm(`Delete profile "${p.name}"?`)) return;
      try { await api("DELETE", "/api/water/profiles/" + p.id); setDirty(false); location.hash = "water"; }
      catch (e) { fail(e); }
    };
  }

  // ───────────────────────────────────────── routing
  document.addEventListener("viewshown", e => {
    if (e.detail.view !== "water") return;
    const sub = e.detail.sub || [];
    if (sub[0] === "source" && sub[1]) sourceEditor(+sub[1]).catch(fail);
    else if (sub[0] === "profile" && sub[1]) profileEditor(decodeURIComponent(sub[1])).catch(fail);
    else if (sub[0] === "calc" && sub[2]) waterMain({ kind: sub[1] === "batch" ? "batch" : "template", id: +sub[2] }).catch(fail);
    else waterMain(null).catch(fail);
  });
})();
