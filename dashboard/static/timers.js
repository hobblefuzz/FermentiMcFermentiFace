"use strict";
// Timers (timers.py): soaking, steaming and free timers, kept on the server. A dock at the bottom right on every
// page while timers run (on a batch page always, to start one); the rice lots table starts and shows lot timers.
// Elements with data-tdisp="<timer id>" anywhere on the page show that timer's time, updated every second.
window.Timers = (() => {
  const el = id => document.getElementById(id);
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  const pad = n => String(n).padStart(2, "0");
  const J = async (method, url, body) => {
    const r = await fetch(url, { method, headers: body ? { "Content-Type": "application/json" } : {}, body: body ? JSON.stringify(body) : undefined });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.error || "HTTP " + r.status);
    return d;
  };
  const FIELD = { soak_h: ["soak time", 3600, "h", 2], steam_min: ["steaming time", 60, "min", 1] };
  let list = [], skew = 0, ids = "", adding = false, stopping = null, collapsed = false, audio = null;
  const rang = new Set(), warned = new Set();

  const now = () => Date.now() / 1000 + skew;
  const clock = s => { s = Math.max(0, Math.floor(s)); const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60);
    return (h ? `${h}:${pad(m)}` : `${m}`) + `:${pad(s % 60)}`; };
  const dur = s => { s = Math.round(s); const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60), x = s % 60;
    return h ? `${h} h${m ? ` ${m} min` : ""}` : m ? `${m} min${x ? ` ${x} s` : ""}` : `${x} s`; };
  const rem = t => t.started + t.duration_s - now();
  const shown = t => t.mode === "countdown" ? (rem(t) >= 0 ? clock(rem(t)) : "+" + clock(-rem(t))) : clock(now() - t.started);
  const over = t => t.mode === "countdown" && rem(t) < 0;
  const batchPage = () => { const m = location.hash.match(/^#batches\/(\d+)/); return m ? +m[1] : null; };

  // ── sound: browsers allow it only after a click on the page
  document.addEventListener("click", () => {
    if (!audio && (window.AudioContext || window.webkitAudioContext)) audio = new (window.AudioContext || window.webkitAudioContext)();
    if (audio && audio.state === "suspended") audio.resume();
  }, { capture: true });
  function beep(n) {
    if (!audio) return;
    for (let i = 0; i < n; i++) {
      const o = audio.createOscillator(), g = audio.createGain(), t0 = audio.currentTime + i * 0.35;
      o.frequency.value = 880; o.connect(g); g.connect(audio.destination);
      g.gain.setValueAtTime(0.0001, t0); g.gain.exponentialRampToValueAtTime(0.3, t0 + 0.02);
      g.gain.exponentialRampToValueAtTime(0.0001, t0 + 0.25);
      o.start(t0); o.stop(t0 + 0.3);
    }
  }

  async function refresh() {
    const d = await J("GET", "/api/timers");
    set(d);
  }
  function set(d) {
    skew = d.now - Date.now() / 1000;
    list = d.timers || [];
    list.forEach(t => {                               // already over / reminded when the page opened: no sound
      if (t.mode === "countdown" && rem(t) < 0) rang.add(t.id);
      if (t.remind_s && rem(t) <= t.remind_s) warned.add(t.id);
    });
    const now_ = list.map(t => t.id).join(",");
    if (now_ !== ids) { ids = now_; changed(); }
    render();
  }
  const changed = detail => document.dispatchEvent(new CustomEvent("timerschanged", { detail: detail || {} }));

  // ── the dock
  function dock() {
    let d = el("timerDock");
    if (!d) { d = document.createElement("div"); d.id = "timerDock"; document.body.appendChild(d); }
    return d;
  }

  function row(t) {
    const link = t.batch_id ? `#batches/${t.batch_id}${t.lot ? "/rice" : ""}` : "";
    const stop = stopping && stopping.id === t.id;
    return `<div class="tdrow${over(t) ? " over" : ""}" data-trow="${t.id}">
      <div class="tdtop"><a class="tdlbl"${link ? ` href="${link}"` : ""}>${esc(t.label)}</a>
        <span class="tdtime" data-tdisp="${t.id}">${shown(t)}</span></div>
      ${stop ? stopPanel(t) : `<div class="tdbtns need-doc">
        ${t.mode === "countdown" ? `<button data-tplus="${t.id}" title="5 minutes more">+5 min</button>` : ""}
        <button data-tstop="${t.id}" class="go">■ Stop</button>
        <button data-tcancel="${t.id}" title="Cancel: nothing is recorded">✕</button></div>`}
    </div>`;
  }

  function stopPanel(t) {
    const f = FIELD[t.field], el_ = now() - t.started;
    if (!t.lot) return `<div class="tdask">Stop after ${dur(el_)}?
      <div class="tdbtns"><button data-tdo="stop" class="go">Stop</button><button data-tdo="back">Back</button></div></div>`;
    const prev = stopping.prev;
    return `<div class="tdask">Record ${dur(el_)} as the ${f[0]} of the lot?
      ${prev != null ? `<div class="dim">It has ${prev} ${f[2]} already; recording replaces it.</div>` : ""}
      <div class="tdbtns"><button data-tdo="record" class="go">Record</button><button data-tdo="stop">Stop only</button>
        <button data-tdo="back">Back</button></div></div>`;
  }

  function addForm() {
    return `<div class="tdadd">
      <label>Label<input id="tdLabel" class="txt" placeholder="e.g. Hiire" maxlength="80"></label>
      <div class="tdline"><label>Minutes<input type="number" id="tdMin" min="1" step="1" value="30"></label>
        <label>Reminder [min before]<input type="number" id="tdRem" min="0" step="1" placeholder="none"></label></div>
      <label class="chk"><input type="checkbox" id="tdWatch"> Stopwatch (no fixed end)</label>
      <div class="tdbtns"><button id="tdStart" class="go">Start</button><button id="tdBack">Cancel</button></div></div>`;
  }

  function render() {
    const d = dock(), bp = batchPage();
    d.hidden = !list.length && !(bp && CAN("document"));
    if (d.hidden) return;
    const n = list.length, anyOver = list.some(over);
    d.className = (collapsed ? "collapsed" : "") + (anyOver ? " over" : "");
    d.className += n ? "" : " empty";
    d.innerHTML = `<div class="tdhead">${n ? `<button id="tdToggle" title="${collapsed ? "Show" : "Hide"} the timers">${ico("timer")} Timers (${n})</button>` : ""}
        ${bp && !(n && collapsed) ? `<button id="tdNew" class="need-doc" title="A free timer for this batch">${n ? "+ Timer" : "" + ico("timer") + " + Timer"}</button>` : ""}</div>
      ${collapsed ? "" : list.map(row).join("") + (adding ? addForm() : "")}`;
    wire();
  }

  function wire() {
    const d = dock();
    if (el("tdToggle")) el("tdToggle").onclick = () => { collapsed = !collapsed; render(); };
    if (el("tdNew")) el("tdNew").onclick = () => { adding = !adding; render(); if (adding) el("tdLabel").focus(); };
    if (el("tdStart")) el("tdStart").onclick = async () => {
      const watch = el("tdWatch").checked, min = +el("tdMin").value, r = +el("tdRem").value;
      try {
        await start({ label: el("tdLabel").value.trim() || "Timer", batch_id: batchPage(),
                      mode: watch ? "stopwatch" : "countdown", duration_s: watch ? null : min * 60,
                      remind_s: !watch && r > 0 ? r * 60 : null });
        adding = false; render();
      } catch (e) { alert(e.message); }
    };
    if (el("tdBack")) el("tdBack").onclick = () => { adding = false; render(); };
    d.querySelectorAll("[data-tplus]").forEach(b => b.onclick = async () => {
      const t = list.find(x => x.id === b.dataset.tplus);
      try { set(await J("PUT", `/api/timers/${t.id}`, { duration_s: t.duration_s + 300 })); rang.delete(t.id); }
      catch (e) { alert(e.message); }
    });
    d.querySelectorAll("[data-tstop]").forEach(b => b.onclick = () => askStop(b.dataset.tstop));
    d.querySelectorAll("[data-tcancel]").forEach(b => b.onclick = async () => {
      const t = list.find(x => x.id === b.dataset.tcancel);
      if (!confirm(`Cancel "${t.label}"? Nothing is recorded.`)) return;
      try { set(await J("DELETE", `/api/timers/${t.id}`)); } catch (e) { alert(e.message); }
    });
    d.querySelectorAll("[data-tdo]").forEach(b => b.onclick = async () => {
      const what = b.dataset.tdo, t = list.find(x => x.id === stopping.id);
      if (what === "back" || !t) { stopping = null; render(); return; }
      try {
        const r = await J("POST", `/api/timers/${t.id}/stop`, { record: what === "record" });
        stopping = null;
        if (r.recorded && r.recorded.error) alert("Not recorded: " + r.recorded.error);
        set(r);
        changed({ batch_id: t.batch_id, recorded: r.recorded && !r.recorded.error ? r.recorded : null });
      } catch (e) { alert(e.message); }
    });
  }

  // stop: for a lot timer, the lot's current time is shown first (recording replaces it)
  async function askStop(id) {
    const t = list.find(x => x.id === id);
    if (!t) return;
    collapsed = false;
    stopping = { id, prev: null };
    if (t.lot) {
      try {
        const lot = (await J("GET", `/api/batches/${t.batch_id}/lots`)).find(l => l.id === t.lot);
        stopping.prev = lot ? lot[t.field] : null;
      } catch (e) { /* ask without it */ }
    }
    render();
    const r = dock().querySelector(`[data-trow="${id}"]`);
    if (r) r.scrollIntoView({ block: "nearest" });
  }

  async function start(body) {
    const r = await J("POST", "/api/timers", body);
    set(r);
    return r.timer;
  }

  // every second: the shown times, sound when a countdown runs out / reaches its reminder
  setInterval(() => {
    if (!list.length) return;
    document.querySelectorAll("[data-tdisp]").forEach(e => {
      const t = list.find(x => x.id === e.dataset.tdisp);
      if (t) e.textContent = shown(t);
    });
    let flip = false;
    list.forEach(t => {
      if (t.mode !== "countdown") return;
      if (rem(t) < 0 && !rang.has(t.id)) { rang.add(t.id); beep(3); flip = true; }
      else if (t.remind_s && rem(t) <= t.remind_s && !warned.has(t.id)) { warned.add(t.id); beep(1); }
    });
    if (flip) render();
    const o = list.find(over);
    const base = document.title.replace(/^⏰ /, "");
    document.title = o && Math.floor(Date.now() / 1000) % 2 ? "⏰ " + base : base;
  }, 1000);

  setInterval(() => { if (!document.hidden) refresh().catch(() => {}); }, 20000);
  window.addEventListener("hashchange", () => { adding = false; render(); });
  document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh().catch(() => {}); });
  refresh().catch(() => {});

  return {
    list: () => list,
    forLot: (lot, field) => list.find(t => t.lot === lot && t.field === field) || null,
    start, askStop, refresh, dur, FIELD,
  };
})();
