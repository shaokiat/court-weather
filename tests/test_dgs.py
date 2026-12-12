"""Run: uv run python tests/test_dgs.py"""
import httpx

from cw import dgs

PAGES = {
    None: {"stations": [{"id": "S1"}], "readings": [
        {"timestamp": "2026-12-01T23:55:00+08:00", "data": [{"stationId": "S1", "value": 0.2}]}], "paginationToken": "p2"},
    "p2": {"stations": [{"id": "S2"}], "readings": [
        {"timestamp": "2026-12-01T23:55:00+08:00", "data": [{"stationId": "S1", "value": 0.2}, {"stationId": "S2", "value": 0}]},
        {"timestamp": "2026-12-01T00:00:00+08:00", "data": [{"stationId": "S2", "value": 1.0}]}]},
}
calls = []


def handler(req: httpx.Request) -> httpx.Response:
    calls.append(req)
    if len(calls) == 1:
        return httpx.Response(429)
    return httpx.Response(200, json={"code": 0, "data": PAGES[req.url.params.get("paginationToken")]})


dgs.time.sleep = lambda s: None
with httpx.Client(transport=httpx.MockTransport(handler)) as c:
    stations, readings = dgs.realtime_day(c, "rainfall", "2026-12-01")

assert len(calls) == 3  # 429 retried, then two pages
assert set(stations) == {"S1", "S2"}
assert dgs.flatten(readings) == [
    ("S1", "2026-12-01T23:55:00", 0.2),  # duplicate across pages collapsed
    ("S2", "2026-12-01T00:00:00", 1.0),
    ("S2", "2026-12-01T23:55:00", 0),
]
print("ok")
