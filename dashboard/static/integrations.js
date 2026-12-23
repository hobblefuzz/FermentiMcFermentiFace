"use strict";
// Integrations (integrations.py): MQTT / Home Assistant, InfluxDB, Grafana, Prometheus, calendar. System page.
(() => {
  const el = id => document.getElementById(id);
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  const pad = n => String(n).padStart(2, "0");
  const when = ts => { if (!ts) return "–"; const d = new Date(ts * 1000); return `${pad(d.getDate())}.${pad(d.getMonth() + 1)}. ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`; };
  const J = async (method, url, body) => {
    const r = await fetch(url, { method, headers: body ? { "Content-Type": "application/json" } : {}, body: body ? JSON.stringify(body) : undefined });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.error || "HTTP " + r.status);
    return d;
  };
  let D = null, protect = false, timer = null;

  const HELP = "Hands the dashboard's values to other systems. MQTT and InfluxDB: the dashboard sends every 30 s "
    + "(batch values every 5 min) while switched on. Grafana, Prometheus and the calendar fetch from the dashboard: "
    + "nothing to switch on here. When the dashboard is protected they need a read token (Accounts & access). "
    + "Not tested against real systems yet: please report problems.";

  const val = id => el(id).value.trim();
  const chk = id => el(id).checked;

  function stateLine(s, unit) {
    if (!s || s.ok == null) return '<div class="sub">Not sent yet.</div>';
    return s.ok ? `<div class="sub ok">✓ sent ${when(s.last)} · ${s.sent} ${unit} since the dashboard started</div>`
      : `<div class="sub bad">✕ ${esc(s.error)} (${when(s.last)})</div>`;
  }

  function histLine(h) {
    if (!h) return "";
    if (h.running) return `<div class="sub">Sending the history … ${h.sent} lines</div>`;
    return h.error ? `<div class="sub bad">✕ History: ${esc(h.error)} (${h.sent} lines sent)</div>`
      : `<div class="sub ok">✓ History sent: ${h.sent} lines (${when(h.done)})</div>`;
  }

  const secret = (id, label, set) => `<label>${label}<input type="password" id="${id}" class="txt" autocomplete="new-password"
    placeholder="${set ? "•••••• (unchanged)" : ""}"></label>`;

  function mqttBox(m, s) {
    return `<div class="mgroup"><h3>MQTT · Home Assistant</h3>
      <label class="chk"><input type="checkbox" id="mqOn"${m.on ? " checked" : ""}> Send to an MQTT broker</label>
      <label>Broker (address)<input id="mqHost" class="txt" value="${esc(m.host)}" placeholder="homeassistant.local"></label>
      <label>Port<input type="number" id="mqPort" value="${m.port}" min="1" max="65535"></label>
      <label class="chk"><input type="checkbox" id="mqTls"${m.tls ? " checked" : ""}> TLS (usually port 8883)</label>
      <label>User<input id="mqUser" class="txt" value="${esc(m.user)}" autocomplete="off"></label>
      ${secret("mqPw", "Password", m.password_set)}
      <label>Topic prefix<input id="mqPrefix" class="txt" value="${esc(m.prefix)}"></label>
      <label class="chk"><input type="checkbox" id="mqDisc"${m.discovery ? " checked" : ""}> Home Assistant discovery</label>
      <label>Discovery prefix<input id="mqDp" class="txt" value="${esc(m.discovery_prefix)}"></label>
      ${m.on ? stateLine(s, "messages") : ""}
      <div class="btns"><button id="mqSave">Save</button>${m.on ? '<button id="mqSend">Send now</button>' : ""}</div>
      <div class="sub">Home Assistant: the Mosquitto broker add-on and the MQTT integration. The fermenter, each tracker
        and each running batch then appear as devices; a finished batch is removed.
        Topics: <code>${esc(m.prefix)}/fermenter/state</code>, <code>…/tracker/&lt;id&gt;/state</code>,
        <code>…/batch/&lt;id&gt;/state</code> (JSON).</div>
    </div>`;
  }

  function influxBox(x, s) {
    const v1 = +x.version === 1;
    return `<div class="mgroup"><h3>InfluxDB</h3>
      <label class="chk"><input type="checkbox" id="ixOn"${x.on ? " checked" : ""}> Send to InfluxDB</label>
      <label>URL<input id="ixUrl" class="txt" value="${esc(x.url)}" placeholder="http://192.168.1.20:8086"></label>
      <label>Version<select id="ixVer"><option value="2"${v1 ? "" : " selected"}>2.x / 3.x (token)</option>
        <option value="1"${v1 ? " selected" : ""}>1.x (user, password)</option></select></label>
      ${v1 ? `<label>Database<input id="ixDb" class="txt" value="${esc(x.database)}"></label>
        <label>User<input id="ixUser" class="txt" value="${esc(x.user)}" autocomplete="off"></label>
        ${secret("ixPw", "Password", x.password_set)}`
      : `<label>Organization<input id="ixOrg" class="txt" value="${esc(x.org)}"></label>
        <label>Bucket (3.x: database)<input id="ixBucket" class="txt" value="${esc(x.bucket)}"></label>
        ${secret("ixTok", "Token", x.token_set)}`}
      ${x.on ? stateLine(s, "lines") + histLine(s.history) : ""}
      <div class="btns"><button id="ixSave">Save</button>${x.on ? '<button id="ixSend">Send now</button><button id="ixHist">Send history …</button>' : ""}</div>
      <div class="sub">Measurements <code>fermenter</code>, <code>tracker</code> (every logged row),
        <code>moromi</code> (the evaluated measurements), <code>batch</code> (day, forecast, tasks).
        At the start the last 6 h are sent again; older data with <i>Send history</i>.</div>
    </div>`;
  }

  function pullBox() {
    const o = location.origin, tok = protect ? "?token=fmc_…" : "";
    const scrape = `scrape_configs:\n  - job_name: fermenti\n    scrape_interval: 30s\n    static_configs:\n      - targets: ["${location.host}"]`
      + (protect ? `\n    authorization:\n      credentials: fmc_…   # a read token` : "");
    return `<div class="mgroups">
      <div class="mgroup"><h3>Grafana</h3>
        <ol class="steps">
          <li>Install the plugin <i>Infinity</i> and add an Infinity data source${protect
            ? `: authentication <i>Bearer token</i> with a read token, allowed host <code>${esc(o)}</code>` : ""}.</li>
          <li>Dashboards → New → Import: this file, pick the Infinity data source.</li>
        </ol>
        <div class="btns"><a class="btnlink" href="/api/integrations/grafana.json" download>${ico("save")} Grafana dashboard</a></div>
        <div class="sub">Fermenter, tracker, Baumé / ABV and ΔBé, straight from this dashboard. With InfluxDB or
          Prometheus, Grafana can read those instead.</div>
      </div>
      <div class="mgroup"><h3>Prometheus</h3>
        <p class="hint"><code>${esc(o)}/metrics</code></p>
        <pre class="yaml">${esc(scrape)}</pre>
        <div class="btns"><button id="inCopyScrape">Copy</button></div>
      </div>
      <div class="mgroup"><h3>Calendar</h3>
        <p class="hint">Open tasks of all running batches:</p>
        <pre id="inIcs">${esc(o + "/api/schedule.ics" + tok)}</pre>
        <div class="btns"><button id="inCopyIcs">Copy</button></div>
        <div class="sub">Home Assistant: integration <i>Remote calendar</i>. Apple Calendar: File → New calendar
          subscription. ${protect ? "Replace <code>fmc_…</code> by a read token." : ""}
          Google Calendar cannot reach an address in the home network.</div>
      </div>
    </div>`;
  }

  function render() {
    const S = D.settings;
    el("intCard").innerHTML = `<section class="card">
      <div class="card-head"><div class="htitle"><h2>Integrations</h2><span class="help" data-tip="${esc(HELP)}">?</span></div></div>
      <h3 class="subhead">The dashboard sends</h3>
      <div class="mgroups">${mqttBox(S.mqtt, D.state.mqtt)}${influxBox(S.influx, D.state.influx)}</div>
      <h3 class="subhead">The other side fetches</h3>
      ${pullBox()}
      <p class="hint">Not tested against real Home Assistant, InfluxDB, Grafana or Prometheus installations yet –
        problems and suggestions are welcome as a GitHub issue.</p>
    </section>`;
    wire();
  }

  async function put(body, btn) {
    try { D = await J("PUT", "/api/integrations", body); render(); if (btn && el(btn)) flash(el(btn)); }
    catch (e) { alert(e.message); }
  }

  function copy(btn, text) {
    navigator.clipboard.writeText(text).then(() => { btn.textContent = "✓ copied"; })
      .catch(() => alert(text));                       // http: no clipboard API
  }

  function wire() {
    el("mqSave").onclick = () => {
      const m = { on: chk("mqOn"), host: val("mqHost"), port: val("mqPort"), tls: chk("mqTls"), user: val("mqUser"),
                  prefix: val("mqPrefix"), discovery: chk("mqDisc"), discovery_prefix: val("mqDp") };
      if (el("mqPw").value) m.password = el("mqPw").value;
      put({ mqtt: m }, "mqSave");
    };
    el("ixSave").onclick = () => {
      const x = { on: chk("ixOn"), url: val("ixUrl"), version: +el("ixVer").value };
      if (el("ixDb")) Object.assign(x, { database: val("ixDb"), user: val("ixUser") });
      if (el("ixOrg")) Object.assign(x, { org: val("ixOrg"), bucket: val("ixBucket") });
      if (el("ixPw") && el("ixPw").value) x.password = el("ixPw").value;
      if (el("ixTok") && el("ixTok").value) x.token = el("ixTok").value;
      put({ influx: x }, "ixSave");
    };
    el("ixVer").onchange = () => { D.settings.influx.version = +el("ixVer").value; render(); };
    const send = kind => async () => {
      const b = el(kind === "mqtt" ? "mqSend" : "ixSend");
      b.disabled = true; b.textContent = "Sending …";
      try { D = await J("POST", `/api/integrations/${kind}/send`); } catch (e) { alert(e.message); }
      render();
    };
    if (el("mqSend")) el("mqSend").onclick = send("mqtt");
    if (el("ixSend")) el("ixSend").onclick = send("influx");
    if (el("ixHist")) el("ixHist").onclick = async () => {
      if (!confirm("Send everything stored (fermenter log, trackers, measurements of all batches) to InfluxDB? "
        + "This can take a while; points already there are overwritten with the same values.")) return;
      try { D = await J("POST", "/api/integrations/influx/history"); render(); poll(); } catch (e) { alert(e.message); }
    };
    el("inCopyScrape").onclick = e => copy(e.target, el("inCopyScrape").parentElement.previousElementSibling.textContent);
    el("inCopyIcs").onclick = e => copy(e.target, el("inIcs").textContent);
  }

  function poll() {                                    // while the history is being sent
    clearTimeout(timer);
    const h = D.state.influx.history;
    if (!h || !h.running) return;
    timer = setTimeout(async () => {
      if (!document.getElementById("intCard").offsetParent) return;
      try { D = await J("GET", "/api/integrations"); render(); } catch (e) { /* next time */ }
      poll();
    }, 2000);
  }

  async function load() {
    D = await J("GET", "/api/integrations");
    protect = !!(await J("GET", "/api/auth/status")).protect;
  }

  document.addEventListener("viewshown", e => {
    if (e.detail.view === "system") load().then(() => { render(); poll(); }).catch(() => {});
  });
})();
