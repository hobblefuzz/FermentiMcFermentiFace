"use strict";
// Tastings (sake/tasting.py): form, wheels, protocol; also used by sensory.js.
(() => {
  const kit = window.brewingKit;
  const { $, esc, fx, fmtDate, localInput, fail, setDirty, SAMPLE_LBL } = kit;

  // ───────────────────────────────────────── tastings (sake/tasting.py)
  const TASTE_HELP = "A tasting in the steps of a systematic tasting: context, appearance, nose, palate, conclusion "
    + "(own wording, comparable to the WSET Level 3 sake sheet). Scales from 0 to 5 in half steps with the level in words; "
    + "untouched sliders stay empty. Aromas in 8 nose groups ordered after the NRIB sake flavour wheel: click a term once to note it, "
    + "again to flag it as a fault, a third time to drop it (typical faults are flagged at once, e.g. sulphur; an aged aroma is not, "
    + "it belongs to a koshu). The SSI type follows from nose intensity and body (above 2.5 = aromatic / rich). "
    + "Taste the same batch several times (after pressing, after hiire, after months of storage) to follow how it develops; "
    + "click a tasting in the list to show it, the dotted line is the mean of all tastings.";
  const SERVE = [[5, "yuki-bie"], [10, "hana-bie"], [15, "suzu-bie"], [20, "room"], [35, "hitohada-kan"], [40, "nuru-kan"], [50, "atsu-kan"]];
  const lvl = (sc, v) => v == null || !sc ? "" : sc.levels[Math.min(sc.levels.length - 1, Math.floor(v * (sc.levels.length - 1) / 5 + 0.5))];
  const optLabel = (list, k) => ((list || []).find(o => o.key === k) || {}).label || "";
  const termNames = V => Object.fromEntries([...V.groups.flatMap(g => g.terms), ...V.texture].map(t => [t.key, t.label]));
  const appearance = (V, d) => [optLabel(V.clarity[d.look], d.clarity) || optLabel(V.look, d.look), optLabel(V.colour_int, d.colour_int),
    optLabel(V.colour, d.colour), ...(d.marks || []).map(k => optLabel(V.marks, k))].filter(Boolean).join(" · ");

  // palate radar (svg): series [{scores, cls, color?, title?}]; a colour comes in as --c (class cmp)
  function tasteWheel(attrs, series, size = 300) {
    const C = size / 2, R = size / 2 - 30, n = attrs.length;
    const at = (i, v) => { const a = -Math.PI / 2 + 2 * Math.PI * i / n; return [C + Math.cos(a) * R * v / 5, C + Math.sin(a) * R * v / 5]; };
    const poly = f => attrs.map((x, i) => at(i, f(x, i)).map(c => c.toFixed(1)).join(",")).join(" ");
    const lbl = (x, i) => {
      const [px, py] = at(i, 5.7), anchor = Math.abs(px - C) < 8 ? "middle" : px > C ? "start" : "end";
      return `<text x="${px.toFixed(1)}" y="${(py + 4).toFixed(1)}" text-anchor="${anchor}">${esc(x.short || x.label)}</text>`;
    };
    return `<svg class="wheel" viewBox="-86 0 ${size + 172} ${size}" role="img" aria-label="Palate profile">
      ${[1, 2, 3, 4, 5].map(r => `<polygon points="${poly(() => r)}" class="ring${r === 5 ? " outer" : ""}"/>`).join("")}
      ${attrs.map((x, i) => { const [px, py] = at(i, 5); return `<line x1="${C}" y1="${C}" x2="${px.toFixed(1)}" y2="${py.toFixed(1)}" class="spoke"/>`; }).join("")}
      ${series.filter(sr => sr.scores && attrs.some(x => sr.scores[x.key] != null)).map(sr =>
        `<polygon points="${poly(x => sr.scores[x.key] || 0)}" class="${sr.cls}"${sr.color ? ` style="--c:${sr.color}"` : ""}>${sr.title ? `<title>${esc(sr.title)}</title>` : ""}</polygon>`).join("")}
      ${attrs.map(lbl).join("")}
    </svg>`;
  }

  // aroma wheel (svg): inner ring the nose groups (numbered), outer ring their terms; noted terms coloured, faults outlined red;
  // the terms named along the rays, not on a phone (too small there: the list below the wheel names them)
  const narrow = () => matchMedia("(max-width: 600px)").matches;
  function aromaWheel(V, aromas, faults, size = 300) {
    const named = !narrow(), pad = named ? 62 : 4;
    const C = size / 2, r0 = size * .13, r1 = size * .27, r2 = size * .41, step = 2 * Math.PI / V.groups.length;
    const P = (r, a) => [C + r * Math.sin(a), C - r * Math.cos(a)], f1 = n => n.toFixed(1);
    const arc = (ri, ro, a0, a1) => {
      const [x0, y0] = P(ro, a0), [x1, y1] = P(ro, a1), [x2, y2] = P(ri, a1), [x3, y3] = P(ri, a0), l = a1 - a0 > Math.PI ? 1 : 0;
      return `M${f1(x0)},${f1(y0)}A${ro},${ro} 0 ${l} 1 ${f1(x1)},${f1(y1)}L${f1(x2)},${f1(y2)}A${ri},${ri} 0 ${l} 0 ${f1(x3)},${f1(y3)}Z`;
    };
    const on = new Set(aromas || []), bad = new Set(faults || []);
    let segs = "", labels = "";
    V.groups.forEach((g, gi) => {
      const a0 = gi * step, st = step / g.terms.length, hit = g.terms.some(t => on.has(t.key)), [tx, ty] = P((r0 + r1) / 2, a0 + step / 2);
      segs += `<path d="${arc(r0, r1, a0, a0 + step)}" class="grp${hit ? " on" : ""}"><title>${gi + 1} ${esc(g.label)}</title></path>
        <text x="${f1(tx)}" y="${f1(ty + 4)}" class="gno${hit ? " on" : ""}">${gi + 1}</text>`;
      g.terms.forEach((t, ti) => {
        const b0 = a0 + ti * st, sel = on.has(t.key), f = sel && bad.has(t.key);
        segs += `<path d="${arc(r1 + 2, r2, b0, b0 + st)}" class="term${sel ? " on" : ""}${f ? " fault" : ""}"><title>${esc(t.label)}${f ? " · fault" : ""}</title></path>`;
        if (sel && named) {                            // along the ray, never upside down
          const am = b0 + st / 2, [lx, ly] = P(r2 + 4, am), deg = am * 180 / Math.PI, right = deg < 180;
          labels += `<text x="${f1(lx)}" y="${f1(ly)}" transform="rotate(${f1(right ? deg - 90 : deg - 270)} ${f1(lx)} ${f1(ly)})"
            text-anchor="${right ? "start" : "end"}" dominant-baseline="middle" class="tl${f ? " fault" : ""}">${esc(t.label.split(/[,(]/)[0].trim())}</text>`;
        }
      });
    });
    return `<svg class="aromawheel" viewBox="${-pad} ${-pad} ${size + 2 * pad} ${size + 2 * pad}" role="img" aria-label="Aromas by nose group">${segs}${labels}</svg>`;
  }
  const groupLegend = (V, aromas, faults) => {
    const on = new Set(aromas || []), bad = new Set(faults || []);
    return `<ol class="grplegend">${V.groups.map(g => { const ts = g.terms.filter(t => on.has(t.key));
      return `<li class="${ts.length ? "on" : ""}"><b>${esc(g.label)}</b>${ts.length ? ": " + ts.map(t =>
        `<span class="${bad.has(t.key) ? "fault" : ""}">${esc(t.label)}</span>`).join(", ") : ""}</li>`; }).join("")}</ol>`;
  };

  // SSI's four types: nose intensity (up) × body (right); points [{scores, cls: pt | mean | cur | cmp, title, color?, label?}]
  function ssiQuad(V, points, size = 260) {
    const pad = 22, W = size - 2 * pad, X = v => pad + W * v / 5, Y = v => pad + W * (1 - v / 5);
    const T = Object.fromEntries(V.ssi.map(s => [s.key, s]));
    const q = (k, x, y, anchor) => `<text x="${x}" y="${y}" text-anchor="${anchor}" class="ql"><tspan class="qn">${esc(T[k].label)}</tspan><tspan x="${x}" dy="13">${esc(T[k].what)}</tspan></text>`;
    const pts = points.filter(p => p.scores && p.scores.nose != null && p.scores.body != null);
    return `<svg class="ssiquad" viewBox="0 0 ${size} ${size}" role="img" aria-label="SSI type from nose intensity and body">
      <rect x="${pad}" y="${pad}" width="${W}" height="${W}" class="qbox"/>
      <line x1="${X(2.5)}" y1="${pad}" x2="${X(2.5)}" y2="${pad + W}" class="qax"/><line x1="${pad}" y1="${Y(2.5)}" x2="${pad + W}" y2="${Y(2.5)}" class="qax"/>
      ${q("kunshu", pad + 6, pad + 16, "start")}${q("jukushu", pad + W - 6, pad + 16, "end")}
      ${q("soshu", pad + 6, pad + W - 19, "start")}${q("junshu", pad + W - 6, pad + W - 19, "end")}
      <text x="${pad + W / 2}" y="${size - 6}" text-anchor="middle" class="qa">body: light → full</text>
      <text x="10" y="${pad + W / 2}" text-anchor="middle" class="qa" transform="rotate(-90 10 ${pad + W / 2})">nose: faint → pronounced</text>
      ${pts.map(p => { const x = X(p.scores.body).toFixed(1), y = Y(p.scores.nose).toFixed(1);
        return p.cls === "cmp" ? `<g class="cmp" style="--c:${p.color}"><circle cx="${x}" cy="${y}" r="9"/><text x="${x}" y="${y}" dy="4">${esc(p.label)}</text><title>${esc(p.title || "")}</title></g>`
          : `<circle cx="${x}" cy="${y}" r="${p.cls === "cur" ? 6 : p.cls === "mean" ? 5 : 3.5}" class="${p.cls}"><title>${esc(p.title || "")}</title></circle>`; }).join("")}
    </svg>`;
  }

  // how a sake develops: one small chart per scale (and the overall rating), the tastings along the time;
  // cur = the tasting shown above (highlighted)
  function devCharts(V, R, cur) {
    const t0 = R[0].ts, t1 = R[R.length - 1].ts, span = t1 - t0;
    const W = 220, H = 74, L = 6, Rt = 6, T = 8, B = 8;
    const X = (r, i) => L + (W - L - Rt) * (span > 0 ? (r.ts - t0) / span : R.length > 1 ? i / (R.length - 1) : .5);
    const day = ts => fmtDate(ts).slice(0, 5);
    const panel = (label, max, get, fmtv, level) => {
      const pts = R.map((r, i) => ({ r, x: X(r, i), v: get(r) })).filter(p => p.v != null);
      if (!pts.length) return "";
      const Y = v => T + (H - T - B) * (1 - v / max);
      const lastp = pts[pts.length - 1];
      return `<div class="devp"><div class="devh"><span>${esc(label)}</span><b>${fmtv(lastp.v)}<small>${esc(level ? level(lastp.v) : "")}</small></b></div>
        <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(label)} over time">
          ${[0, max / 2, max].map(v => `<line x1="${L}" x2="${W - Rt}" y1="${Y(v).toFixed(1)}" y2="${Y(v).toFixed(1)}" class="grid"/>`).join("")}
          ${pts.length > 1 ? `<polyline points="${pts.map(p => `${p.x.toFixed(1)},${Y(p.v).toFixed(1)}`).join(" ")}" class="dline"/>` : ""}
          ${pts.map(p => `<g><circle cx="${p.x.toFixed(1)}" cy="${Y(p.v).toFixed(1)}" r="4" class="dot${p.r === cur ? " cur" : ""}"/>
            <circle cx="${p.x.toFixed(1)}" cy="${Y(p.v).toFixed(1)}" r="11" class="hit"/>
            <title>${esc(fmtDate(p.r.ts))}: ${fmtv(p.v)}${level ? " " + esc(level(p.v)) : ""}</title></g>`).join("")}
        </svg></div>`;
    };
    const scales = V.scales.map(s => panel(s.label, 5, r => (r.data.scores || {})[s.key], v => fx(v, 1), v => lvl(s, v))).join("");
    return `<div class="devgrid">${panel("Overall", 10, r => r.data.rating, v => fx(v, 1), null)}${scales}</div>
      <div class="devx">Each chart from ${day(t0)} (left) to ${day(t1)} (right) · ${R.length} tastings${span > 0 ? ` in ${fx(span / 86400, 0)} days` : ""}</div>`;
  }

  // the tasting in words, in its steps
  function protocol(V, r) {
    const d = r.data, sc = d.scores || {}, S = Object.fromEntries(V.scales.map(s => [s.key, s])), N = termNames(V), bad = new Set(d.faults || []);
    const chips = keys => (keys || []).map(k => `<span class="chip sm${bad.has(k) ? " fault" : " on"}">${esc(N[k] || k)}</span>`).join(" ");
    const sw = k => sc[k] == null ? "" : `${esc(S[k].label)} <b>${esc(lvl(S[k], sc[k]))}</b>`;
    const line = (lbl, html) => html ? `<div class="prow"><span>${lbl}</span><span>${html}</span></div>` : "";
    const ssi = r.ssi && V.ssi.find(s => s.key === r.ssi);
    return `<div class="protocol">
      <div class="phead"><b>${fmtDate(r.ts)}</b> ${[d.taster, d.sample && SAMPLE_LBL[d.sample], d.serve_c != null && `${fx(d.serve_c, 0)} °C`,
        d.open_days != null && `open ${d.open_days} d`].filter(Boolean).map(esc).join(" · ")}
        ${r.created_by ? `<span class="dim">by ${esc(r.created_by)}</span>` : ""}
        ${MINE(r.created_by) ? '<button type="button" class="mini" id="tsEdit">Edit</button>' : ""}</div>
      ${line("Appearance", esc(appearance(V, d)))}
      ${line("Nose", [optLabel(V.condition, d.condition), sc.nose != null && lvl(S.nose, sc.nose)].filter(Boolean).map(esc).join(" · "))}
      ${line("Aromas", chips(d.aromas))}
      ${line("Palate", ["sweet", "acid", "umami", "bitter", "astringent", "body", "alcohol", "intensity", "salty", "kime", "shigeki"].map(sw).filter(Boolean).join(" · "))}
      ${line("Mousse", esc(optLabel(V.mousse, d.mousse)))}
      ${line("Flavours", (d.flavours || []).length ? chips(d.flavours) : (d.aromas || []).length ? '<span class="dim">as on the nose</span>' : "")}
      ${line("Texture", chips(d.texture))}
      ${line("Finish", [sc.finish != null && lvl(S.finish, sc.finish), optLabel(V.finish_style, d.finish_style).split(":")[0]].filter(Boolean).map(esc).join(" · "))}
      ${line("Conclusion", [optLabel(V.quality, d.quality), d.rating != null && `${fx(d.rating, 1)} / 10`].filter(Boolean).map(esc).join(" · "))}
      ${line("SSI type", ssi ? `${esc(ssi.label)} <span class="dim">${esc(ssi.what)}</span>` : "")}
      ${line("Food", esc(d.food || ""))}
      ${r.note ? `<p class="pnote">${esc(r.note)}</p>` : ""}
    </div>`;
  }

  // T: the tasting summary (sake/tasting.py summary); io: {save(body, id | null), del(id)} for a batch or a sake
  function tastingsCard(box, T, io, reload) {
    let form = null, sel = null;
    const V = T.vocab, R = T.rows, N = termNames(V);
    const radar = V.scales.filter(s => s.radar), S = Object.fromEntries(V.scales.map(s => [s.key, s]));
    const last = R[R.length - 1];
    const radarSeries = scores => [...(R.length > 1 ? [{ scores: T.mean, cls: "mean" }] : []), { scores, cls: "cur" }];
    const tile = (lbl, val, sub) => `<div class="stat"><div class="lbl">${lbl}</div><div class="val">${val}</div><div class="sub">${sub}</div></div>`;

    function render() {
      if (!box.isConnected) return;
      const cur = R.find(r => r.id === sel) || last;
      const ssiM = T.ssi && V.ssi.find(s => s.key === T.ssi);
      const pts = cur ? [...R.filter(r => r !== cur).map(r => ({ scores: r.data.scores, cls: "pt", title: fmtDate(r.ts) })),
        ...(R.length > 1 ? [{ scores: T.mean, cls: "mean", title: "mean of all tastings" }] : []),
        { scores: cur.data.scores, cls: "cur", title: fmtDate(cur.ts) }] : [];
      box.innerHTML = `<section class="card">
        <div class="card-head"><div class="htitle"><h2>Tastings</h2><span class="help" data-tip="${esc(TASTE_HELP)}">?</span></div>
          <div class="headbtns"><button id="tsAdd" class="go need-doc">+ Tasting</button></div></div>
        <div id="tsForm"></div>
        ${R.length ? `<div class="stats">
            ${tile("Overall", T.rating == null ? "–" : `${fx(T.rating, 1)} / 10`, R.length > 1 ? `mean of ${R.length} tastings` : "one tasting")}
            ${tile("Last tasting", fmtDate(last.ts), [last.data.taster, last.data.sample && SAMPLE_LBL[last.data.sample]].filter(Boolean).map(esc).join(" · "))}
            ${ssiM ? tile("SSI type", esc(ssiM.label), esc(ssiM.what) + (R.length > 1 ? " · of the mean" : "")) : ""}
            ${T.aromas.length ? tile("Aromas noted", esc(N[T.aromas[0][0]]), T.aromas.slice(0, 5).map(([k, n]) => esc(N[k]) + (n > 1 ? ` ×${n}` : "")).join(", ")) : ""}
            ${T.faults.length ? tile("Faults", `<span class="warnc">${T.faults.length}</span>`, T.faults.map(([k, n]) => esc(N[k]) + (n > 1 ? ` ×${n}` : "")).join(", ")) : ""}
          </div>
          <div class="tastegrid">
            <div class="tbox"><h3 class="subhead">Palate</h3>${tasteWheel(radar, radarSeries(cur.data.scores))}
              <div class="legend"><span class="lgi"><i style="--c:var(--heat)"></i>${cur === last ? "latest" : "this tasting"}</span>${R.length > 1 ? '<span class="lgi dash"><i style="--c:var(--accent)"></i>mean of all</span>' : ""}</div></div>
            <div class="tbox"><h3 class="subhead">Aromas</h3>${aromaWheel(V, cur.data.aromas, cur.data.faults)}${groupLegend(V, cur.data.aromas, cur.data.faults)}</div>
            <div class="tbox"><h3 class="subhead">SSI type</h3>${ssiQuad(V, pts)}
              ${cur.ssi ? "" : '<p class="hint">Needs the nose intensity and the body.</p>'}</div>
            <div class="tbox"><h3 class="subhead">Protocol</h3>${protocol(V, cur)}</div>
            ${R.length > 1 ? `<div class="tbox tsdev"><h3 class="subhead">Over time</h3>${devCharts(V, R, cur)}</div>` : ""}
          </div>
          <div class="tablewrap"><table class="list mtable">
            <thead><tr><th>Time</th><th>Taster</th><th>Sample</th><th>Serving</th><th>Quality</th><th>Overall</th><th>SSI</th><th>Aromas</th><th>Faults</th><th>Note</th></tr></thead>
            <tbody>${R.map(r => { const d = r.data; return `<tr data-ts="${r.id}" class="${r === cur ? "sel" : ""}"><td>${fmtDate(r.ts)}</td><td class="nm">${esc(d.taster || "")}</td>
              <td>${d.sample ? SAMPLE_LBL[d.sample] : "–"}</td><td>${d.serve_c == null ? "–" : fx(d.serve_c, 0) + " °C"}</td>
              <td>${esc(optLabel(V.quality, d.quality)) || "–"}</td><td>${fx(d.rating, 1)}</td>
              <td>${esc((V.ssi.find(s => s.key === r.ssi) || {}).label || "–")}</td>
              <td class="nm">${(d.aromas || []).filter(k => !(d.faults || []).includes(k)).map(k => esc(N[k])).join(", ")}</td>
              <td class="nm warnc">${(d.faults || []).map(k => esc(N[k])).join(", ")}</td><td class="nm">${esc(r.note)}</td></tr>`; }).join("")}</tbody>
          </table></div>`
        : ""}
      </section>`;
      $("tsAdd").onclick = () => open({ kind: "tasting", data: last ? { taster: last.data.taster, sample: last.data.sample, serve_c: last.data.serve_c } : {} });
      box.querySelectorAll("tr[data-ts]").forEach(tr => tr.onclick = () => { sel = +tr.dataset.ts; render(); });
      if ($("tsEdit")) $("tsEdit").onclick = () => open({ id: cur.id, ts: cur.ts, kind: "tasting", data: cur.data, note: cur.note,
                                                           created_by: cur.created_by });
      if (form) open(form.ev, true);
    }

    function open(ev, keep) {
      form = { ev };
      const fb = $("tsForm"), isNew = ev.id == null, d = ev.data || {};
      const scores = { ...(d.scores || {}) }, marks = new Set(d.marks || []), f0 = new Set(d.faults || []);
      const st = Object.fromEntries(["aromas", "flavours", "texture"].map(k => [k, new Map((d[k] || []).map(t => [t, f0.has(t) ? 2 : 1]))]));
      let ownFlav = !!(d.flavours || []).length;
      const tasters = [...new Set(R.map(r => r.data.taster).filter(Boolean))];
      const v = x => x == null ? "" : x;
      const pick = (id, list, cur) => `<select id="${id}"><option value="">–</option>${(list || []).map(o =>
        `<option value="${o.key}"${o.key === cur ? " selected" : ""}>${esc(o.label)}</option>`).join("")}</select>`;
      const sval = (s, x) => x == null ? "–" : `${fx(x, 1)} <small>${esc(lvl(s, x))}</small>`;
      const slider = s => `<label class="slider" title="0 = ${esc(s.low)}, 5 = ${esc(s.high)}"><span>${esc(s.label)}</span>
          <input type="range" min="0" max="5" step="0.5" data-sc="${s.key}" value="${scores[s.key] != null ? scores[s.key] : 0}"${scores[s.key] == null ? ' class="unset"' : ""}>
          <b data-scv="${s.key}">${sval(s, scores[s.key])}</b></label>`;
      const chip = (kind, t) => { const s = st[kind].get(t.key) || 0;
        return `<button type="button" class="chip${s === 1 ? " on" : s === 2 ? " fault" : ""}" data-tk="${kind}" data-t="${t.key}" data-f="${t.fault ? 1 : 0}"
          title="${esc(t.label)}${t.ja ? " · " + esc(t.ja) : ""}${t.fault ? " · a fault when noted" : ""}">${esc(t.label)}</button>`; };
      const groups = kind => `<div class="chipgroups">${V.groups.map((g, gi) => `<div class="chipgroup"><span class="dim">${gi + 1} ${esc(g.label)}</span>
        ${g.terms.map(t => chip(kind, t)).join("")}</div>`).join("")}</div>`;
      const faultsOf = kind => [...st[kind]].filter(([, s]) => s === 2).map(([k]) => k);
      const more = ["salty", "kime", "shigeki"].some(k => scores[k] != null) || d.mousse || st.texture.size || ownFlav;
      fb.innerHTML = `<div class="mform tasteform">
        <div class="mgroups">
          <div class="mgroup"><h3>1 · ${isNew ? "New tasting" : "Tasting"}</h3>
            <label>Date &amp; time<input type="datetime-local" id="tsTs" value="${localInput(ev.ts || Date.now() / 1000)}"></label>
            <label>Taster<input class="txt" id="tsWho" maxlength="40" list="tsWhoL" value="${esc(v(d.taster))}" placeholder="optional">
              <datalist id="tsWhoL">${tasters.map(t => `<option value="${esc(t)}">`).join("")}</datalist></label>
            <label>Sample<select id="tsSample"><option value="">–</option>${Object.entries(SAMPLE_LBL).map(([k, l]) => `<option value="${k}"${k === d.sample ? " selected" : ""}>${l}</option>`).join("")}</select></label>
            <label>Serving temperature [°C]<input type="number" step="1" id="tsServe" list="tsServeL" value="${v(d.serve_c)}">
              <datalist id="tsServeL">${SERVE.map(([c, n]) => `<option value="${c}" label="${n}">`).join("")}</datalist></label>
            <label title="For a bottle: days since it was opened">Open since [days]<input type="number" step="1" min="0" id="tsOpen" value="${v(d.open_days)}"></label>
          </div>
          <div class="mgroup"><h3>2 · Appearance</h3>
            <label>Clear or cloudy${pick("tsLook", V.look, d.look)}</label>
            <label>Clarity<select id="tsClarity"></select></label>
            <label>Colour intensity${pick("tsColInt", V.colour_int, d.colour_int)}</label>
            <label>Colour${pick("tsColour", V.colour, d.colour)}</label>
            <div class="chipgroup">${V.marks.map(m => `<button type="button" class="chip${marks.has(m.key) ? " on" : ""}" data-mark="${m.key}">${esc(m.label)}</button>`).join("")}</div>
          </div>
        </div>
        <div class="mgroup tswide"><h3>3 · Nose</h3>
          <div class="tsplit"><div>
            <div class="tsrow"><label>Condition${pick("tsCond", V.condition, d.condition)}</label>${slider(S.nose)}</div>
            ${groups("aromas")}
            <p class="hint">Click once: noted · twice: a fault · three times: off. Faults such as sulphur or cork are flagged at once.</p>
          </div><div id="tsAroLive">${aromaWheel(V, [...st.aromas.keys()], faultsOf("aromas"), 260)}</div></div>
        </div>
        <div class="mgroup tswide"><h3>4 · Palate <button type="button" id="tsClear" class="mini" title="Empty all sliders">clear</button></h3>
          <div class="tsplit"><div>
            ${radar.map(slider).join("")}
            <label class="tsfin">Finish${pick("tsFinStyle", V.finish_style, d.finish_style)}</label>
          </div><div id="tsLive">${tasteWheel(radar, radarSeries(scores), 260)}</div></div>
          <details class="tsmore"${more ? " open" : ""}><summary>More: saltiness, fineness, prickle, mousse, texture, palate flavours</summary>
            <div class="tsplit"><div>${["salty", "kime", "shigeki"].map(k => slider(S[k])).join("")}</div>
              <div><label>Mousse (sparkling)${pick("tsMousse", V.mousse, d.mousse)}</label></div></div>
            <h3 class="subhead">Texture</h3>
            <div class="chipgroup">${V.texture.map(t => chip("texture", t)).join("")}</div>
            <label class="chk"><input type="checkbox" id="tsAsNose"${ownFlav ? "" : " checked"}> Palate flavours as on the nose</label>
            <div id="tsFlav"${ownFlav ? "" : " hidden"}>${groups("flavours")}</div>
          </details>
        </div>
        <div class="mgroups">
          <div class="mgroup"><h3>5 · Conclusion</h3>
            <label>Quality${pick("tsQuality", V.quality, d.quality)}</label>
            <label>Overall [0–10]<input type="number" step="0.5" min="0" max="10" id="tsRating" value="${v(d.rating)}"></label>
            <label>Food pairing<input class="txt" id="tsFood" maxlength="200" value="${esc(v(d.food))}" placeholder="optional"></label>
          </div>
        </div>
        <label class="notes">Tasting note<textarea id="tsNote" rows="3">${esc(ev.note || "")}</textarea></label>
        <div class="btns"><button id="tsSave" class="go">Save</button><button id="tsCancel">Cancel</button>
          ${isNew ? "" : '<button id="tsDel" class="stop">Delete</button>'}</div></div>`;
      const clarity = cur => {
        const opts = V.clarity[$("tsLook").value] || [];
        $("tsClarity").innerHTML = `<option value="">–</option>` + opts.map(o => `<option value="${o.key}"${o.key === cur ? " selected" : ""}>${esc(o.label)}</option>`).join("");
        $("tsClarity").disabled = !opts.length;
      };
      clarity(d.clarity);
      $("tsLook").onchange = () => clarity($("tsClarity").value);
      const live = () => { $("tsLive").innerHTML = tasteWheel(radar, radarSeries(scores), 260); };
      const liveAro = () => { $("tsAroLive").innerHTML = aromaWheel(V, [...st.aromas.keys()], faultsOf("aromas"), 260); };
      fb.querySelectorAll("[data-sc]").forEach(el => el.oninput = () => {
        const k = el.dataset.sc;
        scores[k] = +el.value; el.classList.remove("unset");
        fb.querySelector(`[data-scv="${k}"]`).innerHTML = sval(S[k], scores[k]);
        setDirty(true); live();
      });
      $("tsClear").onclick = () => {
        Object.keys(scores).forEach(k => delete scores[k]);
        fb.querySelectorAll("[data-sc]").forEach(el => { el.value = 0; el.classList.add("unset"); fb.querySelector(`[data-scv="${el.dataset.sc}"]`).textContent = "–"; });
        live();
      };
      fb.querySelectorAll("[data-tk]").forEach(bt => bt.onclick = () => {
        const m = st[bt.dataset.tk], k = bt.dataset.t, s = m.get(k) || 0;
        const next = bt.dataset.f === "1" ? [2, 0, 1][s] : [1, 2, 0][s];        // a typical fault: off → fault → noted → off
        next ? m.set(k, next) : m.delete(k);
        bt.classList.toggle("on", next === 1); bt.classList.toggle("fault", next === 2);
        setDirty(true);
        if (bt.dataset.tk === "aromas") liveAro();
      });
      fb.querySelectorAll("[data-mark]").forEach(bt => bt.onclick = () => {
        const k = bt.dataset.mark; marks.has(k) ? marks.delete(k) : marks.add(k); bt.classList.toggle("on"); setDirty(true);
      });
      $("tsAsNose").onchange = () => { ownFlav = !$("tsAsNose").checked; $("tsFlav").hidden = !ownFlav; setDirty(true); };
      fb.querySelectorAll("input:not([type=range]):not([type=checkbox]), textarea, select").forEach(el => el.addEventListener("input", () => setDirty(true)));
      const close = () => { form = null; fb.innerHTML = ""; setDirty(false); render(); };
      $("tsCancel").onclick = close;
      $("tsSave").onclick = async () => {
        const ts = new Date($("tsTs").value).getTime() / 1000;
        if (isNaN(ts)) { alert("Pick a date and time."); return; }
        const kinds = ownFlav ? ["aromas", "flavours", "texture"] : ["aromas", "texture"];
        const data = { taster: $("tsWho").value, sample: $("tsSample").value, serve_c: $("tsServe").value, open_days: $("tsOpen").value,
          look: $("tsLook").value, clarity: $("tsClarity").value, colour_int: $("tsColInt").value, colour: $("tsColour").value, marks: [...marks],
          condition: $("tsCond").value, scores, aromas: [...st.aromas.keys()], flavours: ownFlav ? [...st.flavours.keys()] : [],
          texture: [...st.texture.keys()], faults: [...new Set(kinds.flatMap(faultsOf))], mousse: $("tsMousse").value,
          finish_style: $("tsFinStyle").value, quality: $("tsQuality").value, rating: $("tsRating").value, food: $("tsFood").value };
        const body = { ts, kind: "tasting", data, note: $("tsNote").value };
        try {
          await io.save(body, ev);
          form = null; setDirty(false); await reload();
        } catch (e) { fail(e); }
      };
      if ($("tsDel")) $("tsDel").onclick = async () => {
        if (!confirm("Delete this tasting?")) return;
        try { await io.del(ev.id); form = null; setDirty(false); await reload(); } catch (e) { fail(e); }
      };
      if (!isNew) lockForm(fb, ev.created_by, "tasting");
      if (!keep) fb.scrollIntoView({ behavior: "smooth", block: "start" });
    }

    render();
  }

  Object.assign(kit, {
    tastings: { card: tastingsCard, radar: tasteWheel, aromaWheel, ssiQuad, termNames, lvl, devCharts } });
})();
