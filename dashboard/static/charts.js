"use strict";
// Small canvas charts for the batch view (no library).
//
//   const c = miniChart(canvas, tipElement, spec);  c.redraw() after a resize
//
// spec = {
//   height,                                   CSS pixels
//   x: { min, max, fmt, label, integer },     shared by all panels; label = axis title
//   panels: [{ weight, title, y: {min, max, fmt, color, label}, y2?: {...}, layers: [...] }],
//                                             y.label / y2.label: axis title along the side
//   markers: [{ x, label, color, dash }],     vertical lines through all panels
//   hover: [{ x, html, prio }],               nearest one (by x) is shown as tooltip;
//                                             prio entries win when close (measurements over log points)
// }
// layer = { type, axis: "y"|"y2", color, dash, ... }
//   line   pts [[x, y], ...], width       (null y breaks the line)
//   points pts [[x, y, {hollow}]], r
//   bars   pts [[x, y, color]], w (bar width in x units)
//   hline  y, label
//   vband  x0, x1                          (shaded x range, full panel height)
//   hband  x0, x1, y                       (interval on a horizontal line)
window.miniChart = (() => {
  const css = v => getComputedStyle(document.documentElement).getPropertyValue(v).trim();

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
    let W = 600, geo = null, hover = null;
    const H = spec.height || 300;
    const hasY2 = spec.panels.some(p => p.y2);
    const yLbl = spec.panels.some(p => p.y.label), y2Lbl = spec.panels.some(p => p.y2 && p.y2.label);
    const pad = { l: yLbl ? 62 : 48, r: hasY2 ? (y2Lbl ? 58 : 44) : 16,
                  t: spec.markers && spec.markers.length ? 14 : 8, b: spec.x.label ? 40 : 26 };

    function fit() {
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
      if (L.type === "vband") {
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
        L.pts.forEach(([x, y, c]) => {
          if (y == null) return;
          ctx.fillStyle = c || col;
          const yy = sy(y);
          ctx.fillRect(sx(x) - bw / 2, Math.min(zero, yy), bw, Math.max(1, Math.abs(yy - zero)));
        });
      }
      ctx.setLineDash([]);
    }

    function draw() {
      const ctx = canvas.getContext("2d");
      ctx.clearRect(0, 0, W, H);
      const x0 = pad.l, x1 = W - pad.r;
      const { min: xmin, max: xmax } = spec.x;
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
      spec.panels.forEach((p, i) => {
        const b = boxes[i];
        const mk = ax => ax ? (v => b.bot - (v - ax.min) / ((ax.max - ax.min) || 1) * (b.bot - b.top)) : null;
        const sy = mk(p.y), sy2 = mk(p.y2);
        ctx.fillStyle = "rgba(255,255,255,.025)";             // each panel its own framed area
        ctx.fillRect(x0, b.top, x1 - x0, b.bot - b.top);
        ctx.textBaseline = "middle";
        const nT = Math.max(2, Math.min(5, Math.round((b.bot - b.top) / 40)));
        ticks(p.y.min, p.y.max, nT).forEach(v => {
          const y = sy(v); if (y < b.top - 0.5 || y > b.bot + 0.5) return;
          ctx.strokeStyle = "#1c232b"; ctx.beginPath(); ctx.moveTo(x0, y); ctx.lineTo(x1, y); ctx.stroke();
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
        ctx.strokeStyle = "#46515e"; ctx.lineWidth = 1.5; ctx.setLineDash([]);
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
        ctx.strokeStyle = m.color || "rgba(255,255,255,.25)"; ctx.lineWidth = 1;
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
      ticks(xmin, xmax, nx, spec.x.integer).forEach(v => ctx.fillText((spec.x.fmt || String)(v), sx(v), yBot + 6));
      if (spec.x.label) { ctx.textAlign = "center"; ctx.fillText(spec.x.label, (x0 + x1) / 2, yBot + 22); }
      geo = { x0, x1, sx, yTop, yBot };
      if (hover) {
        const x = sx(hover.x);
        ctx.strokeStyle = "rgba(255,255,255,.35)"; ctx.setLineDash([3, 3]); ctx.lineWidth = 1;
        ctx.beginPath(); ctx.moveTo(x, yTop); ctx.lineTo(x, yBot); ctx.stroke(); ctx.setLineDash([]);
      }
    }

    function hide() {
      if (!hover) return;
      hover = null; tip.hidden = true; draw();
    }
    function onMove(e) {
      const hv = spec.hover || [];
      if (!geo || !hv.length) return;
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

    const redraw = () => { fit(); draw(); };
    redraw();
    return { redraw };
  }

  create.range = range;
  return create;
})();
