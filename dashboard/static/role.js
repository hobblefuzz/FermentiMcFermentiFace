"use strict";
// What the account of this page may do (auth.py; window.ME from index.html). The server checks every
// request; the page only hides what would be refused:
//   class need-doc     hidden for read only (adding entries, tastings, lab records, timers)
//   class need-write   hidden for read only and read & document (batches, plans, templates, inventory, devices)
//   class need-admin   hidden for all but admin
//   CAN(role)          the account has at least this role
//   MINE(created_by)   it may change this record (read & document: only its own entries)
//   lockForm(box, by)  a form of a record it may not change: fields read only, only Cancel (→ Close) stays
//   lockWrite(box)     the same for a record only read & write may change
//   lockView(root)     below read & write: every field of root read only, its buttons hidden
(() => {
  const RANK = { read: 0, document: 1, write: 2, admin: 3 };
  const me = window.ME || {};
  const rank = () => RANK[me.role] ?? 3;
  window.CAN = role => rank() >= RANK[role];
  window.MINE = by => {
    if (CAN("write")) return true;
    if (!CAN("document") || !me.login) return false;
    const b = String(by ?? "");
    return b === me.login || b.startsWith(me.login + " (token ");
  };
  // fields read only, buttons hidden but Cancel (→ Close) and links to other pages (data-go)
  const lock = (box, close, msg) => {
    box.querySelectorAll("input, select, textarea").forEach(el => { el.disabled = true; });
    box.querySelectorAll("button").forEach(b => {
      if (close && /(Cancel|Close)$/.test(b.id)) b.textContent = "Close";
      else if (!b.dataset.go && !("close" in b.dataset)) b.style.display = "none";
    });
    if (!msg) return;
    const p = document.createElement("p");
    p.className = "hint lockhint";
    p.textContent = msg;
    const btns = box.querySelector(".btns");
    if (btns) btns.before(p); else box.append(p);
  };
  const READ_ONLY = "Read only: your account can view, not change.";
  // a view only read & write may change (instruments, inventory settings …)
  window.lockView = root => {
    if (!root || CAN("write")) return false;
    lock(root, false, "");
    return true;
  };
  // a form of a record only read & write may change (an inventory lot, a partner …)
  window.lockWrite = box => {
    if (!box || CAN("write")) return false;
    lock(box, true, CAN("document") ? "Changing this needs a read & write account." : READ_ONLY);
    return true;
  };
  // a form of an entry: read & document changes only its own
  window.lockForm = (box, by, what = "entry") => {
    if (!box || MINE(by)) return false;
    lock(box, true, !CAN("document") ? READ_ONLY
      : `This ${what} is ${by ? "by " + by : "from before the accounts"}: you can change only your own.`);
    return true;
  };
})();
