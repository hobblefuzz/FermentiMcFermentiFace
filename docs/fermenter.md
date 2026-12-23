# Koji fermenter

An ESP32 with MicroPython that holds koji at temperature and humidity for days in an insulated box. It runs alone; the
[dashboard](../README.md) adds charts, a profile editor and the koji run in the batch.

![Inside the fermenter: styrofoam box with heating mat, intake/exhaust fans and sensors](img/box_offen.jpg)

> **Mains voltage:** the relay switches a heating mat. Use a ready-made, enclosed switchable socket, no improvised mains
> wiring. The fail-safes of the firmware do not replace a safe electrical build.

## Functions

| | |
|---|---|
| **Temperature** | target for the core of the substrate, brake against overshooting at the chamber air |
| **Humidity and fresh air** | two PWM fans: upper and lower limit, cooling, regular ventilation |
| **Sensors** | DS18B20 in the core, BME280 for the air of the chamber |
| **Profiles** | several steps over days, made in the dashboard, stored on the device; goes on at the right step after a restart or a power cut |
| **Operation** | 1602 display with rotary encoder, no network needed; or from the dashboard |
| **Fail-safes** | cutoff at too warm a chamber, detection of failed sensors, filter for wrong readings, minimum switching time of the relay, optional watchdog |

![The 1602 LCD main menu, driven by the rotary encoder](img/hauptmenue.jpg)

## Control

Heating is driven by one **target** plus **three deltas**, all on measurable values:

| Parameter  | Sensor  | Meaning                                                              |
|------------|---------|----------------------------------------------------------------------|
| `target`   | core    | The substrate temperature you want.                                  |
| `dt_lower` | core    | Heat while `core ≤ target − dt_lower`; stop at `target`.              |
| `dt_floor` | chamber | Also heat if the air drops below `target − dt_floor` (undershoot).   |
| `dt_ceil`  | chamber | **Brake:** block heating once air ≥ `target + dt_ceil`, release at `target`. |

![Temperature chart showing the core overshooting the target by several degrees](img/ueberschwinger.png)
*The problem the brake solves: on a setpoint step, the core shoots several degrees past the target.*

The air of the chamber heats quickly, the core follows about 10 minutes later, more with a thicker layer. Without the brake
the heater runs until the core is at its target; by then the air is far too warm and pushes the core several degrees further.
The brake limits the air, so the core cannot overshoot by more than about `dt_ceil`, whatever the thickness of the layer.

## Fermenter and dashboard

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

- The ESP32 is the client: every 5 s it sends its readings and receives the setpoints.
- Starting a profile stores the curve and its start time on the ESP32. While the server answers, it leads; when it does not,
  the ESP32 computes the setpoints itself. After an edit the curve is sent again.
- Wire format: [`PROTOCOL.md`](../PROTOCOL.md).

## Hardware

| Part | Notes |
|---|---|
| **ESP32** dev board | The pin map in [`firmware/pins.py`](../firmware/pins.py) targets a classic ESP32. Other WiFi variants (C3/C6) work but need a different pin map. **Not the ESP32-H2 — it has no WiFi.** |
| **BME280** | Chamber air temperature + humidity (I²C). |
| **DS18B20** | Waterproof core probe (1-Wire, 4.7 kΩ pull-up). |
| **1602 LCD** | With PCF8574 I²C backpack. |
| **Rotary encoder** | With push button. |
| **2× fans** | Intake + exhaust. 4-pin PWM fans recommended → set `FAN_PWM_FREQ` to ~25 kHz. Two-wire fans need the MOSFET and the ~100 Hz slow-PWM trick (see below). |
| **Heating mat** | IP67 plant-propagation mat: waterproof, low wattage, hard to overheat. |
| **Relay** | A switchable mains socket (e.g. Olimex PWR-Switch). It is a *mechanical* relay — hence the hysteresis and anti-short-cycle. |
| **Insulated box** | A styrofoam box works very well. |
| Optional: **server** | Hosts the dashboard ([installation](../README.md#b--server)). |

> **Two-wire fans:** chopping their supply at the usual 25 kHz confuses the brushless
> commutation. This firmware uses a deliberately slow ~100 Hz PWM so the fan's inertia
> averages it into a smooth speed. With real 4-pin fans, feed the PWM input instead and
> raise `FAN_PWM_FREQ`.

> **Board quirks worth knowing:** add 100 nF from encoder/sensor lines to ground (crosstalk
> on hand-routed boards), and external 10 kΩ pull-downs on the MOSFET gates (ESP32 internal
> pull-downs are too weak and inactive during boot).

## Firmware

1. Flash [MicroPython](https://micropython.org/download/ESP32_GENERIC/) to the board.
2. Check the pins in [`firmware/pins.py`](../firmware/pins.py).
3. For the dashboard: copy `secrets_example.py` to `secrets.py` and enter WiFi and the server's IP address. Without the file the
   firmware runs too, with WiFi off.
4. Upload the **contents** of `firmware/` (not the folder) to the root of the device:

   ```bash
   cd firmware
   mpremote cp -r . :
   ```

   Thonny or ampy work as well.
5. Set the target and the limits in the menu. For the dashboard: **Global Ctrl → WiFi = ON**, and **Ext ctrl = ON** to let it
   lead the setpoints.

`secrets.py` is in `.gitignore` and stays on your computer.

## Running without WiFi

- With the settings of the menu (target, humidity, ventilation) the fermenter needs no network at all.
- Temperature profiles come from the dashboard. Once started, a profile also runs while the server is off.
- After a restart in the middle of a profile, the ESP32 needs the time from the network once. The router is enough
  (NTP), no internet needed. Until then the settings of the menu apply.
- A clock module (e.g. DS3231) is not supported by the firmware.

## Files

| File in `firmware/` | Content |
|---|---|
| `main.py` | Boot + main loop (50 ms tick). |
| `config.py` | NVS-backed configuration (all setpoints, ×10 fixed-point temps). |
| `controller.py` | The control logic: heating, cooling, humidity, idle, fail-safes. |
| `sensor.py`, `core_sensor.py` | BME280 / DS18B20 with spike + plausibility filtering. |
| `curve.py` | On-device profile curve stored in flash (autonomous execution). |
| `netclient.py`, `wifi.py`, `timesync.py` | Dashboard polling, WiFi, SNTP clock. |
| `gui.py`, `encoder.py` | 1602 menu system + rotary encoder. |
| `fan.py`, `heater.py`, `pins.py` | Actuators and pin map. |
