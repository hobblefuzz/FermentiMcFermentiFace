# 15 · Connections

[Manual](README.md) · [People and backup](14-people-and-backup.md) · next: [Questions and troubleshooting](16-troubleshooting.md)

[What is there](#what-is-there) · [Phone](#messages-on-the-phone) · [Calendar](#calendar) · [Claude](#claude) · [Spreadsheets](#bringing-in-spreadsheets) ·
[Sensors](#sensors-from-home-assistant) · [Other systems](#sending-values-to-other-systems) · [Tokens and API](#tokens-and-api)

All of it is optional, and nothing is sent before you switch it on. You find it on the page *System*; with accounts only an admin can
change it.

## What is there

| You want to | Take |
|---|---|
| be reminded of tasks and warned | [ntfy or Home Assistant](#messages-on-the-phone) |
| see the tasks in your calendar | [calendar](#calendar) |
| ask questions about your batches, log in your own words | [Claude](#claude) |
| bring in batches from Excel | [Claude](#bringing-in-spreadsheets) |
| use a temperature sensor you already have | [Home Assistant](#sensors-from-home-assistant) |
| long-term charts, own automations | [MQTT, InfluxDB, Prometheus, Grafana](#sending-values-to-other-systems) |
| write your own program | [API](#tokens-and-api) |

## Messages on the phone

![Notifications over ntfy or Home Assistant, and what is sent](img/conn_notify.png)

**ntfy** is a free app for messages, without an account:

1. Install the app *ntfy* on the phone.
2. *System → Notifications*: **Random topic**, tick *Send via ntfy*, **Save**.
3. In the app: **+**, enter the same topic.
4. In the dashboard: **Send a test**.

> The topic is like a password: whoever knows it can read the messages. The messages go over the server ntfy.sh; you can also run
> [your own](https://docs.ntfy.sh/install/).

**Home Assistant:** address, a *long-lived access token* (your profile there → *Security*) and the name of the phone's service, e.g.
`mobile_app_pixel_8`. The companion app has to be installed on the phone.

| Sent | When |
|---|---|
| **Tasks** | once a day: due today, still open from yesterday; if you like each one at its time |
| **Batches** | a new warning, end of the fermentation |
| **Devices** | chamber too warm, sensor failed, no contact, temperature outside the limits; also when it is over |
| **Timers** | at the end, and before if a reminder is set |
| **Inventory** | best-before, below the minimum |

After switching on only new things are sent. The server has to run, and it needs the internet for ntfy.sh.

## Calendar

*System → Integrations → Calendar*: copy the address into your calendar program. It shows the open tasks of all running batches and refreshes itself.

- **Apple Calendar:** *File → New Calendar Subscription*. **Home Assistant:** integration *Remote calendar*.
- **Google Calendar** cannot reach an address in your home network.
- **With accounts:** replace `fmc_…` in the address by a [token](#tokens-and-api) with *read*.
- **Only once, for one batch:** *Batch → ⋯ → Export: calendar*.

## Claude

Claude, the AI assistant of Anthropic, can read your dashboard and write into it. You can ask in your own words:

- *How is my batch doing compared with the reference?*
- *Log a measurement: 13.6 Brix, SG 1.014, 12 degrees.*
- *What do I have to do this weekend?*
- *What did the last three batches cost per litre?*

![Connecting Claude Desktop or Claude Code](img/conn_claude.png)

1. *Accounts & access → API tokens*: name it *Claude*, choose the rights, **+ New token**. Copy it: it is shown only once.
   Every account can make its own tokens.
2. Download the **Claude Desktop extension** and open the file. Claude Desktop asks whether to install it.
3. Paste the token in the settings of the extension, **never into the chat**.

| Rights of the token | Claude can |
|---|---|
| **read** | answer questions |
| **read & document** | also log measurements, notes and additions, finish tasks |
| **read & write** | also bring in recipes, batches, inventory and tastings |

- **Start with *read*.** A token can be deleted at any time; access then ends at once.
- **What Claude writes** carries your name and the name of the token in the change log.
- **Only on a computer in the same network** as the dashboard. Claude in the browser and on the phone cannot reach it.
- **Privacy:** what Claude reads for an answer is sent to Anthropic. The dashboard itself sends nothing there.
- **It can be wrong.** Check numbers that matter in the dashboard.

Claude Code and other programs: [details](../../dashboard/README.md#claude-mcp).

## Bringing in spreadsheets

Claude reads your Excel file and brings recipes, batches, stock and tastings into the dashboard. It gets the instructions from the dashboard.

1. A token with *read & write*, see above. **Make a [backup](14-people-and-backup.md#backup).**
2. Attach the file in a new chat: *Bring this into my dashboard.*
3. Answer the questions: units without a label, dry or steamed rice, dates without a year.
4. Claude first only checks and shows what would be created. Compare a few values with your table.
5. After your yes it is written, all or nothing.

- **Start with one batch.** If it is right, the others follow.
- **Existing entries are not changed.** What has the same name is skipped.
- **Readings, not results:** Baumé and ABV are computed again from Brix and SG. Small differences to your table come from other
  [formulas](12-how-values-are-computed.md).
- **Something wrong?** *Take the import back.* This works for the last 30 imports; what you have changed or used since stays.

## Sensors from Home Assistant

Every temperature sensor Home Assistant knows can take the place of a [tracker](../../tracker/README.md) or of the [fermenter's](../fermenter.md) sensors.

![Home Assistant as a data source: connection, trackers, koji](img/conn_ha.png)

1. *Home Assistant as a data source*: address and *long-lived access token*, **Test**.
2. **Load sensor list**, then choose:
   - **+ Tracker** for a tank: a name and the temperature sensor.
   - **Koji** for a koji box: core, chamber, humidity.
3. Tick *Read from Home Assistant*, **Save**.

- **Tank:** in the batch *Moromi → ⋯ → Batch settings → From tracker*. Offset and alarm on the page *Tracker*.
- **Koji:** **● Record** at the beginning of the koji, **■ Stop recording** at the end. During this time the values of your own fermenter are not stored.
- **Forgot to start?** **History …** fetches the values afterwards; Home Assistant usually keeps 10 days.
- **It only reads.** The dashboard switches nothing in Home Assistant.

## Sending values to other systems

> **Not tested** with real installations yet. If it works for you, or does not: please
> [tell us](https://github.com/hobblefuzz/FermentiMcFermentiFace/issues).

![Integrations: MQTT, InfluxDB, Grafana, Prometheus, calendar](img/conn_other.png)

| System | What you get | What to do |
|---|---|---|
| **Home Assistant over MQTT** | fermenter, trackers and running batches as devices, for own displays and automations | broker address, user, password; *Home Assistant discovery* stays ticked |
| **InfluxDB** | all measured values over years | address and access; **Send history …** once for the past |
| **Grafana** | a ready dashboard | plugin *Infinity*, then import the file |
| **Prometheus** | present values | copy the lines into its configuration |

All values and topics: [integrations in detail](../../dashboard/README.md#integrations-untested).

## Tokens and API

A **token** is a password for a program. *Accounts & access → API tokens*:

- One token for each program, with a name that tells which. Then each can be deleted on its own.
- As few rights as possible. A token can never do more than its account, and it cannot manage accounts.
- *Last used* shows which ones are no longer needed.

What the pages can do, a program can do as well. **API description** on the same card lists all endpoints of your dashboard. Example:

```bash
curl -H "Authorization: Bearer fmc_…" http://192.168.1.50:8080/api/batches
```

Own sensors without a token: [protocol of the tracker](../../PROTOCOL.md#tracker).
