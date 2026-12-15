"""GarminDataBridge - Garmin Personal API extension for Claude Desktop (MCP Bundle).

Read-only bridge to Garmin's official Connect Personal API.
Port of https://github.com/wimva/garmin-personal-api-claude-extension

The key is supplied by Claude Desktop via the GARMIN_PERSONAL_API_KEY env var
(stored in the OS keychain because the manifest marks it "sensitive").
It never leaves this machine except to call Garmin.
"""

import asyncio
import base64
import inspect
import json
import logging
import os
import sys
import time
from datetime import date as Date, datetime, timezone
from typing import Annotated, Any

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.types import CallToolResult, TextContent, ToolAnnotations
from pydantic import Field

VERSION = "1.0.1"
BASE = (os.environ.get("GARMIN_PERSONAL_API_BASE") or "https://personal.connectapi.garmin.com").rstrip("/")
TOKEN_PATH = "/personalapitoken-service/personal-api/personal-api-key/token"
API_KEY = (os.environ.get("GARMIN_PERSONAL_API_KEY") or "").strip()
TIMEOUT_S = 30.0
MAX_OUTPUT_CHARS = 150_000
ARRAY_LIMIT = 30  # arrays longer than this are summarised unless detail=True


def log(*args: Any) -> None:
    # stdout is reserved for MCP
    print("[garmin-personal-api]", *args, file=sys.stderr, flush=True)


KEY_HELP = (
    "Create a new key in Garmin Connect on the web (Settings → Personal API Key), then in Claude Desktop open "
    "Settings → Extensions → Garmin Personal API → Configure, paste the new key and save."
)


class UserError(Exception):
    """An error whose message is safe and useful to show to the user as-is."""


# ---------------------------------------------------------------- auth

_token: str | None = None
_token_expires_at = 0.0  # epoch seconds
_token_lock = asyncio.Lock()
_client: httpx.AsyncClient | None = None


def _http() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(timeout=TIMEOUT_S)
    return _client


def jwt_expiry(jwt: str) -> float | None:
    try:
        part = jwt.split(".")[1]
        payload = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)).decode("utf-8"))
        exp = payload.get("exp")
        return float(exp) if isinstance(exp, (int, float)) and not isinstance(exp, bool) else None
    except Exception:
        return None


async def get_token(force: bool = False) -> str:
    global _token, _token_expires_at
    if not API_KEY:
        raise UserError("No Personal API key is configured. " + KEY_HELP)
    one_hour = 60 * 60

    async with _token_lock:
        if not force and _token and _token_expires_at - time.time() > one_hour:
            return _token

        # Only the Authorization header, like Garmin's documented curl example.
        # (Upstream v1.0.0 also sent "Accept: application/json" and got HTTP 406.)
        res = await _http().post(BASE + TOKEN_PATH, headers={"Authorization": f"ApiKey {API_KEY}"})
        text = res.text
        if res.status_code in (401, 403):
            raise UserError("Garmin rejected the Personal API key: it may have expired or been deleted. " + KEY_HELP)
        if not res.is_success:
            log("token request failed:", res.status_code, res.headers.get("content-type"), text[:500])
            raise UserError(
                f"Step 1 (getting an access token) failed with HTTP {res.status_code}. "
                f"Garmin said: {text[:300] or '(empty response)'}"
            )

        # Accept the token in whichever shape Garmin returns it.
        token: str | None = None
        expires_in: float | None = None
        try:
            body = json.loads(text)
            if isinstance(body, str):
                token = body
            elif isinstance(body, dict):
                token = body.get("access_token") or body.get("accessToken") or body.get("token")
                expires_in = body.get("expires_in") or body.get("expiresIn")
        except ValueError:
            token = text.strip()
        if not token or not isinstance(token, str):
            raise UserError("Garmin returned an unexpected token response.")

        expires_at = jwt_expiry(token)
        if expires_at is None:
            expires_at = time.time() + (float(expires_in) if expires_in else 23 * one_hour)
        _token, _token_expires_at = token, expires_at
        log("obtained access token, expires", datetime.fromtimestamp(expires_at, timezone.utc).isoformat())
        return token


