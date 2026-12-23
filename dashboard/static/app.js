"use strict";

// Field order matches the profile table columns in index.html.
// Heating is a single target per step; the deltas are global (in Settings).
const TEMP_FIELDS = [
  ["target", "Target"],
  ["temp_upper", "Cool on"], ["temp_lower", "Cool off"],
  ["rh_upper", "RH high"], ["rh_lower", "RH low"],
];

// "Settings" grouped by function; third element = boolean toggle
const MANUAL_GROUPS = [
  ["Heating", [["heat_enabled", "On", true], ["target", "Target T"],
    ["dt_lower", "Δ core"], ["dt_floor", "Δ floor"], ["dt_ceil", "Δ ceiling"]]],
  ["Cooling", [["temp_enabled", "On", true], ["temp_upper", "Cool on"],
    ["temp_lower", "Cool off"], ["temp_pwm_f1", "PWM 1"], ["temp_pwm_f2", "PWM 2"]]],
  ["Humidity", [["rh_enabled", "On", true], ["rh_upper", "RH high"],
    ["rh_lower", "RH low"], ["rh_pwm_f1", "PWM 1"], ["rh_pwm_f2", "PWM 2"]]],
  ["Idle ventilation", [["idle_enabled", "On", true], ["idle_max_idle", "Idle time (min)"],
    ["idle_pwm_f1", "PWM 1"], ["idle_pwm_f2", "PWM 2"]]],
];

const $ = id => document.getElementById(id);
// Protected dashboard (auth.py): when the login has run out, an API call
// answers 401 - reloading shows the login page.
{
  const f = window.fetch.bind(window);
  window.fetch = async (...a) => {
    const r = await f(...a);
    if (r.status === 401 && !String(a[0]).startsWith("/api/auth/")) location.reload();
    return r;
  };
}
const live = $("live"), profState = $("profState"), profBody = $("profBody"),
      ranges = $("ranges"), canvas = $("chart"), tip = $("tip");
const mCanvas = $("mChart"), mLive = $("mLive"), mTip = $("mTip");

const css = v => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
const rgbaV = (v, a) => `rgba(${css(v)},${a})`;           // v: an "r,g,b" variable of the theme
const fmt = v => (v === null || v === undefined) ? "--" : v;
// numeric readings: always 2 decimals, in the plot tooltips AND the status tiles
const fmt2 = v => (v === null || v === undefined || isNaN(v)) ? "--" : Number(v).toFixed(2);
const HA_STALE_S = 3 * 3600;   // ha_source.STALE: a value not reported for longer is no longer logged
const escH = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

// Parse the fan status string ("R--", "-T-", "RTI", "EMG", "OFF", …) into flags.
function fanFlags(s) {
  s = s || "";
  return { rh: s.indexOf("R") >= 0, t: s.indexOf("T") >= 0 || s === "EMG", i: s.indexOf("I") >= 0 };
}

function fmtDur(s) {
  s = Math.round(s);
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60);
  return h ? `${h}h ${("0" + m).slice(-2)}m` : `${m}m ${("0" + (s % 60)).slice(-2)}s`;
}
// A request that changes something: true once the server has taken it, else its reason in a message
async function send(url, body, method = "POST") {
  let r;
  try {
    r = await fetch(url, { method, headers: body ? { "Content-Type": "application/json" } : {}, body: body ? JSON.stringify(body) : undefined });
  } catch (e) { alert("Not saved: the server does not answer."); return false; }
  if (r.ok) return true;
  const d = await r.json().catch(() => ({}));
  alert(d.error || "Not saved: HTTP " + r.status);
  return false;
}
function flash(btn) {
  const t = btn.textContent; btn.textContent = "✓ saved";
  setTimeout(() => btn.textContent = t, 1200);
}

// ─────────────────────────────────────── live status
function tile(lbl, val, cls, sub) {
  return `<div class="stat ${cls || ""}"><div class="lbl">${escH(lbl)}</div><div class="val">${escH(val)}</div>` +
    (sub ? `<div class="sub">${escH(sub)}</div>` : "") + `</div>`;
}
const DEVICES = !(window.PREFS && window.PREFS.devices === false);   // System → Settings
const DEVICE_VIEWS = ["fermenter", "tracker"];

async function pollStatus() {
  if (!DEVICES) return;
  try {
    const d = await (await fetch("/api/status")).json();
    const t = d.telemetry || {}, p = d.profile || {};
    // Koji values from Home Assistant (System → Home Assistant as a data source): they are the log meanwhile
    const k = d.koji_ha && d.koji_ha.record ? d.koji_ha : null;
    const espOn = d.seen && Date.now() / 1000 - d.seen < 60;
    let h = "";
    if (k) {
      const l = k.last || {};
      h += tile("Koji values", "Home Assistant", k.error ? "alarm" : "run",
                k.error ? k.error : (k.since ? "recording since " + fmtWhen(k.since) : "recording"));
      h += tile("Core", fmt2(l.core) + " °C", "", l.value_ts ? fmtAgo(Date.now() / 1000 - l.value_ts) : "");
      h += tile("Chamber", fmt2(l.chamber) + " °C");
      h += tile("Humidity", fmt2(l.rh) + " %");
    } else {
      h += tile("Core", fmt2(t.core) + " °C");
      h += tile("Chamber", fmt2(t.chamber) + " °C");
      h += tile("Humidity", fmt2(t.rh) + " %");
    }
    if (!k || espOn) {
      h += tile("Heater", t.heater ? "ON" : "off", t.heater ? "hot" : "");
      h += tile("Fan", fmt(t.fan));
      h += tile("Mode", t.ext ? "external" : "local");
      h += tile("Profile", p.running ? ((p.step || "running") + " · " + fmtDur(p.elapsed)) : "stopped", p.running ? "run" : "");
      if (t.chamber_alarm) h += tile("Alarm", "OVERTEMP", "alarm");
      if (t.core_fault) h += tile("Alarm", "Core sensor", "alarm");
    }
    live.className = "stats";
    live.innerHTML = h;
    profState.textContent = p.running ? ((p.step || "running") + " · " + fmtDur(p.elapsed)) : "stopped";
    profState.className = "pill" + (p.running ? " run" : "");
    const lg = $("logToggle");
    if (lg) {
      lg.textContent = k ? "Logging: Home Assistant" : "Logging: " + (d.logging ? "ON" : "OFF");
      lg.className = k || d.logging ? "go" : "";
      lg.disabled = !!k;
      lg.title = k ? "The koji values come from Home Assistant: stop it under System → Home Assistant as a data source" : "";
    }
  } catch (e) {
    live.className = "stats off";
    live.innerHTML = '<div class="stat"><div class="val">Server offline</div></div>';
  }
}

// ─────────────────────────────────────── chart
let rangeMin = 60;
let scaleMode = "auto", scaleTmin = 20, scaleTmax = 40;   // temperature y-axis
let lastRows = [], lastEvents = [], plot = null;  // last data + scale info for hover
const PLAUSIBLE = v => v != null && v > -20 && v < 80;   // reject sensor glitches
// Which curves are drawn (toggled from the legend, persisted per browser).
// Activity bands (heater / fan reasons) are intentionally always shown.
let show  = { core: true, chamber: true, rh: true };
let mShow = { temp: true, batt: true, rh: true };
let CW = 900, CH = 360;          // logical (CSS-pixel) chart size
let activeView = "";             // set by route() once the page has loaded
let mRangeMin = 1440, mCW = 900, mCH = 300;        // tracker chart
// Which tracker the tab shows. Nodes register themselves by POSTing, so running
// a second one in parallel needs no config here — just pick it from the list.
let mDevice = localStorage.getItem("fmcff_tracker") || "moromi";
const TRACKER_INTERVAL_S = 30 * 60;   // fallback — the real one is set per tracker below
const TRACKER_STALE_S = 60;           // always-on nodes ping every ~10 s; this is "gone"
const TRACKER_INTERVALS = [10, 30, 60, 300, 600, 900, 1800, 3600, 3 * 3600, 6 * 3600, 12 * 3600, 24 * 3600];

