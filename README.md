# FermentiMcFermentiFace

**Sake brewing in one system: plan it, make the koji, follow the moromi, press, taste, and know why it turned out that way.**

A *toji* (杜氏) is the master brewer of a sake brewery and answers for all of it: rice, koji, mash, water, stock, people and
the result. FermentiMcFermentiFace is a tool for that job, for home brewers and small breweries: a dashboard that keeps the
whole batch in one record, and devices that hold the koji's temperature and watch the tank.

<picture>
  <source media="(prefers-color-scheme: light)" srcset="docs/img/home_light.png">
  <img alt="Home page: two running batches with Baumé, ABV and forecast, the next tasks and the devices" src="docs/img/home_dark.png">
</picture>

*Pictures of the dashboard: example data.*

| | |
|---|---|
| **State** | 0.9 beta: in use, open for testers. Changes: [`CHANGELOG.md`](CHANGELOG.md) |
| **Runs on** | Windows, macOS, Linux as an app; a server or any computer with Python as a web page for all devices |
| **Language** | English |
| **Data** | on your own computer; no cloud, no registration |
| **License** | [MIT](LICENSE) |

**Contents:** [Concept](#concept) · [Parts](#parts) · [Functions](#functions) · [Installation](#installation) ·
[First steps](#first-steps) · [Moving in from spreadsheets](#moving-in-from-spreadsheets) ·
[Koji fermenter and tracker](#koji-fermenter-and-tracker) · [Safety](#safety) · [Status](#status) ·
[Documentation](#documentation) · [Help and feedback](#help-and-feedback)

## Concept

### One batch, one record

```mermaid
flowchart LR
    P[Plan] --> K[Rice and koji] --> S[Moto and<br/>additions] --> M[Moromi] --> A[Pressing<br/>and after] --> T[Tasting and<br/>analysis]
    T -->|reference course,<br/>better template| P
    I[(Inventory · water · instruments · people)] --- S
```

| Step | What the toji decides | What the system does |
|---|---|---|
| **Plan** | size, ratios, stages, water, yeast, dates | scales a template to the vessel or the rice; blends the brewing water; schedule with amounts and dates, also as a calendar |
| **Rice and koji** | soaking, steaming, the koji's temperature curve | timers; weight gain of every lot; the fermenter holds the curve, its run belongs to the batch |
| **Moto and additions** | when, how much, how warm | planned and logged amounts side by side; books what was used from the inventory; later dates move along |
| **Moromi** | on course? cooler, warmer, water, press? | Baumé, SMV (*nihonshu-do*), ABV and dissolution from Brix and density; forecast of the day the target is reached; comparison with a reference course; warnings |
| **Pressing and after** | when to press, dilution, pasteurisation, bottling | yield and kasu, water for the bottling ABV, pasteurisation units, bottles with their lot |
| **Tasting and analysis** | what came out, what to change | analyses, tastings with aroma and taste profile, comparison and correlation over all batches |
| **Always** | stock, costs, who did what | lots with best-before dates, cost per litre, trace from the lot to the bottle, accounts, change log |

### Principles

- **Plan and reality side by side.** The plan is frozen when the batch starts; everything logged stands next to it.
- **The system computes and warns, the toji decides.** Only the koji fermenter controls anything by itself, within the limits
  set on it.
- **The process is free.** Stages, additions, tasks and targets are yours: the usual three additions, more or fewer stages,
  single-stage brews such as makgeolli.
- **Every measured value knows how it was measured.** Pycnometer, hydrometer, ebulliometer, lab: a change of method within a
  batch is pointed out.
- **Devices do not depend on the server.** The fermenter runs its whole profile alone, also through a power cut.
- **Every part works alone.** Only the dashboard, only the fermenter, or everything together.
- **Your data stays yours.** Export as Excel, CSV and JSON, backup as one file, open API.

## Parts

| Part | What it is |
|---|---|
| **Dashboard** ([`dashboard/`](dashboard/)) | The centre: batches, measurements, inventory, water, analysis, tastings, devices. A web page from a server, or an app. |
| **Desktop app** ([`dashboard/desktop/`](dashboard/desktop/)) | The dashboard as an app for Windows, macOS and Linux, without a server. |
| **Koji fermenter** ([`firmware/`](firmware/), [guide](docs/fermenter.md)) | ESP32 controller for a heated, ventilated box: holds temperature and humidity for days. To build yourself. |
| **Tracker** ([`tracker/`](tracker/), beta) | ESP32 temperature sensor for the moromi tank. To build yourself. |

| You want to … | You need |
|---|---|
| plan and record batches on one computer | the desktop app |
| use it on phone and computer, or with several people | the dashboard on a server |
| see the tank's temperature in the batch | dashboard on a server + tracker, or a sensor from Home Assistant |
| control the koji | koji fermenter; with the dashboard also charts, profiles and the run in the batch |

## Functions

<picture>
  <source media="(prefers-color-scheme: light)" srcset="docs/img/moromi_light.png">
  <img alt="Moromi page: measurements with computed values, course of Baumé and ABV with forecast and reference" src="docs/img/moromi_dark.png">
</picture>

| Area | Functions |
|---|---|
| **Batches** | Stages (Moto, Hatsuzoe, Nakazoe, Tomezoe, Odori, own ones), additions (yeast also by cell count), tasks, notes; schedule with calendar export (`.ics`); pressing, dilution, maturation, bottling; export as Excel, CSV, JSON |
| **Templates and references** | Recipe templates with two examples (sake, makgeolli); reference courses, also from own finished batches |
| **Measurements** | Brix, SG, Baumé, SMV, ABV, acidity, amino acidity, temperature; offsets, pycnometer flasks and tares; computed: extract, dissolution, molality, ΔBaumé per day |
| **Forecast** | Day and ABV at the target Baumé, warnings (stalled, too fast, osmotic limit) |
| **Analysis** | Courses of several batches in one chart, comparison, correlation, key figures |
| **Water** | Analyses of waters, target profiles, blend and salts for a profile with stock and prices |
| **Laboratory** | Titration of acidity and amino acidity, pasteurisation units, quick analysis, blending |
| **Inventory** | Items, lots, movements, shopping list, suppliers and buyers, costs per batch; pro mode: every input needs a lot, trace in both directions |
| **Sensory** | Own and bought sakes, tastings, aroma wheel, taste profile, comparison, cellar |
| **Fermenter** | Live charts, temperature profiles with several steps, library, koji runs, CSV export |
| **Timers and messages** | Timers for soaking and steaming; messages to the phone over ntfy or Home Assistant |
| **People** | Accounts with roles: read only, read & document, read & write, admin; every change logged with its name; two people editing the same thing are warned |
| **Backup** | One ZIP file, reminder, daily copy to a USB stick, restore |
| **Connections** | REST API with tokens, [Claude over MCP](dashboard/README.md#claude-mcp), Home Assistant as a source of sensors; MQTT, InfluxDB, Prometheus, Grafana (untested) |

Parts that are not needed (devices, brewing, sensory) can be switched off under *System → Settings*.

## Installation

| | [A · Desktop app](#a--desktop-app) | [B · Server](#b--server) | [C · Local web server](#c--local-web-server) |
|---|---|---|---|
| For | one person, one computer | phone, tablet, several people, devices; always on | trying it out, a computer without an app package, development |
| Needs | Windows 10/11, macOS or Linux | Debian (own small computer, virtual machine, Proxmox container) | Python 3.10 or newer |
| Used from | this computer | every device in the network | every device in the network, while the computer is on |
| Fermenter, tracker | no | yes | yes, while the computer is on |
| Difficulty | download, unpack, start | one command | a few commands |

Changing later is possible: *System → Backup*, download it in the old place, restore it in the new one.
Tokens and passwords for other systems are entered again.

### A · Desktop app

1. Download the package for your system from the [releases](https://github.com/hobblefuzz/FermentiMcFermentiFace/releases).
   Until the first release: [Actions → Desktop apps](https://github.com/hobblefuzz/FermentiMcFermentiFace/actions/workflows/desktop.yml)
   → latest run → *Artifacts* (GitHub login needed).

   | System | Package |
   |---|---|
   | Windows 10/11 | `…-windows-x64.zip` |
   | Mac with Apple chip (M1 and later) | `…-macos-arm64.zip` |
   | Mac with Intel processor | `…-macos-x64.zip` |
   | Linux (glibc 2.35 or newer, e.g. Ubuntu 22.04) | `…-linux-x64.tar.gz` |

2. Unpack it completely, then start the app from the unpacked folder.
3. Allow the first start, see below.

**The packages are not signed yet.** Windows and macOS therefore cannot tell who made them and stop the first start. Only
allow it for packages from this GitHub project. It is needed once per version.

| System | First start |
|---|---|
| **Windows** | *Windows protected your PC* → **More info** → **Run anyway**. |
| **Windows 11 with Smart App Control on** | blocks unsigned programs, [without exceptions for single apps](https://support.microsoft.com/windows/smart-app-control-faq-285ea03d-fa88-4d56-882e-6698afdb7003). Use B or C instead. |
| **macOS** | 1. Move the app to *Applications* and open it; close the warning with **Done** (not *Move to Trash*).<br>2. *System Settings → Privacy & Security*, scroll down to *Security*: **Open Anyway**. The button is there for [about an hour](https://support.apple.com/guide/mac-help/open-a-mac-app-from-an-unknown-developer-mh40616/mac) after the attempt.<br>3. Confirm with your password.<br>Right-click → *Open* no longer does this [since macOS 15](https://developer.apple.com/news/?id=saqachfa). |
| **Linux** | no question. Start `FermentiMcFermentiFace/FermentiMcFermentiFace`; the dashboard opens in the browser, a small window keeps it running. |

- **Update:** quit the app, replace it with the new package. The data is kept in the user folder, not in the app
  ([where](dashboard/desktop/README.md)).
- **Remove:** delete the app; the data folder stays until you delete it too.

### B · Server

For a computer that is always on: a small PC, a Raspberry Pi, a virtual machine or a container. In use on Debian 13 in a Proxmox
container.

1. Prepare Debian with a **fixed IP address** (in the router, or in the container's settings).
2. As root:

   ```bash
   apt-get update && apt-get install -y curl
   ```

   ```bash
   curl -fsSL https://raw.githubusercontent.com/hobblefuzz/FermentiMcFermentiFace/main/dashboard/deploy/install.sh | sh
   ```

3. Open the address shown at the end, `http://<server-ip>:8080`, on any device in the network.
4. Go on with the [first steps](#first-steps): set up accounts and a backup.

The [script](dashboard/deploy/install.sh) installs Git and Python, puts the program in `/opt/FermentiMcFermentiFace`, creates the
user `fermenter` without further rights and a service that starts with the system.

| | |
|---|---|
| **Update** | the same command again; the data stays |
| **Which version** | the latest release; others: `… \| sh -s -- --version v0.9.0-beta.1` or `… \| sh -s -- --main` (state of development) |
| **State, log** | `systemctl status fermenter` · `journalctl -u fermenter -n 50` |
| **Data** | `/opt/FermentiMcFermentiFace/dashboard/data` |

**Keep it in your own network.** The connection is not encrypted (HTTP): no port forwarding to the internet. From outside, use a
VPN into your network.

### C · Local web server

The same dashboard, started by hand. It runs as long as the terminal window is open and the computer is awake.

1. Install [Python](https://www.python.org/downloads/) 3.10 or newer; the one that comes with macOS can be too old
   (`python3 --version`).
2. Get the program: `git clone https://github.com/hobblefuzz/FermentiMcFermentiFace.git`, or on GitHub *Code → Download ZIP* and
   unpack it.
3. In a terminal, in the folder `dashboard`:

   macOS, Linux:

   ```bash
   python3 -m venv venv
   venv/bin/python -m pip install -r requirements.txt
   venv/bin/python server.py
   ```

   Windows:

   ```powershell
   py -m venv venv
   venv\Scripts\python -m pip install -r requirements.txt
   venv\Scripts\python server.py
   ```

4. Open <http://localhost:8080>, from other devices `http://<ip-of-this-computer>:8080`.

- **Next time** only the last line. **Stop:** Ctrl+C.
- The firewall may ask whether Python may accept connections: only needed for other devices.
- **Only for this computer:** `server.py --local`. Without it everyone in the network can open the dashboard until
  [accounts](#first-steps) are set up; do not do that in public networks.
- **Port 8080 in use:** another one with `server.py --port 8090`; then <http://localhost:8090>.
- **Data:** `dashboard/data`; another folder with the environment variable `FMCFF_DATA`.
- **Update:** `git pull` (or a new ZIP, with the folder `dashboard/data` copied over), then the `pip install` line again.

## First steps

1. **Accounts** (server): *System → Accounts & access*. The first one is the admin; it creates the others. Until then the
   dashboard is open to everyone in the network.
2. **Backup:** *System → Backup*. Download one regularly, or have the server saved as a whole.
3. **Units and parts:** *System → Settings*: g and ml or kg and L; switch off what you do not use.
4. **Instruments:** offsets of refractometer and hydrometers, weights of flasks and bowls.
5. **A template:** *Templates → Start from → Example: Sake – Sokujo*, adjust it, *New batch*.
6. **Start the batch** on the day of the Moto. From then on *Home* shows what is next.

## Moving in from spreadsheets

Claude can bring existing recipes, batches, stock and tasting notes into the dashboard. It gets the instructions for it from the
dashboard itself.

1. *System → Accounts & access*: new token with **read & write**, then *Claude Desktop extension* (or the line for Claude Code).
   The token goes into the extension's settings, never into the chat.
2. In a new chat, attach the file and ask: *Bring this into my dashboard.*
3. Claude asks what the table leaves open, checks everything without writing and shows what would be created.
4. After your yes it is written, all or nothing. Existing entries are not changed; an import can be taken back.

The content of the files is processed by Claude (Anthropic). Without Claude: the REST endpoint
`/api/import/sheet`, or JSON files between dashboards.

## Koji fermenter and tracker

<img alt="Inside the fermenter: styrofoam box with heating mat, intake and exhaust fans and sensors" src="docs/img/box_offen.jpg" width="420">

- Holds the temperature in the core of the koji with a brake against overshooting, humidity and fresh air with two fans.
- Temperature profiles over days are made in the dashboard and run on the device: also when the server is off, and on at the
  right step after a power cut.
- Can be used completely at its display with a rotary knob; the dashboard is optional.
- Built from an ESP32, two sensors, a relay socket, a heating mat and an insulated box.

Parts list, control, wiring notes, flashing: **[`docs/fermenter.md`](docs/fermenter.md)**.
The tracker for the tank: **[`tracker/README.md`](tracker/README.md)**.

<picture>
  <source media="(prefers-color-scheme: light)" srcset="docs/img/fermenter_light.png">
  <img alt="Fermenter page: core and chamber temperature, humidity and heater over 24 hours" src="docs/img/fermenter_dark.png">
</picture>

## Safety

- **Mains voltage:** the fermenter switches a heating mat. Use a ready-made, enclosed switchable socket; no improvised mains
  wiring. The fail-safes of the firmware do not replace a safe electrical build.
- **Values:** ABV, Baumé and pasteurisation units are computed from your measurements. They do not replace a laboratory where one
  is required (tax, labelling, food safety).
- **Law:** making alcohol at home is not allowed everywhere. Check the rules of your country.
- Use at your own risk.

## Status

| Part | State |
|---|---|
| Dashboard | In use. MQTT, InfluxDB, Prometheus, Grafana: not tested against real installations. |
| Desktop app | New. Every package is started and checked automatically when it is built; not signed. |
| Import with Claude | New. |
| Koji fermenter | In use on a real fermenter, including recovery from a power cut. |
| Tracker | Beta: reliable on USB power; battery operation is not solved. |

## Documentation

| Document | Content |
|---|---|
| [`dashboard/README.md`](dashboard/README.md) | Dashboard in detail: data, backup, access, API, Claude, integrations |
| [`dashboard/desktop/README.md`](dashboard/desktop/README.md) | Desktop app: data folder, behaviour, building it |
| [`docs/fermenter.md`](docs/fermenter.md) | Koji fermenter: control, hardware, firmware |
| [`tracker/README.md`](tracker/README.md) | Tank tracker |
| [`PROTOCOL.md`](PROTOCOL.md) | Messages between ESP32 and server |
| [`CHANGELOG.md`](CHANGELOG.md) | Versions |

**[Manual](docs/manual/README.md)**: quick tour, a first batch from the recipe to the tasting, a chapter for each step from the recipe to the bottle,
glossary, troubleshooting; further chapters follow.

## Help and feedback

Bugs, questions, wishes: [GitHub issues](https://github.com/hobblefuzz/FermentiMcFermentiFace/issues). Helpful: the version
(at the bottom of the *System* page), the system, what you did and what happened. Issues are public: no passwords, tokens or
private data in pictures.

## License

[MIT](LICENSE) © hobblefuzz
