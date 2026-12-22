"use strict";
// A quantity picker (Analysis → Correlation, Batch settings → Experiment): a field like a select that opens a list
// with a search. The quantities of sake/catalogue.py by group, the core ones (the others under "all quantities" and in
// the search); those with too few values for the picked batches hidden (under "too few values", in the search last);
// the ones picked last on top.
//   QPick.create(el, {items: [{key, group, label, unit, core, words, help, n, ok, param}], groups, value, none, store,
//                     button, exclude, strict, unitOf(item), count(key), id, onChange(key)}) -> {value, set(key)}
//   n: values in the picked batches (0: not pickable); ok false: too few to relate (strict: not pickable either);
//   none: the label of an empty choice; button: a fixed caption (an add button: the value stays empty);
//   id: of a hidden input holding the value (an input event on each pick); store: where the recent ones are kept.
//   param {label, unit, min, max, step, default}: a family with a number (sake/catalogue.py): its value is
//   "<key>:<number>", set in a number field next to the picker; "…" in its label stands for the number.
//   count(key): n of a value not among the items (a family's).
//   QPick.param(items, key) -> {item, x, label} of a family's value, or null.
(() => {
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  const fold = s => String(s || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
  const rx = s => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const RECENT = 6;
  const recentGet = st => { try { return JSON.parse(localStorage.getItem("qpick:" + st) || "[]"); } catch (e) { return []; } };
  const recentAdd = (st, k) => {
    try { localStorage.setItem("qpick:" + st, JSON.stringify([k, ...recentGet(st).filter(x => x !== k)].slice(0, RECENT))); } catch (e) { /* private mode */ }
  };
  let shown = null;                                     // the open list: {close}
  function param(items, k) {
    const s = String(k || ""), i = s.lastIndexOf(":");
    const v = i > 0 ? items.find(x => x.param && x.key === s.slice(0, i)) : null, num = s.slice(i + 1);
    if (!v || num === "" || !isFinite(+num)) return null;
    return { item: v, x: +num, label: v.label.replace("…", `${num}${v.param.unit ? " " + v.param.unit : ""}`) };
  }

  // how well a quantity matches the search words (each must be found): 0 not at all, the higher the better
  function score(v, terms) {
    const label = fold(v.label), hay = fold([v.label, v.group, v.unit, v.key, v.words].join(" "));
    let s = 0;
    for (const t of terms) {
      if (!hay.includes(t)) return 0;
      s += label.startsWith(t) ? 4 : new RegExp(`(^|[^a-z0-9])${rx(t)}`).test(label) ? 3 : label.includes(t) ? 2 : 1;
    }
    return s;
  }

  function create(el, o) {
    let value = o.value || "";
    const unit = v => (o.unitOf ? o.unitOf(v) : v.unit) || "";
    const name = v => v.label + (unit(v) ? ` [${unit(v)}]` : "");
    const find = k => o.items.find(v => v.key === k);
    const fam = k => param(o.items, k);
    const can = v => v.n !== 0 && !(o.strict && v.ok === false);
    el.classList.add("qp");
    el.innerHTML = `<button type="button" class="qpbtn${o.button ? " qpadd" : ""}"></button><input type="hidden"${o.id ? ` id="${esc(o.id)}"` : ""}>`
      + '<input type="number" class="qpnum" hidden>';
    const btn = el.querySelector(".qpbtn"), hid = el.querySelector("input[type=hidden]"), num = el.querySelector(".qpnum");
    const set = k => {                                  // a new value: shown, in the hidden input, to the caller
      value = k; paint(); hid.dispatchEvent(new Event("input", { bubbles: true }));
      if (o.onChange) o.onChange(k);
    };
    const paint = () => {
      const v = find(value), f = v ? null : fam(value);
      const n = v ? v.n : f && o.count ? o.count(value) : null;
      hid.value = value;
      btn.innerHTML = o.button ? esc(o.button)
        : `<span>${esc(v ? name(v) : f ? name({ ...f.item, label: f.label }) : o.none || "—")}</span>${n != null ? `<small class="dim">n ${n}</small>` : ""}<i>▾</i>`;
      btn.title = v ? v.help || name(v) : f ? f.item.help || f.label : "";
      num.hidden = !f;
      if (f) {
        const p = f.item.param;
        Object.assign(num, { min: p.min, max: p.max, step: p.step, value: f.x, title: p.label });
      }
    };
    num.onchange = () => {
      const f = fam(value), x = +num.value, p = f && f.item.param;
      if (!f || num.value === "" || !(x >= p.min && x <= p.max)) { paint(); return; }
      set(`${f.item.key}:${+x.toFixed(4)}`);
    };

    function open() {
      if (shown) shown.close();
      let q = "", all = false, few = false, act = 0;
      const pan = document.createElement("div");
      pan.className = "qppanel";
      pan.innerHTML = `<input type="search" class="qpq" placeholder="Search …" autocomplete="off" spellcheck="false">
        <div class="qplist" role="listbox"></div><div class="qpfoot"></div>`;
      document.body.appendChild(pan);
      const inp = pan.querySelector(".qpq"), list = pan.querySelector(".qplist"), foot = pan.querySelector(".qpfoot");
      const place = () => {                             // under the field, else above it; inside the window
        const r = btn.getBoundingClientRect(), w = Math.min(Math.max(r.width, 320), innerWidth - 16);
        pan.style.width = w + "px";
        pan.style.left = Math.max(8, Math.min(r.left, innerWidth - w - 8)) + "px";
        const below = innerHeight - r.bottom - 12, above = r.top - 12;
        if (below < 280 && above > below) { pan.style.top = ""; pan.style.bottom = (innerHeight - r.top + 4) + "px"; pan.style.maxHeight = Math.min(440, above) + "px"; }
        else { pan.style.bottom = ""; pan.style.top = (r.bottom + 4) + "px"; pan.style.maxHeight = Math.min(440, below) + "px"; }
      };
      const items = () => { const ex = new Set(typeof o.exclude === "function" ? o.exclude() : o.exclude || []); return o.items.filter(v => !ex.has(v.key)); };
      const cur = v => v.key === value || (v.param && fam(value) && fam(value).item === v);
      const row = (v, tail = "") => `<div class="qpi${can(v) ? "" : " off"}${v.ok === false ? " few" : ""}${cur(v) ? " cur" : ""}" data-k="${esc(v.key)}"
          role="option"${v.help ? ` title="${esc(v.help)}"` : ""}><span>${esc(v.label)}${unit(v) ? ` <span class="dim">[${esc(unit(v))}]</span>` : ""}${tail}</span>${v.n != null
          ? `<small class="dim">n ${v.n}</small>` : ""}</div>`;
      const picks = () => [...list.querySelectorAll(".qpi:not(.off)")];
      const mark = () => picks().forEach((e, i) => { e.classList.toggle("act", i === act); if (i === act) e.scrollIntoView({ block: "nearest" }); });
      function render() {
        const its = items(), terms = fold(q).split(/\s+/).filter(Boolean);
        let html = "";
        if (terms.length) {                              // every quantity, the best first, those with too few values last
          const hits = its.map(v => [score(v, terms), v]).filter(x => x[0])
            .sort((a, b) => (can(b[1]) - can(a[1])) || ((a[1].ok === false) - (b[1].ok === false)) || b[0] - a[0]);
          html = hits.length ? hits.map(([, v]) => row(v, ` <span class="dim qpg">· ${esc(v.group)}</span>`)).join("") : '<div class="qpnone">Nothing found.</div>';
        } else {
          if (o.none != null) html += `<div class="qpi${value ? "" : " cur"}" data-k="" role="option"><span>${esc(o.none)}</span></div>`;
          const rec = recentGet(o.store || "q").map(k => its.find(v => v.key === k)).filter(v => v && can(v) && v.ok !== false);
          if (rec.length) html += '<div class="qph">Recent</div>' + rec.map(v => row(v)).join("");
          for (const g of o.groups || [...new Set(its.map(v => v.group))]) {
            const gi = its.filter(v => v.group === g && (all || v.core !== false) && (few || v.ok !== false) && v.n !== 0);
            if (gi.length) html += `<div class="qph">${esc(g)}</div>` + gi.map(v => row(v)).join("");
          }
          if (!html) html = '<div class="qpnone">No quantity with enough values.</div>';
        }
        list.innerHTML = html;
        const more = its.filter(v => v.core === false && v.n !== 0 && (few || v.ok !== false)).length;
        const lack = its.filter(v => v.ok === false && v.n !== 0 && (all || v.core !== false)).length;
        foot.innerHTML = terms.length ? "" : (more ? `<label><input type="checkbox" data-f="all"${all ? " checked" : ""}> all quantities <span class="dim">(${more} more)</span></label>` : "")
          + (lack ? `<label title="Fewer than 5 batches with a value, or the same in all"><input type="checkbox" data-f="few"${few ? " checked" : ""}> too few values <span class="dim">(${lack})</span></label>` : "");
        act = Math.min(act, Math.max(0, picks().length - 1));
        mark();
      }
      function pick(k) {
        const v = find(k);
        if (k && (!v || !can(v))) return;
        if (k) recentAdd(o.store || "q", k);
        close(true);
        if (v && v.param) {                            // a family: its number, the one set before if it is the same
          const f = fam(value);
          k = `${k}:${f && f.item === v ? f.x : v.param.default}`;
        }
        if (o.button) { if (o.onChange) o.onChange(k); } else set(k);
        if (v && v.param && !o.button) num.focus();
      }
      const outside = e => { if (!pan.contains(e.target) && !btn.contains(e.target)) close(); };
      const onScroll = e => { if (!pan.contains(e.target)) place(); };
      function close(focus) {
        pan.remove();
        document.removeEventListener("mousedown", outside, true);
        window.removeEventListener("scroll", onScroll, true);
        window.removeEventListener("resize", close);
        btn.setAttribute("aria-expanded", "false");
        shown = null;
        if (focus) btn.focus();
      }
      inp.oninput = () => { q = inp.value; act = 0; render(); };
      inp.onkeydown = e => {
        const n = picks().length;
        if (e.key === "ArrowDown") { e.preventDefault(); act = n ? (act + 1) % n : 0; mark(); }
        else if (e.key === "ArrowUp") { e.preventDefault(); act = n ? (act - 1 + n) % n : 0; mark(); }
        else if (e.key === "Enter") { e.preventDefault(); const el2 = picks()[act]; if (el2) pick(el2.dataset.k); }
        else if (e.key === "Escape") { e.preventDefault(); close(true); }
        else if (e.key === "Tab") close();
      };
      list.onclick = e => { const it = e.target.closest(".qpi"); if (it && !it.classList.contains("off")) pick(it.dataset.k); };
      list.onmousemove = e => { const it = e.target.closest(".qpi:not(.off)"); const i = it ? picks().indexOf(it) : -1; if (i >= 0 && i !== act) { act = i; mark(); } };
      foot.onchange = e => { if (e.target.dataset.f === "all") all = e.target.checked; else few = e.target.checked; render(); inp.focus(); };
      document.addEventListener("mousedown", outside, true);
      window.addEventListener("scroll", onScroll, true);
      window.addEventListener("resize", close);
      btn.setAttribute("aria-expanded", "true");
      shown = { close };
      render();
      place();
      inp.focus();
    }
    btn.onclick = () => { if (shown && btn.getAttribute("aria-expanded") === "true") shown.close(); else open(); };
    btn.onkeydown = e => { if (e.key === "ArrowDown" && !shown) { e.preventDefault(); open(); } };   // Enter, space: a click
    btn.setAttribute("aria-haspopup", "listbox");
    paint();
    return { get value() { return value; }, set(k) { value = k || ""; paint(); } };
  }

  window.QPick = { create, param };
})();