// 10 → "10 s", 300 → "5 min", 3600 → "1 h"
function fmtInterval(s) {
  if (s < 60) return s + " s";
  if (s < 3600) return Math.round(s / 60) + " min";
  return +(s / 3600).toFixed(1) + " h";
}
// "12 s ago", "4 min ago", "2 h ago"
function fmtAgo(s) {
  s = Math.max(0, Math.round(s));
  if (s < 90) return s + " s ago";
  if (s < 5400) return Math.round(s / 60) + " min ago";
  return +(s / 3600).toFixed(1) + " h ago";
}

// "14:32" for today, "18.11. 14:32" otherwise
function fmtWhen(ts) {
  const d = new Date(ts * 1000), p = n => ("0" + n).slice(-2);
  const hhmm = p(d.getHours()) + ":" + p(d.getMinutes());
  return d.toDateString() === new Date().toDateString()
    ? hhmm : p(d.getDate()) + "." + p(d.getMonth() + 1) + ". " + hhmm;
}
let mRows = [], mPlot = null;                        // last tracker data + scale for hover
function fitCanvas() {
  const dpr = window.devicePixelRatio || 1;
  CW = canvas.clientWidth || 900;
  canvas.width = Math.round(CW * dpr);   // backing store scaled for crisp lines
  canvas.height = Math.round(CH * dpr);
  canvas.style.height = CH + "px";
  canvas.getContext("2d").setTransform(dpr, 0, 0, dpr, 0, 0);  // draw in CSS px
}

async function pollLog() {
  if (activeView !== "fermenter") return;
  try {
    const since = Date.now() / 1000 - rangeMin * 60;
    const [rows, events] = await Promise.all([
      fetch("/api/log?since=" + since).then(r => r.json()),
      fetch("/api/events?since=" + since).then(r => r.json()),
    ]);
    lastRows = rows;
    lastEvents = events;
    drawChart(rows);
    showLinks();
  } catch (e) { /* keep last frame */ }
}

function drawChart(rows) {
  const ctx = canvas.getContext("2d"), W = CW, H = CH;
  ctx.clearRect(0, 0, W, H);
  const pad = { l: 44, r: 44, t: 12, b: 60 };
  const x0 = pad.l, x1 = W - pad.r, y0 = H - pad.b, y1 = pad.t;
  ctx.strokeStyle = css("--line"); ctx.lineWidth = 1; ctx.strokeRect(x0, y1, x1 - x0, y0 - y1);
  ctx.font = "11px system-ui"; ctx.textBaseline = "middle";
  if (!rows.length) {
    ctx.fillStyle = css("--dim"); ctx.textAlign = "left";
    ctx.fillText("no data in this range", x0 + 12, y1 + 20); plot = null; return;
  }
  const t0 = rows[0].ts, t1 = rows[rows.length - 1].ts, tSpan = Math.max(1, t1 - t0);
  let tmin, tmax;
  if (scaleMode === "manual") {
    tmin = scaleTmin; tmax = scaleTmax; if (tmax <= tmin) tmax = tmin + 1;
  } else {
    const temps = [];
    rows.forEach(r => {
      if (show.core && PLAUSIBLE(r.core)) temps.push(r.core);
      if (show.chamber && PLAUSIBLE(r.chamber)) temps.push(r.chamber);
    });
    if (temps.length) { tmin = Math.min(...temps); tmax = Math.max(...temps); } else { tmin = 0; tmax = 40; }
    tmin = Math.floor(tmin - 1); tmax = Math.ceil(tmax + 1); if (tmax - tmin < 4) tmax = tmin + 4;
  }

  const sx = ts => x0 + (ts - t0) / tSpan * (x1 - x0);
  const syT = v => y0 - (v - tmin) / (tmax - tmin) * (y0 - y1);
  const syR = v => y0 - v / 100 * (y0 - y1);

  // gridlines + temp (left) and RH (right) scales
  const steps = 4;
  for (let i = 0; i <= steps; i++) {
    const v = tmin + (tmax - tmin) * i / steps, y = syT(v);
    ctx.strokeStyle = css("--chart-grid"); ctx.beginPath(); ctx.moveTo(x0, y); ctx.lineTo(x1, y); ctx.stroke();
    // One decimal: with a narrow scale the steps are well under 1 °C, so whole
    // numbers would print duplicates (…10, 9, 9, 8…) down the axis.
    if (show.core || show.chamber) {
      ctx.textAlign = "right"; ctx.fillStyle = css("--core"); ctx.fillText(v.toFixed(1), x0 - 6, y);
    }
    if (show.rh) {
      ctx.textAlign = "left"; ctx.fillStyle = css("--rh"); ctx.fillText((100 * i / steps).toFixed(0), x1 + 6, syR(100 * i / steps));
    }
  }
  // Activity bands below the plot: heater + the three fan reasons.
  const bandDefs = [
    ["H", css("--heat"),   r => !!r.heater],
    ["T", css("--fan-t"),  r => fanFlags(r.fan).t],
    ["R", css("--fan-rh"), r => fanFlags(r.fan).rh],
    ["I", css("--fan-i"),  r => fanFlags(r.fan).i],
  ];
  const bandH = 6, bandGap = 3, bandTop = y0 + 8;
  ctx.font = "bold 11px system-ui"; ctx.textBaseline = "middle";
  bandDefs.forEach((b, bi) => {
    const by = bandTop + bi * (bandH + bandGap);
    ctx.fillStyle = b[1];
    ctx.globalAlpha = 1; ctx.textAlign = "right"; ctx.fillText(b[0], x0 - 6, by + bandH / 2);
    ctx.globalAlpha = 0.85;
    for (let i = 1; i < rows.length; i++) {
      if (b[2](rows[i - 1])) {
        const xa = sx(rows[i - 1].ts), xb = sx(rows[i].ts);
        ctx.fillRect(xa, by, Math.max(1, xb - xa), bandH);
      }
    }
  });
  ctx.globalAlpha = 1;
  // series — smoothed (quadratic curve through segment midpoints), split on gaps
  const smooth = pts => {
    if (pts.length < 3) { pts.forEach((p, i) => i ? ctx.lineTo(p.x, p.y) : ctx.moveTo(p.x, p.y)); return; }
    ctx.moveTo(pts[0].x, pts[0].y);
    for (let i = 1; i < pts.length - 1; i++) {
      ctx.quadraticCurveTo(pts[i].x, pts[i].y, (pts[i].x + pts[i + 1].x) / 2, (pts[i].y + pts[i + 1].y) / 2);
    }
    const n = pts.length - 1; ctx.lineTo(pts[n].x, pts[n].y);
  };
  const series = (key, sy, color, dash) => {
    ctx.strokeStyle = color; ctx.lineWidth = 1.8; ctx.lineJoin = "round"; ctx.lineCap = "round";
    ctx.setLineDash(dash || []);
    let seg = [];
    const flush = () => { if (seg.length) { ctx.beginPath(); smooth(seg); ctx.stroke(); seg = []; } };
    rows.forEach(r => { const v = r[key]; if (v == null) { flush(); return; } seg.push({ x: sx(r.ts), y: sy(v) }); });
    flush(); ctx.setLineDash([]);
  };
  ctx.save();                                    // clip so glitches don't spike out
  ctx.beginPath(); ctx.rect(x0, y1, x1 - x0, y0 - y1); ctx.clip();
  if (show.core)    series("core", syT, css("--core"));
  if (show.chamber) series("chamber", syT, css("--cham"));
  if (show.rh)      series("rh", syR, css("--rh"), [5, 4]);
  ctx.restore();

  // profile step markers (vertical line + name)
  ctx.font = "9px system-ui"; ctx.textBaseline = "top";
  lastEvents.forEach(ev => {
    if (ev.ts < t0 || ev.ts > t1) return;
    const ex = sx(ev.ts);
    ctx.strokeStyle = css("--prof-line"); ctx.lineWidth = 1; ctx.setLineDash([2, 3]);
    ctx.beginPath(); ctx.moveTo(ex, y1); ctx.lineTo(ex, y0); ctx.stroke(); ctx.setLineDash([]);
    const nearRight = ex > (x0 + x1) / 2;
    ctx.fillStyle = css("--prof-text"); ctx.textAlign = nearRight ? "right" : "left";
    ctx.fillText(ev.name || "", ex + (nearRight ? -3 : 3), y1 + 2);
  });
  // time labels (below the activity bands)
  ctx.fillStyle = css("--dim"); ctx.textAlign = "center"; ctx.textBaseline = "top";
  const labelY = bandTop + bandDefs.length * (bandH + bandGap) + 2;
  for (let i = 0; i <= steps; i++) {
    const ts = t0 + tSpan * i / steps, d = new Date(ts * 1000);
    ctx.fillText(("0" + d.getHours()).slice(-2) + ":" + ("0" + d.getMinutes()).slice(-2), sx(ts), labelY);
  }

  plot = { rows, t0, tSpan, x0, x1, y0, y1, sx, syT, syR };
}

