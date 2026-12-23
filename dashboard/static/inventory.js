"use strict";
// Inventory (sake/inventory.py, inventory_api.py): items, lots, movements, partners, categories.
// Views: #inventory, #inventory/new[/<category>], #inventory/<item id>, #inventory/partners[/<id>], #inventory/fields,
// #inventory/prices (currency, items without a price), pro mode: #inventory/trace[/<lot id>] (trace_api.py).
// Prices are per kg for items kept in g, per L for ml.
(() => {
  const { $, esc, fx, api, fail, fmtDate, setDirty, flash, sheet, segs, bigNum } = window.brewingKit;
  const vi = $("view-inventory");
  let D = null;                                                     // GET /api/inventory
  const load = async () => (D = await api("GET", "/api/inventory"));
  let filter = { cat: "", q: "" };

  const HELP = "Items are what you keep in stock (rice, cultures, chemicals & additives, packaging, water, products, own categories); "
    + "each delivery is a lot with its lot code, supplier, best-before and price. The stock of a lot is the sum of its movements: "
    + "receipt, what batches use (booked when a rice lot, an addition, a dilution or a bottling names the lot), what batches make "
    + "(bottled sake from a bottling, sake kasu from a pressing: a lot of a product item), deliveries to buyers, corrections after a count, discards. Nothing is overwritten: every change is in the "
    + "change log. A blocked lot (e.g. a recall) does not count as stock. Warnings: best-before passed or within the days set "
    + "under Fields & categories, and items below their minimum stock (the shopping list). Prices are per kg for items kept in g "
    + "(cultures: per g) and per L for items kept in ml. The costs of a batch come from here: the lots it booked at their prices; "
    + "what is not booked yet is estimated at the price of the item the plan links or of the same name. "
    + "Sake cellar: the sakes you bought, one item per sake of Sakes & tastings (label values and tastings are there), "
    + "a lot per purchase with its drink-by date, a bottle opened is booked as drunk.";
  const DEC = { g: 1, kg: 3, ml: 0, L: 2, pcs: 0 };
  const STATUS = { ok: ["", "in stock"], soon: ["warnc", "best-before soon"], expired: ["bad", "expired"],
                   blocked: ["bad", "blocked"], empty: ["dim", "used up"], negative: ["bad", "below zero: count it"] };
  const FLAG = { low: ["warnc", "below minimum"], expired: ["bad", "expired lot"], soon: ["warnc", "best-before soon"],
                 blocked: ["bad", "blocked lot"], negative: ["bad", "stock below zero"] };
  const MOVE = { receipt: "Receipt", use: "Used", produce: "Made", out: "Out", correct: "Correction", discard: "Discarded", drink: "Drunk" };
  const UNDO = ["out", "correct", "discard", "drink"];             // movements deleted by hand (sake/inventory.py MANUAL_MOVES)
  const ROLE = { manufacturer: "Manufacturer", supplier: "Supplier", buyer: "Buyer" };
  const CONTACT = { person: "Contact person", street: "Street", zip: "Postcode", city: "City", country: "Country",
                    email: "E-mail", phone: "Phone", web: "Website" };
  const TYPES = [["text", "Text"], ["number", "Number"], ["date", "Date"], ["year", "Year"], ["select", "Choice"]];

  const num = x => { const t = String(x ?? "").trim().replace(",", "."); return t === "" || isNaN(+t) ? null : +t; };
  const v = x => x == null ? "" : x;
  const cat = k => D.categories.find(c => c.key === k);
  const catLabel = k => (cat(k) || { label: k }).label;
  const pname = id => { const p = D.partners.find(x => x.id === id); return p ? esc(p.name) : "–"; };
  const qty = (x, u) => x == null ? "–" : `${+Number(x).toFixed((u === "g" || u === "ml") && Math.abs(x) < 10 ? 2 : DEC[u] ?? 2)} ${u}`;
  const money = x => x == null ? "–" : `${fx(x, 2)} ${esc(D.currency)}`;
  const pu = u => ({ g: "kg", ml: "L" })[u] || u;                 // price unit (sake/costs.py price_unit)
  const PER = u => u === "g" || u === "ml" ? 1000 : 1;
  // cultures kept in g: prices shown and typed per g (kept per kg, as for every item kept in g)
  const perG = (ck, u) => ck === "micro" && u === "g";
  const puC = (ck, u) => perG(ck, u) ? "g" : pu(u);
  const pShow = (ck, u, p) => p == null ? null : perG(ck, u) ? +(p / 1000).toFixed(6) : +Number(p).toFixed(4);
  const pKeep = (ck, u, p) => p == null ? null : perG(ck, u) ? +(p * 1000).toFixed(4) : p;
  const pMoney = (ck, u, p) => p == null ? "–" : perG(ck, u) ? `${fx(p / 1000, p < 1000 ? 4 : 2)} ${esc(D.currency)}`
    : p < 0.1 && p > 0 ? `${fx(p, 4)} ${esc(D.currency)}` : money(p);     // e.g. tap water per L
  const dstr = s => s ? s.split("-").reverse().join(".") : "–";
  const pad = n => String(n).padStart(2, "0");
  const dayOf = ts => { const d = new Date(ts * 1000); return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`; };
  const tsOf = s => s ? new Date(s + "T12:00:00").getTime() / 1000 : null;
  const flags = fl => fl.map(f => `<span class="ivflag ${FLAG[f][0]}">${FLAG[f][1]}</span>`).join(" ");
  const back = `<a class="back" href="#inventory">← Inventory</a>`;
  // the head of a page below the inventory: back, title, its buttons
  const head = (title, { help = "", btns = "", to = "#inventory", name = "Inventory", sub = "" } = {}) => `<div class="batchhd subhd">
      <a class="iconbtn" href="${to}" title="${name}" aria-label="Back: ${name}">${ico("back")}</a>
      <div class="bhtxt"><h1 class="ivname">${title}${help ? `<span class="help" data-tip="${esc(help)}">?</span>` : ""}</h1>${sub ? `<p class="hint">${sub}</p>` : ""}</div>
      ${btns ? `<div class="bhact headbtns">${btns}</div>` : ""}</div>`;
  // the cells of table.rows (style.css): on the phone a row is name | value over a line of small print
  const td = (k, html, label = "") => `<td class="rw-${k}${html === "–" || html === "" ? " nil" : ""}"${label ? ` data-l="${label}"` : ""}>${html}</td>`;
  const main = (name, small = "") => `<td class="rw-m">${name}${small ? `<div class="sub">${small}</div>` : ""}</td>`;

  // ───────── category fields
  // large numbers (cells, cfu) as 1.2e10
  const big = val => val != null && val !== "" && Math.abs(+val) >= 1e6 ? (+val).toExponential().replace("e+", "e") : val;
  function fieldInput(f, val) {
    const a = `data-fd="${f.key}"`;
    const opts = (list, cur) => `<option value="">–</option>` + list.map(([k, l]) =>
      `<option value="${esc(String(k))}"${String(k) === String(cur ?? "") ? " selected" : ""}>${esc(l)}</option>`).join("");
    if (f.type === "select") return `<select ${a}>${opts(f.options, val)}</select>`;
    if (f.type === "water_salt") return `<select ${a}>${opts(D.water_salts.map(s => [s.key, `${s.name} (${s.formula})`]), val)}</select>`;
    if (f.type === "sake") return `<select ${a}>${opts(D.sakes.map(s => [s.id, s.name]), val).replace(">–<", ">a new sake of the item's name<")}</select>`;
    if (f.type === "number" || f.type === "year") return `<input type="number" step="${f.type === "year" ? 1 : "any"}" ${a} value="${v(f.type === "number" ? big(val) : val)}">`;
    if (f.type === "date") return `<input type="date" ${a} value="${v(val)}">`;
    return `<input class="txt" ${a} value="${esc(v(val))}">`;
  }
  const fieldLabel = f => `${esc(f.label)}${f.unit ? ` [${esc(f.unit)}]` : ""}`;
  const fieldsHtml = (c, level, data) => c.fields.filter(f => f.level === level).map(f =>
    `<label${f.hint ? ` title="${esc(f.hint)}"` : ""}>${fieldLabel(f)}${fieldInput(f, (data || {})[f.key])}</label>`).join("");
  const readFields = box => Object.fromEntries([...box.querySelectorAll("[data-fd]")].map(el => [el.dataset.fd, el.value]));
  function fieldText(f, val) {
    if (val == null || val === "") return null;
    if (f.type === "select") { const o = (f.options || []).find(x => x[0] === val); return o ? o[1] : val; }
    if (f.type === "water_salt") { const s = D.water_salts.find(x => x.key === val); return s ? s.name : val; }
    if (f.type === "sake") { const s = D.sakes.find(x => x.id === val); return s ? s.name : null; }
    if (f.type === "date") return dstr(val);
    return `${f.type === "number" ? big(val) : val}${f.unit ? " " + f.unit : ""}`;
  }
  const details = (c, level, data) => c ? c.fields.filter(f => f.level === level)
    .map(f => [f, fieldText(f, (data || {})[f.key])]).filter(([, t]) => t != null) : [];
  const shortDetails = it => details(cat(it.category), "item", it.data).filter(([f]) => f.type !== "sake" && !(f.type === "number" && [undefined, null, "", "mg/L"].includes(f.unit)))   // cellar: the name says it; pH and minerals say nothing without theirs
    .slice(0, 3).map(([, t]) => esc(t)).join(" · ");

  // ───────── partner select with "+ New …"
  function partnerSelect(id, val, role) {
    return `<select id="${id}" data-role="${role}"><option value="">–</option>
      ${[...D.partners].sort((a, b) => b.roles.includes(role) - a.roles.includes(role)).map(p =>
        `<option value="${p.id}"${p.id === val ? " selected" : ""}>${esc(p.name)}</option>`).join("")}
      <option value="new">+ New …</option></select>`;
  }
  function wirePartner(id) {
    const el = $(id);
    let last = el.value;
    el.addEventListener("change", async () => {
      if (el.value !== "new") { last = el.value; return; }
      const name = (prompt(`New ${ROLE[el.dataset.role].toLowerCase()}: name`) || "").trim();
      if (!name) { el.value = last; return; }
      try {
        const p = await api("POST", "/api/partners", { name, roles: [el.dataset.role] });
        D.partners.push(p);
        document.querySelectorAll("#view-inventory select[data-role]").forEach(s => {
          const o = document.createElement("option");
          o.value = p.id; o.textContent = p.name;
          s.insertBefore(o, s.querySelector('option[value="new"]'));
        });
        el.value = String(p.id); last = el.value;
      } catch (e) { fail(e); el.value = last; }
    });
  }
  const pid = id => { const x = $(id).value; return x === "" || x === "new" ? null : +x; };

  // ───────── list
  async function listView() {
    const live = pageLive();
    await load();
    if (!live()) return;
    const order = Object.fromEntries(D.categories.map((c, i) => [c.key, i]));
    const items = [...D.items].sort((a, b) => (order[a.category] ?? 99) - (order[b.category] ?? 99)
      || a.name.localeCompare(b.name)), W = D.warnings;
    const counts = {};
    items.forEach(i => { counts[i.category] = (counts[i.category] || 0) + 1; });
    const value = items.reduce((s, i) => s + (i.state.value || 0), 0);
    const partial = items.some(i => i.state.lots_open && !i.state.value_complete);
    const tile = (lbl, val, sub) => `<div class="stat"><div class="lbl">${lbl}</div><div class="val">${val}</div><div class="sub">${sub}</div></div>`;
    const wtext = w => w.code === "low" ? `stock ${qty(w.stock, w.unit)}, minimum ${qty(w.min_stock, w.unit)}`
      : w.code === "blocked" ? `lot ${esc(w.lot || "–")} is blocked and still in stock`
      : w.code === "negative" ? `lot ${esc(w.lot || "–")}: stock ${qty(w.stock, w.unit)}, more was booked than received — count it`
      : `lot ${esc(w.lot || "–")}: ${w.category === "cellar" ? "drink by" : "best-before"} ${dstr(w.best_before)} `
        + (w.days_left < 0 ? `(${-w.days_left} day${w.days_left === -1 ? "" : "s"} ago)` : `(in ${w.days_left} day${w.days_left === 1 ? "" : "s"})`);
    const shopTotal = D.shopping.reduce((s, x) => s + (x.cost || 0), 0);
    if (filter.cat && !cat(filter.cat)) filter.cat = "";
    const cats = D.categories.filter(c => counts[c.key] || c.key === filter.cat);
    const BAD = ["expired", "blocked", "negative"];
    vi.innerHTML = `
      <div class="pagehead"><h1>Inventory <span class="help" data-tip="${esc(HELP)}">?</span></h1>
        <div class="headbtns"><details class="menu"><summary class="iconbtn" title="More" aria-label="More pages">${ico("more")}</summary>
            <div class="menubox"><button data-go="#inventory/partners">Partners</button>
              <button data-go="#inventory/prices" class="need-write">Prices &amp; currency</button>
              <button data-go="#inventory/fields" class="need-write">Fields &amp; categories</button>
              <hr class="proonly"><button class="proonly" data-go="#inventory/trace">Trace</button>
              <a class="proonly" href="/api/inventory/moves.csv" title="All movements for an ERP (German Excel: ; and decimal comma; ?point=1 for a decimal point)">Export: movements CSV</a>
              <a class="proonly" href="/api/inventory/stock.csv" title="Stock per lot for an ERP">Export: stock CSV</a></div></details>
          <button class="go need-write" id="ivNew">${ico("plus")}Item</button></div></div>
      ${items.length ? `<section class="card"><div class="stats">
          ${tile("Items", items.length, `${items.filter(i => i.state.lots_open).length} in stock`)}
          ${tile("Stock value", money(value), partial ? "some lots without a price" : "at lot prices")}
          ${tile("Warnings", W.length ? `<span class="${W.some(w => BAD.includes(w.code)) ? "bad" : "warnc"}">${W.length}</span>` : "0", "best-before, blocked, minimum")}
          ${tile("To buy", D.shopping.length, D.shopping.length ? `about ${money(shopTotal)}` : "all above the minimum")}
        </div>
        ${W.length ? `<ul class="ivwarn">${W.map(w => `<li><span class="ivflag ${BAD.includes(w.code) ? "bad" : "warnc"}">${{ expired: "expired", soon: "best-before", blocked: "blocked", negative: "count", low: "minimum" }[w.code]}</span>
          <span><a href="#inventory/${w.item_id}">${esc(w.name)}</a> ${wtext(w)}</span></li>`).join("")}</ul>` : ""}</section>` : ""}
      <section class="card">
        <div class="ivfilter">
          ${cats.length > 1 ? pickBar("cat", [["", `All <span class="dim">${items.length}</span>`],
            ...cats.map(c => [c.key, `${esc(c.label)} <span class="dim">${counts[c.key] || 0}</span>`])], filter.cat, "Category") : ""}
          <input class="txt" type="search" id="ivQ" placeholder="Search name, lot, manufacturer …" value="${esc(filter.q)}">
        </div>
        <div class="tablewrap"><table class="list rows">
          <thead><tr><th>Name</th><th>Stock</th><th>Value</th><th>Next best-before</th><th></th></tr></thead>
          <tbody id="ivRows"></tbody></table></div>
      </section>
      ${D.shopping.length ? `<section class="card" id="ivShop">
        <div class="card-head"><div class="htitle"><h2>Shopping list</h2>
          <span class="help" data-tip="Items below their minimum stock: the amount to reach it again, the supplier and price of the last lot (else the item's).${D.plan_need ? " Planned batches: what the plans of all planned batches take (by the plan's links, else by name) comes on top of the minimum." : ""}">?</span></div>
          <div class="headbtns"><button id="ivCopy">Copy as text</button></div></div>
        <div class="tablewrap"><table class="list rows">
          <thead><tr><th>Item</th><th>Stock</th><th>Minimum</th>${D.plan_need ? "<th>Planned batches</th>" : ""}<th>To buy</th><th>Cost (about)</th></tr></thead>
          <tbody>${D.shopping.map(x => `<tr data-id="${x.item_id}">${main(`<b>${esc(x.name)}</b>`, x.supplier_id ? pname(x.supplier_id) : "")}
            ${td("s", qty(x.stock, x.unit), "Stock")}${td("s", x.min_stock ? qty(x.min_stock, x.unit) : "–", "Minimum")}
            ${D.plan_need ? td("s", x.planned ? qty(x.planned, x.unit) : "–", "Planned") : ""}
            ${td("v", `<b>${qty(x.need, x.unit)}</b>`)}${td("e", money(x.cost))}</tr>`).join("")}</tbody></table></div></section>` : ""}`;

    const rows = () => {
      const q = filter.q.trim().toLowerCase();
      const hit = it => !q || [it.name, pname(it.manufacturer_id), shortDetails(it), ...it.lots.map(l => l.code)]
        .some(s => String(s || "").toLowerCase().includes(q));
      const list = items.filter(it => (!filter.cat || it.category === filter.cat) && hit(it));
      $("ivRows").innerHTML = list.map(it => { const st = it.state; return `<tr data-id="${it.id}">
          ${main(`<a class="plainlink" href="#inventory/${it.id}">${esc(it.name)}</a>`, [filter.cat ? "" : esc(catLabel(it.category)), shortDetails(it),
            it.manufacturer_id ? pname(it.manufacturer_id) : ""].filter(Boolean).join(" · "))}
          <td class="rw-v">${qty(st.stock, it.unit)}${it.min_stock ? `<div class="sub">min ${qty(it.min_stock, it.unit)}</div>` : ""}</td>
          ${td("e", st.lots_open ? money(st.value) : "–")}${td("s", dstr(st.next_best_before), "Best-before")}${td("w", flags(st.flags))}</tr>`; }).join("")
        || `<tr class="qrow"><td colspan="5" class="hint">${items.length ? "Nothing matches." : "No items yet."}</td></tr>`;
      vi.querySelectorAll("#ivRows tr[data-id]").forEach(tr => tr.onclick = () => { location.hash = "#inventory/" + tr.dataset.id; });
    };
    rows();
    vi.querySelectorAll("[data-go]").forEach(b => b.onclick = () => { location.hash = b.dataset.go; });
    $("ivNew").onclick = () => { location.hash = "#inventory/new" + (filter.cat ? "/" + filter.cat : ""); };
    vi.querySelectorAll("[data-cat]").forEach(b => b.onclick = () => {
      filter.cat = b.dataset.cat;
      pickSet(vi, "cat", filter.cat);
      b.scrollIntoView({ block: "nearest", inline: "center" });    // the bar scrolls sideways on the phone
      rows();
    });
    $("ivQ").oninput = () => { filter.q = $("ivQ").value; rows(); };
    vi.querySelectorAll("#ivShop tr[data-id]").forEach(tr => tr.onclick = () => { location.hash = "#inventory/" + tr.dataset.id; });
    if ($("ivCopy")) $("ivCopy").onclick = async () => {
      const txt = D.shopping.map(x => `- ${x.name}: ${qty(x.need, x.unit)}` + (x.supplier_id ? ` (${D.partners.find(p => p.id === x.supplier_id)?.name || ""})` : "")).join("\n");
      try { await navigator.clipboard.writeText(txt); $("ivCopy").textContent = "Copied ✓"; }
      catch (e) { prompt("Shopping list", txt); }
    };
  }

  // ───────── item form (new or edit)
  function itemForm(box, it, onDone) {
    const isNew = !it.id;
    let c = cat(it.category) || D.categories[0];
    const render = () => {
      box.innerHTML = `<div class="mform"><div class="mgroups">
          <div class="mgroup"><h3>Item</h3>
            <label>Category<select id="iCat">${D.categories.map(x => `<option value="${x.key}"${x.key === c.key ? " selected" : ""}>${esc(x.label)}</option>`).join("")}</select></label>
            <label>Name<input class="txt" id="iName" maxlength="80" value="${esc(v(it.name))}"></label>
            <label>Stock kept in<select id="iUnit">${D.units.map(u => `<option${u === (it.unit || c.unit) ? " selected" : ""}>${u}</option>`).join("")}</select></label>
            <label>Minimum stock<input type="number" step="any" min="0" id="iMin" value="${v(it.min_stock)}" placeholder="none"></label>
            <label><span id="iPriceL">Default price [${esc(D.currency)} per ${puC(c.key, it.unit || c.unit)}]</span><input type="number" step="any" min="0" id="iPrice" value="${v(pShow(c.key, it.unit || c.unit, it.price))}"></label>
          </div>
          <div class="mgroup"><h3>Partners</h3>
            <label>Manufacturer${partnerSelect("iMfr", it.manufacturer_id, "manufacturer")}</label>
            <label>Usual supplier${partnerSelect("iSup", it.supplier_id, "supplier")}</label>
          </div>
          <div class="mgroup" id="iFields"><h3>${esc(c.label)}</h3>${fieldsHtml(c, "item", it.data)}
          </div>
        </div>
        <label class="notes">Note<textarea id="iNote" rows="2">${esc(v(it.note))}</textarea></label>
        <div class="btns"><button id="itemSave" class="go">Save</button><button id="iCancel">Cancel</button></div></div>`;
      $("iCat").onchange = () => {
        const old = c;
        c = cat($("iCat").value);
        if ($("iUnit").value === old.unit) it.unit = c.unit;
        Object.assign(it, { name: $("iName").value, min_stock: num($("iMin").value), price: pKeep(old.key, $("iUnit").value, num($("iPrice").value)),
                            manufacturer_id: pid("iMfr"), supplier_id: pid("iSup"), note: $("iNote").value });
        render(); setDirty(true);
      };
      wirePartner("iMfr"); wirePartner("iSup");
      const sk = box.querySelector('[data-fd="sake_id"]');           // sake cellar: the sake's name as the item's
      if (sk) sk.addEventListener("change", () => { if (sk.value && !$("iName").value.trim()) $("iName").value = sk.selectedOptions[0].textContent; });
      $("iUnit").onchange = () => { $("iPriceL").textContent = `Default price [${D.currency} per ${puC(c.key, $("iUnit").value)}]`; };
      box.querySelectorAll("input, select, textarea").forEach(el => el.addEventListener("input", () => setDirty(true)));
      $("iCancel").onclick = () => { setDirty(false); onDone(null); };
      $("itemSave").onclick = async () => {
        const body = { category: c.key, name: $("iName").value, unit: $("iUnit").value, min_stock: num($("iMin").value),
                       price: pKeep(c.key, $("iUnit").value, num($("iPrice").value)), manufacturer_id: pid("iMfr"), supplier_id: pid("iSup"),
                       data: readFields($("iFields")), note: $("iNote").value };
        try {
          const r = isNew ? await api("POST", "/api/inventory/items", body) : await api("PUT", `/api/inventory/items/${it.id}`, body);
          setDirty(false); onDone(r);
        } catch (e) { fail(e); }
      };
    };
    render();
  }

  async function newItem(catKey) {
    const live = pageLive();
    await load();
    if (!live()) return;
    vi.innerHTML = `${head("New item")}<section class="card"><div id="ivForm"></div></section>`;
    const c = cat(catKey) || D.categories[0];
    itemForm($("ivForm"), { category: c.key, unit: c.unit, data: {} }, r => { location.hash = r ? "#inventory/" + r.id : "#inventory"; });
    $("iName").focus();
  }

  // ───────── item detail: lots, movements
  async function itemView(id) {
    const live = pageLive();
    let it;
    try { [it] = await Promise.all([api("GET", `/api/inventory/items/${id}`), load()]); }
    catch (e) { if (live()) vi.innerHTML = `<section class="card"><p>${esc(e.message)}</p>${back}</section>`; return; }
    if (!live()) return;
    const c = cat(it.category) || { label: it.category, fields: [], perishable: true };
    const u = it.unit, BB = c.bb_label || "Best-before", cellar = it.category === "cellar";
    let drunk = null;                                              // cellar: the movement just booked (Taste now, Undo)
    const tile = (lbl, val, sub) => `<div class="stat"><div class="lbl">${lbl}</div><div class="val">${val}</div><div class="sub">${sub || ""}</div></div>`;

    function render() {
      if (!live()) return;                                         // saved, but another page is open by now
      const st = it.state, lots = [...it.lots].reverse();
      const info = [["Manufacturer", pname(it.manufacturer_id)], ["Usual supplier", pname(it.supplier_id)],
                    ["Minimum stock", it.min_stock ? qty(it.min_stock, u) : "–"], ["Default price", it.price != null ? `${pMoney(c.key, u, it.price)} / ${puC(c.key, u)}` : "–"],
                    ...details(c, "item", it.data).filter(([f]) => f.type !== "sake").map(([f, t]) => [esc(f.label), esc(t)])];
      if (it.sake) info.unshift(["Sake", `<a href="#sensory/${it.sake.id}">${ico("sensory")} ${esc(it.sake.name || "–")}</a> <span class="dim">label values and tastings</span>`]);
      const dose = +((it.data || {}).dose_g_kg) || 0, pk = st.last_price ?? it.price;   // koji-kin: its cost per kg koji rice
      if (dose > 0 && pk != null && pu(u) === "kg") info.push(["Per kg koji rice", `≈ ${money(pk * dose / 1000)}`]);
      const wd = it.data || {};                                          // water: from Ca and Mg
      if (it.category === "water" && wd.Ca != null && wd.Mg != null)
        info.push(["Total hardness", `${fx((wd.Ca / 40.078 + wd.Mg / 24.305) * 5.6, 2)} °dH`]);
      if (it.category === "water") info.push(["Water calculator", '<a href="#water">' + ico("water") + ' Water</a> (an empty value is unknown, not 0)']);
      const lotF = c.fields.filter(f => f.level === "lot"), pr = puC(c.key, u);
      vi.innerHTML = `
        ${head(esc(it.name), { sub: `<span class="pill">${esc(c.label)}</span> ${flags(st.flags)}`,
          btns: `${cellar && it.sake && st.stock > 0 ? `<button id="ivDrink" class="go need-doc">${ico("bottle")}Drink one</button>` : ""}
            <button id="ivEdit" class="need-write">Edit</button>
            <details class="menu need-write"><summary class="iconbtn" title="More" aria-label="More actions">${ico("more")}</summary>
              <div class="menubox"><button id="ivDel" class="danger">Delete …</button></div></details>` })}
        <section class="card" id="ivHead">
          ${drunk ? `<div class="ckdone">✓ One bottle booked as drunk. <a class="btnlink go" href="#sensory/${it.sake.id}/taste">${ico("sensory")} Taste now</a>
            <button id="ivUndoDrink">Undo</button></div>` : ""}
          <div class="stats">
            ${tile("Stock", qty(st.stock, u), st.lots_open ? `${st.lots_open} lot${st.lots_open > 1 ? "s" : ""}` : "nothing in stock")}
            ${tile("Value", st.lots_open ? money(st.value) : "–", st.value_complete ? "at lot prices" : "some lots without a price")}
            ${c.perishable ? tile("Next " + BB.toLowerCase(), dstr(st.next_best_before), "") : ""}
            ${tile("Last price", st.last_price != null ? pMoney(c.key, u, st.last_price) : "–", `per ${pr}`)}
          </div>
          <dl class="ivinfo">${info.map(([k, x]) => `<div><dt>${k}</dt><dd>${x}</dd></div>`).join("")}</dl>
          ${it.note ? `<p class="hint">${esc(it.note)}</p>` : ""}
        </section>
        <section class="card">
          <div class="card-head"><div class="htitle"><h2>Lots</h2>
            <span class="help" data-tip="One lot per delivery, or per bottling / pressing of a batch (made). Click a lot to change it, deliver from it to a buyer, count it, discard from it or block it. A blocked lot does not count as stock.">?</span></div>
            <div class="headbtns"><button id="ivRec" class="go need-write">${ico("plus")}Receipt</button></div></div>
          <div class="tablewrap"><table class="list rows">
            <thead><tr><th>Lot</th><th>Stock</th><th>Status</th><th>${cellar ? "Bought" : "Received"}</th>${c.perishable ? `<th>${BB}</th>` : ""}<th>Price / ${pr}</th>
              ${lotF.map(f => `<th>${fieldLabel(f)}</th>`).join("")}</tr></thead>
            <tbody>${lots.map(l => `<tr data-lot="${l.id}"${l.status === "empty" ? ' class="ivempty"' : ""}>
              ${main(`<b>${esc(l.code || "–")}</b>`, l.origin === "production" ? `${ico("batches")} <a href="#batches/${l.batch_id}">${esc(l.batch || "batch")}</a>` : l.supplier_id ? pname(l.supplier_id) : "")}
              <td class="rw-v">${qty(l.stock, u)}${l.received_qty !== l.stock ? `<div class="sub">of ${qty(l.received_qty, u)}</div>` : ""}</td>
              <td class="rw-e ${STATUS[l.status][0]}">${STATUS[l.status][1]}</td>${td("s", dstr(dayOf(l.received)), l.origin === "production" ? "Made" : cellar ? "Bought" : "Received")}
              ${c.perishable ? td("s", dstr(l.best_before), BB) : ""}${td("s", pMoney(c.key, u, l.price), `Per ${pr}`)}
              ${lotF.map(f => td("s", esc(fieldText(f, l.data[f.key]) ?? "–"), esc(f.label))).join("")}</tr>`).join("")
              || `<tr class="qrow"><td colspan="${5 + lotF.length + (c.perishable ? 1 : 0)}" class="hint">No lots yet: + Receipt when a delivery comes in.</td></tr>`}</tbody>
          </table></div>
          <div id="ivLotForm"></div>
        </section>
        <section class="card">
          <div class="card-head"><div class="htitle"><h2>Movements</h2></div></div>
          <div class="tablewrap"><table class="ptable rows">
            <thead><tr><th>Movement</th><th>Quantity</th><th>Time</th><th>Batch / buyer / lab</th><th>Note</th><th></th></tr></thead>
            <tbody>${it.moves.map(m => `<tr>${main(MOVE[m.kind] || m.kind, m.lot ? `lot ${esc(m.lot)}` : "")}
              <td class="rw-v">${m.qty > 0 ? "+" : ""}${qty(m.qty, u)}</td>${td("s", fmtDate(m.ts))}${td("s", m.batch ? `<a href="#batches/${m.batch_id}">${esc(m.batch)}</a>`
                : m.partner ? `<a href="#inventory/partners/${m.partner_id}">${esc(m.partner)}</a>`
                : m.lab ? `<a href="#titration/${m.lab_id}">${ico("titration")} ${{ titration: "Titration", naoh_factor: "NaOH factor", ethanol_blank: "Ethanol blank" }[m.lab] || "Lab"}</a>` : "")}
              ${td("s", esc(m.note))}<td class="rw-x">${UNDO.includes(m.kind) ? `<button class="x need-write" data-undo="${m.id}" title="Delete this movement" aria-label="Delete this movement">✕</button>` : ""}</td></tr>`).join("")
              || '<tr class="qrow"><td colspan="6" class="hint">No movements yet.</td></tr>'}</tbody>
          </table></div>
        </section>`;
      $("ivEdit").onclick = () => {
        vi.querySelectorAll(".bhact, section:not(#ivHead)").forEach(x => { x.hidden = true; });   // the form alone, until it is closed
        $("ivHead").innerHTML = '<div id="ivForm"></div>';
        itemForm($("ivForm"), JSON.parse(JSON.stringify(it)), r => { if (r) it = { ...it, ...r }; render(); });
      };
      $("ivDel").onclick = async () => {
        if (!confirm(`Delete ${it.name}? It is hidden with its lots; the change log keeps them.`)) return;
        try { await api("DELETE", `/api/inventory/items/${it.id}`); location.hash = "#inventory"; } catch (e) { fail(e); }
      };
      $("ivRec").onclick = () => lotForm(null);
      if ($("ivDrink")) $("ivDrink").onclick = async () => {
        try {
          const r = await api("POST", `/api/sensory/sakes/${it.sake.id}/drink`, {});
          drunk = r.drunk; it = await api("GET", `/api/inventory/items/${it.id}`); render();
        } catch (e) { fail(e); }
      };
      if ($("ivUndoDrink")) $("ivUndoDrink").onclick = async () => {
        try {
          await api("DELETE", `/api/sensory/sakes/${it.sake.id}/drink/${drunk}`);
          drunk = null; it = await api("GET", `/api/inventory/items/${it.id}`); render();
        } catch (e) { fail(e); }
      };
      vi.querySelectorAll("tr[data-lot]").forEach(tr => tr.onclick = e => { if (!e.target.closest("a")) lotForm(it.lots.find(x => x.id === +tr.dataset.lot)); });
      vi.querySelectorAll("[data-undo]").forEach(b => b.onclick = async () => {
        if (!confirm("Delete this movement?")) return;
        try { it = await api("DELETE", `/api/inventory/moves/${b.dataset.undo}`); render(); } catch (e) { fail(e); }
      });
    }

    // a lot as a dialog: its data, or one booking (count, discard, drunk, delivery) at a time
    function lotForm(lot) {
      const isNew = !lot, l = lot || { supplier_id: it.supplier_id, received: Date.now() / 1000, price: it.price, data: {} };
      const lotFields = c.fields.filter(f => f.level === "lot"), made = l.origin === "production";
      const step = { kg: "0.1", L: "0.1", g: "1", ml: "10" }[u] || "1", cur = esc(D.currency), today = dayOf(Date.now() / 1000);
      const MODES = [["lot", "Lot"], ["count", "Count"], ["discard", "Discard"], ...(cellar ? [["drink", "Drunk"]] : []), ["out", "Deliver"]];
      const GO = { lot: "Save", count: "Book the count", discard: "Book as discarded", drink: "Book as drunk", out: "Book the delivery" };
      const part = (k, html) => `<div class="fieldset" data-part="${k}"${k === "lot" ? "" : " hidden"}>${html}</div>`;
      const why = id => `<label>Reason (optional)<input class="txt" id="${id}" maxlength="200"></label>`;
      let mode = "lot", touched = false;
      const sh = sheet($("ivLotForm"), { title: isNew ? "Receipt" : `Lot ${l.code || "–"}`, isNew: isNew || made, wide: lotFields.length > 4,   // a made lot goes with its bottling
        sub: `<span>${esc(it.name)}</span>${isNew ? "" : `<span>· ${qty(l.stock, u)} · <span class="${STATUS[l.status][0]}">${STATUS[l.status][1]}</span></span>`}`,
        body: `${isNew || !CAN("write") ? "" : `<div id="lMode">${segs("lMode", MODES, "lot")}</div>`}
          ${part("lot", `${made ? `<div class="sub">Made by batch <a href="#batches/${l.batch_id}">${esc(l.batch || "")}</a>: the quantity follows its bottling or pressing.</div>` : ""}
            <div class="two"><label>Lot code<input class="txt" id="lCode" maxlength="60" value="${esc(v(l.code))}" placeholder="as on the pack"></label>
              ${made ? "" : `<label>${cellar ? "Shop" : "Supplier"}${partnerSelect("lSup", l.supplier_id, "supplier")}</label>`}
              <label>${made ? "Made" : cellar ? "Bought" : "Received"}<input type="date" id="lRec" value="${dayOf(l.received)}"${made ? " disabled" : ""}></label>
              ${c.perishable ? `<label>${BB}<input type="date" id="lBb" value="${v(l.best_before)}"></label>` : ""}</div>
            <div class="three"><label>Quantity [${u}]<input type="number" inputmode="decimal" step="any" min="0" id="lQty" value="${isNew ? "" : v(l.received_qty)}"${made ? " disabled" : ""}></label>
              <label>${made ? "Cost" : "Price"} [${cur}/${puC(c.key, u)}]<input type="number" inputmode="decimal" step="any" min="0" id="lPrice" value="${v(pShow(c.key, u, l.price))}"></label>
              <label>or total [${cur}]<input type="number" inputmode="decimal" step="any" min="0" id="lTotal"></label></div>
            ${lotFields.length ? `<div class="two" id="lFields">${fieldsHtml(c, "lot", l.data)}</div>` : ""}
            <label>Note<textarea id="lotNote" rows="2">${esc(v(l.note))}</textarea></label>
            ${isNew ? "" : `<div class="btns"><button type="button" id="lBlock">${l.blocked ? "Unblock" : "Block"}</button>
              <button type="button" class="proonly" data-go="#inventory/trace/${l.id}">Trace</button></div>`}`)}
          ${isNew ? "" : part("count", bigNum("lCount", "Counted", u, "", step, l.stock) + why("lWhyC") + '<div class="sub">Books the difference as a correction.</div>')
            + part("discard", bigNum("lDisc", "Discarded", u, "", step, null) + why("lWhyD"))
            + (cellar ? part("drink", bigNum("lDrink", "Drunk", u, 1, "1", null) + why("lWhyR")) : "")
            + part("out", `<label>Buyer${partnerSelect("lBuyer", null, "buyer")}</label>${bigNum("lOutQty", "Quantity", u, "", step, null)}
              <div class="two"><label>Date<input type="date" id="lOutDay" value="${today}"></label>
                <label>Delivery note / invoice<input class="txt" id="lOutNote" maxlength="200" placeholder="optional"></label></div>`)}`,
      }, {
        save: async () => {
          const move = body => api("POST", `/api/inventory/lots/${l.id}/moves`, body);
          if (mode === "count") it = await move({ kind: "count", counted: num($("lCount").value), note: $("lWhyC").value });
          else if (mode === "discard") it = await move({ kind: "discard", qty: num($("lDisc").value), note: $("lWhyD").value });
          else if (mode === "drink") it = await move({ kind: "drink", qty: num($("lDrink").value) || 1, note: $("lWhyR").value });
          else if (mode === "out") {
            const day = $("lOutDay").value;
            it = await move({ kind: "out", qty: num($("lOutQty").value), partner_id: pid("lBuyer"), ts: day === today ? Date.now() / 1000 : tsOf(day), note: $("lOutNote").value });
          } else {
            const rec = $("lRec").value;               // the same day keeps the time (order of the movements)
            const body = { code: $("lCode").value, supplier_id: made ? null : pid("lSup"), received: rec === dayOf(l.received) ? l.received : tsOf(rec),
                           best_before: $("lBb") ? $("lBb").value : null, price: pKeep(c.key, u, num($("lPrice").value)),
                           data: $("lFields") ? readFields($("lFields")) : {}, note: $("lotNote").value };
            if (!made) body.qty = num($("lQty").value);
            it = isNew ? await api("POST", `/api/inventory/items/${it.id}/lots`, body) : await api("PUT", `/api/inventory/lots/${l.id}`, body);
          }
          return true;
        },
        remove: async () => {
          if (!confirm("Delete this lot with its movements? The change log keeps it.")) return false;
          it = await api("DELETE", `/api/inventory/lots/${l.id}`);
          return true;
        },
        closed: () => {},
        done: async () => render(),
      });
      const { dlg } = sh, form = dlg.querySelector("form");
      dlg.querySelectorAll("[data-go]").forEach(bt => bt.onclick = () => { location.hash = bt.dataset.go; });
      if ($("lSup")) wirePartner("lSup");
      if ($("lBuyer")) wirePartner("lBuyer");
      const total = () => {
        const t = num($("lTotal").value), q = num($("lQty").value);
        if (t != null && q > 0) $("lPrice").value = perG(c.key, u) ? +(t / q).toFixed(6) : +(t / q * PER(u)).toFixed(4);
      };
      $("lTotal").addEventListener("input", total); $("lQty").addEventListener("input", total);
      $("lPrice").addEventListener("input", () => { $("lTotal").value = ""; });
      form.addEventListener("input", () => { touched = true; });
      if ($("lMode")) {
        const show = m => {
          mode = m;
          dlg.querySelectorAll("[data-part]").forEach(x => { x.hidden = x.dataset.part !== m; });
          dlg.querySelector("[data-save]").textContent = GO[m];
          const del = dlg.querySelector("[data-del]");
          if (del) del.hidden = m !== "lot";
        };
        $("lMode").addEventListener("input", e => e.stopPropagation());    // choosing is no entry yet
        $("lMode").addEventListener("change", e => {
          const to = e.target.value;
          if (touched && !confirm("Discard unsaved changes?")) { $("lMode").querySelector(`[value="${mode}"]`).checked = true; return; }
          if (touched) { form.reset(); touched = false; sh.leave(); $("lMode").querySelector(`[value="${to}"]`).checked = true; }
          show(to);
        });
      }
      if ($("lBlock")) $("lBlock").onclick = async () => {
        if (!l.blocked && !confirm("Block this lot? It no longer counts as stock (e.g. a recall or a quality problem).")) return;
        try { it = await api("PUT", `/api/inventory/lots/${l.id}`, { blocked: !l.blocked }); setDirty(false); render(); } catch (e) { fail(e); }
      };
      lockWrite(dlg);
    }

    render();
  }

  // ───────── partners
  async function partnersView(sel) {
    const live = pageLive();
    await load();
    if (!live()) return;
    const render = () => {
      if (!live()) return;
      vi.innerHTML = `${head("Partners", { btns: `<button id="pAdd" class="go need-write">${ico("plus")}Partner</button>`,
          help: "Manufacturers, suppliers and buyers, chosen from this list in items and lots so the names stay the same (needed for tracing). A partner shows what went out to them (deliveries from a lot). They stay on this dashboard." })}
        <section class="card"><div class="tablewrap"><table class="list rows">
            <thead><tr><th>Name</th><th>Roles</th><th>City</th><th>Contact</th><th>Note</th></tr></thead>
            <tbody>${D.partners.map(p => `<tr data-id="${p.id}">${main(`<b>${esc(p.name)}</b>`)}
              ${td("v", p.roles.map(r => ROLE[r]).join(", ") || "–")}${td("s", esc([p.contact.zip, p.contact.city, p.contact.country].filter(Boolean).join(" ")))}
              ${td("s", esc([p.contact.person, p.contact.email, p.contact.phone].filter(Boolean).join(" · ")))}${td("s", esc(p.note))}</tr>`).join("")
              || '<tr class="qrow"><td colspan="5" class="hint">No partners yet. They can also be added right from an item or a lot.</td></tr>'}</tbody>
          </table></div><div id="pForm"></div></section>`;
      $("pAdd").onclick = () => form({});
      vi.querySelectorAll("tr[data-id]").forEach(tr => tr.onclick = () => form(D.partners.find(p => p.id === +tr.dataset.id)));
    };
    const form = async p => {
      const isNew = !p.id, ct = p.contact || {};
      let dl = [];
      if (!isNew) { try { dl = (await api("GET", `/api/partners/${p.id}`)).deliveries || []; } catch (e) { /* the form still works */ } }
      if (!live()) return;
      const box = $("pForm");
      const { dlg } = sheet(box, { title: isNew ? "New partner" : p.name, isNew, sub: "", wide: dl.length > 0,
        body: `<label>Name<input class="txt" id="ptName" maxlength="80" value="${esc(v(p.name))}"></label>
          <div class="ptroles">${Object.entries(ROLE).map(([k, l]) => `<label class="chk"><input type="checkbox" data-role="${k}"${(p.roles || []).includes(k) ? " checked" : ""}> ${l}</label>`).join("")}</div>
          <div class="two">${Object.entries(CONTACT).map(([k, l]) => `<label>${l}<input class="txt" data-ct="${k}" maxlength="120" value="${esc(v(ct[k]))}"></label>`).join("")}</div>
          <label>Note<textarea id="ptNote" rows="2">${esc(v(p.note))}</textarea></label>
          ${dl.length ? `<div class="fieldset"><div class="flbl">Went out to ${esc(p.name)}</div><div class="tablewrap"><table class="ptable rows">
            <thead><tr><th>Item</th><th>Quantity</th><th>Date</th><th>Batch</th><th>Note</th></tr></thead>
            <tbody>${dl.map(x => `<tr>${main(`<a href="#inventory/${x.item_id}">${esc(x.item)}</a>`, x.lot ? `lot ${esc(x.lot)}` : "")}<td class="rw-v">${qty(x.qty, x.unit)}</td>
              ${td("s", dstr(dayOf(x.ts)))}${td("s", x.batch_id ? `<a href="#batches/${x.batch_id}">${esc(x.batch || "")}</a>` : "–")}${td("s", esc(x.note))}</tr>`).join("")}</tbody>
          </table></div></div>` : ""}`,
      }, {
        save: async () => {
          const body = { name: $("ptName").value, note: $("ptNote").value,
                         roles: [...dlg.querySelectorAll("[data-role]:checked")].map(x => x.dataset.role),
                         contact: Object.fromEntries([...dlg.querySelectorAll("[data-ct]")].map(x => [x.dataset.ct, x.value])) };
          if (isNew) await api("POST", "/api/partners", body); else await api("PUT", `/api/partners/${p.id}`, body);
          return true;
        },
        remove: async () => {
          if (!confirm(`Delete ${p.name}?`)) return false;
          await api("DELETE", `/api/partners/${p.id}`);
          return true;
        },
        closed: () => {},
        done: async () => { await load(); render(); },
      });
      lockWrite(dlg);
    };
    render();
    const first = sel && D.partners.find(p => p.id === sel);
    if (first) form(first);
  }

  // ───────── traceability (pro mode, trace_api.py)
  const KIND = { rice: "Rice", "koji-kin": "Koji-kin", addition: "Addition", water: "Water", dilution: "Dilution water", packaging: "Packaging" };
  const TRACE_HELP = "One step back and one step forward (EU food law, Reg. (EC) 178/2002 Art. 18): where a lot came from "
    + "(supplier, or the inputs of the batch that made it), which batches used it, what they made from it and which buyers got it. "
    + "A recall drill: pick a lot, see how fast everything is found, keep the report. A real recall blocks the lot and all product lots made from it.";
  const lotTxt = (item, code) => `${esc(item)} · ${esc(code || "no lot code")}`;
  const inputLot = x => x.lot ? `<a href="#inventory/trace/${x.lot.id}">${lotTxt(x.lot.item, x.lot.code)}</a>${x.lot.blocked ? ' <span class="bad">blocked</span>' : ""}`
    : x.ref ? `${esc(x.ref)} <span class="dim">(external)</span>` : x.item_id ? `${esc(x.item || "tap water")} <span class="dim">(tap water)</span>`
    : '<span class="bad">no lot</span>';
  const inputQty = x => x.amount == null ? "–" : qty(x.amount, x.unit || (x.lot && x.lot.unit) || "");

  async function traceSearch() {
    const live = pageLive();
    vi.innerHTML = `${head("Trace", { help: TRACE_HELP })}<section class="card">
        <label class="trq">Lot code, lot number, item or batch<input class="txt" id="trQ" placeholder="e.g. R1, KIN-7, Yamada, 261107" autocomplete="off"></label>
        <div id="trRes"></div>
      </section>`;
    let t = null;
    $("trQ").oninput = () => { clearTimeout(t); t = setTimeout(go, 250); };
    $("trQ").focus();
    async function go() {
      const q = $("trQ").value.trim();
      if (q.length < 2) { $("trRes").innerHTML = '<p class="hint">At least 2 characters.</p>'; return; }
      let r;
      try { r = await api("GET", "/api/trace/search?q=" + encodeURIComponent(q)); } catch (e) { if (live()) fail(e); return; }
      if (!live()) return;
      $("trRes").innerHTML = `
        ${r.lots.length ? `<h3 class="subhead">Lots</h3><div class="tablewrap"><table class="list rows">
          <thead><tr><th>Lot</th><th>Origin</th><th>Received / made</th><th></th></tr></thead>
          <tbody>${r.lots.map(l => `<tr data-go="#inventory/trace/${l.id}">${main(`<b>${lotTxt(l.item, l.code)}</b>`)}
            ${td("s", l.origin === "production" ? "made by " + esc(l.batch || "a batch") : "bought")}${td("s", dstr(dayOf(l.received)))}
            ${td("v", l.blocked ? '<span class="bad">blocked</span>' : "")}</tr>`).join("")}</tbody></table></div>` : ""}
        ${r.refs.length ? `<h3 class="subhead">External lot numbers</h3><div class="tablewrap"><table class="list rows">
          <thead><tr><th>Lot number</th><th>Named in</th></tr></thead>
          <tbody>${r.refs.map(x => `<tr class="qrow">${main(`<b>${esc(x.ref)}</b>`)}${td("w", x.batches.map(b =>
            `<a href="#batches/${b.id}/trace">${esc(b.name)}</a> (${esc(b.what)})`).join(", "))}</tr>`).join("")}</tbody></table></div>` : ""}
        ${r.batches.length ? `<h3 class="subhead">Batches</h3><div class="tablewrap"><table class="list rows"><tbody>${r.batches.map(b =>
          `<tr data-go="#batches/${b.id}/trace">${main(`<b>${esc(b.name)}</b>`)}${td("v", esc(b.status))}</tr>`).join("")}</tbody></table></div>` : ""}
        ${r.lots.length || r.refs.length || r.batches.length ? "" : '<p class="hint">Nothing found.</p>'}`;
      $("trRes").querySelectorAll("tr[data-go]").forEach(tr => tr.onclick = () => { location.hash = tr.dataset.go; });
    }
  }

  async function lotTrace(lid) {
    const t0 = performance.now(), live = pageLive();
    let t;
    try { [t] = await Promise.all([api("GET", `/api/inventory/lots/${lid}/trace`), D ? null : load()]); }
    catch (e) { if (live()) vi.innerHTML = `<section class="card"><p>${esc(e.message)}</p>${back}</section>`; return; }
    if (!live()) return;
    const ms = performance.now() - t0, L = t.lot, B = t.balance, u = L.unit;
    const tile = (lbl, val, sub) => `<div class="stat"><div class="lbl">${lbl}</div><div class="val">${val}</div><div class="sub">${sub || ""}</div></div>`;
    const n = t.buyers.reduce((s, b) => s + b.deliveries.length, 0);
    vi.innerHTML = `
      ${head(lotTxt(L.item, L.code), { help: TRACE_HELP, to: "#inventory/trace", name: "Trace", sub: L.blocked ? '<span class="pill bad">blocked</span>' : "",
        btns: `<a class="btnlink" href="/api/inventory/lots/${lid}/trace.xlsx">${ico("save")} Recall report</a><button id="trRecall" class="stop need-write">Recall: block all</button>` })}
      <section class="card">
        <dl class="ivinfo">${[["Origin", L.origin === "production" ? `made by batch <a href="#batches/${L.batch_id}/trace">${esc(L.batch || "")}</a>` : "bought"],
            ...(L.origin === "production" ? [] : [["Supplier", esc(L.supplier || "–")], ["Manufacturer", esc(L.manufacturer || "–")]]),
            ["Received / made", dstr(dayOf(L.received))], ["Best-before", dstr(L.best_before)], ["Item", `<a href="#inventory/${L.item_id}">${esc(L.item)}</a>`]]
          .map(([k, x]) => `<div><dt>${k}</dt><dd>${x}</dd></div>`).join("")}</dl>
        <div class="stats">
          ${tile("Received / made", qty(B.in, u))}${tile("Used by batches", qty(B.used, u), `${t.batches.length} batch${t.batches.length === 1 ? "" : "es"}`)}
          ${tile("Out to buyers", qty(B.out, u))}${tile("Discarded", qty(B.discarded, u))}
          ${tile("Corrected", qty(B.corrected, u), "counts")}${tile("Stock", qty(B.stock, u))}
        </div>
        <p class="hint">Found in ${fx(ms / 1000, 2)} s: ${t.batches.length} batch${t.batches.length === 1 ? "" : "es"}, ${t.products.length} product lot${t.products.length === 1 ? "" : "s"},
          ${t.buyers.length} buyer${t.buyers.length === 1 ? "" : "s"} (${n} deliver${n === 1 ? "y" : "ies"}) · ${fmtDate(t.generated)}.</p>
      </section>
      ${t.back ? `<section class="card"><div class="card-head"><div class="htitle"><h2>One step back: the inputs of ${esc(L.batch || "its batch")}</h2></div></div>
        <div class="tablewrap"><table class="ptable rows"><thead><tr><th>What</th><th>Amount</th><th>Input</th><th>Time</th><th>Lot</th><th>Supplier</th></tr></thead>
        <tbody>${t.back.map(x => `<tr>${main(esc(x.what))}${td("v", inputQty(x))}${td("s", KIND[x.kind] || x.kind)}${td("s", fmtDate(x.ts))}
          ${td("s", inputLot(x), "Lot")}${td("s", esc((x.lot && x.lot.supplier) || ""))}</tr>`).join("")
          || '<tr class="qrow"><td colspan="6" class="hint">No inputs logged.</td></tr>'}</tbody></table></div></section>` : ""}
      ${t.batches.length ? `<section class="card"><div class="card-head"><div class="htitle"><h2>Batches that used it</h2></div></div>
        <div class="tablewrap"><table class="ptable rows"><thead><tr><th>Batch</th><th>Used</th><th>Status</th><th>Started</th></tr></thead>
        <tbody>${t.batches.map(b => `<tr>${main(`<a href="#batches/${b.id}/trace">${esc(b.name)}</a>`)}${td("v", qty(b.qty, u))}${td("s", esc(b.status))}
          ${td("s", b.started ? fmtDate(b.started) : "–", "Started")}</tr>`).join("")}</tbody></table></div></section>` : ""}
      <section class="card"><div class="card-head"><div class="htitle"><h2>Products</h2></div></div>
        ${t.products.length ? `<div class="tablewrap"><table class="ptable rows"><thead><tr><th>Product lot</th><th>Stock</th><th>Batch</th><th>Made</th><th>Out</th><th></th></tr></thead>
        <tbody>${t.products.map(p => `<tr>${main(`<a href="#inventory/trace/${p.lot_id}">${lotTxt(p.item, p.code)}</a>`)}${td("v", qty(p.balance.stock, p.unit))}
          ${td("s", p.batch_id ? `<a href="#batches/${p.batch_id}/trace">${esc(p.batch || "")}</a>` : "–")}${td("s", qty(p.balance.in, p.unit), "Made")}
          ${td("s", qty(p.balance.out, p.unit), "Out")}${td("w", p.blocked ? '<span class="bad">blocked</span>' : "")}</tr>`).join("")}</tbody></table></div>`
          : '<p class="hint">No product lots from it yet.</p>'}
      </section>
      <section class="card"><div class="card-head"><div class="htitle"><h2>One step forward: buyers</h2></div></div>
        ${t.buyers.length ? `<div class="tablewrap"><table class="ptable rows"><thead><tr><th>Buyer</th><th>Quantity</th><th>Date</th><th>Product lot</th><th>Note</th></tr></thead>
        <tbody>${t.buyers.flatMap(by => by.deliveries.map(d => `<tr>${main(by.id ? `<a href="#inventory/partners/${by.id}"><b>${esc(by.name)}</b></a>` : esc(by.name), esc(by.contact))}
          ${td("v", qty(d.qty, d.unit))}${td("s", dstr(dayOf(d.ts)))}${td("s", lotTxt(d.item, d.code))}${td("s", esc(d.note))}</tr>`)).join("")}</tbody></table></div>`
          : '<p class="hint">Nothing went out to buyers.</p>'}
      </section>`;
    $("trRecall").onclick = async () => {
      const k = 1 + t.products.filter(p => p.lot_id !== lid).length;
      if (!confirm(`Recall: block ${lotTxt(L.item, L.code).replace(/&[^;]+;/g, "")} and the product lots made from it (${k} lot${k === 1 ? "" : "s"} in all)? `
        + "Blocked lots no longer count as stock; each can be unblocked in its item.")) return;
      try {
        const r = await api("POST", `/api/inventory/lots/${lid}/recall`);
        alert(r.blocked.length ? "Blocked:\n" + r.blocked.join("\n") : "All of them were blocked already.");
        D = null; lotTrace(lid);
      } catch (e) { fail(e); }
    };
  }

  // ───────── fields & categories
  const FIELDS_HELP = "The built-in fields are used by the dashboard (polish ratio, cfu/g, cells per mL, pitch rate, pure substance, size, water source). Add your own fields to any category, per item or per lot, and own categories for other goods. Removing a field hides it; values already entered stay in the records.";
  async function fieldsView() {
    const live = pageLive();
    let S;
    try { [S] = await Promise.all([api("GET", "/api/inventory/settings"), load()]); }
    catch (e) { if (live()) fail(e); return; }
    if (!live()) return;
    const fieldRows = (list, where) => list.map((f, i) => `<tr>
        <td data-l="Label"><input class="txt" data-f="${where}.${i}.label" value="${esc(f.label)}" maxlength="40"></td>
        <td data-l="Type"><select data-f="${where}.${i}.type">${TYPES.map(([k, l]) => `<option value="${k}"${k === f.type ? " selected" : ""}>${l}</option>`).join("")}</select></td>
        <td data-l="Unit"><input class="txt short" data-f="${where}.${i}.unit" value="${esc(v(f.unit))}" maxlength="12"></td>
        <td data-l="Per"><select data-f="${where}.${i}.level"><option value="item">Item</option><option value="lot"${f.level === "lot" ? " selected" : ""}>Lot</option></select></td>
        <td data-l="Choices"${f.type === "select" ? "" : ' class="nil"'}><input class="txt" data-f="${where}.${i}.options" value="${esc((f.options || []).map(o => o[0]).join(", "))}"
          placeholder="${f.type === "select" ? "a, b, c" : ""}"${f.type === "select" ? "" : " disabled"}></td>
        <td class="xcol"><button class="x" data-fdel="${where}.${i}" title="Remove" aria-label="Remove the field">✕</button></td></tr>`).join("");
    const table = (list, where) => `${list.length ? `<table class="ptable cards ivfields"><thead><tr><th>Label</th><th>Type</th><th>Unit</th><th>Per</th>
        <th>Choices</th><th></th></tr></thead><tbody>${fieldRows(list, where)}</tbody></table>` : ""}
        <div class="btns"><button data-fadd="${where}">${ico("plus")}Field</button></div>`;
    const opened = new Set(Object.keys(S.extra).filter(k => S.extra[k].length));     // folded: categories without own fields
    const listOf = where => {
      const [a, b] = where.split(":");
      if (a === "extra") return (S.extra[b] = S.extra[b] || []);
      return S.own[+b].fields;
    };
    const render = () => {
      vi.innerHTML = `${head("Fields &amp; categories", { help: FIELDS_HELP, btns: '<span class="dirtyhint" hidden>unsaved changes</span><button id="catSave" class="go">Save</button>' })}
        <section class="card"><div class="mgroups"><div class="mgroup"><h3>Warnings</h3>
            <label>Best-before soon: days before<input type="number" min="0" max="365" step="1" id="sWarn" value="${S.warn_days}"></label></div>
            <div class="mgroup"><h3>Shopping list</h3>
            <label class="chk"><input type="checkbox" id="sPlanNeed"${S.plan_need ? " checked" : ""}> Count what planned batches need</label></div></div></section>
        <section class="card"><div class="card-head"><div class="htitle"><h2>Fields</h2></div></div>
          ${D.categories.filter(c => c.builtin).map(c => { const n = (S.extra[c.key] || []).length; return `<details class="ivcat" data-cat="${c.key}"${opened.has(c.key) ? " open" : ""}>
            <summary><b>${esc(c.label)}</b> <span class="dim">stock in ${c.unit}${n ? ` · ${n} own field${n === 1 ? "" : "s"}` : ""}</span></summary>
            <p class="hint">Built in: ${c.fields.filter(f => !f.extra).map(f => `${esc(f.label)}${f.level === "lot" ? " (lot)" : ""}`).join(", ")}${c.perishable ? ", best-before (lot)" : ""}</p>
            ${table(S.extra[c.key] || [], "extra:" + c.key)}</details>`; }).join("")}</section>
        <section class="card"><div class="card-head"><div class="htitle"><h2>Own categories</h2></div>
            <div class="headbtns"><button id="sAddCat">${ico("plus")}Category</button></div></div>
          ${S.own.map((c, i) => `<div class="ivown"><div class="ivrow">
              <input class="txt" data-c="${i}.label" value="${esc(c.label)}" maxlength="40" aria-label="Name of the category">
              <label>Stock in <select data-c="${i}.unit">${D.units.map(u => `<option${u === c.unit ? " selected" : ""}>${u}</option>`).join("")}</select></label>
              <label class="chk"><input type="checkbox" data-c="${i}.perishable"${c.perishable ? " checked" : ""}> best-before</label>
              <button class="x" data-cdel="${i}" title="Remove the category" aria-label="Remove the category">✕</button></div>
            ${table(c.fields, "own:" + i)}</div>`).join("") || '<p class="hint">None yet.</p>'}
        </section>`;
      vi.querySelectorAll("details.ivcat").forEach(d => d.addEventListener("toggle", () => { if (d.isConnected) opened[d.open ? "add" : "delete"](d.dataset.cat); }));
      const field = path => { const [w, i, k] = path.split("."); return [listOf(w)[+i], k]; };
      vi.querySelectorAll("[data-f]").forEach(el => el.oninput = el.onchange = () => {
        const [f, k] = field(el.dataset.f);
        f[k] = k === "options" ? el.value.split(",").map(s => s.trim()).filter(Boolean).map(s => [s, s]) : el.value;
        if (k === "type") render();
        setDirty(true);                                            // after render(): it draws the head anew
      });
      vi.querySelectorAll("[data-fdel]").forEach(b => b.onclick = () => { const [w, i] = b.dataset.fdel.split("."); listOf(w).splice(+i, 1); render(); setDirty(true); });
      vi.querySelectorAll("[data-fadd]").forEach(b => b.onclick = () => { listOf(b.dataset.fadd).push({ label: "New field", type: "text", level: "item" }); render(); setDirty(true); });
      vi.querySelectorAll("[data-c]").forEach(el => el.oninput = el.onchange = () => {
        const [i, k] = el.dataset.c.split(".");
        S.own[+i][k] = k === "perishable" ? el.checked : el.value; setDirty(true);
      });
      vi.querySelectorAll("[data-cdel]").forEach(b => b.onclick = () => { S.own.splice(+b.dataset.cdel, 1); render(); setDirty(true); });
      $("sAddCat").onclick = () => { S.own.push({ label: "New category", unit: "pcs", perishable: true, fields: [] }); render(); setDirty(true); };
      $("sWarn").oninput = () => { S.warn_days = $("sWarn").value; setDirty(true); };
      $("sPlanNeed").onchange = () => { S.plan_need = $("sPlanNeed").checked; setDirty(true); };
      $("catSave").onclick = async () => {
        try { S = await api("PUT", "/api/inventory/settings", { extra: S.extra, own: S.own, warn_days: S.warn_days, plan_need: S.plan_need }); setDirty(false); await load(); render(); }
        catch (e) { fail(e); }
      };
      lockView(vi);
    };
    render();
  }

  // ───────── prices: the currency of all prices, items without a price (the costs of batches come from here)
  const CUR_HELP = "One currency for every price of the dashboard. Changing it converts all prices by a factor (the exchange "
    + "rate), clears them, or keeps the numbers: inventory default and lot prices, the waters of the plans. The change log keeps "
    + "the old prices.";
  const COST_HELP = "The costs of a batch come from the inventory only: what it booked from lots at the lot prices; what is not "
    + "booked yet is estimated at the item's price (its last lot received up to the start of the batch, else its default price). "
    + "A simple inventory: one lot per item without a lot code or best-before, only with its price.";
  async function pricesView() {
    const live = pageLive();
    try { await load(); } catch (e) { if (live()) fail(e); return; }
    if (!live()) return;
    const lotPrice = it => it.lots.some(l => l.price != null);
    const none = D.items.filter(it => it.category !== "product" && it.price == null && !lotPrice(it));
    const cat = k => (D.categories.find(c => c.key === k) || { label: k }).label;
    const render = () => {
      const curs = [...new Set(["€", "$", "£", "CHF", "¥", D.currency])];
      vi.innerHTML = `${head("Prices &amp; currency")}<section class="card">
          <div class="card-head"><div class="htitle"><h2>Currency</h2><span class="help" data-tip="${esc(CUR_HELP)}">?</span></div></div>
          <label class="cursel">All prices in<select id="cuSel">${curs.map(x => `<option${x === D.currency ? " selected" : ""}>${esc(x)}</option>`).join("")}</select></label>
          <div id="cuBox"></div>
        </section>
        <section class="card">
          <div class="card-head"><div class="htitle"><h2>Items without a price</h2><span class="help" data-tip="${esc(COST_HELP)}">?</span></div></div>
          ${none.length ? `<p class="hint">The costs of a batch have no price for these: give them a default price, or a price when a lot is received.</p>
            <div class="tablewrap"><table class="list rows"><thead><tr><th>Item</th><th>Category</th><th>Kept in</th></tr></thead>
            <tbody>${none.map(it => `<tr data-href="#inventory/${it.id}">${main(`<b>${esc(it.name)}</b>`)}${td("s", esc(cat(it.category)))}${td("v", esc(it.unit))}</tr>`).join("")}</tbody></table></div>`
          : '<p class="hint ok">✓ Every item has a price (default price or a lot price).</p>'}
        </section>`;
      vi.querySelectorAll("tr[data-href]").forEach(tr => tr.onclick = () => location.hash = tr.dataset.href);
      lockView(vi);
      $("cuSel").onchange = () => {
        const to = $("cuSel").value, from = D.currency;
        if (to === from) { $("cuBox").innerHTML = ""; return; }
        $("cuBox").innerHTML = `<div class="mform"><p class="hint">Prices are in ${esc(from)} now. In ${esc(to)}:</p>
          <label class="cuopt"><input type="radio" name="cuMode" value="convert" checked> Convert: 1 ${esc(from)} =
            <input type="number" step="any" min="0" id="cuF"> ${esc(to)}</label>
          <label class="cuopt"><input type="radio" name="cuMode" value="clear"> Clear all prices (no price, to enter anew)</label>
          <label class="cuopt"><input type="radio" name="cuMode" value="keep"> Keep the numbers, only the symbol changes</label>
          <div class="btns"><button id="cuGo" class="go">Change to ${esc(to)}</button><button id="cuNo">Cancel</button></div></div>`;
        $("cuF").focus();
        $("cuNo").onclick = () => { $("cuSel").value = from; $("cuBox").innerHTML = ""; };
        $("cuGo").onclick = async () => {
          const mode = vi.querySelector('input[name="cuMode"]:checked').value;
          if (mode === "clear" && !confirm(`Clear every price of the inventory? The change log keeps the old ones.`)) return;
          try {
            const r = await api("POST", "/api/inventory/currency", { currency: to, mode, factor: num($("cuF").value) });
            const n = r.changed, pl = (k, w) => `${n[k]} ${w}${n[k] === 1 ? "" : "s"}`;
            const msg = `Prices now in ${to}` + (mode === "keep" ? "." : `, ${mode === "convert" ? "converted" : "cleared"}: `
              + `${pl("items", "item price")}, ${pl("lots", "lot price")}, ${pl("plans", "plan")} with water.`);
            await pricesView();
            $("cuBox").innerHTML = `<p class="hint">✓ ${esc(msg)}</p>`;
          } catch (e) { fail(e); }
        };
      };
    };
    render();
  }

  document.addEventListener("viewshown", e => {
    if (e.detail.view !== "inventory") return;
    const s = e.detail.sub;
    (s[0] === "trace" ? (/^\d+$/.test(s[1] || "") ? lotTrace(+s[1]) : traceSearch()) :
      s[0] === "partners" ? partnersView(+s[1] || null) : s[0] === "fields" ? fieldsView() : s[0] === "prices" ? pricesView()
      : s[0] === "new" ? newItem(s[1])
      : /^\d+$/.test(s[0] || "") ? itemView(+s[0]) : listView()).catch(pageFail(fail));
  });
})();
