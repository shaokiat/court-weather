import argparse
import csv
import tempfile
from pathlib import Path

import duckdb

from cw import dgs

RAW = Path("data/raw")


def fetch_rainfall(date: str) -> None:
    with dgs.client() as c:
        stations, readings = dgs.realtime_day(c, "rainfall", date)
    rows = dgs.flatten(readings)
    if not rows:
        raise SystemExit(f"no rainfall readings for {date}")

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
    print(f"{date}: {len(rows)} readings, {len(stations)} stations, {n_ts}/288 timestamps -> {out}")


def main() -> None:
    p = argparse.ArgumentParser(prog="cw")
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch").add_subparsers(dest="what", required=True)
    f.add_parser("rainfall").add_argument("--date", required=True, help="YYYY-MM-DD (SGT)")
    a = p.parse_args()
    if a.cmd == "fetch" and a.what == "rainfall":
        fetch_rainfall(a.date)


if __name__ == "__main__":
    main()
