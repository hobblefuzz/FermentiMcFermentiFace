"use strict";
// API & access (auth.py): password, protection, API tokens, MCP set-up. System page.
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

  const HELP = "Tokens let other programs use the dashboard: Home Assistant, Grafana, scripts, and Claude (MCP). "
    + "Read tokens may only read; write tokens may also enter measurements, notes and the like. A token "
    + "is shown once when it is created; delete it to revoke it. Protect the dashboard: then every request needs a "
    + "token or, in the browser, the password. The ESP32 and the tracker nodes keep working without one.";

  const MCPB = "/api/mcp/fermentimcfermentiface.mcpb";
  const codeLine = tok => `claude mcp add --scope user --transport http fermenter ${location.origin}/mcp `
    + `--header "Authorization: Bearer ${tok}"`;

  function tokenBox(tok) {
    return `<div class="tokbox">
      <p><b>Token "${esc(fresh.name)}" (${fresh.scope === "write" ? "read + write" : "read"})</b> – copy it now, it is not shown again:</p>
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
            <li>Create a token above: <i>read</i>, or <i>read + write</i> to let Claude log measurements and notes.</li>
            <li>Download the extension and open the file: Claude shows an install dialog.</li>
            <li>Paste the token there, install. Nothing else to set up.</li>
          </ol>
          <div class="btns"><a class="btnlink" href="${MCPB}" download>⬇ Claude Desktop extension</a></div>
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

  function render() {
    const box = el("accessCard");
    box.innerHTML = `<section class="card">
      <div class="card-head"><div class="htitle"><h2>API &amp; access</h2><span class="help" data-tip="${esc(HELP)}">?</span></div>
        <div class="headbtns"><a class="btnlink" href="/api/docs" target="_blank">API description</a></div></div>
      <div class="mgroups">
        <div class="mgroup"><h3>Protection</h3>
          <label class="chk"><input type="checkbox" id="acProtect"${S.protect ? " checked" : ""}${S.password_set ? "" : " disabled"}>
            Protect the dashboard</label>
          <div class="sub">${S.protect ? "On: requests need a token or the login." : "Off: open to everyone in the network (as before)."}
            ${S.password_set ? "" : " Set a password first."}</div>
          ${S.logged_in ? '<div class="btns"><button id="acLogout">Log out</button></div>' : ""}
        </div>
        <div class="mgroup"><h3>${S.password_set ? "Change the password" : "Dashboard password"}</h3>
          ${S.password_set ? '<label>Current<input type="password" id="acCur" class="txt" autocomplete="current-password"></label>' : ""}
          <label>New (at least 8 characters)<input type="password" id="acNew" class="txt" autocomplete="new-password"></label>
          <label>Repeat<input type="password" id="acNew2" class="txt" autocomplete="new-password"></label>
          <div class="btns"><button id="acPw">Save password</button></div>
        </div>
      </div>
      <h3 class="subhead">API tokens</h3>
      ${fresh ? tokenBox(fresh.token) : ""}
      ${T.length ? `<div class="tablewrap"><table class="list">
        <thead><tr><th>Name</th><th>Scope</th><th>Token</th><th>Created</th><th>Last used</th><th></th></tr></thead>
        <tbody>${T.map(t => `<tr><td class="nm">${esc(t.name)}</td><td>${t.scope}</td><td><code>${esc(t.prefix)}…</code></td>
          <td>${when(t.created)}</td><td>${when(t.last_used)}</td>
          <td><button class="stop" data-del="${esc(t.id)}">Delete</button></td></tr>`).join("")}</tbody>
      </table></div>` : '<p class="hint">No tokens yet.</p>'}
      <div class="proflib"><input id="acName" class="txt" placeholder="Name, e.g. Claude or Home Assistant">
        <select id="acScope"><option value="read">read</option><option value="write">read + write</option></select>
        <button id="acNewTok">+ New token</button></div>
      ${claudeBox()}
    </section>`;
    wire();
  }

  function wire() {
    el("acProtect").onchange = async () => {
      const on = el("acProtect").checked;
      if (on && !confirm("Protect the dashboard? Browsers then need the password, programs a token. "
        + "The ESP32 and the tracker nodes keep working.")) { el("acProtect").checked = false; return; }
      try { S = await J("PUT", "/api/auth/settings", { protect: on }); render(); }
      catch (e) { alert(e.message); el("acProtect").checked = !on; }
    };
    if (el("acLogout")) el("acLogout").onclick = async () => { await J("POST", "/api/auth/logout"); location.reload(); };
    el("acPw").onclick = async () => {
      if (el("acNew").value !== el("acNew2").value) { alert("The two new passwords differ."); return; }
      try {
        await J("PUT", "/api/auth/password", { current: el("acCur") ? el("acCur").value : "", new: el("acNew").value });
        await load(); render(); flash(el("acPw"));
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
