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

### Claude Code

```bash
claude mcp add garmin --scope user -e GARMIN_PERSONAL_API_KEY=your-key -- uv run --directory /path/to/GarminDataBridge server/main.py
```

### Claude Desktop as an extension (.mcpb) [Recommended]

Build the extension yourself, on the machine that will run it (after `uv sync`; needs [Node.js](https://nodejs.org/) for `npx`):

```bash
uv run scripts/build.py      # validates and packs garmin-data-bridge.mcpb
```
Then go to your Claude Deskop app, navigate to settings → Desktop app → Extensions (at the end of the list). <br>
Then drag `garmin-data-bridge.mcpb` onto Claude Desktop and paste your key. Claude Desktop keeps the key in your OS keychain. Donot forget to enable the extension after installation.

The `.mcpb` is a small launcher (about 30 KB): it holds no dependencies and starts this clone's `.venv` Python on this clone's `server/main.py`, using absolute paths written in at build time. <br>

If you move or delete the repository clone or its `.venv`, the extension stops working: rebuild and reinstall it.

## Demo
After the installation is complete, you can ask questions to the claude and it is going to respond as per the data from your garmin account.

![Claude answering "how many half marathons have I run so far?" with a chart of every logged run, the three half-marathon-distance runs highlighted, and a table of their dates, places, times and paces](demo.png)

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
