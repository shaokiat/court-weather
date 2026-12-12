"""data.gov.sg client: real-time API by date, with pagination and 429 backoff."""
import os
import time

import httpx

BASE = "https://api-open.data.gov.sg/v2/real-time/api"


def client() -> httpx.Client:
    key = os.environ.get("DGS_API_KEY")
    return httpx.Client(timeout=30, headers={"x-api-key": key} if key else {})


def get(c: httpx.Client, url: str, params: dict, tries: int = 6) -> dict:
    for i in range(tries):
        r = c.get(url, params=params)
        if r.status_code == 429 or r.status_code >= 500:
            time.sleep(2**i)  # 1,2,4,8,16,32s; rate limits are per 10 s window
            continue
        r.raise_for_status()
        body = r.json()
        if body.get("code") != 0:
            raise RuntimeError(f"{url} {params}: {body.get('errorMsg')}")
        return body["data"]
    raise RuntimeError(f"{url} {params}: gave up after {tries} tries")


def realtime_day(c: httpx.Client, name: str, date: str) -> tuple[dict, list]:
    """All readings for one SGT day. Returns ({station_id: station}, readings)."""
    stations, readings, token = {}, [], None
    while True:
        params = {"date": date} | ({"paginationToken": token} if token else {})
        d = get(c, f"{BASE}/{name}", params)
        stations |= {s["id"]: s for s in d["stations"]}
        readings += d["readings"]
        token = d.get("paginationToken")
        if not token:
            return stations, readings


def flatten(readings: list) -> list[tuple[str, str, float | None]]:
    """-> (station_id, naive SGT timestamp, value), deduped on (station, ts)."""
    rows = {}
    for r in readings:
        ts = r["timestamp"]
        assert ts.endswith("+08:00"), ts  # we store naive SGT
        for x in r["data"]:
            rows[(x["stationId"], ts[:19])] = x["value"]
    return [(s, t, v) for (s, t), v in sorted(rows.items())]
