# Temperature tracker (beta)

A small ESP32 with one DS18B20 sensor that sends the temperature of a tank to the dashboard. It controls nothing and works without the
koji fermenter. The [batch](../docs/manual/06-following-the-moromi.md) then shows the temperature of its moromi.

> **State:** reliable on **USB power**. Battery operation works, but how long a battery lasts is [not solved](#battery).

No ESP32 wanted? A temperature sensor in Home Assistant does the same:
[connections](../docs/manual/15-connections.md#sensors-from-home-assistant).

[Two modes](#two-modes) · [Wiring](#wiring-usb) · [Setup](#setup) · [In the dashboard](#in-the-dashboard) · [Several trackers](#several-trackers) ·
[Flashing again](#flashing-again) · [Battery](#battery)

## Two modes

`ALWAYS_ON` in `main.py`:

| | **`True`: always on** (default) | **`False`: deep sleep** |
|---|---|---|
| Power | USB charger | LiPo battery |
| Contact with the server | every 10 s, plus a reading every interval | once per reading |
| New interval from the dashboard | after about 10 s | at the next reading |
| **Measure now** | in the dashboard or with the button on the device | only with the button |
| The dashboard shows | *Signal*: time since the last contact | voltage of the battery |
| Repairs itself | watchdog, WiFi restart, restart after 10 min without the server | starts new for every reading |

## Wiring (USB)

Any ESP32 board, supplied over its USB socket.

```
DS18B20          ESP32
VDD  (red)    →  3V3
GND  (black)  →  GND
DATA (yellow) →  GPIO 15     + 4.7 kΩ from DATA to 3V3
```

- **The resistor is needed.** The one inside the ESP32 is about ten times too weak: it works on the table and fails with the cable in the
  fridge. Without soldering: a DS18B20 adapter board with screw terminals and built-in 4.7 kΩ.
- **Long cable or missing readings:** 2.2 kΩ instead, and 100 nF between VDD and GND at the sensor.
- **3V3, not 5 V:** the data line must not exceed 3.6 V.
- **ESP32 outside the fridge:** metal blocks WiFi. The flat cable of the sensor fits through the door seal.
- **Button** (optional): between GPIO 33 and GND. Takes a reading at once.
- **Other pins:** `ONEWIRE_PIN`, `WAKE_PIN` in `main.py`. Not GPIO 12 for the sensor, the board would not start.

## Setup

1. Flash [MicroPython](https://micropython.org/download/ESP32_GENERIC/). No further libraries needed.
2. Copy `secrets_example.py` to `secrets.py`. Enter WiFi (2.4 GHz), `PI_HOST` = IP address of the server, `PI_PORT` = its port, usually 8080.
3. In `main.py`: `DEVICE_ID` = name in the dashboard, `ALWAYS_ON` as above.
4. Upload both files:

   ```bash
   mpremote cp main.py secrets.py :
   ```

5. Press reset. The tracker appears in the dashboard with its first reading.

`secrets.py` is in `.gitignore` and stays on your computer.

## In the dashboard

Page *Tracker*, card *Tracker settings*, for each tracker:

| Setting | Meaning |
|---|---|
| **Interval** | 10 s to 24 h |
| **Calibration offset** | is added to every new reading; earlier ones stay as they are |
| **Temperature alarm** | below or above, the tile turns red, and a [message](../docs/manual/15-connections.md#messages-on-the-phone) can be sent |

- **For a batch:** *Moromi → ⋯ → Batch settings → From tracker*.
- ***Approx. next reading* is red:** the reading is overdue; the tracker did not wake up or finds no server.
- Interval, offset and limits are set only here. `INTERVAL_S` in `main.py` counts until the first contact.

## Several trackers

Give each one its own `DEVICE_ID`. Every tracker appears by itself, with its own chart, settings and export.

**Changing the hardware:** let old and new run side by side under different names and compare them first.

> **Reset plot** deletes all readings of the selected tracker. The question names it: check the name.

## Flashing again

With `ALWAYS_ON` a watchdog runs. It cannot be stopped: 60 s after Ctrl+C the board starts again. Therefore

- press reset and connect within the first 5 s, or
- hold the button while pressing reset: the tracker then waits until the next reset.

## Battery

An ordinary ESP32 board is a poor battery device, for two reasons.

**1. The regulator needs 5 V.** Most boards have an AMS1117. It needs about 1 V more than the 3.3 V it delivers. Measured with a LiPo: 3.8 V in,
2.8 V out, too little for ESP32 and sensor. It works on USB and fails on the battery.

**2. The board does not sleep.** The chip itself needs about 0.01 mA in deep sleep. Regulator, USB chip and power LED need several mA, day and
night. The battery then lasts for days, not months.

| Way out | |
|---|---|
| **Board made for batteries** | LOLIN32 Lite, LOLIN D32, Adafruit Feather ESP32, TinyPICO: suitable regulator, charging on the board |
| Step-up converter to 5 V | works, but wastes energy and does not solve the second problem |

Recommended is the **LOLIN32 Lite**; the pins fit without changes. How much it needs in deep sleep we have not found documented reliably:
measure it before you rely on it.

- **Switch** in the battery line: the board has none.
- **Voltage in the dashboard:** two equal resistors (e.g. 220 kΩ) from battery + over the pin to GND; `BATT_ADC_PIN` = a free pin from GPIO 32 to 39,
  `BATT_DIVIDER = 2.0`.
- **Shorter awake:** `STATIC_IP` and `BSSID` in `secrets.py` save the search for the network.
- **Missed presses of the button:** 10 kΩ from the pin to 3V3.
- **Do not** connect the sensor to the battery: 4.2 V on the data line are too much for the ESP32.
- **Battery outside the fridge:** cold costs capacity.

**Trying it out:** the button wakes the tracker and leaves 5 s to connect with Ctrl+C.

Messages between tracker and server: [`PROTOCOL.md`](../PROTOCOL.md#tracker).
