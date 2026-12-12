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

## Status

Live: **https://court-weather.vercel.app**

Backtest 2021-2026 ([reports/backtest.md](reports/backtest.md)): picking the 2 lowest-odds weekend hours got rained out
0.92% of the time vs 1.43% for always booking 19:00, the best fixed habit (35.7% fewer, PASS). Brier skill vs monthly
climatology is only +0.005: the edge comes from the hour-of-day pattern, and rain-outs are rare (~2.7% of daytime hours).

Heat: each hour is flagged hot when the heat index (NOAA formula on hourly temperature + RH at the nearest of ~16
stations) is >= 33 C. The page shows the share of days that happened, 2017-2024. Heat odds are static climatology; the
daily job updates rain only.

## Usage

```sh
cp .env.example .env                                   # DGS_API_KEY optional, much faster with one
uv run cw fetch history rainfall                       # 2016-2024 yearly CSVs -> data/raw/rainfall_history/
uv run cw fetch history temp && uv run cw fetch history rh   # 2017-2024, averaged per station-hour
uv run --env-file .env cw fetch rainfall --from 2025-01-01   # real-time API by day, resumable
uv run cw build                                        # -> data/clean/station_hour, court_hour, court_heat
uv run cw backtest                                     # -> reports/backtest.md + site/data.json
uv run cw ledger write | score                         # forward test (ledger/, reports/ledger.md)
uv run python tests/test_dgs.py && uv run python tests/test_build.py
```

`.github/workflows/daily.yml` runs `cw daily` at 02:00 SGT: fetches new days, updates the odds in `site/data.json`,
writes the ledger on Mondays, scores it, and commits. Vercel redeploys `site/` on push. Add a `DGS_API_KEY` repo secret.

Courts: `config/courts.csv`, seeded from SportSG Sport Facilities (venue points). `verified=no` means outdoor courts
and sports at that venue are not yet checked by hand.