# ---------------------------------------------------------------- http

STATUS_ERRORS = {
    401: "Garmin refused access. " + KEY_HELP,
    403: "Garmin refused access. " + KEY_HELP,
    404: "Garmin returned 'not found': this data isn't available through the Personal API, "
    "or there is no data for that day.",
    429: "Garmin is rate-limiting requests right now. Wait a few minutes and try again, "
    "or ask for a shorter date range.",
}

async def garmin_get(path: str, params: dict[str, Any] | None = None, *, retried: bool = False) -> Any:
    query = {k: str(v) for k, v in (params or {}).items() if v is not None and v != ""}

    token = await get_token()
    res = await _http().get(BASE + path, params=query, headers={"Authorization": f"Bearer {token}"})

    if res.status_code == 401 and not retried:
        log("401 on", path, "- refreshing token and retrying once")
        await get_token(force=True)
        return await garmin_get(path, params, retried=True)
    if res.status_code == 204:
        return None
    text = res.text
    if res.status_code in STATUS_ERRORS:
        raise UserError(STATUS_ERRORS[res.status_code])
    if res.status_code == 400:
        raise UserError(
            f"Garmin rejected the request (HTTP 400). Check the dates and range limits. Details: {text[:300]}"
        )
    if not res.is_success:
        log("data request failed:", path, res.status_code, res.headers.get("content-type"), text[:500])
        raise UserError(
            f"Step 2 (reading {path}) failed with HTTP {res.status_code}. "
            f"Garmin said: {text[:300] or '(empty response)'}"
        )
    if not text.strip():
        return None
    try:
        return json.loads(text)
    except ValueError:
        return text


# ---------------------------------------------------------------- output shaping

# Long per-minute/per-sample arrays (heart rate, sleep stages, stress and Body
# Battery timelines) can overwhelm a conversation. By default they are replaced
# by a short note. "Sample" arrays are long lists of numbers, numeric tuples or
# tiny records (<= 4 fields); lists of full records such as days or activities
# are always kept.


def compact(value: Any) -> Any:
    if isinstance(value, list):
        is_samples = len(value) > ARRAY_LIMIT and all(not isinstance(el, dict) or len(el) <= 4 for el in value[:50])
        if is_samples:
            return {
                "_omitted": f"{len(value)} samples omitted to keep the answer short; "
                "call again with detail=true to include them"
            }
        return [compact(v) for v in value]
    if isinstance(value, dict):
        return {k: compact(v) for k, v in value.items()}
    return value


def _text_result(text: str, is_error: bool = False) -> CallToolResult:
    return CallToolResult(content=[TextContent(type="text", text=text)], is_error=is_error)


def to_result(data: Any, detail: bool | None) -> CallToolResult:
    if data is None:
        return _text_result("No data returned by Garmin for this request.")
    shaped = data if detail else compact(data)
    text = shaped if isinstance(shaped, str) else json.dumps(shaped, indent=1, ensure_ascii=False)
    if len(text) > MAX_OUTPUT_CHARS:
        text = (
            text[:MAX_OUTPUT_CHARS]
            + f"\n…[truncated at {MAX_OUTPUT_CHARS} characters; use a shorter date range"
            + (" or detail=false" if detail else "")
            + "]"
        )
    return _text_result(text)


def to_error(err: BaseException) -> CallToolResult:
    if isinstance(err, UserError):
        return _text_result(str(err), is_error=True)
    log(repr(err))
    if isinstance(err, httpx.TimeoutException):
        return _text_result("Garmin didn't respond in time. Try again in a moment.", is_error=True)
    return _text_result(f"Unexpected error talking to Garmin: {err}", is_error=True)


# ---------------------------------------------------------------- dates


def today() -> str:
    return Date.today().isoformat()  # YYYY-MM-DD in local time


DATE_PATTERN = r"^\d{4}-\d{2}-\d{2}$"


