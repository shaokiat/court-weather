"""Fetch raw data from data.gov.sg into data/raw."""
import csv
import datetime as dt
import tempfile
from pathlib import Path

import duckdb

from cw import dgs

RAW = Path("data/raw")

# Historical Rainfall across Singapore, collection 2279
RAIN_HISTORY = {
    2016: "d_79a6f0fb898996d415b207bb26ed0fa6",
    2017: "d_1990a5a1aeaf3dd243cf4dae294a61c4",
    2018: "d_024fb501ce7092b71bb713eaf54fa7eb",
    2019: "d_61995f092320e7155b7528050880b502",
    2020: "d_9e7de44094f876f6804b8b5bcee45c81",
    2021: "d_3b41598f74f1f11fc3430348fea51af5",
    2022: "d_42d64cc6c176ace1c52fbb40b9ede302",
    2023: "d_f864cc30d58b467db83659ad17c737bf",
    2024: "d_a0b69d3e02576a1fd0ab673e71f83507",
}


def fetch_rainfall(c, date: str) -> None:
    stations, readings = dgs.realtime_day(c, "rainfall", date)
    rows = dgs.flatten(readings)
    if not rows:
        print(f"{date}: no readings")
        return

    out = RAW / "rainfall" / f"date={date}"
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", suffix=".csv", newline="") as f:
        csv.writer(f).writerows(rows)
        f.flush()
        duckdb.sql(f"""
            COPY (SELECT column0 AS station_id, column1::TIMESTAMP AS ts, column2::DOUBLE AS rain_mm
                  FROM read_csv('{f.name}', header=false, all_varchar=true))
            TO '{out}/data.parquet' (FORMAT parquet)""")

    sout = RAW / "stations" / f"date={date}"
    sout.mkdir(parents=True, exist_ok=True)
    st = [(s["id"], s["name"], s["location"]["latitude"], s["location"]["longitude"]) for s in stations.values()]
    duckdb.sql("SELECT * FROM (VALUES " + ",".join(["(?,?,?,?)"] * len(st)) + ") t(station_id, name, lat, lon)",
               params=[v for row in st for v in row]).write_parquet(f"{sout}/data.parquet")

    n_ts = len({t for _, t, _ in rows})
    print(f"{date}: {len(rows)} readings, {len(stations)} stations, {n_ts}/288 timestamps", flush=True)


def fetch_rainfall_range(start: str, end: str) -> None:
    """Skips dates already fetched, so an interrupted backfill resumes. Use --date to refetch."""
    d, last = dt.date.fromisoformat(start), dt.date.fromisoformat(end)
    with dgs.client() as c:
        while d <= last:
            if not (RAW / "rainfall" / f"date={d}").exists():
                try:
                    fetch_rainfall(c, d.isoformat())
                except Exception as e:  # one bad day (API outage) shouldn't stop a multi-hour backfill
                    print(f"{d}: FAILED {e}", flush=True)
            d += dt.timedelta(days=1)


def fetch_rainfall_history(year: int) -> None:
    """Yearly CSV -> data/raw/rainfall_history/YYYY.parquet (raw readings, SGT, unrounded)."""
    out = RAW / "rainfall_history" / f"{year}.parquet"
    if out.exists():
        print(f"{year}: {out} exists, skipping")
        return
    out.parent.mkdir(parents=True, exist_ok=True)
    csv_path = out.with_suffix(".csv")
    if not csv_path.exists():
        with dgs.client() as c:
            dgs.download_dataset(c, RAIN_HISTORY[year], csv_path)
    duckdb.sql(f"""
        COPY (SELECT station_id, station_name AS name, location_latitude::DOUBLE AS lat,
                     location_longitude::DOUBLE AS lon,
                     strptime(left(timestamp, 19), '%Y-%m-%dT%H:%M:%S') AS ts,
                     reading_value::DOUBLE AS rain_mm
              FROM read_csv('{csv_path}', all_varchar=true))
        TO '{out}' (FORMAT parquet)""")
    n = duckdb.sql(f"SELECT count(*) FROM '{out}'").fetchall()[0][0]
    csv_path.unlink()
    print(f"{year}: {n} readings -> {out}", flush=True)
