# Garmin Data Bridge – Claude Desktop extension (Python)

Lets Claude read **your own** Garmin Connect data (sleep, HRV, heart rate, activities and more) through Garmin's official [Personal API](https://developer.garmin.com/gc-developer-program/personal/personal-faq/). No Garmin password, no scraping. Unofficial: not affiliated with or endorsed by Garmin. Not medical advice.

## Get a key

In Garmin Connect on the web: **Settings → Personal API Key → Create Key**. Copy it straight away; Garmin shows it only once.

## Run it

Requires Python 3.10+.

```bash
pip install -r requirements.txt
GARMIN_PERSONAL_API_KEY=your-key python server/main.py      # MCP over stdio
```

### Claude Desktop as an extension (.mcpb)

```bash
python scripts/build.py      # vendors deps into server/lib, validates and packs garmin-personal-api.mcpb (needs npx)
```

Then drag `garmin-personal-api.mcpb` onto Claude Desktop and paste your key. The bundle runs the system `python` with `PYTHONPATH=server/lib`. The vendored deps include compiled wheels (pydantic-core), so build on the same OS, CPU architecture and Python minor version that will run it.

### Claude Desktop / Claude Code without packing

```json
{
  "mcpServers": {
    "garmin": {
      "command": "python",
      "args": ["C:/path/to/garminDatabridge/server/main.py"],
      "env": { "GARMIN_PERSONAL_API_KEY": "your-key" }
    }
  }
}
```

## Tools (21)

`check_connection`, `get_sleep`, `get_sleep_range`, `get_hrv`, `get_hrv_range`, `get_daily_summaries`, `get_heart_rate`, `get_spo2`, `get_body_battery`, `get_stress`, `get_steps`, `search_activities`, `get_activity`, `get_activity_workouts`, `get_weight`, `get_fitness_age`, `get_hydration`, `get_food_log`, `get_heart_rate_zones`, `get_menstrual_cycle`, `get_endpoint` (advanced, read-only GET of any other Personal API endpoint).

Long per-sample timelines (minute-level heart rate, sleep stages, stress) are summarised by default; tools that return them accept `detail: true`.

**Not available in Garmin's Personal API:** training readiness, training status, training load, VO2max, badges, gear. Read-only: it can't create or send workouts.

## Privacy

Nothing is stored on disk. The key is sent only to Garmin (`personal.connectapi.garmin.com`) to get a temporary access token, which is kept in memory and expires within 24 hours.

## Test

```bash
python tests/test_e2e.py     # or: pytest
```

Starts a local mock of the Garmin API and drives the server over stdio with an MCP client (token refresh on 401, sample compaction, range limits, 204/404 handling, bad keys, path validation). `GARMIN_PERSONAL_API_BASE` overrides the API host (used only by the test).

## License

[MIT](LICENSE)