def DateArg(what: str, when_omitted: str = "Defaults to today."):
    return Annotated[
        str | None,
        Field(pattern=DATE_PATTERN, description=f"{what} (YYYY-MM-DD, local date). {when_omitted}"),
    ]


DetailArg = Annotated[
    bool | None, Field(description="Include long per-sample arrays (minute-level data). Default false.")
]
ActivityId = Annotated[int, Field(gt=0, description="activityId from search_activities")]


def date_range(start: str | None, end: str | None, max_days: int | None = None) -> tuple[str, str]:
    e = end or today()
    s = start or e
    try:
        days = (Date.fromisoformat(e) - Date.fromisoformat(s)).days + 1
    except ValueError:
        raise UserError("Dates must be in YYYY-MM-DD format.") from None
    if days < 1:
        raise UserError("start_date must be on or before end_date.")
    if max_days and days > max_days:
        raise UserError(
            f"Garmin allows at most {max_days} days per request for this data. Split the range into smaller chunks."
        )
    return s, e


async def _or_none(coro) -> Any:
    try:
        return await coro
    except Exception:
        return None


# ---------------------------------------------------------------- server

mcp = MCPServer(
    name="garmin-personal-api",
    version=VERSION,
    instructions=(
        "Read-only access to the user's own Garmin Connect data via Garmin's official Personal API. "
        "Dates are YYYY-MM-DD in the user's local time. Prefer the *_range tools over many single-day calls. "
        "Sleep data is attributed to the morning the user woke up. Overnight respiration, resting heart rate and "
        "sleep stress usually appear inside the sleep response; resting heart rate also appears in daily summaries. "
        "This API cannot create, schedule or send workouts, and does not expose training readiness, training status, "
        "training load, VO2max, badges or gear. Say so plainly if asked. This is not medical advice."
    ),
)


def tool(name: str, title: str, description: str):
    """Register a read-only tool. The handler returns Garmin's data; errors become isError results.

    Long sample arrays are summarised unless the handler has a `detail` argument and it is true.
    """

    def decorator(handler):
        sig = inspect.signature(handler)

        async def wrapper(*args, **kwargs) -> CallToolResult:
            try:
                data = await handler(*args, **kwargs)
                return to_result(data, sig.bind(*args, **kwargs).arguments.get("detail"))
            except Exception as err:  # noqa: BLE001 - every failure is reported to the user
                return to_error(err)

        wrapper.__name__ = handler.__name__
        wrapper.__doc__ = handler.__doc__
        wrapper.__signature__ = sig.replace(return_annotation=CallToolResult)
        wrapper.__annotations__ = {**handler.__annotations__, "return": CallToolResult}
        mcp.add_tool(
            wrapper,
            name=name,
            title=title,
            description=description,
            annotations=ToolAnnotations(
                title=title,
                read_only_hint=True,
                destructive_hint=False,
                idempotent_hint=True,
                open_world_hint=True,
            ),
            structured_output=False,
        )
        return handler

    return decorator


@tool(
    "check_connection",
    "Check Garmin connection",
    "Verify the Personal API key works and return basic profile settings (units, time zone). "
    "Use this first if anything fails.",
)
async def check_connection():
    return {"status": "connected", "profile": await garmin_get("/userprofile-service/userprofile/settings")}


@tool(
    "get_sleep",
    "Sleep for one night",
    "Detailed sleep for one night: duration, stages, sleep score and feedback, and usually overnight respiration, "
    "resting heart rate, SpO2 and sleep stress. The date is the morning you woke up.",
)
async def get_sleep(date: DateArg("Wake-up date") = None, detail: DetailArg = None):
    return await garmin_get("/sleep-service/sleep/dailySleep", {"date": date or today()})


@tool(
    "get_sleep_range",
    "Sleep over several nights",
    "Sleep summaries for a range of nights (max 31 days). Good for trends and weekly reviews.",
)
async def get_sleep_range(
    start_date: DateArg("First wake-up date") = None,
    end_date: DateArg("Last wake-up date") = None,
    detail: DetailArg = None,
):
    s, e = date_range(start_date, end_date, 31)
    return await garmin_get("/sleep-service/sleep/dailySleepSummariesByDate", {"startDate": s, "endDate": e})


