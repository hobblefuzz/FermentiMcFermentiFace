"use strict";
// Backups (backup.py): card on the System page, reminder above every view.
(() => {
  const el = id => document.getElementById(id);
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  const pad = n => String(n).padStart(2, "0");
  const when = ts => { const d = new Date(ts * 1000); return `${pad(d.getDate())}.${pad(d.getMonth() + 1)}.${d.getFullYear()} ${pad(d.getHours())}:${pad(d.getMinutes())}`; };
  const ago = ts => {
    const s = Date.now() / 1000 - ts;
    if (s < 3600) return `${Math.max(1, Math.round(s / 60))} min ago`;
    if (s < 48 * 3600) return `${Math.round(s / 3600)} h ago`;
    return `${Math.round(s / 86400)} days ago`;
  };
  const mb = b => b == null ? "–" : b >= 1e9 ? `${(b / 1e9).toFixed(1)} GB` : `${(b / 1e6).toFixed(1)} MB`;
  const HIDE_KEY = "fmcff_backup_hidden";             // reminder closed for this browser session
  let S = null;

  async function load() {
    S = await fetch("/api/backup", { cache: "no-store" }).then(r => r.json());
    remind();
    return S;
  }

  function remind() {
    const box = el("backupDue");
    if (!S || !S.due || sessionStorage.getItem(HIDE_KEY)) { box.hidden = true; return; }
    box.hidden = false;
    box.innerHTML = `💾 ${S.last ? `Last backup ${ago(S.last)}.` : "No backup yet."}
      <a class="btnlink" href="/api/backup/download" data-dl>⬇ Download backup</a>
      <a href="#system">Backup settings</a>
      <button class="x" title="Hide until the browser is closed">×</button>`;
    box.querySelector(".x").onclick = () => { sessionStorage.setItem(HIDE_KEY, "1"); box.hidden = true; };
    box.querySelector("[data-dl]").onclick = afterDownload;
  }
  const afterDownload = () => setTimeout(() => load().then(() => { if (!el("backupCard").closest(".view").hidden) render(); }), 2500);

  const HELP = "A backup is one ZIP file with the databases (fermenter log, recipes and batches, water) and the settings "
    + "files of data/. Download: save it on a PC, phone or cloud drive. USB stick: on a Raspberry Pi the dashboard copies "
    + "a backup to a stick once a day and unmounts the stick afterwards, so a power cut does no harm. Restore: the current "
    + "data is saved to data/backups/ first; files the backup does not hold stay as they are. The user accounts of this "
    + "dashboard stay as they are; accounts only in the backup are added.";

  function usbHtml() {
    const u = S.usb;
    if (!u.configured) return `<p class="hint">Not set up here. On a Raspberry Pi: format a USB stick as FAT32 or exFAT, name it
      <b>${esc(u.label)}</b>, run <code>sudo sh dashboard/deploy/usb-backup.sh</code> once (README → Backup).
      In a server container (e.g. Proxmox) back up the container instead.</p>`;
    const ok = u.ok, err = u.error && (!ok || u.try > ok.ts);
    return `<div class="sub">Stick <b>${esc(u.label)}</b>: ${u.present ? "plugged in" : '<span class="warnc">not found</span>'}</div>
      <div class="sub">Last copy: ${ok ? `${when(ok.ts)} · ${mb(ok.bytes)} · ${ok.count} on the stick · ${mb(ok.free)} free` : "none yet"}</div>
      ${err ? `<div class="sub bad">Last try ${when(u.try)}: ${esc(u.error)}</div>` : ""}
      <div class="btns"><button id="buUsb"${u.present ? "" : " disabled"}>Back up to the stick now</button></div>`;
  }

  function restoreHtml() {
    const r = S.restore;
    let st = "";
    if (S.pending) st = `<p class="warnc">A restore waits for the next start of the dashboard${S.managed ? "" : ": restart it now"}.
      <button id="buCancel">Cancel the restore</button></p>`;
    else if (r && r.ok) st = `<p class="hint">Restored ${when(r.ts)}: backup of ${r.created ? when(r.created) : "–"}
      (${r.files.map(esc).join(", ")}). The data before is in <code>data/${esc(r.safety)}</code>.</p>`;
    else if (r && r.ok === false) st = `<p class="bad">Restore ${when(r.ts)} failed: ${esc(r.error)}. The data was left as it was.</p>`;
    return `${st}<div class="btns"><input type="file" id="buFile" accept=".zip,application/zip">
      <button id="buRestore" class="stop" disabled>Restore …</button></div>`;
  }

  function render() {
    const s = S.settings, box = el("backupCard");
    const dl = S.download;
    box.innerHTML = `<section class="card">
      <div class="card-head"><div class="htitle"><h2>Backup</h2><span class="help" data-tip="${esc(HELP)}">?</span></div></div>
      <div class="mgroups">
        <div class="mgroup"><h3>Download</h3>
          <div class="sub">Last download: ${dl ? `${when(dl.ts)} (${ago(dl.ts)})` : "none yet"}</div>
          <div class="btns"><a class="btnlink" id="buDl" href="/api/backup/download">⬇ Download backup</a></div>
          <div class="sub">${S.files.map(esc).join(" · ")}</div>
        </div>
        <div class="mgroup"><h3>USB stick</h3>${usbHtml()}</div>
        <div class="mgroup"><h3>Settings</h3>
          <label class="chk"><input type="checkbox" id="buRemind"${s.remind ? " checked" : ""}> Remind me when the last backup is older than</label>
          <label>Hours<input type="number" min="1" step="1" id="buHours" value="${s.remind_hours}"></label>
          <div class="sub">Off where the whole server is backed up elsewhere (e.g. Proxmox).</div>
          ${S.usb.configured ? `<label>USB copy daily from [hour]<input type="number" min="0" max="23" id="buHour" value="${s.usb_hour}"></label>
          <label>Backups kept on the stick<input type="number" min="1" max="365" id="buKeep" value="${s.usb_keep}"></label>` : ""}
          <div class="btns"><button id="buSave">Save</button></div>
        </div>
      </div>
      <h3 class="subhead">Restore</h3>
      ${restoreHtml()}</section>`;
    el("buDl").onclick = afterDownload;
    el("buSave").onclick = async () => {
      const body = { remind: el("buRemind").checked, remind_hours: el("buHours").value };
      if (el("buHour")) Object.assign(body, { usb_hour: el("buHour").value, usb_keep: el("buKeep").value });
      const r = await fetch("/api/backup/settings", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      if (!r.ok) { alert("Saving failed"); return; }
      await load(); render(); flash(el("buSave"));
    };
    if (el("buUsb")) el("buUsb").onclick = async () => {
      const bt = el("buUsb"); bt.disabled = true; bt.textContent = "Backing up …";
      const d = await fetch("/api/backup/usb", { method: "POST" }).then(r => r.json()).catch(e => ({ error: e.message }));
      if (!d.ok) alert("USB backup failed: " + (d.error || "unknown error"));
      await load(); render();
    };
    if (el("buCancel")) el("buCancel").onclick = async () => {
      await fetch("/api/backup/restore", { method: "DELETE" }); await load(); render();
    };
    el("buFile").onchange = () => { el("buRestore").disabled = !el("buFile").files.length; };
    el("buRestore").onclick = restore;
  }

  async function restore() {
    const f = el("buFile").files[0];
    if (!f) return;
    if (!confirm(`Restore "${f.name}"?\n\nThe current data is saved to data/backups/ first, then replaced by the backup. `
      + "The dashboard restarts for this; unsaved entries in other open pages are lost.")) return;
    const fd = new FormData(); fd.append("file", f);
    el("buRestore").disabled = true; el("buRestore").textContent = "Checking …";
    const r = await fetch("/api/backup/restore", { method: "POST", body: fd });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) { alert("Not restored: " + (d.error || "HTTP " + r.status)); await load(); render(); return; }
    if (!d.restarting) { await load(); render(); return; }   // run by hand: restart shown in the card
    powerScreen("⟲ Restoring the backup …", "The dashboard restarts with the restored data; this page reloads by itself.");
    let down = false;
    const t = setInterval(async () => {
      const up = await fetch("/api/backup", { cache: "no-store" }).then(x => x.ok, () => false);
      if (!up) down = true;
      else if (down) { clearInterval(t); location.hash = "system"; location.reload(); }
    }, 2000);
  }

  document.addEventListener("viewshown", e => { if (e.detail.view === "system") load().then(render).catch(() => {}); });
  load().catch(() => {});
  setInterval(() => load().catch(() => {}), 30 * 60 * 1000);   // the reminder also on a page left open
})();
