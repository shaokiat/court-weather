"""Fetch raw data from data.gov.sg into data/raw."""
import csv
import datetime as dt
import tempfile
from pathlib import Path

import duckdb

from cw import dgs

RAW = Path("data/raw")

# Yearly CSV files per variable: collections 2279 (rainfall), 2246 (air temp), 2278 (relative humidity)
HISTORY = {
    "rainfall": {
        2016: "d_79a6f0fb898996d415b207bb26ed0fa6", 2017: "d_1990a5a1aeaf3dd243cf4dae294a61c4",
        2018: "d_024fb501ce7092b71bb713eaf54fa7eb", 2019: "d_61995f092320e7155b7528050880b502",
        2020: "d_9e7de44094f876f6804b8b5bcee45c81", 2021: "d_3b41598f74f1f11fc3430348fea51af5",
        2022: "d_42d64cc6c176ace1c52fbb40b9ede302", 2023: "d_f864cc30d58b467db83659ad17c737bf",
        2024: "d_a0b69d3e02576a1fd0ab673e71f83507",
    },
    "temp": {
        2017: "d_320fc57e7871bd0cd7a713f0f6f2f89e", 2018: "d_ef585339f3f57862d6cf13edd5a628c1",
        2019: "d_6a384c5f4d719f33619563b27091b8fb", 2020: "d_10d453bc02d1a41daf6373b96b1929e4",
        2021: "d_557fbb859f12a8af29ef4e1375288165", 2022: "d_6fd47a46bd59c5cb70d9561b404d0a64",
        2023: "d_370bbfc65de96ad93eaefa182135d1c0", 2024: "d_910c81fce47f38574015b3882ac59254",
    },
    "rh": {
        2017: "d_0e0e47c0657e4fe3fddae3b9e516ba74", 2018: "d_dda4e2961282fe15a2a03209f8c60466",
        2019: "d_df0a643cabbe0ad9420ce8e2cf0e7ec2", 2020: "d_15f4385609fa3aa8f5812872586cbb80",
        2021: "d_b30e532f095592dfa8fef924c2325b38", 2022: "d_6ecc4ed07e7dcc024c22e548aa1e86f6",
        2023: "d_d6fb7c8f42cacf73af76d17518c39f24", 2024: "d_7916c4c0cbe0dfaadaeac4b56d732a2a",
    },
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


def fetch_history(var: str, year: int) -> None:
    """Yearly CSV -> data/raw/<var>_history/YYYY.parquet, all timestamps naive SGT.

    rainfall: raw 5-min readings (ts, rain_mm), unrounded.
    temp, rh: 1-min readings averaged per station-hour (hour_ts, value, n) to keep it small.
    """
    out = RAW / f"{var}_history" / f"{year}.parquet"
    if out.exists():
        print(f"{var} {year}: {out} exists, skipping")
        return
    out.parent.mkdir(parents=True, exist_ok=True)
    csv_path = out.with_suffix(".csv")
    if not csv_path.exists():
        with dgs.client() as c:
            dgs.download_dataset(c, HISTORY[var][year], csv_path)
    ts = "strptime(left(timestamp, 19), '%Y-%m-%dT%H:%M:%S')"
    if var == "rainfall":
        sql = f"""SELECT station_id, station_name AS name, location_latitude::DOUBLE AS lat,
                         location_longitude::DOUBLE AS lon, {ts} AS ts, reading_value::DOUBLE AS rain_mm
                  FROM read_csv('{csv_path}', all_varchar=true)"""
    else:
        sql = f"""SELECT station_id, any_value(station_name) AS name, any_value(location_latitude::DOUBLE) AS lat,
                         any_value(location_longitude::DOUBLE) AS lon, date_trunc('hour', {ts}) AS hour_ts,
                         avg(reading_value::DOUBLE) AS value, count(*) AS n
                  FROM read_csv('{csv_path}', all_varchar=true) GROUP BY station_id, hour_ts"""
    duckdb.sql(f"COPY ({sql}) TO '{out}' (FORMAT parquet)")
    n = duckdb.sql(f"SELECT count(*) FROM '{out}'").fetchall()[0][0]
    csv_path.unlink()
    print(f"{var} {year}: {n} rows -> {out}", flush=True)
