"""data/raw -> data/clean: stations, station_hour, court_hour. Rules: see Obsidian methodology §1."""
from pathlib import Path

import duckdb

RAW, CLEAN = Path("data/raw"), Path("data/clean")
COURTS = "config/courts.csv"

WET_MM = 0.2          # a 5-min reading >= this (one 0.2 mm bucket tip) counts as 5 wet minutes
RAIN_OUT_MIN = 30     # wet minutes in a 1-h slot => rained out (> half the slot, the refund rule)
MIN_READINGS = 10     # of 12 per hour (80%) for a station-hour to count
RADIUS_KM = 3         # stations used per court; falls back to the nearest reporting station
FIRST_HOUR, LAST_HOUR = 7, 21  # slot start hours, ActiveSG 07:00-22:00


def _files(pattern: str) -> list[str]:
    return sorted(str(p) for p in Path().glob(pattern))


def build_rain() -> None:
    CLEAN.mkdir(parents=True, exist_ok=True)
    hist, rt = _files(f"{RAW}/rainfall_history/*.parquet"), _files(f"{RAW}/rainfall/*/*.parquet")
    parts = [f"SELECT station_id, ts, rain_mm FROM read_parquet({hist})"] if hist else []
    parts += [f"SELECT station_id, ts, rain_mm FROM read_parquet({rt})"] if rt else []
    if not parts:
        raise SystemExit("no raw rainfall; run cw fetch first")

    # History stamps end at :59 (08:04:59), real-time at :00; round both to 5 min.
    # A reading stamped 08:00 covers 07:55-08:00, so it belongs to the 07:00 slot.
    duckdb.sql(f"""
        COPY (
          WITH r AS (
            SELECT station_id, time_bucket(INTERVAL 5 MINUTE, ts + INTERVAL 150 SECOND) AS ts,
                   greatest(max(rain_mm), 0) AS rain_mm
            FROM ({' UNION ALL '.join(parts)}) WHERE rain_mm IS NOT NULL GROUP BY ALL)
          SELECT station_id, date_trunc('hour', ts - INTERVAL 5 MINUTE) AS hour_ts,
                 count(*) AS n, 5 * count_if(rain_mm >= {WET_MM}) AS wet_min, sum(rain_mm) AS rain_mm
          FROM r GROUP BY ALL
          HAVING hour(hour_ts) BETWEEN {FIRST_HOUR} AND {LAST_HOUR} AND n >= {MIN_READINGS}
          ORDER BY hour_ts, station_id)
        TO '{CLEAN}/station_hour.parquet' (FORMAT parquet)""")

    st = [f"SELECT station_id, name, lat, lon, ts FROM read_parquet({hist})"] if hist else []
    st += [f"SELECT station_id, name, lat, lon, date::TIMESTAMP FROM read_parquet({_files(f'{RAW}/stations/*/*.parquet')}, hive_partitioning=true)"] if rt else []
    duckdb.sql(f"""
        COPY (SELECT station_id, arg_max(name, ts) AS name, arg_max(lat, ts) AS lat, arg_max(lon, ts) AS lon,
                     min(ts)::DATE AS first_seen, max(ts)::DATE AS last_seen
              FROM ({' UNION ALL '.join(st)}) GROUP BY station_id ORDER BY station_id)
        TO '{CLEAN}/stations.parquet' (FORMAT parquet)""")
    build_court_hour()


def build_court_hour() -> None:
    """Per court x hour: inverse-distance-weighted wet minutes over reporting stations within
    RADIUS_KM; if none report, the nearest reporting station alone."""
    duckdb.sql(f"""
        COPY (
          WITH cs AS (
            SELECT c.court_id, s.station_id,
                   6371 * 2 * asin(sqrt(sin(radians(s.lat - c.lat) / 2) ^ 2
                     + cos(radians(c.lat)) * cos(radians(s.lat)) * sin(radians(s.lon - c.lon) / 2) ^ 2)) AS km
            FROM read_csv('{COURTS}') c, '{CLEAN}/stations.parquet' s),
          j AS (
            SELECT cs.court_id, sh.hour_ts, cs.km, sh.wet_min, sh.rain_mm,
                   min(cs.km) OVER (PARTITION BY cs.court_id, sh.hour_ts) AS nearest_km
            FROM cs JOIN '{CLEAN}/station_hour.parquet' sh USING (station_id)
            WHERE cs.km < 15)
          SELECT *, (wet_min >= {RAIN_OUT_MIN})::INT AS rain_out FROM (
            SELECT court_id, hour_ts,
                   sum(wet_min / greatest(km, 0.5) ^ 2) / sum(1 / greatest(km, 0.5) ^ 2) AS wet_min,
                   sum(rain_mm / greatest(km, 0.5) ^ 2) / sum(1 / greatest(km, 0.5) ^ 2) AS rain_mm,
                   count(*) AS n_stations, round(min(km), 2) AS nearest_km
            FROM j WHERE km <= greatest({RADIUS_KM}, nearest_km) GROUP BY ALL)
          ORDER BY hour_ts, court_id)
        TO '{CLEAN}/court_hour.parquet' (FORMAT parquet)""")
    print(duckdb.sql(f"""
        SELECT year(hour_ts) AS year, count(DISTINCT hour_ts::DATE) AS days, count(*) AS court_hours,
               round(avg(rain_out) * 100, 1) AS rain_out_pct, round(avg(nearest_km), 2) AS avg_nearest_km
        FROM '{CLEAN}/court_hour.parquet' GROUP BY 1 ORDER BY 1"""))
