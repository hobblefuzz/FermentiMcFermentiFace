# Protocol: devices and server

How the ESP32 of the koji fermenter and the trackers talk to the dashboard. For your own firmware or your own devices.

- HTTP with JSON. **The device is the client**: it asks, the server answers. The server never contacts a device.
- No login, also when the dashboard has accounts.
- Temperatures in °C, humidity in %, times as Unix time (UTC, seconds).
- A value that cannot be read is `null`. Unusable values count as missing; the device always gets its answer.

## Fermenter: `POST /api/poll`

Every 5 s; every 30 s after three failed attempts.

### Request

```json
{
  "id": "fermenter",
  "core": 30.1,
  "chamber": 24.3,
  "rh": 78.5,
  "heater": true,
  "fan": "-TI",
  "fan1": 50,
  "fan2": 50,
  "core_fault": false,
  "chamber_alarm": false,
  "ext": 1,
  "prof_ver": 7
}
```

| Field | Meaning |
|---|---|
| `core` | core of the koji, DS18B20; `null` on a sensor fault |
| `chamber`, `rh` | air of the chamber, BME280 |
| `heater` | relay on |
| `fan` | what drives the fans, one letter each: `R` humidity, `T` temperature, `I` ventilation; `-` = not that one. Also `OFF` and `EMG` = emergency cooling. |
| `fan1`, `fan2` | speed in % |
| `core_fault`, `chamber_alarm` | sensor failed · chamber too warm, heater cut off |
| `ext` | *Ext ctrl* in the menu: setpoints of the server are applied |
| `prof_ver` | version of the profile stored on the device; 0 = none |

### Reply

```json
{
  "time": 1781523600,
  "running": true,
  "setpoints": {
    "heat_enabled": 1, "temp_enabled": 1, "rh_enabled": 1, "idle_enabled": 1,
    "target": 30.0, "dt_lower": 0.5, "dt_floor": 2.0, "dt_ceil": 2.0,
    "temp_lower": 36.0, "temp_upper": 38.0,
    "rh_lower": 65, "rh_upper": 85,
    "temp_pwm_f1": 50, "temp_pwm_f2": 50,
    "rh_pwm_f1": 50, "rh_pwm_f2": 50,
    "idle_max_idle": 30, "idle_pwm_f1": 50, "idle_pwm_f2": 50
  },
  "prof_ver": 7,
  "profile": {
    "start_epoch": 1781520000,
    "ver": 7,
    "points": [
      {"t": 0, "setpoints": {"target": 30.0}},
      {"t": 36000, "setpoints": {"target": 34.0}}
    ]
  }
}
```

| Field | Meaning |
|---|---|
| `running` | a profile is running |
| `setpoints` | what holds now, from the profile or the manual settings. Every field is optional; only those sent are applied. |
| `prof_ver` | version of the running profile, a number that rises with every start and change; 0 = none, the device deletes its copy |
| `profile` | only if the device has another version: start time and all steps. `t` = seconds since the start; a step keeps what it does not name. |

### Setpoints

| Field | Meaning |
|---|---|
| `heat_enabled`, `temp_enabled`, `rh_enabled`, `idle_enabled` | heating, cooling, humidity, ventilation on or off |
| `target` | target of the core |
| `dt_lower` | heat below `target − dt_lower`, stop at `target` |
| `dt_floor` | also heat when the chamber is at `target − dt_floor` or below |
| `dt_ceil` | block the heater when the chamber is at `target + dt_ceil` or above, until it is back at `target` |
| `temp_lower`, `temp_upper` | fans for cooling: on above the upper, off below the lower core temperature |
| `rh_lower`, `rh_upper` | fans against humidity: the same with the humidity |
| `idle_max_idle` | ventilation: longest time without the fans, in minutes |
| `…_pwm_f1`, `…_pwm_f2` | speed of the two fans in % |

More on the control: [koji fermenter](docs/fermenter.md#control).

### Behaviour of the device

- **The device decides.** Setpoints are only applied with *Ext ctrl = ON*, and only in memory. The settings of its menu stay stored and
  come back when *Ext ctrl* is switched off.
- **Server or WiFi away:** with a profile, the device computes the steps itself from its copy and the start time, also after a restart
  (it then needs the time from the network once). Without a profile the last setpoints hold.
- **Fail-safes** (chamber too warm, sensor fault, heater off at the target) always run on the device.

## Tracker

| | Path | Sent by | Body |
|---|---|---|---|
| **Reading** | `POST /api/track` | every tracker | `{"id": "moromi", "temp": 9.6, "batt": null, "power": "usb"}` |
| **Heartbeat** | `POST /api/track/ping` | on USB power, every 10 s | `{"id": "moromi", "power": "usb"}` |

Reply to both:

```json
{"ok": true, "interval_s": 1800, "measure": true}
```

| Field | Meaning |
|---|---|
| `id` | name of the tracker. An unknown one is created by its first message. |
| `temp`, `batt` | temperature, voltage of the battery |
| `power` | `usb` or `batt` |
| `interval_s` | seconds until the next reading, 10 to 86 400; set in the dashboard |
| `measure` | only after **Measure now** in the dashboard: take a reading at once |

The calibration offset is added by the server; the device sends what it measures.

## Try it out

```bash
curl -X POST http://192.168.1.50:8080/api/track -H "Content-Type: application/json" -d '{"id": "test", "temp": 10.5}'
```

A tracker *test* then appears in the dashboard. **Reset plot** on its page deletes its readings.

All other endpoints: `/api/docs` on your dashboard.
