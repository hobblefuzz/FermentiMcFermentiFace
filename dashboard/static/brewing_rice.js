"use strict";
// Rice lots and koji runs of a batch.
(() => {
  const kit = window.brewingKit;
  const { $, rgbaV, esc, fx, pad, fmtDate, localInput, api, fail, byOf, lockEntry, setDirty, LOTS_HINT, COL, signed,
    WD, invOf, loadInv, invChoices, fefoItem, itemOfUid, kinDose, lotInfo, lotRows, lotMark, invAfter } = kit;

  // ───────────────────────────────────────── rice lots
  // Lots of kakemai or koji: dry input, then gross weight minus tares after
  // soaking, steaming (and for koji: dekoji, drying). Gains are compared with
  // the plan's rice targets. Rendered for planned and started batches.
  const LOT_STAGES = { kakemai: ["soaked", "steamed"], koji: ["soaked", "steamed", "dekoji", "dried"] };
  let lotsHook = null;                                 // the rice lots card shown: redraw on timer changes (timers.js)
  document.addEventListener("timerschanged", e => { if (lotsHook) lotsHook(e.detail || {}); });
  const STAGE_LBL = { soaked: "Soaked", steamed: "Steamed", dekoji: "Dekoji", dried: "Dried" };

  function lotsCard(box, b, ins, getLots, reload) {
    let form = null, quick = null;                  // quick: {id, st} while a weight is entered inline
    let qtimer = null;                              // {id, k} while a soak / steam timer is set up inline
    const T = window.Timers;
    const STAGES = ["soaked", "steamed", "dekoji", "dried"];
    const KIND_LBL = { kakemai: "Kakemai", koji: "Koji" };
    const rt = () => b.plan.rice;
    const TARGETS = [["soaked", "Gain soaked [%]", "1"], ["steamed", "Gain steamed [%]", "1"],
                     ["dekoji", "Gain koji after dekoji [%]", "1"], ["dried", "Gain koji dried [%]", "1"]];
    const v = n => n == null ? "" : n;

    function help() {
      const r = rt();
      return "One lot per portion of rice you soak and steam: kakemai per stage, koji per koji run. "
        + "Net = gross − the tares you tick. Gains are compared with the targets (under Targets in this card, taken from the template); more than 5 points off is marked. "
        + "Click a weight, a time (or –) to enter it quickly, the name to edit the whole lot. "
        + `Soak and steam times are recorded per lot; new ones start with the template's guide (soak ${fx(r.soak_h, 1)} h, steam ${fx(r.steam_min, 0)} min), a shorter steaming is marked. `
        + `Targets: soaked ${signed(r.soaked, 0)} %, steamed ${signed(r.steamed, 0)} %, koji after dekoji ${signed(r.dekoji, 0)} %, dried ${signed(r.dried, 0)} %. `
        + "Added: how much of the lot went into the moromi with logged additions (From lot), out of its last weight.";
    }

    // the lot as stored (the API adds net weights and the report)
    const raw = x => ({ kind: x.kind, name: x.name, input_g: x.input_g, soak_h: x.soak_h, steam_min: x.steam_min, run: x.run,
      ...invOf(x), weights: Object.fromEntries(Object.entries(x.weights).map(([st, w]) =>
        [st, { gross_g: w.gross_g, tares: w.tares, ...(w.ts ? { ts: w.ts } : {}) }])) });

    function cell(x, st) {
      if (!LOT_STAGES[x.kind].includes(st)) return '<td class="na"></td>';
      const w = x.weights[st], r = x.report[st];
      const tip = w ? `${kit.U.m(w.gross_g)} − ${w.tares.map(t => `${t.name} ${kit.U.m(t.g)}`).join(" − ") || "no tare"}${w.ts ? " · " + fmtDate(w.ts) : ""}`
        : `Enter the ${STAGE_LBL[st].toLowerCase()} weight`;
      const off = r && r.diff_pct != null && Math.abs(r.diff_pct) > 5;
      const on = quick && quick.id === x.id && quick.st === st;
      return `<td class="wcell${on ? " on" : ""}" data-q="${x.id}:${st}" title="${esc(tip)}">${!w ? "–"
        : `${kit.U.n(w.net_g)} <span class="dim${off ? " warnc" : ""}">${r ? signed(r.gain_pct, 1) + " %" : ""}</span>`}</td>`;
    }

    function timeCell(x, st) {
      const [k] = TIME[st], val = x[k], r = rt();
      const t = T && T.forLot(x.id, k);
      if (t) return `<td class="tcell run" data-tlot="${t.id}" title="${esc(t.label)}: click to stop">${ico("timer")} <span data-tdisp="${t.id}"></span></td>`;
      const short = k === "steam_min" && val != null && val < r.steam_min;
      const on = quick && quick.id === x.id && quick.st === st;
      const play = T && val == null && !x.weights[st] && MINE(byOf(x.id))
        ? ` <button class="tplay" data-tplay="${x.id}:${k}" title="Start a ${k === "soak_h" ? "soak" : "steam"} timer">▶</button>` : "";
      return `<td class="wcell${on ? " on" : ""}${short ? " warnc" : ""}" data-q="${x.id}:${st}"
        title="${short ? `shorter than the guide (${fx(r.steam_min, 0)} min)` : `Enter with the ${STAGE_LBL[st].toLowerCase()} weight`}">${val == null ? "–" : fx(val, k === "soak_h" ? (val < 1 ? 2 : 1) : val < 10 && val % 1 ? 1 : 0)}${play}</td>`;
    }

    // a soak / steam timer for a lot, set up in a row below it (timers.js runs it)
    const timerRow = x => {
      const k = qtimer.k, soak = k === "soak_h", g = rt()[k];
      return `<tr class="qrow"><td colspan="11"><div class="wrow qform tform" id="tForm">
        <div class="wlbl">${esc(x.name)} · ${soak ? "Soak" : "Steam"} timer <span class="dim">guide ${fx(g, soak ? 1 : 0)} ${soak ? "h" : "min"}</span></div>
        <label class="gross">Duration [min]<input type="number" id="tDur" min="1" step="1" value="${Math.round(soak ? g * 60 : g)}"></label>
        <label class="gross">Reminder [min before]<input type="number" id="tRem" min="0" step="1" placeholder="none"></label>
        <label class="chk"><input type="checkbox" id="tWatch"> Stopwatch (no fixed end)</label>
        <div class="qbtns"><button id="tGo" class="go">▶ Start</button><button id="tNo">Cancel</button></div>
        <div class="sub dim">Runs on the dashboard, also with the browser closed; a push when it runs out (System → Notifications).
          Stopping it records the time in the lot.</div>
      </div></td></tr>`;
    };

    // tares offered for one stage: the lot's own (ticked) + the rest of the library;
    // a stage weighed for the first time starts with the tares of the previous lot of the same kind
    function tareList(x, st) {
      const own = ((x.weights || {})[st] || {}).tares;
      const prev = !own ? [...getLots()].reverse().find(l => l.id !== x.id && l.kind === x.kind && l.weights[st]) : null;
      const ticked = own || (prev ? prev.weights[st].tares : []);
      const lib = ins.tares.filter(t => !ticked.some(o => o.name === t.name));
      return ticked.map(t => ({ ...t, on: true })).concat(lib.map(t => ({ name: t.name, g: t.g, on: false })));
    }
    const taresHtml = (x, st) => tareList(x, st).map((t, i) => `
      <label class="tare"><input type="checkbox" data-tare="${st}" data-i="${i}" data-name="${esc(t.name)}"${t.on ? " checked" : ""}>
        ${esc(t.name)} <input type="number" step="${kit.U.step(1)}" data-tg="${st}" data-i="${i}" value="${kit.U.inp(t.g)}"></label>`).join("")
      || '<span class="dim">no tares — add them under Instruments</span>';
    const readTares = (el, st) => [...el.querySelectorAll(`[data-tare="${st}"]:checked`)].map(cb => ({
      name: cb.dataset.name, g: kit.U.read(el.querySelector(`[data-tg="${st}"][data-i="${cb.dataset.i}"]`).value) || 0 }));
    // soaking / steaming time, entered with the weighing after that step; a step
    // weighed for the first time starts with the template's guide value
    const TIME = { soaked: ["soak_h", "Soak [h]", "0.5"], steamed: ["steam_min", "Steam [min]", "5"] };
    const timeIn = (x, st) => {
      if (!TIME[st]) return "";
      const [k, l, step] = TIME[st];
      const val = x[k] != null ? x[k] : (x.weights || {})[st] ? "" : rt()[k];
      return `<label class="gross">${l}<input type="number" step="${step}" data-time="${k}" value="${v(val)}"></label>`;
    };
    const readTime = (el, d) => el.querySelectorAll("[data-time]").forEach(i => {
      if (i.value === "") delete d[i.dataset.time]; else d[i.dataset.time] = +i.value; });
    // "Gross − tare = net": one weighing line, used by the quick entry and the full form
    const weighLine = (x, st) => `${timeIn(x, st)}
      <label class="gross">Gross [${kit.U.g}]<input type="number" step="${kit.U.step(1)}" data-gross="${st}" value="${kit.U.inp(((x.weights || {})[st] || {}).gross_g)}"></label>
      <span class="op">−</span><span class="oplbl">Tare</span>
      <div class="tares">${taresHtml(x, st)}</div>
      <span class="op">=</span><div class="wout" data-wout="${st}"><span class="dim">net</span></div>`;
    const outHtml = (w, rep) => !w ? '<span class="dim">net</span>'
      : `net <b>${kit.U.m(w.net_g)}</b>` + (rep ? ` · <b class="${Math.abs(rep.diff_pct) > 5 ? "warnc" : ""}">${signed(rep.gain_pct, 1)} %</b> <span class="dim">(${signed(rep.diff_pct, 1)} vs. target)</span>` : "");

    function render() {
      if (!box.isConnected) return;
      const lots = getLots(), r = rt();
      box.innerHTML = `
        <section class="card">
          <div class="card-head"><div class="htitle"><h2>Rice lots</h2>
            <span class="help" data-tip="${esc(help())}">?</span></div>
            <div class="headbtns"><button id="lAdd" class="need-doc">+ Rice lot</button></div></div>
          <details class="bset calib"><summary>Targets</summary>
            <div class="mgroups"><div class="mgroup">
              ${TARGETS.map(([k, l, step]) => `<label>${l}<input type="number" step="${step}" id="rt_${k}" value="${r[k]}"></label>`).join("")}
            </div></div>
            <div class="btns need-write"><button id="rtSave" class="go">Save targets</button></div>
          </details>
          <div id="lForm"></div>
          ${lots.length ? `<div class="tablewrap"><table class="list mtable lots">
            <thead><tr><th>Lot</th><th>Kind</th><th>Date</th><th>Dry [${kit.U.g}]</th>
              ${STAGES.map(st => (st === "soaked" ? `<th title="guide ${fx(r.soak_h, 1)} h">Soak [h]</th>` : st === "steamed" ? `<th title="guide ${fx(r.steam_min, 0)} min">Steam [min]</th>` : "")
                + `<th title="net weight and gain (target ${signed(r[st], 0)} %)">${STAGE_LBL[st]} [${kit.U.g}]</th>`).join("")}
              <th title="Weighed into the moromi from this lot (Stages &amp; additions → From lot), out of the lot's last weight">Added [${kit.U.g}]</th></tr></thead>
            <tbody>${lots.map(x => `<tr data-lot="${x.id}">
              <td class="nm lname">${esc(x.name)}${lotMark([...(x.lots || []), ...(x.kin_lots || [])])}</td><td>${x.kind}</td><td>${fmtDate(x.ts)}</td><td>${kit.U.n(x.input_g)}</td>
              ${STAGES.map(st => (TIME[st] ? timeCell(x, st) : "") + cell(x, st)).join("")}
              <td${x.used_g ? ` title="${kit.U.m(x.used_g)} of ${kit.U.m(x.latest_g)} (${x.latest_stage || "dry"}) added · ${kit.U.m(Math.max(0, x.latest_g - x.used_g))} left"` : ""}>${x.used_g ? kit.U.n(x.used_g) + ` <span class="dim">/ ${kit.U.n(x.latest_g)}</span>` : "–"}</td></tr>
              ${qtimer && qtimer.id === x.id ? timerRow(x) : ""}
              ${quick && quick.id === x.id ? `<tr class="qrow"><td colspan="11"><div class="wrow qform" id="qForm">
                <div class="wlbl">${esc(x.name)} · ${STAGE_LBL[quick.st]} <span class="dim">target ${signed(r[quick.st], 0)} %</span></div>
                ${weighLine(x, quick.st)}
                <div class="qbtns"><button id="qSave" class="go">Save</button><button id="qCancel">Cancel</button></div>
              </div></td></tr>` : ""}`).join("")}
            </tbody></table></div>` : '<p class="hint">No rice lots yet.</p>'}
        </section>`;
      $("lAdd").onclick = () => open(null);
      box.querySelectorAll("tr[data-lot] td:not(.wcell)").forEach(td => td.onclick = () =>
        open(getLots().find(x => x.id === +td.parentElement.dataset.lot)));
      if (!CAN("write")) box.querySelectorAll("details.calib input").forEach(el => { el.disabled = true; });
      box.querySelectorAll("td.wcell").forEach(td => td.onclick = () => {
        const [id, st] = td.dataset.q.split(":");
        if (!MINE(byOf(id))) { open(getLots().find(x => x.id === +id)); return; }   // another's lot: its form, read only
        quick = quick && quick.id === +id && quick.st === st ? null : { id: +id, st };
        qtimer = null;
        render();
      });
      box.querySelectorAll("[data-tplay]").forEach(bt => bt.onclick = e => {
        e.stopPropagation();
        const [id, k] = bt.dataset.tplay.split(":");
        qtimer = qtimer && qtimer.id === +id && qtimer.k === k ? null : { id: +id, k };
        quick = null;
        render();
      });
      box.querySelectorAll("td[data-tlot]").forEach(td => td.onclick = () => T.askStop(td.dataset.tlot));
      if (qtimer) wireTimer();
      $("rtSave").onclick = async () => {
        const rice = Object.fromEntries(TARGETS.map(([k]) => [k, $("rt_" + k).value]));
        try {
          const nb = await api("PUT", `/api/batches/${b.id}/rice`, { rice }, b.rev);
          b.plan.rice = nb.plan.rice; b.rev = nb.rev;
          setDirty(false);
          await reload();
        } catch (e) { fail(e); }
      };
      box.querySelectorAll("details.calib input").forEach(el => el.addEventListener("input", () => setDirty(true)));
      if (quick) wireQuick();
      if (form) open(form.lot, true);
    }

    function wireTimer() {
      const x = getLots().find(l => l.id === qtimer.id), el = $("tForm");
      if (!x || !el) { qtimer = null; return; }
      const wrap = el.closest(".tablewrap");               // keep it in view while the table scrolls sideways
      const fit = () => { el.style.width = (wrap.clientWidth - 2) + "px"; };
      fit();
      new ResizeObserver(fit).observe(wrap);
      $("tWatch").onchange = () => { $("tDur").disabled = $("tRem").disabled = $("tWatch").checked; };
      $("tNo").onclick = () => { qtimer = null; render(); };
      $("tGo").onclick = async () => {
        const watch = $("tWatch").checked, min = +$("tDur").value, r = +$("tRem").value;
        if (!watch && !(min > 0)) { alert("Enter the duration in minutes."); return; }
        try {
          await T.start({ batch_id: b.id, lot: x.id, field: qtimer.k, mode: watch ? "stopwatch" : "countdown",
                          duration_s: watch ? null : min * 60, remind_s: !watch && r > 0 ? r * 60 : null });
          qtimer = null; render();
        } catch (e) { fail(e); }
      };
      $("tDur").focus({ preventScroll: true });
    }
    // timers started / stopped (here or elsewhere): redraw; a time recorded into a lot of this batch: reload
    lotsHook = async d => {
      if (!box.isConnected) return;
      if (d.recorded && d.batch_id === b.id) { await reload(); return; }
      if (!quick && !form) render();
    };

    // quick entry of one weighing, right below the lot
    function wireQuick() {
      const el = $("qForm"), x = getLots().find(l => l.id === quick.id), st = quick.st;
      if (!el || !x) { quick = null; return; }
      const wrap = el.closest(".tablewrap");               // keep it in view while the table scrolls sideways
      const fitQ = () => { el.style.width = (wrap.clientWidth - 2) + "px"; };
      fitQ();
      new ResizeObserver(fitQ).observe(wrap);
      const draft = () => {
        const d = raw(x), g = el.querySelector(`[data-gross="${st}"]`).value;
        if (g === "") delete d.weights[st];
        else d.weights[st] = { gross_g: kit.U.read(g), tares: readTares(el, st), ts: Date.now() / 1000 };
        readTime(el, d);
        return d;
      };
      let pt = null;
      const preview = () => {
        clearTimeout(pt);
        pt = setTimeout(async () => {
          try {
            const r = await api("POST", "/api/sake/rice", { data: draft(), plan: { rice: rt() } });
            el.querySelector(`[data-wout="${st}"]`).innerHTML = outHtml(r.weights[st], r.report[st]);
          } catch (e) { /* keep */ }
        }, 200);
      };
      el.querySelectorAll("input").forEach(i => i.addEventListener("input", () => { setDirty(true); preview(); }));
      const close = () => { quick = null; setDirty(false); render(); };
      $("qCancel").onclick = close;
      const save = async () => {
        try {
          await api("PUT", `/api/batches/${b.id}/events/${x.id}`, { data: draft() }, x.updated);
          quick = null; setDirty(false); await reload();
        } catch (e) { fail(e); }
      };
      $("qSave").onclick = save;
      const gross = el.querySelector(`[data-gross="${st}"]`);
      gross.addEventListener("keydown", e => { if (e.key === "Enter") save(); if (e.key === "Escape") close(); });
      preview();
      gross.focus({ preventScroll: true });
    }

    // a new lot: the lots of the items the plan links (first-expired first), else of the item the batch took
    // last (its next lot when that one is used up); koji-kin by the plan's dosage per kg koji rice
    const lastLot = (k, kind) => {
      const l = [...getLots()].reverse().find(l => (l[k] || []).some(r => r.inv_lot) && (!kind || l.kind === kind));
      return l ? [...l[k]].reverse().find(r => r.inv_lot).inv_lot : null;
    };
    const itemOfLot = lid => { const i = lid ? lotInfo(lid) : null; return i ? i.it.id : null; };
    const onlyItem = want => {                         // the first-expired lot when one item of the kind has stock
      const g = invChoices(it => want(it) ? 1 : 0, null).filter(x => x.lots.some(l => l.stock > 1e-9));
      return g.length === 1 ? fefoItem(g[0].it) : null;
    };
    function suggestInv(x) {
      const L = b.plan.links || {};
      const linked = itemOfUid(x.kind === "koji" ? L.koji_rice : L.kakemai);
      const prev = lastLot("lots", x.kind) || lastLot("lots");
      const lid = (linked && fefoItem(linked)) || prev || onlyItem(it => it.category === "rice");
      x.lots = lid ? [{ inv_lot: lid, qty: null }] : [];
      if (x.kind === "koji") {
        const kin = itemOfUid(L.koji_kin), kp = lastLot("kin_lots", "koji");
        const kl = (kin && fefoItem(kin)) || kp || onlyItem(it => it.category === "micro" && (it.data || {}).kind === "koji_kin");
        x.kin_lots = kl ? [{ inv_lot: kl, qty: null }] : [];
        const dose = +b.plan.rice.kin_g_per_kg || kinDose(kl);
        if (dose && x.input_g) x.kin_g = +(dose * x.input_g / 1000).toFixed(2);
      }
      delete x.suggest;
    }

    function open(lot, keep) {
      if (!kit.INV) { loadInv().then(() => open(lot, keep)); return; }
      const count = k => getLots().filter(l => l.kind === k).length;
      const suggest = k => `${KIND_LBL[k]} ${count(k) + 1}`;
      const x = lot || { kind: "kakemai", name: suggest("kakemai"), input_g: null, weights: {}, ts: Date.now() / 1000, note: "" };
      if (x.id == null && (!lot || lot.suggest)) suggestInv(x);
      form = { lot: x };
      const fb = $("lForm"), isNew = x.id == null, L = b.plan.links || {};
      const prefer = (uid, rows) => [itemOfUid(uid), ...(rows || []).map(r => itemOfLot(r.inv_lot))]
        .map(v => v && v.id != null ? v.id : v).filter(Boolean);
      fb.innerHTML = `
        <div class="mform">
          <div class="mgroups">
            <div class="mgroup"><h3>${isNew ? "New rice lot" : "Rice lot"}</h3>
              <label class="chk"><input type="radio" name="lKind" value="kakemai"${x.kind === "kakemai" ? " checked" : ""}> Kakemai (steamed rice)</label>
              <label class="chk"><input type="radio" name="lKind" value="koji"${x.kind === "koji" ? " checked" : ""}> Koji</label>
              <label>Name<input id="lName" class="txt" value="${esc(x.name)}" placeholder="e.g. Tome kakemai, Koji 1"></label>
              <label>Date<input type="datetime-local" id="lTs" value="${localInput(x.ts)}"></label>
              <label>Dry input [${kit.U.g}]<input type="number" step="${kit.U.step(1)}" id="lInput" value="${kit.U.inp(x.input_g)}"></label>
            </div>
            <div class="mgroup mlots"><h3>From the inventory</h3>
              <div class="lrlbl">Rice lots · dry input</div><div id="lRiceRows"></div>
              ${x.kind === "koji" ? `
                <label>Koji-kin [g]<input type="number" step="0.01" min="0" id="lKinG" value="${v(x.kin_g)}"></label>
                <div class="lrlbl">Koji-kin lots</div><div id="lKinRows"></div>` : ""}
              ${LOTS_HINT}
            </div>
          </div>
          <div class="wstages">${LOT_STAGES[x.kind].map(st => `
            <div class="wrow">
              <div class="wlbl">${STAGE_LBL[st]} <span class="dim">target ${signed(rt()[st], 0)} %</span></div>
              ${weighLine(x, st)}
            </div>`).join("")}
          </div>
          <label class="notes">Note<textarea id="lNote" rows="2">${esc(x.note || "")}</textarea></label>
          <div class="btns"><button id="lSave" class="go">Save</button><button id="lCancel">Cancel</button>
            ${isNew ? "" : '<button id="lDel" class="stop">Delete</button>'}</div>
        </div>`;
      const kind = () => fb.querySelector('input[name="lKind"]:checked').value;
      const riceRows = lotRows($("lRiceRows"), { want: it => it.category === "rice" ? 1 : 0,
        prefer: prefer(x.kind === "koji" ? L.koji_rice : L.kakemai, x.lots), unit: () => "g", show: kit.U.show("g"),
        total: () => kit.U.read($("lInput").value) || 0, rows: x.lots, onChange: () => setDirty(true) });
      $("lInput").addEventListener("input", () => riceRows.refresh());
      const kinRows = $("lKinRows") ? lotRows($("lKinRows"), {
        want: it => it.category === "micro" ? ((it.data || {}).kind === "koji_kin" ? 2 : 1) : 0,
        prefer: prefer(L.koji_kin, x.kin_lots), unit: () => "g", total: () => +$("lKinG").value || 0, rows: x.kin_lots,
        onChange: () => { setDirty(true); follow(); } }) : null;
      const data = () => {
        const weights = {};
        LOT_STAGES[kind()].forEach(st => {
          const g = fb.querySelector(`[data-gross="${st}"]`);
          if (!g || g.value === "") return;
          const old = (x.weights || {})[st];
          weights[st] = { gross_g: kit.U.read(g.value), tares: readTares(fb, st),
                          ts: old && old.gross_g === kit.U.read(g.value) && old.ts ? old.ts : Date.now() / 1000 };
        });
        const d = { kind: kind(), name: $("lName").value, input_g: kit.U.read($("lInput").value), weights, run: x.run };
        d.lots = riceRows.read();
        if ($("lKinG")) Object.assign(d, { kin_g: $("lKinG").value === "" ? null : +$("lKinG").value, kin_lots: kinRows.read() });
        else if ((x.kin_lots || []).length || x.kin_g != null) Object.assign(d, { kin_lots: x.kin_lots, kin_g: x.kin_g });
        readTime(fb, d);
        return d;
      };
      let pt = null;
      const preview = () => {
        clearTimeout(pt);
        pt = setTimeout(async () => {
          try {
            const r = await api("POST", "/api/sake/rice", { data: data(), plan: { rice: rt() } });
            LOT_STAGES[kind()].forEach(st => {
              const el = fb.querySelector(`[data-wout="${st}"]`);
              if (el) el.innerHTML = outHtml(r.weights[st], r.report[st]);
            });
          } catch (e) { /* keep */ }
        }, 250);
      };
      fb.querySelectorAll("input, textarea").forEach(el => el.addEventListener("input", () => { setDirty(true); preview(); }));
      fb.querySelectorAll('input[name="lKind"]').forEach(el => el.onchange = () => {
        const name = $("lName").value === suggest(x.kind) || !$("lName").value ? suggest(kind()) : $("lName").value;
        open({ ...x, ...data(), name, ts: new Date($("lTs").value).getTime() / 1000, note: $("lNote").value,
               suggest: isNew }, true);
      });
      // koji-kin follows the dry input until typed: the plan's dose, else the dose of the koji-kin lot's item
      const dose = () => { const r = kinRows ? kinRows.read()[0] : null; return +b.plan.rice.kin_g_per_kg || kinDose(r && r.inv_lot); };
      let follow = () => {};
      if ($("lKinG")) {
        const calc = () => +(dose() * (kit.U.read($("lInput").value) || 0) / 1000).toFixed(2) || "";
        let auto = !$("lKinG").value || Math.abs(+$("lKinG").value - (+calc() || 0)) < 0.006;
        $("lKinG").addEventListener("input", () => { auto = false; kinRows.refresh(); });
        follow = () => { if (auto && dose()) { $("lKinG").value = calc(); kinRows.refresh(); } };
        $("lInput").addEventListener("input", follow);
      }
      const close = () => { form = null; fb.innerHTML = ""; setDirty(false); };
      $("lCancel").onclick = close;
      $("lSave").onclick = async () => {
        const body = { ts: new Date($("lTs").value).getTime() / 1000, kind: "rice", data: data(), note: $("lNote").value };
        if (isNaN(body.ts)) { alert("Pick a date."); return; }
        try {
          invAfter(isNew ? await api("POST", `/api/batches/${b.id}/events`, body)
            : await api("PUT", `/api/batches/${b.id}/events/${x.id}`, body, x.updated));
          close(); await reload();
        } catch (e) { fail(e); }
      };
      if ($("lDel")) $("lDel").onclick = async () => {
        if (!confirm(`Delete rice lot "${x.name}"?`)) return;
        try { await api("DELETE", `/api/batches/${b.id}/events/${x.id}`); kit.INV = null; close(); await reload(); } catch (e) { fail(e); }
      };
      const locked = !isNew && lockEntry(fb, x.id, "lot");
      preview();
      if (!keep) { fb.scrollIntoView({ behavior: "smooth", block: "start" }); if (!locked) setTimeout(() => $("lInput").focus({ preventScroll: true }), 300); }
    }

    return { render };
  }

  // ───────────────────────────────────────── koji runs
  // A koji lot linked to its stretch of the fermenter log (sake/koji.py):
  // chart of core / chamber / RH with the profile steps, key figures.
  const kojiCharts = [];
  window.addEventListener("resize", () => {
    clearTimeout(window._kcT);
    window._kcT = setTimeout(() => kojiCharts.forEach(c => document.body.contains(c.canvas) && c.chart.redraw()), 150);
  });

  function kojiCard(box, b, getLots, reloadAll) {
    let K = null, pick = null;                       // pick: lot id whose run is being chosen
    const when = ts => { const d = new Date(ts * 1000);
      return `${WD[d.getDay()]} ${pad(d.getDate())}.${pad(d.getMonth() + 1)}., ${pad(d.getHours())}:${pad(d.getMinutes())}`; };
    const span = r => `${when(r.t0)} → ${when(r.t1)} · ${fx((r.t1 - r.t0) / 3600, 1)} h`;
    const runLbl = r => {
      // first … last step; a run often begins with the last step of the previous profile run
      const st = r.steps.map(x => x.name), last = st[st.length - 1];
      const first = st.find(n => n !== last) || last;
      const used = r.lots.length ? ` · used by ${r.lots.map(l => `${l.lot} (${l.batch})`).join(", ")}` : "";
      return `${span(r)}${r.ongoing ? " · running" : ""}${st.length ? " · " + first + (first !== last ? " … " + last : "") : ""}${used}`;
    };
    const help = "Each koji lot can be linked to its run in the fermenter: a stretch of the fermenter log without a pause "
      + "of more than 2 hours (logging runs while a profile runs). The chart shows core and chamber temperature, "
      + "humidity and the heater, the dotted lines the profile steps. A run that is still going grows with the log.";

    async function load() {
      K = await api("GET", `/api/batches/${b.id}/koji`);
      if (box.isConnected) render();
    }

    async function setRun(lotId, run) {
      const x = getLots().find(l => l.id === lotId);
      if (!x) return;
      const data = { kind: x.kind, name: x.name, input_g: x.input_g, soak_h: x.soak_h, steam_min: x.steam_min, run, ...invOf(x),
        weights: Object.fromEntries(Object.entries(x.weights).map(([st, w]) =>
          [st, { gross_g: w.gross_g, tares: w.tares, ...(w.ts ? { ts: w.ts } : {}) }])) };
      try {
        x.updated = (await api("PUT", `/api/batches/${b.id}/events/${lotId}`, { data }, x.updated)).updated;
        pick = null;
        if (reloadAll) await reloadAll(); else await load();
      } catch (e) { fail(e); }
    }

    function chooser(k) {
      const runs = [...K.runs].reverse();
      if (!runs.length) return '<p class="hint">No fermenter runs in the log yet.</p>';
      const cur = runOf(k), adj = k.link && cur && (Math.abs(k.link.t0 - cur.t0) > 60 || (k.link.t1 != null && Math.abs(k.link.t1 - cur.t1) > 60));
      return `<div class="kpick" data-k="${k.id}">
        <div class="krow"><select class="kSel">${runs.map(r => `<option value="${r.t0}"${r === cur ? " selected" : ""}>${esc(runLbl(r))}</option>`).join("")}</select>
          <button class="go kLink">Link</button>${k.link ? '<button class="kCancel">Cancel</button>' : ""}</div>
        <details class="kadj"${adj ? " open" : ""}><summary>Start / end of the run</summary>
          <div class="kadjrow">
            <label>Start<select class="kPick" data-end="0"></select><input type="datetime-local" class="kT0"></label>
            <label>End<select class="kPick" data-end="1"></select><input type="datetime-local" class="kT1"></label>
          </div>
        </details>
      </div>`;
    }
    // the detected run a lot is linked to (or the suggested one)
    const runOf = k => k.link ? K.runs.find(r => r.t0 - 60 <= k.link.t0 && k.link.t0 <= r.t1)
      : K.runs.find(r => Math.abs(r.t0 - (k.suggest || 0)) < 1) || K.runs[K.runs.length - 1];

    // start / end pickers of one chooser: steps of the run as quick picks, exact times kept
    function wirePick(el, k) {
      const runSel = () => K.runs.find(x => Math.abs(x.t0 - +el.querySelector(".kSel").value) < 1);
      const inp = end => el.querySelector(end ? ".kT1" : ".kT0");
      const set = (end, ts) => { const i = inp(end); i.value = localInput(ts); i.dataset.exact = ts; };
      const fill = (r, keep) => {
        el.querySelectorAll(".kPick").forEach(sel => {
          const end = sel.dataset.end === "1";
          const opts = [[end ? (r.ongoing ? "End of the log (still running)" : "End of the log") : "Start of the log", end ? r.t1 : r.t0],
                        ...r.steps.map(x => [x.name, x.ts])];
          sel.innerHTML = '<option value="">pick from the log …</option>'
            + opts.map(([n, ts]) => `<option value="${ts}">${esc(n)} · ${when(ts)}</option>`).join("");
          sel.onchange = () => { if (sel.value) set(end, +sel.value); };
        });
        const l = keep && k.link;
        set(false, l ? l.t0 : r.t0);
        set(true, l && l.t1 != null ? l.t1 : r.t1);
      };
      [false, true].forEach(end => inp(end).addEventListener("input", () => {
        delete inp(end).dataset.exact; el.querySelector(`.kPick[data-end="${end ? 1 : 0}"]`).value = ""; }));
      el.querySelector(".kSel").onchange = () => fill(runSel(), false);
      const read = end => { const i = inp(end); return i.dataset.exact ? +i.dataset.exact : new Date(i.value).getTime() / 1000; };
      fill(runSel(), true);
      return () => {
        const r = runSel(), t0 = read(false), t1 = read(true);
        if (isNaN(t0) || isNaN(t1) || t1 <= t0) { alert("The end must be after the start."); return null; }
        // the end of a run that is still going follows the log
        return { t0, t1: r.ongoing && Math.abs(t1 - r.t1) < 60 ? null : t1 };
      };
    }

    const legend = () => {
      const c = COL(), it = (color, label) => `<span class="lgi"><i style="--c:${color}"></i>${label}</span>`;
      return it(c.t, "core") + it(c.be, "chamber") + it(c.abv, "humidity") + it(c.heat, "heater") + '<span class="lgi">┊ profile step</span>';
    };

    function runHtml(k) {
      const r = k.run, st = r.stats, lot = getLots().find(l => l.id === k.id);
      const dk = lot && lot.report && lot.report.dekoji;
      const tile = (lbl, val, sub = "") => `<div class="stat"><div class="lbl">${lbl}</div><div class="val">${val}</div><div class="sub">${sub}</div></div>`;
      return `<div class="stats fc">
          ${tile("Duration", `${fx(st.hours, 1)} h`, r.ongoing ? "still running" : "")}
          ${tile("Core max", st.core_max == null ? "–" : `${fx(st.core_max, 1)} °C`, st.core_max_h == null ? "" : `after ${fx(st.core_max_h, 1)} h`)}
          ${tile("Core mean", st.core_mean == null ? "–" : `${fx(st.core_mean, 1)} °C`, st.chamber_mean == null ? "" : `chamber ${fx(st.chamber_mean, 1)} °C`)}
          ${tile("Humidity", st.rh_mean == null ? "–" : `${fx(st.rh_mean, 0)} %`, "mean")}
          ${tile("Heater on", st.heater_pct == null ? "–" : `${fx(st.heater_pct, 0)} %`, "of the time")}
          ${dk ? tile("Dekoji gain", `${signed(dk.gain_pct, 1)} %`, `target ${signed(b.plan.rice.dekoji, 0)} %`) : ""}
        </div>
        ${r.series.length ? `<div class="chart-wrap"><canvas id="kc${k.id}"></canvas><div class="tip" id="kc${k.id}T" hidden></div></div>
          <div class="legend">${legend()}</div>`
          : '<p class="hint">No log values in this run.</p>'}`;
    }

    // mean per started hour, plotted at the middle of the hour
    const hourly = pts => {
      const m = new Map();
      pts.forEach(([x, v]) => { if (v == null) return; const k = Math.floor(x), a = m.get(k) || [0, 0]; a[0] += v; a[1]++; m.set(k, a); });
      return [...m].map(([k, [s, n]]) => [k + 0.5, s / n]);
    };

    function chart(k) {
      const r = k.run, c = COL(), h = t => (t - r.t0) / 3600;
      const pts = i => r.series.map(p => [h(p[0]), p[i]]);
      const tR = miniChart.range(r.series.flatMap(p => [p[1], p[2]]), 0.1, 4) || [20, 45];
      const xmax = Math.max(1, h(r.t1));
      const panels = [{
        weight: 3,
        y: { min: tR[0], max: tR[1], fmt: v => v.toFixed(0), color: c.t, label: "Temperature [°C]" },
        y2: { min: 0, max: 100, fmt: v => v.toFixed(0), color: c.abv, label: "Humidity [%]" },
        layers: [
          { type: "line", axis: "y2", pts: pts(3), color: c.abv, width: 1.2 },
          { type: "line", pts: pts(2), color: c.be, width: 1.4 },
          { type: "line", pts: pts(1), color: c.t, width: 1.8 },
        ],
      }, {
        weight: 0.7, title: "Heater on [%] · per hour",
        y: { min: 0, max: 100, fmt: v => v.toFixed(0), color: c.heat },
        layers: [{ type: "bars", w: 0.85, pts: hourly(r.series.map(p => [h(p[0]), p[4]]))
          .map(([x, v]) => [x, 100 * v, rgbaV("--heat-rgb", .6)]) }],
      }];
      const markers = r.steps.map(x => ({ x: h(x.ts), label: x.name }));
      const step = Math.max(1, Math.floor(r.series.length / 300));
      const hover = r.series.filter((p, i) => i % step === 0).map(p => ({ x: h(p[0]), html:
        `<div class="t">${fmtDate(p[0])} · ${fx(h(p[0]), 1)} h</div>
         <div class="trow"><span>Core</span><b class="core">${fx(p[1], 1)} °C</b></div>
         <div class="trow"><span>Chamber</span><b class="cham">${fx(p[2], 1)} °C</b></div>
         <div class="trow"><span>RH</span><b class="rh">${fx(p[3], 0)} %</b></div>
         <div class="trow"><span>Heater</span><b>${fx(100 * (p[4] || 0), 0)} %</b></div>` }));
      const canvas = $(`kc${k.id}`);
      kojiCharts.push({ canvas, chart: miniChart(canvas, $(`kc${k.id}T`), {
        height: 300, x: { min: 0, max: xmax, label: "Hours since the start of the run [h]" }, panels, markers, hover }) });
    }

    function render() {
      const lots = K.lots;
      if (!lots.length) { box.innerHTML = ""; return; }
      box.innerHTML = `<section class="card">
        <div class="card-head"><div class="htitle"><h2>Koji runs</h2><span class="help" data-tip="${esc(help)}">?</span></div></div>
        ${lots.map(k => `<div class="krun">
          <div class="khead"><b>${esc(k.name)}</b>
            ${k.run && k.run.imported ? `<span class="dim">${esc(span(k.run))} · copy from the import</span>`
            : k.run ? `<span class="dim">${esc(span(k.run))}</span>
              ${MINE(byOf(k.id)) ? `<span class="kbtns"><button class="kChange" data-k="${k.id}">Change</button><button class="kUnlink" data-k="${k.id}">Unlink</button></span>` : ""}`
              : `<span class="dim">no fermenter run linked${k.suggest ? " · suggestion below" : ""}</span>`}
          </div>
          ${(!k.run || pick === k.id) && MINE(byOf(k.id)) ? chooser(k) : ""}
          ${k.run ? runHtml(k) : ""}
        </div>`).join("")}
      </section>`;
      kojiCharts.length = 0;
      lots.filter(k => k.run && k.run.series.length).forEach(chart);
      box.querySelectorAll(".kpick").forEach(el => {
        const id = +el.dataset.k, get = wirePick(el, K.lots.find(k => k.id === id));
        el.querySelector(".kLink").onclick = () => { const run = get(); if (run) setRun(id, run); };
        const cancel = el.querySelector(".kCancel");
        if (cancel) cancel.onclick = () => { pick = null; render(); };
      });
      box.querySelectorAll(".kChange").forEach(bt => bt.onclick = () => { pick = +bt.dataset.k; render(); });
      box.querySelectorAll(".kUnlink").forEach(bt => bt.onclick = () => {
        if (confirm("Unlink this fermenter run from the lot? The log itself stays.")) setRun(+bt.dataset.k, null);
      });
    }

    return { load };
  }

  Object.assign(kit, { lotsCard, kojiCard });
})();