// ─────────────────────────────────────── hover tooltip
function nearestRow(mx) {
  const r = plot.rows;
  const t = plot.t0 + (mx - plot.x0) / (plot.x1 - plot.x0) * plot.tSpan;
  let lo = 0, hi = r.length - 1;
  while (lo < hi) { const m = (lo + hi) >> 1; if (r[m].ts < t) lo = m + 1; else hi = m; }
  if (lo > 0 && Math.abs(r[lo - 1].ts - t) < Math.abs(r[lo].ts - t)) lo -= 1;
  return r[lo];
}

function drawHover(row) {
  const ctx = canvas.getContext("2d"), px = plot.sx(row.ts);
  ctx.save();
  ctx.strokeStyle = rgbaV("--fg-rgb", .28); ctx.lineWidth = 1; ctx.setLineDash([3, 3]);
  ctx.beginPath(); ctx.moveTo(px, plot.y1); ctx.lineTo(px, plot.y0); ctx.stroke();
  ctx.setLineDash([]);
  const dot = (v, sy, color) => {
    if (v == null) return;
    ctx.fillStyle = color; ctx.beginPath(); ctx.arc(px, sy(v), 3.4, 0, 6.29); ctx.fill();
    ctx.strokeStyle = css("--card"); ctx.lineWidth = 1.2; ctx.stroke();
  };
  if (show.core)    dot(row.core, plot.syT, css("--core"));
  if (show.chamber) dot(row.chamber, plot.syT, css("--cham"));
  if (show.rh)      dot(row.rh, plot.syR, css("--rh"));
  ctx.restore();
}

function hideTip() {
  tip.hidden = true;
  if (lastRows.length) drawChart(lastRows);
}

function onHover(e) {
  if (!plot || !plot.rows.length) { hideTip(); return; }
  const rect = canvas.getBoundingClientRect();
  const mx = (e.clientX - rect.left) * (CW / rect.width);
  if (mx < plot.x0 || mx > plot.x1) { hideTip(); return; }
  const row = nearestRow(mx);
  drawChart(lastRows);      // redraw base, then overlay crosshair
  drawHover(row);
  const d = new Date(row.ts * 1000);
  const clock = [d.getHours(), d.getMinutes(), d.getSeconds()].map(n => ("0" + n).slice(-2)).join(":");
  let th = `<div class="t">${clock}</div>`;
  if (show.core)    th += `<div class="trow"><span>Core</span><b class="core">${fmt2(row.core)} °C</b></div>`;
  if (show.chamber) th += `<div class="trow"><span>Chamber</span><b class="cham">${fmt2(row.chamber)} °C</b></div>`;
  if (show.rh)      th += `<div class="trow"><span>RH</span><b class="rh">${fmt2(row.rh)} %</b></div>`;
  tip.innerHTML = th;
  tip.hidden = false;
  const cssX = plot.sx(row.ts) * (rect.width / CW);
  tip.style.left = Math.max(60, Math.min(rect.width - 60, cssX)) + "px";
}

canvas.addEventListener("mousemove", onHover);
canvas.addEventListener("mouseleave", hideTip);

// ─────────────────────────────────────── Moromi tracker view
function fitMoromi() {
  const dpr = window.devicePixelRatio || 1;
  mCW = mCanvas.clientWidth || 900;
  mCanvas.width = Math.round(mCW * dpr);
  mCanvas.height = Math.round(mCH * dpr);
  mCanvas.style.height = mCH + "px";
  mCanvas.getContext("2d").setTransform(dpr, 0, 0, dpr, 0, 0);
}

function mLabel(d) {
  if (mRangeMin >= 2880)   // >= 2 days → date
    return ("0" + d.getDate()).slice(-2) + "." + ("0" + (d.getMonth() + 1)).slice(-2);
  return ("0" + d.getHours()).slice(-2) + ":" + ("0" + d.getMinutes()).slice(-2);
}

