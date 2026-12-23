"use strict";
// Sensory view (sake/sensory.py, sensory_api.py): every sake with tastings — own batches (their tastings are batch
// events) and sakes not brewed here (bought, given, tasted out) with their label values.
// Views: #sensory (list), #sensory/new, #sensory/<id> (a sake; /taste opens a new tasting), #sensory/batch/<id> (an own batch),
// #sensory/compare/<keys> (up to three side by side; keys s<id> for a sake, b<id> for a batch, e.g. s2,b5).
(() => {
  const { $, esc, fx, api, fail, fmtDate, setDirty, tastings: TK } = window.brewingKit;
  const vs = $("view-sensory");
  const HELP = "Every sake you tasted. Your own batches appear here as soon as they have a tasting (taste them under "
    + "Product analysis of the batch, or here). Other sakes (bought, given, tasted out) you add with + Sake, with what the label "
    + "says. A tasting follows the steps of a systematic tasting, the same as in a batch: appearance, nose, palate, conclusion. "
    + "Tick two or three sakes and Compare to see them side by side. Bottles you buy go into the cellar of the sake "
    + "(+ Bottles bought): purchases, what is left, drink-by dates, bottles drunk; the same bottles are in the Inventory (Sake cellar).";
  // the compare colours: three hues told apart safely on this background, also with a colour vision deficiency;
  // every sake also carries its number, so colour is never the only key
  let CMP;                                          // the theme's three compare colours (style.css), read at each render
  const pal = () => { CMP = ["--cmp1", "--cmp2", "--cmp3"].map(v => getComputedStyle(document.documentElement).getPropertyValue(v).trim()); };
  pal();
  const picked = new Set();                                         // keys ticked in the list (s<id> / b<id>)
  let cmpMode = "mean";
  const back = `<a class="back" href="#sensory">← Sakes &amp; tastings</a>`;
  const filter = { src: "", grade: "", q: "" };
  const tile = (lbl, val, sub) => `<div class="stat"><div class="lbl">${lbl}</div><div class="val">${val}</div><div class="sub">${sub}</div></div>`;
  const optLabel = (list, k) => ((list || []).find(o => o.key === k) || {}).label || "";
  const short = l => l.split(" (")[0];
  const v = x => x == null ? "" : x;
  const day = s => s ? s.split("-").reverse().join(".") : "–";
  const sgn = x => x == null ? "–" : (x > 0 ? "+" : "") + fx(x, 1);
  const STATUS = { planned: "planned", running: "running", finished: "finished" };

  // ───────── list
  async function listView() {
    const live = pageLive();
    const D = await api("GET", "/api/sensory");
    if (!live()) return;
    const V = D.vocab, TV = V.tasting, N = TK.termNames(TV);
    const ssi = k => (TV.ssi.find(s => s.key === k) || {}).label || "–";
    const own = D.rows.filter(r => r.kind === "batch").length;
    vs.innerHTML = `<section class="card">
      <div class="card-head"><div class="htitle"><h2>Sakes &amp; tastings</h2><span class="help" data-tip="${esc(HELP)}">?</span></div>
        <div class="headbtns"><button id="snCmp" disabled>Compare</button><button class="go need-doc" data-go="#sensory/new">+ Sake</button></div></div>
      ${D.rows.length ? `<div class="stats">
        ${tile("Sakes", D.rows.length, `${own} own batch${own === 1 ? "" : "es"} · ${D.rows.length - own} other${D.rows.length - own === 1 ? "" : "s"}`)}
        ${tile("Tastings", D.rows.reduce((s, r) => s + r.n, 0), "in all")}
      </div>` : ""}
      <div class="ivfilter">
        ${[["", "All"], ["batch", "Own batches"], ["sake", "Other sakes"], ["cellar", "In the cellar"]].map(([k, l]) =>
          `<button class="chip${filter.src === k ? " on" : ""}" data-src="${k}">${l}</button>`).join("")}
        <select id="snGrade"><option value="">every grade</option>${V.grades.map(g =>
          `<option value="${g.key}"${filter.grade === g.key ? " selected" : ""}>${esc(g.label)}</option>`).join("")}</select>
        <input class="txt" id="snQ" placeholder="Search name, brewery, region …" value="${esc(filter.q)}">
      </div>
      <div id="snRows"></div>
    </section>`;
    const keyOf = r => (r.kind === "batch" ? "b" : "s") + r.id;
    for (const k of [...picked]) if (!D.rows.some(r => keyOf(r) === k)) picked.delete(k);   // deleted meanwhile
    const pickState = () => {
      const n = picked.size;
      $("snCmp").disabled = n < 2;
      $("snCmp").textContent = n ? `Compare (${n})` : "Compare";
      $("snCmp").title = n < 2 ? "Tick two or three sakes in the list" : "";
      vs.querySelectorAll("input[data-pick]").forEach(cb => { cb.disabled = !cb.checked && n >= CMP.length; });
    };
    const rows = () => {
      const q = filter.q.trim().toLowerCase();
      const src = r => !filter.src || (filter.src === "cellar" ? r.cellar > 0 : r.kind === filter.src);
      const R = D.rows.filter(r => src(r) && (!filter.grade || (r.data || {}).grade === filter.grade)
        && (!q || [r.name, (r.data || {}).brewery, (r.data || {}).region, (r.data || {}).country, r.template]
          .some(x => String(x || "").toLowerCase().includes(q))));
      $("snRows").innerHTML = R.length ? `<div class="tablewrap"><table class="list sntable">
        <thead><tr><th class="pick" title="Tick two or three to compare"></th><th>Name</th><th class="wide">Brewery</th><th class="wide">Grade</th><th>Tastings</th><th class="wide">Last</th><th>Overall</th><th>SSI</th><th class="wide">Aromas</th><th class="wide">Faults</th></tr></thead>
        <tbody>${R.map(r => { const d = r.data || {}, bad = new Set(r.faults.map(([k]) => k));
          const who = r.kind === "batch" ? `${ico("batches")} own batch <span class="dim">${esc(STATUS[r.status] || r.status)}</span>`
            : esc([d.brewery, d.region].filter(Boolean).join(", "));
          const grade = esc(short(optLabel(V.grades, d.grade))) + (d.polish != null ? ` <span class="dim">${fx(d.polish, 0)} %</span>` : "");
          return `<tr data-go="${r.kind === "batch" ? `#sensory/batch/${r.id}` : `#sensory/${r.id}`}">
          <td class="pick"><input type="checkbox" data-pick="${keyOf(r)}"${picked.has(keyOf(r)) ? " checked" : ""} aria-label="Compare ${esc(r.name)}"></td>
          <td class="nm"><b>${esc(r.name)}</b>${r.cellar > 0 ? ` <span class="ckn" title="bottles in the cellar">${ico("bottle")} ${fx(r.cellar, 0)}</span>` : ""}${(d.traits || []).length ? `<div class="dim small">${esc(d.traits.map(k => short(optLabel(V.traits, k))).join(" · "))}</div>` : ""}
            <div class="narrowonly small">${[who, grade.trim()].filter(Boolean).join(" · ")}</div></td>
          <td class="nm wide">${who || "–"}</td><td class="wide">${grade || "–"}</td>
          <td>${r.n}</td><td class="wide">${r.last ? fmtDate(r.last).slice(0, 10) : "–"}</td><td>${r.rating == null ? "–" : fx(r.rating, 1)}</td>
          <td>${esc(ssi(r.ssi))}</td>
          <td class="nm wide">${r.aromas.filter(([k]) => !bad.has(k)).slice(0, 4).map(([k]) => esc(N[k] || k)).join(", ")}</td>
          <td class="wide ${r.faults.length ? "warnc" : ""}">${r.faults.length || ""}</td></tr>`; }).join("")}</tbody>
      </table></div>`
        : `<p class="hint">${D.rows.length ? "Nothing matches the filter." : "No sakes yet."}</p>`;
      $("snRows").querySelectorAll("tr[data-go]").forEach(tr => tr.onclick = e => {
        if (!e.target.closest("td.pick")) location.hash = tr.dataset.go;
      });
      $("snRows").querySelectorAll("input[data-pick]").forEach(cb => cb.onchange = () => {
        cb.checked ? picked.add(cb.dataset.pick) : picked.delete(cb.dataset.pick);
        pickState();
      });
      pickState();
    };
    rows();
    vs.querySelectorAll("button[data-go]").forEach(b => b.onclick = () => { location.hash = b.dataset.go; });
    vs.querySelectorAll("[data-src]").forEach(b => b.onclick = () => {
      filter.src = b.dataset.src;
      vs.querySelectorAll("[data-src]").forEach(x => x.classList.toggle("on", x === b));
      rows();
    });
    $("snCmp").onclick = () => { location.hash = "#sensory/compare/" + [...picked].join(","); };
    $("snGrade").onchange = () => { filter.grade = $("snGrade").value; rows(); };
    $("snQ").oninput = () => { filter.q = $("snQ").value; rows(); };
  }

  // ───────── a sake's label values: form
  function sakeForm(box, V, currency, s, onSave, onCancel) {
    const d = s.data || {}, traits = new Set(d.traits || []);
    const num = (id, lbl, val, extra = "") => `<label>${lbl}<input type="number" step="any" id="${id}" value="${v(val)}"${extra}></label>`;
    const txt = (id, lbl, val, ph = "") => `<label>${lbl}<input class="txt" id="${id}" value="${esc(v(val))}" placeholder="${esc(ph)}"></label>`;
    box.innerHTML = `<div class="mform">
      <div class="mgroups">
        <div class="mgroup"><h3>Sake</h3>
          ${txt("snName", "Name *", s.name, "e.g. the name on the label")}
          ${txt("snBrewery", "Brewery", d.brewery)}${txt("snRegion", "Region / prefecture", d.region)}
          ${txt("snCountry", "Country", d.country)}${txt("snSource", "From", d.source, "shop, gift, restaurant …")}
        </div>
        <div class="mgroup"><h3>Style</h3>
          <label>Grade<select id="snGradeIn"><option value="">–</option>${V.grades.map(g =>
            `<option value="${g.key}"${g.key === d.grade ? " selected" : ""}>${esc(g.label)}</option>`).join("")}</select></label>
          ${num("snPolish", "Polishing ratio [% left]", d.polish, ' min="1" max="100"')}
          ${txt("snRice", "Rice", d.rice, "e.g. Yamada Nishiki")}${txt("snYeast", "Yeast", d.yeast)}
          <div class="chipgroup sntraits">${V.traits.map(t => `<button type="button" class="chip${traits.has(t.key) ? " on" : ""}" data-trait="${t.key}"
            title="${esc(t.label)}">${esc(short(t.label))}</button>`).join("")}</div>
        </div>
        <div class="mgroup"><h3>Label values</h3>
          ${num("snAbv", "Alcohol [% vol]", d.abv)}${num("snSmv", "SMV (nihonshu-do)", d.smv)}
          ${num("snAcid", "Acidity", d.acidity)}${num("snAmino", "Amino acidity", d.amino)}
          <label>Bottled<input type="month" id="snBottled" value="${esc((d.bottled || "").slice(0, 7))}"></label>
        </div>
        <div class="mgroup"><h3>Bottle</h3>
          ${num("snSize", "Size [ml]", d.size_ml, ' min="0" list="snSizes"')}<datalist id="snSizes">${[180, 300, 500, 720, 1800].map(x => `<option value="${x}">`).join("")}</datalist>
          ${num("snPrice", `Price [${esc(currency)}]`, d.price, ' min="0"')}
        </div>
      </div>
      <label class="notes">Note<textarea id="snNote" rows="2">${esc(s.note || "")}</textarea></label>
      <div class="btns"><button id="snSave" class="go">Save</button><button id="snCancel">Cancel</button></div>
    </div>`;
    box.querySelectorAll("[data-trait]").forEach(b => b.onclick = () => {
      const k = b.dataset.trait; traits.has(k) ? traits.delete(k) : traits.add(k); b.classList.toggle("on"); setDirty(true);
    });
    box.querySelectorAll("input, select, textarea").forEach(el => el.addEventListener("input", () => setDirty(true)));
    $("snCancel").onclick = () => { setDirty(false); onCancel(); };
    $("snSave").onclick = async () => {
      const val = id => $(id).value;
      const body = { name: val("snName"), note: val("snNote"), data: {
        brewery: val("snBrewery"), region: val("snRegion"), country: val("snCountry"), source: val("snSource"),
        grade: val("snGradeIn"), polish: val("snPolish"), rice: val("snRice"), yeast: val("snYeast"), traits: [...traits],
        abv: val("snAbv"), smv: val("snSmv"), acidity: val("snAcid"), amino: val("snAmino"), bottled: val("snBottled"),
        size_ml: val("snSize"), price: val("snPrice") } };
      if (!body.name.trim()) { alert("Enter a name."); return; }
      try { const r = await onSave(body); setDirty(false); await r; } catch (e) { fail(e); }
    };
    $("snName").focus();
  }

  async function newView() {
    const live = pageLive();
    const D = await api("GET", "/api/sensory");
    if (!live()) return;
    vs.innerHTML = `<section class="card"><div class="card-head"><div class="htitle">${back}<h2>New sake</h2></div></div>
      <div id="snForm"></div></section>`;
    sakeForm($("snForm"), D.vocab, D.currency, { data: {} }, async body => {
      const r = await api("POST", "/api/sensory/sakes", body);
      location.hash = `#sensory/${r.sake.id}`;
    }, () => { location.hash = "#sensory"; });
  }

  // ───────── a sake with its tastings
  async function sakeView(sid, taste) {
    const live = pageLive();
    let D = await api("GET", `/api/sensory/sakes/${sid}`);
    if (!live()) return;
    let buy = false, drunk = null;                     // the purchase form open; the drink movement just booked
    const reload = async () => { D = await api("GET", `/api/sensory/sakes/${sid}`); render(); };
    const io = {
      save: (body, id) => id == null ? api("POST", `/api/sensory/sakes/${sid}/tastings`, body)
        : api("PUT", `/api/sensory/sakes/${sid}/tastings/${id}`, body),
      del: id => api("DELETE", `/api/sensory/sakes/${sid}/tastings/${id}`) };
    function render() {
      if (!live()) return;                             // saved, but another page is open by now
      const s = D.sake, d = s.data, V = D.vocab;
      const info = [["Brewery", esc([d.brewery, d.region, d.country].filter(Boolean).join(", "))],
        ["Grade", esc([optLabel(V.grades, d.grade), d.polish != null && `polished to ${fx(d.polish, 0)} %`].filter(Boolean).join(" · "))],
        ["Rice · yeast", esc([d.rice, d.yeast].filter(Boolean).join(" · "))],
        ["Style", esc((d.traits || []).map(k => optLabel(V.traits, k)).join(" · "))],
        ["Label values", [d.abv != null && `${fx(d.abv, 1)} % vol`, d.smv != null && `SMV ${sgn(d.smv)}`, d.acidity != null && `acidity ${fx(d.acidity, 1)}`,
          d.amino != null && `amino ${fx(d.amino, 1)}`].filter(Boolean).join(" · ")],
        ["Bottled", d.bottled ? day(d.bottled) : ""],
        ["Bottle", [d.size_ml != null && `${fx(d.size_ml, 0)} ml`, d.price != null && `${fx(d.price, 2)} ${esc(D.currency)}`].filter(Boolean).join(" · ")],
        ["From", esc(d.source || "")]].filter(([, x]) => x);
      vs.innerHTML = `<section class="card" id="snHead">
        <div class="card-head"><div class="htitle">${back}</div>
          <div class="headbtns">${D.cellar ? "" : '<button id="ckBuy0" class="need-write">' + ico("bottle") + ' + Bottles bought</button>'}
            ${MINE(s.created_by) ? '<button id="snEdit">Edit</button><button id="snDel" class="stop">Delete</button>' : ""}</div></div>
        <div class="bhead"><div class="ivname">${esc(s.name)}</div>${D.cellar && D.cellar.stock > 0
          ? `<span class="ckn">${ico("bottle")} ${fx(D.cellar.stock, 0)} in the cellar</span>` : ""}</div>
        <div id="snBody">${info.length ? `<dl class="ivinfo">${info.map(([k, x]) => `<dt>${k}</dt><dd>${x}</dd>`).join("")}</dl>`
          : `<p class="hint">No label values yet${MINE(s.created_by) ? " (Edit)" : ""}.</p>`}
          ${s.note ? `<p class="hint">${esc(s.note)}</p>` : ""}</div>
      </section>
      <div id="snCellar"></div>
      <div id="snTaste"></div>`;
      if ($("snEdit")) $("snEdit").onclick = () => sakeForm($("snBody"), V, D.currency, s, async body => {
        D = await api("PUT", `/api/sensory/sakes/${sid}`, body); render();
      }, render);
      if ($("snDel")) $("snDel").onclick = async () => {
        if (!confirm(`Delete “${s.name}”? Its tastings are hidden with it (the change log keeps both).`)) return;
        try { await api("DELETE", `/api/sensory/sakes/${sid}`); location.hash = "#sensory"; } catch (e) { fail(e); }
      };
      TK.card($("snTaste"), D.tastings, io, reload);
      if ($("ckBuy0")) $("ckBuy0").onclick = () => { buy = true; cellarCard(); $("snCellar").scrollIntoView({ behavior: "smooth", block: "start" }); };
      cellarCard();
    }

    // the sake's bottles (inventory category cellar): purchases, what is left, bottles drunk
    function cellarCard() {
      const k = D.cellar, box = $("snCellar"), cur = esc(D.currency);
      if (!k && !buy) { box.innerHTML = ""; return; }
      const money = x => x == null ? "–" : `${fx(x, 2)} ${cur}`;
      const ST = { soon: ["warnc", "drink soon"], expired: ["bad", "drink-by passed"], empty: ["dim", "all drunk"], blocked: ["bad", "blocked"] };
      const today = new Date().toISOString().slice(0, 10);
      const iso = ts => { const d = new Date(ts * 1000); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; };
      const d2 = s => s ? `${s.slice(8, 10)}.${s.slice(5, 7)}.${s.slice(2, 4)}` : "–";     // compact: 31.03.27
      box.innerHTML = `<section class="card">
        <div class="card-head"><div class="htitle"><h2>Cellar</h2><span class="help" data-tip="Bottles of this sake you bought: one row per purchase with its shop, price, drink-by date and what is left. Drink one books a bottle of the purchase with the earliest drink-by as drunk. The same bottles are in the Inventory (Sake cellar), with movements and the change log.">?</span></div>
          <div class="headbtns">${k && k.stock > 0 ? '<button id="ckDrink" class="go need-doc">' + ico("bottle") + ' Drink one</button>' : ""}
            <button id="ckBuy" class="need-write">+ Bottles bought</button>${k ? `<button data-go="#inventory/${k.item_id}">${ico("inventory")} Inventory</button>` : ""}</div></div>
        ${drunk ? `<div class="ckdone">✓ One bottle booked as drunk. <button id="ckTaste" class="go need-doc">${ico("sensory")} Taste now</button><button id="ckUndo">Undo</button></div>` : ""}
        ${buy ? `<div class="mform"><div class="mgroups">
          <div class="mgroup"><h3>Bought</h3>
            <label>Date<input type="date" id="ckDay" value="${today}"></label>
            <label>Shop<input class="txt" id="ckShop" list="ckShops" maxlength="80" placeholder="where you bought it"></label>
            <datalist id="ckShops">${D.shops.map(x => `<option value="${esc(x)}">`).join("")}</datalist>
          </div>
          <div class="mgroup"><h3>Bottles &amp; price</h3>
            <label>Bottles<input type="number" id="ckQty" min="1" step="1" value="1"></label>
            <label>Price per bottle [${cur}]<input type="number" id="ckPrice" min="0" step="any" value="${v(s0().price)}"></label>
            <label>or total [${cur}]<input type="number" id="ckTotal" min="0" step="any"></label>
          </div>
          <div class="mgroup"><h3>Drink by</h3>
            <label>Drink by<input type="date" id="ckBb"></label>
          </div></div>
          <label class="notes">Note<textarea id="ckNote" rows="1"></textarea></label>
          <div class="btns"><button id="ckSave" class="go">Save</button><button id="ckCancel">Cancel</button></div></div>` : ""}
        ${k ? `<div class="stats">
          ${tile("In the cellar", `${fx(k.stock, 0)} bottle${k.stock === 1 ? "" : "s"}`, k.drink_by && k.stock > 0 ? `drink by ${day(k.drink_by)}` : "")}
          ${tile("Bought", fx(k.bought, 0), k.spent ? `${money(k.spent)}${k.priced ? "" : " (not all priced)"}` : "")}
          ${tile("Drunk", fx(k.drunk.reduce((a, m) => a + m.bottles, 0), 0), k.drunk.length ? `last ${fmtDate(k.drunk[0].ts).slice(0, 10)}` : "")}
        </div>
        <div class="tablewrap"><table class="list cktable">
          <thead><tr><th>Bought</th><th>Shop</th><th title="per bottle">Price</th><th class="wide">Bottles</th><th>Left</th><th>Drink by</th><th class="wide"></th></tr></thead>
          <tbody>${k.lots.map(l => `<tr${l.left <= 0 ? ' class="ivempty"' : ""}><td>${d2(iso(l.received))}</td><td class="nm">${esc(l.shop || "–")}</td>
            <td>${money(l.price)}</td><td class="wide">${fx(l.bottles, 0)}</td><td><b>${fx(l.left, 0)}</b><span class="narrowonly">of ${fx(l.bottles, 0)}</span></td>
            <td>${d2(l.drink_by)}<span class="narrowonly ${(ST[l.status] || [""])[0]}">${(ST[l.status] || ["", ""])[1]}</span></td>
            <td class="wide ${(ST[l.status] || [""])[0]}">${(ST[l.status] || ["", ""])[1]}</td></tr>`).join("")
            || '<tr><td colspan="7" class="hint">No purchase yet.</td></tr>'}</tbody></table></div>
        ${k.drunk.length ? `<h3 class="subhead">Drunk</h3><ul class="ckdrunk">${k.drunk.slice(0, 12).map(m =>
          `<li>${fmtDate(m.ts).slice(0, 10)} · ${fx(m.bottles, 0)} bottle${m.bottles === 1 ? "" : "s"}${m.note ? ` · ${esc(m.note)}` : ""}</li>`).join("")}</ul>` : ""}` : ""}
      </section>`;
      box.querySelectorAll("[data-go]").forEach(b => b.onclick = () => { location.hash = b.dataset.go; });
      $("ckBuy").onclick = () => { buy = true; cellarCard(); };
      if ($("ckDrink")) $("ckDrink").onclick = async () => {
        try { D = await api("POST", `/api/sensory/sakes/${sid}/drink`, {}); drunk = D.drunk; render(); } catch (e) { fail(e); }
      };
      if ($("ckUndo")) $("ckUndo").onclick = async () => {
        try { await api("DELETE", `/api/sensory/sakes/${sid}/drink/${drunk}`); drunk = null; await reload(); } catch (e) { fail(e); }
      };
      if ($("ckTaste")) $("ckTaste").onclick = () => { drunk = null; cellarCard(); openTasting(); };
      if (!buy) return;
      box.querySelectorAll(".mform input, .mform textarea").forEach(el => el.addEventListener("input", () => setDirty(true)));
      $("ckPrice").addEventListener("input", () => { $("ckTotal").value = ""; });
      $("ckCancel").onclick = () => { buy = false; setDirty(false); cellarCard(); };
      $("ckSave").onclick = async () => {
        const n = x => { const t = String(x).trim().replace(",", "."); return t === "" || isNaN(+t) ? null : +t; };
        const dayv = $("ckDay").value;
        const body = { qty: n($("ckQty").value), shop: $("ckShop").value, price: n($("ckPrice").value), price_total: n($("ckTotal").value),
                       best_before: $("ckBb").value || null, note: $("ckNote").value,
                       received: dayv === today ? Date.now() / 1000 : new Date(dayv + "T12:00:00").getTime() / 1000 };
        if (body.price_total != null) body.price = null;
        try { D = await api("POST", `/api/sensory/sakes/${sid}/cellar`, body); buy = false; setDirty(false); render(); } catch (e) { fail(e); }
      };
      $("ckQty").focus();
    }
    const s0 = () => D.sake.data || {};
    const openTasting = () => {
      const b = $("tsAdd");
      if (!b) return;
      b.click();
      setTimeout(() => ($("tsForm") || b).scrollIntoView({ behavior: "smooth", block: "start" }), 50);
    };
    render();
    if (taste) openTasting();
  }

  // ───────── an own batch with its tastings (batch events)
  async function batchView(bid) {
    const live = pageLive();
    let D = await api("GET", `/api/sensory/batches/${bid}`);
    if (!live()) return;
    const reload = async () => { D = await api("GET", `/api/sensory/batches/${bid}`); render(); };
    const io = {
      save: (body, id) => id == null ? api("POST", `/api/batches/${bid}/events`, body) : api("PUT", `/api/batches/${bid}/events/${id}`, body),
      del: id => api("DELETE", `/api/batches/${bid}/events/${id}`) };
    function render() {
      if (!live()) return;
      const b = D.batch, a = D.analysis;
      const vals = [a.abv != null && `${fx(a.abv, 1)} % vol`, a.smv != null && `SMV ${sgn(a.smv)}`, a.acidity != null && `acidity ${fx(a.acidity, 1)}`,
        a.amino != null && `amino ${fx(a.amino, 1)}`, a.ph != null && `pH ${fx(a.ph, 2)}`].filter(Boolean);
      vs.innerHTML = `<section class="card">
        <div class="card-head"><div class="htitle">${back}</div>
          <div class="headbtns"><button data-go="#batches/${bid}/product">${ico("batches")} Open the batch</button></div></div>
        <div class="bhead"><div class="ivname">${esc(b.name)}</div><span class="dim">own batch · ${esc(STATUS[b.status] || b.status)}</span></div>
        <dl class="ivinfo">
          <dt>Started</dt><dd>${b.started ? fmtDate(b.started).slice(0, 10) : "–"}</dd>
          ${b.finished ? `<dt>Finished</dt><dd>${fmtDate(b.finished).slice(0, 10)}</dd>` : ""}
          <dt>Analysis</dt><dd>${vals.length ? `${vals.join(" · ")} <span class="dim">latest, ${fmtDate(a.ts).slice(0, 10)}</span>`
            : '<span class="dim">none yet (the batch → Product analysis)</span>'}</dd>
        </dl>
      </section>
      <div id="snTaste"></div>`;
      vs.querySelectorAll("button[data-go]").forEach(x => x.onclick = () => { location.hash = x.dataset.go; });
      TK.card($("snTaste"), D.tastings, io, reload);
    }
    render();
  }

  // ───────── compare: two or three sakes side by side
  async function compareView(keys) {
    const live = pageLive();
    const D = await api("GET", `/api/sensory/compare?ids=${encodeURIComponent(keys || "")}`);
    if (!live()) return;
    const TV = D.vocab.tasting, V = D.vocab, N = TK.termNames(TV), S = Object.fromEntries(TV.scales.map(x => [x.key, x]));
    const radarAttrs = TV.scales.filter(x => x.radar);
    const I = D.items.map((x, i) => ({ ...x, no: i + 1, color: CMP[i] }));
    picked.clear(); I.forEach(x => picked.add(x.key));
    const no = x => `<span class="cmpno" style="--c:${x.color}">${x.no}</span>`;
    const who = x => x.kind === "batch" ? `own batch · ${esc(STATUS[x.status] || x.status)}`
      : esc([x.data.brewery, x.data.region, x.data.country].filter(Boolean).join(", ")) || "–";
    const link = x => x.kind === "batch" ? `#sensory/batch/${x.id}` : `#sensory/${x.id}`;
    function render() {
      // per sake what is compared: the mean of its tastings or its latest tasting
      const P = I.map(x => { const T = x.tastings, last = T.rows[T.rows.length - 1];
        if (!last) return { scores: {}, aromas: new Map(), faults: new Set(), rating: null, ssi: null, n: 0, of: 0 };
        return cmpMode === "latest"
          ? { scores: last.data.scores || {}, aromas: new Map((last.data.aromas || []).map(k => [k, 1])), faults: new Set(last.data.faults || []),
              rating: last.data.rating, ssi: last.ssi, n: T.rows.length, of: 1, ts: last.ts }
          : { scores: T.mean, aromas: new Map(T.aromas), faults: new Set(T.faults.map(([k]) => k)), rating: T.rating, ssi: T.ssi,
              n: T.rows.length, of: T.rows.length, ts: last.ts }; });
      const ssiL = k => (TV.ssi.find(q => q.key === k) || {}).label || "–";
      const fig = (k, d) => I.map(x => x.figures[k] == null ? "–" : (k === "smv" ? (x.figures[k] > 0 ? "+" : "") : "") + fx(x.figures[k], d));
      const row = (label, cells, cls = "") => `<tr class="${cls}"><td>${label}</td>${cells.map(c => `<td>${c}</td>`).join("")}</tr>`;
      const head = `<thead><tr><th></th>${I.map(x => `<th>${no(x)} ${esc(x.name)}</th>`).join("")}</tr></thead>`;
      const figures = `<table class="list cmptable">${head}<tbody>
        ${row("Brewery", I.map(who))}
        ${row("Grade", I.map(x => esc([optLabel(V.grades, x.data.grade), x.data.polish != null && `polished to ${fx(x.data.polish, 0)} %`].filter(Boolean).join(" · ")) || "–"))}
        ${row("Rice · yeast", I.map(x => esc([x.data.rice, x.data.yeast].filter(Boolean).join(" · ")) || "–"))}
        ${row("Style", I.map(x => esc((x.data.traits || []).map(k => short(optLabel(V.traits, k))).join(" · ")) || "–"))}
        ${row("Figures from", I.map(x => x.figures_from === "label" ? "the label" : x.figures.ts ? `analysis ${fmtDate(x.figures.ts).slice(0, 10)}` : "no analysis yet"))}
        ${row("Alcohol [% vol]", fig("abv", 1))}${row("SMV", fig("smv", 1))}${row("Acidity", fig("acidity", 1))}
        ${row("Amino acidity", fig("amino", 1))}${I.some(x => x.figures.ph != null) ? row("pH", fig("ph", 2)) : ""}
        ${I.some(x => x.data.price != null) ? row(`Price [${esc(D.currency)}]`, I.map(x => x.data.price == null ? "–"
          : `${fx(x.data.price, 2)}${x.data.size_ml ? ` <span class="dim">${fx(x.data.size_ml, 0)} ml</span>` : ""}`)) : ""}
        ${row("Tastings", P.map((p, i) => p.n ? `${p.n} <span class="dim">last ${fmtDate(I[i].tastings.rows[p.n - 1].ts).slice(0, 10)}</span>` : "none"))}
        ${row("Overall", P.map(p => p.rating == null ? "–" : `<b>${fx(p.rating, 1)}</b> / 10`))}
        ${row("SSI type", P.map(p => esc(ssiL(p.ssi))))}
        <tr class="grp"><td colspan="${I.length + 1}">Palate${cmpMode === "latest" ? " · latest tasting" : " · mean of the tastings"}</td></tr>
        ${TV.scales.filter(sc => P.some(p => p.scores[sc.key] != null)).map(sc => row(esc(sc.label), P.map((p, i) => p.scores[sc.key] == null ? "–"
          : `<span class="bar" style="--c:${I[i].color}; width:${(p.scores[sc.key] / 5 * 3).toFixed(2)}rem"></span>${fx(p.scores[sc.key], 1)} <span class="dim">${esc(TK.lvl(S[sc.key], p.scores[sc.key]))}</span>`))).join("")}
      </tbody></table>`;
      // aromas: the terms any of them noted, by nose group; the cell says how often (of the tastings compared)
      const noted = new Set(P.flatMap(p => [...p.aromas.keys()]));
      const aromaRows = TV.groups.map((g, gi) => { const ts = g.terms.filter(t => noted.has(t.key));
        return ts.length ? `<tr class="grp"><td colspan="${I.length + 1}">${gi + 1} ${esc(g.label)}</td></tr>`
          + ts.map(t => `<tr><td>${esc(t.label)}</td>${P.map(p => { const c = p.aromas.get(t.key) || 0, f = p.faults.has(t.key);
            return `<td class="${f ? "fault" : ""}">${c ? (cmpMode === "latest" ? "✓" : `${c} / ${p.of}`) + (f ? " · fault" : "") : ""}</td>`; }).join("")}</tr>`).join("") : ""; }).join("");
      const series = P.map((p, i) => ({ scores: p.scores, cls: "cmp", color: I[i].color, title: `${I[i].no} ${I[i].name}` }));
      vs.innerHTML = `<section class="card">
        <div class="card-head"><div class="htitle">${back}<h2>Compare</h2></div>
          <div class="headbtns">${[["mean", "Mean of all tastings"], ["latest", "Latest tasting"]].map(([k, l]) =>
            `<button class="chip${cmpMode === k ? " on" : ""}" data-mode="${k}">${l}</button>`).join("")}</div></div>
        ${I.length < 2 ? `<p class="hint">Tick two or three sakes in the <a href="#sensory">list</a> and press Compare.</p>` : `
        <ol class="cmplegend">${I.map((x, i) => `<li>${no(x)}<span><a href="${link(x)}"><b>${esc(x.name)}</b></a>
          <span class="sub">${who(x)} · ${P[i].n} tasting${P[i].n === 1 ? "" : "s"}</span></span></li>`).join("")}</ol>
        <div class="tastegrid">
          <div class="tbox"><h3 class="subhead">Palate</h3>${TK.radar(radarAttrs, series)}
            <div class="legend">${I.map(x => `<span class="lgi">${no(x)} ${esc(x.name)}</span>`).join("")}</div></div>
          <div class="tbox"><h3 class="subhead">SSI type</h3>${TK.ssiQuad(TV, P.map((p, i) => ({ scores: p.scores, cls: "cmp", color: I[i].color,
              label: String(I[i].no), title: `${I[i].no} ${I[i].name}: ${ssiL(p.ssi)}` })))}
            ${P.some(p => !p.ssi) ? '<p class="hint">A sake without nose intensity and body has no point.</p>' : ""}</div>
          <div class="tbox tsdev"><h3 class="subhead">Figures</h3><div class="tablewrap">${figures}</div></div>
          <div class="tbox tsdev"><h3 class="subhead">Aromas</h3>${aromaRows ? `<div class="tablewrap"><table class="list cmptable">${head}<tbody>${aromaRows}</tbody></table></div>
            <p class="hint">${cmpMode === "latest" ? "✓ = noted in the latest tasting." : "How many of the sake's tastings noted the aroma."} Faults in red.</p>`
            : '<p class="hint">No aromas noted yet.</p>'}</div>
        </div>`}
      </section>`;
      vs.querySelectorAll("[data-mode]").forEach(b => b.onclick = () => { cmpMode = b.dataset.mode; render(); });
    }
    render();
  }

  document.addEventListener("viewshown", e => {
    if (e.detail.view !== "sensory") return;
    pal();
    const s = e.detail.sub;
    (s[0] === "new" ? newView() : s[0] === "compare" ? compareView(s[1]) : s[0] === "batch" && /^\d+$/.test(s[1] || "") ? batchView(+s[1])
      : /^\d+$/.test(s[0] || "") ? sakeView(+s[0], s[1] === "taste") : listView()).catch(pageFail(fail));
  });
})();
