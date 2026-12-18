"use strict";
// Sensory view (sake/sensory.py, sensory_api.py): every sake with tastings — own batches (their tastings are batch
// events) and sakes not brewed here (bought, given, tasted out) with their label values.
// Views: #sensory (list), #sensory/new, #sensory/<id> (a sake), #sensory/batch/<id> (an own batch).
(() => {
  const { $, esc, fx, api, fail, fmtDate, setDirty, tastings: TK } = window.brewingKit;
  const vs = $("view-sensory");
  const HELP = "Every sake you tasted. Your own batches appear here as soon as they have a tasting (taste them under "
    + "Product analysis of the batch, or here). Other sakes (bought, given, tasted out) you add with + Sake, with what the label "
    + "says. A tasting follows the steps of a systematic tasting, the same as in a batch: appearance, nose, palate, conclusion.";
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
    const D = await api("GET", "/api/sensory");
    const V = D.vocab, TV = V.tasting, N = TK.termNames(TV);
    const ssi = k => (TV.ssi.find(s => s.key === k) || {}).label || "–";
    const own = D.rows.filter(r => r.kind === "batch").length;
    vs.innerHTML = `<section class="card">
      <div class="card-head"><div class="htitle"><h2>Sakes &amp; tastings</h2><span class="help" data-tip="${esc(HELP)}">?</span></div>
        <div class="headbtns"><button class="go" data-go="#sensory/new">+ Sake</button></div></div>
      ${D.rows.length ? `<div class="stats">
        ${tile("Sakes", D.rows.length, `${own} own batch${own === 1 ? "" : "es"} · ${D.rows.length - own} other${D.rows.length - own === 1 ? "" : "s"}`)}
        ${tile("Tastings", D.rows.reduce((s, r) => s + r.n, 0), "in all")}
      </div>` : ""}
      <div class="ivfilter">
        ${[["", "All"], ["batch", "Own batches"], ["sake", "Other sakes"]].map(([k, l]) =>
          `<button class="chip${filter.src === k ? " on" : ""}" data-src="${k}">${l}</button>`).join("")}
        <select id="snGrade"><option value="">every grade</option>${V.grades.map(g =>
          `<option value="${g.key}"${filter.grade === g.key ? " selected" : ""}>${esc(g.label)}</option>`).join("")}</select>
        <input class="txt" id="snQ" placeholder="Search name, brewery, region …" value="${esc(filter.q)}">
      </div>
      <div id="snRows"></div>
    </section>`;
    const rows = () => {
      const q = filter.q.trim().toLowerCase();
      const R = D.rows.filter(r => (!filter.src || r.kind === filter.src) && (!filter.grade || (r.data || {}).grade === filter.grade)
        && (!q || [r.name, (r.data || {}).brewery, (r.data || {}).region, (r.data || {}).country, r.template]
          .some(x => String(x || "").toLowerCase().includes(q))));
      $("snRows").innerHTML = R.length ? `<div class="tablewrap"><table class="list sntable">
        <thead><tr><th>Name</th><th class="wide">Brewery</th><th class="wide">Grade</th><th>Tastings</th><th class="wide">Last</th><th>Overall</th><th>SSI</th><th class="wide">Aromas</th><th class="wide">Faults</th></tr></thead>
        <tbody>${R.map(r => { const d = r.data || {}, bad = new Set(r.faults.map(([k]) => k));
          const who = r.kind === "batch" ? `🍶 own batch <span class="dim">${esc(STATUS[r.status] || r.status)}</span>`
            : esc([d.brewery, d.region].filter(Boolean).join(", "));
          const grade = esc(short(optLabel(V.grades, d.grade))) + (d.polish != null ? ` <span class="dim">${fx(d.polish, 0)} %</span>` : "");
          return `<tr data-go="${r.kind === "batch" ? `#sensory/batch/${r.id}` : `#sensory/${r.id}`}">
          <td class="nm"><b>${esc(r.name)}</b>${(d.traits || []).length ? `<div class="dim small">${esc(d.traits.map(k => short(optLabel(V.traits, k))).join(" · "))}</div>` : ""}
            <div class="narrowonly small">${[who, grade.trim()].filter(Boolean).join(" · ")}</div></td>
          <td class="nm wide">${who || "–"}</td><td class="wide">${grade || "–"}</td>
          <td>${r.n}</td><td class="wide">${r.last ? fmtDate(r.last).slice(0, 10) : "–"}</td><td>${r.rating == null ? "–" : fx(r.rating, 1)}</td>
          <td>${esc(ssi(r.ssi))}</td>
          <td class="nm wide">${r.aromas.filter(([k]) => !bad.has(k)).slice(0, 4).map(([k]) => esc(N[k] || k)).join(", ")}</td>
          <td class="wide ${r.faults.length ? "warnc" : ""}">${r.faults.length || ""}</td></tr>`; }).join("")}</tbody>
      </table></div>`
        : `<p class="hint">${D.rows.length ? "Nothing matches the filter." : "No sakes yet. Add a sake you bought or were given (+ Sake), "
          + "or taste one of your batches (the batch → Product analysis → + Tasting)."}</p>`;
      $("snRows").querySelectorAll("tr[data-go]").forEach(tr => tr.onclick = () => { location.hash = tr.dataset.go; });
    };
    rows();
    vs.querySelectorAll("button[data-go]").forEach(b => b.onclick = () => { location.hash = b.dataset.go; });
    vs.querySelectorAll("[data-src]").forEach(b => b.onclick = () => {
      filter.src = b.dataset.src;
      vs.querySelectorAll("[data-src]").forEach(x => x.classList.toggle("on", x === b));
      rows();
    });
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
    const D = await api("GET", "/api/sensory");
    vs.innerHTML = `<section class="card"><div class="card-head"><div class="htitle">${back}<h2>New sake</h2></div></div>
      <p class="hint">A sake not brewed here: bought, given, tasted out. What the label says; everything but the name may stay empty.</p>
      <div id="snForm"></div></section>`;
    sakeForm($("snForm"), D.vocab, D.currency, { data: {} }, async body => {
      const r = await api("POST", "/api/sensory/sakes", body);
      location.hash = `#sensory/${r.sake.id}`;
    }, () => { location.hash = "#sensory"; });
  }

  // ───────── a sake with its tastings
  async function sakeView(sid) {
    let D = await api("GET", `/api/sensory/sakes/${sid}`);
    const reload = async () => { D = await api("GET", `/api/sensory/sakes/${sid}`); render(); };
    const io = {
      save: (body, id) => id == null ? api("POST", `/api/sensory/sakes/${sid}/tastings`, body)
        : api("PUT", `/api/sensory/sakes/${sid}/tastings/${id}`, body),
      del: id => api("DELETE", `/api/sensory/sakes/${sid}/tastings/${id}`) };
    function render() {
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
          <div class="headbtns"><button id="snEdit">Edit</button><button id="snDel" class="stop">Delete</button></div></div>
        <div class="bhead"><div class="ivname">${esc(s.name)}</div></div>
        <div id="snBody">${info.length ? `<dl class="ivinfo">${info.map(([k, x]) => `<dt>${k}</dt><dd>${x}</dd>`).join("")}</dl>`
          : '<p class="hint">No label values yet (Edit).</p>'}
          ${s.note ? `<p class="hint">${esc(s.note)}</p>` : ""}</div>
      </section>
      <div id="snTaste"></div>`;
      $("snEdit").onclick = () => sakeForm($("snBody"), V, D.currency, s, async body => {
        D = await api("PUT", `/api/sensory/sakes/${sid}`, body); render();
      }, render);
      $("snDel").onclick = async () => {
        if (!confirm(`Delete “${s.name}”? Its tastings are hidden with it (the change log keeps both).`)) return;
        try { await api("DELETE", `/api/sensory/sakes/${sid}`); location.hash = "#sensory"; } catch (e) { fail(e); }
      };
      TK.card($("snTaste"), D.tastings, io, reload);
    }
    render();
  }

  // ───────── an own batch with its tastings (batch events)
  async function batchView(bid) {
    let D = await api("GET", `/api/sensory/batches/${bid}`);
    const reload = async () => { D = await api("GET", `/api/sensory/batches/${bid}`); render(); };
    const io = {
      save: (body, id) => id == null ? api("POST", `/api/batches/${bid}/events`, body) : api("PUT", `/api/batches/${bid}/events/${id}`, body),
      del: id => api("DELETE", `/api/batches/${bid}/events/${id}`) };
    function render() {
      const b = D.batch, a = D.analysis;
      const vals = [a.abv != null && `${fx(a.abv, 1)} % vol`, a.smv != null && `SMV ${sgn(a.smv)}`, a.acidity != null && `acidity ${fx(a.acidity, 1)}`,
        a.amino != null && `amino ${fx(a.amino, 1)}`, a.ph != null && `pH ${fx(a.ph, 2)}`].filter(Boolean);
      vs.innerHTML = `<section class="card">
        <div class="card-head"><div class="htitle">${back}</div>
          <div class="headbtns"><button data-go="#batches/${bid}/product">🍶 Open the batch</button></div></div>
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

  document.addEventListener("viewshown", e => {
    if (e.detail.view !== "sensory") return;
    const s = e.detail.sub;
    (s[0] === "new" ? newView() : s[0] === "batch" && /^\d+$/.test(s[1] || "") ? batchView(+s[1])
      : /^\d+$/.test(s[0] || "") ? sakeView(+s[0]) : listView()).catch(fail);
  });
})();
