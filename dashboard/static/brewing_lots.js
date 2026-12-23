"use strict";
// Inventory lots in the forms of a batch: choosing them, the rows of an amount taken from several lots.
(() => {
  const kit = window.brewingKit;
  const { esc, api } = kit;

  // ───────────────────────────────────────── inventory lots in the batch forms (inventory_api.py)
  // A rice lot, an extra of an addition or water can name an inventory lot (booked
  // when the event is saved) or an external lot number (nothing booked).
  const INV_KEYS = ["lots", "kin_lots", "kin_g"];     // kept when a lot is saved by a quick weighing
  const invOf = x => Object.fromEntries(INV_KEYS.filter(k => x[k] != null && x[k] !== "" && !(Array.isArray(x[k]) && !x[k].length)).map(k => [k, x[k]]));
  kit.INV = null;                                      // GET /api/inventory while a form is open; null = load again
  const loadInv = async () => {
    try { kit.INV = await api("GET", "/api/inventory"); } catch (e) { kit.INV = { items: [], categories: [] }; }
    return kit.INV;
  };
  const invQty = (x, u) => `${+Number(x).toFixed(u === "kg" || u === "L" ? 3 : u === "g" ? (Math.abs(x) < 10 ? 2 : 1) : 0)} ${u}`;
  const dmy = s => s ? s.split("-").reverse().join(".") : "";
  // open lots (stock left, not blocked) of the items `want(item)` keeps, first-expired first;
  // items named `first` (or ranked higher by want) on top; `sel` stays even if used up
  function invChoices(want, sel, first) {
    const items = (kit.INV ? kit.INV.items : []).map(it => ({ it, rank: want(it) })).filter(x => x.rank)
      .sort((a, b) => ((b.it.name.toLowerCase() === (first || "").toLowerCase()) - (a.it.name.toLowerCase() === (first || "").toLowerCase()))
        || (b.rank - a.rank) || a.it.name.localeCompare(b.it.name));
    return items.map(({ it }) => ({ it, lots: it.lots.filter(l => (l.stock > 1e-9 && !l.blocked) || l.id === sel)
      .sort((a, b) => (a.best_before || "9999").localeCompare(b.best_before || "9999") || a.received - b.received) }))
      .filter(g => g.lots.length);
  }
  function lotSelect(id, groups, sel, attr = "") {
    return `<select${id ? ` id="${id}"` : ""} ${attr}><option value="">— not from the inventory —</option>${groups.map(g =>
      `<optgroup label="${esc(g.it.name)}">${g.lots.map(l => `<option value="${l.id}"${l.id === sel ? " selected" : ""}>${esc(l.code || "no lot code")} · ${invQty(l.stock, g.it.unit)} left${l.best_before ? " · bb " + dmy(l.best_before) : ""}${l.blocked ? " · blocked" : ""}</option>`).join("")}</optgroup>`).join("")}</select>`;
  }
  const fefoItem = it => { const g = invChoices(x => x.id === it.id ? 1 : 0, null)[0]; return g ? g.lots[0].id : null; };
  const itemOfUid = uid => uid && kit.INV ? kit.INV.items.find(x => x.uid === uid) || null : null;
  // the koji-kin dose (g per kg koji rice) of the item a lot belongs to, else 0
  const kinDose = lid => { const it = lid && kit.INV ? kit.INV.items.find(x => x.lots.some(l => l.id === +lid)) : null;
                           return +((it && it.data) || {}).dose_g_kg || 0; };
  const ADD_CATS = it => !["rice", "water", "pack", "cons", "product"].includes(it.category) ? 1 : 0;   // extras: chemicals, cultures, own
  const WATER = it => it.category === "water" ? 1 : 0;
  // a row of water or packaging: an external lot number only for what is not from an inventory lot
  const REF_TIP = "The lot number of what is not kept in the inventory (books nothing); several lots: one row each";
  const lockRef = row => {
    const sel = row.querySelector("select"), ref = row.querySelector("input.txt");
    if (!sel || !ref) return;
    ref.disabled = !!sel.value;
    if (sel.value) ref.value = "";
  };
  // products a batch makes (inventory category "product"): bottled sake by bottle size, sake kasu
  const sizeName = ml => ml >= 1000 ? `${+(ml / 1000).toFixed(3)} L` : `${+ml} ml`;
  const products = kind => (kit.INV ? kit.INV.items : []).filter(it => it.category === "product" && (!kind || (it.data || {}).kind === kind || !(it.data || {}).kind));
  // the select of the item a bottle size (or the kasu) goes into; "new": the item of newName is made on saving
  function productSelect(attr, kind, sel, newName, size) {
    const its = products(kind).sort((a, b) => ((size && +(b.data || {}).size_ml === +size) - (size && +(a.data || {}).size_ml === +size))
      || a.name.localeCompare(b.name));
    const known = its.some(it => it.name.toLowerCase() === (newName || "").toLowerCase());
    return `<select ${attr}><option value="">— not into the inventory —</option>${its.map(it =>
      `<option value="${it.id}"${it.id === sel ? " selected" : ""}>${esc(it.name)}</option>`).join("")}${newName && !known
      ? `<option value="new"${sel === "new" ? " selected" : ""}>+ new item: ${esc(newName)}</option>` : ""}</select>`;
  }
  const productFor = size => { const it = products("sake").find(x => +(x.data || {}).size_ml === +size); return it ? it.id : ""; };
  // packaging taken at a bottling: rows [{inv_lot | lot_ref, qty}]
  const PACK = it => it.category === "pack" ? 1 : 0;
  function packRows(rows) {
    const row = r => `<div class="wfrow">${lotSelect(null, invChoices(PACK, r.inv_lot), r.inv_lot, "data-plot")}
      <input type="number" step="1" min="0" data-pqty value="${r.qty ?? ""}" placeholder="qty">
      <input class="txt" data-pref maxlength="60" value="${esc(r.lot_ref || "")}" placeholder="or lot no." title="${esc(REF_TIP)}">
      <button class="x" type="button" data-pdel title="Remove">✕</button></div>`;
    return `<div class="wfrows" data-prows>${rows.map(row).join("")}</div>
      <button class="x" type="button" data-padd>+ packaging</button>
      <template data-ptpl>${row({})}</template>`;
  }
  const readPack = box => [...box.querySelectorAll(".wfrow")].map(r => ({
    inv_lot: r.querySelector("[data-plot]").value || null, lot_ref: r.querySelector("[data-pref]").value.trim(),
    qty: r.querySelector("[data-pqty]").value })).filter(r => (r.inv_lot || r.lot_ref) && +r.qty > 0);
  // proposed packaging for bottles [{size_ml, count}]: bottles / jars of that size, one closure and one label per bottle
  function proposePack(bottles) {
    const rows = [], total = bottles.reduce((s, x) => s + (+x.count || 0), 0);
    const first = want => { const g = invChoices(want, null)[0]; return g ? g.lots[0].id : null; };
    const kind = (it, ks) => ks.includes((it.data || {}).kind);
    bottles.filter(x => x.size_ml && x.count).forEach(x => {
      const lot = first(it => PACK(it) && kind(it, ["bottle", "jar"]) && +(it.data || {}).size_ml === +x.size_ml ? 1 : 0);
      if (lot) rows.push({ inv_lot: lot, qty: +x.count });
    });
    if (total) ["closure", "label"].forEach(k => {
      const lot = first(it => PACK(it) && kind(it, [k]) ? 1 : 0);
      if (lot) rows.push({ inv_lot: lot, qty: total });
    });
    return rows;
  }

  // ── lot rows: where an amount comes from [{inv_lot | lot_ref, qty}] (sake/inventory.py lot_rows)
  // The first row takes the first-expired lot of the preferred items (the plan's link, the name), the next
  // rows what a lot does not hold, from the same item first. Typed amounts stop the automatic split.
  const UF = { g: ["g", 1], kg: ["g", 1000], ml: ["ml", 1], L: ["ml", 1000] };
  function convQty(q, from, to, dens) {               // an amount in unit `from` in unit `to`; null: not convertible
    if (from === to) return q;
    const a = UF[from], c = UF[to];
    if (!a || !c) return null;
    let base = q * a[1];
    if (a[0] !== c[0]) { if (!(dens > 0)) return null; base = a[0] === "g" ? base / dens : base * dens; }
    return base / c[1];
  }
  const lotInfo = lid => {                             // {it, lot} of an inventory lot
    for (const it of kit.INV ? kit.INV.items : []) { const l = it.lots.find(x => x.id === +lid); if (l) return { it, lot: l }; }
    return null;
  };
  const r3 = x => Math.round(x * 1000) / 1000;
  // opt: {want(item) -> rank, prefer: [item ids], first: name, unit(), total(), rows, onChange,
  //       items(item): items chosen as a whole, without a lot and stock (tap water),
  //       sources(): [{share, item, tap}] a blend (each its share of the total, from its item's lots),
  //       fresh: automatic from the start without rows (default true), max rows, add / none / itemsLabel: texts,
  //       show: {unit, f} the amounts shown and typed in another unit (kg for g: f 1000; U.show)}
  // Automatic: the amounts follow the total and are greyed out; ✎ by hand frees them, ↺ automatically goes back.
  function lotRows(box, opt) {
    const own = {};                                    // what the saved entry booked: back in the lot while editing
    (opt.rows || []).forEach(r => { if (r.inv_lot) own[r.inv_lot] = (own[r.inv_lot] || 0) + (+r.qty || 0); });
    const mk = r => ({ inv_lot: r.inv_lot || null, inv_item: (!r.inv_lot && r.inv_item) || null, lot_ref: r.lot_ref || "",
                       ext: !!r.lot_ref && !r.inv_lot && !r.inv_item, qty: r.qty ?? null });
    let rows = (opt.rows || []).map(mk);
    const MAX = opt.max || 8, T0 = opt.total();
    const eps = () => Math.max(1e-6, (opt.total() || 0) * 1e-6);
    const avail = lid => {                             // what a lot holds, in the entry's unit (null: unknown)
      const x = lotInfo(lid);
      if (!x) return null;
      const q = convQty(x.lot.stock, x.it.unit, opt.unit(), +(x.it.data || {}).density || 0);
      return q == null ? null : q + (own[lid] || 0);
    };
    const groups = sel => invChoices(it => (opt.prefer || []).includes(it.id) ? 3 : opt.want(it), sel, opt.first);
    const srcs = () => { const S = opt.sources ? opt.sources() : null; return S && S.length ? S : null; };
    const itemOf = r => r.inv_item || (r.inv_lot && lotInfo(r.inv_lot) ? lotInfo(r.inv_lot).it.id : null);
    // the next lot for a row: the item of the row before, else a preferred item (linked, same name)
    function nextLot(taken, after) {
      const prev = after && lotInfo(after), pref = new Set(opt.prefer || []);
      (kit.INV ? kit.INV.items : []).forEach(it => { if (opt.first && it.name.toLowerCase() === opt.first.toLowerCase()) pref.add(it.id); });
      const cand = groups(null).flatMap(g => g.lots.map(l => ({ it: g.it, l })))
        .filter(x => !taken.includes(x.l.id) && x.l.stock > 1e-9 && (prev ? x.it.id === prev.it.id || pref.has(x.it.id) : pref.has(x.it.id)));
      cand.sort((a, b) => (prev ? (b.it.id === prev.it.id) - (a.it.id === prev.it.id) : 0));
      return cand.length ? cand[0].l.id : null;
    }
    const nextOf = (iid, taken) => {                   // the first-expired lot of an item, not taken yet
      const g = invChoices(it => it.id === iid ? 1 : 0, null)[0];
      const l = g ? g.lots.find(l => !taken.includes(l.id) && l.stock > 1e-9 && !l.blocked) : null;
      return l ? l.id : null;
    };
    const lotRow = lid => ({ inv_lot: lid, inv_item: null, lot_ref: "", ext: false });
    // automatic, without a blend: the chosen lots in order, then the next ones
    function splitRows() {
      const T = +opt.total() || 0, out = [], skipped = [];
      let rest = T, i = 0;
      while (rest > eps() && out.length < MAX) {
        let r = rows[i++];
        if (!r) {
          const lid = nextLot(out.map(x => x.inv_lot).filter(Boolean).concat(skipped), out.length ? out[out.length - 1].inv_lot : null);
          if (!lid) break;
          r = lotRow(lid);
        }
        const av = r.inv_lot ? avail(r.inv_lot) : null;
        if (r.inv_lot && av != null && av <= eps()) { skipped.push(r.inv_lot); continue; }   // used up: the next one
        const q = av == null ? rest : Math.min(av, rest);
        out.push({ ...r, qty: r3(q) });
        rest -= q;
      }
      return out;
    }
    // automatic, a blend: each source its share, a tap water item as a whole, the others from their lots
    function splitSources(S) {
      const T = +opt.total() || 0, out = [];
      S.forEach(s => {
        let rest = s.share * T;
        if (rest <= eps() || !s.item) return;
        if (s.tap) { out.push({ inv_lot: null, inv_item: s.item, lot_ref: "", ext: false, qty: r3(rest) }); return; }
        const mine = rows.filter(r => r.inv_lot && itemOf(r) === s.item), taken = [];
        let i = 0;
        while (rest > eps() && out.length < MAX) {
          let r = mine[i++];
          if (!r) { const lid = nextOf(s.item, taken); if (!lid) break; r = lotRow(lid); }
          taken.push(r.inv_lot);
          const av = avail(r.inv_lot);
          if (av != null && av <= eps()) continue;
          const q = av == null ? rest : Math.min(av, rest);
          out.push({ ...r, qty: r3(q) });
          rest -= q;
        }
      });
      return out;
    }
    const autoRows = () => { const S = srcs(); return S ? splitSources(S) : splitRows(); };
    const same = (x, y) => x.length === y.length && x.every((r, i) => r.inv_lot === y[i].inv_lot && r.inv_item === y[i].inv_item
      && r.ext === y[i].ext && Math.abs((+r.qty || 0) - (+y[i].qty || 0)) <= eps());
    let auto = !rows.length ? opt.fresh !== false
      : srcs() ? same(rows, autoRows())
      : rows.length === 1 && (rows[0].qty == null || Math.abs((+rows[0].qty || 0) - (T0 || 0)) < 1e-6);
    const asItems = r => {                             // the items chosen as a whole (and the row's own, if no longer one)
      const its = opt.items && kit.INV ? kit.INV.items.filter(opt.items) : [];
      if (r.inv_item && !its.some(it => it.id === r.inv_item)) {
        const it = kit.INV && kit.INV.items.find(x => x.id === r.inv_item);
        if (it) its.push(it);
      }
      return its;
    };
    const opts = r => {
      const g = groups(r.inv_lot), its = asItems(r);
      return `<option value="">${esc(opt.none || "— no lot —")}</option>${g.map(x => `<optgroup label="${esc(x.it.name)}">${x.lots.map(l =>
        `<option value="${l.id}"${l.id === r.inv_lot ? " selected" : ""}>${esc(l.code || "no lot code")} · ${invQty(l.stock + (own[l.id] ? convQty(own[l.id], opt.unit(), x.it.unit, +(x.it.data || {}).density || 0) || 0 : 0), x.it.unit)} left${l.best_before ? " · bb " + dmy(l.best_before) : ""}${l.blocked ? " · blocked" : ""}</option>`).join("")}</optgroup>`).join("")}
        ${its.length ? `<optgroup label="${esc(opt.itemsLabel || "Without a lot")}">${its.map(it =>
          `<option value="i${it.id}"${it.id === r.inv_item ? " selected" : ""}>${esc(it.name)}</option>`).join("")}</optgroup>` : ""}
        <option value="ext"${r.ext ? " selected" : ""}>✎ external lot number</option>`;
    };
    const SH = opt.show || null, shU = () => SH ? SH.unit : opt.unit() || "", shQ = q => SH ? r3(q / SH.f) : r3(q);
    const fmt = q => `${+shQ(q)} ${esc(shU())}`;
    const avText = r => {                              // what the row's lot holds, a warning when it holds less
      const av = r.inv_lot ? avail(r.inv_lot) : null;
      if (av == null) return "";
      const warn = (+r.qty || 0) > av + eps();
      return `<span class="${warn ? "warnc" : "dim"}">${warn ? "⚠ only " : "of "}${fmt(av)}${warn ? " left" : ""}</span>`;
    };
    const sumText = () => {
      const T = +opt.total() || 0, sum = rows.reduce((s, r) => s + (+r.qty || 0), 0);
      if (!rows.length) return "";                     // not from the inventory
      return T > 0 && sum < T - eps() ? `<span class="warnc">${fmt(T - sum)} without a lot</span>${auto && rows.length ? " (no further lot in stock)" : ""}`
        : T > 0 && sum > T + eps() ? `<span class="warnc">${fmt(sum - T)} more than the amount</span>` : rows.length > 1 ? `✓ ${rows.length} ${opt.items ? "sources" : "lots"}` : "";
    };
    function render() {
      if (auto) rows = autoRows();
      box.innerHTML = `<div class="lrows">${rows.map((r, i) => `<div class="lrow" data-i="${i}"><select data-lrsel>${opts(r)}</select>
            ${r.ext ? `<input class="txt" data-lrref maxlength="60" value="${esc(r.lot_ref)}" placeholder="lot no.">` : ""}
            <input type="number" step="any" min="0" data-lrq value="${r.qty == null ? "" : +shQ(r.qty)}"${auto ? ' disabled title="Follows the amount; ✎ by hand to change it"' : ""}><span class="dim">${esc(shU())}</span>
            <span data-lrav>${avText(r)}</span>
            <button class="x" type="button" data-lrdel title="Remove">✕</button></div>`).join("")}</div>
        <div class="lrfoot"><button class="x" type="button" data-lradd>${esc(opt.add || "+ lot")}</button>
          <button class="x" type="button" data-lrhand title="Enter the amounts yourself"${auto && rows.length ? "" : " hidden"}>✎ by hand</button>
          <button class="x" type="button" data-lrauto title="${srcs() ? "Each water of the plan's blend its share, from the first-expired lots" : "The first-expired lots, one after the other"}"${auto ? " hidden" : ""}>↺ automatically</button>
          <span class="sub" data-lrsum>${sumText()}</span></div>`;
      box.querySelectorAll(".lrow").forEach(el => {
        const r = rows[+el.dataset.i];
        el.querySelector("[data-lrsel]").onchange = e => {
          const v = e.target.value;
          r.ext = v === "ext"; r.inv_item = /^i\d+$/.test(v) ? +v.slice(1) : null; r.inv_lot = v && !r.ext && !r.inv_item ? +v : null;
          if (!r.ext) r.lot_ref = "";
          const S = srcs();                            // another water than the blend's: by hand
          if (auto && S && (r.ext || !S.some(s => s.item && s.item === itemOf(r)))) auto = false;
          changed();
        };
        const ref = el.querySelector("[data-lrref]");
        if (ref) ref.oninput = () => { r.lot_ref = ref.value; if (opt.onChange) opt.onChange(); };
        el.querySelector("[data-lrq]").oninput = e => {
          r.qty = e.target.value === "" ? null : SH ? Math.round(+e.target.value * SH.f * 1000) / 1000 : +e.target.value;
          auto = false;
          foot();
          if (opt.onChange) opt.onChange();
        };
        el.querySelector("[data-lrdel]").onclick = () => { rows.splice(+el.dataset.i, 1); auto = false; changed(); };
      });
      box.querySelector("[data-lradd]").onclick = () => {
        if (!rows.length) {                            // the first row: the split follows the lot chosen (or the blend)
          if (!srcs()) rows.push({ ...lotRow(nextLot([], null)), qty: null });
          auto = true; changed(); return;
        }
        const taken = rows.map(r => r.inv_lot).filter(Boolean);
        const lid = nextLot(taken, rows.length ? rows[rows.length - 1].inv_lot : null);
        const rest = Math.max(0, (+opt.total() || 0) - rows.reduce((s, r) => s + (+r.qty || 0), 0));
        rows.push({ ...lotRow(lid), qty: rest ? r3(lid && avail(lid) != null ? Math.min(avail(lid), rest) : rest) : null });
        auto = false; changed();
      };
      box.querySelector("[data-lrhand]").onclick = () => { auto = false; changed(); };
      box.querySelector("[data-lrauto]").onclick = () => {
        auto = true;
        rows = srcs() ? rows.filter(r => r.inv_lot) : rows.filter(r => r.inv_lot || r.inv_item || r.ext).slice(0, 1);
        changed();
      };
    }
    const foot = () => {                               // hints and the sum line, the inputs stay (focus)
      box.querySelectorAll(".lrow").forEach(el => { el.querySelector("[data-lrav]").innerHTML = avText(rows[+el.dataset.i]); });
      const s = box.querySelector("[data-lrsum]");
      if (s) s.innerHTML = sumText();
      const ab = box.querySelector("[data-lrauto]"), hb = box.querySelector("[data-lrhand]");
      if (ab) ab.hidden = auto;
      if (hb) hb.hidden = !(auto && rows.length);
    };
    const changed = () => { render(); if (opt.onChange) opt.onChange(); };
    render();
    return {
      read: () => rows.filter(r => (r.inv_lot || r.inv_item || (r.ext && r.lot_ref.trim())) && +r.qty > 0)
        .map(r => r.inv_lot ? { inv_lot: r.inv_lot, qty: +r.qty } : r.inv_item ? { inv_item: r.inv_item, qty: +r.qty }
          : { lot_ref: r.lot_ref.trim(), qty: +r.qty }),
      refresh: () => { if (auto) render(); else foot(); },
      seed: lid => { if (!rows.length && lid) { rows = [{ ...lotRow(lid), qty: null }]; auto = true; render(); } },
    };
  }

  // water from the inventory: rows [{inv_lot | lot_ref | inv_item, ml}]; inv_item: a tap water item (no stock, books
  // nothing). Automatic: by the plan's water blend (each water its share of the total), else all from the row chosen.
  const TAP = it => it.category === "water" && (it.data || {}).kind === "tap";
  function waterSources(plan) {
    const w = plan && plan.water;
    if (!w || !(w.sources || []).length || !kit.INV) return null;
    return w.sources.map(s => {
      const it = kit.INV.items.find(x => WATER(x) && (s.uid ? x.uid === s.uid : x.name === s.name));
      return { share: +s.share || 0, item: it ? it.id : null, tap: !!it && TAP(it) };
    });
  }
  function waterLots(box, opt) {                       // opt: {rows, total() in ml, plan, fresh, onChange}
    if (!(kit.INV ? kit.INV.items : []).some(WATER) && !(opt.rows || []).length) { box.innerHTML = ""; return { read: () => [], refresh() {} }; }
    box.innerHTML = `<div data-wl></div>`;
    const lr = lotRows(box.querySelector("[data-wl]"), {
      want: it => WATER(it) && !TAP(it) ? 1 : 0, items: TAP, itemsLabel: "Tap water (no stock)", unit: () => "ml",
      total: opt.total, rows: (opt.rows || []).map(({ ml, ...r }) => ({ ...r, qty: ml })),
      sources: opt.plan ? () => waterSources(opt.plan) : null, fresh: opt.fresh, max: 6, show: kit.U.show("ml"),
      add: "+ water", none: "— not from the inventory —", onChange: opt.onChange });
    return { read: () => lr.read().map(({ qty, ...r }) => ({ ...r, ml: qty })), refresh: lr.refresh };
  }

  // a box after an entry whose amount comes from lots (titles: the lots)
  const lotMark = rows => {
    if (!rows || !rows.length) return "";
    const t = rows.map(r => { const i = r.inv_lot ? lotInfo(r.inv_lot) : null;
      return r.inv_lot ? (i ? `${i.it.name} · ${i.lot.code || "no lot code"}` : "inventory lot") : `${r.lot_ref} (external)`; }).join(", ");
    return ` <span class="dim" title="${esc(t)}">${ico("inventory")}${rows.length > 1 ? rows.length : ""}</span>`;
  };

  // after saving an event: lots booked below zero
  function invAfter(r) {
    kit.INV = null;
    const low = r && r.inventory_low;
    if (low && low.length) alert("More was booked than these lots hold — count them in the inventory:\n"
      + low.map(l => `${l.name}, lot ${l.lot || "–"}: ${invQty(l.stock, l.unit)}`).join("\n"));
  }

  Object.assign(kit, { invOf, loadInv, invChoices, lotSelect, fefoItem, itemOfUid, kinDose, ADD_CATS, lockRef,
    sizeName, products, productSelect, productFor, packRows, readPack, proposePack, lotInfo, lotRows, waterLots,
    lotMark, invAfter });
})();
