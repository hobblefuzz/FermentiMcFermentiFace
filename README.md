# FermentiMcFermentiFace — koji fermenter and sake brewing dashboard

| Part | What it is |
|---|---|
| **Fermenter controller** ([`firmware/`](firmware/)) | ESP32 with MicroPython: holds the koji substrate at a target temperature and humidity for days; runs on its own. |
| **Dashboard** ([`dashboard/`](dashboard/)) | Web app on a server: fermenter charts and profiles, and sake brewing — batches, measurements, analyses, water, inventory, tastings. |
| **Desktop app** ([`dashboard/desktop/`](dashboard/desktop/)) | The dashboard as an app for Windows, macOS and Linux, without a server. |
| **Tracker** ([`tracker/`](tracker/), beta) | Temperature node for the moromi tank. |

The ESP32 stays in charge: it runs the whole schedule on its own, keeps every safety
function local and survives a dashboard outage or a power cut without losing the run.

![Inside the fermenter: styrofoam box with heating mat, intake/exhaust fans and sensors](docs/img/box_offen.jpg)

## Features

### Fermenter controller

- **Target-temperature control** with a latching chamber overshoot brake — bounded overshoot
  without PID tuning (see [How the control works](#how-the-control-works)).
- **Two sensors**: DS18B20 in the substrate core, BME280 for the chamber air.
- **Humidity control** and **idle ventilation** via two PWM fans.
- **Local 1602 LCD menu** with rotary encoder — fully usable without a network.
- **Autonomous profiles**: curve and start time live in the ESP32's flash; with the dashboard
  unreachable the ESP32 runs the schedule from its NTP clock and resumes at the right step
  after a reboot or power loss.
- **Local fail-safes**: chamber over-temperature cutoff, sensor-fault detection, spike
  filtering, relay anti-short-cycle, optional hardware watchdog.

### Dashboard

| Area | Functions |
|---|---|
| **Fermenter** | Live charts, multi-step profile editor, profile library, koji runs from the log, CSV export. |
| **Batches** | Plan with stages (Moto, Hatsuzoe, Nakazoe, Tomezoe, Odori; free stages for other processes), additions and tasks; measurements, additions and notes; schedule with calendar export (`.ics`); forecast of when Baumé reaches the target; pressing and yield; export as Excel / JSON, JSON import. |
| **Templates & references** | Recipe templates with examples; reference courses to compare a batch with. |
| **Measurements** | Brix, SG, Baumé, SMV (nihonshu-do), ABV, acidity, amino acidity. Way of measuring per measurement: density by pycnometer, SG, Baumé or nihonshu-do hydrometer; ABV from Brix + SG or measured (ebulliometer, distillation, digital meter, lab); warning when the way changes within a batch. Instruments: pycnometer flasks, tares, offsets. |
| **Analysis** | Courses of several batches, comparison, correlation, key figures; analyses of finished sakes. |
| **Lab & calculators** | Titration (acidity, amino acidity), pasteurisation in PU, quick analysis of a sample, blending. |
| **Water** | Water profiles, blending and salt additions for a target profile. |
| **Inventory** | Items and lots, movements, costs per batch, shopping list, partners; pro mode: every input with its lot, trace from lot to batch to buyer. |
| **Sensory** | Own and bought sakes, tastings with aroma wheel and taste profile, cellar. |
| **Timers & notifications** | Soaking and steaming timers; push messages via ntfy or Home Assistant. |
| **Users** | Accounts with the roles read-only, read & write, read & document; every change logged with its user. |
| **Backup** | ZIP download, daily copy to a USB stick, restore. |
| **Connections** | REST API (OpenAPI, tokens), MCP for Claude, Home Assistant as a data source; MQTT with Home Assistant discovery, InfluxDB, Prometheus / Grafana (untested). |

Details: [`dashboard/README.md`](dashboard/README.md).

### Desktop app

| System | Package | Shows the dashboard in |
|---|---|---|
| Windows 10/11 (x64) | ZIP with `FermentiMcFermentiFace.exe` | the app's window |
| macOS (Apple Silicon, Intel) | ZIP with `FermentiMcFermentiFace.app` | the app's window |
| Linux (x64) | `tar.gz` | the default browser, plus a small control window |

- Data stays on the computer (user folder); the fermenter and tracker part starts switched off.
- Asks before quitting while entries are not saved yet.
- Data from a server: download a backup there, restore it in the app.
- Packages: built by the GitHub Actions workflow **Desktop apps**; download them from
  *Actions → Desktop apps → latest run → Artifacts* (GitHub login needed). Not signed — see
  [`dashboard/desktop/README.md`](dashboard/desktop/README.md) for the first start.

## How the control works

Heating is driven by one **target** plus **three deltas**, all on measurable values:

| Parameter  | Sensor  | Meaning                                                              |
|------------|---------|----------------------------------------------------------------------|
| `target`   | core    | The substrate temperature you want.                                  |
| `dt_lower` | core    | Heat while `core ≤ target − dt_lower`; stop at `target`.              |
| `dt_floor` | chamber | Also heat if the air drops below `target − dt_floor` (undershoot).   |
| `dt_ceil`  | chamber | **Brake:** block heating once air ≥ `target + dt_ceil`, release at `target`. |

![Temperature chart showing the core overshooting the target by several degrees](docs/img/ueberschwinger.png)
*The problem the brake solves: on a setpoint step, the core shoots several degrees past the target.*

The brake is the interesting part. The chamber air heats quickly, the substrate lags far
behind (~10 min, more with a thicker layer). Plain bang-bang control therefore runs the
heater until the *core* reaches target — by which time the *air* has overshot massively and
its stored heat pushes the core several degrees too high.

By capping the fast, well-measurable variable (the air), the slow one (the core) can't
overshoot by more than roughly `dt_ceil` — **independent of the dead time**, and without
tuning a PID for every substrate thickness.

## Architecture

```mermaid
flowchart LR
    subgraph ESP32["ESP32 — always in charge"]
        CTRL[Control loop<br/>50 ms tick]
        SAFE[Fail-safes]
        FLASH[(Profile curve<br/>in flash)]
    end
    subgraph SRV_["Server — optional"]
        SRV[Flask server<br/>+ SQLite log]
        WEB[Web dashboard]
    end
    SENS[BME280 + DS18B20] --> CTRL
    CTRL --> ACT[Heater relay + 2 fans]
    CTRL <-->|"HTTP poll every 5 s<br/>telemetry ↔ setpoints"| SRV
    SRV --- WEB
    FLASH -.->|server unreachable →<br/>run curve locally| CTRL
```

![Web dashboard with temperature and humidity charts plus heater/fan activity bands](docs/img/dashboard_chart.png)
*The dashboard: core and chamber temperature, humidity, and activity bands for heater and fans.*

![The 1602 LCD main menu, driven by the rotary encoder](docs/img/hauptmenue.jpg)
*Everything is configurable locally on the 1602 LCD — no network required.*

The ESP32 is the **client**: it polls the server, sends telemetry and receives setpoints. When
a profile starts, the server pushes the curve and its absolute start time into the ESP32's
flash. While the server is reachable it is authoritative; when it isn't, the ESP32 computes
the setpoints itself. A version handshake re-syncs the curve after edits. See
[`PROTOCOL.md`](PROTOCOL.md).

## Hardware

| Part | Notes |
|---|---|
| **ESP32** dev board | The pin map in [`firmware/pins.py`](firmware/pins.py) targets a classic ESP32. Other WiFi variants (C3/C6) work but need a different pin map. **Not the ESP32-H2 — it has no WiFi.** |
| **BME280** | Chamber air temperature + humidity (I²C). |
| **DS18B20** | Waterproof core probe (1-Wire, 4.7 kΩ pull-up). |
| **1602 LCD** | With PCF8574 I²C backpack. |
| **Rotary encoder** | With push button. |
| **2× fans** | Intake + exhaust. 4-pin PWM fans recommended → set `FAN_PWM_FREQ` to ~25 kHz. Two-wire fans need the MOSFET and the ~100 Hz slow-PWM trick (see below). |
| **Heating mat** | IP67 plant-propagation mat: waterproof, low wattage, hard to overheat. |
| **Relay** | A switchable mains socket (e.g. Olimex PWR-Switch). It is a *mechanical* relay — hence the hysteresis and anti-short-cycle. |
| **Insulated box** | A styrofoam box works very well. |
| Optional: **DS3231 RTC** | For fully WiFi-free operation (see [Running without WiFi](#running-without-wifi)). |
| Optional: **server** | Hosts the dashboard: any small Linux machine (Raspberry Pi, VM, Proxmox container). |

> **Two-wire fans:** chopping their supply at the usual 25 kHz confuses the brushless
> commutation. This firmware uses a deliberately slow ~100 Hz PWM so the fan's inertia
> averages it into a smooth speed. With real 4-pin fans, feed the PWM input instead and
> raise `FAN_PWM_FREQ`.

> **Board quirks worth knowing:** add 100 nF from encoder/sensor lines to ground (crosstalk
> on hand-routed boards), and external 10 kΩ pull-downs on the MOSFET gates (ESP32 internal
> pull-downs are too weak and inactive during boot).

## Repository layout

| Path | What it is |
|---|---|
| `firmware/` | **ESP32 firmware** (MicroPython). Upload its *contents* to the device root. |
| `firmware/main.py` | Boot + main loop (50 ms tick). |
| `firmware/config.py` | NVS-backed configuration (all setpoints, ×10 fixed-point temps). |
| `firmware/controller.py` | The control logic: heating, cooling, humidity, idle, fail-safes. |
| `firmware/sensor.py`, `core_sensor.py` | BME280 / DS18B20 with spike + plausibility filtering. |
| `firmware/curve.py` | On-device profile curve stored in flash (autonomous execution). |
| `firmware/netclient.py`, `wifi.py`, `timesync.py` | Dashboard polling, WiFi, SNTP clock. |
| `firmware/gui.py`, `encoder.py` | 1602 menu system + rotary encoder. |
| `firmware/fan.py`, `heater.py`, `pins.py` | Actuators and pin map. |
| `dashboard/` | Dashboard server + web UI — see [`dashboard/README.md`](dashboard/README.md). |
| `dashboard/sake/` | Brewing calculations: plan, analysis, forecast, water, costs, sensory. |
| `dashboard/desktop/` | Desktop app and its build — see [`dashboard/desktop/README.md`](dashboard/desktop/README.md). |
| `.github/workflows/desktop.yml` | Builds the desktop packages (started by hand). |
| `tracker/` | 🧪 **Beta** — optional temperature node (USB always-on or battery), see [`tracker/README.md`](tracker/README.md). |
| `PROTOCOL.md` | ESP32 ↔ server wire format. |

## Quick start

### 1. ESP32 firmware

Flash MicroPython to the board first, then upload the **contents of `firmware/`** to the
device root — MicroPython runs `main.py` from there, and the imports are flat, so don't
copy the folder itself:

```bash
cd firmware
cp secrets_example.py secrets.py     # fill in WiFi + dashboard address (optional)
mpremote cp -r . :                   # or use Thonny / ampy
```

`secrets.py` is gitignored. **Without it the firmware still runs fully** — just locally,
with WiFi off. Set your pins in `pins.py`, then configure everything from the LCD menu.

### 2. Dashboard on a server (optional)

On a fresh Debian host, as root (installs a `fermenter` service in
`/opt/FermentiMcFermentiFace`; running it again updates):

```bash
curl -fsSL https://raw.githubusercontent.com/hobblefuzz/FermentiMcFermentiFace/main/dashboard/deploy/install.sh | sh
```

By hand:

```bash
cd dashboard
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
python3 server.py                    # http://<server-ip>:8080
```

Then on the ESP32: **Global → WiFi = ON**, and **Ext ctrl = ON** to let the dashboard drive
the setpoints. Details: [`dashboard/README.md`](dashboard/README.md).

### 3. Desktop app (brewing without a server)

Download the package for your system (see [Desktop app](#desktop-app)), unpack it and start
the app. Building it yourself: [`dashboard/desktop/README.md`](dashboard/desktop/README.md).

### Running without WiFi

The controller is fully usable offline — everything is configurable from the LCD menu. Only
*time-based profiles* need a clock. The ESP32 normally gets it via **NTP from your own
router** (no internet or cloud service required). For a completely network-free build, add
a **DS3231 RTC** as a local clock.

> Use a **DS3231**, not the older DS1307: the DS1307 needs 5 V and disables its I²C
> interface in battery mode — unusable on the ESP32's 3.3 V bus.

## Safety

This project switches **mains voltage** through a relay to a heating mat. Use a ready-made,
properly enclosed switchable socket — do not improvise mains wiring. The firmware keeps its
fail-safes local (chamber cutoff, sensor-fault detection, heater forced off during boot),
but they are no substitute for a safe electrical build. Use at your own risk.

## Status

| Part | State |
|---|---|
| Fermenter controller | In use on a real fermenter; autonomous profiles tested incl. a power-cut recovery. |
| Dashboard | In use; integrations (MQTT, InfluxDB, Prometheus / Grafana) untested. |
| Desktop app | New: builds for Windows, macOS and Linux pass their start check; not signed. |
| Tracker | **Beta**: reliable on USB power (always-on mode); battery hardware not settled yet. |

## License

[MIT](LICENSE) © hobblefuzz
