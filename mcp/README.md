# MCP server — FermentiMcFermentiFace

`fermenter_mcp.py` connects an MCP client (Claude Desktop, Claude Code, …) to the dashboard.
One file, Python 3.9+, standard library only. Runs on the computer the client runs on and
talks to the dashboard over HTTP with an API token.

## Set-up

1. Dashboard → System → API & access → **+ New token** (`read` or `read + write`).
   The card then shows the lines below with the token filled in.
2. Save `fermenter_mcp.py` on the computer Claude runs on (link on the card, or from this folder).
3. Add it to the client:

**Claude Code**

```bash
claude mcp add fermenter -e FERMENTER_URL=http://<host>:8080 -e FERMENTER_TOKEN=fmc_… -- python3 /path/to/fermenter_mcp.py
```

**Claude Desktop** — Settings → Developer → Edit Config, `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "fermenter": {
      "command": "python3",
      "args": ["/path/to/fermenter_mcp.py"],
      "env": { "FERMENTER_URL": "http://<host>:8080", "FERMENTER_TOKEN": "fmc_…" }
    }
  }
}
```

| Variable | |
|---|---|
| `FERMENTER_URL` | dashboard address, default `http://localhost:8080` |
| `FERMENTER_TOKEN` | API token; without one only an unprotected dashboard can be read |
| `FERMENTER_READONLY` | `1`: reading tools only, whatever the token may do |

## Tools

Reading (every token):

| Tool | |
|---|---|
| `list_batches` | all batches: status, start, day |
| `batch_status` | moromi day, last measurement (Baumé, SMV, ABV), forecast, reference course, logged / open stages, warnings, next tasks |
| `batch_measurements` | measurements with computed values, notes (`last`: only the last *n*) |
| `batch_schedule` | tasks with dates (`include_done` for all) |
| `batch_plan` | stages with kakemai / koji / water, additions, yeast, targets, brewing water; logged vs. plan |
| `batch_costs` | cost lines, total, price per litre |
| `fermenter_status` | koji fermenter: temperatures, humidity, heater, fans, profile, setpoints |
| `tracker_status` | moromi trackers: latest reading; for one tracker min / max / mean and course over `hours` |
| `water_blend` | water calculator: best and cheapest blend for `volume_l` with the salts on hand |

Writing (only with a `read + write` token; otherwise not offered):

| Tool | |
|---|---|
| `add_measurement` | Brix, SG (or pycnometer weights), temperature, acidity, amino acidity → returns Baumé, SMV, ABV, warnings |
| `add_note` | a note in the batch log |
| `complete_task` | mark a schedule task done (id or part of its text) |
| `log_addition` | what went in at a stage: water ml, kakemai / koji g, rice lots, extras |

- `batch`: name, part of the name or id; empty = the only running batch
- `time`: local time `YYYY-MM-DD HH:MM`; empty = now
- Changes appear in the dashboard's audit log as `token:<token name>`

Transport: stdio, JSON-RPC 2.0, protocol versions 2025-06-18, 2025-03-26, 2024-11-05.
Tests: `dashboard/tests/test_auth.py` (runs the server as a subprocess against a test dashboard).
