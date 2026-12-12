# Court Weather

Pick the outdoor court slot in Singapore least likely to be rained out (or too hot), 12-14 days before you play.
ActiveSG slots open 12-14 days ahead; NEA forecasts reach only 4 days. Climatology from 5-min station rainfall (Dec 2016 → now) fills the gap.

## Plan

| # | Milestone | Done when |
|---|---|---|
| M0 | Smoke test | `cw fetch rainfall --date 2026-12-01` writes Parquet + station list |
| M1 | Rain history | Rain 2016-12 → yesterday in Parquet, row counts + gaps per year |
| M2 | Signal check | Island-wide month × hour rain-out heatmap + crude backtest vs "always 19:00" |
| M3 | Courts | `config/courts.yaml` (≥10 courts) + court → station map |
| M4 | Backtest | `reports/backtest.md`: rain-outs avoided, Brier/BSS, per season |
| M5 | Slot page | Static page on Vercel reading precomputed JSON |
| M6 | Ledger | Weekly forward-test predictions committed + scored by GitHub Actions |

M2 comes before courts on purpose: if month × hour rain-out rates are flat, the product has no edge and nothing downstream matters.

## Architecture

```
data.gov.sg ──> cw fetch ──> data/raw/*.parquet ──> cw build (DuckDB SQL) ──> court_hour.parquet
                                                                                │
                                       model + backtest <───────────────────────┘
                                         │            │
                               site/*.json (Vercel)   ledger/*.jsonl (git)
```

- Python 3.12 + uv. Deps: `httpx`, `duckdb`. CLI via `argparse`. Add more only when needed.
- Storage: local Parquet, queried with DuckDB. No server; the site is static JSON + one page.

## Data (verified 2026-12-13)

- Real-time rainfall: `GET https://api-open.data.gov.sg/v2/real-time/api/rainfall?date=YYYY-MM-DD`. 88 stations, 5-min readings, 25 readings per page, follow `paginationToken`.
- History: collection `2279` "Historical Rainfall across Singapore", 9 yearly CSVs covering 2016-12-02 → 2024-12-31. 2025 → now comes from the real-time API by date.
- Licence: Singapore Open Data Licence. Contains information from data.gov.sg.

## Usage

```sh
cp .env.example .env                 # DGS_API_KEY optional (higher rate limits)
uv run --env-file .env cw fetch rainfall --date 2026-12-01
uv run python tests/test_dgs.py
```

Writes `data/raw/rainfall/date=YYYY-MM-DD/data.parquet` (station_id, ts in naive SGT, rain_mm) and
`data/raw/stations/date=YYYY-MM-DD/data.parquet` (station_id, name, lat, lon). Re-running a date overwrites it.
One day = 13 pages, about 18 s without a key.