@tool(
    "get_hrv",
    "HRV for one night",
    "Overnight heart rate variability for one night: nightly average, 7-day average, baseline and HRV status.",
)
async def get_hrv(date: DateArg("Wake-up date") = None, detail: DetailArg = None):
    return await garmin_get(f"/hrv-service/hrv/{date or today()}")


@tool(
    "get_hrv_range",
    "HRV over several nights",
    "Daily HRV summaries for a date range. Use for HRV trends and baseline comparisons.",
)
async def get_hrv_range(start_date: DateArg("Start date") = None, end_date: DateArg("End date") = None):
    s, e = date_range(start_date, end_date)
    return await garmin_get(f"/hrv-service/hrv/daily/{s}/{e}")


@tool(
    "get_daily_summaries",
    "Daily summaries",
    "Per-day totals for a range (up to one year): resting heart rate, steps, calories, intensity minutes, stress, "
    "Body Battery, floors and more.",
)
async def get_daily_summaries(start_date: DateArg("Start date") = None, end_date: DateArg("End date") = None):
    s, e = date_range(start_date, end_date, 366)
    return await garmin_get("/usersummary-service/v2/dailysummaries", {"startDate": s, "endDate": e})


@tool(
    "get_heart_rate",
    "Heart rate for one day",
    "All-day heart rate for one day: resting, min, max, and (with detail=true) the full sample timeline.",
)
async def get_heart_rate(date: DateArg("Date") = None, detail: DetailArg = None):
    return await garmin_get("/wellness-service/wellness/dailyHeartRate", {"date": date or today()})


@tool(
    "get_spo2",
    "Blood oxygen (SpO2)",
    "Pulse Ox / SpO2 for one day, including sleep averages and altitude acclimation where available.",
)
async def get_spo2(date: DateArg("Date") = None, detail: DetailArg = None):
    return await garmin_get(f"/wellness-service/wellness/daily/spo2acclimation/{date or today()}")


@tool(
    "get_body_battery",
    "Body Battery",
    "Body Battery reports per day for a date range: charged, drained, highest and lowest values.",
)
async def get_body_battery(
    start_date: DateArg("Start date") = None, end_date: DateArg("End date") = None, detail: DetailArg = None
):
    s, e = date_range(start_date, end_date)
    return await garmin_get(
        "/wellness-service/wellness/bodyBattery/reports/daily", {"startDate": s, "endDate": e}
    )


@tool("get_stress", "Stress per day", "Daily stress levels for a date range (max 28 days).")
async def get_stress(start_date: DateArg("Start date") = None, end_date: DateArg("End date") = None):
    s, e = date_range(start_date, end_date, 28)
    return await garmin_get(f"/usersummary-service/stats/stress/daily/{s}/{e}")


@tool("get_steps", "Steps per day", "Daily step counts and step goals for a date range (max 28 days).")
async def get_steps(start_date: DateArg("Start date") = None, end_date: DateArg("End date") = None):
    s, e = date_range(start_date, end_date, 28)
    return await garmin_get(f"/usersummary-service/stats/steps/daily/{s}/{e}")


@tool(
    "search_activities",
    "Find activities",
    "List recorded activities (runs, rides, strength, etc.), newest first, with key stats. "
    "Use the returned activityId with get_activity.",
)
async def search_activities(
    start_date: DateArg("Only activities on or after this date", "Optional.") = None,
    end_date: DateArg("Only activities on or before this date", "Optional.") = None,
    activity_type: Annotated[
        str | None,
        Field(
            description="Garmin activity type key, e.g. running, cycling, strength_training, lap_swimming. Optional."
        ),
    ] = None,
    limit: Annotated[int, Field(ge=1, le=100, description="How many activities to return (1-100).")] = 20,
    start: Annotated[int, Field(ge=0, description="Offset for paging.")] = 0,
):
    return await garmin_get(
        "/activitylist-service/activities/search/activities",
        {"start": start, "limit": limit, "startDate": start_date, "endDate": end_date, "activityType": activity_type},
    )


