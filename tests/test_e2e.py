"""End-to-end test: runs server/main.py over stdio against a local mock of the Garmin API.
"""

import asyncio
import base64
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from mcp import Client, StdioServerParameters

ROOT = Path(__file__).resolve().parent.parent
SERVER = ROOT / "server" / "main.py"


def b64(o) -> str:
    return base64.urlsafe_b64encode(json.dumps(o).encode()).rstrip(b"=").decode()


JWT = f"{b64({'alg': 'none'})}.{b64({'exp': int(time.time()) + 86400})}.sig"
state = {"token_calls": 0, "fail_next_data": True}
seen: list[str] = []


class Mock(BaseHTTPRequestHandler):
    def log_message(self, *a):  # keep test output quiet
        pass

    def send(self, code, body=None):
        self.send_response(code)
        self.send_header("content-type", "application/json")
        payload = b"" if body is None else json.dumps(body).encode()
        self.send_header("content-length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def handle_any(self):
        url = self.path
        seen.append(f"{self.command} {url}")
        auth = self.headers.get("authorization")
        if self.headers.get("accept") == "application/json":
            return self.send(406, {"error": "Not Acceptable"})
        if url.startswith("/personalapitoken-service"):
            state["token_calls"] += 1
            if auth != "ApiKey good-key":
                return self.send(401, {"error": "bad key"})
            return self.send(200, {"access_token": JWT, "token_type": "Bearer", "expires_in": 86400})
        if auth != f"Bearer {JWT}":
            return self.send(401, {})
        if url.startswith("/userprofile-service") and state["fail_next_data"]:
            state["fail_next_data"] = False  # simulate revoked token -> retry
            return self.send(401, {})
        if url.startswith("/sleep-service/sleep/dailySleep?"):
            return self.send(200, {
                "dailySleepDTO": {"sleepTimeSeconds": 27000, "averageRespirationValue": 14.2, "restingHeartRate": 48},
                "sleepLevels": [{"startGMT": i, "endGMT": i + 1, "activityLevel": 1} for i in range(200)],
            })
        if url.startswith("/usersummary-service/v2/dailysummaries"):
            return self.send(200, [
                {"calendarDate": f"d{i}", "restingHeartRate": 50, "totalSteps": 9000, "a": 1, "b": 2, "c": 3}
                for i in range(40)
            ])
        if url.startswith("/hrv-service/hrv/2026"):
            return self.send(404, {})
        if url.startswith("/userprofile-service"):
            return self.send(200, {"measurementSystem": "metric", "timeZone": "Europe/Brussels"})
        if url.startswith("/activitylist-service"):
            return self.send(200, [{"activityId": 1, "activityName": "Run", "distance": 10000}])
        self.send(204)

    do_GET = do_POST = handle_any


def client_for(key: str, base: str) -> Client:
    env = {**os.environ, "GARMIN_PERSONAL_API_KEY": key, "GARMIN_PERSONAL_API_BASE": base}
    return Client(StdioServerParameters(command=sys.executable, args=[str(SERVER)], env=env))


async def text_of(c: Client, name: str, args=None) -> str:
    r = await c.call_tool(name, args or {})
    return ("ERROR: " if r.is_error else "") + r.content[0].text


async def run_checks(base: str) -> None:
    async with client_for("good-key", base) as c:
        tools = (await c.list_tools()).tools
        print("tools:", len(tools), ", ".join(t.name for t in tools))
        assert len(tools) == 21
        assert all(t.annotations and t.annotations.read_only_hint for t in tools)

        out = await text_of(c, "check_connection")
        print("\ncheck_connection (401 then retry):", " ".join(out.split()))
        assert '"status": "connected"' in out and "Europe/Brussels" in out

        sleep = await text_of(c, "get_sleep", {"date": "2026-10-22"})
        print("\nget_sleep compact:", " ".join(sleep.split())[:300])
        assert "200 samples omitted" in sleep
        detailed = await text_of(c, "get_sleep", {"date": "2026-10-22", "detail": True})
        print("get_sleep detail length:", len(detailed))
        assert "omitted" not in detailed and len(detailed) > len(sleep)

        ds = json.loads(await text_of(c, "get_daily_summaries", {"start_date": "2026-09-01", "end_date": "2026-10-10"}))
        print("\ndaily summaries kept all days:", len(ds))
        assert len(ds) == 40

        hrv = await text_of(c, "get_hrv", {"date": "2026-10-22"})
        print("hrv 404:", hrv)
        assert hrv.startswith("ERROR: Garmin returned 'not found'")

        stress = await text_of(c, "get_stress", {"start_date": "2026-08-01", "end_date": "2026-10-01"})
        print("stress too long:", stress)
        assert "at most 28 days" in stress

        bad_date = await text_of(c, "get_sleep", {"date": "22/10/2026"})
        print("bad date:", bad_date[:120])
        assert bad_date.startswith("ERROR")

        zones = await text_of(c, "get_heart_rate_zones")
        print("204:", zones)
        assert zones == "No data returned by Garmin for this request."

        bad_path = await text_of(c, "get_endpoint", {"path": "https://evil.com/x"})
        print("bad path:", bad_path[:80])
        assert bad_path.startswith("ERROR")
        dots = await text_of(c, "get_endpoint", {"path": "/a/../b"})
        assert dots == "ERROR: Invalid path."

        acts = await text_of(c, "search_activities", {"limit": 5})
        assert '"activityId": 1' in acts

        print("token calls so far:", state["token_calls"])
        assert state["token_calls"] == 2  # initial + forced refresh after the simulated 401

    async with client_for("wrong-key", base) as bad:
        wrong = await text_of(bad, "check_connection")
        print("\nwrong key:", wrong)
        assert "rejected the Personal API key" in wrong

    async with client_for("", base) as none:
        no_key = await text_of(none, "get_sleep")
        print("no key:", no_key[:60])
        assert "No Personal API key is configured" in no_key

    daily = next(s for s in seen if "dailysummaries" in s)
    print("\nrequests seen:", len(seen), daily)
    assert "startDate=2026-09-01" in daily and "endDate=2026-10-10" in daily


def test_end_to_end() -> None:
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Mock)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        asyncio.run(run_checks(f"http://127.0.0.1:{httpd.server_address[1]}"))
    finally:
        httpd.shutdown()


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    test_end_to_end()
    print("\nALL CHECKS PASSED")
