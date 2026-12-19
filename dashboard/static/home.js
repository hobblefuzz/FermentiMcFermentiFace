"use strict";
// Home page (home.py, GET /api/home): the start page. Cards only when they have something to show: what needs
// attention, the running batches, the tasks of the next days (tick them off here) and running timers, the devices,
// the latest tastings, the sake cellar. The parts switched off under System → Settings are left out.
(() => {
  const { $, esc, fx, api, fail } = window.brewingKit;
  const vh = $("view-home");
  const REFRESH_S = 30;
  let timer = null, busy = false;

  const pad = n => String(n).padStart(2, "0");
  const dm = ts => { const d = new Date(ts * 1000); return `${pad(d.getDate())}.${pad(d.getMonth() + 1)}.`; };
  const hm = ts => { const d = new Date(ts * 1000); return `${pad(d.getHours())}:${pad(d.getMinutes())}`; };
  const isoDay = s => s ? s.split("-").reverse().join(".") : "–";
  const ago = ts => {
    const s = Date.now() / 1000 - ts;
    return s < 90 ? "just now" : s < 5400 ? `${Math.round(s / 60)} min ago` : s < 129600 ? `${Math.round(s / 3600)} h ago` : `${Math.round(s / 86400)} days ago`;
  };
  const sgn = (x, d) => x == null ? "–" : (x > 0 ? "+" : x < 0 ? "−" : "±") + fx(Math.abs(x), d);
  const tile = (lbl, val, sub, cls) => `<div class="stat ${cls || ""}"><div class="lbl">${lbl}</div><div class="val">${val}</div>${sub ? `<div class="sub">${sub}</div>` : ""}</div>`;
  const card = (title, body, extra) => `<section class="card hmcard"><div class="card-head"><div class="htitle"><h2>${title}</h2></div>${extra || ""}</div>${body}</section>`;
  const dayName = ts => {
    const d = new Date(ts * 1000), t = new Date(); t.setHours(0, 0, 0, 0);
    const n = Math.round((new Date(d.getFullYear(), d.getMonth(), d.getDate()) - t) / 86400000);
    return n === 0 ? "Today" : n === 1 ? "Tomorrow" : d.toLocaleDateString("en-GB", { weekday: "long" }) + " " + dm(ts);
  };

  // ───────── cards
  function attention(D) {
    if (!D.attention.length) return "";
    return `<section class="card hmattn"><ul class="hmlist">${D.attention.map(a =>
      `<li class="${a.level}"><span class="hmico">${a.level === "bad" ? "⛔" : "⚠"}</span><a href="${esc(a.link)}">${esc(a.text)}</a></li>`).join("")}</ul></section>`;
  }

  function batches(D) {
    if (!D.batches || !D.batches.length) return "";
    return card("Running batches", D.batches.map(b => {
      const when = b.moromi_day ? `moromi day ${b.moromi_day} · day ${b.day}` : `day ${b.day}`;
      const temp = b.tracker
        ? tile("Temperature", b.temp != null ? `${fx(b.temp, 1)} °C` : "–",
               b.tracker_online === false ? `<span class="bad">${esc(b.tracker)}: no signal</span>` : `${esc(b.tracker)}${b.temp_ts ? " · " + ago(b.temp_ts) : ""}`,
               b.tracker_online === false ? "alarm" : "")
        : "";
      // delta_be: the drop per day by fermentation (positive while Baumé falls)
      const end = b.target_date ? tile("Forecast end", dm(b.target_date), b.abv_at_target != null ? `ABV ~${fx(b.abv_at_target, 1)} %` : "") : "";
      return `<div class="hmbatch">
        <div class="hmbhead"><a href="#batches/${b.id}/moromi"><b>${esc(b.name)}</b></a><span class="dim">${when}</span></div>
        <div class="stats">
          ${tile("Baumé", fx(b.baume, 1), b.delta_be != null ? `${sgn(-b.delta_be, 2)} per day` : b.last_measurement ? "" : "no measurement yet")}
          ${tile("ABV", b.abv != null ? `${fx(b.abv, 1)} %` : "–", b.last_measurement ? `measured ${ago(b.last_measurement)}` : "")}
          ${temp}${end}
        </div>
        ${(b.warnings || []).length ? `<div class="problems">${b.warnings.map(w => "⚠ " + esc(w)).join("<br>")}</div>` : ""}
        ${b.next_task ? `<div class="sub hmnext">Next: ${esc(b.next_task)}${b.next_task_time ? ` · ${dayName(b.next_task_time)} ${hm(b.next_task_time)}` : ""}</div>` : ""}
      </div>`;
    }).join(""));
  }

  function upcoming(D) {
    const tasks = D.tasks || [], tm = D.timers || [];
    if (!tasks.length && !tm.length) return "";
    let h = "", last = "";
    if (tm.length) h += `<h3 class="subhead">Timers</h3><ul class="hmlist">${tm.map(t =>
      `<li><span class="hmico">⏱</span>${t.batch_id ? `<a href="#batches/${t.batch_id}/rice">${esc(t.label)}</a>` : esc(t.label)}
        <span class="hmtime" data-tdisp="${esc(t.id)}"></span></li>`).join("")}</ul>`;
    for (const t of tasks) {
      const dn = dayName(t.ts);
      if (dn !== last) { h += `<h3 class="subhead">${esc(dn)}</h3>`; last = dn; }
      const time = hm(t.ts) === "00:00" ? "" : hm(t.ts);
      const chk = t.action
        ? `<a class="btnlink" href="#batches/${t.batch_id}/stages" title="Done when its entry is logged on the batch page">Log</a>`
        : `<input type="checkbox" class="hmDone" data-b="${t.batch_id}" data-t="${esc(t.id)}" title="mark as done"${CAN("document") ? "" : " disabled"}>`;
      h += `<div class="hmtask"><span class="hmchk">${chk}</span><span class="hmtt">${time}</span>
        <span class="hmtn">${esc(t.name)}${t.temp ? ` <span class="dim">(${esc(t.temp)})</span>` : ""}
          ${t.amounts_text ? `<div class="dim">${esc(t.amounts_text)}</div>` : ""}</span>
        <a class="hmchip" href="#batches/${t.batch_id}/stages">${esc(t.batch)}</a></div>`;
    }
    return card("Coming up", h);
  }

  function devices(D) {
    const d = D.devices;
    if (!d) return "";
    const f = d.fermenter, tr = Object.entries(d.trackers || {});
    let h = "";
    if (f && f.seen) {
      h += `<a class="hmdev" href="#fermenter"><div class="stats">
        ${tile("Fermenter · core", f.core != null ? `${fx(f.core, 1)} °C` : "–", f.online ? (f.profile_running ? esc(f.step || "profile running") : "no profile running") : `<span class="bad">offline · ${ago(f.seen)}</span>`,
               f.chamber_alarm || f.core_fault || (!f.online && f.profile_running) ? "alarm" : f.profile_running ? "run" : "")}
        ${tile("Chamber", f.chamber != null ? `${fx(f.chamber, 1)} °C` : "–", f.rh != null ? `${fx(f.rh, 0)} % RH` : "")}
      </div></a>`;
    }
    if (tr.length) {
      h += `<div class="stats">${tr.map(([dev, t]) => `<a class="hmdev" href="#tracker">${tile(esc(dev),
        t.temp != null ? `${fx(t.temp, 1)} °C` : "–", t.online ? (t.rh != null ? `${fx(t.rh, 0)} % RH · ` : "") + (t.ts ? ago(t.ts) : "") : `<span class="dim">offline${t.seen ? " · " + ago(t.seen) : ""}</span>`,
        t.online && ((t.alarm_min != null && t.temp < t.alarm_min) || (t.alarm_max != null && t.temp > t.alarm_max)) ? "alarm" : "")}</a>`).join("")}</div>`;
    }
    return h ? card("Devices", h) : "";
  }

  function tastings(D) {
    const T = D.tastings;
    if (!T || !T.length) return "";
    return card("Latest tastings", `<div class="tablewrap"><table class="list hmtaste"><tbody>${T.map(t => `<tr>
      <td>${dm(t.ts)}</td>
      <td class="nm"><a href="${esc(t.link)}">${t.kind === "batch" ? "🍶 " : ""}${esc(t.name)}</a>${t.taster ? `<div class="dim">${esc(t.taster)}</div>` : ""}
        <div class="narrowonly">${esc(t.aromas.join(", "))}</div>${t.faults.length ? `<div class="bad narrowonly">${esc(t.faults.join(", "))}</div>` : ""}</td>
      <td class="nm wide">${esc(t.aromas.join(", "))}${t.faults.length ? `<div class="bad">${esc(t.faults.join(", "))}</div>` : ""}</td>
      <td class="nm dim wide">${esc(t.ssi || "")}</td>
      <td>${t.rating != null ? `<b>${fx(t.rating, 0)}</b><span class="dim">/10</span>` : ""}</td></tr>`).join("")}</tbody></table></div>`,
      `<div class="headbtns"><button data-go="#sensory">👃 All</button></div>`);
  }

  function cellar(D) {
    const k = D.cellar;
    if (!k || (!k.bottles && !k.soon.length)) return "";
    return card("Sake cellar", `<div class="stats">${tile("In the cellar", `${fx(k.bottles, 0)} bottle${k.bottles === 1 ? "" : "s"}`,
        `${k.sakes} sake${k.sakes === 1 ? "" : "s"}`)}</div>
      ${k.soon.length ? `<h3 class="subhead">To drink soon</h3><ul class="hmlist">${k.soon.map(x =>
        `<li class="${x.status === "expired" ? "bad" : "warn"}"><span class="hmico">🍶</span><a href="#sensory/${x.sake_id}">${esc(x.name)}</a>
          <span class="dim">${fx(x.left, 0)} · drink by ${isoDay(x.drink_by)}${x.status === "expired" ? " (passed)" : ""}</span></li>`).join("")}</ul>` : ""}`,
      `<div class="headbtns"><button data-go="#sensory">👃 Sakes</button></div>`);
  }

  function empty(D) {
    const p = D.parts, go = [];
    if (p.brewing) go.push(`<a href="#batches">🍶 Batches</a>: plan and start a batch`);
    if (p.sensory) go.push(`<a href="#sensory">👃 Sakes &amp; tastings</a>: add a sake you tasted or bought`);
    if (p.devices) go.push(`<a href="#fermenter">🌾 Fermenter</a> and <a href="#tracker">🫙 Tracker</a>: the devices`);
    return card("Welcome", `<p class="hint">Nothing to show here yet: running batches, the next tasks, the latest tastings and
      the sake cellar appear on this page as soon as there are some.</p><ul class="hmlist">${go.map(g => `<li>${g}</li>`).join("")}</ul>`);
  }

  // ───────── page
  async function load() {
    if (busy) return;
    busy = true;
    try {
      const D = await api("GET", "/api/home");
      if (location.hash.split("/")[0] !== "#home") return;
      const cards = [batches(D), upcoming(D), devices(D), tastings(D), cellar(D)].filter(Boolean);
      vh.innerHTML = attention(D) + (cards.length ? `<div class="hmgrid">${cards.join("")}</div>` : D.attention.length ? "" : empty(D));
      vh.querySelectorAll("[data-go]").forEach(b => b.onclick = () => { location.hash = b.dataset.go; });
      vh.querySelectorAll("input.hmDone").forEach(cb => cb.onchange = async () => {
        cb.disabled = true;
        try {
          await api("POST", `/api/batches/${cb.dataset.b}/events`, { kind: "task", data: { task: cb.dataset.t }, ts: Date.now() / 1000 });
          cb.closest(".hmtask").classList.add("done");
          setTimeout(load, 600);
        } catch (e) { cb.checked = false; cb.disabled = false; fail(e); }
      });
    } catch (e) {
      if (!vh.innerHTML) vh.innerHTML = card("Home", `<p class="hint bad">Could not load: ${esc(e.message || e)}</p>`);
    } finally { busy = false; }
  }

  document.addEventListener("viewshown", e => {
    clearInterval(timer);
    if (e.detail.view !== "home") return;
    load();
    timer = setInterval(() => { if (!document.hidden) load(); }, REFRESH_S * 1000);
  });
})();
