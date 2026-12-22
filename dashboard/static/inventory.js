"use strict";
// Inventory (sake/inventory.py, inventory_api.py): items, lots, movements, partners, categories.
// Views: #inventory, #inventory/new[/<category>], #inventory/<item id>, #inventory/partners[/<id>], #inventory/fields,
// #inventory/prices (currency, items without a price), pro mode: #inventory/trace[/<lot id>] (trace_api.py).
// Prices are per kg for items kept in g, per L for ml.
(() => {
  const { $, esc, fx, api, fail, fmtDate, setDirty, flash } = window.brewingKit;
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
  const shortDetails = it => details(cat(it.category), "item", it.data).filter(([f]) => f.type !== "sake")   // cellar: the name says it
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
    await load();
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
    vi.innerHTML = `
      <section class="card">
        <div class="card-head"><div class="htitle"><h2>Inventory</h2><span class="help" data-tip="${esc(HELP)}">?</span></div>
          <div class="headbtns"><button class="proonly" data-go="#inventory/trace">🔎 Trace</button>
            <a class="btnlink proonly" href="/api/inventory/moves.csv" title="All movements for an ERP (German Excel: ; and decimal comma; ?point=1 for a decimal point)">⬇ Movements CSV</a>
            <a class="btnlink proonly" href="/api/inventory/stock.csv" title="Stock per lot for an ERP">⬇ Stock CSV</a>
            <button data-go="#inventory/prices" class="need-write">Prices &amp; currency</button><button data-go="#inventory/partners">Partners</button>
            <button data-go="#inventory/fields" class="need-write">Fields &amp; categories</button>
            <button class="go need-write" data-go="#inventory/new${filter.cat ? "/" + filter.cat : ""}">+ Item</button></div></div>
        ${items.length ? `<div class="stats">
          ${tile("Items", items.length, `${items.filter(i => i.state.lots_open).length} in stock`)}
          ${tile("Stock value", money(value), partial ? "some lots without a price" : "at lot prices")}
          ${tile("Warnings", W.length ? `<span class="${W.some(w => ["expired", "blocked", "negative"].includes(w.code)) ? "bad" : "warnc"}">${W.length}</span>` : "0", "best-before, blocked, minimum")}
          ${tile("To buy", D.shopping.length, D.shopping.length ? `about ${money(shopTotal)}` : "all above the minimum")}
        </div>` : ""}
        ${W.length ? `<ul class="ivwarn">${W.map(w => `<li><span class="ivflag ${["expired", "blocked", "negative"].includes(w.code) ? "bad" : "warnc"}">${{ expired: "expired", soon: "best-before", blocked: "blocked", negative: "count", low: "minimum" }[w.code]}</span>
          <a href="#inventory/${w.item_id}">${esc(w.name)}</a> ${wtext(w)}</li>`).join("")}</ul>` : ""}
        <div class="ivfilter">
          <button class="chip${filter.cat ? "" : " on"}" data-cat="">All <span class="dim">${items.length}</span></button>
          ${D.categories.map(c => `<button class="chip${filter.cat === c.key ? " on" : ""}" data-cat="${c.key}">${esc(c.label)} <span class="dim">${counts[c.key] || 0}</span></button>`).join("")}
          <input class="txt" id="ivQ" placeholder="Search name, lot, manufacturer …" value="${esc(filter.q)}">
        </div>
        <div class="tablewrap"><table class="list ivtable">
          <thead><tr><th>Name</th><th>Category</th><th>Details</th><th>Manufacturer</th><th>Stock</th><th>Minimum</th>
            <th>Value</th><th>Next best-before</th><th></th></tr></thead>
          <tbody id="ivRows"></tbody></table></div>
      </section>
      ${D.shopping.length ? `<section class="card">
        <div class="card-head"><div class="htitle"><h2>Shopping list</h2>
          <span class="help" data-tip="Items below their minimum stock: the amount to reach it again, the supplier and price of the last lot (else the item's).${D.plan_need ? " Planned batches: what the plans of all planned batches take (by the plan's links, else by name) comes on top of the minimum." : ""}">?</span></div>
          <div class="headbtns"><button id="ivCopy">Copy as text</button></div></div>
        <div class="tablewrap"><table class="list">
          <thead><tr><th>Item</th><th>Stock</th><th>Minimum</th>${D.plan_need ? "<th>Planned batches</th>" : ""}<th>To buy</th><th>Supplier</th><th>Cost (about)</th></tr></thead>
          <tbody>${D.shopping.map(x => `<tr data-id="${x.item_id}"><td class="nm">${esc(x.name)}</td><td>${qty(x.stock, x.unit)}</td>
            <td>${x.min_stock ? qty(x.min_stock, x.unit) : "–"}</td>${D.plan_need ? `<td>${x.planned ? qty(x.planned, x.unit) : "–"}</td>` : ""}
            <td><b>${qty(x.need, x.unit)}</b></td><td>${pname(x.supplier_id)}</td>
            <td>${money(x.cost)}</td></tr>`).join("")}</tbody></table></div></section>` : ""}`;

    const rows = () => {
      const q = filter.q.trim().toLowerCase();
      const hit = it => !q || [it.name, pname(it.manufacturer_id), shortDetails(it), ...it.lots.map(l => l.code)]
        .some(s => String(s || "").toLowerCase().includes(q));
      const list = items.filter(it => (!filter.cat || it.category === filter.cat) && hit(it));
      $("ivRows").innerHTML = list.map(it => { const st = it.state; return `<tr data-id="${it.id}">
          <td class="nm"><b>${esc(it.name)}</b></td><td>${esc(catLabel(it.category))}</td><td class="nm">${shortDetails(it)}</td>
          <td class="nm">${pname(it.manufacturer_id)}</td><td>${qty(st.stock, it.unit)}</td>
          <td>${it.min_stock ? qty(it.min_stock, it.unit) : "–"}</td><td>${st.lots_open ? money(st.value) : "–"}</td>
          <td>${dstr(st.next_best_before)}</td><td class="nm">${flags(st.flags)}</td></tr>`; }).join("")
        || `<tr class="qrow"><td colspan="9" class="hint">${items.length ? "Nothing matches." : "No items yet: + Item, e.g. your rice, koji-kin, yeast, lactic acid, bottles."}</td></tr>`;
      vi.querySelectorAll("#ivRows tr[data-id]").forEach(tr => tr.onclick = () => { location.hash = "#inventory/" + tr.dataset.id; });
    };
    rows();
    vi.querySelectorAll("[data-go]").forEach(b => b.onclick = () => { location.hash = b.dataset.go; });
    vi.querySelectorAll("[data-cat]").forEach(b => b.onclick = () => {
      filter.cat = b.dataset.cat;
      vi.querySelectorAll("[data-cat]").forEach(x => x.classList.toggle("on", x === b));
      vi.querySelector(".headbtns .go").dataset.go = "#inventory/new" + (filter.cat ? "/" + filter.cat : "");
      rows();
    });
    $("ivQ").oninput = () => { filter.q = $("ivQ").value; rows(); };
    vi.querySelectorAll("section:nth-of-type(2) tr[data-id]").forEach(tr => tr.onclick = () => { location.hash = "#inventory/" + tr.dataset.id; });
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
          <div class="mgroup"><h3>${isNew ? "New item" : "Item"}</h3>
            <label>Category<select id="iCat">${D.categories.map(x => `<option value="${x.key}"${x.key === c.key ? " selected" : ""}>${esc(x.label)}</option>`).join("")}</select></label>
            <label>Name<input class="txt" id="iName" maxlength="80" value="${esc(v(it.name))}"></label>
            <label>Stock kept in<select id="iUnit">${D.units.map(u => `<option${u === (it.unit || c.unit) ? " selected" : ""}>${u}</option>`).join("")}</select></label>
            <label>Minimum stock<input type="number" step="any" min="0" id="iMin" value="${v(it.min_stock)}" placeholder="none"></label>
            <label><span id="iPriceL">Default price [${esc(D.currency)} per ${puC(c.key, it.unit || c.unit)}]</span><input type="number" step="any" min="0" id="iPrice" value="${v(pShow(c.key, it.unit || c.unit, it.price))}"></label>
          </div>
          <div class="mgroup"><h3>Partners</h3>
            <label>Manufacturer${partnerSelect("iMfr", it.manufacturer_id, "manufacturer")}</label>
            <label>Usual supplier${partnerSelect("iSup", it.supplier_id, "supplier")}</label>
            <div class="sub">The supplier of each delivery is set on its lot.</div>
          </div>
          <div class="mgroup" id="iFields"><h3>${esc(c.label)}</h3>${fieldsHtml(c, "item", it.data)}
            ${c.fields.some(f => f.level === "lot") ? `<div class="sub">Per lot: ${c.fields.filter(f => f.level === "lot").map(f => esc(f.label)).join(", ")}${c.perishable ? ", best-before" : ""}, lot code, supplier, price.</div>` : ""}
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
    await load();
    vi.innerHTML = `<section class="card"><div class="card-head"><div class="htitle">${back}</div></div><div id="ivForm"></div></section>`;
    const c = cat(catKey) || D.categories[0];
    itemForm($("ivForm"), { category: c.key, unit: c.unit, data: {} }, r => { location.hash = r ? "#inventory/" + r.id : "#inventory"; });
    $("iName").focus();
  }

  // ───────── item detail: lots, movements
  async function itemView(id) {
    let it;
    try { [it] = await Promise.all([api("GET", `/api/inventory/items/${id}`), load()]); }
    catch (e) { vi.innerHTML = `<section class="card"><p>${esc(e.message)}</p>${back}</section>`; return; }
    let lotOpen = null;                                            // lot id or "new"
    const c = cat(it.category) || { label: it.category, fields: [], perishable: true };
    const u = it.unit, BB = c.bb_label || "Best-before", cellar = it.category === "cellar";
    let drunk = null;                                              // cellar: the movement just booked (Taste now, Undo)
    const tile = (lbl, val, sub) => `<div class="stat"><div class="lbl">${lbl}</div><div class="val">${val}</div><div class="sub">${sub || ""}</div></div>`;

    function render() {
      const st = it.state, lots = [...it.lots].reverse();
      const info = [["Category", esc(c.label)], ["Manufacturer", pname(it.manufacturer_id)], ["Usual supplier", pname(it.supplier_id)],
                    ["Minimum stock", it.min_stock ? qty(it.min_stock, u) : "–"], ["Default price", it.price != null ? `${pMoney(c.key, u, it.price)} / ${puC(c.key, u)}` : "–"],
                    ...details(c, "item", it.data).filter(([f]) => f.type !== "sake").map(([f, t]) => [esc(f.label), esc(t)])];
      if (it.sake) info.unshift(["Sake", `<a href="#sensory/${it.sake.id}">👃 ${esc(it.sake.name || "–")}</a> <span class="dim">label values and tastings</span>`]);
      const dose = +((it.data || {}).dose_g_kg) || 0, pk = st.last_price ?? it.price;   // koji-kin: its cost per kg koji rice
      if (dose > 0 && pk != null && pu(u) === "kg") info.push(["Per kg koji rice", `≈ ${money(pk * dose / 1000)}`]);
      const wd = it.data || {};                                          // water: from Ca and Mg
      if (it.category === "water" && wd.Ca != null && wd.Mg != null)
        info.push(["Total hardness", `${fx((wd.Ca / 40.078 + wd.Mg / 24.305) * 5.6, 2)} °dH`]);
      if (it.category === "water") info.push(["Water calculator", '<a href="#water">💧 Water</a> (an empty value is unknown, not 0)']);
      vi.innerHTML = `
        <section class="card" id="ivHead">
          <div class="card-head"><div class="htitle">${back}</div>
            <div class="headbtns">${cellar && it.sake && st.stock > 0 ? '<button id="ivDrink" class="go need-doc">🍶 Drink one</button>' : ""}
              <button id="ivEdit" class="need-write">Edit</button><button id="ivDel" class="stop need-write">Delete</button></div></div>
          <div class="bhead"><div class="ivname">${esc(it.name)}</div>${flags(st.flags)}</div>
          ${drunk ? `<div class="ckdone">✓ One bottle booked as drunk. <a class="btnlink go" href="#sensory/${it.sake.id}/taste">👃 Taste now</a>
            <button id="ivUndoDrink">Undo</button></div>` : ""}
          <dl class="ivinfo">${info.map(([k, x]) => `<dt>${k}</dt><dd>${x}</dd>`).join("")}</dl>
          ${it.note ? `<p class="hint">${esc(it.note)}</p>` : ""}
          <div class="stats">
            ${tile("Stock", qty(st.stock, u), st.lots_open ? `${st.lots_open} lot${st.lots_open > 1 ? "s" : ""}` : "nothing in stock")}
            ${tile("Value", st.lots_open ? money(st.value) : "–", st.value_complete ? "at lot prices" : "some lots without a price")}
            ${c.perishable ? tile("Next " + BB.toLowerCase(), dstr(st.next_best_before), "") : ""}
            ${tile("Last price", st.last_price != null ? pMoney(c.key, u, st.last_price) : "–", `per ${puC(c.key, u)}`)}
          </div>
        </section>
        <section class="card">
          <div class="card-head"><div class="htitle"><h2>Lots</h2>
            <span class="help" data-tip="One lot per delivery, or per bottling / pressing of a batch (made). Click a lot to change it, deliver from it to a buyer, count it, discard from it or block it. A blocked lot does not count as stock.">?</span></div>
            <div class="headbtns"><button id="ivRec" class="go need-write">+ Receipt</button></div></div>
          <div id="ivLotForm"></div>
          <div class="tablewrap"><table class="list">
            <thead><tr><th>Lot</th><th>${cellar ? "Shop" : "Supplier / batch"}</th><th>${cellar ? "Bought" : "Received"}</th>${c.perishable ? `<th>${BB}</th>` : ""}<th>Price / ${puC(c.key, u)}</th>
              <th>Received / made</th><th>Stock</th><th>Status</th>${c.fields.filter(f => f.level === "lot").map(f => `<th>${fieldLabel(f)}</th>`).join("")}</tr></thead>
            <tbody>${lots.map(l => `<tr data-lot="${l.id}"${l.status === "empty" ? ' class="ivempty"' : ""}>
              <td class="nm"><b>${esc(l.code || "–")}</b></td><td class="nm">${l.origin === "production" ? `🍶 <a href="#batches/${l.batch_id}">${esc(l.batch || "batch")}</a>` : pname(l.supplier_id)}</td><td>${dstr(dayOf(l.received))}</td>
              ${c.perishable ? `<td>${dstr(l.best_before)}</td>` : ""}<td>${pMoney(c.key, u, l.price)}</td><td>${qty(l.received_qty, u)}</td>
              <td><b>${qty(l.stock, u)}</b></td><td class="${STATUS[l.status][0]}">${STATUS[l.status][1]}</td>
              ${c.fields.filter(f => f.level === "lot").map(f => `<td>${esc(fieldText(f, l.data[f.key]) ?? "–")}</td>`).join("")}</tr>`).join("")
              || `<tr class="qrow"><td colspan="9" class="hint">No lots yet: + Receipt when a delivery comes in.</td></tr>`}</tbody>
          </table></div>
        </section>
        <section class="card">
          <div class="card-head"><div class="htitle"><h2>Movements</h2></div></div>
          <div class="tablewrap"><table class="ptable">
            <thead><tr><th>Time</th><th>Lot</th><th>Movement</th><th>Quantity</th><th>Batch / buyer / lab</th><th>Note</th><th></th></tr></thead>
            <tbody>${it.moves.map(m => `<tr><td>${fmtDate(m.ts)}</td><td>${esc(m.lot || "–")}</td><td>${MOVE[m.kind] || m.kind}</td>
              <td class="out">${m.qty > 0 ? "+" : ""}${qty(m.qty, u)}</td><td>${m.batch ? `<a href="#batches/${m.batch_id}">${esc(m.batch)}</a>`
                : m.partner ? `<a href="#inventory/partners/${m.partner_id}">${esc(m.partner)}</a>`
                : m.lab ? `<a href="#titration/${m.lab_id}">🧪 ${{ titration: "Titration", naoh_factor: "NaOH factor", ethanol_blank: "Ethanol blank" }[m.lab] || "Lab"}</a>` : ""}</td>
              <td class="nm">${esc(m.note)}</td><td>${UNDO.includes(m.kind) ? `<button class="x need-write" data-undo="${m.id}" title="Delete this movement">✕</button>` : ""}</td></tr>`).join("")
              || '<tr><td colspan="7" class="hint">No movements yet.</td></tr>'}</tbody>
          </table></div>
        </section>`;
      $("ivEdit").onclick = () => {
        const head = $("ivHead");
        head.innerHTML = `<div class="card-head"><div class="htitle">${back}</div></div><div id="ivForm"></div>`;
        itemForm($("ivForm"), JSON.parse(JSON.stringify(it)), r => { if (r) it = { ...it, ...r }; render(); });
      };
      $("ivDel").onclick = async () => {
        if (!confirm(`Delete ${it.name}? It is hidden with its lots; the change log keeps them.`)) return;
        try { await api("DELETE", `/api/inventory/items/${it.id}`); location.hash = "#inventory"; } catch (e) { fail(e); }
      };
      $("ivRec").onclick = () => { lotOpen = "new"; lotForm(); };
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
      vi.querySelectorAll("tr[data-lot]").forEach(tr => tr.onclick = () => { lotOpen = +tr.dataset.lot; lotForm(); });
      vi.querySelectorAll("[data-undo]").forEach(b => b.onclick = async () => {
        if (!confirm("Delete this movement?")) return;
        try { it = await api("DELETE", `/api/inventory/moves/${b.dataset.undo}`); render(); } catch (e) { fail(e); }
      });
      if (lotOpen != null) lotForm(true);
    }

    function lotForm(keep) {
      const box = $("ivLotForm"), isNew = lotOpen === "new";
      const l = isNew ? { supplier_id: it.supplier_id, received: Date.now() / 1000, price: it.price, data: {} }
        : it.lots.find(x => x.id === lotOpen);
      if (!l) { lotOpen = null; box.innerHTML = ""; return; }
      const lotFields = c.fields.filter(f => f.level === "lot"), made = l.origin === "production";
      box.innerHTML = `<div class="mform"><div class="mgroups">
          <div class="mgroup"><h3>${isNew ? "Receipt" : "Lot " + esc(l.code || "")}</h3>
            ${made ? `<div class="sub">Made by batch <a href="#batches/${l.batch_id}">${esc(l.batch || "")}</a>: the quantity follows its bottling or pressing.</div>` : ""}
            <label>Lot code<input class="txt" id="lCode" maxlength="60" value="${esc(v(l.code))}" placeholder="as on the pack"></label>
            ${made ? "" : `<label>Supplier${partnerSelect("lSup", l.supplier_id, "supplier")}</label>`}
            <label>${made ? "Made" : "Received"}<input type="date" id="lRec" value="${dayOf(l.received)}"${made ? " disabled" : ""}></label>
            ${c.perishable ? `<label>${BB}<input type="date" id="lBb" value="${v(l.best_before)}"></label>` : ""}
          </div>
          <div class="mgroup"><h3>Quantity &amp; price</h3>
            <label>Quantity ${made ? "made" : "received"} [${u}]<input type="number" step="any" min="0" id="lQty" value="${isNew ? "" : v(l.received_qty)}"${made ? " disabled" : ""}></label>
            <label>${made ? "Cost" : "Price"} [${esc(D.currency)} per ${puC(c.key, u)}]<input type="number" step="any" min="0" id="lPrice" value="${v(pShow(c.key, u, l.price))}"></label>
            <label>or total ${made ? "cost" : "price"} [${esc(D.currency)}]<input type="number" step="any" min="0" id="lTotal"></label>
            ${made ? '<div class="sub">Bottled sake: the batch\'s costs per bottle at the bottling.</div>' : ""}
          </div>
          ${lotFields.length ? `<div class="mgroup" id="lFields"><h3>${esc(c.label)}</h3>${fieldsHtml(c, "lot", l.data)}</div>` : ""}
          ${isNew ? "" : `<div class="mgroup"><h3>Out to a buyer</h3>
            <label>Buyer${partnerSelect("lBuyer", null, "buyer")}</label>
            <label>Quantity [${u}]<input type="number" step="any" min="0" id="lOutQty"></label>
            <label>Date<input type="date" id="lOutDay" value="${dayOf(Date.now() / 1000)}"></label>
            <label>Delivery note / invoice (optional)<input class="txt" id="lOutNote" maxlength="200"></label>
            <button id="lOutGo">Book delivery</button>
            <div class="sub">Sold or given away; the buyer's page lists what went to them (for a recall).</div>
          </div>
          <div class="mgroup"><h3>Stock: ${qty(l.stock, u)}</h3>
            <label>Counted [${u}]<span class="ivrow"><input type="number" step="any" min="0" id="lCount"><button id="lCountGo">Book</button></span></label>
            ${cellar ? `<label>Drunk [${u}]<span class="ivrow"><input type="number" step="1" min="1" id="lDrink" value="1"><button id="lDrinkGo">Book</button></span></label>` : ""}
            <label>Discard [${u}]<span class="ivrow"><input type="number" step="any" min="0" id="lDisc"><button id="lDiscGo">Book</button></span></label>
            <label>Reason (optional)<input class="txt" id="lWhy" maxlength="200"></label>
            <div class="sub">A count books the difference as a correction.</div>
          </div>`}
        </div>
        <label class="notes">Note<textarea id="lotNote" rows="2">${esc(v(l.note))}</textarea></label>
        <div class="btns"><button id="lotSave" class="go">Save</button><button id="lotCancel">Cancel</button>
          ${isNew ? "" : `<button class="proonly" data-go="#inventory/trace/${l.id}">🔎 Trace</button><button id="lBlock">${l.blocked ? "Unblock" : "Block"}</button>${made ? "" : '<button id="lotDel" class="stop">Delete</button>'}`}</div></div>`;
      box.querySelectorAll("[data-go]").forEach(bt => bt.onclick = () => { location.hash = bt.dataset.go; });
      if ($("lSup")) wirePartner("lSup");
      if ($("lBuyer")) wirePartner("lBuyer");
      box.querySelectorAll("input, select, textarea").forEach(el => el.addEventListener("input", () => setDirty(true)));
      $("lTotal").oninput = () => { const t = num($("lTotal").value), q = num($("lQty").value); if (t != null && q) $("lPrice").value = perG(c.key, u) ? +(t / q).toFixed(6) : +(t / q * PER(u)).toFixed(4); };
      $("lPrice").addEventListener("input", () => { $("lTotal").value = ""; });
      const close = () => { lotOpen = null; setDirty(false); render(); };
      $("lotCancel").onclick = close;
      $("lotSave").onclick = async () => {
        const rec = $("lRec").value;                   // the same day keeps the time (order of the movements)
        const body = { code: $("lCode").value, supplier_id: made ? null : pid("lSup"), received: rec === dayOf(l.received) ? l.received : tsOf(rec),
                       best_before: $("lBb") ? $("lBb").value : null, price: pKeep(c.key, u, num($("lPrice").value)),
                       data: $("lFields") ? readFields($("lFields")) : {}, note: $("lotNote").value };
        if (!made) body.qty = num($("lQty").value);
        try {
          it = isNew ? await api("POST", `/api/inventory/items/${it.id}/lots`, body) : await api("PUT", `/api/inventory/lots/${l.id}`, body);
          close();
        } catch (e) { fail(e); }
      };
      if (!isNew) {
        const book = async body => {
          try { it = await api("POST", `/api/inventory/lots/${l.id}/moves`, { ...body, note: $("lWhy").value }); setDirty(false); render(); }
          catch (e) { fail(e); }
        };
        $("lCountGo").onclick = () => book({ kind: "count", counted: num($("lCount").value) });
        $("lDiscGo").onclick = () => book({ kind: "discard", qty: num($("lDisc").value) });
        if ($("lDrinkGo")) $("lDrinkGo").onclick = () => book({ kind: "drink", qty: num($("lDrink").value) || 1 });
        $("lOutGo").onclick = async () => {
          const day = $("lOutDay").value;
          try {
            it = await api("POST", `/api/inventory/lots/${l.id}/moves`, { kind: "out", qty: num($("lOutQty").value), partner_id: pid("lBuyer"),
              ts: day === dayOf(Date.now() / 1000) ? Date.now() / 1000 : tsOf(day), note: $("lOutNote").value });
            setDirty(false); render();
          } catch (e) { fail(e); }
        };
        $("lBlock").onclick = async () => {
          if (!l.blocked && !confirm("Block this lot? It no longer counts as stock (e.g. a recall or a quality problem).")) return;
          try { it = await api("PUT", `/api/inventory/lots/${l.id}`, { blocked: !l.blocked }); close(); } catch (e) { fail(e); }
        };
        if ($("lotDel")) $("lotDel").onclick = async () => {
          if (!confirm("Delete this lot with its movements? The change log keeps it.")) return;
          try { it = await api("DELETE", `/api/inventory/lots/${l.id}`); close(); } catch (e) { fail(e); }
        };
      }
      lockWrite(box);
      if (!keep) box.scrollIntoView({ behavior: "smooth", block: "start" });
    }

    render();
  }

  // ───────── partners
  async function partnersView(sel) {
    await load();
    let open = sel ? D.partners.find(p => p.id === sel) || null : null;
    const render = () => {
      vi.innerHTML = `<section class="card">
          <div class="card-head"><div class="htitle">${back}<h2>Partners</h2>
            <span class="help" data-tip="Manufacturers, suppliers and buyers, chosen from this list in items and lots so the names stay the same (needed for tracing). A partner shows what went out to them (deliveries from a lot). They stay on this dashboard.">?</span></div>
            <div class="headbtns"><button id="pAdd" class="go need-write">+ Partner</button></div></div>
          <div id="pForm"></div>
          <div class="tablewrap"><table class="list">
            <thead><tr><th>Name</th><th>Roles</th><th>City</th><th>Contact</th><th>Note</th></tr></thead>
            <tbody>${D.partners.map(p => `<tr data-id="${p.id}"><td class="nm"><b>${esc(p.name)}</b></td>
              <td>${p.roles.map(r => ROLE[r]).join(", ") || "–"}</td><td>${esc([p.contact.zip, p.contact.city, p.contact.country].filter(Boolean).join(" "))}</td>
              <td class="nm">${esc([p.contact.person, p.contact.email, p.contact.phone].filter(Boolean).join(" · "))}</td>
              <td class="nm">${esc(p.note)}</td></tr>`).join("")
              || '<tr class="qrow"><td colspan="5" class="hint">No partners yet. They can also be added right from an item or a lot.</td></tr>'}</tbody>
          </table></div></section>`;
      $("pAdd").onclick = () => { open = {}; form(); };
      vi.querySelectorAll("tr[data-id]").forEach(tr => tr.onclick = () => { open = D.partners.find(p => p.id === +tr.dataset.id); form(); });
      if (open) form();
    };
    const form = async () => {
      const p = open, isNew = !p.id, ct = p.contact || {};
      let dl = [];
      if (!isNew) { try { dl = (await api("GET", `/api/partners/${p.id}`)).deliveries || []; } catch (e) { /* the form still works */ } }
      $("pForm").innerHTML = `<div class="mform"><div class="mgroups">
          <div class="mgroup"><h3>${isNew ? "New partner" : "Partner"}</h3>
            <label>Name<input class="txt" id="ptName" maxlength="80" value="${esc(v(p.name))}"></label>
            ${Object.entries(ROLE).map(([k, l]) => `<label class="chk"><input type="checkbox" data-role="${k}"${(p.roles || []).includes(k) ? " checked" : ""}> ${l}</label>`).join("")}
          </div>
          <div class="mgroup"><h3>Contact</h3>
            ${Object.entries(CONTACT).map(([k, l]) => `<label>${l}<input class="txt" data-ct="${k}" maxlength="120" value="${esc(v(ct[k]))}"></label>`).join("")}
          </div></div>
        <label class="notes">Note<textarea id="ptNote" rows="2">${esc(v(p.note))}</textarea></label>
        <div class="btns"><button id="ptSave" class="go">Save</button><button id="pCancel">Cancel</button>
          ${isNew ? "" : '<button id="ptDel" class="stop">Delete</button>'}</div>
        ${dl.length ? `<h3 class="subhead">Went out to ${esc(p.name)}</h3><div class="tablewrap"><table class="list">
          <thead><tr><th>Date</th><th>Item</th><th>Lot</th><th>Quantity</th><th>Batch</th><th>Note</th></tr></thead>
          <tbody>${dl.map(x => `<tr><td>${dstr(dayOf(x.ts))}</td><td class="nm"><a href="#inventory/${x.item_id}">${esc(x.item)}</a></td>
            <td>${esc(x.lot || "–")}</td><td>${qty(x.qty, x.unit)}</td>
            <td>${x.batch_id ? `<a href="#batches/${x.batch_id}">${esc(x.batch || "")}</a>` : "–"}</td><td class="nm">${esc(x.note)}</td></tr>`).join("")}</tbody>
        </table></div>` : ""}</div>`;
      const box = $("pForm");
      box.querySelectorAll("input, textarea").forEach(el => el.addEventListener("input", () => setDirty(true)));
      $("pCancel").onclick = () => { setDirty(false); open = null; render(); };
      $("ptSave").onclick = async () => {
        const body = { name: $("ptName").value, note: $("ptNote").value,
                       roles: [...box.querySelectorAll("[data-role]:checked")].map(x => x.dataset.role),
                       contact: Object.fromEntries([...box.querySelectorAll("[data-ct]")].map(x => [x.dataset.ct, x.value])) };
        try {
          if (isNew) await api("POST", "/api/partners", body); else await api("PUT", `/api/partners/${p.id}`, body);
          setDirty(false); open = null; await load(); render();
        } catch (e) { fail(e); }
      };
      if ($("ptDel")) $("ptDel").onclick = async () => {
        if (!confirm(`Delete ${p.name}?`)) return;
        try { await api("DELETE", `/api/partners/${p.id}`); setDirty(false); open = null; await load(); render(); } catch (e) { fail(e); }
      };
      if (!lockWrite($("pForm"))) $("ptName").focus();
    };
    render();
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
    vi.innerHTML = `<section class="card">
        <div class="card-head"><div class="htitle">${back}<h2>Trace</h2><span class="help" data-tip="${esc(TRACE_HELP)}">?</span></div></div>
        <label class="trq">Lot code, lot number, item or batch<input class="txt" id="trQ" placeholder="e.g. R1, KIN-7, Yamada, 261107" autocomplete="off"></label>
        <div id="trRes"><p class="hint">Search a lot (bought or made), an external lot number named in a batch, or a batch.</p></div>
      </section>`;
    let t = null;
    $("trQ").oninput = () => { clearTimeout(t); t = setTimeout(go, 250); };
    $("trQ").focus();
    async function go() {
      const q = $("trQ").value.trim();
      if (q.length < 2) { $("trRes").innerHTML = '<p class="hint">At least 2 characters.</p>'; return; }
      let r;
      try { r = await api("GET", "/api/trace/search?q=" + encodeURIComponent(q)); } catch (e) { fail(e); return; }
      $("trRes").innerHTML = `
        ${r.lots.length ? `<h3 class="subhead">Lots</h3><div class="tablewrap"><table class="list">
          <thead><tr><th>Lot</th><th>Origin</th><th>Received / made</th><th></th></tr></thead>
          <tbody>${r.lots.map(l => `<tr data-go="#inventory/trace/${l.id}"><td class="nm"><b>${lotTxt(l.item, l.code)}</b></td>
            <td>${l.origin === "production" ? "made by " + esc(l.batch || "a batch") : "bought"}</td><td>${dstr(dayOf(l.received))}</td>
            <td>${l.blocked ? '<span class="bad">blocked</span>' : ""}</td></tr>`).join("")}</tbody></table></div>` : ""}
        ${r.refs.length ? `<h3 class="subhead">External lot numbers</h3><div class="tablewrap"><table class="list">
          <thead><tr><th>Lot number</th><th>Named in</th></tr></thead>
          <tbody>${r.refs.map(x => `<tr><td class="nm"><b>${esc(x.ref)}</b></td><td class="nm">${x.batches.map(b =>
            `<a href="#batches/${b.id}/trace">${esc(b.name)}</a> (${esc(b.what)})`).join(", ")}</td></tr>`).join("")}</tbody></table></div>` : ""}
        ${r.batches.length ? `<h3 class="subhead">Batches</h3><div class="tablewrap"><table class="list"><tbody>${r.batches.map(b =>
          `<tr data-go="#batches/${b.id}/trace"><td class="nm"><b>${esc(b.name)}</b></td><td>${esc(b.status)}</td></tr>`).join("")}</tbody></table></div>` : ""}
        ${r.lots.length || r.refs.length || r.batches.length ? "" : '<p class="hint">Nothing found.</p>'}`;
      $("trRes").querySelectorAll("tr[data-go]").forEach(tr => tr.onclick = () => { location.hash = tr.dataset.go; });
    }
  }

  async function lotTrace(lid) {
    const t0 = performance.now();
    let t;
    try { [t] = await Promise.all([api("GET", `/api/inventory/lots/${lid}/trace`), D ? null : load()]); }
    catch (e) { vi.innerHTML = `<section class="card"><p>${esc(e.message)}</p>${back}</section>`; return; }
    const ms = performance.now() - t0, L = t.lot, B = t.balance, u = L.unit;
    const tile = (lbl, val, sub) => `<div class="stat"><div class="lbl">${lbl}</div><div class="val">${val}</div><div class="sub">${sub || ""}</div></div>`;
    const n = t.buyers.reduce((s, b) => s + b.deliveries.length, 0);
    vi.innerHTML = `
      <section class="card">
        <div class="card-head"><div class="htitle"><a class="back" href="#inventory/trace">← Trace</a><span class="help" data-tip="${esc(TRACE_HELP)}">?</span></div>
          <div class="headbtns"><a class="btnlink" href="/api/inventory/lots/${lid}/trace.xlsx">⬇ Recall report</a>
            <button id="trRecall" class="stop need-write">Recall: block all</button></div></div>
        <div class="bhead"><div class="ivname">${lotTxt(L.item, L.code)}</div>${L.blocked ? '<span class="pill bad">blocked</span>' : ""}</div>
        <dl class="ivinfo">
          <dt>Origin</dt><dd>${L.origin === "production" ? `made by batch <a href="#batches/${L.batch_id}/trace">${esc(L.batch || "")}</a>` : "bought"}</dd>
          ${L.origin === "production" ? "" : `<dt>Supplier</dt><dd>${esc(L.supplier || "–")}</dd><dt>Manufacturer</dt><dd>${esc(L.manufacturer || "–")}</dd>`}
          <dt>Received / made</dt><dd>${dstr(dayOf(L.received))}</dd><dt>Best-before</dt><dd>${dstr(L.best_before)}</dd>
          <dt>Item</dt><dd><a href="#inventory/${L.item_id}">${esc(L.item)}</a></dd>
        </dl>
        <div class="stats">
          ${tile("Received / made", qty(B.in, u))}${tile("Used by batches", qty(B.used, u), `${t.batches.length} batch${t.batches.length === 1 ? "" : "es"}`)}
          ${tile("Out to buyers", qty(B.out, u))}${tile("Discarded", qty(B.discarded, u))}
          ${tile("Corrected", qty(B.corrected, u), "counts")}${tile("Stock", qty(B.stock, u))}
        </div>
        <p class="hint">Found in ${fx(ms / 1000, 2)} s: ${t.batches.length} batch${t.batches.length === 1 ? "" : "es"}, ${t.products.length} product lot${t.products.length === 1 ? "" : "s"},
          ${t.buyers.length} buyer${t.buyers.length === 1 ? "" : "s"} (${n} deliver${n === 1 ? "y" : "ies"}) · ${fmtDate(t.generated)}.</p>
      </section>
      ${t.back ? `<section class="card"><div class="card-head"><div class="htitle"><h2>One step back: the inputs of ${esc(L.batch || "its batch")}</h2></div></div>
        <div class="tablewrap"><table class="list"><thead><tr><th>Time</th><th>Input</th><th>What</th><th>Amount</th><th>Lot</th><th>Supplier</th></tr></thead>
        <tbody>${t.back.map(x => `<tr><td>${fmtDate(x.ts)}</td><td>${KIND[x.kind] || x.kind}</td><td class="nm">${esc(x.what)}</td>
          <td>${inputQty(x)}</td><td class="nm">${inputLot(x)}</td><td class="nm">${esc((x.lot && x.lot.supplier) || "")}</td></tr>`).join("")
          || '<tr><td colspan="6" class="hint">No inputs logged.</td></tr>'}</tbody></table></div></section>` : ""}
      ${t.batches.length ? `<section class="card"><div class="card-head"><div class="htitle"><h2>Batches that used it</h2></div></div>
        <div class="tablewrap"><table class="list"><thead><tr><th>Batch</th><th>Status</th><th>Started</th><th>Used</th></tr></thead>
        <tbody>${t.batches.map(b => `<tr><td class="nm"><a href="#batches/${b.id}/trace">${esc(b.name)}</a></td><td>${esc(b.status)}</td>
          <td>${b.started ? fmtDate(b.started) : "–"}</td><td>${qty(b.qty, u)}</td></tr>`).join("")}</tbody></table></div></section>` : ""}
      <section class="card"><div class="card-head"><div class="htitle"><h2>Products</h2></div></div>
        ${t.products.length ? `<div class="tablewrap"><table class="list"><thead><tr><th>Batch</th><th>Product lot</th><th>Made</th><th>Out</th><th>Stock</th><th></th></tr></thead>
        <tbody>${t.products.map(p => `<tr><td class="nm">${p.batch_id ? `<a href="#batches/${p.batch_id}/trace">${esc(p.batch || "")}</a>` : "–"}</td>
          <td class="nm"><a href="#inventory/trace/${p.lot_id}">${lotTxt(p.item, p.code)}</a></td><td>${qty(p.balance.in, p.unit)}</td>
          <td>${qty(p.balance.out, p.unit)}</td><td>${qty(p.balance.stock, p.unit)}</td><td>${p.blocked ? '<span class="bad">blocked</span>' : ""}</td></tr>`).join("")}</tbody></table></div>`
          : '<p class="hint">No product lots (bottlings or pressings booked into the inventory) from it yet.</p>'}
      </section>
      <section class="card"><div class="card-head"><div class="htitle"><h2>One step forward: buyers</h2></div></div>
        ${t.buyers.length ? `<div class="tablewrap"><table class="list"><thead><tr><th>Buyer</th><th>Contact</th><th>Date</th><th>Product lot</th><th>Quantity</th><th>Note</th></tr></thead>
        <tbody>${t.buyers.flatMap(by => by.deliveries.map((d, i) => `<tr><td class="nm">${i ? "" : by.id ? `<a href="#inventory/partners/${by.id}"><b>${esc(by.name)}</b></a>` : esc(by.name)}</td>
          <td class="nm">${i ? "" : esc(by.contact)}</td><td>${dstr(dayOf(d.ts))}</td><td class="nm">${lotTxt(d.item, d.code)}</td>
          <td>${qty(d.qty, d.unit)}</td><td class="nm">${esc(d.note)}</td></tr>`)).join("")}</tbody></table></div>`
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
  async function fieldsView() {
    let S;
    try { [S] = await Promise.all([api("GET", "/api/inventory/settings"), load()]); }
    catch (e) { fail(e); return; }
    const fieldRows = (list, where) => list.map((f, i) => `<tr>
        <td><input class="txt" data-f="${where}.${i}.label" value="${esc(f.label)}" maxlength="40"></td>
        <td><select data-f="${where}.${i}.type">${TYPES.map(([k, l]) => `<option value="${k}"${k === f.type ? " selected" : ""}>${l}</option>`).join("")}</select></td>
        <td><input class="txt short" data-f="${where}.${i}.unit" value="${esc(v(f.unit))}" maxlength="12"></td>
        <td><select data-f="${where}.${i}.level"><option value="item">Item</option><option value="lot"${f.level === "lot" ? " selected" : ""}>Lot</option></select></td>
        <td><input class="txt" data-f="${where}.${i}.options" value="${esc((f.options || []).map(o => o[0]).join(", "))}"
          placeholder="${f.type === "select" ? "a, b, c" : ""}"${f.type === "select" ? "" : " disabled"}></td>
        <td><button class="x" data-fdel="${where}.${i}" title="Remove">✕</button></td></tr>`).join("");
    const table = (list, where) => `<table class="ptable ivfields"><thead><tr><th>Label</th><th>Type</th><th>Unit</th><th>Per</th>
        <th>Choices</th><th></th></tr></thead><tbody>${fieldRows(list, where)
        || '<tr><td colspan="6" class="hint">No extra fields.</td></tr>'}</tbody></table>
        <div class="btns"><button data-fadd="${where}">+ Field</button></div>`;
    const listOf = where => {
      const [a, b] = where.split(":");
      if (a === "extra") return (S.extra[b] = S.extra[b] || []);
      return S.own[+b].fields;
    };
    const render = () => {
      vi.innerHTML = `<section class="card">
          <div class="card-head"><div class="htitle">${back}<h2>Fields &amp; categories</h2>
            <span class="help" data-tip="The built-in fields are used by the dashboard (polish ratio, cfu/g, cells per mL, pitch rate, pure substance, size, water source). Add your own fields to any category, per item or per lot, and own categories for other goods. Removing a field hides it; values already entered stay in the records.">?</span></div>
            <span class="dirtyhint" hidden>unsaved changes</span></div>
          <div class="mgroups"><div class="mgroup"><h3>Warnings</h3>
            <label>Best-before soon: days before<input type="number" min="0" max="365" step="1" id="sWarn" value="${S.warn_days}"></label></div>
            <div class="mgroup"><h3>Shopping list</h3>
            <label class="chk"><input type="checkbox" id="sPlanNeed"${S.plan_need ? " checked" : ""}> Count what planned batches need</label>
            <div class="sub">On top of the minimum stock: the amounts of all planned batches (nothing is reserved).</div></div></div>
          ${D.categories.filter(c => c.builtin).map(c => `<h3 class="subhead">${esc(c.label)} <span class="dim">· stock in ${c.unit}</span></h3>
            <p class="hint">Built in: ${c.fields.filter(f => !f.extra).map(f => `${esc(f.label)}${f.level === "lot" ? " (lot)" : ""}`).join(", ")}${c.perishable ? ", best-before (lot)" : ""}</p>
            ${table(S.extra[c.key] || [], "extra:" + c.key)}`).join("")}
          <h3 class="subhead">Own categories</h3>
          ${S.own.map((c, i) => `<div class="ivown"><div class="ivrow">
              <input class="txt" data-c="${i}.label" value="${esc(c.label)}" maxlength="40">
              <label>Stock in <select data-c="${i}.unit">${D.units.map(u => `<option${u === c.unit ? " selected" : ""}>${u}</option>`).join("")}</select></label>
              <label class="chk"><input type="checkbox" data-c="${i}.perishable"${c.perishable ? " checked" : ""}> best-before</label>
              <button class="x" data-cdel="${i}" title="Remove the category">✕</button></div>
            ${table(c.fields, "own:" + i)}</div>`).join("") || '<p class="hint">None yet.</p>'}
          <div class="btns"><button id="sAddCat">+ Category</button><button id="catSave" class="go">Save</button></div>
        </section>`;
      const field = path => { const [w, i, k] = path.split("."); return [listOf(w)[+i], k]; };
      vi.querySelectorAll("[data-f]").forEach(el => el.oninput = el.onchange = () => {
        const [f, k] = field(el.dataset.f);
        f[k] = k === "options" ? el.value.split(",").map(s => s.trim()).filter(Boolean).map(s => [s, s]) : el.value;
        setDirty(true);
        if (k === "type") render();
      });
      vi.querySelectorAll("[data-fdel]").forEach(b => b.onclick = () => { const [w, i] = b.dataset.fdel.split("."); listOf(w).splice(+i, 1); setDirty(true); render(); });
      vi.querySelectorAll("[data-fadd]").forEach(b => b.onclick = () => { listOf(b.dataset.fadd).push({ label: "New field", type: "text", level: "item" }); setDirty(true); render(); });
      vi.querySelectorAll("[data-c]").forEach(el => el.oninput = el.onchange = () => {
        const [i, k] = el.dataset.c.split(".");
        S.own[+i][k] = k === "perishable" ? el.checked : el.value; setDirty(true);
      });
      vi.querySelectorAll("[data-cdel]").forEach(b => b.onclick = () => { S.own.splice(+b.dataset.cdel, 1); setDirty(true); render(); });
      $("sAddCat").onclick = () => { S.own.push({ label: "New category", unit: "pcs", perishable: true, fields: [] }); setDirty(true); render(); };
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
    try { await load(); } catch (e) { fail(e); return; }
    const back = '<a class="back" href="#inventory">← Inventory</a>';
    const lotPrice = it => it.lots.some(l => l.price != null);
    const none = D.items.filter(it => it.category !== "product" && it.price == null && !lotPrice(it));
    const cat = k => (D.categories.find(c => c.key === k) || { label: k }).label;
    const render = () => {
      const curs = [...new Set(["€", "$", "£", "CHF", "¥", D.currency])];
      vi.innerHTML = `<section class="card">
          <div class="card-head"><div class="htitle">${back}<h2>Currency</h2><span class="help" data-tip="${esc(CUR_HELP)}">?</span></div></div>
          <label class="cursel">All prices in<select id="cuSel">${curs.map(x => `<option${x === D.currency ? " selected" : ""}>${esc(x)}</option>`).join("")}</select></label>
          <div id="cuBox"></div>
        </section>
        <section class="card">
          <div class="card-head"><div class="htitle"><h2>Items without a price</h2><span class="help" data-tip="${esc(COST_HELP)}">?</span></div></div>
          ${none.length ? `<p class="hint">The costs of a batch have no price for these: give them a default price, or a price when a lot is received.</p>
            <div class="tablewrap"><table class="list"><thead><tr><th>Item</th><th>Category</th><th>Kept in</th></tr></thead>
            <tbody>${none.map(it => `<tr data-href="#inventory/${it.id}"><td class="nm">${esc(it.name)}</td><td>${esc(cat(it.category))}</td><td>${esc(it.unit)}</td></tr>`).join("")}</tbody></table></div>`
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
          <div class="sub">For the inventory (default and lot prices) and the waters of the plans.</div>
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
      : /^\d+$/.test(s[0] || "") ? itemView(+s[0]) : listView()).catch(fail);
  });
})();
