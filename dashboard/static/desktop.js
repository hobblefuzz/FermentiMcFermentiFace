// The desktop app (desktop/app.py) only: files are saved, not shown.
// In the app's window a link to an export would open the file in the window
// (CSV, JSON) or fetch it without the login (Excel, ZIP); as a download the
// app asks where to save it. Same for the exports started from code
// (location.href = "/api/…csv").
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
})();
