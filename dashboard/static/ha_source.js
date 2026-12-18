"use strict";
// Home Assistant as a data source (ha_source.py): trackers and koji values from HA entities. System page.
(() => {
  const el = id => document.getElementById(id);
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  const pad = n => String(n).padStart(2, "0");
  const when = ts => { if (!ts) return "–"; const d = new Date(ts * 1000); return `${pad(d.getDate())}.${pad(d.getMonth() + 1)}. ${pad(d.getHours())}:${pad(d.getMinutes())}`; };
  const ago = ts => {
    if (!ts) return "";
    const s = Math.max(0, Date.now() / 1000 - ts);
    return s < 90 ? Math.round(s) + " s ago" : s < 5400 ? Math.round(s / 60) + " min ago" : +(s / 3600).toFixed(1) + " h ago";
  };
  const local = ts => { const d = new Date(ts * 1000); return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`; };
  const J = async (method, url, body) => {
    const r = await fetch(url, { method, headers: body ? { "Content-Type": "application/json" } : {}, body: body ? JSON.stringify(body) : undefined });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.error || "HTTP " + r.status);
    return d;
  };
  let D = null, ENT = null, hist = null, testOut = "", tok = "";   // tok: typed, not saved yet

  const HELP = "Reads sensors of Home Assistant every 60 s and logs them like the dashboard's own devices: "
    + "a tracker (temperature, optionally humidity) for the moromi temperature of a batch, or the koji values "
    + "(core, chamber, humidity) for the fermenter log while Record is on. A row when a value changes, at least every "
    + "5 min. °F is converted. A long-lived access token: Home Assistant → your profile → Security.";

  function stateLine(s) {
    if (!D.settings.on) return "";
    if (s.ok == null) return '<div class="sub">Not read yet.</div>';
    return s.ok ? `<div class="sub ok">✓ read ${when(s.last)} · ${s.rows} row${s.rows === 1 ? "" : "s"} since the dashboard started</div>`
      : `<div class="sub bad">✕ ${esc(s.error)} (${when(s.last)})</div>`;
  }

  function entLine(eid) {
    const e = (D.state.entities || {})[eid];
    if (!eid || !e) return "";
    if (e.error) return `<span class="bad">${esc(e.error)}</span>`;
    return `${esc(e.state)}${e.unit ? " " + esc(e.unit) : ""}${e.reported ? " · " + ago(e.reported) : ""}`;
  }

  const field = (label, at, v, list, ph) => `<label>${label}<input ${at} value="${esc(v)}"
    ${list ? `list="${list}"` : ""} placeholder="${esc(ph || "")}" autocomplete="off" spellcheck="false"></label>`;

  function trackerBox(t, i) {
    const st = [entLine(t.temp), entLine(t.rh)].filter(Boolean).join(" · ");
    return `<div class="hatr" data-i="${i}">
      ${field("Name (as a tracker)", 'class="txt htDev"', t.device, "", "ha-moromi")}
      ${field("Temperature entity", 'class="txt htTemp"', t.temp, "haListT", "sensor.moromi_temperature")}
      ${field("Humidity entity (optional)", 'class="txt htRh"', t.rh, "haListH", "sensor.moromi_humidity")}
      ${st ? `<div class="sub">${st}</div>` : ""}
      <div class="btns"><button data-hh="${esc(t.device)}"${t.device ? "" : " disabled"}>History …</button>
        <button class="stop" data-hdel="${i}">✕ Remove</button></div>
    </div>`;
  }

  function kojiBox(k) {
    const mapped = k.core || k.chamber || k.rh, l = D.state.koji;
    const st = [["Core", k.core], ["Chamber", k.chamber], ["Humidity", k.rh]].filter(x => x[1] && entLine(x[1]))
      .map(x => `${x[0]} ${entLine(x[1])}`).join(" · ");
    return `<div class="mgroup"><h3>Koji (instead of the fermenter)</h3>
      ${field("Core temperature entity", 'id="hkCore" class="txt"', k.core, "haListT", "sensor.koji_core")}
      ${field("Chamber temperature entity", 'id="hkCham" class="txt"', k.chamber, "haListT", "sensor.koji_chamber")}
      ${field("Humidity entity", 'id="hkRh" class="txt"', k.rh, "haListH", "sensor.koji_humidity")}
      ${k.record ? `<div class="sub ok">● Recording since ${when(k.since)}${l ? ` · last ${when(l.ts)}` : ""}</div>` : ""}
      ${st ? `<div class="sub">${st}</div>` : ""}
      <div class="btns">${k.record ? '<button id="hkStop" class="stop">■ Stop recording</button>'
        : `<button id="hkRec" class="go"${mapped && D.settings.on ? "" : " disabled"}>● Record</button>`}
        <button data-hh="koji"${mapped ? "" : " disabled"}>History …</button></div>
      <div class="sub">While it records, these values are the fermenter log (Fermenter view, koji runs, koji lots);
        the fermenter's own values are not logged meanwhile. Record for a koji run and stop afterwards.</div>
    </div>`;
  }

  function histBox() {
    if (!hist) return "";
    const now = Date.now() / 1000;
    return `<div class="mgroup hahist"><h3>History: ${esc(hist.target === "koji" ? "koji" : hist.target)}</h3>
      <label>From<input type="datetime-local" id="hhFrom" value="${local(hist.since || now - 86400)}"></label>
      <label>To<input type="datetime-local" id="hhTo" value="${local(hist.until || now)}"></label>
      <div class="btns"><button id="hhGo" class="go">Fetch</button><button id="hhCancel">Cancel</button></div>
      ${hist.out ? `<div class="sub ${hist.err ? "bad" : "ok"}">${hist.out}</div>` : ""}
      <div class="sub">From Home Assistant's recorder (it keeps 10 days by default), at most 31 days at once.
        Times that already have values are left out; nothing is stored twice.</div>
    </div>`;
  }

  function render() {
    const S = D.settings, fb = S.fallback || {};
    const opts = kind => (ENT || []).filter(e => e.kind === kind)
      .map(e => `<option value="${esc(e.id)}">${esc(e.name)}${e.state != null ? " · " + esc(e.state) + " " + esc(e.unit) : ""}</option>`).join("");
    el("haCard").innerHTML = `<section class="card">
      <div class="card-head"><div class="htitle"><h2>Home Assistant as a data source</h2>
        <span class="help" data-tip="${esc(HELP)}">?</span></div></div>
      <div class="mgroups">
        <div class="mgroup"><h3>Connection</h3>
          <label class="chk"><input type="checkbox" id="hsOn"${S.on ? " checked" : ""}> Read from Home Assistant</label>
          <label>URL<input id="hsUrl" class="txt" value="${esc(S.url)}"
            placeholder="${esc(fb.url ? "as for push: " + fb.url : "http://homeassistant.local:8123")}"></label>
          <label>Long-lived access token<input type="password" id="hsTok" class="txt" autocomplete="new-password"
            placeholder="${S.token_set ? "•••••• (unchanged)" : fb.token_set ? "empty: the one for push" : ""}"></label>
          ${stateLine(D.state)}
          <div class="btns"><button id="hsTest">Test</button><button id="haEnt">Load sensor list</button></div>
          ${testOut}
          ${ENT ? `<div class="sub">${ENT.length} temperature and humidity sensors to pick from.</div>` : ""}
        </div>
        <div class="mgroup"><h3>Trackers</h3>
          ${S.trackers.map(trackerBox).join("") || '<div class="sub">None yet.</div>'}
          <div class="btns"><button id="haAdd"${S.trackers.length >= 8 ? " disabled" : ""}>+ Tracker</button></div>
          <div class="sub">Each appears under Tracker like an own tracker (calibration offset and alarm limits there);
            a batch takes it under Batch settings → Moromi temperature.</div>
        </div>
        ${kojiBox(S.koji)}
        ${histBox()}
      </div>
      <datalist id="haListT">${opts("temp")}</datalist><datalist id="haListH">${opts("rh")}</datalist>
      <div class="btns"><button id="haSave">Save</button></div>
    </section>`;
    el("hsTok").value = tok;
    wire();
  }

  function form() {                                   // what is in the fields now
    const S = D.settings;
    tok = el("hsTok").value;
    S.on = el("hsOn").checked;
    S.url = el("hsUrl").value.trim();
    S.trackers = [...document.querySelectorAll("#haCard .hatr")].map(b => ({
      device: b.querySelector(".htDev").value.trim(), temp: b.querySelector(".htTemp").value.trim(),
      rh: b.querySelector(".htRh").value.trim() }));
    S.koji = Object.assign({}, S.koji, { core: el("hkCore").value.trim(), chamber: el("hkCham").value.trim(),
                                         rh: el("hkRh").value.trim() });
    return S;
  }

  const creds = () => Object.assign({ url: D.settings.url }, tok ? { token: tok } : {});   // typed, else saved

  async function act(fn, btn) {
    const b = btn && el(btn);
    if (b) b.disabled = true;
    try { await fn(); } catch (e) { alert(e.message); }
    render();
  }

  function wire() {
    el("haSave").onclick = () => act(async () => {
      const S = form(), body = { on: S.on, url: S.url, trackers: S.trackers,
                                 koji: { core: S.koji.core, chamber: S.koji.chamber, rh: S.koji.rh } };
      if (tok) body.token = tok;
      D = await J("PUT", "/api/ha", body);
      tok = "";
      setTimeout(refresh, 3000);                     // the first round's values
    }, "haSave");
    el("hsTest").onclick = () => act(async () => {
      form();
      try {
        const r = await J("POST", "/api/ha/test", creds());
        const lines = r.entities.map(e => `<div>${esc(e.entity)}: ${e.error ? `<span class="bad">${esc(e.error)}</span>`
          : `${esc(e.state)} ${esc(e.unit || "")}${e.value == null ? ' <span class="bad">(no number)</span>' : ""}`}</div>`).join("");
        testOut = `<div class="sub ok">✓ ${esc(r.message || "reached")}${r.version ? " · Home Assistant " + esc(r.version) : ""}</div>`
          + (lines ? `<div class="sub">${lines}</div>` : "");
      } catch (e) { testOut = `<div class="sub bad">✕ ${esc(e.message)}</div>`; }
    }, "hsTest");
    el("haEnt").onclick = () => act(async () => { form(); ENT = await J("POST", "/api/ha/entities", creds()); }, "haEnt");
    el("haAdd").onclick = () => { form().trackers.push({ device: D.settings.trackers.length ? "" : "ha-moromi", temp: "", rh: "" }); render(); };
    document.querySelectorAll("#haCard [data-hdel]").forEach(b => b.onclick = () => {
      form().trackers.splice(+b.dataset.hdel, 1); render();
    });
    document.querySelectorAll("#haCard [data-hh]").forEach(b => b.onclick = () => {
      form(); hist = { target: b.dataset.hh }; render();
      el("hhFrom").scrollIntoView({ block: "nearest" });
    });
    if (el("hkRec")) el("hkRec").onclick = () => act(async () => {
      form(); D = await J("POST", "/api/ha/koji", { record: true }); setTimeout(refresh, 3000);
    }, "hkRec");
    if (el("hkStop")) el("hkStop").onclick = () => act(async () => {
      if (!confirm("Stop recording the koji values from Home Assistant?")) return;
      form(); D = await J("POST", "/api/ha/koji", { record: false });
    }, "hkStop");
    if (el("hhCancel")) el("hhCancel").onclick = () => { form(); hist = null; render(); };
    if (el("hhGo")) el("hhGo").onclick = () => act(async () => {
      form();
      const since = new Date(el("hhFrom").value).getTime() / 1000, until = new Date(el("hhTo").value).getTime() / 1000;
      Object.assign(hist, { since, until });
      try {
        const r = await J("POST", "/api/ha/history", { target: hist.target, since, until });
        hist.err = false;
        hist.out = r.rows ? `✓ ${r.rows} rows stored (${when(r.first)} – ${when(r.last)})${r.skipped ? `, ${r.skipped} left out (already there)` : ""}`
          : `Nothing new${r.skipped ? `: ${r.skipped} rows already there` : " in this span"}.`;
      } catch (e) { hist.err = true; hist.out = "✕ " + esc(e.message); }
    }, "hhGo");
  }

  async function refresh() {
    if (!el("haCard").offsetParent || !D) return;
    try {
      const d = await J("GET", "/api/ha");
      D.state = d.state;                             // keep what is typed: only the state lines
      if (!document.activeElement || !el("haCard").contains(document.activeElement)) { form(); render(); }
    } catch (e) { /* next time */ }
  }

  document.addEventListener("viewshown", e => {
    if (e.detail.view !== "system") return;
    J("GET", "/api/ha").then(d => { D = d; testOut = ""; render(); }).catch(() => {});
  });
})();
