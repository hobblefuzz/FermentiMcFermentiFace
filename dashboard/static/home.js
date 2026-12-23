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
  const sgn = (x, d) => { if (x == null) return "–"; const r = +x.toFixed(d); return (r > 0 ? "+" : r < 0 ? "−" : "±") + fx(Math.abs(x), d); };
  const tile = (lbl, val, sub, cls) => `<div class="stat ${cls || ""}"><div class="lbl">${lbl}</div><div class="val">${val}</div>${sub ? `<div class="sub">${sub}</div>` : ""}</div>`;
  const card = (title, body, extra) => `<section class="card hmcard"><div class="card-head"><div class="htitle"><h2>${title}</h2></div>${extra || ""}</div>${body}</section>`;
  // a line of a card: icon, name with a line below, value at the right
  const row = (icon, name, sub, val, valsub, link, cls) => `<a class="hmrow ${cls || ""}" href="${esc(link)}">${icon ? `<span class="badge">${ico(icon)}</span>` : ""}
    <span class="hmtxt"><b>${name}</b>${sub ? `<span class="dim">${sub}</span>` : ""}</span><span class="hmval">${val}${valsub ? `<span class="dim">${valsub}</span>` : ""}</span></a>`;
  const plural = (n, one, many) => `${n === 1 ? "one" : n} ${n === 1 ? one : many || one + "s"}`;
  const cap = t => t.charAt(0).toUpperCase() + t.slice(1);
  const dayName = ts => {
    const d = new Date(ts * 1000), t = new Date(); t.setHours(0, 0, 0, 0);
    const n = Math.round((new Date(d.getFullYear(), d.getMonth(), d.getDate()) - t) / 86400000);
    return n === 0 ? "Today" : n === 1 ? "Tomorrow" : d.toLocaleDateString("en-GB", { weekday: "long" }) + " " + dm(ts);
  };

  // ───────── cards
  function head(D) {
    const t0 = new Date(); t0.setHours(24, 0, 0, 0);
    const run = (D.batches || []).length, today = (D.tasks || []).filter(t => t.ts * 1000 < t0).length;
    const sum = [run ? `${plural(run, "batch", "batches")} running` : "", today ? `${plural(today, "task")} today` : ""].filter(Boolean).join(", ");
    return `<div class="pagehead"><div><h1>${new Date().toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long" })}</h1>${sum ? `<p>${cap(sum)}</p>` : ""}</div>
      ${run ? `<div class="headbtns widebtn"><button class="go need-doc" data-log>${ico("plus")}Log measurement</button></div>` : ""}</div>`;
  }

  function attention(D) {
    if (!D.attention.length) return "";
    const bad = D.attention.some(a => a.level === "bad");
    return `<section class="hmattn${bad ? " bad" : ""}">${tokkuri({ mood: "alarm" }, { size: 44, glaze: "var(--glaze)", clay: "var(--clay)", label: "Attention" })}<ul class="hmlist">${D.attention.map(a =>
      `<li class="${a.level}"><a href="${esc(a.link)}">${ico(a.level === "bad" ? "bad" : "warn")}<span>${esc(a.text)}</span></a></li>`).join("")}</ul></section>`;
  }

  function batches(D) {
    if (!D.batches || !D.batches.length) return "";
    const soon = new Set((D.tasks || []).map(t => t.batch_id + "/" + t.name));
    return D.batches.map(b => {
      const p = batchProgress(b), link = `#batches/${b.id}/moromi`;
      const when = [b.moromi_day ? `Moromi day ${b.moromi_day}` : `Day ${b.day}`,
                    b.pressed ? "pressed" : b.target_date ? `forecast end ${dm(b.target_date)}${b.abv_at_target != null ? ` at ~${fx(b.abv_at_target, 1)} % ABV` : ""}` : ""].filter(Boolean).join(", ");
      // delta_be: the drop per day by fermentation (positive while Baumé falls)
      const nums = b.last_measurement ? [
        tile("Baumé", fx(b.baume, 1), b.delta_be != null ? `${sgn(-b.delta_be, 2)} per day` : ""),
        tile("ABV", b.abv != null ? `${fx(b.abv, 1)} <small>%</small>` : "–", `measured ${ago(b.last_measurement)}`),
        tile("SMV", b.smv != null ? sgn(b.smv, 0) : "–")] : [];
      if (b.tracker) nums.push(tile("Temperature", b.temp != null ? `${fx(b.temp, 1)} <small>°C</small>` : "–",
        b.tracker_online === false ? `<span class="bad">${esc(b.tracker)}: no signal</span>` : `${esc(b.tracker)}${b.temp_ts ? " · " + ago(b.temp_ts) : ""}`,
        b.tracker_online === false ? "alarm" : ""));
      return `<section class="card hmbatch"><a class="hmbhead" href="${link}">${flask(84, "running", p)}
          <span class="hmtxt"><b>${esc(b.name)}</b><span class="dim">${when}</span>
          ${p != null ? `<span class="prog"><i style="width:${Math.round(100 * p)}%"></i></span>` : ""}</span></a>
        ${nums.length ? `<div class="stats">${nums.join("")}</div>` : ""}${b.last_measurement ? "" : '<p class="hint">No measurement yet.</p>'}
        ${(b.warnings || []).length ? `<div class="problems">${b.warnings.map(esc).join("<br>")}</div>` : ""}
        ${b.next_task && !soon.has(b.id + "/" + b.next_task) ? `<p class="hint">Next: ${esc(b.next_task)}${b.next_task_time ? ` · ${dayName(b.next_task_time)} ${hm(b.next_task_time)}` : ""}</p>` : ""}
      </section>`;
    }).join("");
  }

  function upcoming(D) {
    const tasks = D.tasks || [], tm = D.timers || [];
    if (!tasks.length && !tm.length) return "";
    let h = "", last = "";
    if (tm.length) h += `<div class="hmday">Timers</div>${tm.map(t =>
      `<div class="hmtask"><span class="hmchk">${ico("timer")}</span><span class="hmtxt">${t.batch_id ? `<a href="#batches/${t.batch_id}/rice">${esc(t.label)}</a>` : `<b>${esc(t.label)}</b>`}</span>
        <span class="hmtime" data-tdisp="${esc(t.id)}"></span></div>`).join("")}`;
    for (const t of tasks) {
      const dn = dayName(t.ts);
      if (dn !== last) { h += `<div class="hmday">${esc(dn)}</div>`; last = dn; }
      const time = hm(t.ts) === "00:00" ? "" : hm(t.ts);
      const chk = t.action
        ? `<a class="btnlink" href="#batches/${t.batch_id}/stages" title="Done when its entry is logged on the batch page">Log</a>`
        : `<input type="checkbox" class="check hmDone" data-b="${t.batch_id}" data-t="${esc(t.id)}" title="mark as done" aria-label="Done: ${esc(t.name)}"${CAN("document") ? "" : " disabled"}>`;
      h += `<div class="hmtask"><span class="hmchk">${chk}</span>
        <span class="hmtxt"><b>${esc(t.name)}</b>${t.temp ? `<span class="dim">${esc(t.temp)}</span>` : ""}${t.amounts_text ? `<span class="dim">${esc(t.amounts_text)}</span>` : ""}
          <a class="dim" href="#batches/${t.batch_id}/stages">${esc(t.batch)}</a></span>
        <span class="hmtime">${time}</span></div>`;
    }
    return card("Coming up", h);
  }

  function devices(D) {
    const d = D.devices;
    if (!d) return "";
    const f = d.fermenter, tr = Object.entries(d.trackers || {});
    let h = "";
    if (f && f.seen) h += row("fermenter", "Fermenter",
      f.online ? (f.profile_running ? esc(f.step || "profile running") : "no profile running") : `<span class="bad">offline · ${ago(f.seen)}</span>`,
      f.core != null ? `${fx(f.core, 1)} °C` : "–", [f.chamber != null ? `chamber ${fx(f.chamber, 1)} °C` : "", f.rh != null ? `${fx(f.rh, 0)} % RH` : ""].filter(Boolean).join(" · "),
      "#fermenter", f.chamber_alarm || f.core_fault || (!f.online && f.profile_running) ? "alarm" : "");
    h += tr.map(([dev, t]) => row("tracker", esc(dev), t.online ? (t.ts ? ago(t.ts) : "") : `offline${t.seen ? " · " + ago(t.seen) : ""}`,
      t.temp != null ? `${fx(t.temp, 1)} °C` : "–", t.online && t.rh != null ? `${fx(t.rh, 0)} % RH` : "", "#tracker",
      t.online && ((t.alarm_min != null && t.temp < t.alarm_min) || (t.alarm_max != null && t.temp > t.alarm_max)) ? "alarm" : "")).join("");
    return h ? card("Devices", h) : "";
  }

  function tastings(D) {
    const T = D.tastings;
    if (!T || !T.length) return "";
    return card("Latest tastings", T.map(t => row("", esc(t.name),
      `${esc([dm(t.ts), t.taster, t.aromas.join(", "), t.ssi].filter(Boolean).join(" · "))}${t.faults.length ? ` <span class="bad">${esc(t.faults.join(", "))}</span>` : ""}`,
      t.rating != null ? fx(t.rating, 0) : "", t.rating != null ? "of 10" : "", t.link)).join(""), '<a class="cardlink" href="#sensory">All</a>');
  }

  function cellar(D) {
    const k = D.cellar;
    if (!k || (!k.bottles && !k.soon.length)) return "";
    return card("Sake cellar", row("bottle", plural(k.sakes, "sake").replace("one", "1"), "", `${fx(k.bottles, 0)}`, k.bottles === 1 ? "bottle" : "bottles", "#sensory")
      + (k.soon.length ? `<div class="hmday">To drink soon</div>${k.soon.map(x =>
        row("", esc(x.name), `<span class="${x.status === "expired" ? "bad" : "warnc"}">drink by ${isoDay(x.drink_by)}${x.status === "expired" ? " (passed)" : ""}</span>`, fx(x.left, 0), "left", `#sensory/${x.sake_id}`)).join("")}` : ""),
      '<a class="cardlink" href="#sensory">All</a>');
  }

  function empty(D) {
    const p = D.parts, go = [];
    if (p.brewing) go.push(`<a href="#batches">Batches</a>: plan and start a batch`);
    if (p.sensory) go.push(`<a href="#sensory">Sakes &amp; tastings</a>: add a sake you tasted or bought`);
    if (p.devices) go.push(`<a href="#fermenter">Fermenter</a> and <a href="#tracker">Tracker</a>: the devices`);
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
      const B = batches(D), cols = [upcoming(D), devices(D) + tastings(D) + cellar(D)].filter(Boolean);
      vh.innerHTML = head(D) + attention(D) + B + (cols.length ? `<div class="hmgrid">${cols.map(c => `<div>${c}</div>`).join("")}</div>`
        : B || D.attention.length ? "" : empty(D));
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
