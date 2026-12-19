"use strict";
// Change log (changelog.py): System → Change log for admins (data changes and all actions, filters,
// Excel / CSV), and window.CHG.history(box, batch id) for the History box of a batch page.
(() => {
  const el = id => document.getElementById(id);
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  const pad = n => String(n).padStart(2, "0");
  const when = ts => { if (!ts) return "–"; const d = new Date(ts * 1000);
    return `${pad(d.getDate())}.${pad(d.getMonth() + 1)}.${d.getFullYear()} ${pad(d.getHours())}:${pad(d.getMinutes())}`; };
  const J = async url => {
    const r = await fetch(url);
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.error || "HTTP " + r.status);
    return d;
  };
  const ME = window.ME || {};
  const cap = s => s ? s[0].toUpperCase() + s.slice(1) : "";
  const field = f => f.startsWith("data.") ? f.slice(5) : f;          // the values of an entry: data.brix → brix
  const AREAS = [["", "All areas"], ["batches", "Batches"], ["recipes", "Templates & references"], ["water", "Water"],
                 ["inventory", "Inventory"], ["sensory", "Sensory"], ["lab", "Lab"], ["settings", "Settings"], ["users", "Users"]];

  // one change: "field: old → new"
  const chg = c => `<span class="hf">${esc(field(c.field))}</span> ${c.old !== "" ? `<span class="hold">${esc(c.old)}</span> → ` : ""}`
    + `<span class="hnew">${c.new !== "" ? esc(c.new) : "–"}</span>`;
  const chgList = (cs, max) => !cs.length ? "" : cs.slice(0, max).map(chg).join("<br>")
    + (cs.length > max ? `<br><span class="dim">+ ${cs.length - max} more (Excel export)</span>` : "");
  const head = r => `${cap(r.what)} ${r.action_label}`;
  const who = w => w ? esc(w) : '<span class="dim" title="before the accounts">–</span>';

  // ── the History box of a batch: every change of the batch, its entries, lab records and product lots
  async function history(box, bid) {
    let rows = [], more = false;
    const LIMIT = 50;
    const render = () => {
      box.innerHTML = !rows.length ? '<p class="hint">No changes logged.</p>'
        : `<ul class="histlist">${rows.map(r => `<li class="act-${r.action}">
            <div class="hhead"><span class="hwhen">${when(r.ts)}</span> <span class="hwho">${who(r.who)}</span>
              <b>${esc(head(r))}</b>${r.table !== "batches" && r.table !== "batch_events" && r.label ? ` <span class="dim">${esc(r.label)}</span>` : ""}</div>
            ${r.changes.length ? `<div class="hchg">${chgList(r.changes, 5)}</div>` : ""}</li>`).join("")}</ul>
          ${more ? '<button class="mini" data-hmore>Older …</button>' : ""}
          ${ME.role === "admin" ? `<p class="hint">All of it, with filters and export: System → Change log.</p>` : ""}`;
      const b = box.querySelector("[data-hmore]");
      if (b) b.onclick = () => load(rows[rows.length - 1].id);
    };
    const load = async before => {
      try {
        const got = await J(`/api/batches/${bid}/history?limit=${LIMIT}${before ? "&before=" + before : ""}`);
        rows = rows.concat(got); more = got.length === LIMIT; render();
      } catch (e) { box.innerHTML = `<p class="hint">${esc(e.message)}</p>`; }
    };
    box.innerHTML = '<p class="hint">loading …</p>';
    await load();
  }

  // ── System → Change log
  const F = { mode: "data", who: "", from: "", to: "", area: "", q: "" };
  let rows = [], more = false, users = null;
  const LIMIT = 200;
  const HELP = "Data changes: every record added, changed or deleted, with the old and the new values (audit log). "
    + "All actions: every request that changed or tried to change something (also refused ones), logins and backup "
    + "downloads, with the request (passwords and keys left out). Entries are never changed or deleted; records from "
    + "before the accounts have no name (–). Excel / CSV: what the filters show, one row per changed field.";
  const day = s => s ? new Date(s + "T00:00:00").getTime() / 1000 : null;
  const params = () => {
    const p = new URLSearchParams();
    if (F.who) p.set("who", F.who);
    if (F.from) p.set("since", day(F.from));
    if (F.to) p.set("until", day(F.to) + 86400);
    if (F.q) p.set("q", F.q);
    if (F.mode === "data" && F.area) p.set("area", F.area);
    return p;
  };
  const base = () => F.mode === "data" ? "/api/changes" : "/api/activity";

  const dataRow = r => `<tr class="act-${r.action}"><td class="nm">${when(r.ts)}</td><td class="nm">${who(r.who)}</td>
    <td class="nm"><span class="dim">${esc(r.area_label)}</span> · ${esc(cap(r.what))}
      ${r.label ? `<div><b>${esc(r.label)}</b>${r.batch && r.table !== "batches" ? ` <span class="dim">${esc(r.batch)}</span>` : ""}</div>` : ""}</td>
    <td><span class="pill act">${esc(r.action_label)}</span></td>
    <td class="chgcell">${chgList(r.changes, 6)}</td></tr>`;
  const reqText = r => {
    if (r.action) return `<b>${esc(r.action)}</b>${r.detail ? ` <span class="dim">${esc(JSON.stringify(r.detail).slice(0, 200))}</span>` : ""}`;
    const body = r.detail && (r.detail.body || r.detail.args);
    return `<span class="dim">${esc(r.method)}</span> ${esc(r.path)}${body ? `<div class="dim reqbody">${esc(JSON.stringify(body).slice(0, 240))}</div>` : ""}`;
  };
  const actRow = r => `<tr><td class="nm">${when(r.ts)}</td><td class="nm">${who(r.who)}${r.via === "token" ? ' <span class="dim">token</span>' : ""}</td>
    <td class="chgcell">${reqText(r)}</td>
    <td class="nm${r.status >= 400 ? " bad" : ""}" title="${r.status >= 400 ? "refused or failed" : ""}">${r.status ?? ""}</td></tr>`;

  function render() {
    const box = el("changesCard");
    if (!box) return;
    const p = params().toString();
    const opts = [["", "Everyone"], ["-", "– (before the accounts)"],
                  ...(users || []).map(u => [u.login, `${u.name} (${u.login})${u.active ? "" : " · deactivated"}`])];
    box.innerHTML = `<section class="card">
      <div class="card-head"><div class="htitle"><h2>Change log</h2><span class="help" data-tip="${esc(HELP)}">?</span></div>
        <div class="headbtns"><a class="btnlink" href="${base()}.xlsx${p ? "?" + p : ""}">⬇ Excel</a><a class="btnlink" href="${base()}.csv${p ? "?" + p : ""}"
          title="German Excel: ; and decimal comma">⬇ CSV</a></div></div>
      <div class="ivfilter">
        <button class="chip${F.mode === "data" ? " on" : ""}" data-mode="data">Data changes</button>
        <button class="chip${F.mode === "act" ? " on" : ""}" data-mode="act">All actions</button>
      </div>
      <div class="chgfilter">
        <label>Who<select id="cgWho">${opts.map(([v, l]) => `<option value="${esc(v)}"${v === F.who ? " selected" : ""}>${esc(l)}</option>`).join("")}</select></label>
        <label>From<input type="date" id="cgFrom" value="${esc(F.from)}"></label>
        <label>To<input type="date" id="cgTo" value="${esc(F.to)}"></label>
        ${F.mode === "data" ? `<label>Area<select id="cgArea">${AREAS.map(([v, l]) => `<option value="${v}"${v === F.area ? " selected" : ""}>${l}</option>`).join("")}</select></label>` : ""}
        <label class="grow">Search<input class="txt" id="cgQ" value="${esc(F.q)}" placeholder="${F.mode === "data" ? "name, value, batch …" : "path, request …"}"></label>
      </div>
      ${!rows.length ? '<p class="hint">Nothing logged for these filters.</p>'
        : `<div class="tablewrap"><table class="list changes">
          <thead><tr>${F.mode === "data" ? "<th>When</th><th>Who</th><th>Record</th><th></th><th>Change</th>"
            : "<th>When</th><th>Who</th><th>Request</th><th>Status</th>"}</tr></thead>
          <tbody>${rows.map(F.mode === "data" ? dataRow : actRow).join("")}</tbody></table></div>`}
      ${more ? '<div class="btns"><button id="cgMore">Older …</button></div>' : ""}
    </section>`;
    box.querySelectorAll("[data-mode]").forEach(b => b.onclick = () => { F.mode = b.dataset.mode; reload(); });
    const set = (id, k) => { const x = el(id); if (x) x.onchange = () => { F[k] = x.value; reload(); }; };
    set("cgWho", "who"); set("cgFrom", "from"); set("cgTo", "to"); set("cgArea", "area");
    let t = null;
    el("cgQ").oninput = () => { clearTimeout(t); t = setTimeout(() => { F.q = el("cgQ").value.trim(); reload(true); }, 400); };
    if (el("cgMore")) el("cgMore").onclick = () => fetchRows(rows[rows.length - 1].id);
  }

  async function fetchRows(before) {
    const p = params();
    p.set("limit", LIMIT);
    if (before) p.set("before", before);
    try {
      const got = await J(`${base()}?${p}`);
      rows = before ? rows.concat(got) : got;
      more = got.length === LIMIT;
    } catch (e) { rows = []; more = false; }
    render();
  }
  async function reload(keepFocus) {
    await fetchRows();
    if (keepFocus && el("cgQ")) { const q = el("cgQ"); q.focus(); q.setSelectionRange(q.value.length, q.value.length); }
  }

  document.addEventListener("viewshown", async e => {
    const box = el("changesCard");
    if (e.detail.view !== "system" || ME.role !== "admin") { if (box) box.innerHTML = ""; return; }
    if (users === null) users = ME.accounts ? await J("/api/users").catch(() => []) : [];
    reload();
  });

  window.CHG = { history };
})();