@tool(
    "get_activity",
    "Activity details",
    "Full details for one activity: distance, pace/speed, heart rate, power, cadence, training effect, "
    "elevation and more.",
)
async def get_activity(activity_id: ActivityId, detail: DetailArg = None):
    return await garmin_get(f"/activity-service/activity/{activity_id}")


@tool(
    "get_activity_workouts",
    "Planned workout for an activity",
    "The structured workout (steps and targets) that was followed during an activity, if any.",
)
async def get_activity_workouts(activity_id: ActivityId):
    return await garmin_get(f"/activity-service/activity/{activity_id}/workouts")


@tool(
    "get_weight",
    "Weight and body composition",
    "Weight measurements (and body composition from a smart scale, if any) for a date range, "
    "plus active weight goals.",
)
async def get_weight(start_date: DateArg("Start date") = None, end_date: DateArg("End date") = None):
    s, e = date_range(start_date, end_date)
    measurements, goals = await asyncio.gather(
        garmin_get(f"/weight-service/weight/range/{s}/{e}", {"includeAll": "true"}),
        _or_none(garmin_get(f"/goal-service/goal/user/effective/weightgoal/{s}/{e}")),
    )
    return {"measurements": measurements, "goals": goals}


@tool("get_fitness_age", "Fitness age", "Garmin Fitness Age for a date, with the factors that drive it.")
async def get_fitness_age(date: DateArg("Date") = None):
    return await garmin_get(f"/fitnessage-service/fitnessage/v2/{date or today()}")


@tool("get_hydration", "Hydration", "Logged fluid intake per day for a date range.")
async def get_hydration(start_date: DateArg("Start date") = None, end_date: DateArg("End date") = None):
    s, e = date_range(start_date, end_date, 28)
    return await garmin_get(f"/usersummary-service/stats/hydration/daily/{s}/{e}")


@tool("get_food_log", "Food log", "Foods and meals logged in Garmin Connect for one day, with calories and macros.")
async def get_food_log(date: DateArg("Date") = None):
    return await garmin_get(f"/nutrition-service/food/logs/{date or today()}")


@tool("get_heart_rate_zones", "Heart rate zones", "The heart rate zone settings saved in Garmin Connect, per sport.")
async def get_heart_rate_zones():
    return await garmin_get("/biometric-service/heartRateZones/v2")


@tool(
    "get_menstrual_cycle",
    "Menstrual cycle",
    "Menstrual cycle summary and day view for a date, if cycle tracking is set up in Garmin Connect.",
)
async def get_menstrual_cycle(date: DateArg("Date") = None):
    d = date or today()
    summary, day = await asyncio.gather(
        garmin_get(f"/periodichealth-service/menstrualcycle/summary/{d}"),
        _or_none(garmin_get(f"/periodichealth-service/menstrualcycle/dayview/{d}", {"todayDate": today()})),
    )
    return {"summary": summary, "day": day}


@tool(
    "get_endpoint",
    "Other Personal API data (advanced)",
    "Advanced: read any other Personal API endpoint by path, e.g. "
    "/wellnessactivity-service/activity/summary/range/2026-10-01/2026-10-07. GET only. Use the dedicated tools first.",
)
async def get_endpoint(
    path: Annotated[
        str,
        Field(
            pattern=r"^/[A-Za-z0-9_\-./{}]+$",
            description="Endpoint path from Garmin's Personal API reference, starting with /",
        ),
    ],
    query: Annotated[dict[str, str] | None, Field(description="Optional query parameters")] = None,
    detail: DetailArg = None,
):
    if ".." in path or "//" in path:
        raise UserError("Invalid path.")
    return await garmin_get(path, query or {})


# ---------------------------------------------------------------- start


def main() -> None:
    logging.getLogger("httpx").setLevel(logging.WARNING)  # don't log every request URL
    log(f"v{VERSION} running" + ("" if API_KEY else " (no API key configured yet)"))
    mcp.run("stdio")


if __name__ == "__main__":
    main()
