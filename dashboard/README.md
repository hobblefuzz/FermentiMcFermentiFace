# Fermenter — Raspberry Pi Server

Web/control server for the ESP32 fermenter. Receives telemetry, logs it, and
serves the current setpoints (manual or from a running profile).

See [`../PROTOCOL.md`](../PROTOCOL.md) for the ESP32 ↔ Pi wire format.

## Setup

```bash
cd dashboard
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python3 server.py            # listens on 0.0.0.0:8080
```

Then open `http://<pi-ip>:8080/` for the live status page.

## Setup on a server (Debian / Proxmox LXC)

[`deploy/install.sh`](deploy/install.sh) sets everything up on a fresh Debian
host: a `fermenter` system user, the code in `/opt/FermentiMcFermentiFace`, a
venv and a `fermenter` systemd service. Run as root:

```bash
apt-get update && apt-get install -y curl
curl -fsSL https://raw.githubusercontent.com/hobblefuzz/FermentiMcFermentiFace/main/dashboard/deploy/install.sh | sh
```

**Updating** = running the same command again (pull, refresh venv, restart).

The service user has no sudo rights, so the dashboard's power buttons do nothing
there — on a shared server you power the container from Proxmox instead.

### Moving from a Pi to the server

Everything stateful is in `data/` (log DB, profiles, running-profile state,
settings, tracker config). The ESP32 keeps running its profile on its own
meanwhile; only the readings during the switch are missing from the log.

1. Set the container up with a **temporary IP** and run the installer; check the
   (empty) dashboard opens. The Pi keeps running untouched.
2. Stop the Pi's service (`sudo systemctl stop fermenter`) so the database is
   closed, and copy `data/` over (e.g. `scp -r` or `tar` via your Mac).
3. Shut the Pi down, give the container the **Pi's old IP** (the ESP32 and the
   tracker have it in their `secrets.py` — this way nothing needs reflashing),
   `chown -R fermenter: data/`, start the service.
4. Rollback = stop the container, power the Pi back on. Its data is untouched.

## ESP32 side

