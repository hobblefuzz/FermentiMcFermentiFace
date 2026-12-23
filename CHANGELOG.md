# Changelog

Version numbers: `MAJOR.MINOR.PATCH`, before a release with `-beta.N` ([semver.org](https://semver.org)).
Dashboard and desktop app share one number; it is shown at the bottom of the System page.

## 0.9.0-beta.1 (not released yet)

First published version, for testing.

- **Fermenter controller** (ESP32): target-temperature control, humidity, profiles that run on the device, LCD menu.
- **Dashboard**: fermenter charts and profiles, batches from the plan to the bottle, measurements and forecast, water,
  inventory with costs and trace, titration, pasteurisation, analysis over several batches, sakes and tastings,
  accounts with roles, change log, backup, REST API, MCP, Home Assistant.
- **Own spreadsheets**: Claude (over MCP) brings recipes, batches with their history, inventory and tasting notes into the
  dashboard: guide, check without writing, import, and back again if something is wrong.
- **Desktop app** for Windows, macOS and Linux (not signed).
- **Several people at once**: a form that was opened before somebody else's change asks before it replaces that change.
