"use strict";
// Small canvas charts for the batch view (no library).
//
//   const c = miniChart(canvas, tipElement, spec);  c.redraw() after a resize,
//   c.setSpec(spec) to show new data (keeps the zoom and the event handlers)
//
// spec = {
//   height,                                   CSS pixels
//   x: { min, max, fmt, label, integer },     shared by all panels; label = axis title
//   panels: [{ weight, title, y: {min, max, fmt, color, label}, y2?: {...}, layers: [...] }],
//                                             y.label / y2.label: axis title along the side
//   markers: [{ x, label, color, dash }],     vertical lines through all panels
//   hover: [{ x, html, prio }],               nearest one (by x) is shown as tooltip;
//                                             prio entries win when close (measurements over log points)
//   zoom: { min, view, onZoom },              optional x zoom: drag across (mouse), pinch (touch,
//                                             trackpad), swipe sideways to pan, double-click resets;
//                                             min = narrowest span, view = [x0, x1] to start with
// }
// layer = { type, axis: "y"|"y2", color, dash, ... }
//   line   pts [[x, y], ...], width       (null y breaks the line)
//   points pts [[x, y, {hollow}]], r
//   bars   pts [[x, y, color, y0]], w (bar width in x units); y0: bar base (default 0, for stacking)
//   hline  y, label
//   vband  x0, x1                          (shaded x range, full panel height)
//   hband  x0, x1, y                       (interval on a horizontal line)
//   area   pts [[x, lo, hi], ...]           (filled between two lines; null breaks it)
window.miniChart = (() => {
  const css = v => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
  const rgba = (v, a) => `rgba(${css(v)},${a})`;           // v: an "r,g,b" variable of the theme

  function ticks(min, max, n, integer) {
    const span = max - min || 1, raw = span / n;
    const mag = Math.pow(10, Math.floor(Math.log10(raw)));
    let step = [1, 2, 2.5, 5, 10].map(f => f * mag).find(s => s >= raw) || 10 * mag;
    if (integer) step = Math.max(1, Math.round(step));
    const out = [];
    for (let v = Math.ceil(min / step - 1e-9) * step; v <= max + step * 1e-9; v += step)
      out.push(+v.toFixed(10));
    return out;
  }

  // [lo, hi] around the finite values, padded; at least minSpan wide.
  function range(vals, pad = 0.08, minSpan = 1) {
    const v = vals.filter(x => x != null && isFinite(x));
    if (!v.length) return null;
    let lo = Math.min(...v), hi = Math.max(...v);
    if (hi - lo < minSpan) { const m = (hi + lo) / 2; lo = m - minSpan / 2; hi = m + minSpan / 2; }
    const p = (hi - lo) * pad;
    return [lo - p, hi + p];
  }

  function create(canvas, tip, spec) {
    let W = 600, H = 300, pad = null, geo = null, hover = null;
    let view = null, sel = null, drag = null;        // view: [x0, x1] while zoomed; sel: brush in x units

    function layout() {
      H = spec.height || 300;
      const hasY2 = spec.panels.some(p => p.y2);
      const yLbl = spec.panels.some(p => p.y.label), y2Lbl = spec.panels.some(p => p.y2 && p.y2.label);
      pad = { l: yLbl ? 62 : 48, r: hasY2 ? (y2Lbl ? 58 : 44) : 16,
              t: spec.markers && spec.markers.length ? 14 : 8, b: spec.x.label ? 40 : 26 };
    }

    function fit() {
      layout();
      const dpr = window.devicePixelRatio || 1;
      W = canvas.clientWidth || 600;
      canvas.width = Math.round(W * dpr);
      canvas.height = Math.round(H * dpr);
      canvas.style.height = H + "px";
      canvas.getContext("2d").setTransform(dpr, 0, 0, dpr, 0, 0);
    }

    function layer(ctx, L, sx, sy, b, x0, x1) {
      const col = L.color || css("--accent");
      ctx.setLineDash(L.dash || []);
      ctx.strokeStyle = col; ctx.fillStyle = col;
      if (L.type === "area") {
        const runs = [[]];
        L.pts.forEach(p => { if (p[0] == null || p[1] == null || p[2] == null) runs.push([]); else runs[runs.length - 1].push(p); });
        runs.filter(r => r.length > 1).forEach(r => {
          ctx.beginPath();
          r.forEach(([x, lo], i) => i ? ctx.lineTo(sx(x), sy(lo)) : ctx.moveTo(sx(x), sy(lo)));
          [...r].reverse().forEach(([x, , hi]) => ctx.lineTo(sx(x), sy(hi)));
          ctx.closePath(); ctx.fill();
        });
      } else if (L.type === "vband") {
        ctx.fillRect(sx(L.x0), b.top, sx(L.x1) - sx(L.x0), b.bot - b.top);
      } else if (L.type === "hband") {
        const y = sy(L.y);
        ctx.fillRect(sx(L.x0), y - 4, sx(L.x1) - sx(L.x0), 8);
      } else if (L.type === "hline") {
        const y = sy(L.y);
        ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(x0, y); ctx.lineTo(x1, y); ctx.stroke();
        if (L.label) { ctx.textAlign = "right"; ctx.textBaseline = "bottom"; ctx.fillText(L.label, x1 - 4, y - 2); }
      } else if (L.type === "line") {
        ctx.lineWidth = L.width || 1.8; ctx.lineJoin = "round"; ctx.lineCap = "round";
        let open = false;
        ctx.beginPath();
        L.pts.forEach(([x, y]) => {
          if (y == null || x == null) { open = false; return; }
          if (open) ctx.lineTo(sx(x), sy(y)); else { ctx.moveTo(sx(x), sy(y)); open = true; }
        });
        ctx.stroke();
      } else if (L.type === "points") {
        ctx.setLineDash([]);
        L.pts.forEach(([x, y, o]) => {
          if (y == null) return;
          ctx.beginPath(); ctx.arc(sx(x), sy(y), L.r || 3.2, 0, 6.29);
          if (o && o.hollow) { ctx.lineWidth = 1.4; ctx.stroke(); } else ctx.fill();
        });
      } else if (L.type === "bars") {
        const bw = Math.max(3, Math.min(16, Math.abs(sx(L.w || 1) - sx(0)) * 0.6));
        const zero = sy(0);
        L.pts.forEach(([x, y, c, y0]) => {
          if (y == null) return;
          ctx.fillStyle = c || col;
          const yy = sy(y), base = y0 == null ? zero : sy(y0);
          ctx.fillRect(sx(x) - bw / 2, Math.min(base, yy), bw, Math.max(1, Math.abs(yy - base)));
        });
      }
      ctx.setLineDash([]);
    }

    // while zoomed: the y range of an axis fitted to the values in view (never wider
    // than the full range, at least 15 % of it); reference lines don't count
    function fitY(p, axis, xmin, xmax) {
      const ax = p[axis];
      if (!view || !ax) return ax;
      let lo = Infinity, hi = -Infinity;
      const add = v => { if (v != null && isFinite(v)) { if (v < lo) lo = v; if (v > hi) hi = v; } };
      (p.layers || []).forEach(L => {
        if ((L.axis || "y") !== axis || !L.pts) return;
        if (L.type === "bars") add(0);
        const joined = L.type === "line" || L.type === "area", ok = q => q && q[0] != null && q[1] != null;
        L.pts.forEach((q, j) => {
          if (!ok(q)) return;
          if (q[0] >= xmin && q[0] <= xmax) { add(q[1]); if (L.type === "area") add(q[2]); }
          const r = L.pts[j + 1];
          if (joined && ok(r)) [xmin, xmax].forEach(e => {      // a line crossing the edge: its value there
            if ((q[0] - e) * (r[0] - e) >= 0) return;
            const t = (e - q[0]) / (r[0] - q[0]);
            add(q[1] + t * (r[1] - q[1]));
            if (L.type === "area" && q[2] != null && r[2] != null) add(q[2] + t * (r[2] - q[2]));
          });
        });
      });
      if (!(hi >= lo)) return ax;
      const full = ax.max - ax.min, minSpan = full * 0.15;
      if (hi - lo < minSpan) { const m = (lo + hi) / 2; lo = m - minSpan / 2; hi = m + minSpan / 2; }
      const pd = (hi - lo) * 0.08;
      lo = Math.max(ax.min, lo - pd); hi = Math.min(ax.max, hi + pd);
      if (hi - lo < minSpan) { if (lo === ax.min) hi = lo + minSpan; else lo = hi - minSpan; }
      return { ...ax, min: lo, max: hi };
    }

    function draw() {
      const ctx = canvas.getContext("2d");
      ctx.clearRect(0, 0, W, H);
      const x0 = pad.l, x1 = W - pad.r;
      const [xmin, xmax] = view || [spec.x.min, spec.x.max];
      const sx = v => x0 + (v - xmin) / ((xmax - xmin) || 1) * (x1 - x0);
      // space above each panel: room for its title, else a small gap
      const above = spec.panels.map((p, i) => p.title ? 22 : i ? 14 : 0), n = spec.panels.length;
      const total = H - pad.t - pad.b - above.reduce((a, v) => a + v, 0);
      const wsum = spec.panels.reduce((s, p) => s + (p.weight || 1), 0);
      let top = pad.t;
      ctx.font = "11px system-ui";
      const boxes = spec.panels.map((p, i) => {
        top += above[i];
        const h = total * (p.weight || 1) / wsum, b = { top, bot: top + h };
        top += h;
        return b;
      });
      spec.panels.forEach((p0, i) => {
        const b = boxes[i];
        const p = { ...p0, y: fitY(p0, "y", xmin, xmax), y2: fitY(p0, "y2", xmin, xmax) };
        const mk = ax => ax ? (v => b.bot - (v - ax.min) / ((ax.max - ax.min) || 1) * (b.bot - b.top)) : null;
        const sy = mk(p.y), sy2 = mk(p.y2);
        ctx.fillStyle = css("--tint");             // each panel its own framed area
        ctx.fillRect(x0, b.top, x1 - x0, b.bot - b.top);
        ctx.textBaseline = "middle";
        const nT = Math.max(2, Math.min(5, Math.round((b.bot - b.top) / 40)));
        ticks(p.y.min, p.y.max, nT).forEach(v => {
          const y = sy(v); if (y < b.top - 0.5 || y > b.bot + 0.5) return;
          ctx.strokeStyle = css("--chart-grid"); ctx.beginPath(); ctx.moveTo(x0, y); ctx.lineTo(x1, y); ctx.stroke();
          ctx.fillStyle = p.y.color || css("--dim"); ctx.textAlign = "right";
          ctx.fillText((p.y.fmt || String)(v), x0 - 6, y);
        });
        if (p.y2) ticks(p.y2.min, p.y2.max, nT).forEach(v => {
          const y = sy2(v); if (y < b.top - 0.5 || y > b.bot + 0.5) return;
          ctx.fillStyle = p.y2.color || css("--dim"); ctx.textAlign = "left";
          ctx.fillText((p.y2.fmt || String)(v), x1 + 6, y);
        });
        ctx.save();
        ctx.beginPath(); ctx.rect(x0, b.top, x1 - x0, b.bot - b.top); ctx.clip();
        (p.layers || []).forEach(L => layer(ctx, L, sx, L.axis === "y2" ? sy2 : sy, b, x0, x1));
        ctx.restore();
        ctx.strokeStyle = css("--chart-axis"); ctx.lineWidth = 1.5; ctx.setLineDash([]);
        ctx.strokeRect(x0, b.top, x1 - x0, b.bot - b.top);
        if (p.title) {
          ctx.fillStyle = css("--dim"); ctx.textAlign = "left"; ctx.textBaseline = "bottom";
          ctx.fillText(p.title, x0 + 2, b.top - 4);
        }
        const side = (ax, x, rot) => {                       // axis title, centred on the panel
          if (!ax || !ax.label) return;
          ctx.save(); ctx.translate(x, (b.top + b.bot) / 2); ctx.rotate(rot);
          ctx.fillStyle = ax.color || css("--dim"); ctx.textAlign = "center"; ctx.textBaseline = "middle";
          ctx.fillText(ax.label, 0, 0); ctx.restore();
        };
        side(p.y, 10, -Math.PI / 2);
        side(p.y2, W - 10, Math.PI / 2);
      });
      const yTop = boxes[0].top, yBot = boxes[n - 1].bot;
      (spec.markers || []).forEach(m => {
        if (m.x < xmin || m.x > xmax) return;
        const x = sx(m.x);
        ctx.strokeStyle = m.color || rgba("--fg-rgb", .25); ctx.lineWidth = 1;
        ctx.setLineDash(m.dash || [2, 3]);
        ctx.beginPath(); ctx.moveTo(x, yTop); ctx.lineTo(x, yBot); ctx.stroke(); ctx.setLineDash([]);
        if (m.label) {                                 // vertical label along the line
          ctx.save(); ctx.translate(x + 3, yTop + 4); ctx.rotate(Math.PI / 2);
          ctx.fillStyle = m.color || css("--dim"); ctx.textAlign = "left"; ctx.textBaseline = "bottom";
          ctx.fillText(m.label, 0, 0); ctx.restore();
        }
      });
      ctx.fillStyle = css("--dim"); ctx.textBaseline = "top"; ctx.textAlign = "center";
      const nx = Math.max(3, Math.min(12, Math.round((x1 - x0) / 60)));
      ticks(xmin, xmax, nx, spec.x.integer && xmax - xmin >= 4).forEach(v => ctx.fillText((spec.x.fmt || String)(v), sx(v), yBot + 6));
      if (spec.x.label) { ctx.textAlign = "center"; ctx.fillText(spec.x.label, (x0 + x1) / 2, yBot + 22); }
      geo = { x0, x1, sx, yTop, yBot, xmin, xmax };
      if (sel) {                                       // brush while dragging to zoom
        const a = sx(Math.min(sel[0], sel[1])), b = sx(Math.max(sel[0], sel[1]));
        ctx.fillStyle = rgba("--accent-rgb", .16); ctx.fillRect(a, yTop, b - a, yBot - yTop);
        ctx.strokeStyle = rgba("--accent-rgb", .6); ctx.lineWidth = 1; ctx.strokeRect(a, yTop, b - a, yBot - yTop);
      }
      if (hover) {
        const x = sx(hover.x);
        ctx.strokeStyle = rgba("--fg-rgb", .35); ctx.setLineDash([3, 3]); ctx.lineWidth = 1;
        ctx.beginPath(); ctx.moveTo(x, yTop); ctx.lineTo(x, yBot); ctx.stroke(); ctx.setLineDash([]);
      }
    }

    function hide() {
      if (!hover) return;
      hover = null; tip.hidden = true; draw();
    }
    function onMove(e) {
      const hv = (spec.hover || []).filter(h => !geo || (h.x >= geo.xmin && h.x <= geo.xmax));
      if (drag) { hide(); return; }
      if (!geo || !hv.length) { hide(); return; }
      const r = canvas.getBoundingClientRect(), mx = (e.clientX - r.left) * (W / r.width);
      const nearest = (list, maxPx) => {
        let best = null, bd = Infinity;
        list.forEach(h => { const d = Math.abs(geo.sx(h.x) - mx); if (d < bd) { bd = d; best = h; } });
        return bd <= maxPx ? best : null;
      };
      const best = nearest(hv.filter(h => h.prio), 14) || nearest(hv, 40);
      if (!best) { hide(); return; }
      if (best !== hover) { hover = best; draw(); }
      tip.innerHTML = best.html; tip.hidden = false;
      const px = geo.sx(best.x) * (r.width / W);
      const half = tip.offsetWidth / 2 + 4;
      tip.style.left = Math.max(half, Math.min(r.width - half, px)) + "px";
    }
    canvas.addEventListener("mousemove", onMove);
    canvas.addEventListener("mouseleave", hide);

    // ── x zoom
    let resetBtn = null;
    const full = () => [spec.x.min, spec.x.max];
    function setView(a, b) {
      const [fa, fb] = full(), fs = fb - fa;
      const span = Math.max(b - a, (spec.zoom && spec.zoom.min) || fs / 50);
      if (!(fs > 0) || span >= fs * 0.999) view = null;
      else {
        const lo = Math.max(fa, Math.min(fb - span, a + (b - a) / 2 - span / 2));
        view = [lo, lo + span];
      }
      if (resetBtn) resetBtn.hidden = !view;
      if (spec.zoom && spec.zoom.onZoom) spec.zoom.onZoom(view && view.slice());
      draw();
    }
    const xAt = clientX => {                         // client px → x value (current view)
      const r = canvas.getBoundingClientRect(), px = (clientX - r.left) * (W / r.width);
      return geo.xmin + (px - geo.x0) / ((geo.x1 - geo.x0) || 1) * (geo.xmax - geo.xmin);
    };
    const perPx = () => {                            // x units per client px
      const r = canvas.getBoundingClientRect();
      return (geo.xmax - geo.xmin) / ((geo.x1 - geo.x0) || 1) * (W / r.width);
    };
    const ptrs = new Map();
    function zoomInit() {
      canvas.classList.add("zoomable");
      canvas.style.touchAction = "pan-y";            // vertical swipes still scroll the page
      resetBtn = document.createElement("button");
      resetBtn.type = "button"; resetBtn.className = "zreset"; resetBtn.textContent = "Reset zoom";
      resetBtn.title = "Show the whole range (or double-click the chart)";
      resetBtn.hidden = true;
      resetBtn.onclick = () => setView(...full());
      canvas.parentElement.appendChild(resetBtn);
      canvas.addEventListener("pointerdown", e => {
        if (!spec.zoom || !geo || (e.pointerType === "mouse" && e.button !== 0)) return;
        ptrs.set(e.pointerId, e.clientX);
        try { canvas.setPointerCapture(e.pointerId); } catch (err) { /* ignore */ }
        const xs = [...ptrs.values()];
        if (xs.length === 2) drag = { mode: "pinch", d0: Math.abs(xs[0] - xs[1]) || 1,
                                      v0: [geo.xmin, geo.xmax], c: xAt((xs[0] + xs[1]) / 2) };
        else if (xs.length === 1) drag = e.pointerType === "mouse"
          ? { mode: "brush", a: xAt(e.clientX), px: e.clientX }
          : { mode: "pan", px: e.clientX, v0: [geo.xmin, geo.xmax], k: perPx() };
        sel = null;
      });
      canvas.addEventListener("pointermove", e => {
        if (!drag || !ptrs.has(e.pointerId)) return;
        ptrs.set(e.pointerId, e.clientX);
        if (drag.mode === "brush") {
          sel = Math.abs(e.clientX - drag.px) > 4 ? [drag.a, xAt(e.clientX)] : null;
          hide(); draw();
        } else if (drag.mode === "pan" && view) {
          const dx = (e.clientX - drag.px) * drag.k;
          setView(drag.v0[0] - dx, drag.v0[1] - dx);
        } else if (drag.mode === "pinch") {
          const xs = [...ptrs.values()], k = drag.d0 / (Math.abs(xs[0] - xs[1]) || 1);
          setView(drag.c - (drag.c - drag.v0[0]) * k, drag.c + (drag.v0[1] - drag.c) * k);
        }
      });
      const up = e => {
        if (!ptrs.has(e.pointerId)) return;
        ptrs.delete(e.pointerId);
        if (drag && drag.mode === "brush" && sel && e.type === "pointerup") {
          const a = Math.min(...sel), b = Math.max(...sel);
          sel = null;
          if (Math.abs(geo.sx(b) - geo.sx(a)) > 8) setView(a, b); else draw();
        } else if (sel) { sel = null; draw(); }
        drag = null;                                 // a pinch ends when either finger lifts
      };
      canvas.addEventListener("pointerup", up);
      canvas.addEventListener("pointercancel", up);
      canvas.addEventListener("dblclick", () => { if (view) setView(...full()); });
      canvas.addEventListener("wheel", e => {
        if (!spec.zoom || !geo) return;
        if (e.ctrlKey) {                             // trackpad pinch (or ctrl + wheel)
          e.preventDefault();
          const c = xAt(e.clientX), k = Math.exp(Math.max(-0.5, Math.min(0.5, e.deltaY * 0.01)));
          setView(c - (c - geo.xmin) * k, c + (geo.xmax - c) * k);
        } else if (view && Math.abs(e.deltaX) > Math.abs(e.deltaY)) {   // sideways swipe pans
          e.preventDefault();
          const dx = e.deltaX * perPx();
          setView(geo.xmin + dx, geo.xmax + dx);
        }
      }, { passive: false });
    }

    const redraw = () => { fit(); draw(); };
    function setSpec(s) {
      spec = s;
      if (spec.zoom && !resetBtn) zoomInit();
      if (view) {                                    // keep the zoom inside the new range
        const [fa, fb] = full();
        if (view[1] - view[0] >= fb - fa) view = null;
        else { const sh = Math.max(0, fa - view[0]) - Math.max(0, view[1] - fb); view = [view[0] + sh, view[1] + sh]; }
        if (resetBtn) resetBtn.hidden = !view;
      }
      hover = null; tip.hidden = true;
      redraw();
    }
    if (spec.zoom) {
      zoomInit();
      const v = spec.zoom.view;
      if (v && v[1] > v[0]) {
        const [fa, fb] = full();
        if (v[1] - v[0] < fb - fa) view = [Math.max(fa, v[0]), Math.min(fb, v[1])];
        if (view && view[1] - view[0] <= 0) view = null;
        resetBtn.hidden = !view;
      }
    }
    redraw();
    return { redraw, setSpec };
  }

  create.range = range;
  return create;
})();