Copy `../firmware/secrets_example.py` to `../firmware/secrets.py`, set `WIFI_SSID`, `WIFI_PASS`,
`PI_HOST` (this Pi's IP) and `PI_PORT` (8080). Flash the firmware, then in the
1602 menu: **Global → WiFi = ON**, and **Ext ctrl = ON** to let the Pi drive
the setpoints.

## Data

- `data/telemetry.db` — SQLite log of every poll (ts, core, chamber, rh, heater, fan1/2)
- `data/profile.json` — the saved profile points
- `data/backup.json` — backup settings and state; `data/backups/` — the state before a restore
- `data/auth.json` — access: protection on/off, password hash, API tokens (hashes only);
  `data/session.key` — browser session key. Both stay on the device: not part of backups
- `data/integrations.json` — MQTT and InfluxDB settings with their passwords / tokens;
  not part of backups
- `data/brewing.db` — recipe templates, sake batches, their rice lots, additions,
  measurements and notes, reference courses, instrument settings, the inventory
  (items, lots, movements, partners) and water target profiles
  - every record has a UUID, `created_by` / `updated_by` (empty until there are user profiles)
    and a deletion mark: deleting hides a record, it stays stored
  - `audit` table: append-only log of every insert, change and deletion with the old and new row
  - schema updates run as numbered steps at start-up, after a backup copy
    `brewing.db.schema<N>-<time>.bak`; a database from a newer version is opened read-only
  - rice, koji, water, rice weights and kasu are stored in g and ml (also in exchange files,
    CSV and the API); System → Settings → Amounts sets how they are entered and shown:
    g/ml, kg/L, or by the batch (kg/L from 10 kg of rice)

## Backup

System → Backup (`backup.py`). A backup is one ZIP file: all databases of `data/`
(copied consistently while the server runs) and all settings files except access
(`auth.json`) and the integrations (`integrations.json`), plus `manifest.json` with checksums.

- **Download** — `⬇ Download backup`; save it on a PC, phone or cloud drive
- **USB stick** (Raspberry Pi) — once a day from a set hour: mount the stick, write the
  backup to `fermenter-backups/`, keep the newest *n* (default 30), unmount; no stick or
  an error: retried every hour, shown on the card
- **Reminder** — a note above every page when the last backup (download or USB) is older
  than 24 h; can be switched off where the server is backed up as a whole (e.g. Proxmox)
- **Restore** — upload a backup: it is checked (manifest, checksums, SQLite integrity, not
  from a newer version) and applied at the next start of the server, before anything reads
  `data/`; the state before is saved to `data/backups/before-restore-<time>.zip`.
  As a systemd service the server restarts by itself; run by hand, restart it.
  Files the backup does not hold stay as they are

USB stick setup, once:

1. Format a stick as **FAT32 or exFAT** and name it **`FERMBACKUP`**.
2. On the Pi, as root (`SVC_USER` = the user the dashboard runs as, default `fermenter`):

```bash
sudo SVC_USER=fermenter sh dashboard/deploy/usb-backup.sh
```

This adds an `/etc/fstab` entry (`noauto,user`) so the service user may mount the stick
at `/mnt/fermbackup`, and tests it if the stick is plugged in.

## Brewing water

Page 💧 Water (`sake/water.py`, solver `sake/lp.py`):

- waters: inventory items of the category Water: analysis in mg/L (Ca, Mg, Na, K, Cl, SO4,
  HCO3, NO3, Fe, Mn, Si, pH), tap or bottled (bottle size), price per L from the item;
  an empty value means unknown, not 0
- target profiles: per value a lower and an upper side, each *must*, *should* (with an
  optional tolerance in %) or *ignore*; built-in profile Okuda 2022
  (read-only, can be duplicated); total hardness from Ca and Mg
- salts: Epsom salt, gypsum, potassium sulfate, calcium chloride, magnesium chloride,
  table salt, potassium chloride, baking soda; selected at the top; price and stock from the
  chemicals item linked to the salt (*+ to the inventory* creates one)
- calculator: shares of the selected waters and salt doses for a volume, as two suggestions
  - *Best values*: all must limits, then as little water with unknown limited values as
    possible, then the smallest should misses (% of the limit) ranked by the priority order
    (↑ ↓ in the result; balanced 1.5×, strong 3× per rank, or strict), then the lowest price;
    shares below 2 % left out where the result allows
  - *Cheapest*: all must limits and the known values, then the lowest price
  - rounded to 10 ml and 0.01 g, evaluated after rounding: ✓ / ~ (tolerance) / ✕ / ? (unknown)
  - per value a note when it cannot be reached with the selected waters and salts
  - *Adjust by hand*: own amounts, evaluated live
- *Apply* writes the blend into a template or planned batch: `plan.water` (sources, shares,
  price per L, profile) and the salts as additions per L of total water, a new salt with a
  task in the schedule at the first stage;
  the costs estimate the brewing water at the blend's price until water lots are booked

## Costs

- from the inventory only: what a batch booked from lots (rice, koji-kin, additions, water,
  packaging, consumables) at the lot prices; an amount can come from several lots (lot rows,
  the first-expired lot first, the next one for what a lot does not hold; the amounts follow
  the entry's total until set by hand); water by the plan's blend, each water its share, tap
  water as itself (kept for the trace, books nothing)
- not booked yet (a planned batch, the rest without a lot): ≈ estimated at the price of the
  inventory item the plan links, else of the item the batch booked lots of, else of the item
  of the same name (its last lot received up to the start, else its default price); water at
  the price of the planned blend; without either: no price
- consumables (category Consumables: disinfectant, filter paper …) booked in the Costs tab
- one currency for all prices (📦 Inventory → Prices & currency: convert, clear or keep)

## Water additions in the moromi

Water added between two measurements (an addition without rice, `sake/analysis.py`):

- dilution model: SG − 1 scales with the total water before / after (brewing water + water
  bound in the rice, 35 %); Baumé moves towards 0, ABV falls by the same factor
- ΔBé per day = fermentation only; measured value and the dilution part kept apart
  (`delta_be_measured`, `dilution_be`); stall / fast warnings use the fermentation part
- table 💧 tooltip and chart: grey bar = fermentation, light blue on top = dilution
- forecast (target date, final Baumé, ABV at the target) on the measurements converted to
  the water now (`baume_now`, `abv_now`; light dots in the course chart)
- addition form: Baumé and ABV right after mixing, from the last measurement
- additions with rice are only marked (💧, ΔBé as measured); reference comparison and BMD
  use the measured values

## API & access

System → API & access (`auth.py`).

| | |
|---|---|
| **Protect the dashboard** | off (default): open to everyone in the network. On: every request needs a token or, in the browser, the dashboard password (login lasts 30 days) |
| **Password** | at least 8 characters; changing it ends all other browser sessions |
| **API tokens** | name + scope `read` or `read + write`; shown once at creation, stored as a hash; delete = revoked at once |
| **Devices** | ESP32 (`POST /api/poll`) and tracker nodes (`POST /api/track`, `/api/track/ping`) need no token |

- Send a token as `Authorization: Bearer fmc_…`; GET requests also take `?token=fmc_…`
  (e.g. a calendar subscription)
- A token is checked whenever one is sent, also with protection off: unknown → 401,
  `read` token on a changing request → 403. Read tokens may also use the computing POSTs
  (`/api/sake/calc`, `/api/sake/rice`, `/api/batches/<id>/preview`, `/api/water/calc`)
- Tokens cannot manage access (`/api/auth/…`, except `whoami` and `status`)
- Changes made with a token are logged as `token:<name>` (`created_by` / `updated_by`, audit log)
- All endpoints: `/api/docs` (page), `/api/openapi.json` (OpenAPI 3.1)
- Password forgotten — on the server, in `dashboard/`:

```bash
sudo -u fermenter venv/bin/python auth.py off
```

## Claude (MCP)

Claude reads the batches, fermenter and trackers; with a `read + write` token it can also
log measurements, notes, additions and finished tasks. The tools run in the dashboard
(`mcp_server.py`, endpoint `/mcp`). Set-up: System → API & access → *Connect Claude*.

| Client | Set-up |
|---|---|
| **Claude Desktop** (Mac, Windows) | create a token → *⬇ Claude Desktop extension* → open the file → paste the token in the install dialog |
| **Claude Code** | `claude mcp add --scope user --transport http fermenter http://<host>:8080/mcp --header "Authorization: Bearer fmc_…"` |
| other MCP clients | `http://<host>:8080/mcp`, Streamable HTTP, header `Authorization: Bearer fmc_…` |

- The extension (`.mcpb`) is built by the dashboard with its own address filled in; it holds
  a small Node program (`mcpb/index.js`, no packages, Node ships with Claude Desktop) that
  passes the messages to `/mcp`. The token is kept by Claude Desktop
- Claude.ai in the browser, the mobile apps and custom connectors by URL connect from
  Anthropic's servers: they need the dashboard on a public HTTPS address

| Tool | |
|---|---|
| `list_batches` | all batches: status, start, day |
| `batch_status` | moromi day, last measurement (Baumé, SMV, ABV), forecast, reference course, logged / open stages, warnings, next tasks |
| `batch_measurements` | measurements with computed values, notes |
| `batch_schedule` | tasks with dates |
| `batch_plan` | stages with kakemai / koji / water, the additions (acid, salts, yeast) the schedule adds at each, targets, brewing water; logged vs. plan |
| `batch_costs` | cost lines, total, price per litre |
| `fermenter_status` | koji fermenter: temperatures, humidity, heater, fans, profile, setpoints |
| `tracker_status` | moromi trackers: latest reading, min / max / mean and course over the last hours |
| `water_blend` | water calculator: best and cheapest blend with the salts on hand |
| `add_measurement` ✎ | Brix, SG (or pycnometer weights), temperature, acidity, amino acidity → Baumé, SMV, ABV, warnings |
| `add_note` ✎ | a note in the batch log |
| `complete_task` ✎ | mark a schedule task done |
| `log_addition` ✎ | what went in at a stage: water, kakemai, koji, rice lots, extras |

✎ = only with a `read + write` token. Batch: name, part of it or id; none = the only running
batch. Changes appear in the change log as `token:<name>`.

## Integrations (untested)

System → Integrations (`integrations.py`). **Not tested against real Home Assistant, InfluxDB,
Grafana or Prometheus installations yet** — only against stand-ins in
`tests/test_integrations.py`. Problems and suggestions: please open a GitHub issue.

| Target | Direction | Set-up |
|---|---|---|
| **MQTT / Home Assistant** | dashboard sends | switch on, broker address, port, user, password, TLS, topic prefix; optional Home Assistant discovery |
| **InfluxDB** | dashboard sends | switch on, URL; 2.x / 3.x: organization, bucket, token; 1.x: database, user, password |
| **Grafana** | Grafana fetches | plugin *Infinity*, import *⬇ Grafana dashboard* |
| **Prometheus** | Prometheus fetches | scrape `http://<host>:8080/metrics` (config shown on the card) |
| **Calendar** | calendar fetches | `http://<host>:8080/api/schedule.ics` (Home Assistant *Remote calendar*, Apple Calendar) |

- Sending: every 30 s; batch values every 5 min; *Send now* at once. State line per target
  (last send, error). When the dashboard is protected, Grafana, Prometheus and the calendar
  need a read token (`Bearer` header or `?token=`)
- **MQTT** (3.1.1, QoS 0, all retained): `<prefix>/status` (`online`, last will `offline`),
  `<prefix>/fermenter/state`, `<prefix>/tracker/<id>/state`, `<prefix>/batch/<id>/state` (JSON)
  - Home Assistant discovery (`homeassistant/…/config`): devices *Fermenter* (temperatures,
    humidity, heater, fans, status, target, profile step, sensor fault, chamber alarm, last
    contact), *Tracker <id>* (temperature, battery, last contact), *Sake <batch>* (Baumé, ABV,
    SMV, ΔBé, day, moromi day, last measurement, target reached, final Baumé, next task and
    its time, overdue tasks, warning with the texts as attributes)
  - fermenter and trackers unavailable when they stop reporting; a finished batch is removed
  - also usable without Home Assistant (Node-RED, ioBroker, openHAB)
- **InfluxDB** (line protocol, time in ms): `fermenter` and `tracker,device=<id>` (every
  logged row), `moromi,batch=…,batch_id=…` (evaluated measurements), `batch,…` (day, moromi
  day, target time, final Baumé, overdue tasks, warnings). After a start the last 6 h are sent
  again (equal points are overwritten); *Send history …* sends everything stored once
- **Grafana dashboard**: fermenter temperatures, humidity and heater, tracker, Baumé / ABV,
  ΔBé; variables for the dashboard address, the batch and the tracker
- **Prometheus** metrics `fermenti_…`: fermenter, trackers, running batches (gauges)
- Settings in `data/integrations.json` (passwords / tokens not sent back to the browser,
  not part of backups)

## API quick reference

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/poll` | ESP32 telemetry → setpoints + time |
| GET | `/api/status` | latest telemetry + profile + setpoints |
| GET | `/api/log?since=<ts>` | telemetry rows for charting; `&until=`, `&limit=`, `&points=` (averaged) |
| GET/POST | `/api/manual` | manual setpoints (used when no profile runs) |
| GET/POST | `/api/profile` | profile points `{"points":[{"t":sec,"setpoints":{...}}]}` |
| POST | `/api/profile/start` · `/stop` | run control |
| GET | `/api/power` | `{"available": …}` — power buttons usable on this host |
| POST | `/api/power/shutdown` · `/reboot` | clean power off / restart (501 if not set up) |
| GET/POST | `/api/templates` · `/api/templates/<id>` | recipe templates |
| GET/POST | `/api/references` · `/api/references/<id>` | reference courses: Baumé and ABV per moromi day ± SD; `{name, batch_id}` takes a batch's measurements |
| GET/POST | `/api/batches` · `/api/batches/<id>` | batches; `…/start`, `…/finish`, `…/template` |
| POST | `/api/sake/calc` | plan → amounts in g / ml |
| GET/POST | `/api/batches/<id>/events` · `…/events/<eid>` | rice lots (any time), additions, measurements, notes (started batch) |
| GET | `/api/batches/<id>/analysis` | evaluated measurements, forecast, reference comparison, temperatures, plan vs. actual additions, yield, costs |
| POST | `/api/batches/<id>/preview` | draft measurement → computed values |
| GET | `/api/batches/<id>/lots` | rice lots with net weights and gains |
| PUT | `/api/batches/<id>/rice` | rice guide values and gain targets (also after the start) |
| PUT | `/api/batches/<id>/reference` | the reference course the batch is compared with (also after the start) |
| GET | `/api/batches/<id>/koji` | koji lots with their fermenter run (chart data, key figures) and the detected runs |
| GET | `/api/brewing/links` | which batch a tracker or a fermenter run belongs to |
| GET | `/api/batches/<id>/schedule` | tasks with dates on the stages (additions and steps such as pressing); stages logged or moved shift what follows; a task with an action (addition, pressing, dilution, step) is done by its entry; a task adding one addition (amounts `add:<id>`) may sit days after its stage |
| PUT | `/api/batches/<id>/tasks` | the batch's tasks (any status) |
| GET | `/api/batches/<id>/yield` | expected / pressed yield, dilution to the bottling ABV, costs |
| GET | `/api/batches/<id>/export.xlsx` · `export.csv` · `schedule.ics` | workbook · measurements · open tasks as calendar |
| GET | `/api/schedule.ics` | open tasks of all running batches as one calendar |
| POST | `/api/sake/rice` | draft rice lot → net weights and gains |
| GET/PUT | `/api/brewing/instruments` | calibration defaults, pycnometer flasks, tares for weighing rice |
| GET | `/api/brewing/status` | schema version of `brewing.db`, read-only state |
| GET | `/api/brewing/audit` | change log, newest first: `?table=&id=` one record, `?batch=` a batch with its events, `?limit=` |
| GET | `/api/backup` | backup state: last download / USB copy, USB stick status, reminder due, restore result |
| GET | `/api/backup/download` | the backup as a ZIP |
| POST | `/api/backup/usb` | back up to the USB stick now |
| PUT | `/api/backup/settings` | `{remind, remind_hours, usb_hour, usb_keep}` |
| POST/DELETE | `/api/backup/restore` | upload a backup (multipart `file`), applied at the next start · drop a waiting restore |
| GET | `/api/auth/status` · `/api/auth/whoami` | protection, password set, logged in · how this request is authorised (token name, scope) |
| POST | `/api/auth/login` · `/api/auth/logout` | browser session `{password}` |
| PUT | `/api/auth/password` · `/api/auth/settings` | `{current, new}` · `{protect}` (browser only) |
| GET/POST/DELETE | `/api/auth/tokens` · `/api/auth/tokens/<id>` | list · create `{name, scope}` (the token is in the reply only) · revoke (browser only) |
| GET | `/api/openapi.json` · `/api/docs` | API description (OpenAPI 3.1) · as a page |
| POST | `/mcp` | MCP for Claude (Streamable HTTP, JSON replies); read tokens get the reading tools |
| GET | `/api/mcp/fermentimcfermentiface.mcpb` | Claude Desktop extension with this dashboard's address |
| GET/PUT | `/api/integrations` | MQTT / InfluxDB settings (secrets masked) and send state |
| POST | `/api/integrations/mqtt/send` · `/influx/send` · `/influx/history` | send now · InfluxDB history once |
| GET | `/api/integrations/grafana.json` | Grafana dashboard (Infinity plugin) |
| GET | `/metrics` | Prometheus text format |
| GET | `/api/water` | value list, waters (inventory items of category water), profiles (built-in + own), salts with their inventory item, price and stock, settings |
| POST | `/api/water/profiles` | create; `{name, from: key \| id}` copies one |
| GET/PUT/DELETE | `/api/water/profiles/<id>` | edit, delete |
| PUT | `/api/water/settings` | salts selected, last used profile, priority `order` (value keys, top first), `strength` (balanced, strong, strict) |
| POST | `/api/water/calc` | `{sources (item ids), salts, profile, volume_l, order?, strength?}` → best and cheapest blend; `{…, manual: {litres, grams}}` → that blend evaluated |
| POST | `/api/inventory/currency` | `{currency, mode: convert \| clear \| keep, factor}`: all prices in another currency |
| POST | `/api/water/apply` | blend → `plan.water` and salt additions of a template or planned batch |

## Tests

```bash
cd dashboard && python3 -m unittest discover -s tests -v
```

`sake/` holds the brewing calculations; the tests check them against the
results of the brewing spreadsheet. The API tests need Flask.

## Safe shutdown (dashboard button)

The **System** card in the dashboard has *Herunterfahren* / *Neustart* buttons so
you never need SSH to power the Pi down safely. The server runs `sudo poweroff`
/ `sudo reboot`, so the service user needs a password-less sudo rule for exactly
those two commands.

Check the paths first, then add the rule:

```bash
which poweroff reboot          # usually /usr/sbin/poweroff, /usr/sbin/reboot
echo "pi ALL=(ALL) NOPASSWD: /usr/sbin/poweroff, /usr/sbin/reboot" \
  | sudo tee /etc/sudoers.d/fermenter
sudo chmod 440 /etc/sudoers.d/fermenter
sudo visudo -c                 # syntax check ("... parsed OK")
```

Replace `pi` with your username if different, and adjust the paths if `which`
shows something else. After that, restart the service and the buttons work.

Without that rule (e.g. on the server container, where the service runs without
sudo) the buttons are disabled with a note; restart the host directly there.
After a reboot the page reloads by itself once the server answers again.

## Autonomy

The Pi is **not** a dependency. When a profile starts, the server pushes the curve
and its absolute start time into the ESP32's flash; the ESP32 keeps running the
schedule on its own if the Pi becomes unreachable, and resumes at the correct step
after a reboot or power cut. While the Pi is reachable it is authoritative — a
`prof_ver` handshake re-sends the curve after edits. Both sides persist their run
state, so a server restart picks the profile back up instead of losing it.

See [`../PROTOCOL.md`](../PROTOCOL.md) and the root [`README.md`](../README.md).