function drawMoromi(rows) {
  const ctx = mCanvas.getContext("2d"), W = mCW, H = mCH;
  ctx.clearRect(0, 0, W, H);
  const pad = { l: 44, r: 44, t: 12, b: 26 };
  const x0 = pad.l, x1 = W - pad.r, y0 = H - pad.b, y1 = pad.t;
  ctx.strokeStyle = css("--line"); ctx.lineWidth = 1; ctx.strokeRect(x0, y1, x1 - x0, y0 - y1);
  ctx.font = "11px system-ui"; ctx.textBaseline = "middle";
  if (!rows.length) {
    ctx.fillStyle = css("--dim"); ctx.textAlign = "left";
    ctx.fillText("no data in this range", x0 + 12, y1 + 20); mPlot = null; return;
  }
  const t0 = rows[0].ts, t1 = rows[rows.length - 1].ts, tSpan = Math.max(1, t1 - t0);
  const temps = mShow.temp ? rows.filter(r => PLAUSIBLE(r.temp)).map(r => r.temp) : [];
  let tmin, tmax;
  if (temps.length) { tmin = Math.min(...temps); tmax = Math.max(...temps); } else { tmin = 0; tmax = 30; }
  tmin = Math.floor(tmin - 1); tmax = Math.ceil(tmax + 1); if (tmax - tmin < 3) tmax = tmin + 3;
  // right axis: the battery of an own tracker, else the humidity (Home Assistant sources)
  const anyBatt = rows.some(r => r.batt != null);
  const hasBatt = mShow.batt && anyBatt;
  const hums = !anyBatt && mShow.rh ? rows.filter(r => r.rh != null).map(r => r.rh) : [];
  const hasRh = hums.length > 0;
  const bmin = 3.0, bmax = 4.3;
  let hmin = 0, hmax = 100;
  if (hasRh) {
    hmin = Math.max(0, Math.floor(Math.min(...hums) / 5) * 5 - 5);
    const span = Math.min(100, Math.max(20, Math.ceil((Math.max(...hums) + 5 - hmin) / 20) * 20));   // 4 steps of 5, 10, …
    hmin = Math.min(hmin, 100 - span); hmax = hmin + span;
  }
  const sx = ts => x0 + (ts - t0) / tSpan * (x1 - x0);
  const syT = v => y0 - (v - tmin) / (tmax - tmin) * (y0 - y1);
  const syB = v => y0 - (v - bmin) / (bmax - bmin) * (y0 - y1);
  const syH = v => y0 - (v - hmin) / (hmax - hmin) * (y0 - y1);

  const steps = 4;
  for (let i = 0; i <= steps; i++) {
    const v = tmin + (tmax - tmin) * i / steps, y = syT(v);
    ctx.strokeStyle = css("--chart-grid"); ctx.beginPath(); ctx.moveTo(x0, y); ctx.lineTo(x1, y); ctx.stroke();
    if (mShow.temp) {
      ctx.textAlign = "right"; ctx.fillStyle = css("--core"); ctx.fillText(v.toFixed(1), x0 - 6, y);
    }
    if (hasBatt) {
      const bv = bmin + (bmax - bmin) * i / steps;
      ctx.textAlign = "left"; ctx.fillStyle = css("--batt"); ctx.fillText(bv.toFixed(1), x1 + 6, syB(bv));
    }
    if (hasRh) {
      const hv = hmin + (hmax - hmin) * i / steps;
      ctx.textAlign = "left"; ctx.fillStyle = css("--rh"); ctx.fillText(hv.toFixed(0), x1 + 6, syH(hv));
    }
  }
  const smooth = pts => {
    if (pts.length < 3) { pts.forEach((p, i) => i ? ctx.lineTo(p.x, p.y) : ctx.moveTo(p.x, p.y)); return; }
    ctx.moveTo(pts[0].x, pts[0].y);
    for (let i = 1; i < pts.length - 1; i++)
      ctx.quadraticCurveTo(pts[i].x, pts[i].y, (pts[i].x + pts[i + 1].x) / 2, (pts[i].y + pts[i + 1].y) / 2);
    const n = pts.length - 1; ctx.lineTo(pts[n].x, pts[n].y);
  };
  const series = (key, sy, color, dash) => {
    ctx.strokeStyle = color; ctx.lineWidth = 1.8; ctx.lineJoin = "round"; ctx.lineCap = "round";
    ctx.setLineDash(dash || []);
    let seg = [];
    const flush = () => { if (seg.length) { ctx.beginPath(); smooth(seg); ctx.stroke(); seg = []; } };
    rows.forEach(r => { const v = r[key]; if (v == null) { flush(); return; } seg.push({ x: sx(r.ts), y: sy(v) }); });
    flush(); ctx.setLineDash([]);
  };
  ctx.save();                                    // clip so glitches don't spike out
  ctx.beginPath(); ctx.rect(x0, y1, x1 - x0, y0 - y1); ctx.clip();
  if (mShow.temp) series("temp", syT, css("--core"));
  if (hasBatt)    series("batt", syB, css("--batt"), [5, 4]);
  if (hasRh)      series("rh", syH, css("--rh"), [5, 4]);

  // dots per sample (so even a single/sparse reading is visible)
  if (rows.length <= 300) {
    const dots = (key, sy, color) => {
      ctx.fillStyle = color;
      rows.forEach(r => {
        const v = r[key]; if (v == null) return;
        ctx.beginPath(); ctx.arc(sx(r.ts), sy(v), 2.4, 0, 6.29); ctx.fill();
      });
    };
    if (mShow.temp) dots("temp", syT, css("--core"));
    if (hasBatt)    dots("batt", syB, css("--batt"));
    if (hasRh)      dots("rh", syH, css("--rh"));
  }
  ctx.restore();

  ctx.fillStyle = css("--dim"); ctx.textAlign = "center"; ctx.textBaseline = "top";
  for (let i = 0; i <= steps; i++) {
    const ts = t0 + tSpan * i / steps;
    ctx.fillText(mLabel(new Date(ts * 1000)), sx(ts), y0 + 6);
  }
  mPlot = { rows, t0, tSpan, x0, x1, y0, y1, sx, syT, syB, syH, hasBatt, hasRh };
}

// ─────────────────────────────────────── Moromi hover tooltip
function mNearestRow(mx) {
  const r = mPlot.rows;
  const t = mPlot.t0 + (mx - mPlot.x0) / (mPlot.x1 - mPlot.x0) * mPlot.tSpan;
  let lo = 0, hi = r.length - 1;
  while (lo < hi) { const m = (lo + hi) >> 1; if (r[m].ts < t) lo = m + 1; else hi = m; }
  if (lo > 0 && Math.abs(r[lo - 1].ts - t) < Math.abs(r[lo].ts - t)) lo -= 1;
  return r[lo];
}
function drawMoromiHover(row) {
  const ctx = mCanvas.getContext("2d"), px = mPlot.sx(row.ts);
  ctx.save();
  ctx.strokeStyle = rgbaV("--fg-rgb", .28); ctx.lineWidth = 1; ctx.setLineDash([3, 3]);
  ctx.beginPath(); ctx.moveTo(px, mPlot.y1); ctx.lineTo(px, mPlot.y0); ctx.stroke();
  ctx.setLineDash([]);
  const dot = (v, sy, color) => {
    if (v == null) return;
    ctx.fillStyle = color; ctx.beginPath(); ctx.arc(px, sy(v), 3.4, 0, 6.29); ctx.fill();
    ctx.strokeStyle = css("--card"); ctx.lineWidth = 1.2; ctx.stroke();
  };
  if (mShow.temp)    dot(row.temp, mPlot.syT, css("--core"));
  if (mPlot.hasBatt) dot(row.batt, mPlot.syB, css("--batt"));
  if (mPlot.hasRh)   dot(row.rh, mPlot.syH, css("--rh"));
  ctx.restore();
}
function mHideTip() {
  mTip.hidden = true;
  if (mRows.length) drawMoromi(mRows);
}
function mOnHover(e) {
  if (!mPlot || !mPlot.rows.length) { mHideTip(); return; }
  const rect = mCanvas.getBoundingClientRect();
  const mx = (e.clientX - rect.left) * (mCW / rect.width);
  if (mx < mPlot.x0 || mx > mPlot.x1) { mHideTip(); return; }
  const row = mNearestRow(mx);
  drawMoromi(mRows);        // redraw base, then overlay crosshair
  drawMoromiHover(row);
  const d = new Date(row.ts * 1000);
  const clock = [d.getHours(), d.getMinutes(), d.getSeconds()].map(n => ("0" + n).slice(-2)).join(":");
  let html = `<div class="t">${clock}</div>`;
  if (mShow.temp)
    html += `<div class="trow"><span>Temp</span><b class="core">${fmt2(row.temp)} °C</b></div>`;
  if (mShow.batt && row.batt != null)
    html += `<div class="trow"><span>Battery</span><b class="batt">${fmt2(row.batt)} V</b></div>`;
  if (mShow.rh && row.rh != null)
    html += `<div class="trow"><span>RH</span><b class="rh">${fmt2(row.rh)} %</b></div>`;
  mTip.innerHTML = html;
  mTip.hidden = false;
  const cssX = mPlot.sx(row.ts) * (rect.width / mCW);
  mTip.style.left = Math.max(60, Math.min(rect.width - 60, cssX)) + "px";
}
mCanvas.addEventListener("mousemove", mOnHover);
mCanvas.addEventListener("mouseleave", mHideTip);

