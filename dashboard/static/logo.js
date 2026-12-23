"use strict";
// The logo: a tokkuri (sake flask) with a glaze, drawn from ratios, so every combination stays a valid flask.
//
//   tokkuri(par, opt) -> an <svg> as text
//   par  the shape (LOGO below) and mark (face | janome | none), mood (calm | alarm), cup
//   opt  size (px), tile (colour of the rounded square behind it), rx, mono (one colour), clay, glaze, ink, inkGlaze
//
// In the app the flask of a batch has no face: the glaze shows how far the batch is (0 planned … 1 finished).
// The files made from it (static/logo.svg, static/logo_tile.svg, the app icons): node desktop/make_logo.js
(() => {
/* belly: width over height; neck, lip, base: over the belly's width; neckY, bellyY: height of the narrowest and
   the widest point (0 top, 1 bottom); shoulder: how full the flask is above the belly; glaze: how far it has run
   down (0 bare, 1 all the way); drip: how uneven its edge is; stroke: the lines of the face. */
const LOGO = {
  belly: .66, neck: .40, lip: .60, base: .62, neckY: .17, bellyY: .66, shoulder: .46,
  glaze: .43, drip: .5, stroke: .11, mark: "face", mood: "calm", cup: false,
};
const MARKC = { clay: "#F1EAD6", glaze: "#4C78F0", ink: "#1A2650", inkGlaze: "#F7F2E4", tile: "#1A2650" };
let logoN = 0;
const f2 = v => +v.toFixed(2);
function flaskPath(p, cx = 50, y0 = 5, H = 90) {
  const B = p.belly * H / 2, N = B * p.neck, L = Math.max(B * p.lip, N + .8), S = B * p.base, r = Math.min(H * .035, L * .5);
  const yN = y0 + H * Math.max(p.neckY, .1), yB = Math.max(y0 + H * p.bellyY, yN + H * .2), y1 = y0 + H;
  // right half from the lip to the base; the left half is the same list mirrored and walked back
  const seg = [[L - r, y0], [L - r * .1, y0, L + r * .15, y0 + r * .9, L - r * .45, y0 + r * 1.7],
    [N + (L - N) * .22, y0 + (yN - y0) * .55, N, y0 + (yN - y0) * .75, N, yN],
    [N, yN + (yB - yN) * (.72 - .5 * p.shoulder), B, yB - (yB - yN) * (.28 + .5 * p.shoulder), B, yB],
    [B, yB + (y1 - yB) * .64, S + (B - S) * .6, y1, S, y1]];
  let d = `M${f2(cx - seg[0][0])} ${f2(y0)}H${f2(cx + seg[0][0])}`;
  for (const c of seg.slice(1)) d += "C" + c.map((v, i) => f2(i % 2 ? v : cx + v)).join(" ");
  d += `H${f2(cx - S)}`;
  for (let i = seg.length - 1; i > 0; i--) {
    const c = seg[i], q = seg[i - 1], e = q.slice(-2);
    d += "C" + [c[2], c[3], c[0], c[1], e[0], e[1]].map((v, k) => f2(k % 2 ? v : cx - v)).join(" ");
  }
  return { B, yB, y0, y1, H, cx, d: d + "Z" };
}
function markPaths(p, g) {                                // the face, or the janome rings of a tasting cup
  const { B, yB, cx } = g, w = f2(B * p.stroke * 1.4), y = yB - B * .02;
  if (p.mark === "none") return "";
  if (p.mark === "janome") return `<circle cx="${cx}" cy="${f2(y)}" r="${f2(B * .5)}" fill="none" stroke="currentColor" stroke-width="${f2(w * 1.3)}"/>
    <circle cx="${cx}" cy="${f2(y)}" r="${f2(B * .2)}" fill="currentColor"/>`;
  const ex = B * .44, er = B * .2, sw = B * .23, ys = y + B * .27;
  const eye = s => p.mood === "calm"
    ? `<path d="M${f2(cx + s * ex - er)} ${f2(y)}Q${f2(cx + s * ex)} ${f2(y - er * 1.6)} ${f2(cx + s * ex + er)} ${f2(y)}"/>`
    : `<circle cx="${f2(cx + s * ex)}" cy="${f2(y - er * .4)}" r="${f2(w * .8)}" fill="currentColor" stroke="none"/>`;
  const mouth = p.mood === "alarm" ? `<ellipse cx="${cx}" cy="${f2(ys + B * .1)}" rx="${f2(B * .1)}" ry="${f2(B * .13)}" fill="currentColor" stroke="none"/>`
    : `<path d="M${f2(cx - sw)} ${f2(ys)}Q${cx} ${f2(ys + sw * 1.25)} ${f2(cx + sw)} ${f2(ys)}"/>`;
  return `<g fill="none" stroke="currentColor" stroke-width="${w}" stroke-linecap="round">${eye(-1)}${eye(1)}${mouth}</g>`;
}
function glazePath(p, g) {                                // everything above the edge; the edge has five soft drips
  const y = g.y0 + g.H * p.glaze, x0 = g.cx - g.B - 1, W = 2 * g.B + 2, a = g.H * .11 * p.drip * (p.glaze <= .02 || p.glaze >= .98 ? 0 : 1);
  if (p.glaze >= .98) return `M-5 -5H105V105H-5Z`;
  const k = [.1, .95, -.35, .55, -.55, .8, 0], n = k.length - 1;
  let d = `M${f2(x0)} -5V${f2(y + a * k[0])}`;
  for (let i = 0; i < n; i++) {
    const xa = x0 + W * i / n, xb = x0 + W * (i + 1) / n, h = (xb - xa) / 2;
    d += `C${f2(xa + h)} ${f2(y + a * k[i])} ${f2(xb - h)} ${f2(y + a * k[i + 1])} ${f2(xb)} ${f2(y + a * k[i + 1])}`;
  }
  return d + "V-5Z";
}
/* opt: size (px), tile (colour of the rounded square, or null), mono (one colour, face and edge cut out), clay, glaze, ink, inkGlaze */
function tokkuri(par = {}, opt = {}) {
  const p = { ...LOGO, ...par }, c = { ...MARKC, ...opt }, id = "tk" + (++logoN);
  const g = flaskPath(p, p.cup ? 40 : 50), m = markPaths(p, g), gl = glazePath(p, g);
  const X = Math.min(84, g.cx + g.B + 9), cw = 15, yT = 73, yb = g.y1;
  const cup = `M${X - cw} ${yT + 1.5}Q${X - cw} ${yT} ${X - cw + 1.5} ${yT}H${X + cw - 1.5}Q${X + cw} ${yT} ${X + cw} ${yT + 1.5}C${X + cw} ${yT + 13} ${X + cw * .7} ${yb} ${X + cw * .42} ${yb}H${X - cw * .42}C${X - cw * .7} ${yb} ${X - cw} ${yT + 13} ${X - cw} ${yT + 1.5}Z`;
  const cut = p.cup ? `<mask id="${id}k" maskUnits="userSpaceOnUse" x="-5" y="-5" width="115" height="110"><rect x="-5" y="-5" width="115" height="110" fill="#fff"/><path d="${cup}" fill="#000" stroke="#000" stroke-width="7"/></mask>` : "";
  const T = opt.tile, k = p.cup ? .66 : .72, o = f2((100 - 100 * k) / 2), tr = T ? ` transform="translate(${o} ${o}) scale(${k})"` : "";
  let art;
  if (opt.mono) art = `<mask id="${id}m" maskUnits="userSpaceOnUse" x="-5" y="-5" width="115" height="110"><rect x="-5" y="-5" width="115" height="110" fill="#fff"/><g color="#000">${m}</g></mask>
    ${cut}<g fill="${opt.mono}"><g${p.cup ? ` mask="url(#${id}k)"` : ""}><path d="${g.d}" mask="url(#${id}m)"/></g>${p.cup ? `<path d="${cup}"/>` : ""}</g>`;
  else art = `<clipPath id="${id}c"><path d="${g.d}"/></clipPath><clipPath id="${id}w"><path class="tkglaze" d="${gl}"/></clipPath>${cut}
    <g${p.cup ? ` mask="url(#${id}k)"` : ""}><path d="${g.d}" fill="${c.clay}"/><g color="${c.ink}">${m}</g>
    <g clip-path="url(#${id}c)"><g clip-path="url(#${id}w)"><rect x="-5" y="-5" width="110" height="110" fill="${c.glaze}"/><g color="${c.inkGlaze}">${m}</g></g></g></g>
    ${p.cup ? `<path d="${cup}" fill="${c.clay}"/>` : ""}`;
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"${opt.size ? ` width="${opt.size}" height="${opt.size}"` : ""} role="img" aria-label="${opt.label || "Tokkuri"}">${
    T ? `<rect width="100" height="100" rx="${opt.rx ?? 23}" fill="${T}"/>` : ""}<g${tr}>${art}</g></svg>`;
}

const api = { tokkuri, LOGO, MARKC };
if (typeof module !== "undefined") module.exports = api; else Object.assign(window, api);
})();
