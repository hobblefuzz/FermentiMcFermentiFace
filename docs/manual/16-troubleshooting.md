# 16 · Questions and troubleshooting

[Manual](README.md) · [Connections](15-connections.md)

[Installing and starting](#installing-and-starting) · [Opening the page](#opening-the-page) ·
[Batches](#batches) · [Measurements and forecast](#measurements-and-forecast) · [Inventory and costs](#inventory-and-costs) ·
[Accounts and backup](#accounts-and-backup) · [Fermenter and tracker](#fermenter-and-tracker) · [Claude](#claude) ·
[Reporting a problem](#reporting-a-problem)

## Installing and starting

| What you see | What to do |
|---|---|
| **Windows:** *Windows protected your PC* | **More info → Run anyway.** The packages are not signed yet, see [installation](../../README.md#a--desktop-app). |
| **Windows:** the app is blocked and there is no *Run anyway* | Smart App Control is on; it has no exceptions for single apps. Use a [server or the local web server](../../README.md#installation). |
| **macOS:** the app *cannot be opened* or Apple *could not verify* it | *System Settings → Privacy & Security → Open Anyway*, within about an hour after the attempt |
| **The app opens in the browser** instead of a window | Normal on Linux. On Windows and macOS the web view of the system is missing; everything works in the browser as well. |
| **The app does not start** | Look into `desktop.log` in the [data folder](../../dashboard/desktop/README.md) |
| **Local web server:** *port 8080 cannot be used* | The dashboard is running already, or another program uses the port: `server.py --port 8090` |
| **Local web server:** *SyntaxError: invalid syntax* at the start | Python is older than 3.10: check with `python3 --version`, install a newer one, then set up the environment (`venv`) again |
| **Server:** *service failed to start* | The last lines of the log follow in the same output. Later: `journalctl -u fermenter -n 50` |

## Opening the page

| What you see | What to do |
|---|---|
| **The page cannot be reached from the phone** | 1. Same network? A guest WiFi usually separates its devices.<br>2. Address with `http://`, not `https://`, and with the port: `http://192.168.1.50:8080`<br>3. Local web server: started without `--local`? Firewall allowed? Computer awake? |
| ***Server offline*** in the page | The dashboard is not running or the connection is gone. The page goes on by itself when it is back. Do not close open forms. |
| **The address of the server changes** | Give it a fixed IP address in the router. Fermenter and tracker need it too. |
| **A page looks wrong after an update** | Reload it once (Ctrl+F5, on the Mac Cmd+Shift+R) |
| **From outside the home** | Only over a VPN into your network. Do not forward the port: the connection is not encrypted. |

## Batches

**The recipe cannot be changed any more.**<br>
The start freezes it. Log what really went in; the deviation is shown beside the plan. The schedule can still be changed
(*Schedule → Edit tasks*), as can the reference, the limits of the warnings and the rice targets.

**The batch was started with the wrong date.**<br>
The start time cannot be changed. If little has been entered: **⋯ → Delete …** and start a new batch, *Day 0* may lie in the past.
Bookings from the inventory come back. If the recipe was changed for this batch, save it as a template first.

**All dates have moved.**<br>
A stage was logged at another time than planned; what follows moves along. If the time was a slip, click on the time in
*Stages & additions* and correct it.

**A task is overdue, but it was done.**<br>
Tick it off in the schedule (*earlier tasks*). A task that belongs to an entry is done as soon as the entry is there.

**An entry is wrong.**<br>
Click on its row, change or delete it. Every change is listed under **⋯ → History**.

**How do I scale the recipe?**<br>
*Size & ratios:* change the volume of the vessel or the rice; everything else follows. Only before the start, or in the template.

**Can I brew something else than sake?**<br>
Yes. Stages, additions and tasks are free. *Templates → Start from* has an empty recipe and a makgeolli.

***Discard unsaved changes?***<br>
A changed recipe or name was not stored with **Save** yet. *Cancel* goes back to it.

**Somebody else has changed this in the meantime.**<br>
*Show the newer version* loads the other change, *Save mine* replaces it, *Back* returns to your form.

## Measurements and forecast

**Why is there no ABV?**<br>
It needs Brix **and** density of the same sample, or a direct measurement (*Alcohol → Measured*).

**The computed ABV differs from my ebulliometer.**<br>
ABV from Brix and SG is an estimate. Enter both a few times (*+ ABV measured as a comparison*): *Measurements → Settings* then
suggests an offset.

**Brix rises although the sake is fermenting.**<br>
The refractometer also reads alcohol. Watch the Baumé.

**Why is there no forecast?**<br>
It takes at least three measurements and a drop that is slowing down. Before that the course is still too open. Excluded
measurements do not count.

**What do the colours mean?**

| Colour | Baumé, ABV | ΔBé |
|---|---|---|
| yellow | 1 to 2 SD beside the reference | very fast (only without a reference) |
| red | more than 2 SD beside the reference | possible stall |

Without a reference course only ΔBé has colours. The limits are under *Measurements → Settings*.

**Two different moromi days?**<br>
The table counts from Tomezoe (= day 1). The *Forecast* card also shows the days since Hatsuzoe and since the Moto.

**One value is an outlier.**<br>
Open it, tick *Exclude from ΔBé and forecast*. It stays visible.

**A sudden jump and ⇄ in the row.**<br>
The way of measuring changed. A hydrometer for 15 °C and a reading at room temperature are about 0.1 °Bé or 1 SMV apart.

**Comma or point?**<br>
Number fields follow the language of the browser. Both show the same value.

## Inventory and costs

| What you see | What to do |
|---|---|
| **no price** | Nothing was booked and no item with a price is known. Book a lot in the entry, or link the item in the recipe. |
| **≈** before a price | Estimate, because the amount is not booked from a lot yet |
| **An item or lot cannot be deleted** | A batch used it. Block the lot instead; it stays for costs and trace. |
| **The stock does not match** | *Count* on the lot: enter what is there, the difference is booked |
| ***Pro mode: give the lot of …*** | *Every input needs a lot* is on (*System → Settings → Mode*). Name a lot or switch it off. |

## Accounts and backup

| What you see | What to do |
|---|---|
| **Password forgotten** | An admin sets a new one under *System → Users* |
| **The only admin forgot the password** | [Set a new one on the server](../../dashboard/README.md#api--access) |
| ***too many failed logins*** | Ten wrong attempts from this device: wait ten minutes |
| **A button is missing or something cannot be saved** | Your role does not allow it, e.g. *read only*. An admin can change it. |
| ***read-only until the dashboard is updated*** | The data comes from a newer version. Update the dashboard; nothing is lost. |
| **A restored backup does not show** | Local web server: stop it and start it again. Server and app do that by themselves. |
| **After a restore, Claude or Home Assistant does not connect** | Tokens and passwords for other systems are not in the backup: enter them again |

## Fermenter and tracker

| What you see | What to do |
|---|---|
| **Fermenter offline** | No contact for a minute. It keeps controlling by itself. Check: *WiFi = ON* in its menu, the server's address in `secrets.py`, WiFi with 2.4 GHz (the ESP32 knows no other). |
| **Mode *local*, setpoints from the dashboard have no effect** | Set *Global Ctrl → Ext ctrl = ON* at the device |
| **After a power cut the profile does not go on** | The fermenter needs the time from the network once; is the router running? Until then the settings of its menu apply. |
| **Tracker offline** | Always-on: power supply, WiFi. Battery: see the [tracker's guide](../../tracker/README.md). |
| **No temperature in the batch** | *Moromi →* **⋯ → Batch settings → From tracker** |

## Claude

Setting it up: [chapter 15](15-connections.md#claude).

| What you see | What to do |
|---|---|
| **Claude does not know the dashboard** | Is the extension switched on? Restart Claude Desktop. Is the dashboard reachable from this computer? |
| **It can read, but not write** | The token only allows reading. Create one with *read & document* (measurements, additions, notes, tasks) or *read & write* (also the import of spreadsheets) and enter it in the settings of the extension. |
| **The import refuses something** | Claude gets every problem with its place and can correct it with you. Nothing is written before that. |
| **An import was wrong** | Ask Claude to take it back. What you have changed or used since stays. |

## Reporting a problem

[GitHub issues](https://github.com/hobblefuzz/FermentiMcFermentiFace/issues), please with

1. the version, at the bottom of the *System* page,
2. how the dashboard runs (app, server, local web server) and on which system,
3. what you did, what you expected and what happened,
4. a picture if it helps. Issues are public: no passwords, tokens or private data.