async function pollMoromi() {
  if (activeView !== "tracker") return;
  try {
    const since = Date.now() / 1000 - mRangeMin * 60;
    const [rows, latest] = await Promise.all([
      fetch("/api/track/log?device=" + encodeURIComponent(mDevice) + "&since=" + since).then(r => r.json()),
      fetch("/api/track/latest").then(r => r.json()),
    ]);
    mRows = rows;
    drawMoromi(rows);
    showLinks();
    // USB nodes have no battery — drop the then-meaningless legend entry.
    const bl = document.querySelector(".legend label.lg.batt");
    if (bl) bl.hidden = !rows.some(r => r.batt != null);
    const hl = document.querySelector("#view-tracker .legend label.lg.rh");
    if (hl) hl.hidden = rows.some(r => r.batt != null) || !rows.some(r => r.rh != null);
    const m = latest[mDevice];
    const now = Date.now() / 1000;
    // Home Assistant sources: no interval, no "measure now", no battery
    const ha = !!(m && m.source === "ha");
    $("mMeasure").hidden = ha;
    $("mcInterval").closest("label").hidden = ha;
    let h = "";
    if (ha) {
      if (m.ts) h += tempTile(m, m.config || {});
      if (m.rh != null) h += tile("Humidity", fmt2(m.rh) + " %");
      const age = m.value_ts ? now - m.value_ts : null;
      const bad = !!m.error || !m.ts || age == null || age > HA_STALE_S;
      h += tile("Home Assistant", m.ts ? (age != null ? fmtAgo(age) : "–") : "no value yet", bad ? "alarm" : "run",
                m.error ? m.error : "last value · " + ((m.entities || {}).temp || ""));
    } else if (m && m.ts) {
      const cfg = m.config || {};
      const alwaysOn = m.power === "usb";
      // Show the reading even when the sensor failed: temperature comes through
      // as null (loose plug / out-of-range / all-zeros glitch), but battery and
      // time are still useful — so flag the temp and keep the rest visible.
      h += tempTile(m, cfg);
      if (m.batt != null) h += tile("Battery", fmt2(m.batt) + " V");
      // Mains-powered nodes stay awake and ping every ~10 s — the age of that
      // heartbeat is the honest "is it alive" signal, not the reading time.
      if (alwaysOn) {
        const age = m.seen ? now - m.seen : Infinity;
        h += tile("Signal", m.seen ? fmtAgo(age) : "–", age > TRACKER_STALE_S ? "alarm" : "run",
                  age > TRACKER_STALE_S ? "node not reachable" : "online · USB");
      }
      h += tile("Last reading", fmtWhen(m.ts));
      // Always-on nodes switch to a new interval within one heartbeat, so the
      // current setting applies; a sleeping node keeps the one it woke with.
      const iv = (alwaysOn ? cfg.interval_s : m.interval_s) || cfg.interval_s || TRACKER_INTERVAL_S;
      const next = m.ts + iv;
      const overdue = now > next + Math.max(60, iv * 0.1);
      h += tile("Approx. next reading", "~" + fmtWhen(next), overdue ? "alarm" : "",
                overdue ? "overdue" : "every " + fmtInterval(iv));
    } else if (m && m.seen) {
      // Heartbeat but no reading since the server (re)started — the node is
      // alive, its next reading is just not due yet. "Measure now" fetches one.
      const age = now - m.seen;
      h += tile("Signal", fmtAgo(age), age > TRACKER_STALE_S ? "alarm" : "run",
                age > TRACKER_STALE_S ? "node not reachable" : "online · USB");
      h += tile("Last reading", "–", "", "none since server start — try Measure now");
    } else {
      h += tile("Status", "no data");
    }
    mLive.className = "stats"; mLive.innerHTML = h;
  } catch (e) {
    mLive.className = "stats off";
    mLive.innerHTML = '<div class="stat"><div class="val">offline</div></div>';
  }
}

function tempTile(m, cfg) {
  if (m.temp == null) return tile("Temperature", "no reading", "alarm");
  const lo = cfg.alarm_min, hi = cfg.alarm_max;
  const tooLow = lo != null && m.temp < lo, tooHigh = hi != null && m.temp > hi;
  const sub = tooLow ? `below ${fmt2(lo)} °C` : tooHigh ? `above ${fmt2(hi)} °C`
    : (cfg.offset ? `incl. offset ${cfg.offset > 0 ? "+" : ""}${cfg.offset} °C` : "");
  return tile("Temperature", fmt2(m.temp) + " °C", (tooLow || tooHigh) ? "alarm" : "", sub);
}

