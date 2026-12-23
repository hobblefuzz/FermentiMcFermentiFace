# 14 · People and backup

[Manual](README.md) · [Yeast](13-yeast.md) · next: [Connections](15-connections.md)

[Accounts](#accounts) · [Roles](#roles) · [Working together](#working-together) · [Who changed what](#who-changed-what) · [Backup](#backup) ·
[Restore](#restore) · [Moving](#moving-to-another-computer)

Everything here is on the page *System*.

## Accounts

**Without accounts** everyone in the network can see and change everything. That is fine for trying it out. The
[desktop app](../../README.md#installation) can only be reached from its own computer and needs no accounts.

![Setting up the first account](img/people_setup.png)

1. *Accounts & access*: enter login, name and password, then **Set up accounts**. This first account is the *admin*.
2. From now on everyone has to log in. Fermenter and trackers go on without a login.
3. *Users → New account*: one for each person, with a role. Tell the password in person.

![Users with their rights](img/people_users.png)

| Task | How |
|---|---|
| **Change your own password** | *Account & access → Change your password*. Your other browsers are logged out. |
| **Somebody forgot the password** | *Users → New password* |
| **Somebody leaves** | *Users → Deactivate*. The name stays in the log, the tokens stop working. |
| **The only admin forgot the password** | [on the server](../../dashboard/README.md#api--access) |

- A login lasts 30 days on each device.
- Only one admin is a risk: if the password is lost, it takes access to the server.
- **No encryption:** the address starts with `http`. Use it in your own network, from outside only over a VPN. Do not open the port in the router.

## Roles

| May | read only | read & document | read & write | admin |
|---|:---:|:---:|:---:|:---:|
| see everything in brewing, inventory and sensory | ✓ | ✓ | ✓ | ✓ |
| log measurements, additions, notes, steps, rice, tastings; finish tasks; timers | | ✓ | ✓ | ✓ |
| change and delete entries | | own | ✓ | ✓ |
| start, plan and finish batches; recipes; inventory; devices | | | ✓ | ✓ |
| accounts, settings, backup, connections, change log | | | | ✓ |

- **read & document** fits helpers: they can log everything of a brewing day and cannot break the plan.
- What a role may not do is not offered.

## Working together

- Everyone can work at the same time. *Home*, fermenter, trackers and timers refresh themselves; other pages show what was there when they were
  opened.
- **Two change the same entry:** the second one gets a message when saving and decides which version counts.
- [Timers](05-rice-and-koji.md) run on the server. Everyone sees them, also when the browser that started them is closed.

## Who changed what

![Change log with filters](img/people_changes.png)

| Where | What |
|---|---|
| **Batch → ⋯ → History** | all changes of this batch; everyone can see it |
| **System → Change log → Data changes** | everything that was added, changed or deleted, with the old and the new value |
| **System → Change log → All actions** | also logins, downloads and what was refused |

The log cannot be changed. **Export** makes an Excel or CSV file of what the filters show.

## Backup

![Backup: download, USB stick, reminder and restore](img/people_backup.png)

**Download backup** makes one ZIP file with everything: batches, recipes, inventory, tastings, temperatures, settings and accounts.

| Way | For |
|---|---|
| **Download** | everyone. Put the file on another device or into a cloud. |
| **USB stick** | Raspberry Pi: a copy every day. [Setting it up](../../dashboard/README.md#backup) once. |
| **The whole server** | container or virtual machine: the backup of the host, e.g. Proxmox. Then switch the reminder off. |

- **Reminder:** a line above the pages when the last backup is older than 24 hours. The time can be changed.
- **Not in the backup:** API tokens and the passwords for other systems (MQTT, InfluxDB, ntfy, Home Assistant). Write them down elsewhere.
- **The file is not encrypted.** It holds names of customers and suppliers and the hashed passwords of the accounts.
- **How often?** After every brewing day. **Is it any good?** Restore it once into a second, empty installation, e.g. the desktop app.

## Restore

1. *Backup → Restore*: choose the file, **Restore …**.
2. The dashboard checks it. A damaged file or one from a newer version is refused, and nothing changes.
3. It starts again with the data of the backup. A local web server has to be started again by hand.

- **The present data is not lost:** it is kept in `data/backups/`.
- **Accounts stay as they are now;** those that exist only in the backup are added. An old backup does not bring back an old password.
- **Everything since the backup is gone** from the pages, also what others have entered.

## Moving to another computer

Also from the desktop app to a server, or back:

1. Old computer: **Download backup**.
2. New computer: install the same or a newer version, then **Restore …**.
3. Log in with the accounts of the old one, if there were any. Enter tokens and passwords for other systems again.

With fermenter or tracker: [moving the server](../../dashboard/README.md#moving-to-another-server).

**Only one batch or recipe:** *Batch → ⋯ → Export: JSON* and on the other dashboard *Batches → Import …*; the same under *Templates*.
