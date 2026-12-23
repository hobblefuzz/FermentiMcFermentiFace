"use strict";
// Brewing water (sake/water.py): calculator, target profiles, salts. The waters are inventory
// items (category water, the analysis in their fields); the salts are linked to chemicals items.
// Views: #water, #water/calc/<template|batch>/<id> (calculator for a plan), #water/profile/<id | built-in key>.
// The suggestions are computed on the server (/api/water/calc).
(() => {
  const { $, esc, fx, api, fail, fmtDate, setDirty, flash } = window.brewingKit;
  const vw = $("view-water");
  let D = null;                                       // GET /api/water
  const load = async () => (D = await api("GET", "/api/water"));
  const VOL_KEY = "fmcff_water_vol";

  const PRIOS = [["must", "Must"], ["should", "Should"], ["ignore", "Ignore"]];
  const STRENGTH = { balanced: "Balanced: each value counts 1.5 × the one below",
                     strong: "Strong: each value counts 3 × the one below",
                     strict: "Strict: one value after the other" };
  const STAT = { ok: "✓", tol: "~", bad: "✕", unknown: "?", none: "" };
  const STAT_TIP = { ok: "within the limits", tol: "should limit missed, within the tolerance",
                     bad: "must limit (or tolerance) broken", unknown: "not known for every water used", none: "no limit" };
  const dec = k => (k === "Fe" || k === "Mn") ? 3 : k === "hardness" ? 2 : 1;
  const val = (k, v) => v == null ? "–" : fx(v, dec(k));
  const param = k => D.params.find(p => p.key === k);
  const ref = p => p.builtin ? p.key : p.id;
  const findProf = r => D.profiles.find(p => String(ref(p)) === String(r));
  const money = v => v == null ? "–" : `${fx(v, 2)} ${esc(D.currency)}`;
  const perL = v => v == null ? "–" : fx(v, v < 0.1 ? 4 : 2);
  const num = v => { const t = String(v ?? "").trim().replace(",", "."); return t === "" || isNaN(+t) ? null : +t; };
  const soft = lim => lim.low.prio === "should" || lim.high.prio === "should";

  const HELP_CALC = "Picks the shares of the selected waters and the doses of the selected salts for the target profile. "
    + "Best values: first every must limit (and every tolerance); then as little water as possible whose analysis lacks a "
    + "value with a limit (an empty value is unknown, not 0); then as close as possible to the should limits (misses in % "
    + "of the limit), ranked by the priority: the order of the values in the table (↑ ↓, top = most important) and its "
    + "strength; then the cheapest of those. A water below 2 % of the blend is left out where the result allows. "
    + "Cheapest: the must limits and the known values, then the lowest price. Amounts are rounded to 10 ml and 0.01 g "
    + "and evaluated as rounded (a salt is rounded down where rounding up would break a limit). ✓ within the limits · "
    + "~ a should limit missed within its tolerance · ✕ a must limit or tolerance broken · ? a value not known for a "
    + "water used. By hand: start from a suggestion and change the amounts.";
  const HELP_PROF = "Each value has a lower and an upper side. Must: the limit has to hold. Should: the limit should hold; "
    + "a tolerance in % caps how far it may be missed (empty: any amount); the calculator ranks the should limits by its "
    + "priority (the order of the values). Ignore: shown, not considered. Example: hardness lower side ignore, upper side "
    + "should 4.5 °dH with 30 % tolerance = ideally up to 4.5, never above 5.85.";
  const HELP_WATERS = "The waters are items of the inventory (Inventory → Water): tap water, bottled water, distilled. "
    + "Their analysis is in the item's fields (mg/L; an empty value is unknown, not 0), the price per litre is the last "
    + "lot price, else the default price (an item kept in bottles: per bottle / bottle size).";
  const HELP_SALTS = "Select the salts the calculator may use at the top. Mass fractions refer to the form as sold "
    + "(hydrates). A chemicals item of the inventory linked to the salt (its field \"Salt of the water calculator\") "
    + "gives the price (last lot price, else its default price) and the stock; Apply links the salt additions of the "
    + "plan to it. Without one: a chemicals item of the addition's name (e.g. Epsom salt MgSO4·7H2O).";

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
  const saltPrice = s => s.price_kg == null ? '<span class="warnc">no price</span>'
    : `${fx(s.price_kg, 2)}/kg${s.item ? "" : ' <span class="dim">(item of the same name)</span>'}`;

  // ───────────────────────────────────────── main page
  async function waterMain(target) {
    const live = pageLive();
    await load();
    let obj = null, editable = false;
    if (target) {
      try { obj = await api("GET", `/api/${target.kind === "template" ? "templates" : "batches"}/${target.id}`); }
      catch (e) { target = null; }
      editable = !!obj && (target.kind === "template" || obj.status === "planned") && CAN("write");
    }
    if (!live()) return;
    const pw = obj && obj.plan.water;
    let volume = obj ? +(obj.amounts.water_ml / 1000).toFixed(3) : (+localStorage.getItem(VOL_KEY) || 4.55);
    let profRef = pw && pw.profile.ref != null && findProf(pw.profile.ref) ? pw.profile.ref : D.settings.profile;
    if (!findProf(profRef)) profRef = ref(D.profiles[0]);
    // the plan's waters: by uid (stable), else by name
    const inPlan = s => (D.sources.find(x => s.uid && x.uid === s.uid) || D.sources.find(x => x.name === s.name) || {}).id;
    let selected = pw ? pw.sources.map(inPlan).filter(Boolean) : [];
    if (!selected.length) selected = D.sources.map(s => s.id);
    let order = D.settings.order.slice(), strength = D.settings.strength;
    const chosenSalts = () => D.salts.filter(s => s.available).map(s => s.key);
    let R = null, manual = null, M = null, timer = null, mtimer = null;

    const back = target && obj ? `<a href="#${target.kind === "template" ? "templates" : "batches"}/${target.id}">${target.kind === "template" ? ico("templates") : ico("batches")} ${esc(obj.name)}</a>` : "";
    vw.innerHTML = `
      <section class="card">
        <div class="card-head"><div class="htitle"><h2>Water calculator</h2>
          <span class="help" data-tip="${esc(HELP_CALC)}">?</span></div></div>
        ${target && obj ? `<p class="hint">For ${back}: its total water (kumimizu) is ${fx(obj.amounts.water_ml / 1000, 2)} L.
          ${editable ? "Apply writes the blend and its salts into the plan." : !CAN("write") ? "Read only: the calculator only shows."
            : "The batch has started: its plan is frozen, the calculator only shows."}</p>` : ""}
        <div class="mgroups">
          <div class="mgroup"><h3>Amount</h3>
            <label>Water [L]<input type="number" step="0.05" min="0" id="wVol" value="${volume}"></label>
          </div>
          <div class="mgroup"><h3>Target profile</h3>
            <label>Profile<select id="wProf">${D.profiles.map(p => `<option value="${esc(ref(p))}"${String(ref(p)) === String(profRef) ? " selected" : ""}>${esc(p.name)}${p.builtin ? " (built-in)" : ""}</option>`).join("")}</select></label>
            <div class="sub"><a id="wProfLink" href="#water/profile/${esc(profRef)}">Show the limits</a></div>
            <label>Priority<select id="wStrength">${Object.entries(STRENGTH).map(([k, l]) => `<option value="${k}"${k === strength ? " selected" : ""}>${esc(l)}</option>`).join("")}</select></label>
            <div class="sub">The order: ↑ ↓ at the values of the result, top = most important.</div>
          </div>
          <div class="mgroup"><h3>Waters</h3>
            ${D.sources.map(s => `<label class="chk"><input type="checkbox" data-src="${s.id}"${selected.includes(s.id) ? " checked" : ""}> ${esc(s.name)}<span class="dim">${s.price_l == null ? " · no price" : ` · ${perL(s.price_l)}/L`}</span></label>`).join("")
              || '<div class="sub">No waters yet.</div>'}
            <div class="sub"><a href="#inventory/new/water">+ Water</a> in the inventory</div>
          </div>
          <div class="mgroup"><h3>Salts</h3>
            ${D.salts.map(s => `<label class="chk"><input type="checkbox" data-salt="${s.key}"${s.available ? " checked" : ""}${CAN("write") ? "" : " disabled"}> ${esc(s.name)} <span class="dim">${esc(s.formula)}${s.item ? " · " + ico("inventory") : ""}</span></label>`).join("")}
          </div>
        </div>
      </section>
      <section class="card" id="wResult"><p class="hint">Select at least one water.</p></section>
      ${watersCard()}
      ${profilesCard()}
      ${saltsCard()}`;

    const profile = () => findProf(profRef);
    let seq = 0;
    async function calc() {
      const my = ++seq;
      if (!selected.length || !(volume > 0)) { R = null; renderResult(); return; }
      let r;
      try {
        r = await api("POST", "/api/water/calc", { sources: selected, salts: chosenSalts(), profile: profile(),
                                                   volume_l: volume, order, strength });
        r.error = null;
      } catch (e) { r = { error: e.message }; }
      if (my !== seq) return;                          // the answer to an older input
      R = r;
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
    // the values: the ranked ones (a should limit) in the priority order, then the others
    const ranked = () => order.filter(k => soft(profile().limits[k]));
    function move(k, dir) {
      const r = ranked(), i = r.indexOf(k), j = i + dir;
      if (i < 0 || j < 0 || j >= r.length) return;
      [r[i], r[j]] = [r[j], r[i]];
      order = r.concat(order.filter(x => !r.includes(x)));
      if (CAN("write")) api("PUT", "/api/water/settings", { order }).catch(() => {});
      manual = null; M = null; calc();
    }

    function renderResult() {
      if (!live()) return;
      const box = $("wResult");
      if (!R) { box.innerHTML = '<p class="hint">Select at least one water and set the amount.</p>'; return; }
      if (R.error) { box.innerHTML = `<p class="bad">${esc(R.error)}</p>`; return; }
      const prof = profile();
      const srcs = R.sources.map(i => D.sources.find(s => s.id === i));
      const cols = R.same ? [["best", "Best values = cheapest", R.best]] : [["best", "Best values", R.best], ["cheapest", "Cheapest", R.cheapest]];
      if (manual) cols.push(["manual", "By hand", M]);
      const saltKeys = [...new Set(chosenSalts().concat(...cols.map(c => Object.keys((c[2] || {}).grams || {}))))];
      const cell = (html, cls = "") => `<td class="out ${cls}">${html}</td>`;
      const amountRow = (label, sub, fn) => `<tr><td class="nm">${label}</td><td class="lim">${sub}</td>${cols.map(c => fn(c)).join("")}</tr>`;
      const tot = c => c[2] ? `${money(c[2].cost.total)}<div class="sub">${money(c[2].cost.per_l)}/L${c[2].cost.missing.length ? ` · <span class="warnc" title="${esc(c[2].cost.missing.join(", "))}">${c[2].cost.missing.length} without price</span>` : ""}</div>` : "–";
      const rk = ranked(), rest = D.params.map(p => p.key).filter(k => !rk.includes(k));
      const valueRow = (k, i) => {
        const p = param(k);
        const arrows = i == null ? "" : `<span class="wrank"><b>${i + 1}</b><button class="x" data-up="${k}" title="More important"${i === 0 ? " disabled" : ""}>↑</button><button class="x" data-down="${k}" title="Less important"${i === rk.length - 1 ? " disabled" : ""}>↓</button></span>`;
        return `<tr><td class="nm">${arrows}${esc(p.label)} <span class="dim">[${esc(p.unit)}]</span></td>
          <td class="lim">${limitText(k, prof.limits[k])}</td>
          ${cols.map(c => { const r = c[2]; if (!r) return cell("…"); const e = r.eval[k];
            const tip = [STAT_TIP[e.status], e.dev_pct != null ? `${fx(e.dev_pct, 0)} % ${e.side === "low" ? "below" : "above"} the limit` : "", r.notes[k] || ""].filter(Boolean).join(" · ");
            return `<td class="out wst-${e.status}" data-mv="${c[0]}:${k}" title="${esc(tip)}">${val(k, r.values[k])} <b>${STAT[e.status]}</b></td>`; }).join("")}</tr>`;
      };
      box.innerHTML = `
        <div class="card-head"><div class="htitle"><h2>Suggestions</h2>
          <span class="help" data-tip="${esc(HELP_CALC)}">?</span></div>
          <div class="headbtns">${manual ? '<button id="wManOff">Close by hand</button>' : '<button id="wManOn">✎ Adjust by hand</button>'}</div></div>
        <div class="tablewrap"><table class="ptable wtable">
          <thead><tr><th>Value</th><th>Target</th>${cols.map(c => `<th>${c[1]}</th>`).join("")}</tr></thead>
          <tbody>
            <tr class="wsec"><td colspan="${2 + cols.length}">Amounts for ${fx(volume, 2)} L</td></tr>
            ${srcs.map((s, j) => amountRow(esc(s.name), s.price_l == null ? '<span class="warnc">no price</span>' : `${perL(s.price_l)}/L`, c => {
              if (c[0] === "manual") return `<td><input type="number" step="0.01" min="0" data-ml="${s.id}" value="${manual.litres[s.id] ?? ""}"> L</td>`;
              const r = c[2], L = r.litres[j], it = r.items.find(x => x.kind === "water" && x.id === s.id);
              return cell(L ? `${fx(L, 2)} L<div class="sub">${fx(100 * L / r.volume_l, 0)} %${it && it.bottles ? ` · ${it.bottles} bottle${it.bottles > 1 ? "s" : ""}` : ""}</div>` : "–");
            })).join("")}
            ${saltKeys.map(k => { const sl = D.salts.find(x => x.key === k); return amountRow(`${esc(sl.name)} <span class="dim">${esc(sl.formula)}</span>`,
              saltPrice(sl), c => {
              if (c[0] === "manual") return `<td><input type="number" step="0.01" min="0" data-mg="${k}" value="${manual.grams[k] ?? ""}"> g</td>`;
              const g = c[2].grams[k];
              return cell(g ? `${fx(g, 2)} g<div class="sub">${fx(g / c[2].volume_l, 3)} g/L</div>` : "–");
            }); }).join("")}
            <tr class="wsec"><td colspan="${2 + cols.length}">Result · ranked by priority (↑ ↓)</td></tr>
            ${rk.map((k, i) => valueRow(k, i)).join("")}
            ${rest.length ? `<tr class="wsec"><td colspan="${2 + cols.length}">Not ranked: must limits only, or no limit</td></tr>` : ""}
            ${rest.map(k => valueRow(k, null)).join("")}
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
      box.querySelectorAll("[data-up]").forEach(bt => bt.onclick = () => move(bt.dataset.up, -1));
      box.querySelectorAll("[data-down]").forEach(bt => bt.onclick = () => move(bt.dataset.down, 1));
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
      if (!M || !live()) return;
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
      if (CAN("write")) api("PUT", "/api/water/settings", { profile: profRef }).catch(() => {});
      manual = null; M = null; recalc();
    };
    $("wStrength").onchange = () => {
      strength = $("wStrength").value;
      if (CAN("write")) api("PUT", "/api/water/settings", { strength }).catch(() => {});
      manual = null; M = null; recalc();
    };
    vw.querySelectorAll("[data-src]").forEach(cb => cb.onchange = () => {
      selected = [...vw.querySelectorAll("[data-src]:checked")].map(x => +x.dataset.src);
      manual = null; M = null; recalc();
    });
    vw.querySelectorAll("[data-salt]").forEach(cb => cb.onchange = async () => {
      const salts = [...vw.querySelectorAll("[data-salt]:checked")].map(x => x.dataset.salt);
      try {
        D.settings = await api("PUT", "/api/water/settings", { salts });
        D.salts.forEach(s => { s.available = D.settings.salts.includes(s.key); });
        manual = null; M = null; recalc();
      } catch (e) { fail(e); }
    });
    wireLists();
    calc();
  }

  // ───────────────────────────────────────── library cards (on the main page)
  const SRC_COLS = ["Ca", "Mg", "Na", "K", "Cl", "SO4", "HCO3", "hardness", "Fe", "Mn"];
  function watersCard() {
    const hard = s => s.values.Ca == null || s.values.Mg == null ? null : (s.values.Ca / 40.078 + s.values.Mg / 24.305) * 5.6;
    return `<section class="card">
      <div class="card-head"><div class="htitle"><h2>Waters</h2>
        <span class="help" data-tip="${esc(HELP_WATERS)}">?</span></div>
        <div class="headbtns"><button class="go need-write" data-go="#inventory/new/water">+ Water</button></div></div>
      ${D.sources.length ? `<div class="tablewrap"><table class="list mtable">
        <thead><tr><th>Name</th>${SRC_COLS.map(k => `<th>${k === "hardness" ? "Hardness" : k} [${esc(param(k).unit)}]</th>`).join("")}<th>Price [per L]</th><th>Analysis</th></tr></thead>
        <tbody>${D.sources.map(s => `<tr data-href="#inventory/${s.id}" title="Edit in the inventory"><td class="nm">${ico("inventory")} ${esc(s.name)}</td>
          ${SRC_COLS.map(k => `<td>${val(k, k === "hardness" ? hard(s) : s.values[k])}</td>`).join("")}
          <td>${perL(s.price_l)}</td><td>${esc(s.date || "–")}</td></tr>`).join("")}</tbody>
      </table></div>` : '<p class="hint">No waters yet.</p>'}
    </section>`;
  }

  function profilesCard() {
    return `<section class="card">
      <div class="card-head"><div class="htitle"><h2>Target profiles</h2>
        <span class="help" data-tip="${esc(HELP_PROF)} Built-in profiles are read-only: duplicate one to change it.">?</span></div></div>
      <div class="proflib need-write"><input id="wpName" class="txt" placeholder="Name of a new profile">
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
    const stock = it => `${+Number(it.stock).toFixed(it.unit === "kg" ? 3 : 1)} ${esc(it.unit)}`;
    return `<section class="card">
      <div class="card-head"><div class="htitle"><h2>Salts</h2>
        <span class="help" data-tip="${esc(HELP_SALTS)}">?</span></div></div>
      <div class="tablewrap"><table class="ptable">
        <thead><tr><th>Salt</th><th>Adds per 1 g/L [mg/L]</th><th>Inventory</th><th>Price [${esc(D.currency)}/kg]</th><th>Note</th></tr></thead>
        <tbody>${D.salts.map(s => `<tr>
          <td>${esc(s.name)} <span class="dim">${esc(s.formula)}</span></td><td class="out">${adds(s)}</td>
          <td>${s.item ? `<a href="#inventory/${s.item.id}">${ico("inventory")} ${esc(s.item.name)}</a><div class="sub">${stock(s.item)} in stock</div>`
            : `<button class="x need-write" data-mksalt="${s.key}" title="Creates a chemicals item linked to this salt">+ to the inventory</button>`}</td>
          <td>${saltPrice(s)}</td>
          <td class="wnote">${esc(s.note)}</td></tr>`).join("")}</tbody>
      </table></div>
    </section>`;
  }

  function wireLists() {
    vw.querySelectorAll("tr[data-href]").forEach(tr => tr.onclick = () => location.hash = tr.dataset.href);
    vw.querySelectorAll("button[data-go]").forEach(bt => bt.onclick = () => location.hash = bt.dataset.go);
    $("wpNew").onclick = async () => {
      const name = $("wpName").value.trim();
      if (!name) { $("wpName").focus(); return; }
      const from = $("wpFrom").value;
      try {
        const p = await api("POST", "/api/water/profiles", { name, from: isNaN(+from) ? from : +from });
        location.hash = "water/profile/" + p.id;
      } catch (e) { fail(e); }
    };
    vw.querySelectorAll("[data-mksalt]").forEach(bt => bt.onclick = async () => {
      const s = D.salts.find(x => x.key === bt.dataset.mksalt);
      try {                                            // the name of the plan additions: costs find it by name too
        const it = await api("POST", "/api/inventory/items", { category: "chem", name: s.addition, unit: "g",
          data: { kind: "salt", formula: s.formula, purity_of: s.formula, water_salt: s.key } });
        location.hash = "inventory/" + it.id;
      } catch (e) { fail(e); }
    });
  }

  // ───────────────────────────────────────── target profile
  async function profileEditor(r) {
    const live = pageLive();
    await load();
    if (!live()) return;
    let p = findProf(r);
    if (!p) { vw.innerHTML = '<section class="card"><p>No such profile.</p><a href="#water">← Water</a></section>'; return; }
    p = structuredClone(p);
    const ro = p.builtin || !CAN("write"), dis = ro ? " disabled" : "";
    const head = k => `${param(k).label} [${param(k).unit}]`;
    const sideIn = (k, sd) => {
      const s = p.limits[k][sd];
      return `<td><select data-l="${k}.${sd}.prio"${dis}>${PRIOS.map(([v, l]) => `<option value="${v}"${v === s.prio ? " selected" : ""}>${l}</option>`).join("")}</select></td>
        <td><input type="number" step="any" min="0" data-l="${k}.${sd}.value" value="${s.value ?? ""}" style="width:70px"${dis}></td>
        <td><input type="number" step="1" min="0" data-l="${k}.${sd}.tol" value="${s.tol ?? ""}" style="width:55px"${s.prio === "should" ? dis : " disabled"}></td>`;
    };
    vw.innerHTML = `
      ${pageHead(`<input id="pName" class="txt title" aria-label="Name of the profile" value="${esc(p.name)}"${dis}>`,
        { to: "water", name: "Water", edit: true, sub: p.builtin ? "Built-in and read-only: duplicate it to change the limits." : `Last change ${fmtDate(p.updated)}`,
          btns: ro ? '<button id="pDup" class="need-write">Duplicate</button>' : `<span class="dirtyhint" hidden>unsaved changes</span><button id="pSave" class="go">Save</button>
            ${moreMenu('<button id="pDup">Duplicate …</button><hr><button id="pDel" class="danger">Delete …</button>')}` })}
      <section class="card">
        <label class="notes">Note<textarea id="pNote" rows="3"${dis}>${esc(p.note)}</textarea></label>
      </section>
      <section class="card">
        <div class="card-head"><div class="htitle"><h2>Limits</h2>
          <span class="help" data-tip="${esc(HELP_PROF)}">?</span></div></div>
        <div class="tablewrap"><table class="ptable wlim">
          <thead><tr><th>Value</th><th>Lower side</th><th>Lower limit</th><th>Tolerance [%]</th>
            <th>Upper side</th><th>Upper limit</th><th>Tolerance [%]</th><th>In words</th></tr></thead>
          <tbody>${D.params.map(x => `<tr><td>${esc(head(x.key))}</td>${sideIn(x.key, "low")}${sideIn(x.key, "high")}
            <td class="lim" data-words="${x.key}">${limitText(x.key, p.limits[x.key])}</td></tr>`).join("")}</tbody>
        </table></div>
      </section>`;
    vw.querySelectorAll("[data-l]").forEach(el => el.addEventListener(el.tagName === "SELECT" ? "change" : "input", () => {
      const [k, sd, f] = el.dataset.l.split(".");
      p.limits[k][sd][f] = f === "prio" ? el.value : num(el.value);
      if (f === "prio") vw.querySelector(`[data-l="${k}.${sd}.tol"]`).disabled = el.value !== "should";
      vw.querySelector(`[data-words="${k}"]`).textContent = limitText(k, p.limits[k]);
      setDirty(true);
    }));
    ["pName", "pNote"].forEach(k => $(k).addEventListener("input", () => setDirty(true)));
    const body = () => ({ name: $("pName").value, note: $("pNote").value, limits: p.limits });
    if ($("pSave")) $("pSave").onclick = async () => {
      try { p.updated = (await api("PUT", "/api/water/profiles/" + p.id, body(), p.updated)).updated; setDirty(false); flash($("pSave")); }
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
    if (sub[0] === "profile" && sub[1]) profileEditor(decodeURIComponent(sub[1])).catch(pageFail(fail));
    else if (sub[0] === "calc" && sub[2]) waterMain({ kind: sub[1] === "batch" ? "batch" : "template", id: +sub[2] }).catch(pageFail(fail));
    else waterMain(null).catch(pageFail(fail));                // #water/source/<id> of old links: the main page
  });
})();
