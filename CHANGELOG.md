# Changelog

Version numbers: `MAJOR.MINOR.PATCH`, before a release with `-beta.N` ([semver.org](https://semver.org)).
Dashboard and desktop app share one number; it is shown at the bottom of the System page.

## 0.9.0-beta.2 (2026-12-23)

- **Manual** complete: water, inventory with costs and trace, laboratory, all formulas with their sources, yeast, people and
  backup, connections. The guide of the tracker is reworked, the protocol of the devices is in English.
- **Fixed**: some fields and buttons had no style: the rights under *Users*, the file button of *Restore*, the phases of a
  pasteurisation, the choice of the currency.

Known limits: as in 0.9.0-beta.1, except for the manual.

## 0.9.0-beta.1 (2026-12-23)

First version, for testing.

- **Fermenter controller** (ESP32): target-temperature control, humidity, profiles that run on the device, LCD menu.
- **Dashboard**: fermenter charts and profiles, batches from the plan to the bottle, measurements and forecast, water,
  inventory with costs and trace, titration, pasteurisation, analysis over several batches, sakes and tastings,
  accounts with roles, change log, backup, REST API, MCP, Home Assistant.
- **Own spreadsheets**: Claude (over MCP) brings recipes, batches with their history, inventory and tasting notes into the
  dashboard: guide, check without writing, import, and back again if something is wrong.
- **Desktop app** for Windows, macOS and Linux (not signed).
- **Several people at once**: a form that was opened before somebody else's change asks before it replaces that change.
- **Manual** (`docs/manual/`): quick tour, first batch, from the recipe to the bottle, tasting, glossary, troubleshooting.

Known limits: the app packages are not signed; the MQTT, InfluxDB, Prometheus and Grafana connections are not tested against
real installations; battery operation of the tracker is not solved; manual chapters 9–15 are still missing.
