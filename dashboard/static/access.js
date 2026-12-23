"use strict";
// Account & access (auth.py): setting up accounts, one's own account and password, API tokens, MCP set-up.
// System page; the accounts of everyone: users.js.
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
  let S = null, T = [], fresh = null;                 // fresh: a token just created (shown once)
  const ME = window.ME || {};
  const RANK = { read: 0, document: 1, write: 2, admin: 3 };

  const HELP = "Accounts: everyone logs in with a name and password; every change carries the name (change log, "
    + "traceability). Tokens let other programs use the dashboard: Home Assistant, Grafana, scripts, and Claude (MCP). "
    + "A token belongs to an account and can do at most what that account may; it is shown once when it is created; "
    + "delete it to revoke it. The ESP32 and the tracker nodes keep working without a login.";
  const SCOPE = { read: "read", document: "read & document", write: "read & write", admin: "admin",
                  _old: { read: "read", write: "read + write" } };

  if (document.getElementById("logoutBtn")) document.getElementById("logoutBtn").onclick = async () => {
    try { await J("POST", "/api/auth/logout"); } finally { location.reload(); }
  };

  const MCPB = "/api/mcp/fermentimcfermentiface.mcpb";
  const codeLine = tok => `claude mcp add --scope user --transport http fermenter ${location.origin}/mcp `
    + `--header "Authorization: Bearer ${tok}"`;

  function tokenBox(tok) {
    return `<div class="tokbox">
      <p><b>Token "${esc(fresh.name)}" (${esc(scopeLabel(fresh.scope))})</b> – copy it now, it is not shown again:</p>
      <div class="tokrow"><code id="acTok">${esc(tok)}</code><button id="acCopy">Copy</button></div>
      <p class="hint">Claude Desktop: install the extension below and paste this token in its dialog.
        Claude Code: run this line in a terminal:</p>
      <pre>${esc(codeLine(tok))}</pre>
      <div class="btns"><button id="acDone">Done, hide the token</button></div>
    </div>`;
  }

  function claudeBox() {
    return `<h3 class="subhead">Connect Claude</h3>
      <div class="mgroups">
        <div class="mgroup"><h3>Claude Desktop (Mac, Windows)</h3>
          <ol class="steps">
            <li>Create a token above: <i>read</i>, or <i>read &amp; document</i> / <i>read &amp; write</i> to let Claude log measurements and notes.</li>
            <li>Download the extension and open the file: Claude shows an install dialog.</li>
            <li>Paste the token there, install. Nothing else to set up.</li>
          </ol>
          <div class="btns"><a class="btnlink" href="${MCPB}" download>${ico("save")} Claude Desktop extension</a></div>
          <div class="sub">The dashboard address <code>${esc(location.origin)}</code> is filled in; it can be changed in the dialog.</div>
        </div>
        <div class="mgroup"><h3>Claude Code</h3>
          <p class="hint">One line in a terminal (with your token):</p>
          <pre>${esc(codeLine("fmc_…"))}</pre>
          <div class="sub">Other MCP clients: <code>${esc(location.origin)}/mcp</code> (Streamable HTTP),
            header <code>Authorization: Bearer fmc_…</code>.</div>
        </div>
      </div>`;
  }

  const scopeLabel = k => S && S.accounts ? (SCOPE[k] || k) : (SCOPE._old[k] || k);

  // before accounts: set them up (and the old single password, if one is set)
  function setupBox() {
    return `<div class="mgroups">
        <div class="mgroup"><h3>Accounts: not set up</h3>
          <p class="hint">The dashboard is ${S.protect ? "protected by one shared password" : "open to everyone in the network"}.
            Set up accounts: everyone then logs in with a name and a password, and every change carries the name.
            The first account is an admin; it creates the other accounts under Users and gives them their rights.</p>
          <label>Login name<input id="acLg" class="txt" autocapitalize="none" spellcheck="false" placeholder="e.g. anna"></label>
          <label>Name shown<input id="acNm" class="txt" placeholder="e.g. Anna"></label>
          <label>Password (at least ${S.min_password} characters)<input type="password" id="acNew" class="txt" autocomplete="new-password"></label>
          <label>Repeat<input type="password" id="acNew2" class="txt" autocomplete="new-password"></label>
          <div class="btns"><button id="acSetup" class="go">Set up accounts</button></div>
          <div class="sub">Tokens made so far go to this account. Forgot a password later: an admin sets a new one;
            the admin's own on the server with <code>venv/bin/python auth.py password &lt;name&gt;</code>.</div>
        </div>
        ${S.password_set ? `<div class="mgroup"><h3>Old protection</h3>
          <label class="chk"><input type="checkbox" id="acProtect"${S.protect ? " checked" : ""}> Protect with the shared password</label>
          <div class="sub">Replaced by the accounts once they are set up.</div>
          ${S.logged_in ? '<div class="btns"><button id="acLogout">Log out</button></div>' : ""}
        </div>` : ""}
      </div>`;
  }

  // with accounts: one's own account
  function accountBox() {
    const u = S.user || {};
    return `<div class="mgroups">
        <div class="mgroup"><h3>Your account</h3>
          <dl class="ivinfo"><dt>Name</dt><dd>${esc(u.name)}</dd><dt>Login</dt><dd>${esc(u.login)}</dd>
            <dt>Rights</dt><dd>${esc(u.role_label)}</dd></dl>
          <div class="btns"><button id="acLogout">Log out</button></div>
        </div>
        <div class="mgroup"><h3>Change your password</h3>
          <label>Current<input type="password" id="acCur" class="txt" autocomplete="current-password"></label>
          <label>New (at least ${S.min_password} characters)<input type="password" id="acNew" class="txt" autocomplete="new-password"></label>
          <label>Repeat<input type="password" id="acNew2" class="txt" autocomplete="new-password"></label>
          <div class="btns"><button id="acPw">Save password</button></div>
          <div class="sub">Your other browsers are logged out; this one stays.</div>
        </div>
      </div>`;
  }

  function tokensBox() {
    const acc = S.accounts, admin = ME.role === "admin";
    const scopes = acc ? Object.keys(RANK).filter(r => RANK[r] <= RANK[ME.role]) : ["read", "write"];
    return `<h3 class="subhead">API tokens</h3>
      ${fresh ? tokenBox(fresh.token) : ""}
      ${T.length ? `<div class="tablewrap"><table class="list">
        <thead><tr><th>Name</th>${acc && admin ? "<th>Account</th>" : ""}<th>Rights</th><th>Token</th><th>Created</th><th>Last used</th><th></th></tr></thead>
        <tbody>${T.map(t => `<tr><td class="nm">${esc(t.name)}</td>${acc && admin ? `<td>${esc(t.user || "–")}</td>` : ""}
          <td>${esc(scopeLabel(t.scope))}</td><td><code>${esc(t.prefix)}…</code></td>
          <td>${when(t.created)}</td><td>${when(t.last_used)}</td>
          <td><div class="usbtns"><button class="stop" data-del="${esc(t.id)}">Delete</button></div></td></tr>`).join("")}</tbody>
      </table></div>` : '<p class="hint">No tokens yet.</p>'}
      <div class="proflib"><input id="acName" class="txt" placeholder="Name, e.g. Claude or Home Assistant">
        <select id="acScope">${scopes.map(k => `<option value="${k}">${esc(scopeLabel(k))}</option>`).join("")}</select>
        <button id="acNewTok">+ New token</button></div>`;
  }

  function render() {
    const box = el("accessCard");
    box.innerHTML = `<section class="card">
      <div class="card-head"><div class="htitle"><h2>${S.accounts ? "Account &amp; access" : "Accounts &amp; access"}</h2><span class="help" data-tip="${esc(HELP)}">?</span></div>
        <div class="headbtns"><a class="btnlink" href="/api/docs" target="_blank">API description</a></div></div>
      ${S.accounts ? accountBox() : setupBox()}
      ${tokensBox()}
      ${claudeBox()}
    </section>`;
    wire();
  }

  function wire() {
    if (el("acProtect")) el("acProtect").onchange = async () => {
      const on = el("acProtect").checked;
      try { S = await J("PUT", "/api/auth/settings", { protect: on }); render(); }
      catch (e) { alert(e.message); el("acProtect").checked = !on; }
    };
    if (el("acLogout")) el("acLogout").onclick = async () => { await J("POST", "/api/auth/logout"); location.reload(); };
    if (el("acSetup")) el("acSetup").onclick = async () => {
      if (el("acNew").value !== el("acNew2").value) { alert("The two passwords differ."); return; }
      if (!confirm("Set up accounts? From then on everyone logs in with a name and a password. "
        + "The ESP32 and the tracker nodes keep working.")) return;
      try {
        await J("POST", "/api/auth/setup", { login: el("acLg").value, name: el("acNm").value, password: el("acNew").value });
        location.reload();
      } catch (e) { alert(e.message); }
    };
    if (el("acPw")) el("acPw").onclick = async () => {
      if (el("acNew").value !== el("acNew2").value) { alert("The two new passwords differ."); return; }
      try {
        await J("PUT", "/api/auth/password", { current: el("acCur").value, new: el("acNew").value });
        ["acCur", "acNew", "acNew2"].forEach(i => { el(i).value = ""; });
        flash(el("acPw"));
      } catch (e) { alert(e.message); }
    };
    el("acNewTok").onclick = async () => {
      const name = el("acName").value.trim();
      if (!name) { el("acName").focus(); return; }
      try { fresh = await J("POST", "/api/auth/tokens", { name, scope: el("acScope").value }); await load(); render(); }
      catch (e) { alert(e.message); }
    };
    if (el("acCopy")) el("acCopy").onclick = async () => {
      try { await navigator.clipboard.writeText(fresh.token); el("acCopy").textContent = "✓ copied"; }
      catch (e) { getSelection().selectAllChildren(el("acTok")); }   // http: no clipboard API, select it instead
    };
    if (el("acDone")) el("acDone").onclick = () => { fresh = null; render(); };
    document.querySelectorAll("#accessCard [data-del]").forEach(b => b.onclick = async () => {
      const t = T.find(x => x.id === b.dataset.del);
      if (!confirm(`Delete token "${t.name}"? Programs using it lose access at once.`)) return;
      try { await J("DELETE", "/api/auth/tokens/" + t.id); await load(); render(); } catch (e) { alert(e.message); }
    });
  }

  async function load() {
    S = await J("GET", "/api/auth/status");
    T = await J("GET", "/api/auth/tokens");
  }

  document.addEventListener("viewshown", e => {
    if (e.detail.view === "system") load().then(render).catch(() => {});
    else fresh = null;                                // leaving the page forgets the new token
  });
})();
