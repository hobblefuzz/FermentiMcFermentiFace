"use strict";
// Stages and additions of a batch (plan and actual), pressing, yield, dilution (sake/pressing.py).
(() => {
  const kit = window.brewingKit;
  const { $, esc, fx, fmtDate, localInput, api, fail, lockEntry, setDirty, LOTS_HINT, signed, loadInv, itemOfUid,
    ADD_CATS, products, productSelect, lotRows, waterLots, invAfter, endName } = kit;

  // ───────────────────────────────────────── stages & additions (plan vs actual)
  function additionsCard(box, b, A, reload) {
    let form = null;
    const pva = A.plan_vs_actual, names = A.stages.map(s => s.name);
    const pv0 = (act, plan, d = 0) => act == null
      ? `<span class="dim">${plan == null ? "–" : fx(plan, d)}</span>`
      : `${fx(act, d)} <span class="dim">/ ${fx(plan, d)}${plan != null && Math.abs(act - plan) >= 0.5 * 10 ** -d ? ` (${signed(act - plan, d)})` : ""}</span>`;
    const sc = v => v == null ? null : v / kit.U.f;            // g / ml in the batch's unit
    const pv = (act, plan) => pv0(sc(act), sc(plan), kit.U.big ? 2 : 0);

    // extras (acid, salts, yeast, …): one column each, logged / plan like the rice
    const exKey = e => e.name + "\u0000" + (e.unit || "");
    const exCols = [];
    const addCol = e => { const k = exKey(e); if (!exCols.some(c => c.k === k)) exCols.push({ k, name: e.name, unit: e.unit || "" }); };
    pva.stages.forEach(r => { r.planned.extras.forEach(addCol); if (r.actual) r.actual.extras.forEach(addCol); });
    pva.other.forEach(a => a.extras.forEach(addCol));
    const total = v => v.length ? v.reduce((x, y) => x + y, 0) : null;
    const exSum = (list, k) => total(list.filter(e => exKey(e) === k && e.amount != null).map(e => e.amount));
    const anyLogged = pva.stages.some(r => r.actual) || pva.other.length > 0;
    const totA = k => total(pva.stages.filter(r => r.actual).map(r => exSum(r.actual.extras, k))
      .concat(pva.other.map(a => exSum(a.extras, k))).filter(v => v != null));
    const totP = k => total(pva.stages.map(r => exSum(r.planned.extras, k)).filter(v => v != null));
    const dx = v => Math.abs(v) >= 100 ? 0 : Math.abs(v) >= 10 ? 1 : 2;
    const pvx = (logged, act, plan) => {
      if (!logged) return `<span class="dim">${plan == null ? "–" : fx(plan, dx(plan))}</span>`;
      if (act == null && plan == null) return "–";
      const d = dx(act ?? plan);
      return `${act == null ? "–" : fx(act, d)}${plan == null ? "" : ` <span class="dim">/ ${fx(plan, d)}</span>`}`;
    };
    // a cell with its name for the cards on the phone; nil: nothing planned or logged (left out there)
    const cell = (l, html, tag = "td", at = "") => `<${tag} data-l="${esc(l)}"${/^(<[^>]*>)*–(<[^>]*>)*$/.test(html) ? ' class="nil"' : ""}${at}>${html}</${tag}>`;
    const colL = { kak: `Kakemai [${kit.U.g}]`, koji: `Koji [${kit.U.g}]`, water: `Water [${kit.U.ml}]` }, exL = c => c.name + (c.unit ? ` [${c.unit}]` : "");
    const mineral = c => {                           // dosed per litre of all water: the concentration reached
      const m = A.minerals.find(x => x.name === c.name && x.unit === c.unit);
      return m ? `Per litre of the water added: ${m.actual_per_l == null ? "–" : fx(m.actual_per_l, 3)} ${m.unit}/L (plan ${fx(m.planned_per_l, 3)})` : "";
    };

    function render() {
      if (!box.isConnected) return;
      box.innerHTML = `
        <section class="card">
          <div class="card-head"><div class="htitle"><h2>Stages &amp; additions</h2>
            <span class="help" data-tip="Logged additions against the plan. Rice and koji count as dry rice: amounts weighed from a lot are converted with the lot's own weight gain. Extras (acid, salts, yeast, …) have a column each, logged / plan. Once every stage is logged, ⓘ in the total row shows the concentration per litre of the water added. Once additions are logged, dissolution uses the amounts actually added, Tomezoe sets moromi day 1, and ΔBé over an addition is marked with a drop.">?</span></div>
            <div class="headbtns"><button id="aAdd" class="need-doc">+ Addition</button></div></div>
          <div id="aForm"></div>
          <div class="tablewrap"><table class="list mtable cards pva">
            <thead><tr><th>Stage</th><th>Plan day [d]</th><th>Logged</th><th title="dry rice, logged / plan">Kakemai [${kit.U.g}]</th>
              <th title="dry rice, logged / plan">Koji [${kit.U.g}]</th><th title="logged / plan">Water [${kit.U.ml}]</th>
              ${exCols.map(c => `<th class="exh" title="logged / plan">${esc(c.name)}${c.unit ? ` [${esc(c.unit)}]` : ""}</th>`).join("")}</tr></thead>
            <tbody>${pva.stages.map(r => {
              const a = r.actual;
              return `<tr data-stage="${esc(r.name)}"${a ? ` data-add="${a.ids[0]}"` : ""}>
                <td class="nm"><b>${esc(r.name)}</b></td><td data-l="Plan day">${fx(r.day, 0)}</td>
                <td class="logd">${a ? a.ids.map(eid => { const e = A.additions.find(x => x.id === eid);
                  return e ? `<span class="evlink" data-ev="${eid}" title="Open this entry">${fmtDate(e.ts)}</span> <span class="dim">day ${fx(e.day, 1)}</span>` : ""; }).join("<br>") : ""}
                  ${!a || (a.water_ml == null && a.kakemai_g == null && a.koji_g == null && (r.planned.water_ml || r.planned.kakemai_g || r.planned.koji_g))
                    ? '<button class="x log need-doc" title="Log the rice, koji and water of this stage">log</button>' : ""}</td>
                ${cell(colL.kak, pv(a && a.kakemai_g, r.planned.kakemai_g))}${cell(colL.koji, pv(a && a.koji_g, r.planned.koji_g))}
                ${cell(colL.water, pv(a && a.water_ml, r.planned.water_ml))}
                ${exCols.map(c => cell(exL(c), pvx(!!a, a && exSum(a.extras, c.k), exSum(r.planned.extras, c.k)))).join("")}</tr>`;
            }).join("")}
            ${pva.other.map(a => `<tr data-add="${a.id}"><td class="nm">${esc(a.stage || "Other")}</td>${cell("Plan day", "–")}
              <td class="logd">${fmtDate(a.ts)} <span class="dim">day ${fx(a.day, 1)}</span></td>
              ${cell(colL.kak, kit.U.n(a.kakemai_dry_g))}${cell(colL.koji, kit.U.n(a.koji_dry_g))}${cell(colL.water, kit.U.n(a.water_ml))}
              ${exCols.map(c => cell(exL(c), pvx(true, exSum(a.extras, c.k), null))).join("")}</tr>`).join("")}</tbody>
            <tfoot><tr><th class="nm">Total</th><th></th><th></th>
              ${cell(colL.kak, pv(pva.actual.kakemai_g, pva.planned.kakemai_g), "th")}${cell(colL.koji, pv(pva.actual.koji_g, pva.planned.koji_g), "th")}
              ${cell(colL.water, pv(pva.actual.water_ml, pva.planned.water_ml), "th")}
              ${exCols.map(c => { const m = mineral(c);
                return cell(exL(c), pvx(anyLogged, totA(c.k), totP(c.k)) + (m ? ' <span class="dim">ⓘ</span>' : ""), "th", m ? ` title="${esc(m)}"` : ""); }).join("")}</tr></tfoot>
          </table></div>
        </section>`;
      $("aAdd").onclick = () => open({ stage: null });
      box.querySelectorAll("tr[data-stage], tr[data-add]").forEach(tr => tr.onclick = ev => {
        const one = ev.target.closest("[data-ev]");                 // one of several entries of the stage
        if (ev.target.closest("button.log")) open({ stage: tr.dataset.stage });       // its rice and water still to log
        else if (one) open(A.additions.find(a => a.id === +one.dataset.ev));
        else if (tr.dataset.add) open(A.additions.find(a => a.id === +tr.dataset.add));
        else if (CAN("document")) open({ stage: tr.dataset.stage });
      });
      if (form) open(form.a, true);
    }

    function open(a, keep) {
      if (!kit.INV) { loadInv().then(() => open(a, keep)); return; }
      form = { a };
      const fb = $("aForm"), isNew = a.id == null;
      const kLots = A.lots.filter(l => l.kind === "kakemai"), jLots = A.lots.filter(l => l.kind === "koji");
      const inPlan = names.includes(a.stage);
      // stage null = not chosen yet (take the next one due), "" = other
      const st = inPlan ? a.stage : isNew && a.stage == null ? nextStage() : null;
      const row = st ? pva.stages.find(r => r.name === st) || {} : {}, planned = row.planned || null;
      // a task adding one addition: just it; the stage's own: the additions planned with it (same day), not logged yet
      const only = isNew && a.add && planned ? planned.extras.filter(e => e.id === a.add) : null;
      const logged = new Set(row.actual ? row.actual.extras.map(e => e.name) : []);
      const ex = e => ({ ...e, amount: +e.amount.toFixed(2) });
      let d = a;
      if (only) {
        d = { stage: st, water_ml: null, kakemai_lot: null, kakemai_g: null, koji_lot: null, koji_g: null,
              extras: only.map(ex), note: "" };
      } else if (isNew) {                              // prefill from the plan and the lots
        const remaining = l => l.latest_g - l.used_g;
        const kl = kLots.filter(l => remaining(l) > 1).find(l => st && l.name.toLowerCase().includes(st.toLowerCase().slice(0, 4)));
        const jl = jLots.filter(l => remaining(l) > 1).pop();
        d = { stage: st || a.stage || "", water_ml: planned ? Math.round(planned.water_ml) : null,
              kakemai_lot: kl ? kl.id : null, kakemai_g: kl ? Math.round(remaining(kl)) : planned ? Math.round(planned.kakemai_g) : null,
              koji_lot: jl ? jl.id : null, koji_g: planned ? Math.round(planned.koji_g / (jl ? jl.dry_per_g : 1)) : null,
              extras: planned ? planned.extras.filter(e => !+e.offset && !logged.has(e.name)).map(ex) : [],
              note: "" };
      }
      const plannedNames = planned ? planned.extras.map(e => e.name) : [];
      const extras = d.extras.map(e => ({ ...e, on: true }))      // the other planned ones, not ticked
        .concat(planned && !only ? planned.extras.filter(e => !d.extras.some(x => x.name === e.name)).map(e => ({ ...ex(e), on: false })) : []);
      const v = n => n == null ? "" : n;
      const lotSel = (id, lots, sel) => `<select id="${id}"><option value="">— dry rice —</option>${lots.map(l =>
        `<option value="${l.id}"${l.id === sel ? " selected" : ""}>${esc(l.name)} (${l.latest_stage || "dry"})</option>`).join("")}</select>`;
      fb.innerHTML = `
        <div class="mform">
          <div class="mgroups">
            <div class="mgroup"><h3>${only ? esc(only.map(e => e.name).join(", ") || "Addition") : isNew ? "New addition" : "Addition"}</h3>
              <label>Stage<select id="aStage">${names.map(n => `<option${n === d.stage ? " selected" : ""}>${esc(n)}</option>`).join("")}
                <option value=""${names.includes(d.stage) ? "" : " selected"}>other …</option></select></label>
              <label id="aOtherL"${names.includes(d.stage) ? " hidden" : ""}>Name<input id="aOther" class="txt" value="${esc(names.includes(d.stage) ? "" : d.stage)}" placeholder="e.g. Yodan"></label>
              <label>Date &amp; time<input type="datetime-local" id="aTs" value="${localInput(a.ts || Date.now() / 1000)}"></label>
              <label>Water [${kit.U.ml}]<input type="number" step="${kit.U.step(1)}" id="aWater" value="${kit.U.inp(d.water_ml)}"></label>
              <div class="sub">${planned ? `plan ${kit.U.v(planned.water_ml)}` : ""}</div>
              <div class="sub" id="aWOut"></div>
              <div id="aWF"></div>
            </div>
            <div class="mgroup"><h3>Kakemai</h3>
              <label>From lot${lotSel("aKLot", kLots, d.kakemai_lot)}</label>
              <label>Amount [${kit.U.g}]<input type="number" step="${kit.U.step(1)}" id="aKG" value="${kit.U.inp(d.kakemai_g)}"></label>
              <div class="sub" id="aKOut"></div>
            </div>
            <div class="mgroup"><h3>Koji</h3>
              <label>From lot${lotSel("aJLot", jLots, d.koji_lot)}</label>
              <label>Amount [${kit.U.g}]<input type="number" step="${kit.U.step(1)}" id="aJG" value="${kit.U.inp(d.koji_g)}"></label>
              <div class="sub" id="aJOut"></div>
            </div>
            <div class="mgroup"><h3>Extras</h3>${LOTS_HINT}
              <div id="aEx">${extras.map((e, i) => exRow(e, i, plannedNames.includes(e.name))).join("")}</div>
              <button class="x" id="aExAdd" type="button">+ extra</button>
            </div>
          </div>
          <label class="notes">Note<textarea id="aNote" rows="2">${esc(a.note || "")}</textarea></label>
          <div class="btns"><button id="aSave" class="go">Save</button><button id="aCancel">Cancel</button>
            ${isNew ? "" : '<button id="aDel" class="stop">Delete</button>'}</div>
        </div>`;
      const lotOf = id => A.lots.find(l => l.id === +$(id).value);
      const hint = () => {
        // water alone: what it does right away (dilution), from the last measurement (sake/analysis.py now_basis)
        const N = A.now, w = kit.U.read($("aWater").value) || 0, rice = (kit.U.read($("aKG").value) || 0) + (kit.U.read($("aJG").value) || 0);
        const at = new Date($("aTs").value).getTime() / 1000;
        let wt = "";
        if (isNew && N && N.water_l > 0 && w > 0 && !rice && !(at < N.ts)) {
          const f = N.water_l / (N.water_l + w / 1000), sg = 1 + (N.sg - 1) * f, be = (1 - 1 / sg) * 144.3;
          wt = `${ico("water")} right after mixing: Baumé <b>${fx(N.baume, 2)} → ${fx(be, 2)}</b>`
            + (N.abv != null ? ` · ABV <b>${fx(N.abv, 1)} → ${fx(N.abv * f, 1)} %</b>` : "")
            + ` · from the measurement of ${fmtDate(N.ts)}`;
        }
        $("aWOut").innerHTML = wt;
        const p = (pva.stages.find(r => r.name === $("aStage").value) || {}).planned || null;
        [["aKLot", "aKG", "aKOut", "kakemai_g"], ["aJLot", "aJG", "aJOut", "koji_g"]].forEach(([ls, gs, os, key]) => {
          const l = lotOf(ls), g = kit.U.read($(gs).value);
          const dry = g == null ? null : g * (l ? l.dry_per_g : 1);
          let t = dry == null ? "" : `≙ <b>${kit.U.m(dry)}</b> dry rice`;
          if (p) t += `${t ? " · " : ""}plan ${kit.U.m(p[key])}` + (l ? ` → weigh <b>${kit.U.m(p[key] / l.dry_per_g)}</b> of this lot` : "");
          if (l) t += ` · lot left ${kit.U.m(l.latest_g - l.used_g + (isNew ? 0 : (d[key.replace("_g", "_lot")] === l.id ? d[key] || 0 : 0)))}`;
          $(os).innerHTML = t;
        });
      };
      fb.querySelectorAll("input, select, textarea").forEach(el => el.addEventListener("input", () => { setDirty(true); hint(); }));
      const water = waterLots($("aWF"), { rows: d.water_from || [], total: () => kit.U.read($("aWater").value) || 0, plan: b.plan, fresh: isNew,
                                          onChange: () => setDirty(true) });
      $("aWater").addEventListener("input", () => water.refresh());
      $("aStage").onchange = () => {
        if (isNew) { open({ stage: $("aStage").value, ts: new Date($("aTs").value).getTime() / 1000 }, true); return; }
        $("aOtherL").hidden = names.includes($("aStage").value);
      };
      const exLots = new Map();                        // extra row -> its lot rows
      const mountEx = (row, e) => {
        const linked = itemOfUid(e.item), q = s => row.querySelector(s);
        const lr = lotRows(q(".exlots"), { want: ADD_CATS, prefer: linked ? [linked.id] : [], first: e.name,
          unit: () => q("[data-un]").value.trim() || "g", total: () => +q("[data-am]").value || 0, rows: e.lots || [],
          onChange: () => setDirty(true) });
        exLots.set(row, lr);
        q("[data-am]").addEventListener("input", () => lr.refresh());
        q("[data-un]").addEventListener("input", () => lr.refresh());
      };
      [...$("aEx").querySelectorAll(".exrow")].forEach((row, i) => mountEx(row, extras[i]));
      $("aExAdd").onclick = () => {
        $("aEx").insertAdjacentHTML("beforeend", exRow({ name: "", amount: null, unit: "g", on: true }, $("aEx").children.length, false));
        const row = $("aEx").lastElementChild;
        mountEx(row, { name: "", lots: [] });
        row.querySelector("[data-nm]").addEventListener("change", () => {     // a name typed: its item's lots
          const nm = row.querySelector("[data-nm]").value.trim();
          mountEx(row, { name: nm, lots: [] });
        });
      };
      const payload = () => ({
        ts: new Date($("aTs").value).getTime() / 1000, kind: "addition", note: $("aNote").value,
        data: {
          stage: $("aStage").value || $("aOther").value.trim(),
          water_ml: kit.U.read($("aWater").value), kakemai_lot: $("aKLot").value, kakemai_g: kit.U.read($("aKG").value),
          koji_lot: $("aJLot").value, koji_g: kit.U.read($("aJG").value),
          extras: [...$("aEx").querySelectorAll(".exrow")].filter(r => r.querySelector("[data-on]").checked).map(r => ({
            name: r.querySelector("[data-nm]").value, amount: r.querySelector("[data-am]").value, unit: r.querySelector("[data-un]").value,
            lots: exLots.has(r) ? exLots.get(r).read() : [], item: r.querySelector("[data-item]").value || null })),
          water_from: water.read(),
          ...(a.task ? { task: a.task } : {}),
        },
      });
      const close = () => { form = null; fb.innerHTML = ""; setDirty(false); };
      $("aCancel").onclick = close;
      $("aSave").onclick = async () => {
        const p = payload();
        if (isNaN(p.ts)) { alert("Pick a date and time."); return; }
        if (!p.data.stage) { alert("Pick a stage or name the addition."); return; }
        try {
          invAfter(isNew ? await api("POST", `/api/batches/${b.id}/events`, p)
            : await api("PUT", `/api/batches/${b.id}/events/${a.id}`, p, a.updated));
          close(); await reload();
        } catch (e) { fail(e); }
      };
      if ($("aDel")) $("aDel").onclick = async () => {
        if (!confirm(`Delete the ${a.stage} addition?`)) return;
        try { await api("DELETE", `/api/batches/${b.id}/events/${a.id}`); kit.INV = null; close(); await reload(); } catch (e) { fail(e); }
      };
      hint();
      if (!isNew) lockEntry(fb, a.id, "addition");
      if (!keep) fb.scrollIntoView({ behavior: "smooth", block: "start" });
    }

    function exRow(e, i, fromPlan) {
      return `<div class="exrow"><div class="exhead"><input type="checkbox" data-on${e.on ? " checked" : ""}><input type="hidden" data-item value="${esc(e.item || "")}">
        <input class="txt nm" data-nm value="${esc(e.name)}"${fromPlan ? " readonly" : ""} placeholder="name">
        <input type="number" step="any" data-am value="${e.amount ?? ""}"><input class="txt un" data-un value="${esc(e.unit || "g")}"></div>
        <div class="exlots"></div></div>`;
    }

    // first plan stage without a logged addition
    function nextStage() {
      const r = pva.stages.find(x => !x.actual);
      return r ? r.name : null;
    }

    render();
    // task: the schedule's task the entry does; add: the addition that task adds (the form has just it)
    return { open: (st, task, add) => open({ stage: st ?? null, ...(task ? { task } : {}), ...(add ? { add } : {}) }) };
  }

  // ───────────────────────────────────────── pressing, yield, dilution (sake/pressing.py)
  const LTR = v => v == null ? "–" : `${fx(v, 2)} L`;
  const YIELD_HELP = "Expected genshu: the plan's yield % of water + koji × 1.2 + kakemai × 1.4 in litres (the spreadsheet's reference volume), "
    + "amounts as logged, else the plan. Its ABV: the A/B line at the target Baumé, else the target ABV of the plan. "
    + "Log the pressed sake with its volume and ABV; several entries add up (e.g. free run and pressed), the ABV is averaged by volume. "
    + "The yield then shows against the plan, so you can adjust the template. "
    + "Dilution: water that brings the genshu to the bottling ABV; log it when added. Fermentation warnings end with pressing. "
    + "Pressing and dilution are logged under Stages → after pressing.";

  function yieldCard(box, b, A) {
    const Y = A.yield, P = Y.pressed, D = Y.dilution, E = Y.expected;
    const endLow = endName(b.plan).toLowerCase();
    const grainLbl = Y.grain_g > 0 ? "rice + grain" : "rice";       // additions marked as grain (nuruk …)
    const tile = (lbl, val, sub) => `<div class="stat"><div class="lbl">${lbl}</div><div class="val">${val}</div><div class="sub">${sub}</div></div>`;
    function tiles() {
      const t = [];
      if (!P) {
        t.push(tile("Genshu · expected", LTR(E.volume_l), `${fx(Y.yield_pct_plan, 0)} % of ${LTR(Y.base_l)}`));
        t.push(tile(`ABV at ${esc(endName(b.plan).toLowerCase())}`, E.abv == null ? "–" : `${fx(E.abv, 1)} %`,
          E.abv_source === "forecast" ? "forecast (A/B line)" : "target ABV of the plan"));
        t.push(tile(`Water to ${fx(Y.bottling_abv, 1)} %`, LTR(E.water_l), E.final_l == null ? "" : `→ ${LTR(E.final_l)} diluted`));
      } else {
        t.push(tile("Genshu", LTR(P.volume_l), `${fx(P.yield_pct, 0)} % yield (plan ${fx(Y.yield_pct_plan, 0)} %)`
          + (P.l_per_kg_rice != null ? ` · ${fx(P.l_per_kg_rice, 2)} L per kg ${grainLbl}` : "")));
        t.push(tile("ABV", P.abv == null ? "–" : `${fx(P.abv, 1)} %`, P.abv_source === "measured" ? `measured at ${esc(endLow)}`
          : P.abv_source ? `last measurement (none entered at ${esc(endLow)})` : `enter it with the ${esc(endLow)}`));
        if (P.kasu_g != null) t.push(tile("Sake kasu", `${fx(P.kasu_g / 1000, 2)} kg`, P.kasu_pct != null ? `${fx(P.kasu_pct, 0)} % of the ${grainLbl}` : ""));
        const tgt = `${fx(D.target_abv, 1)} %`;
        if (D.added_l > 0) t.push(tile(`Diluted to ${tgt}`, LTR(D.final_l), `${LTR(D.added_l)} water added`
          + (D.final_abv != null ? ` · ${fx(D.final_abv, 1)} % ${D.final_abv_source}` : "")
          + (D.open_l > 0.02 ? ` · ${LTR(D.open_l)} still to add` : "")));
        else t.push(tile(`Water to ${tgt}`, LTR(D.water_l), D.water_l == null ? "needs the ABV" : `→ ${LTR(P.volume_l + D.water_l)} diluted`));
      }
      return `<div class="stats">${t.join("")}</div>`;
    }

    box.innerHTML = `<section class="card">
      <div class="card-head"><div class="htitle"><h2>Yield</h2><span class="help" data-tip="${esc(YIELD_HELP)}">?</span></div></div>
      ${tiles()}
    </section>`;
  }

  // the form for a pressing or a dilution (After the pressing, sake/pressing.py); ev.task: the schedule task it does
  function pressForm(fb, b, A, ev, reload, onClose, keep) {
    const Y = A.yield, P = Y.pressed, D = Y.dilution, endLow = endName(b.plan).toLowerCase();
    const lastAbv = (() => { const r = [...A.rows].reverse().find(x => !x.excluded && x.abv != null); return r ? r.abv : null; })();
    {
      const isNew = ev.id == null, press = ev.kind === "press";
      const v = x => x == null ? "" : x;
      const x = isNew ? (press ? {} : { water_ml: D && D.open_l ? Math.round(D.open_l * 1000) : null,
                                       target_abv: D ? D.target_abv : Y.bottling_abv }) : ev.data || {};
      fb.innerHTML = `<div class="mform"><div class="mgroups"><div class="mgroup">
          <h3>${press ? esc(endName(b.plan)) : "Dilution"}</h3>
          <label>Date &amp; time<input type="datetime-local" id="yTs" value="${localInput(ev.ts || Date.now() / 1000)}"></label>
          ${press ? `<label>Pressed sake [L]<input type="number" step="0.01" id="yVol" value="${v(x.volume_l)}"></label>
            <label>ABV [%]<input type="number" step="0.1" id="yAbv" value="${v(x.abv)}"${lastAbv != null ? ` placeholder="last measured ${fx(lastAbv, 1)}"` : ""}></label>
            <label>Sake kasu [${kit.U.g}]<input type="number" step="${kit.U.step(1)}" id="yKasu" value="${kit.U.inp(x.kasu_g)}"></label>
            ${products("kasu").length || x.kasu_item || kit.INV.items.length ? `<label>Kasu into the inventory${productSelect('id="yKasuItem"', "kasu",
              isNew ? ((products("kasu")[0] || {}).id || "") : x.kasu_item, "Sake kasu")}</label>` : ""}`
          : `<label>Water added [${kit.U.ml}]<input type="number" step="${kit.U.step(1)}" id="yWater" value="${kit.U.inp(x.water_ml)}"></label>
            <label>Bottling ABV [%]<input type="number" step="0.1" id="yTgt" value="${v(x.target_abv)}"></label>
            <label>ABV measured afterwards [%]<input type="number" step="0.1" id="yAbv" value="${v(x.abv)}"></label>
            <div class="sub" id="yCalc"></div>
            <div id="yWF"></div>`}
        </div></div>
        <label class="notes">Note<textarea id="yNote" rows="2">${esc(ev.note || "")}</textarea></label>
        <div class="btns"><button id="ySave" class="go">Save</button><button id="yCancel">Cancel</button>
          ${isNew ? "" : '<button id="yDel" class="stop">Delete</button>'}</div></div>`;
      const calc = () => {                              // water for the whole genshu to the chosen ABV
        if (press || !$("yCalc")) return;
        const t = +$("yTgt").value;
        $("yCalc").innerHTML = P && P.abv != null && t > 0
          ? `${fx(P.volume_l, 2)} L at ${fx(P.abv, 1)} % → ${fx(t, 1)} %: <b>${kit.U.v(Math.max(0, P.volume_l * (P.abv / t - 1)) * 1000)}</b> water in total` : "";
      };
      fb.querySelectorAll("input, textarea").forEach(el => el.addEventListener("input", () => { setDirty(true); calc(); }));
      const water = $("yWF") ? waterLots($("yWF"), { rows: x.water_from || [], total: () => kit.U.read($("yWater").value) || 0, fresh: isNew,
                                                     onChange: () => setDirty(true) }) : null;
      if (water) $("yWater").addEventListener("input", () => water.refresh());
      calc();
      const close = () => { fb.innerHTML = ""; setDirty(false); onClose(); };
      $("yCancel").onclick = close;
      $("ySave").onclick = async () => {
        const ts = new Date($("yTs").value).getTime() / 1000;
        if (isNaN(ts)) { alert("Pick a date and time."); return; }
        const kasuItem = $("yKasuItem") ? ($("yKasuItem").value === "new" ? "new" : +$("yKasuItem").value || null) : (x.kasu_item || null);
        const data = press ? { volume_l: $("yVol").value, abv: $("yAbv").value, kasu_g: kit.U.read($("yKasu").value), kasu_item: kasuItem }
          : { water_ml: kit.U.read($("yWater").value), target_abv: $("yTgt").value, abv: $("yAbv").value, water_from: water ? water.read() : [] };
        const task = ev.task || x.task;                  // the schedule task it does
        const body = { ts, kind: ev.kind, data: { ...data, ...(task ? { task } : {}) }, note: $("yNote").value };
        try {
          invAfter(isNew ? await api("POST", `/api/batches/${b.id}/events`, body)
            : await api("PUT", `/api/batches/${b.id}/events/${ev.id}`, body, ev.updated));
          close(); await reload();
        } catch (e) { fail(e); }
      };
      if ($("yDel")) $("yDel").onclick = async () => {
        if (!confirm(`Delete this ${press ? endLow : "dilution"}?`)) return;
        try { await api("DELETE", `/api/batches/${b.id}/events/${ev.id}`); kit.INV = null; close(); await reload(); } catch (e) { fail(e); }
      };
      if (!isNew) lockEntry(fb, ev.id, press ? endLow : "dilution");
      if (!keep) fb.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }

  Object.assign(kit, { additionsCard, LTR, yieldCard, pressForm });
})();
