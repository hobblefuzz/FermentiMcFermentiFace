"use strict";
// Costs (sake/costs.py), trace and stock of a batch.
(() => {
  const kit = window.brewingKit;
  const { $, esc, fx, fmtDate, localInput, api, fail, byOf, setDirty, amountText, loadInv, invChoices, lotSelect,
    lotInfo, invAfter, LTR } = kit;

  // where a cost line's price comes from (sake/costs.py source): booked lot, estimate (item, blend) or none
  const priceSrc = l => `<span class="psrc">${l.source === "lot"
    ? `${ico("inventory")} <a href="#inventory/${l.item_id}">${l.price_from === "lot" ? "lot " + esc(l.lot || "–") : "booked, item price"}</a>`
    : l.source === "item"
    ? `≈ estimate · <a href="#inventory/${l.item_id}">${l.price_from === "lot" ? "last lot " + esc(l.lot || "–") : "item price"}</a>`
    : l.source === "blend" ? "≈ estimate · water blend"
    : l.key === "water" ? "book water lots or plan a blend (Water)"
    : l.key === "rice" ? "book rice lots (Rice &amp; Koji) or link a rice item in the plan"
    : "book a lot, or link an inventory item in the plan"}</span>`;

  // pro mode: the trace of a batch (trace_api.py): inputs with their lots, gaps, product lots and buyers, balance
  const TKIND = { rice: "Rice", "koji-kin": "Koji-kin", addition: "Addition", water: "Water", dilution: "Dilution water", packaging: "Packaging",
                  consumable: "Consumables" };
  async function traceCard(box, b) {
    const t = await api("GET", `/api/batches/${b.id}/trace`), B = t.balance;
    const q = (x, u) => x == null ? "–" : `${+Number(x).toFixed(u === "kg" || u === "L" ? 3 : Math.abs(x) < 10 ? 2 : 1)} ${u || ""}`;
    const lotTxt = (item, code) => `${esc(item)} · ${esc(code || "no lot code")}`;
    const L = v => v == null ? "–" : `${fx(v, 2)} L`;
    box.innerHTML = `<section class="card">
        <div class="card-head"><div class="htitle"><h2>Trace</h2>
          <span class="help" data-tip="One step back: every input with its lot (from the inventory, with the supplier) or its external lot number; gaps are inputs a trace cannot follow (tap water is none). One step forward: the lots the batch made (bottlings, kasu) and the buyers they went to. Balance: the sake from pressing to the bottles. 🔎 opens the trace of a lot (recall drill).">?</span></div>
          <div class="headbtns"><a class="btnlink" href="/api/batches/${b.id}/trace.xlsx">${ico("save")} Trace report</a></div></div>
        ${t.gaps.length ? `<div class="problems">${t.gaps.map(g => `⚠ ${esc(g.text)}`).join("<br>")}</div>` : '<p class="hint ok">✓ Every input has a lot.</p>'}
        <h3 class="subhead">One step back: inputs</h3>
        <div class="tablewrap"><table class="list"><thead><tr><th>Time</th><th>Input</th><th>What</th><th>Amount</th><th>Lot</th><th>Supplier</th></tr></thead>
          <tbody>${t.inputs.map(x => `<tr><td>${fmtDate(x.ts)}</td><td>${TKIND[x.kind] || x.kind}</td><td class="nm">${esc(x.what)}</td>
            <td>${q(x.amount, x.unit || (x.lot && x.lot.unit))}</td>
            <td class="nm">${x.lot ? `<a href="#inventory/trace/${x.lot.id}">🔎 ${lotTxt(x.lot.item, x.lot.code)}</a>${x.lot.blocked ? ' <span class="bad">blocked</span>' : ""}`
              : x.ref ? `${esc(x.ref)} <span class="dim">(external)</span>` : '<span class="bad">no lot</span>'}</td>
            <td class="nm">${esc((x.lot && x.lot.supplier) || "")}</td></tr>`).join("") || '<tr><td colspan="6" class="hint">No inputs logged yet.</td></tr>'}</tbody></table></div>
        <h3 class="subhead">One step forward: products and buyers</h3>
        ${t.products.length ? `<div class="tablewrap"><table class="list"><thead><tr><th>Product lot</th><th>Made</th><th>Out</th><th>Stock</th><th>Buyers</th></tr></thead>
          <tbody>${t.products.map(p => `<tr><td class="nm"><a href="#inventory/trace/${p.lot_id}">🔎 ${lotTxt(p.item, p.code)}</a>${p.blocked ? ' <span class="bad">blocked</span>' : ""}</td>
            <td>${q(p.balance.in, p.unit)}</td><td>${q(p.balance.out, p.unit)}</td><td>${q(p.balance.stock, p.unit)}</td>
            <td class="nm">${p.out.map(o => `${o.partner_id ? `<a href="#inventory/partners/${o.partner_id}">${esc(o.partner)}</a>` : "–"} ${q(o.qty, p.unit)}`).join(", ") || "–"}</td></tr>`).join("")}</tbody></table></div>`
          : '<p class="hint">No product lots yet.</p>'}
        <h3 class="subhead">Balance</h3>
        ${B.pressed_l ? `<div class="stats">
          ${[["Pressed", L(B.pressed_l), B.kasu_g ? `kasu ${fx(B.kasu_g / 1000, 2)} kg` : ""], ["Dilution water", L(B.dilution_l), ""],
             ["Bottled", L(B.bottled_l), B.bottles.map(x => `${x.count} × ${x.size_ml >= 1000 ? fx(x.size_ml / 1000, 2) + " L" : fx(x.size_ml, 0) + " ml"}`).join(", ")],
             ["In the tank", L(B.tank_l), ""], ["Rest", L(B.rest_l), "losses (ori, filtration …) or not logged"]]
            .map(([l, v, s]) => `<div class="stat"><div class="lbl">${l}</div><div class="val">${v}</div><div class="sub">${s}</div></div>`).join("")}</div>`
          : ""}
      </section>`;
  }

  // a planned batch: what its plan takes against the inventory stock (inventory_api.py batch_stock)
  function stockCard(box, b) {
    const q = (x, u) => x == null ? "–" : `${+Number(x).toFixed(u === "kg" || u === "L" ? 3 : Math.abs(x) < 10 ? 2 : Math.abs(x) < 100 ? 1 : 0)} ${u}`;
    async function load() {
      let r;
      try { r = await api("GET", `/api/batches/${b.id}/stock`); } catch (e) { return; }
      const rows = r.rows, none = rows.filter(x => !x.item).length;
      const per = {};                                        // rows on one item share its stock
      rows.forEach(x => { if (x.item) per[x.item.id] = (per[x.item.id] || 0) + 1; });
      const short = new Set(rows.filter(x => x.short > 0).map(x => x.item.id)).size;
      box.innerHTML = `<section class="card">
        <div class="card-head"><div class="htitle"><h2>Inventory check</h2>
          <span class="help" data-tip="What a batch of this plan takes against the stock of the inventory (blocked lots do not count). Items: the plan's links (Additions card: From the inventory), else an item of the same name; water by the source its item names. Rows on the same item count together. Nothing is reserved; the shopping list can count what planned batches need (Inventory → Fields &amp; categories).">?</span></div></div>
        ${rows.length ? `<div class="tablewrap"><table class="list mtable">
          <thead><tr><th>Ingredient</th><th>Need</th><th>From the inventory</th><th>In stock</th><th></th></tr></thead>
          <tbody>${rows.map(x => `<tr><td class="nm">${esc(x.what)}</td>
            <td>${x.item && x.need != null ? q(x.need, x.item.unit) : amountText(x.amount, x.unit)}</td>
            <td class="nm">${x.item ? `<a href="#inventory/${x.item.id}">${esc(x.item.name)}</a>` : '<span class="dim">–</span>'}</td>
            <td>${x.item ? q(x.stock, x.item.unit) : ""}</td>
            <td>${!x.item ? '<span class="dim">not in the inventory</span>' : x.need == null ? '<span class="warnc">unit does not match</span>'
              : x.short > 0 ? `<span class="bad">short ${q(x.short, x.item.unit)}${per[x.item.id] > 1 ? " (together)" : ""}</span>`
              : '<span class="ok">✓ enough</span>'}</td></tr>`).join("")}</tbody>
        </table></div>
        <p class="hint">${short ? `${short} item${short > 1 ? "s" : ""} short` : "Nothing short"}${none ? ` · ${none} not in the inventory` : ""}.</p>` : '<p class="hint">The plan takes nothing yet.</p>'}
      </section>`;
    }
    return { load };
  }

  // getData(): {yield, costs} (analysis or /yield); reload(): fetch again and re-render
  const CONS = it => !["rice", "water", "product"].includes(it.category) ? (it.category === "cons" ? 2 : 1) : 0;
  const COSTS_HELP = "Ingredients and consumables from the inventory. Booked: the amounts taken from lots, at the lot prices. "
    + "Not booked yet (a planned batch, an entry without a lot): ≈ an estimate at the price of the inventory item the plan links "
    + "or of the same name (its last lot received up to the start of the batch, else its default price); water at the price of "
    + "the planned blend. Without either: no price. Per litre: the genshu, and the sake diluted to the bottling ABV (its water "
    + "counted too) — expected until pressing is logged. Consumables (disinfectant, filter paper …): booked from their lots below.";
  function costsCard(box, b, getData, reload) {
    let form = null;                                   // the consumables entry being edited
    function render() {
      if (!box.isConnected) return;
      const data = getData();
      if (!data) return;
      const c = data.costs, y = data.yield, cur = esc(c.currency);
      const money = v => v == null ? "–" : `${fx(v, 2)} ${cur}`;
      const bott = y.dilution ? y.dilution.target_abv : y.bottling_abv, basis = c.volume_basis;
      const tile = (lbl, val, sub) => `<div class="stat"><div class="lbl">${lbl}</div><div class="val">${val}</div><div class="sub">${sub}</div></div>`;
      const est = c.lines.filter(l => l.estimate).length, booked = c.lines.filter(l => l.source === "lot").length;
      const price = l => l.price == null ? '<span class="warnc">no price</span>'
        : `${fx(l.price, l.price < 0.1 ? 4 : 2)} ${cur}/${esc(l.price_unit)}`;
      const consRows = c.consumables || [];
      box.innerHTML = `<section class="card">
        <div class="card-head"><div class="htitle"><h2>Costs</h2>
          <span class="help" data-tip="${esc(COSTS_HELP)}">?</span></div></div>
        <div class="stats">
          ${tile("Total", money(c.total), c.missing.length ? `<span class="warnc">${c.missing.length} without a price</span>`
            : est ? `${money(c.estimated)} of it estimated` : booked ? "all booked from lots" : "")}
          ${tile("Per litre genshu", money(c.per_l_genshu), `${LTR(c.genshu_l)} ${basis}`)}
          ${tile(`Per litre at ${fx(bott, 1)} %`, money(c.per_l_bottled), `${LTR(c.final_l)} ${basis}`)}
        </div>
        <div class="tablewrap"><table class="list mtable costs">
          <thead><tr><th>Item</th><th>Amount</th><th>Price</th><th>Cost [${cur}]</th><th>Share [%]</th></tr></thead>
          <tbody>${c.lines.map(l => `<tr${l.estimate ? ' class="estrow"' : ""}><td class="nm">${esc(l.name)}${l.consumable ? ' <span class="dim">consumable</span>' : ""}</td>
            <td>${amountText(l.amount, l.unit)}</td><td>${price(l)}${priceSrc(l)}</td>
            <td>${l.cost == null ? "–" : (l.estimate ? "≈ " : "") + fx(l.cost, 2)}</td><td>${fx(l.share_pct, 0)}</td></tr>`).join("")
            || '<tr><td colspan="5" class="hint">Nothing yet.</td></tr>'}
            ${(c.dilution_lots || []).map(l => `<tr class="dimrow"><td class="nm">${esc(l.name)} <span class="dim">dilution</span></td>
              <td>${amountText(l.amount, l.unit)}</td><td>${price(l)}${priceSrc(l)}</td><td>${l.cost == null ? "–" : (l.estimate ? "≈ " : "") + fx(l.cost, 2)}</td><td></td></tr>`).join("")}</tbody>
          <tfoot><tr><th class="nm">Total</th><th></th><th></th><th>${fx(c.total, 2)}</th><th></th></tr></tfoot>
        </table></div>
        <h3 class="subhead">Consumables</h3>
        ${consRows.length ? `<div class="tablewrap"><table class="list ccons"><thead><tr><th>Date</th><th>Used</th><th>Cost [${cur}]</th><th></th></tr></thead>
          <tbody>${consRows.map(e => `<tr><td>${fmtDate(e.ts)}</td>
            <td class="nm">${e.rows.map(r => `${r.item_id ? `<a href="#inventory/${r.item_id}">${esc(r.name)}</a>` : esc(r.lot_ref || "–")}${r.code ? ` <span class="dim">lot ${esc(r.code)}</span>` : ""} · ${fx(r.qty, r.qty < 10 ? 2 : 0)} ${esc(r.unit || "")}`).join("<br>")}${e.note ? `<div class="sub">${esc(e.note)}</div>` : ""}</td>
            <td>${fx(e.rows.reduce((s, r) => s + (r.cost || 0), 0), 2)}</td>
            <td>${MINE(byOf(e.id)) ? `<button class="x" data-cedit="${e.id}" title="Edit">✎</button>` : ""}</td></tr>`).join("")}</tbody></table></div>`
          : ""}
        <div id="cnForm"></div>
        <div class="btns need-doc"><button id="cnAdd">+ Consumables</button></div>
      </section>`;
      $("cnAdd").onclick = () => openForm({ ts: Date.now() / 1000, rows: [], note: "" });
      box.querySelectorAll("[data-cedit]").forEach(bt => bt.onclick = () => openForm(consRows.find(e => e.id === +bt.dataset.cedit)));
      if (form) openForm(form);
    }
    async function openForm(e) {
      if (!kit.INV) await loadInv();
      form = e;
      const isNew = e.id == null, fb = $("cnForm");
      const row = r => `<div class="wfrow">${lotSelect(null, invChoices(CONS, r.inv_lot), r.inv_lot, "data-clot")}
        <input type="number" step="any" min="0" data-cqty value="${r.qty ?? ""}" placeholder="qty"><span class="dim" data-cunit></span>
        <button class="x" type="button" data-cdel title="Remove">✕</button></div>`;
      fb.innerHTML = `<div class="mform">
          <label>Date<input type="datetime-local" id="cnTs" value="${localInput(e.ts)}"></label>
          <div class="wfrows" id="cnRows">${(e.rows.length ? e.rows : [{}]).map(row).join("")}</div>
          <button class="x" type="button" id="cnRow">+ row</button>
          <label class="notes">Note<input class="txt" id="cnNote" value="${esc(e.note || "")}"></label>
          <div class="btns"><button id="cnSave" class="go">Save</button><button id="cnCancel">Cancel</button>
            ${isNew ? "" : '<button id="cnDel" class="stop">Delete</button>'}</div></div>`;
      const wire = () => fb.querySelectorAll(".wfrow").forEach(r => {
        const unit = () => { const i = lotInfo(r.querySelector("[data-clot]").value); r.querySelector("[data-cunit]").textContent = i ? i.it.unit : ""; };
        r.querySelector("[data-clot]").onchange = () => { unit(); setDirty(true); };
        r.querySelector("[data-cdel]").onclick = () => { r.remove(); setDirty(true); };
        unit();
      });
      wire();
      $("cnRow").onclick = () => { $("cnRows").insertAdjacentHTML("beforeend", row({})); wire(); };
      const close = () => { form = null; fb.innerHTML = ""; setDirty(false); };
      $("cnCancel").onclick = close;
      $("cnSave").onclick = async () => {
        const rows = [...fb.querySelectorAll(".wfrow")].map(r => ({ inv_lot: +r.querySelector("[data-clot]").value || null,
          qty: +r.querySelector("[data-cqty]").value || 0 })).filter(r => r.inv_lot && r.qty > 0);
        const body = { ts: new Date($("cnTs").value).getTime() / 1000, kind: "consume", data: { rows }, note: $("cnNote").value };
        if (isNaN(body.ts)) { alert("Pick a date."); return; }
        if (!rows.length) { alert("Choose a lot and the amount used."); return; }
        try {
          invAfter(isNew ? await api("POST", `/api/batches/${b.id}/events`, body)
            : await api("PUT", `/api/batches/${b.id}/events/${e.id}`, body, e.updated));
          close(); await reload();
        } catch (err) { fail(err); }
      };
      if ($("cnDel")) $("cnDel").onclick = async () => {
        if (!confirm("Delete these consumables? Their lots get the amounts back.")) return;
        try { await api("DELETE", `/api/batches/${b.id}/events/${e.id}`); kit.INV = null; close(); await reload(); } catch (err) { fail(err); }
      };
    }
    render();
    return { render };
  }

  Object.assign(kit, { traceCard, stockCard, costsCard });
})();
