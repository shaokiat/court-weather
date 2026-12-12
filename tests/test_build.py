"""Rain-out flag + station fallback on a synthetic series. Run: uv run python tests/test_build.py"""
import os
import tempfile
from pathlib import Path

import duckdb

from cw import build

os.chdir(tempfile.mkdtemp())
Path("config").mkdir()
Path("config/courts.csv").write_text("court_id,name,lat,lon,sports,verified\nc1,Court,1.35,103.80,,no\n")
Path("data/raw/rainfall_history").mkdir(parents=True)

rows = []
for i in range(12):  # 07:00 slot: history stamps 07:04:59 .. 07:59:59; 6 of 12 wet = 30 min -> rained out
    rows.append(("S1", f"2024-01-01 07:{i * 5 + 4:02d}:59", 0.2 if i < 6 else 0.0))
for i in range(12):  # 08:00 slot: 5 wet = 25 min -> playable; far station S2 pours but S1 is within 3 km
    rows.append(("S1", f"2024-01-01 08:{i * 5 + 4:02d}:59", 1.0 if i < 5 else 0.0))
    rows.append(("S2", f"2024-01-01 08:{i * 5 + 4:02d}:59", 5.0))
for i in range(12):  # 09:00 slot: S1 has only 9 readings (< 80%) -> fall back to S2 (~5.6 km), which pours
    if i < 9:
        rows.append(("S1", f"2024-01-01 09:{i * 5 + 4:02d}:59", 0.0))
    rows.append(("S2", f"2024-01-01 09:{i * 5 + 4:02d}:59", 5.0))
duckdb.sql("CREATE TABLE r (station_id VARCHAR, ts TIMESTAMP, rain_mm DOUBLE)")
duckdb.executemany("INSERT INTO r VALUES (?, ?, ?)", rows)
duckdb.sql("""COPY (SELECT r.*, station_id AS name, CASE station_id WHEN 'S1' THEN 1.351 ELSE 1.40 END AS lat,
                    103.80 AS lon FROM r) TO 'data/raw/rainfall_history/2024.parquet' (FORMAT parquet)""")

build.build_rain()
got = duckdb.sql("SELECT hour(hour_ts), round(wet_min), rain_out, n_stations, nearest_km > 3 FROM 'data/clean/court_hour.parquet' ORDER BY 1").fetchall()
assert got == [(7, 30, 1, 1, False), (8, 25, 0, 1, False), (9, 60, 1, 1, True)], got
print("ok")

# NOAA table: 90 F / 70% RH -> 106 F (41.1 C); 25 C / 50% stays near air temp (simple formula)
con = duckdb.connect()
con.sql(build.HEAT_INDEX_SQL)
hi = con.sql("SELECT heat_index_c(32.22, 70), heat_index_c(25, 50)").fetchall()[0]
assert abs(hi[0] - 41.1) < 0.5 and abs(hi[1] - 24.9) < 0.6, hi
print("heat ok")
