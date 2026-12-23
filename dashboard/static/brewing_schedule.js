"use strict";
// The schedule of a plan (sake/schedule.py): its tasks in the plan editor, the card of a batch; what a plan says
// about its end step and additions.
(() => {
  const kit = window.brewingKit;
  const { $, esc, fx, pad, fmtDate, localInput, api, fail, byOf, STAGE_BASES, setDirty, signed, WD } = kit;

  // ───────────────────────────────────────── end step and additions of a plan
  // the plan's end step (pressing, filtering, …): the stage of the task that logs the pressing (sake/plan.py end_name)
  const pressTask = p => ((p && p.tasks) || []).find(t => t.action === "press");
  const endName = p => { const t = pressTask(p); return t ? t.anchor : "Pressing"; };
  const isStep = s => !(+s.rice_pct || +s.koji_pct || +s.water_pct);      // a stage without rice and water
  const NO_PRESS = "No task logs the pressing: there is no pressing day for the forecast, and the steps after it "
    + "do not follow the pressing. Choose Pressing under Logs in the schedule.";
  // before saving / starting: a plan without a pressing task is allowed, but asked about
  // additions are added by tasks of the schedule (amounts "add:<id>", sake/schedule.py added_at)
  const addOf = t => t && typeof t.amounts === "string" && t.amounts.startsWith("add:") ? t.amounts.slice(4) : null;
  const firstStage = p => p.stages.length ? p.stages.reduce((a, s) => +s.day < +a.day ? s : a).name : null;
  const addedAt = (p, a) => {
    const t = (p.tasks || []).find(x => addOf(x) === a.id && p.stages.some(s => s.name === x.anchor));
    if (t) return { stage: t.anchor, offset: +t.offset, task: t.id };
    return { stage: STAGE_BASES.includes(a.basis) && p.stages.some(s => s.name === a.stage) ? a.stage : firstStage(p),
             offset: 0, task: null };
  };
  const unscheduled = p => (p.additions || []).filter(a => !addedAt(p, a).task);
  const NOT_SCHEDULED = list => `Not in the schedule: ${list.map(a => a.name || "(no name)").join(", ")} — counted as added `
    + "at its stage or the first one. Take over stages & additions in the schedule gives each a row.";
  // before saving / starting: no pressing task, additions without a task — allowed, but asked about
  const planWarnings = p => !(p.stages || []).length ? []
    : [...(pressTask(p) ? [] : [NO_PRESS]), ...(unscheduled(p).length ? [NOT_SCHEDULED(unscheduled(p))] : [])];
  const planOk = (p, what) => { const w = planWarnings(p); return !w.length || confirm(`${w.join("\n\n")}\n\n${what} anyway?`); };

  // ───────────────────────────────────────── schedule (sake/schedule.py)
  const TASKS_HELP = "Tasks hang on the start (day 0) or a stage, with an offset in days. Take over stages & additions gives each stage "
    + "and each addition without a task a row of its own. Logs: what doing the task means — the addition of its stage, the pressing (one task; its "
    + "stage is the end step), dilution or a step (racking, filtration, pasteurisation, maturation, bottling); such a task sits on "
    + "its stage at +0 days. Amounts: the stage's rice, koji and water, or one addition (acid, salt, yeast …): that row adds it "
    + "(one row per addition), logs an addition and may sit some days after its stage, e.g. the yeast at Moto + 2. "
    + "In a batch a task that logs has a Log button that opens the form; it is done when the entry is saved, also when "
    + "the entry is made in its card, and the stage takes that date (an addition's row some days later leaves the stage's date). "
    + "The stage's Log brings the additions planned with it on the same day. A stage logged later or moved by hand shifts every later "
    + "stage and their tasks. Ticking by hand works once the batch runs.";
  const ALBL = n => n === "start" ? "Start (day 0)" : n;            // the name of an anchor
  // step kinds (sake/finishing.py STEPS); a task can log all but "other"
  const STEP_LBL = { oribiki: "Racking", filtration: "Filtration", hiire: "Pasteurisation", storage: "Maturation",
                     bottling: "Bottling", other: "Other step" };
  // actions of tasks (sake/schedule.py ACTIONS): what logging the task means
  const ACTS = [["addition", "Addition"], ["press", "Pressing"], ["dilution", "Dilution"],
    ...["oribiki", "filtration", "hiire", "storage", "bottling"].map(k => ["step:" + k, STEP_LBL[k]])];
  const actLbl = a => (ACTS.find(x => x[0] === a) || [a, a.startsWith("step:") ? STEP_LBL[a.slice(5)] || "Step" : ""])[1];
  // planned day of an anchor in a plan (no shifts)
  const anchorDay = (p, n) => {
    if (n === "start") return 0;
    const st = p.stages.find(s => s.name === n);
    return st ? +st.day : null;
  };
  // what a stage logs, by its shares and name (Take over stages); pressing only while no task logs it
  const SUGGEST = [["step:bottling", /bottl|abfüll/], ["step:hiire", /hiire|pasteur/], ["step:oribiki", /ori-?biki|rack/],
                   ["step:storage", /matur|storage|lager|\bag(e|ing)\b/], ["step:filtration", /filt/], ["dilution", /dilut|verdünn|warimizu/]];
  const suggestAct = (st, T) => {
    if (!isStep(st)) return "addition";
    const n = st.name.toLowerCase();
    if (!T.some(t => t.action === "press") && /joso|jōsō|press|shibori/.test(n)) return "press";
    return (SUGGEST.find(([, rx]) => rx.test(n)) || [""])[0];
  };

  // editable task list; getPlan() gives the stages for the anchors
  // works on the given array (the plan editor renames anchors in it)
  function tasksEditor(el, tasks, getPlan, onChange, ro) {
    let T = tasks || [], openT = null;                  // openT: the task open on the phone
    const dis = ro ? " disabled" : "";
    const dayOf = t => { const d = anchorDay(getPlan(), t.anchor), x = d + +t.offset; return d == null ? "–" : fx(x, x % 1 ? 1 : 0); };
    function render() {
      const p = getPlan(), stages = p.stages.map(x => x.name), anchors = ["start", ...stages];
      const adds = (p.additions || []).filter(a => a.id);
      const acts = t => [["", "–"], ...(stages.includes(t.anchor) ? ACTS : [])];
      // what a task lists: the stage's amounts or one addition (on a stage) — that task adds it
      const amts = t => [["", "–"], ["stage", "Stage (rice, koji, water)"],
                         ...(stages.includes(t.anchor) ? adds.map(a => ["add:" + a.id, "+ " + (a.name || "(no name)")]) : [])];
      const missing = p.stages.filter(s => !T.some(t => t.anchor === s.name));
      const loose = adds.filter(a => !T.some(t => addOf(t) === a.id && stages.includes(t.anchor)));
      const warns = planWarnings({ ...p, tasks: T });
      const sel = (k, list, cur, off, title) => `<select data-k="${k}"${off ? ` disabled title="${title}"` : dis}>${list.map(([v, l]) =>
        `<option value="${esc(v)}"${v === cur ? " selected" : ""}>${esc(l)}</option>`).join("")}</select>`;
      el.innerHTML = `<div class="tasklist">
        ${T.length ? `<div class="taskrow thd" aria-hidden="true"><span>At</span><span>+ Days</span><span>Day</span><span>Logs</span><span>Amounts</span><span>Temperature</span></div>` : ""}
        ${T.map((t, i) => `<div class="taskrow${t === openT ? " open" : ""}" data-i="${i}">
          <button type="button" class="tsum" data-open aria-expanded="${t === openT}"><span class="dim">Day <span data-day>${dayOf(t)}</span></span><span data-tname>${esc(t.name || "(no text)")}</span></button>
          <label class="tk-at"><span>At</span>${sel("anchor", anchors.map(n => [n, ALBL(n)]), t.anchor)}</label>
          <label class="tk-off"><span>+ Days</span><input type="number" step="0.5" data-k="offset" value="${t.offset}"${t.action && !addOf(t) ? ' disabled title="A task that logs something sits on its stage at +0 days (a task adding one addition may sit later)"' : dis}></label>
          <div class="tk-day" data-day>${dayOf(t)}</div>
          <label class="tk-act"><span>Logs</span>${sel("action", acts(t), t.action || "", !!addOf(t), "A task adding an addition logs an addition")}</label>
          <label class="tk-amt"><span>Amounts</span>${sel("amounts", amts(t), t.amounts || "")}</label>
          <label class="tk-tmp"><span>Temperature</span><input data-k="temp" value="${esc(t.temp)}"${dis}></label>
          ${ro ? "" : '<button type="button" class="x" data-del title="Remove task" aria-label="Remove task">✕</button>'}
          <label class="tk-name"><span>Task</span><textarea data-k="name" rows="2" placeholder="Task"${dis}>${esc(t.name)}</textarea></label>
          <label class="tk-note"><span>Note</span><textarea data-k="note" rows="2" placeholder="Note"${dis}>${esc(t.note)}</textarea></label>
        </div>`).join("")}</div>
        ${warns.map(w => `<p class="hint warn">⚠ ${esc(w)}</p>`).join("")}
        ${ro ? "" : `<div class="btns"><button data-addtask>+ Task</button>
          ${missing.length || loose.length ? `<button data-takestages title="A row for each stage and each addition without a task (${esc([...missing.map(s => s.name), ...loose.map(a => a.name || "(no name)")].join(", "))}): at +0 days; a stage's row named like it with Logs suggested, an addition's row after its stage's row">Take over stages &amp; additions</button>` : ""}
          <button data-sorttasks>Sort by day</button></div>`}`;
      el.querySelectorAll(".taskrow[data-i]").forEach(tr => {
        const t = T[+tr.dataset.i];
        tr.querySelector("[data-open]").onclick = () => {
          openT = openT === t ? null : t;
          el.querySelectorAll(".taskrow[data-i]").forEach(x => { const on = T[+x.dataset.i] === openT; x.classList.toggle("open", on);
            x.querySelector("[data-open]").setAttribute("aria-expanded", on); });
        };
        tr.querySelectorAll("[data-k]").forEach(inp => inp.addEventListener(inp.tagName === "SELECT" ? "change" : "input", () => {
          const k = inp.dataset.k, before = addOf(t);
          t[k] = k === "offset" ? (inp.value === "" ? 0 : +inp.value) : inp.value;
          if (k === "anchor" && !stages.includes(t.anchor)) { t.action = ""; if (before) t.amounts = ""; }
          if (k === "action" && t.action) t.offset = 0;                  // on its stage at +0
          if (k === "action" && t.action === "press") T.forEach(x => { if (x !== t && x.action === "press") x.action = ""; });
          if (k === "amounts") {                       // adds an addition: logs it, once (another row gives it up)
            const aid = addOf(t);
            if (aid) { t.action = "addition"; T.forEach(x => { if (x !== t && addOf(x) === aid) Object.assign(x, { amounts: "", action: "" }); }); }
            else if (before) t.action = "";
          }
          if (k === "anchor" || k === "action" || k === "amounts") { onChange(T); render(); return; }   // other rows' choices change
          if (k === "offset") tr.querySelectorAll("[data-day]").forEach(x => { x.textContent = dayOf(t); });
          if (k === "name") tr.querySelector("[data-tname]").textContent = t.name || "(no text)";
          onChange(T);
        }));
        const del = tr.querySelector("[data-del]");
        if (del) del.onclick = () => { T.splice(+tr.dataset.i, 1); onChange(T); render(); };
      });
      const add = el.querySelector("[data-addtask]");
      if (add) add.onclick = () => {
        const last = T[T.length - 1];
        T.push({ id: "t" + Date.now().toString(36), anchor: last ? last.anchor : "start", offset: last && !last.action ? last.offset : 0,
                 name: "", temp: "", amounts: "", note: "", action: "" });
        openT = T[T.length - 1];
        onChange(T); render();
        el.querySelector(".taskrow:last-child textarea").focus();
      };
      const take = el.querySelector("[data-takestages]");
      if (take) take.onclick = () => {                 // a stage's row after the tasks up to its day
        const d = t => (anchorDay(p, t.anchor) ?? 1e9) + +t.offset;
        missing.forEach((st, k) => {
          const row = { id: "t" + Date.now().toString(36) + k, anchor: st.name, offset: 0, name: st.name, temp: "",
                        amounts: isStep(st) ? "" : "stage", note: "", action: suggestAct(st, T) };
          const at = T.findIndex(t => d(t) > +st.day);
          T.splice(at < 0 ? T.length : at, 0, row);
        });
        loose.forEach((a, k) => {                      // an addition's row at its stage (… at stage) or the first one,
          const st = addedAt({ ...p, tasks: T }, a).stage;   // after the stage's own row and the addition rows after it
          if (!st) return;
          const row = { id: "t" + Date.now().toString(36) + "a" + k, anchor: st, offset: 0, name: a.name || "Addition", temp: "",
                        amounts: "add:" + a.id, note: "", action: "addition" };
          let at = T.findIndex(t => t.anchor === st && !addOf(t) && (t.amounts === "stage" || t.action === "addition"));
          if (at >= 0) { at++; while (at < T.length && T[at].anchor === st && addOf(T[at]) && !+T[at].offset) at++; }
          else { at = T.findIndex(t => d(t) > anchorDay(p, st)); if (at < 0) at = T.length; }
          T.splice(at, 0, row);
        });
        onChange(T); render();
      };
      const sort = el.querySelector("[data-sorttasks]");
      if (sort) sort.onclick = () => {
        const p2 = getPlan(), d = t => (anchorDay(p2, t.anchor) ?? 1e9) + +t.offset;
        T = T.map((t, i) => [t, i]).sort((x, y) => d(x[0]) - d(y[0]) || x[1] - y[1]).map(x => x[0]);
        onChange(T); render();
      };
    }
    render();
    return { render, tasks: () => T };
  }

  // the batch's schedule: tasks with dates, done ticks, moving stages / pressing / steps
  // forecast(): {day, source} of the pressing forecast (analysis), if any;
  // logTask(task): opens the form of a task's action (started batches); onTasks(tasks): after saving the tasks
  function scheduleCard(box, b, forecast, logTask, onTasks) {
    let S = null, showEarlier = false, moving = null, editing = false;
    const started = !!b.started;
    const when = ts => { const d = new Date(ts * 1000), t = `${pad(d.getHours())}:${pad(d.getMinutes())}`;
      return `${WD[d.getDay()]} ${pad(d.getDate())}.${pad(d.getMonth() + 1)}.${t === "00:00" ? "" : ", " + t}`; };
    const dayKey = ts => { const d = new Date(ts * 1000); return d.getFullYear() * 10000 + d.getMonth() * 100 + d.getDate(); };
    const SRC = { logged: "logged", moved: "moved", forecast: "forecast", shifted: "shifted", plan: "plan" };
    // when the forecast expects the target (pressing), rounded to the hour
    const follows = () => { const f = forecast && forecast(); return !!(f && f.follows); };
    const pressForecast = () => {
      const f = forecast && forecast();
      return f && f.source === "forecast" && f.day != null ? Math.round((b.started + f.day * 86400) / 3600) * 3600 : null;
    };

    async function load() {
      S = await api("GET", `/api/batches/${b.id}/schedule`);
      if (box.isConnected) render();
    }

    function anchorsBar() {
      const press = S.press;
      const logged = a => a.logs === "press" ? `${endName(b.plan).toLowerCase()} logged`
        : a.logs && a.logs !== "addition" ? `logged as ${actLbl(a.logs).toLowerCase()}` : "logged as an addition";
      const items = S.anchors.filter(a => a.name !== "start").map(a => {
        const shift = a.plan_day != null && Math.abs(a.day - a.plan_day) > 0.01 ? ` ${signed(a.day - a.plan_day, 1)} d` : "";
        const label = started ? when(a.ts) : `day ${fx(a.day, 0)}`;
        const can = started && a.source !== "logged" && CAN("write");
        const fc = a.name === press && a.source !== "forecast" ? pressForecast() : null;
        return `<span class="anc src-${a.source}${can ? " can" : ""}${a.step ? " step" : ""}" data-a="${esc(a.name)}" title="${a.source === "logged" ? logged(a)
          : a.source === "moved" ? "moved by hand — click to change" : a.source === "forecast" ? "follows the forecast — click to move by hand"
          : a.source === "shifted" ? "follows an earlier delay — click to move" : "as planned — click to move"}">
          <b>${esc(ALBL(a.name))}</b> <span class="when">${label}</span><small>${SRC[a.source]}${shift}</small>${fc ? `<small class="fc">· forecast ${when(fc)}</small>` : ""}</span>`;
      }).join("");
      // the forecast puts the pressing before an addition still to come (e.g. Yodan): said, not moved
      const pa = S.anchors.find(x => x.name === press);
      const late = pa && pa.source === "forecast"
        ? S.anchors.filter(x => x.name !== "start" && !x.step && x.source !== "logged" && x.day > pa.day) : [];
      const a = moving && S.anchors.find(x => x.name === moving);
      return `<div class="anchors">${items}</div>
        ${late.length ? `<p class="hint warn">⚠ The forecast puts ${esc(press)} before ${esc(late.map(x => x.name).join(", "))} (not logged yet): move one of them by hand if needed.</p>` : ""}
        ${a ? `<div class="moveform"><b>${esc(ALBL(a.name))}</b> on
          <input type="datetime-local" id="mvTs" value="${localInput(a.ts)}">
          <button class="go" id="mvSave">Move</button>
          ${a.name === press && !follows() && pressForecast() ? '<button id="mvFc">Use the forecast</button>' : ""}
          ${(b.settings.moves || {})[a.name] != null ? `<button id="mvReset">Back to the ${a.name === press && follows() ? "forecast" : "plan"}</button>` : ""}
          <button id="mvCancel">Cancel</button>
          <span class="dim">Later stages and their tasks follow.</span></div>` : ""}`;
    }

    function row(t, today) {
      const k = t.ts != null ? dayKey(t.ts) : null;
      const cls = t.done_ts ? "done" : k != null && k < today ? "past" : k === today ? "today" : "";
      const act = t.action ? actLbl(t.action) : "";
      const what = addOf(t) ? `the addition (${t.amounts_text || t.name})` : `the ${act.toLowerCase()}`;
      // a task with an action: logged by its entry (Log opens the form); ticks by hand once the batch runs
      const chk = !started ? ""
        : t.done_by === "entry"
        ? `<input type="checkbox" checked disabled title="${esc(act)} logged ${fmtDate(t.done_ts)}">`
        : act && !t.done_ts && logTask
          ? `<button class="tLog need-doc" title="Log ${esc(what)}: opens its form; the task is done when it is saved">Log</button>`
          : `<input type="checkbox" class="tDone"${t.done_ts ? " checked" : ""}${CAN("document") && (!t.done_event || MINE(byOf(t.done_event))) ? ""
              : " disabled"} title="${t.done_ts ? "done " + fmtDate(t.done_ts) + (t.done_event && byOf(t.done_event) ? " by " + esc(byOf(t.done_event)) : "") : "mark as done"}">`;
      return `<tr class="${cls}" data-t="${esc(t.id)}">
        <td class="chk">${chk}</td>
        <td class="nm">${t.ts != null ? when(t.ts) : ""}<div class="dim">day ${fx(t.day, t.day % 1 ? 1 : 0)}</div></td>
        <td class="task">${esc(t.name)}${t.amounts_text ? `<div class="amt">${esc(t.amounts_text)}</div>` : ""}${t.note ? `<div class="dim">${esc(t.note)}</div>` : ""}</td>
        <td class="temp">${esc(t.temp)}</td>
        <td class="nm"><span class="dim">${esc(ALBL(t.anchor))}${t.offset ? ` ${t.offset > 0 ? "+" : "−"}${fx(Math.abs(t.offset), t.offset % 1 ? 1 : 0)} d` : ""}</span>${act ? `<div class="tact" title="Done when this entry is logged">logs ${esc(act.toLowerCase())}</div>` : ""}</td>
      </tr>`;
    }

    function render() {
      const now = Date.now() / 1000, today = dayKey(now);
      const earlier = started ? S.tasks.filter(t => t.ts != null && dayKey(t.ts) < today) : [];
      const rest = S.tasks.filter(t => !earlier.includes(t));
      const open = earlier.filter(t => !t.done_ts).length;
      box.innerHTML = `<section class="card">
        <div class="card-head"><div class="htitle"><h2>Schedule</h2><span class="help" data-tip="${esc(TASKS_HELP)}">?</span></div>
          <div class="headbtns"><button id="sEdit" class="need-write">${editing ? "Close editor" : "Edit tasks"}</button></div></div>
        ${anchorsBar()}
        ${editing ? `<div class="tasksedit"><div id="sTasks"></div>
          <div class="btns"><button id="taskSave" class="go">Save tasks</button><button id="sCancel">Cancel</button></div></div>` : ""}
        ${S.tasks.length ? `<div class="tablewrap"><table class="list sched">
          <thead><tr><th></th><th>Date</th><th>Task</th><th>Temp</th><th>At</th></tr></thead>
          <tbody>
            ${earlier.length ? `<tr class="earlier"><td colspan="5"><button id="sEarlier">${showEarlier ? "▾" : "▸"} ${earlier.length} earlier task${earlier.length > 1 ? "s" : ""}${open ? ` · ${open} not ticked` : ""}</button></td></tr>` : ""}
            ${showEarlier ? earlier.map(t => row(t, today)).join("") : ""}
            ${rest.map(t => row(t, today)).join("")}
          </tbody></table></div>` : `<p class="hint">No tasks.${CAN("write") ? ' Add some with "Edit tasks".' : ""}</p>`}
      </section>`;
      wire();
    }

    function wire() {
      $("sEdit").onclick = () => { editing = !editing; render(); };
      if (editing) {
        const ed = tasksEditor($("sTasks"), structuredClone(b.plan.tasks), () => b.plan, () => setDirty(true), false);
        $("sCancel").onclick = () => { editing = false; setDirty(false); render(); };
        $("taskSave").onclick = async () => {
          if (!planOk({ ...b.plan, tasks: ed.tasks() }, "Save")) return;
          try {
            const nb = await api("PUT", `/api/batches/${b.id}/tasks`, { tasks: ed.tasks() }, b.rev);
            b.plan.tasks = nb.plan.tasks; b.rev = nb.rev; editing = false; setDirty(false); await load();
            if (onTasks) onTasks(b.plan.tasks);
          } catch (e) { fail(e); }
        };
      }
      if ($("sEarlier")) $("sEarlier").onclick = () => { showEarlier = !showEarlier; render(); };
      box.querySelectorAll(".anc.can").forEach(el => el.onclick = () => { moving = moving === el.dataset.a ? null : el.dataset.a; render(); });
      if (moving && $("mvSave")) {
        const setMove = async ts => {
          const moves = { ...(b.settings.moves || {}) };
          if (ts == null) delete moves[moving]; else moves[moving] = ts;
          try {
            const nb = await api("PUT", "/api/batches/" + b.id, { settings: { moves } }, b.rev);
            b.settings = nb.settings; b.rev = nb.rev; moving = null; await load();
          } catch (e) { fail(e); }
        };
        $("mvSave").onclick = () => { const ts = new Date($("mvTs").value).getTime() / 1000; if (!isNaN(ts)) setMove(ts); };
        if ($("mvReset")) $("mvReset").onclick = () => setMove(null);
        if ($("mvFc")) $("mvFc").onclick = () => { $("mvTs").value = localInput(pressForecast()); };
        $("mvCancel").onclick = () => { moving = null; render(); };
      }
      box.querySelectorAll("button.tLog").forEach(bt => bt.onclick = () => logTask(S.tasks.find(x => x.id === bt.closest("tr").dataset.t)));
      box.querySelectorAll("input.tDone").forEach(cb => cb.onchange = async () => {
        const t = S.tasks.find(x => x.id === cb.closest("tr").dataset.t);
        try {
          if (cb.checked) await api("POST", `/api/batches/${b.id}/events`, { kind: "task", data: { task: t.id }, ts: Date.now() / 1000 });
          else if (t.done_event) await api("DELETE", `/api/batches/${b.id}/events/${t.done_event}`);
          await load();
        } catch (e) { fail(e); cb.checked = !cb.checked; }
      });
    }

    return { load };
  }

  Object.assign(kit, { endName, isStep, NO_PRESS, addOf, addedAt, planWarnings, planOk, TASKS_HELP, STEP_LBL,
    tasksEditor, scheduleCard });
})();
