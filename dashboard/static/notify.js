"use strict";
// Notifications (notify.py): push messages via ntfy and Home Assistant. System page.
(() => {
  const el = id => document.getElementById(id);
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  const pad = n => String(n).padStart(2, "0");
  const when = ts => { if (!ts) return "–"; const d = new Date(ts * 1000); return `${pad(d.getDate())}.${pad(d.getMonth() + 1)}. ${pad(d.getHours())}:${pad(d.getMinutes())}`; };
  const J = async (method, url, body) => {
    const r = await fetch(url, { method, headers: body ? { "Content-Type": "application/json" } : {}, body: body ? JSON.stringify(body) : undefined });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.error || "HTTP " + r.status);
    return d;
  };
  let D = null;

  const HELP = "Push messages to the phone. ntfy: the ntfy app subscribes to a topic. Home Assistant: the companion "
    + "app's notify service. Sent: a daily overview of the tasks, new warnings of a running batch and its end of "
    + "the fermentation, fermenter and tracker alarms (with \"back to normal\"), timers that run out. Messages start when a channel is "
    + "switched on: what is the case then counts as known. A message that fails is tried again for 15 minutes.";

  const val = id => el(id).value.trim();
  const chk = id => el(id).checked;

  function stateLine(s) {
    if (!s || s.ok == null) return '<div class="sub">Nothing sent yet.</div>';
    return s.ok ? `<div class="sub ok">✓ sent ${when(s.last)} · ${s.sent} since the dashboard started</div>`
      : `<div class="sub bad">✕ ${esc(s.error)} (${when(s.last)})</div>`;
  }

  const secret = (id, label, set) => `<label>${label}<input type="password" id="${id}" class="txt" autocomplete="new-password"
    placeholder="${set ? "•••••• (unchanged)" : ""}"></label>`;

  function randomTopic() {
    const a = "abcdefghijkmnpqrstuvwxyz23456789", b = new Uint8Array(20);
    crypto.getRandomValues(b);
    return "fermenti-" + Array.from(b, x => a[x % a.length]).join("");
  }

  function ntfyBox(n, s) {
    return `<div class="mgroup"><h3>ntfy</h3>
      <label class="chk"><input type="checkbox" id="ntOn"${n.on ? " checked" : ""}> Send via ntfy</label>
      <label>Server<input id="ntServer" class="txt" value="${esc(n.server)}" placeholder="https://ntfy.sh"></label>
      <label>Topic<input id="ntTopic" class="txt" value="${esc(n.topic)}" autocomplete="off"></label>
      <div class="btns"><button id="ntRandom" type="button">Random topic</button></div>
      ${secret("ntTok", "Access token (optional)", n.token_set)}
      ${n.token_set ? '<label class="chk"><input type="checkbox" id="ntTokClear"> Remove the token</label>' : ""}
      ${n.on || s.ok != null ? stateLine(s) : ""}
      <div class="btns"><button id="ntTest" type="button">Send a test</button></div>
      <div class="sub">In the ntfy app: + → subscribe to the topic (and the server, if it is your own).
        On ntfy.sh anyone who knows the topic can read it: keep the random name.</div>
    </div>`;
  }

  function haBox(h, s) {
    return `<div class="mgroup"><h3>Home Assistant</h3>
      <label class="chk"><input type="checkbox" id="haOn"${h.on ? " checked" : ""}> Send via Home Assistant</label>
      <label>URL<input id="haUrl" class="txt" value="${esc(h.url)}" placeholder="http://homeassistant.local:8123"></label>
      ${secret("haTok", "Long-lived access token", h.token_set)}
      <label>Notify service(s)<input id="haSvc" class="txt" value="${esc(h.services)}" placeholder="mobile_app_pixel_8"></label>
      ${h.on || s.ok != null ? stateLine(s) : ""}
      <div class="btns"><button id="haTest" type="button">Send a test</button></div>
      <div class="sub">Token: your profile in Home Assistant → Security → Long-lived access tokens.
        Service: Developer tools → Actions, <code>notify.mobile_app_…</code> (with or without <code>notify.</code>);
        several separated by commas.</div>
    </div>`;
  }

  function eventsBox(S) {
    const e = S.events, hours = Array.from({ length: 24 }, (_, h) =>
      `<option value="${h}"${h === +S.digest_hour ? " selected" : ""}>${pad(h)}:00</option>`).join("");
    return `<div class="mgroup"><h3>What is sent</h3>
      <label class="chk"><input type="checkbox" id="evTasks"${e.tasks ? " checked" : ""}> Tasks: daily overview</label>
      <label>at<select id="evHour">${hours}</select></label>
      <label class="chk"><input type="checkbox" id="evTimes"${e.task_times ? " checked" : ""}> Each task also at its time</label>
      <label class="chk"><input type="checkbox" id="evBatches"${e.batches ? " checked" : ""}> Batches: new warnings, end of the fermentation</label>
      <label class="chk"><input type="checkbox" id="evDevices"${e.devices ? " checked" : ""}> Devices: fermenter and tracker alarms</label>
      <label class="chk"><input type="checkbox" id="evTimers"${e.timers ? " checked" : ""}> Timers: run out (and the reminder before)</label>
      <label class="chk"><input type="checkbox" id="evInv"${e.inventory ? " checked" : ""}> Inventory: best-before, blocked lots, below minimum (daily, at the overview hour)</label>
      <div class="sub">Overview: today's open tasks of the running batches and yesterday's still open.
        Devices: chamber over-temperature, core sensor fault, fermenter offline while a profile runs; tracker
        outside its alarm limits (Tracker page), no signal while it feeds a running batch.</div>
    </div>`;
  }

  function logBox(log) {
    if (!log || !log.length) return "";
    const res = r => Object.entries(r || {}).map(([c, v]) =>
      `<span class="${v.startsWith("ok") ? "ok" : "bad"}">${c === "ha" ? "HA" : c}: ${esc(v)}</span>`).join(" · ");
    return `<details class="nlog"><summary>Last messages (${log.length})</summary>
      <table class="tbl"><tbody>${log.slice(0, 15).map(m => `<tr><td class="nowrap">${when(m.ts)}</td>
        <td><b>${esc(m.title)}</b><div class="sub pre">${esc(m.text)}</div></td><td class="sub">${res(m.result)}</td></tr>`).join("")}
      </tbody></table></details>`;
  }

  function render() {
    const S = D.settings;
    el("notifyCard").innerHTML = `<section class="card">
      <div class="card-head"><div class="htitle"><h2>Notifications</h2><span class="help" data-tip="${esc(HELP)}">?</span></div></div>
      <div class="mgroups">${ntfyBox(S.ntfy, D.state.ntfy)}${haBox(S.ha, D.state.ha)}${eventsBox(S)}</div>
      <div class="btns"><button id="nSave">Save</button></div>
      ${logBox(D.log)}
    </section>`;
    wire();
  }

  function body() {
    const n = { on: chk("ntOn"), server: val("ntServer"), topic: val("ntTopic") };
    if (el("ntTok").value) n.token = el("ntTok").value.trim();
    else if (el("ntTokClear") && chk("ntTokClear")) n.token = "";
    const h = { on: chk("haOn"), url: val("haUrl"), services: val("haSvc") };
    if (el("haTok").value) h.token = el("haTok").value.trim();
    return { ntfy: n, ha: h, digest_hour: +el("evHour").value,
             events: { tasks: chk("evTasks"), task_times: chk("evTimes"), batches: chk("evBatches"), devices: chk("evDevices"),
                       timers: chk("evTimers"), inventory: chk("evInv") } };
  }

  async function save(btn) {
    D = await J("PUT", "/api/notify", body());
    render();
    if (btn && el(btn)) flash(el(btn));
  }

  function wire() {
    el("nSave").onclick = () => save("nSave").catch(e => alert(e.message));
    el("ntRandom").onclick = () => {
      if (val("ntTopic") && !confirm("Replace the topic? Phones subscribed to the old one get nothing any more.")) return;
      el("ntTopic").value = randomTopic();
    };
    const test = (channel, id) => async () => {
      const b = el(id);
      b.disabled = true; b.textContent = "Sending …";
      try {
        D = await J("PUT", "/api/notify", body());                // test what is in the form
        D = await J("POST", "/api/notify/test", { channel });
        render(); flash(el(id));
      } catch (e) { alert(e.message); D = await J("GET", "/api/notify").catch(() => D); render(); }
    };
    el("ntTest").onclick = test("ntfy", "ntTest");
    el("haTest").onclick = test("ha", "haTest");
  }

  document.addEventListener("viewshown", e => {
    if (e.detail.view === "system") J("GET", "/api/notify").then(d => { D = d; render(); }).catch(() => {});
  });
})();
