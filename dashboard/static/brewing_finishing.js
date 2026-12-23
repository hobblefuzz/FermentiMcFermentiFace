"use strict";
// After pressing (sake/finishing.py): steps up to the bottle, analyses of the sake.
(() => {
  const kit = window.brewingKit;
  const { $, esc, fx, fmtDate, localInput, api, fail, lockEntry, setDirty, LOTS_REQ, signed, sheet, bigNum,
    waysSheet, wireWaysSheet, numIn, titrOf, acidFields, wireAcids, acidData, wayLabel, waysStart, waysData,
    loadInv, lockRef, sizeName, productSelect, productFor, packRows, readPack, proposePack, invAfter, endName,
    STEP_LBL, LTR, pressForm } = kit;

  // ───────────────────────────────────────── after pressing (sake/finishing.py)
  const METHODS = { filtration: ["charcoal (sumi)", "paper", "cloth", "membrane"],
                    hiire: ["in the bottle", "heat exchanger", "pot / water bath"],
                    oribiki: ["siphon", "tap above the sediment"], storage: [], bottling: [], other: [] };
  const SAMPLE_LBL = { genshu: "Genshu", diluted: "Diluted", stored: "Stored", bottled: "Bottled" };
  const FIN_HELP = "What happens to the sake after the pressing, in time order: racking (ori-biki, off the sediment), "
    + "filtration, pasteurisation (hiire: temperature and how long it is held), maturation, bottling. With each step you can enter "
    + "the volume left in the tank afterwards; the table shows it along the way, with the pressing and the dilution "
    + "(logged here too; several pressings add up, e.g. free run and pressed). Tasks of the schedule that log a step are done when "
    + "it is logged, its stage takes the date and the later stages follow. Bottling takes the bottles (size × count) and an optional lot code; what is bottled leaves the tank. "
    + "With the inventory: each bottle size can go into a product item as a lot (code: the lot code, else the batch's name; "
    + "price: the batch's costs per bottle), and the bottles, closures and labels used are booked from their lots.";
  const ANA_HELP = "Analyses of the finished sake (genshu, diluted, stored or bottled), apart from the moromi measurements: "
    + "they do not enter the course or the forecast. The density and the ABV by the ways of the moromi measurements: SG, Baumé "
    + "and SMV (nihonshu-do) from one density reading; the ABV measured directly or from Brix and SG (with this batch's calibration), "
    + "with both the one chosen counts and the other is a comparison. Acidity as san-do and amino acidity as amino-san-do: "
    + "ml of 0.1 N NaOH per 10 ml sake; titrated with another sample volume or NaOH (Instruments), the ml are converted. The map places each analysis by SMV (left sweeter, right drier) and acidity "
    + "(higher = richer, lower = lighter); the cross marks SMV 0 and acidity 1.4 as an orientation only.";

  const bottlesText = bs => (bs || []).map(x => `${x.count} × ${x.size_ml >= 1000 ? fx(x.size_ml / 1000, 2) + " L" : fx(x.size_ml, 0) + " ml"}`).join(", ");

  function stepDetails(d) {
    const t = [];
    if (d.step === "bottling") {
      if (d.bottles) t.push(bottlesText(d.bottles) + (d.bottles.some(x => x.inv_item) ? " " + ico("inventory") : ""));
      if (d.lot) t.push(`lot ${esc(d.lot)}`);
    }
    if (d.temp_c != null) t.push(`${d.pu ? "peak " : ""}${fx(d.temp_c, 1)} °C`);
    if (d.pu && d.pu.result && d.pu.result.pu != null) t.push(`${fx(d.pu.result.pu, 1)} PU${d.pu.result.reached ? "" : " (below " + fx(d.pu.result.target, 0) + ")"}`);
    if (d.hold_min != null) t.push(`${fx(d.hold_min, d.hold_min < 10 && d.hold_min % 1 ? 1 : 0)} min held`);
    if (d.method) t.push(esc(d.method));
    if (d.vessel) t.push(esc(d.vessel));
    return t.join(" · ");
  }

  function finishCard(box, b, A, reload) {
    let form = null;
    const F = A.finishing, endN = endName(b.plan);
    const tile = (lbl, val, sub) => `<div class="stat"><div class="lbl">${lbl}</div><div class="val">${val}</div><div class="sub">${sub}</div></div>`;

    function tiles() {
      if (!F.steps.length) return "";
      const last = [...F.steps].reverse().find(x => x.kind === "step");
      const t = [tile("In the tank", LTR(F.tank_l), F.tank_l == null ? `enter the ${esc(endN.toLowerCase())} first` : "after the last entry")];
      if (F.bottled_l > 0) t.push(tile("Bottled", LTR(F.bottled_l), bottlesText(F.bottles)));
      if (last) t.push(tile("Last step", esc(last.label), `${fmtDate(last.ts)}${stepDetails(last.data) ? " · " + stepDetails(last.data) : ""}`));
      return `<div class="stats">${t.join("")}</div>`;
    }

    function table() {
      if (!F.steps.length) return "";
      return `<div class="tablewrap"><table class="list mtable ytable">
        <thead><tr><th>Time</th><th>Step</th><th>Details</th><th>In the tank [L]</th><th>Change [L]</th><th>Note</th></tr></thead>
        <tbody>${F.steps.map(x => {
          const d = x.data, lbl = x.kind === "press" ? esc(endN) : x.kind === "dilution" ? "Dilution" : esc(x.label);
          const det = x.kind === "press" ? `${LTR(d.volume_l)} pressed` : x.kind === "dilution" ? `${kit.U.v(d.water_ml)} water` : stepDetails(d);
          const ch = x.change_l == null || Math.abs(x.change_l) < 0.005 ? "" : signed(x.change_l, 2);
          return `<tr data-st="${x.id}">
            <td>${fmtDate(x.ts)}</td><td class="nm">${lbl}</td><td class="nm">${det}</td>
            <td>${x.tank_l == null ? "–" : fx(x.tank_l, 2)}</td><td>${ch}</td><td class="nm">${esc(x.note)}</td></tr>`; }).join("")}</tbody></table></div>`;
    }

    function render() {
      if (!box.isConnected) return;
      const pressed = !!A.yield.pressed;
      box.innerHTML = `<section class="card">
        <div class="card-head"><div class="htitle"><h2>${esc(endN)} &amp; after</h2><span class="help" data-tip="${esc(FIN_HELP)}">?</span></div>
          <div class="headbtns need-doc"><button id="fsPress">+ ${esc(endN)}</button>${pressed ? '<button id="fsDil">+ Dilution</button>' : ""}<button id="fsAdd">+ Step</button></div></div>
        <div id="fsForm"></div>
        ${tiles()}
        ${table()}
      </section>`;
      $("fsPress").onclick = () => open({ kind: "press" });
      if ($("fsDil")) $("fsDil").onclick = () => open({ kind: "dilution" });
      if ($("fsAdd")) $("fsAdd").onclick = () => open({ kind: "step", data: { step: F.steps.some(x => x.data.step === "oribiki") ? "hiire" : "oribiki" } });
      box.querySelectorAll("tr[data-st]").forEach(tr => tr.onclick = () => {
        const x = F.steps.find(s => s.id === +tr.dataset.st);
        open({ id: x.id, ts: x.ts, kind: x.kind, data: x.data, note: x.note });
      });
      if (form) open(form.ev, true);
    }

    function open(ev, keep) {
      if (!kit.INV) { loadInv().then(() => open(ev, keep)); return; }
      form = { ev };
      if (ev.kind === "press" || ev.kind === "dilution") {
        pressForm($("fsForm"), b, A, ev, reload, () => { form = null; }, keep);
        return;
      }
      const fb = $("fsForm"), isNew = ev.id == null, d0 = ev.data || {};
      const v = x => x == null ? "" : x;
      let bottles = (d0.bottles || []).map(x => ({ ...x }));
      if (!bottles.length) bottles = [{ size_ml: 720, count: null, inv_item: productFor(720) }];
      let pack = (d0.pack || []).map(x => ({ ...x })), packAuto = isNew && !pack.length;   // proposed until changed by hand
      const withInv = kit.INV.items.length > 0;
      const fields = st => {
        const m = METHODS[st] || [];
        return `
          ${st === "other" ? `<label>Name<input class="txt" id="fsName" maxlength="60" value="${esc(v(d0.name))}" placeholder="e.g. Fining"></label>` : ""}
          ${st === "bottling" ? `<div class="bottles">${bottles.map((x, i) => `<div class="tdline">
              <label>Bottle [ml]<input type="number" step="1" data-bs="${i}" list="fsSizes" value="${v(x.size_ml)}"></label>
              <label>Count<input type="number" step="1" min="0" data-bc="${i}" value="${v(x.count)}"></label></div>
              ${withInv || x.inv_item ? `<label class="fsprod">Into the inventory${productSelect(`data-bi="${i}"`, "sake", x.inv_item,
                x.size_ml ? `Sake ${sizeName(x.size_ml)}` : "", x.size_ml)}</label>` : ""}`).join("")}
              <datalist id="fsSizes"><option value="180"><option value="300"><option value="500"><option value="720"><option value="1800"></datalist>
              <button id="fsMore" type="button">+ Bottle size</button></div>
            <label>Lot code<input class="txt" id="fsLot" maxlength="60" value="${esc(v(d0.lot))}" placeholder="${LOTS_REQ ? "needed without product items" : "optional"}"></label>
            ${withInv || pack.length ? `<div class="fspack"><div class="sub"><b>Packaging from the inventory</b></div>
              <div id="fsPack">${packRows(pack)}</div></div>` : ""}
            <label>Or the volume bottled [L]<input type="number" step="0.01" id="fsVol" value="${v(d0.bottles ? null : d0.volume_l)}"></label>`
          : `<label>In the tank afterwards [L]<input type="number" step="0.01" id="fsVol" value="${v(d0.volume_l)}" placeholder="optional"></label>`}
          ${st === "hiire" || st === "storage" ? `<label>Temperature [°C]<input type="number" step="0.1" id="fsTemp" value="${v(d0.temp_c)}"></label>` : ""}
          ${st === "hiire" ? `<label>Held for [min]<input type="number" step="0.5" id="fsHold" value="${v(d0.hold_min)}"></label>
            <div class="fspu">${d0.pu ? `<span><b>${fx(d0.pu.result.pu, 1)} PU</b> ${d0.pu.mode === "readings" ? "measured" : "planned"}${d0.pu.result.reached ? " ✓" : ""}
              · ${fx(d0.pu.result.minutes, 0)} min</span>` : "<span>No PU yet</span>"}
              <button type="button" id="fsPU">${d0.pu ? "Change PU …" : "Calculate PU …"}</button>${d0.pu ? '<button type="button" id="fsPUx">Remove PU</button>' : ""}</div>` : ""}
          ${st === "storage" ? `<label>Vessel<input class="txt" id="fsVessel" maxlength="60" value="${esc(v(d0.vessel))}" placeholder="e.g. glass carboy, 5 °C fridge"></label>` : ""}
          ${st !== "bottling" && st !== "storage" ? `<label>Method<input class="txt" id="fsMethod" maxlength="60" list="fsMeth" value="${esc(v(d0.method))}" placeholder="optional">
            <datalist id="fsMeth">${m.map(x => `<option value="${esc(x)}">`).join("")}</datalist></label>` : ""}`;
      };
      const draw = st => {
        fb.innerHTML = `<div class="mform"><div class="mgroups"><div class="mgroup">
            <h3>${isNew ? "New step" : "Step"}</h3>
            <label>Step<select id="fsStep">${Object.entries(STEP_LBL).filter(([k]) => k !== "other" || d0.step === "other").map(([k, l]) => `<option value="${k}"${k === st ? " selected" : ""}>${l}</option>`).join("")}</select></label>
            <label>Date &amp; time<input type="datetime-local" id="fsTs" value="${localInput(ev.ts || Date.now() / 1000)}"></label>
          </div><div class="mgroup"><h3>${STEP_LBL[st]}</h3>${fields(st)}</div></div>
          <label class="notes">Note<textarea id="fsNote" rows="2">${esc(ev.note || "")}</textarea></label>
          <div class="btns"><button id="fsSave" class="go">Save</button><button id="fsCancel">Cancel</button>
            ${isNew ? "" : '<button id="fsDel" class="stop">Delete</button>'}</div></div>`;
        const keepBottles = () => {
          fb.querySelectorAll("[data-bs]").forEach(el => {
            const i = +el.dataset.bs, sel = fb.querySelector(`[data-bi="${i}"]`);
            bottles[i] = { size_ml: el.value === "" ? null : +el.value, count: fb.querySelector(`[data-bc="${i}"]`).value === "" ? null : +fb.querySelector(`[data-bc="${i}"]`).value,
                           inv_item: sel ? (sel.value === "new" ? "new" : +sel.value || null) : bottles[i].inv_item };
          });
          if ($("fsPack")) pack = readPackAll();
        };
        const readPackAll = () => [...$("fsPack").querySelectorAll(".wfrow")].map(r => ({
          inv_lot: +r.querySelector("[data-plot]").value || null, lot_ref: r.querySelector("[data-pref]").value.trim(),
          qty: r.querySelector("[data-pqty]").value === "" ? null : +r.querySelector("[data-pqty]").value }));
        const wirePack = () => {
          const box = $("fsPack");
          if (!box) return;
          const touched = () => { packAuto = false; setDirty(true); };
          box.querySelectorAll("[data-pdel]").forEach(bt => bt.onclick = () => { bt.closest(".wfrow").remove(); touched(); });
          box.querySelectorAll("input, select").forEach(el => el.addEventListener("input", touched));
          box.querySelectorAll(".wfrow").forEach(row => { lockRef(row); row.querySelector("select").addEventListener("input", () => lockRef(row)); });
          box.querySelector("[data-padd]").onclick = () => {
            box.querySelector("[data-prows]").insertAdjacentHTML("beforeend", box.querySelector("[data-ptpl]").innerHTML); touched(); wirePack();
          };
        };
        const repropose = () => {                        // follow the bottles until the packaging is changed by hand
          if (!packAuto || !$("fsPack")) return;
          keepBottles();
          pack = proposePack(bottles);
          $("fsPack").innerHTML = packRows(pack); wirePack();
        };
        wirePack();
        fb.querySelectorAll("[data-bc]").forEach(el => el.addEventListener("input", repropose));
        fb.querySelectorAll("[data-bs]").forEach(el => el.addEventListener("change", () => {   // the size picks the item
          keepBottles();
          const i = +el.dataset.bs;
          if (!bottles[i].inv_item || bottles[i].inv_item === "new" || productFor(bottles[i].size_ml)) bottles[i].inv_item = productFor(bottles[i].size_ml) || (bottles[i].inv_item === "new" ? "new" : null);
          ev.note = $("fsNote").value; ev.ts = new Date($("fsTs").value).getTime() / 1000 || ev.ts; d0.lot = val("fsLot");
          draw(st); repropose();
        }));
        if ($("fsPU")) $("fsPU").onclick = () => {     // to the pasteurisation module, back with the PU
          const ts = new Date($("fsTs").value).getTime() / 1000;
          const data = { step: "hiire", volume_l: val("fsVol"), temp_c: val("fsTemp") === "" ? null : +val("fsTemp"),
                         hold_min: val("fsHold") === "" ? null : +val("fsHold"), method: val("fsMethod"), pu: d0.pu,
                         ...(ev.task || d0.task ? { task: ev.task || d0.task } : {}) };
          setDirty(false); form = null;
          window.pasteurLink({ batch: b.id, name: b.name, event: ev.id ?? null, updated: ev.updated, ts: isNaN(ts) ? null : ts, note: $("fsNote").value,
                               data, back: location.hash.slice(1) });
        };
        if ($("fsPUx")) $("fsPUx").onclick = () => {
          if (!confirm("Remove the PU from this step? (Saved with the step.)")) return;
          delete d0.pu; ev.note = $("fsNote").value; ev.ts = new Date($("fsTs").value).getTime() / 1000 || ev.ts;
          d0.temp_c = val("fsTemp"); d0.hold_min = val("fsHold"); d0.method = val("fsMethod"); d0.volume_l = val("fsVol");
          draw(st); setDirty(true);
        };
        $("fsStep").onchange = () => { keepBottles(); ev.ts = new Date($("fsTs").value).getTime() / 1000 || ev.ts; ev.note = $("fsNote").value; draw($("fsStep").value); };
        if ($("fsMore")) $("fsMore").onclick = () => { keepBottles(); bottles.push({ size_ml: null, count: null }); ev.note = $("fsNote").value; d0.lot = val("fsLot"); draw(st); };
        fb.querySelectorAll("input, textarea, select").forEach(el => el.addEventListener("input", () => setDirty(true)));
        const close = () => { form = null; fb.innerHTML = ""; setDirty(false); };
        $("fsCancel").onclick = close;
        const val = id => $(id) ? $(id).value : null;
        $("fsSave").onclick = async () => {
          const ts = new Date($("fsTs").value).getTime() / 1000;
          if (isNaN(ts)) { alert("Pick a date and time."); return; }
          keepBottles();
          const data = { step: st, volume_l: val("fsVol"), temp_c: val("fsTemp"), hold_min: val("fsHold"), method: val("fsMethod"),
                         vessel: val("fsVessel"), name: val("fsName"), lot: val("fsLot"),
                         bottles: st === "bottling" ? bottles.filter(x => x.size_ml && x.count) : undefined,
                         pu: st === "hiire" ? d0.pu : undefined,
                         pack: st === "bottling" && $("fsPack") ? readPack($("fsPack")) : undefined };
          const task = ev.task || d0.task;                // the schedule task it does
          const body = { ts, kind: "step", data: { ...data, ...(task ? { task } : {}) }, note: $("fsNote").value };
          try {
            invAfter(isNew ? await api("POST", `/api/batches/${b.id}/events`, body)
              : await api("PUT", `/api/batches/${b.id}/events/${ev.id}`, body, ev.updated));
            close(); await reload();
          } catch (e) { fail(e); }
        };
        if ($("fsDel")) $("fsDel").onclick = async () => {
          if (!confirm(`Delete this step (${STEP_LBL[st]})?`)) return;
          try { await api("DELETE", `/api/batches/${b.id}/events/${ev.id}`); kit.INV = null; close(); await reload(); } catch (e) { fail(e); }
        };
      };
      draw(d0.step || "oribiki");
      if (!isNew) lockEntry(fb, ev.id, "step");
      if (!keep) fb.scrollIntoView({ behavior: "smooth", block: "start" });
    }

    render();
    return { open };
  }

  // SMV / acidity map of the analyses (svg)
  function smvMap(rows) {
    const pts = rows.filter(r => r.smv != null && r.acidity != null);
    if (!pts.length) return "";
    const W = 420, H = 260, pad = 34;
    const xs = pts.map(p => p.smv), ys = pts.map(p => p.acidity);
    const x0 = Math.min(-8, ...xs) - 1, x1 = Math.max(12, ...xs) + 1, y0 = Math.min(0.6, ...ys) - 0.1, y1 = Math.max(2.4, ...ys) + 0.1;
    const X = v => pad + (v - x0) / (x1 - x0) * (W - 2 * pad), Y = v => H - pad - (v - y0) / (y1 - y0) * (H - 2 * pad);
    const ticks = (a, b, st) => { const t = []; for (let v = Math.ceil(a / st) * st; v <= b; v += st) t.push(+v.toFixed(2)); return t; };
    const corner = (x, y, anchor, txt) => `<text x="${x}" y="${y}" text-anchor="${anchor}" class="q">${txt}</text>`;
    return `<svg class="smvmap" viewBox="0 0 ${W} ${H}" role="img" aria-label="SMV and acidity of the analyses">
      ${ticks(x0, x1, 5).map(v => `<line x1="${X(v)}" x2="${X(v)}" y1="${pad}" y2="${H - pad}" class="grid"/><text x="${X(v)}" y="${H - pad + 14}" text-anchor="middle">${v > 0 ? "+" + v : v}</text>`).join("")}
      ${ticks(y0, y1, 0.5).map(v => `<line x1="${pad}" x2="${W - pad}" y1="${Y(v)}" y2="${Y(v)}" class="grid"/><text x="${pad - 5}" y="${Y(v) + 4}" text-anchor="end">${v.toFixed(1)}</text>`).join("")}
      <line x1="${X(0)}" x2="${X(0)}" y1="${pad}" y2="${H - pad}" class="mid"/><line x1="${pad}" x2="${W - pad}" y1="${Y(1.4)}" y2="${Y(1.4)}" class="mid"/>
      ${corner(pad + 4, pad + 12, "start", "sweet · rich")}${corner(W - pad - 4, pad + 12, "end", "dry · rich")}
      ${corner(pad + 4, H - pad - 6, "start", "sweet · light")}${corner(W - pad - 4, H - pad - 6, "end", "dry · light")}
      <text x="${W / 2}" y="${H - 4}" text-anchor="middle" class="ax">SMV (nihonshu-do)</text>
      <text x="10" y="${H / 2}" text-anchor="middle" class="ax" transform="rotate(-90 10 ${H / 2})">Acidity</text>
      ${pts.map((p, i) => `<circle cx="${X(p.smv)}" cy="${Y(p.acidity)}" r="${i === pts.length - 1 ? 6 : 4}" class="${i === pts.length - 1 ? "last" : "pt"}">
        <title>${fmtDate(p.ts)}${p.sample ? " · " + SAMPLE_LBL[p.sample] : ""}: SMV ${signed(p.smv, 1)}, acidity ${fx(p.acidity, 2)}</title></circle>`).join("")}
    </svg>`;
  }

  function sakeAnalysesCard(box, b, A, ins, reload) {
    let form = null;
    const F = A.finishing, R = F.analyses, L = F.latest;
    const tile = (lbl, k, d, sub = "") => L[k] ? `<div class="stat"><div class="lbl">${lbl}</div><div class="val">${k === "smv" ? signed(L[k].value, d) : fx(L[k].value, d)}${k === "abv" ? " %" : ""}</div><div class="sub">${fmtDate(L[k].ts)}${sub}</div></div>` : "";
    const src = (r, k) => {                                // the way of the value, the other ABV as a comparison
      const t = k === "abv" ? wayLabel(ins, "abv", r.abv_by, r.abv_name)
        + (r.abv_alt != null ? ` · ${wayLabel(ins, "abv", r.abv_alt_by, r.abv_name)}: ${fx(r.abv_alt, 1)} %` : "")
        : r.density_by ? wayLabel(ins, "density", r.density_by) : "";
      return t && t !== "–" ? ` title="${esc(t)}"` : "";
    };

    function render() {
      if (!box.isConnected) return;
      box.innerHTML = `<section class="card">
        <div class="card-head"><div class="htitle"><h2>Sake analyses</h2><span class="help" data-tip="${esc(ANA_HELP)}">?</span></div>
          <div class="headbtns"><button id="saAdd" class="go need-doc">+ Analysis</button></div></div>
        <div id="saForm"></div>
        ${R.length ? `<div class="stats">${tile("ABV", "abv", 1)}${tile("SMV", "smv", 1)}${tile("Acidity", "acidity", 2)}${tile("Amino acidity", "amino", 2)}${tile("pH", "ph", 2)}${tile("Glucose", "glucose", 2, " · %")}</div>
          <div class="sakegrid">
          <div class="tablewrap"><table class="list mtable">
          <thead><tr><th>Time</th><th>Sample</th><th>ABV [%]</th><th>SMV</th><th>Baumé</th><th>Acidity</th><th>Amino</th><th>pH</th><th>Note</th></tr></thead>
          <tbody>${R.map(r => `<tr data-an="${r.id}"><td>${fmtDate(r.ts)}</td><td>${r.sample ? SAMPLE_LBL[r.sample] : "–"}</td>
            <td${src(r, "abv")}>${fx(r.abv, 1)}${r.abv_source === "calculated" ? "*" : ""}</td>
            <td${src(r, "smv")}>${r.smv == null ? "–" : signed(r.smv, 1)}${r.smv_source === "calculated" ? "*" : ""}</td>
            <td>${fx(r.baume, 2)}</td><td>${fx(r.acidity, 2)}</td><td>${fx(r.amino, 2)}</td><td>${fx(r.ph, 2)}</td>
            <td class="nm">${esc(r.note)}</td></tr>`).join("")}</tbody></table></div>${smvMap(R)}</div>
          ${R.some(r => r.abv_source === "calculated" || r.smv_source === "calculated") ? '<p class="hint">* computed: ABV from Brix + SG, SMV from the density reading (the tooltip names the way)</p>' : ""}`
        : ""}
      </section>`;
      $("saAdd").onclick = () => open({ kind: "analysis", data: { sample: F.steps.some(x => x.kind === "dilution") ? "diluted" : "genshu" } });
      box.querySelectorAll("tr[data-an]").forEach(tr => tr.onclick = () => {
        const r = R.find(x => x.id === +tr.dataset.an);
        open({ id: r.id, ts: r.ts, kind: "analysis", data: r.data, note: r.note });
      });
      if (form) open(form.ev);
    }

    function open(ev) {
      form = { ev };
      const isNew = ev.id == null, d = ev.data || {};
      const v = x => x == null ? "" : x, titr = titrOf(d, ins), prev = R[R.length - 1];
      const w = waysStart(d, prev || [...A.rows].reverse().find(r => !r.excluded && (r.density_by || r.abv_by)), ins, isNew);
      const last = isNew && prev ? { sg: prev.sg, baume: prev.baume, smv: prev.smv, abv: prev.abv } : {}, ld = isNew && prev ? prev.data : {};
      const W = waysSheet("sa", d, w, ins, { flask: d.flask, empty: d.flask_empty_g, water: d.flask_water_g }, last);
      const num = id => numIn($(id));
      const bodyOf = ts => {
        const data = { sample: $("saSample").value, temp_c: num("saTemp"), brix: num("saBrix"), ...waysData("sa"),
                       ...acidData("sa", titr), ph: num("saPh"), glucose: num("saGlc") };
        return { ts, kind: "analysis", data, note: $("saNote").value };
      };
      const sh = sheet($("saForm"), {
        title: isNew ? "New sake analysis" : "Sake analysis", isNew,
        sub: `<span>${esc(b.name)}</span><input type="datetime-local" id="saTs" aria-label="Date and time" value="${localInput(ev.ts || Date.now() / 1000)}">`,
        body: `<label>Sample<select id="saSample"><option value="">–</option>${Object.entries(SAMPLE_LBL).map(([k, l]) => `<option value="${k}"${k === d.sample ? " selected" : ""}>${l}</option>`).join("")}</select></label>
          ${W.density}
          <div class="two">${bigNum("saBrix", "Brix", "°Bx", d.brix, "0.1", ld.brix)}${bigNum("saTemp", "Temperature", "°C", d.temp_c, "0.1", ld.temp_c)}</div>
          ${W.abv}
          <div class="fieldset"><div class="flbl">Acids &amp; more</div>${acidFields("sa", d, titr)}
            <div class="two"><label>pH<input type="number" inputmode="decimal" step="any" id="saPh" value="${v(d.ph)}"></label>
              <label>Glucose [%]<input type="number" inputmode="decimal" step="any" id="saGlc" value="${v(d.glucose)}"></label></div></div>
          <label class="notes">Note<textarea id="saNote" rows="2">${esc(ev.note || "")}</textarea></label>`,
      }, {
        closed: () => { form = null; },
        save: async () => {
          const ts = new Date($("saTs").value).getTime() / 1000;
          if (isNaN(ts)) { alert("Pick a date and time."); return false; }
          if (isNew) await api("POST", `/api/batches/${b.id}/events`, bodyOf(ts));
          else await api("PUT", `/api/batches/${b.id}/events/${ev.id}`, bodyOf(ts), ev.updated);
          return true;
        },
        remove: async () => {
          if (!confirm("Delete this analysis?")) return false;
          await api("DELETE", `/api/batches/${b.id}/events/${ev.id}`);
          return true;
        },
        done: reload,
      });
      if (!isNew) lockEntry(sh.dlg, ev.id, "analysis");
      wireAcids("sa", titr);
      wireWaysSheet("sa", ins, () => {});
      $("saTitr").onclick = () => {                              // to the titration, back with the acids
        const t0 = new Date($("saTs").value).getTime() / 1000, ts = isNaN(t0) ? Date.now() / 1000 : t0;
        const body = bodyOf(ts), sample = SAMPLE_LBL[$("saSample").value] || "Sake";
        setDirty(false); form = null;
        window.titrationLink({ batch: b.id, name: b.name, event: ev.id ?? null, updated: ev.updated, ts, what: "sake analysis", body,
          smv: body.data.smv ?? null, abv: body.data.abv ?? null, sample, lab_id: d.lab_id || null,
          back: location.hash.slice(1) });
      };
    }

    render();
  }

  Object.assign(kit, { SAMPLE_LBL, finishCard, sakeAnalysesCard });
})();
