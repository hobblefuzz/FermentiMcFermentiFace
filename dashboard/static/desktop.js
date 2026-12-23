// The desktop app (desktop/app.py) only.
//
// Files are saved, not shown: in the app's window a link to an export would
// open the file in the window (CSV, JSON) or fetch it without the login
// (Excel, ZIP); as a download the app asks where to save it. Same for the
// exports started from code (location.href = "/api/…csv").
//
// Unsaved entries: this page tells the app when it has entries that are not
// saved yet (brewing_base.js sends "unsaved"), so the app asks before it quits.
(function () {
  "use strict";
  const FILE = /\.(xlsx|csv|json|zip|ics|mcpb)$|\/api\/backup\/download$/;
  const isFile = u => u.origin === location.origin && FILE.test(u.pathname);
  document.addEventListener("click", e => {
    const a = e.target.closest && e.target.closest("a[href]");
    if (!a || a.hasAttribute("download")) return;
    if (isFile(new URL(a.href, location.href))) a.setAttribute("download", "");
  }, true);
  window.saveFile = href => {
    const a = document.createElement("a");
    a.href = href; a.download = "";
    document.body.appendChild(a); a.click(); a.remove();
  };

  const URL_ = "/api/desktop/unsaved";
  const page = Math.random().toString(36).slice(2) + Date.now().toString(36);   // this window or tab
  let unsaved = false;
  const body = on => JSON.stringify({ page, on });
  const tell = on => fetch(URL_, { method: "POST", headers: { "Content-Type": "application/json" },
                                   body: body(on), keepalive: true }).catch(() => {});
  document.addEventListener("unsaved", e => { unsaved = e.detail; tell(unsaved); });
  // the page is closed or left: nothing unsaved here any more; back from the cache: as it was
  window.addEventListener("pagehide", () => {
    if (unsaved) navigator.sendBeacon(URL_, new Blob([body(false)], { type: "application/json" }));
  });
  window.addEventListener("pageshow", e => { if (e.persisted && unsaved) tell(true); });
})();
