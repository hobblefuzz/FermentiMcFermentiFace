"use strict";
// Users (accounts.py): the accounts and their rights; admins only (System page).
(() => {
  const el = id => document.getElementById(id);
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  const pad = n => String(n).padStart(2, "0");
  const when = ts => { if (!ts) return "–"; const d = new Date(ts * 1000); return `${pad(d.getDate())}.${pad(d.getMonth() + 1)}.${d.getFullYear()} ${pad(d.getHours())}:${pad(d.getMinutes())}`; };
  const J = async (method, url, body) => {
    const r = await fetch(url, { method, headers: body ? { "Content-Type": "application/json" } : {}, body: body ? JSON.stringify(body) : undefined });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.error || "HTTP " + r.status);
    return d;
  };
  const ME = window.ME || {};
  const ROLES = [["read", "read only"], ["document", "read & document"], ["write", "read & write"], ["admin", "admin"]];
  const HELP = "Accounts are never deleted, only deactivated: their name stays in the change log. "
    + "A new password or deactivating logs the account out everywhere and stops its tokens; "
    + "a new role applies at once.";
  let U = [], pwFor = null;

  const roleSel = (u) => `<select data-role="${esc(u.id)}"${u.active ? "" : " disabled"}>${ROLES.map(([k, l]) =>
    `<option value="${k}"${u.role === k ? " selected" : ""}>${l}</option>`).join("")}</select>`;

  function render() {
    const box = el("usersCard");
    if (!box) return;
    box.innerHTML = `<section class="card">
      <div class="card-head"><div class="htitle"><h2>Users</h2><span class="help" data-tip="${esc(HELP)}">?</span></div></div>
      <ul class="rolehelp">
        <li><b>read only</b>: sees everything, changes nothing but the own password.</li>
        <li><b>read &amp; document</b>: also records measurements, analyses, notes, logged additions and steps, tasks done,
          tastings, lab records and timers; changes and deletes only its own entries. Does not start, change or finish
          batches, plans, schedules, inventory or devices.</li>
        <li><b>read &amp; write</b>: everything in brewing, inventory, sensory and the devices.</li>
        <li><b>admin</b>: also the users and the system settings (backup, integrations, Home Assistant, push, power).</li>
      </ul>
      <div class="tablewrap"><table class="list users">
        <thead><tr><th>Name · login</th><th>Rights</th><th class="wide">Last login</th><th class="wide">Created</th><th></th></tr></thead>
        <tbody>${U.map(u => `<tr class="${u.active ? "" : "inactive"}">
          <td class="nm"><input class="txt" data-name="${esc(u.id)}" value="${esc(u.name)}" aria-label="Name shown">
            <div class="uslg"><code>${esc(u.login)}</code>${u.login === ME.login ? " (you)" : ""}</div></td>
          <td>${roleSel(u)}</td>
          <td class="wide">${when(u.last_login)}</td>
          <td class="wide">${when(u.created)}${u.created_by && u.created_by !== u.login ? ` <span class="dim">by ${esc(u.created_by)}</span>` : ""}</td>
          <td><div class="usbtns">${u.active ? `<button data-pw="${esc(u.id)}">New password</button>
            ${u.login === ME.login ? "" : `<button class="stop" data-off="${esc(u.id)}">Deactivate</button>`}`
            : `<span class="dim">deactivated</span> <button data-on="${esc(u.id)}">Activate</button>`}</div></td></tr>
          ${pwFor === String(u.id) ? `<tr><td colspan="5"><div class="pwrow">New password for ${esc(u.name)}:
            <input type="password" id="usPw" class="txt" autocomplete="new-password" placeholder="at least 8 characters">
            <button id="usPwSave" class="go">Set</button><button id="usPwCancel">Cancel</button>
            <span class="dim">Tell it to ${esc(u.name)} in person; it is not shown again.</span></div></td></tr>` : ""}`).join("")}
        </tbody></table></div>
      <h3 class="subhead">New account</h3>
      <div class="proflib">
        <input id="usLg" class="txt" placeholder="Login, e.g. ben" autocapitalize="none" spellcheck="false" size="12">
        <input id="usNm" class="txt" placeholder="Name shown" size="14">
        <select id="usRole">${ROLES.map(([k, l]) => `<option value="${k}"${k === "document" ? " selected" : ""}>${l}</option>`).join("")}</select>
        <input type="password" id="usNew" class="txt" placeholder="Password" autocomplete="new-password" size="12">
        <button id="usAdd">+ Add</button>
      </div>
      <p class="hint">Login: 2–32 characters, a–z, 0–9, dot, dash, underscore; it cannot be changed later.</p>
    </section>`;
    wire();
  }

  async function put(id, body) {
    try { await J("PUT", "/api/users/" + id, body); } catch (e) { alert(e.message); }
    await load();
    render();
  }

  function wire() {
    const box = el("usersCard");
    box.querySelectorAll("[data-role]").forEach(s => s.onchange = () => put(s.dataset.role, { role: s.value }));
    box.querySelectorAll("[data-name]").forEach(i => i.onchange = () => put(i.dataset.name, { name: i.value }));
    box.querySelectorAll("[data-pw]").forEach(b => b.onclick = () => { pwFor = b.dataset.pw; render(); el("usPw").focus(); });
    box.querySelectorAll("[data-off]").forEach(b => b.onclick = () => {
      const u = U.find(x => String(x.id) === b.dataset.off);
      if (confirm(`Deactivate ${u.name}? The account is logged out everywhere and its tokens stop working. `
        + "Its name stays in the change log; you can activate it again.")) put(u.id, { active: false });
    });
    box.querySelectorAll("[data-on]").forEach(b => b.onclick = () => put(b.dataset.on, { active: true }));
    if (el("usPwSave")) {
      el("usPwSave").onclick = async () => {
        try { await J("PUT", "/api/users/" + pwFor, { password: el("usPw").value }); pwFor = null; await load(); render(); }
        catch (e) { alert(e.message); }
      };
      el("usPwCancel").onclick = () => { pwFor = null; render(); };
    }
    el("usAdd").onclick = async () => {
      try {
        await J("POST", "/api/users", { login: el("usLg").value, name: el("usNm").value, role: el("usRole").value,
          password: el("usNew").value });
        await load();
        render();
      } catch (e) { alert(e.message); }
    };
  }

  async function load() { U = await J("GET", "/api/users"); }

  document.addEventListener("viewshown", e => {
    if (e.detail.view !== "system" || ME.role !== "admin" || !ME.accounts) {
      if (el("usersCard")) el("usersCard").innerHTML = "";
      return;
    }
    load().then(render).catch(() => {});
  });
})();