// ─────────────────────────────────────── links to the batches
// Which batch the visible log belongs to: koji lots linked to a fermenter run,
// batches taking their moromi temperature from a tracker (brewing.py /links).
let links = null, linksAt = 0;
async function showLinks() {
  if (Date.now() - linksAt > 60000) {
    try { links = await (await fetch("/api/brewing/links")).json(); linksAt = Date.now(); } catch (e) { /* keep last */ }
  }
  if (!links) return;
  const now = Date.now() / 1000, esc = s => String(s).replace(/[&<>"]/g, c => `&#${c.charCodeAt(0)};`);
  const chips = (el, items) => {
    el.hidden = !items.length;
    el.innerHTML = items.map(([href, text]) => `<a href="${href}">${ico("batches")}${esc(text)}</a>`).join("");
  };
  if (activeView === "fermenter") {
    const since = now - rangeMin * 60;
    chips($("fLinks"), links.koji.filter(k => k.t1 >= since && k.t0 <= now)
      .map(k => [`#batches/${k.batch_id}/rice`, `${k.batch} · ${k.lot}${k.ongoing ? "" : " (run ended)"}`]));
  } else if (activeView === "tracker") {
    const since = now - mRangeMin * 60;
    chips($("mLinks"), (links.trackers[mDevice] || []).filter(x => x.t1 >= since && x.t0 <= now)
      .map(x => [`#batches/${x.batch_id}/moromi`, `${x.batch} · ${x.status === "finished" ? "finished" : "day " + Math.floor((now - x.t0) / 86400)}`]));
  }
}

// ─────────────────────────────────────── navigation
// Views are addressed by the URL hash: #fermenter, #tracker, #batches/12, …
// so a view (or a batch) can be bookmarked and survives a reload.
const VIEWS = [...document.querySelectorAll(".view")].map(v => v.id.slice(5));
const NAV_KEY = "fmcff_nav";
// pages built by a script (empty in index.html): emptied when left. Else they stay in the document out of sight, and
// the next page finds their elements instead of its own (many pages use the same ids, e.g. the form of a tasting)
const BUILT = VIEWS.filter(v => !$("view-" + v).firstElementChild);

function routeView() {
  const v = location.hash.slice(1).split("/")[0];
  return VIEWS.includes(v) && (DEVICES || !DEVICE_VIEWS.includes(v)) ? v : null;
}

function showView(name) {
  activeView = name;
  document.querySelectorAll(".view").forEach(v => { v.hidden = (v.id !== "view-" + name); });
  BUILT.forEach(v => { if (v !== name) $("view-" + v).replaceChildren(); });
  document.querySelectorAll(".navbtn").forEach(b => {
    const on = b.dataset.view === name;
    b.classList.toggle("active", on);
    if (on) b.closest(".navgroup").classList.remove("collapsed");   // never hide the current view
  });
  document.querySelectorAll("#tabbar [data-go]").forEach(b => {
    if (b.dataset.go === name) b.setAttribute("aria-current", "page"); else b.removeAttribute("aria-current");
  });
  toggleMenu(false);
  if (name === "fermenter") { fitCanvas(); pollLog(); pollStatus(); }
  else if (name === "tracker") { fitMoromi(); loadTrackerDevices().then(loadTrackerCfg); pollMoromi(); }
  pageOpened();                      // pages still loading stop (ui.js)
  // views in other files (brewing.js) render themselves on this event
  document.dispatchEvent(new CustomEvent("viewshown",
    { detail: { view: name, sub: location.hash.slice(1).split("/").slice(1) } }));
}

function route() {
  if (window.beforeRoute && !window.beforeRoute()) return;   // e.g. unsaved recipe edits
  const v = routeView();
  if (!v) {                          // no / unknown hash: the start page
    location.replace("#home");
    return;                          // replace() fires hashchange → route() again
  }
  window.scrollTo(0, 0);
  showView(v);
}
window.addEventListener("hashchange", route);

document.querySelectorAll(".navbtn, #tabbar [data-go]").forEach(b => b.onclick = () => {
  const v = b.dataset.view || b.dataset.go;
  if (location.hash === "#" + v) route();   // e.g. back from a batch to the list
  else location.hash = v;
});
// the whole menu on a phone (More in the bar at the bottom)
function toggleMenu(open) {
  $("sidenav").classList.toggle("open", open);
  $("navToggle").setAttribute("aria-expanded", String(open));
  document.body.style.overflow = open ? "hidden" : "";
}
$("navToggle").onclick = () => toggleMenu(!$("sidenav").classList.contains("open"));
// collapsible menu groups, remembered per browser
try {
  const collapsed = JSON.parse(localStorage.getItem(NAV_KEY) || "[]");
  document.querySelectorAll(".navgroup").forEach(g =>
    g.classList.toggle("collapsed", collapsed.includes(g.dataset.group)));
} catch (e) { /* ignore */ }
document.querySelectorAll(".navhead").forEach(h => h.onclick = () => {
  h.parentElement.classList.toggle("collapsed");
  localStorage.setItem(NAV_KEY, JSON.stringify(
    [...document.querySelectorAll(".navgroup.collapsed")].map(g => g.dataset.group)));
});

// ─────────────────────────────────────── profile editor
function pointRow(pt) {
  pt = pt || { t: 0, name: "", setpoints: {} };
  const sp = pt.setpoints || {};
  const nameVal = escH(pt.name || "");
  const tr = document.createElement("tr");
  tr.innerHTML =
    `<td><input type="number" step="0.5" class="pt-t" value="${(pt.t || 0) / 3600}"></td>` +
    `<td><input type="text" class="pt-name" placeholder="e.g. Kirikaeshi" value="${nameVal}"></td>` +
    TEMP_FIELDS.map(([k]) => `<td><input type="number" step="0.1" data-k="${k}" value="${sp[k] ?? ""}"></td>`).join("") +
    `<td><button class="rm">✕</button></td>`;
  tr.querySelector(".rm").onclick = () => tr.remove();
  return tr;
}
async function loadProfile() {
  const d = await (await fetch("/api/profile")).json();
  profBody.innerHTML = "";
  (d.points || []).forEach(p => profBody.appendChild(pointRow(p)));
  if (!profBody.children.length) profBody.appendChild(pointRow());
  lockView(profBody);                       // below read & write: the running profile, read only
}
function collectProfile() {
  const points = [];
  [...profBody.children].forEach(tr => {
    const t = (parseFloat(tr.querySelector(".pt-t").value) || 0) * 3600;
    const name = tr.querySelector(".pt-name").value.trim();
    const sp = {};
    tr.querySelectorAll("input[data-k]").forEach(inp => {
      if (inp.value !== "") { const v = parseFloat(inp.value); if (!isNaN(v)) sp[inp.dataset.k] = v; }
    });
    points.push({ t, name, setpoints: sp });
  });
  return points;
}
async function saveProfile() {
  const ok = await send("/api/profile", { points: collectProfile() });
  if (ok) flash($("saveProf"));
  return ok;
}

// ─────────────────────────────────────── calendar export (.ics)
const pad2 = n => ("0" + n).slice(-2);
const icsTime = e => {
  const d = new Date(e * 1000);
  return d.getUTCFullYear() + pad2(d.getUTCMonth() + 1) + pad2(d.getUTCDate()) + "T" +
         pad2(d.getUTCHours()) + pad2(d.getUTCMinutes()) + pad2(d.getUTCSeconds()) + "Z";
};
const icsEsc = s => String(s).replace(/\\/g, "\\\\").replace(/;/g, "\\;").replace(/,/g, "\\,").replace(/\n/g, "\\n");

function stepDesc(p) {
  const sp = p.setpoints || {}, parts = [];
  if (sp.target != null)
    parts.push(`target ${sp.target} C`);
  if (sp.temp_upper != null) parts.push(`fan above ${sp.temp_upper} C`);
  if (sp.rh_lower != null || sp.rh_upper != null)
    parts.push(`RH ${sp.rh_lower ?? "?"}-${sp.rh_upper ?? "?"} %`);
  return "Stir the substrate / redistribute moisture." + (parts.length ? " Setpoints: " + parts.join(", ") : "");
}

function buildICS(points, startEpoch) {
  let ics = "BEGIN:VCALENDAR\r\nVERSION:2.0\r\n" +
            "PRODID:-//FermentiMcFermentiFace//Fermenter//EN\r\nCALSCALE:GREGORIAN\r\n";
  points.forEach((p, i) => {
    const title = p.name || ("Step " + (i + 1));
    ics += "BEGIN:VEVENT\r\n" +
      "UID:fmcff-" + startEpoch + "-" + i + "@fermentimcfermentiface\r\n" +
      "DTSTAMP:" + icsTime(startEpoch) + "\r\n" +
      "DTSTART:" + icsTime(startEpoch + (p.t || 0)) + "\r\n" +
      "DURATION:PT15M\r\n" +
      "SUMMARY:" + icsEsc("Koji: " + title) + "\r\n" +
      "DESCRIPTION:" + icsEsc(stepDesc(p)) + "\r\n" +
      "BEGIN:VALARM\r\nTRIGGER:-PT5M\r\nACTION:DISPLAY\r\n" +
      "DESCRIPTION:" + icsEsc("Koji: " + title) + "\r\nEND:VALARM\r\n" +
      "END:VEVENT\r\n";
  });
  return ics + "END:VCALENDAR\r\n";
}

function download(name, text, mime) {
  const url = URL.createObjectURL(new Blob([text], { type: mime }));
  const a = document.createElement("a"); a.href = url; a.download = name; a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1500);
}

// ─────────────────────────────────────── manual setpoints
function manualForm(m) {
  const el = $("manualForm"); el.innerHTML = "";
  MANUAL_GROUPS.forEach(([title, fields]) => {
    const g = document.createElement("div"); g.className = "mgroup";
    let html = `<h3>${title}</h3>`;
    fields.forEach(([k, lbl, isBool]) => {
      html += isBool
        ? `<label class="chk"><input type="checkbox" data-k="${k}" ${m[k] ? "checked" : ""}> ${lbl}</label>`
        : `<label>${lbl}<input type="number" step="0.1" data-k="${k}" value="${m[k] ?? ""}"></label>`;
    });
    g.innerHTML = html;
    el.appendChild(g);
  });
}
async function loadManual() { manualForm(await (await fetch("/api/manual")).json()); }
async function saveManual() {
  const out = {};
  document.querySelectorAll("#manualForm [data-k]").forEach(inp => {
    if (inp.type === "checkbox") out[inp.dataset.k] = inp.checked ? 1 : 0;
    else { const v = parseFloat(inp.value); if (!isNaN(v)) out[inp.dataset.k] = v; }
  });
  if (await send("/api/manual", out)) flash($("saveManual"));
}

// ─────────────────────────────────────── wiring + loops
$("addPoint").onclick = () => profBody.appendChild(pointRow());
$("saveProf").onclick = saveProfile;
$("startProf").onclick = async () => {
  if (!confirm("Start the profile now? It begins running immediately and an .ics file is downloaded.")) return;
  if (!await saveProfile() || !await send("/api/profile/start")) { pollStatus(); return; }
  const d = await (await fetch("/api/profile")).json();
  pollStatus();
  const startEpoch = d.started_at || (Date.now() / 1000);
  if (d.points && d.points.length) download("koji-profil.ics", buildICS(d.points, startEpoch), "text/calendar");
};
$("stopProf").onclick = async () => {
  if (!confirm("Really stop the profile?")) return;
  await send("/api/profile/stop");
  pollStatus();
};
$("dlIcs").onclick = async () => {
  const st = await (await fetch("/api/status")).json();
  const startEpoch = (st.profile && st.profile.started_at) || (Date.now() / 1000);
  const points = collectProfile();
  if (points.length) download("koji-profil.ics", buildICS(points, startEpoch), "text/calendar");
  else alert("No steps yet.");
};
$("saveManual").onclick = saveManual;
if ($("resetManual")) $("resetManual").onclick = async () => {
  if (!confirm("Reset settings to factory defaults?")) return;
  if (!await send("/api/manual/reset")) return;
  await loadManual();
  flash($("resetManual"));
};

// profile library (save/load/delete named profiles)
async function loadProfiles() {
  const sel = $("profSelect"); if (!sel) return;
  const names = await (await fetch("/api/profiles")).json();
  const cur = sel.value;
  sel.innerHTML = '<option value="">— saved profile —</option>' +
    names.map(n => `<option>${escH(n)}</option>`).join("");
  if (names.includes(cur)) sel.value = cur;
}
if ($("loadProf")) $("loadProf").onclick = async () => {
  const name = $("profSelect").value; if (!name) return;
  const d = await (await fetch("/api/profiles/" + encodeURIComponent(name))).json();
  profBody.innerHTML = "";
  (d.points || []).forEach(p => profBody.appendChild(pointRow(p)));
  if (!profBody.children.length) profBody.appendChild(pointRow());
};
if ($("saveAsProf")) $("saveAsProf").onclick = async () => {
  const name = (prompt("Save profile as:") || "").trim(); if (!name) return;
  if (!await send("/api/profiles/" + encodeURIComponent(name), { points: collectProfile() })) return;
  await loadProfiles(); $("profSelect").value = name;
};
if ($("delProf")) $("delProf").onclick = async () => {
  const name = $("profSelect").value;
  if (!name || !confirm("Delete profile: " + name + " ?")) return;
  await send("/api/profiles/" + encodeURIComponent(name), null, "DELETE");
  await loadProfiles();
};

$("logToggle").onclick = async () => { await send("/api/logging/toggle"); pollStatus(); };
const saveFile = href => window.saveFile ? window.saveFile(href) : (location.href = href);   // desktop.js: as a download
$("csvExport").onclick = () => saveFile("/api/export.csv");
$("plotReset").onclick = async () => {
  if (!confirm("Permanently delete all logged data (plot + CSV)?")) return;
  await send("/api/log/reset");
  pollLog();
};

function powerScreen(title, note) {
  document.body.innerHTML =
    `<div style="padding:3rem;font-family:system-ui;color:#e6e9ee;` +
    `background:#0f1216;min-height:100vh"><h1>${title}</h1><p>${note}</p></div>`;
}
async function powerAction(action) {
  const r = await fetch("/api/power/" + action, { method: "POST" });
  const d = await r.json().catch(() => ({}));
  if (!r.ok || !d.ok) { alert("Failed: " + (d.error || "HTTP " + r.status)); return false; }
  return true;
}
// Power buttons only where the service user may run poweroff/reboot (a
// dedicated Pi with the sudoers rule) — not in the server container.
async function checkPower() {
  const d = await fetch("/api/power").then(r => r.json()).catch(() => ({}));
  $("btnReboot").disabled = $("btnShutdown").disabled = !d.available;
  $("powerNote").hidden = !!d.available;
}
document.addEventListener("viewshown", e => { if (e.detail.view === "system") checkPower(); });
$("btnShutdown").onclick = async () => {
  if (!confirm("Really shut the Pi down?")) return;
  if (!await powerAction("shutdown")) return;
  powerScreen("⏻ Pi is shutting down …",
    "Wait until the green LED on the Pi is off — then it is safe to cut the power.");
};
$("btnReboot").onclick = async () => {
  if (!confirm("Reboot the Pi?")) return;
  if (!await powerAction("reboot")) return;
  powerScreen("↻ Pi is rebooting …", "This page reloads once the Pi is back.");
  let down = false;                       // reload only after it was gone once
  const t = setInterval(async () => {
    const up = await fetch("/api/status", { cache: "no-store" }).then(r => r.ok, () => false);
    if (!up) down = true;
    else if (down) { clearInterval(t); location.reload(); }
  }, 3000);
};

ranges.querySelectorAll("button").forEach(b => b.onclick = () => {
  ranges.querySelectorAll("button").forEach(x => x.classList.remove("active"));
  b.classList.add("active"); rangeMin = +b.dataset.min; pollLog();
});
$("mRanges").querySelectorAll("button").forEach(b => b.onclick = () => {
  $("mRanges").querySelectorAll("button").forEach(x => x.classList.remove("active"));
  b.classList.add("active"); mRangeMin = +b.dataset.min; pollMoromi();
});
$("mCsv").onclick = () => {
  saveFile("/api/track/export.csv?device=" + encodeURIComponent(mDevice));
};
$("mPlotReset").onclick = async () => {
  // Name the device — with several trackers this button is easy to misfire.
  if (!confirm(`Permanently delete all readings of tracker "${mDevice}" (plot + CSV)?`)) return;
  await send("/api/track/reset?device=" + encodeURIComponent(mDevice));
  await loadTrackerDevices();
  pollMoromi();
};

// ─────────────────────────────────────── tracker device picker
async function loadTrackerDevices() {
  const sel = $("mDevice");
  if (!sel || !DEVICES) return;
  let devs = [];
  try { devs = await (await fetch("/api/track/devices")).json(); } catch (e) { /* keep last */ }
  if (!devs.length) devs = [mDevice];
  if (!devs.includes(mDevice)) mDevice = devs[0];
  sel.innerHTML = devs.map(d =>
    `<option value="${escH(d)}"${d === mDevice ? " selected" : ""}>${escH(d)}</option>`).join("");
  sel.hidden = devs.length < 2;      // only clutter the head once there are several
}
if ($("mDevice")) {
  $("mDevice").onchange = e => {
    mDevice = e.target.value;
    localStorage.setItem("fmcff_tracker", mDevice);
    mRows = []; mPlot = null;
    loadTrackerCfg();
    pollMoromi();
  };
}

// ─────────────────────────────────────── tracker settings (per device)
// Loaded on tab switch / device change only, so a poll never overwrites what
// you're typing.
async function loadTrackerCfg() {
  let c;
  try { c = await (await fetch("/api/track/config?device=" + encodeURIComponent(mDevice))).json(); }
  catch (e) { return; }
  const opts = TRACKER_INTERVALS.includes(c.interval_s)
    ? TRACKER_INTERVALS : [...TRACKER_INTERVALS, c.interval_s].sort((a, b) => a - b);
  $("mcInterval").innerHTML = opts.map(s =>
    `<option value="${s}"${s === c.interval_s ? " selected" : ""}>${fmtInterval(s)}</option>`).join("");
  $("mcOffset").value = c.offset ? c.offset : "";
  $("mcMin").value = c.alarm_min ?? "";
  $("mcMax").value = c.alarm_max ?? "";
}
$("mcSave").onclick = async () => {
  const lo = $("mcMin").value, hi = $("mcMax").value;
  if (lo !== "" && hi !== "" && +lo >= +hi) { alert("Alarm min must be below max."); return; }
  if (!await send("/api/track/config?device=" + encodeURIComponent(mDevice),
                  { interval_s: +$("mcInterval").value, offset: $("mcOffset").value, alarm_min: lo, alarm_max: hi })) return;
  flash($("mcSave"));
  await loadTrackerCfg();
  pollMoromi();
};
$("mMeasure").onclick = async () => {
  if (!await send("/api/track/measure?device=" + encodeURIComponent(mDevice))) return;
  const b = $("mMeasure"), t = b.textContent;
  b.textContent = "✓ requested"; setTimeout(() => b.textContent = t, 2000);
  setTimeout(pollMoromi, 4000);      // usually there by then (heartbeat ≤ 10 s)
  setTimeout(pollMoromi, 12000);
};

// temperature-scale control (auto / manual), persisted in the browser
const SCALE_KEY = "koji_tscale";
try {
  const s = JSON.parse(localStorage.getItem(SCALE_KEY) || "null");
  if (s) { scaleMode = s.mode || "auto"; scaleTmin = s.tmin ?? 20; scaleTmax = s.tmax ?? 40; }
} catch (e) { /* ignore */ }
function saveScale() {
  localStorage.setItem(SCALE_KEY, JSON.stringify({ mode: scaleMode, tmin: scaleTmin, tmax: scaleTmax }));
}
if ($("scaleManual")) {
  const sm = $("scaleManual"), si = $("scaleInputs"), s0 = $("scaleTmin"), s1 = $("scaleTmax");
  const syncScaleUI = () => {
    sm.checked = scaleMode === "manual"; si.hidden = scaleMode !== "manual";
    s0.value = scaleTmin; s1.value = scaleTmax;
  };
  sm.onchange = () => { scaleMode = sm.checked ? "manual" : "auto"; syncScaleUI(); saveScale(); drawChart(lastRows); };
  s0.onchange = () => { scaleTmin = parseFloat(s0.value); if (isNaN(scaleTmin)) scaleTmin = 0; saveScale(); drawChart(lastRows); };
  s1.onchange = () => { scaleTmax = parseFloat(s1.value); if (isNaN(scaleTmax)) scaleTmax = 40; saveScale(); drawChart(lastRows); };
  syncScaleUI();
}

// series visibility (legend checkboxes), persisted in the browser
const SHOW_KEY = "fmcff_series";
try {
  const v = JSON.parse(localStorage.getItem(SHOW_KEY) || "null");
  if (v) { Object.assign(show, v.show || {}); Object.assign(mShow, v.mShow || {}); }
} catch (e) { /* ignore */ }
function saveShow() { localStorage.setItem(SHOW_KEY, JSON.stringify({ show, mShow })); }

function wireSeries(attr, state, redraw) {
  document.querySelectorAll(`[${attr}]`).forEach(cb => {
    const key = cb.getAttribute(attr);
    cb.checked = state[key] !== false;
    cb.closest("label").classList.toggle("off", !cb.checked);
    cb.onchange = () => {
      state[key] = cb.checked;
      cb.closest("label").classList.toggle("off", !cb.checked);
      saveShow(); redraw();
    };
  });
}
wireSeries("data-series",  show,  () => drawChart(lastRows));
wireSeries("data-mseries", mShow, () => drawMoromi(mRows));

window.addEventListener("resize", () => {
  if (activeView === "fermenter") { fitCanvas(); pollLog(); }
  else if (activeView === "tracker") { fitMoromi(); pollMoromi(); }
});

// ─────────────────────────────────────── foldable cards, units in table heads
// Every card with an <h2> title folds by a click on the title; folded cards are
// remembered per browser (view + title). Table heads "Name [unit]" show the unit
// on a line of its own (narrower columns). Both also apply to cards and tables
// rendered later (brewing.js), via a MutationObserver.
const FOLD_KEY = "fmcff_folded";
const folded = () => { try { return new Set(JSON.parse(localStorage.getItem(FOLD_KEY) || "[]")); } catch (e) { return new Set(); } };
function foldKey(card) {
  const h = card.querySelector(":scope > .card-head h2"), v = card.closest(".view");
  return h ? (v ? v.id.slice(5) : "") + ":" + h.textContent.trim() : null;
}
function setFold(card, on) {
  card.classList.toggle("folded", on);
  const h = card.querySelector(":scope > .card-head h2");
  if (h) h.setAttribute("aria-expanded", String(!on));
}
function decorate(root) {
  if (!(root instanceof Element)) return;
  const cards = root.matches(".card") ? [root] : [...root.querySelectorAll(".card")];
  if (cards.length) {
    const f = folded();
    cards.forEach(card => {
      const head = card.querySelector(":scope > .card-head"), h = head && head.querySelector("h2");
      if (!h || card.classList.contains("foldable")) return;
      card.classList.add("foldable");
      [...head.children].forEach(ch => ch.classList.toggle("ftitle", ch === h || ch.contains(h)));
      h.setAttribute("role", "button"); h.tabIndex = 0;
      setFold(card, f.has(foldKey(card)));
    });
  }
  const ths = root.matches("th") ? [root] : [...root.querySelectorAll("th")];
  ths.forEach(th => {
    if (th.children.length || th.dataset.unit) return;
    const m = th.textContent.match(/^(.*\S)\s+(\[[^\]]+\])$/);
    if (!m) return;
    th.dataset.unit = "1";
    th.textContent = m[1];
    const u = document.createElement("span");
    u.className = "u"; u.textContent = m[2];
    th.appendChild(u);
  });
}
function toggleFold(card) {
  const on = !card.classList.contains("folded"), k = foldKey(card), f = folded();
  setFold(card, on);
  if (k) { if (on) f.add(k); else f.delete(k); localStorage.setItem(FOLD_KEY, JSON.stringify([...f])); }
  if (!on) window.dispatchEvent(new Event("resize"));   // charts drawn while folded need their width
}
document.addEventListener("click", e => {
  const h = e.target.closest(".card.foldable > .card-head h2");
  if (h) toggleFold(h.closest(".card"));
});
document.addEventListener("keydown", e => {
  if (e.key !== "Enter" && e.key !== " ") return;
  const h = e.target.closest && e.target.closest(".card.foldable > .card-head h2");
  if (h) { e.preventDefault(); toggleFold(h.closest(".card")); }
});
decorate(document.body);
new MutationObserver(ms => ms.forEach(m => m.addedNodes.forEach(decorate)))
  .observe(document.querySelector("main"), { childList: true, subtree: true });

