"use strict";
// Small pieces every page uses:
//   ico(name)             an icon of templates/icons.svg as text
//   flask(size, status, progress)
//                         a batch as its flask: bare while planned, the glaze runs down with the progress (0 … 1,
//                         null = not known yet) while it runs, glazed all over when finished
//   pageLive()            called when a page starts to load: live() is true until another page is opened. Pages load in
//                         steps; after each wait a page asks live() and stops if it was left, else it would draw into
//                         the page shown now (another batch!). Cards ask box.isConnected instead.
//   pageFail(fail)        for .catch of a page: reports the error only while that page is still shown
//   pickBar(attr, opts, cur)
//                         one of a few choices as a bar: opts [[key, label], …], the buttons carry data-<attr>="<key>";
//                         pickSet(root, attr, cur) marks another one without drawing anew
//   dlMenu(items)         the downloads of a card as a menu: [[href, label, tool tip], …]
//   details.menu          a button that opens a menu: closes by a click outside, on an entry, or Esc
(() => {
  window.ico = name => `<svg class="ic" aria-hidden="true"><use href="#i-${name}"/></svg>`;
  window.pickBar = (attr, opts, cur, label = "") => `<div class="ranges" role="group"${label ? ` aria-label="${label}"` : ""}>${opts.map(([k, l]) =>
    `<button type="button" data-${attr}="${k}" aria-pressed="${k === cur}"${k === cur ? ' class="active"' : ""}>${l}</button>`).join("")}</div>`;
  window.pickSet = (root, attr, cur) => root.querySelectorAll(`[data-${attr}]`).forEach(b => {
    const on = b.getAttribute("data-" + attr) === cur; b.classList.toggle("active", on); b.setAttribute("aria-pressed", on); });
  window.dlMenu = items => `<details class="menu"><summary class="dlbtn">${ico("save")} Export</summary><div class="menubox">${items.map(([href, l, t]) =>
    `<a href="${href}" title="${t || ""}">${l}</a>`).join("")}</div></details>`;
  const COLS = { glaze: "var(--glaze)", clay: "var(--clay)" };
  window.flask = (size, status, progress) => {
    const level = status === "planned" ? 0 : status === "finished" ? 1 : 0.1 + 0.8 * (progress == null ? 0.12 : Math.min(1, Math.max(0, progress)));
    return tokkuri({ mark: "none", glaze: level }, { size, ...COLS, label: progress == null ? "Batch" : `Batch, ${Math.round(100 * progress)} %` });
  };
  // the share of the time from the start to the forecast's end; null without a forecast
  window.batchProgress = b => b.pressed ? 1 : b.target_date && b.started && b.target_date > b.started
    ? Math.min(1, (Date.now() / 1000 - b.started) / (b.target_date - b.started)) : null;
  document.querySelectorAll("[data-logo]").forEach(el => { el.innerHTML = tokkuri({}, { size: 36, ...COLS }); });

  let pageNo = 0;
  window.pageOpened = () => {                          // app.js, on every change of the page
    pageNo++;
    document.querySelectorAll("dialog.sheet").forEach(d => d.remove());   // an open one would block the new page
  };
  window.pageLive = () => { const n = pageNo; return () => n === pageNo; };
  window.pageFail = fail => { const live = pageLive(); return e => { if (live()) fail(e); }; };

  const closeMenus = keep => document.querySelectorAll("details.menu[open]").forEach(d => { if (d !== keep) d.open = false; });
  document.addEventListener("click", e => {
    const d = e.target.closest("details.menu");
    closeMenus(d && !e.target.closest(".menubox") ? d : null);
  });
  document.addEventListener("toggle", e => {            // opens to the left of its button, or to the right where that has no room
    const m = e.target.matches && e.target.matches("details.menu[open]") && e.target.querySelector(".menubox");
    if (!m) return;
    m.style.cssText = "";
    if (m.getBoundingClientRect().left < 8) m.style.cssText = "right:auto;left:0";
  }, true);
  document.addEventListener("keydown", e => {
    const d = e.key === "Escape" && document.querySelector("details.menu[open]");
    if (d) { d.open = false; d.querySelector("summary").focus(); }
  });
})();
