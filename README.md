# Garmin Data Bridge – Claude Desktop extension (Python)

Lets Claude read **your own** Garmin Connect data (sleep, HRV, heart rate, activities and more) through Garmin's official [Personal API](https://developer.garmin.com/gc-developer-program/personal/personal-faq/). No Garmin password, no scraping. Unofficial: not affiliated with or endorsed by Garmin. Not medical advice.

## Get a key

In Garmin Connect on the web: **Settings → Personal API Key → Create Key**. Copy it straight away; Garmin shows it only once.

## Set up

Requires [uv](https://docs.astral.sh/uv/getting-started/installation/) and Python 3.10+ (uv can install Python for you).

```bash
git clone https://github.com/gauravparajuli/GarminDataBridge.git
cd GarminDataBridge
uv sync                 # creates .venv and installs the locked dependencies from uv.lock
```

## Run it

```bash
GARMIN_PERSONAL_API_KEY=your-key uv run server/main.py      # MCP over stdio
```

On Windows PowerShell:

```powershell
$env:GARMIN_PERSONAL_API_KEY = "your-key"; uv run server/main.py
```

### Claude Code

```bash
claude mcp add garmin -e GARMIN_PERSONAL_API_KEY=your-key -- uv run --directory /path/to/GarminDataBridge server/main.py
```

### Claude Desktop without packing

Add this to `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "garmin": {
      "command": "uv",
      "args": ["run", "--directory", "C:/path/to/GarminDataBridge", "server/main.py"],
      "env": { "GARMIN_PERSONAL_API_KEY": "your-key" }
    }
  }
}
```

### Claude Desktop as an extension (.mcpb)

Build the extension yourself, on the machine that will run it (after `uv sync`; needs [Node.js](https://nodejs.org/) for `npx`):

```bash
uv run scripts/build.py      # validates and packs garmin-data-bridge.mcpb
```

Then drag `garmin-data-bridge.mcpb` onto Claude Desktop and paste your key. Claude Desktop keeps the key in your OS keychain.

The `.mcpb` is a small launcher (about 30 KB): it holds no dependencies and starts this clone's `.venv` Python on this clone's `server/main.py`, using absolute paths written in at build time. So:

- `git pull` and `uv sync` update the extension; no rebuild needed (restart Claude Desktop to pick up changes).
- If you move or delete the clone or its `.venv`, the extension stops working: rebuild and reinstall it.

## Tools (21)

`check_connection`, `get_sleep`, `get_sleep_range`, `get_hrv`, `get_hrv_range`, `get_daily_summaries`, `get_heart_rate`, `get_spo2`, `get_body_battery`, `get_stress`, `get_steps`, `search_activities`, `get_activity`, `get_activity_workouts`, `get_weight`, `get_fitness_age`, `get_hydration`, `get_food_log`, `get_heart_rate_zones`, `get_menstrual_cycle`, `get_endpoint` (advanced, read-only GET of any other Personal API endpoint).

Long per-sample timelines (minute-level heart rate, sleep stages, stress) are summarised by default; tools that return them accept `detail: true`.

**Not available in Garmin's Personal API:** training readiness, training status, training load, VO2max, badges, gear. Read-only: it can't create or send workouts.

## Privacy

Nothing is stored on disk. The key is sent only to Garmin (`personal.connectapi.garmin.com`) to get a temporary access token, which is kept in memory and expires within 24 hours.

## Test

```bash
uv run --extra dev pytest        # or: uv run tests/test_e2e.py
```

Starts a local mock of the Garmin API and drives the server over stdio with an MCP client (token refresh on 401, sample compaction, range limits, 204/404 handling, bad keys, path validation). `GARMIN_PERSONAL_API_BASE` overrides the API host (used only by the test).

## License

[MIT](LICENSE)