if (DEVICES) { loadProfile(); loadManual(); loadProfiles(); loadTrackerDevices(); }
const PREF = window.PREFS || {};
document.querySelectorAll('input[name="prefMode"]').forEach(el => { el.checked = el.value === (PREF.mode || "normal"); });
$("prefLots").checked = !!PREF.lots_required;
$("prefLots").disabled = PREF.mode !== "pro";
const savePrefs = async (body, reload = true) => {
  try {
    const r = await fetch("/api/prefs", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    if (!r.ok) throw new Error("HTTP " + r.status);
    if (reload) location.reload(); else Object.assign(PREF, await r.json());
  } catch (e) { alert("Could not save: " + e.message); location.reload(); }
};
// the parts of the dashboard (devices, brewing, sensory): at least one stays on
const PARTS = { prefDevices: "devices", prefBrewing: "brewing", prefSensory: "sensory" };
Object.entries(PARTS).forEach(([id, k]) => {
  $(id).checked = PREF[k] !== false;
  $(id).onchange = () => {
    if (!Object.keys(PARTS).some(x => $(x).checked)) { $(id).checked = true; alert("Keep at least one part on."); return; }
    savePrefs({ [k]: $(id).checked });
  };
});
document.querySelectorAll('input[name="prefMode"]').forEach(el => el.onchange = () => savePrefs({ mode: el.value }));
$("prefLots").onchange = () => savePrefs({ lots_required: $("prefLots").checked }, false);
document.querySelectorAll('input[name="prefTheme"]').forEach(el => {
  el.checked = el.value === (PREF.theme || "dark");
  el.onchange = () => savePrefs({ theme: el.value });
});
document.querySelectorAll('input[name="prefUnits"]').forEach(el => {
  el.checked = el.value === (PREF.units || "auto");
  el.onchange = () => savePrefs({ units: el.value });
});

// light / dark: the button at the foot of the menu picks this browser's colours (index.html applies them before the first paint);
// a change redraws the current view, whose charts read the theme's colours as they draw
const THEME_NAMES = { "": "as the dashboard", auto: "auto", light: "light", dark: "dark" };
function themeLabel() {
  const own = window.THEME.own, eff = document.documentElement.dataset.theme;
  $("themeLbl").textContent = own ? THEME_NAMES[own] : "";
  $("themeBtn").title = `Colours of this browser: ${THEME_NAMES[own]}${own === "auto" || !own ? ` (now ${eff})` : ""}. Click to change.`;
  if ($("themeOwn")) $("themeOwn").textContent = `this browser: ${THEME_NAMES[own]}${own ? "" : ` (${THEME_NAMES[window.THEME.def]})`}.`;
}
$("themeBtn").onclick = () => {
  const order = ["", "auto", "light", "dark"], next = order[(order.indexOf(window.THEME.own) + 1) % order.length];
  window.THEME.own = next;
  if (next) localStorage.setItem("fmcff_theme", next); else localStorage.removeItem("fmcff_theme");
  window.THEME.apply();
  document.dispatchEvent(new Event("themechange"));
};
document.addEventListener("themechange", () => { themeLabel(); if (activeView) showView(activeView); });
themeLabel();
pollStatus();
setInterval(pollStatus, 2000);
setInterval(pollLog, 8000);
setInterval(pollMoromi, 15000);
setInterval(loadTrackerDevices, 60000);   // a newly flashed node shows up on its own
// first route once brewing.js (loaded after this file) has registered its views
window.addEventListener("load", route);
