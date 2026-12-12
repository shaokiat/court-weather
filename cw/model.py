"""Climatology model, backtest, bites, publish, ledger. Rules: see Obsidian methodology §3, §5-7."""
import datetime as dt
import json
from pathlib import Path

import duckdb

from cw.build import CLEAN, FIRST_HOUR, HOT_C, LAST_HOUR

PRIOR = 20             # beta-binomial prior strength (pseudo-hours) toward island month x hour rate
LEAD_DAYS = 14         # ActiveSG ballot opens 14 days ahead
MODEL = "clim-v1"
SITE = Path("site")
REPORTS = Path("reports")
LEDGER = Path("ledger")
COURT_HOUR = f"'{CLEAN}/court_hour.parquet'"

SEASON = """CASE WHEN m IN (12, 1, 2, 3) THEN 'NE monsoon (Dec-Mar)' WHEN m IN (4, 5) THEN 'Inter-monsoon 1 (Apr-May)'
            WHEN m BETWEEN 6 AND 9 THEN 'SW monsoon (Jun-Sep)' ELSE 'Inter-monsoon 2 (Oct-Nov)' END"""


def _md(rel) -> str:
    """DuckDB relation -> markdown table."""
    cols, rows = rel.columns, rel.fetchall()
    out = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    return "\n".join(out + ["| " + " | ".join("" if v is None else str(v) for v in r) + " |" for r in rows])


# ---------- backtest ----------

def backtest(start: str = "2021-01-04") -> dict:
    """Rolling origin: a slot in the week starting Monday C is predicted from hours < C - 14 days.

    Weekly counts are cumulated with a window ending 21 days before the week, i.e. the last
    week included is [C-21d, C-14d), so no hour at or after C - 14 days leaks in.
    """
    con = duckdb.connect()
    con.sql(f"""
        CREATE TABLE wk AS
        SELECT court_id, month(hour_ts) AS m, hour(hour_ts) AS h, date_trunc('week', hour_ts) AS wk,
               sum(rain_out) AS k, count(*) AS n
        FROM {COURT_HOUR} GROUP BY ALL""")
    train = "RANGE BETWEEN UNBOUNDED PRECEDING AND INTERVAL 21 DAY PRECEDING"
    con.sql(f"""
        CREATE TABLE p AS
        WITH island AS (SELECT m, h, wk, sum(k) AS k, sum(n) AS n FROM wk GROUP BY ALL),
        island_c AS (
          SELECT m, h, wk, sum(k) OVER w AS k0, sum(n) OVER w AS n0 FROM island
          WINDOW w AS (PARTITION BY m, h ORDER BY wk {train})),
        month_court AS (SELECT court_id, m, wk, sum(k) AS k, sum(n) AS n FROM wk GROUP BY ALL),
        month_c AS (
          SELECT court_id, m, wk, sum(k) OVER w AS km, sum(n) OVER w AS nm FROM month_court
          WINDOW w AS (PARTITION BY court_id, m ORDER BY wk {train})),
        court_c AS (
          SELECT court_id, m, h, wk, coalesce(sum(k) OVER w, 0) AS kc, coalesce(sum(n) OVER w, 0) AS nc FROM wk
          WINDOW w AS (PARTITION BY court_id, m, h ORDER BY wk {train}))
        SELECT ch.court_id, ch.hour_ts, ch.rain_out AS y, c.m, c.h, c.wk, kc, nc,
               (kc + {PRIOR} * k0 / n0) / (nc + {PRIOR}) AS p,
               km / nm AS p_month
        FROM {COURT_HOUR} ch
        JOIN court_c c ON c.court_id = ch.court_id AND c.m = month(ch.hour_ts) AND c.h = hour(ch.hour_ts)
                      AND c.wk = date_trunc('week', ch.hour_ts)
        JOIN island_c i ON i.m = c.m AND i.h = c.h AND i.wk = c.wk
        JOIN month_c mc ON mc.court_id = c.court_id AND mc.m = c.m AND mc.wk = c.wk
        WHERE ch.hour_ts >= '{start}' AND n0 > 0 AND nm > 0""")

    # leakage guard: recompute one row's training counts directly
    row = con.sql("SELECT court_id, hour_ts, kc, nc FROM p USING SAMPLE 1 ROWS").fetchall()[0]
    direct = con.sql(f"""
        SELECT coalesce(sum(rain_out), 0), count(*) FROM {COURT_HOUR}
        WHERE court_id = $1 AND month(hour_ts) = month($2::TIMESTAMP) AND hour(hour_ts) = hour($2::TIMESTAMP)
          AND hour_ts < date_trunc('week', $2::TIMESTAMP) - INTERVAL {LEAD_DAYS} DAY""",
                     params=[row[0], row[1]]).fetchall()[0]
    assert (row[2], row[3]) == direct, f"leakage guard failed: {row} vs {direct}"

    # decision simulation: 2 weekend slots per court-week, window 07:00-21:00 (start hours 7..20)
    con.sql(f"""
        CREATE TABLE picks AS
        WITH c AS (SELECT * FROM p WHERE dayofweek(hour_ts) IN (0, 6) AND h BETWEEN {FIRST_HOUR} AND 20)
        SELECT 'Model (2 lowest-odds slots)' AS strategy, court_id, wk, y FROM c
          QUALIFY row_number() OVER (PARTITION BY court_id, wk ORDER BY p, hour_ts) <= 2
        UNION ALL SELECT 'Habit: always 19:00', court_id, wk, y FROM c WHERE h = 19
        UNION ALL SELECT 'Habit: always 08:00', court_id, wk, y FROM c WHERE h = 8
        UNION ALL SELECT 'Random weekend slot', court_id, wk, y FROM c
          QUALIFY row_number() OVER (PARTITION BY court_id, wk ORDER BY hash(court_id, hour_ts)) <= 2""")
    strat = con.sql("""
        SELECT strategy, count(*) AS slots, round(avg(y) * 100, 2) AS rain_out_pct FROM picks
        GROUP BY 1 ORDER BY 3""")
    rates = dict((s, r) for s, _, r in strat.fetchall())
    model = rates.pop("Model (2 lowest-odds slots)")
    best_habit = min(v for k, v in rates.items() if k.startswith("Habit"))
    avoided = {k: round((1 - model / v) * 100, 1) for k, v in rates.items()}

    brier = con.sql("""
        SELECT count(*) AS slots, round(avg(y) * 100, 2) AS rain_out_pct,
               round(avg((p - y) ^ 2), 5) AS brier_model, round(avg((p_month - y) ^ 2), 5) AS brier_monthly,
               round(1 - avg((p - y) ^ 2) / avg((p_month - y) ^ 2), 4) AS bss FROM p""").fetchall()[0]
    season = con.sql(f"""
        WITH s AS (SELECT {SEASON} AS season, * FROM p)
        SELECT season, count(*) AS slots, round(avg(y) * 100, 1) AS rain_out_pct,
               round(1 - avg((p - y) ^ 2) / avg((p_month - y) ^ 2), 4) AS bss FROM s GROUP BY 1 ORDER BY 1""")
    season_picks = con.sql(f"""
        WITH s AS (SELECT {SEASON.replace('m IN', 'month(wk) IN').replace('m BETWEEN', 'month(wk) BETWEEN')} AS season, * FROM picks)
        PIVOT (SELECT season, strategy, round(avg(y) * 100, 1) AS r FROM s GROUP BY ALL)
        ON strategy USING first(r) ORDER BY season""")
    reliab = con.sql("""
        SELECT least(floor(p * 10), 9) / 10 AS bin, count(*) AS slots,
               round(avg(p) * 100, 1) AS predicted_pct, round(avg(y) * 100, 1) AS observed_pct
        FROM p GROUP BY 1 ORDER BY 1""")
    span = con.sql("SELECT min(hour_ts)::DATE, max(hour_ts)::DATE FROM p").fetchall()[0]

    passed = avoided[min((k for k in rates if k.startswith("Habit")), key=rates.get)] >= 15 and brier[4] > 0
    head = {
        "test_from": str(span[0]), "test_to": str(span[1]), "slots": brier[0],
        "model_rain_out_pct": model, "best_habit_rain_out_pct": best_habit,
        "avoided_vs_best_habit_pct": round((1 - model / best_habit) * 100, 1), "bss": brier[4], "pass": passed,
    }
    REPORTS.mkdir(exist_ok=True)
    (REPORTS / "backtest.md").write_text(f"""# Backtest: {MODEL}

Generated {dt.date.today()} by `cw backtest`. Test slots {span[0]} to {span[1]}, every court x hour 07:00-21:00.
Each week (Monday C) is predicted only from hours before C - {LEAD_DAYS} days (booking lead). Prior strength {PRIOR}.

**Verdict: {"PASS" if passed else "FAIL"}** (bar: >= 15% fewer rain-outs than the best habit baseline and BSS > 0).
Model picks rain out {model}% of the time vs {best_habit}% for the best habit: {head['avoided_vs_best_habit_pct']}% fewer. BSS {brier[4]}.

## Decision simulation (2 weekend slots per court-week, 07:00-21:00)

{_md(strat)}

Rain-outs avoided by the model vs each baseline: {", ".join(f"{k} {v}%" for k, v in avoided.items())}.

## Probability skill

Slots {brier[0]:,}, base rate {brier[1]}%. Brier model {brier[2]} vs monthly climatology without hour {brier[3]}; BSS {brier[4]}.

### By season

{_md(season)}

Weekend-pick rain-out % by season:

{_md(season_picks)}

### Reliability

{_md(reliab)}

## Limits
- Station rainfall is not quality-controlled (NEA disclaimer); stuck-sensor checks not done yet.
- Venue location stands in for each court; stations are 1-3 km apart.
- Rain-out = inverse-distance-weighted wet minutes >= 30 in the hour; not yet calibrated against real cancellations.
""")
    print((REPORTS / "backtest.md").read_text())
    return head


# ---------- bites (FR4) ----------

def bites() -> dict:
    out = SITE / "bites"
    out.mkdir(parents=True, exist_ok=True)
    q = {
        "driest_hours_by_month": f"""
            SELECT month(hour_ts) AS month, hour(hour_ts) AS hour, round(avg((wet_min >= 30)::INT) * 100, 1) AS rain_out_pct
            FROM '{CLEAN}/station_hour.parquet' GROUP BY ALL ORDER BY ALL""",
        "rain_out_by_court": f"""
            SELECT court_id, round(avg(rain_out) * 100, 2) AS rain_out_pct, round(avg(nearest_km), 2) AS nearest_station_km
            FROM {COURT_HOUR} GROUP BY 1 ORDER BY 2 DESC""",
        "afternoon_rain_out_by_year": f"""
            SELECT year(hour_ts) AS year, round(avg((wet_min >= 30)::INT) * 100, 2) AS afternoon_rain_out_pct
            FROM '{CLEAN}/station_hour.parquet' WHERE hour(hour_ts) BETWEEN 15 AND 17
              AND year(hour_ts) >= 2017 GROUP BY 1
            HAVING count(DISTINCT hour_ts::DATE) >= 300 ORDER BY 1""",  # complete years only
    }
    res = {}
    for name, sql in q.items():
        rel = duckdb.sql(sql)
        rel.write_csv(str(out / f"{name}.csv"))
        res[name] = [dict(zip(rel.columns, r)) for r in rel.fetchall()]
    return res


# ---------- publish + daily update ----------

def _odds(k: dict, n: dict, prior: dict) -> dict:
    """k, n: {court: {"m-h": count}}; prior: {"m-h": [k, n]} -> {court: {"m-h": p}}"""
    return {c: {key: round((k[c].get(key, 0) + PRIOR * prior[key][0] / prior[key][1]) / (n[c].get(key, 0) + PRIOR), 4)
                for key in prior} for c in k}


def _counts(where: str = "TRUE"):
    rows = duckdb.sql(f"""
        SELECT court_id, month(hour_ts) || '-' || hour(hour_ts) AS key, sum(rain_out)::INT, count(*)::INT
        FROM {COURT_HOUR} WHERE {where} GROUP BY ALL""").fetchall()
    k, n = {}, {}
    for c, key, kk, nn in rows:
        k.setdefault(c, {})[key] = kk
        n.setdefault(c, {})[key] = nn
    return k, n


def _heat() -> dict | None:
    """{court: {"m-h": share of hours with heat index >= HOT_C}}, from court_heat (2017-2024)."""
    if not (CLEAN / "court_heat.parquet").exists():
        return None
    heat = {}
    for c, key, p in duckdb.sql(f"""
            SELECT court_id, month(hour_ts) || '-' || hour(hour_ts), round(avg(hot), 3)
            FROM '{CLEAN}/court_heat.parquet' GROUP BY ALL""").fetchall():
        heat.setdefault(c, {})[key] = p
    return heat


def publish(head: dict | None = None) -> None:
    """Full rebuild of site/data.json from court_hour (run after backtest)."""
    k, n = _counts()
    prior = {}
    for c in k:
        for key in k[c]:
            a = prior.setdefault(key, [0, 0])
            a[0] += k[c][key]
            a[1] += n[c][key]
    courts = duckdb.sql(f"""
        SELECT c.court_id, c.name, c.lat, c.lon, round(avg(ch.nearest_km), 2) AS nearest_km
        FROM read_csv('config/courts.csv') c JOIN {COURT_HOUR} ch USING (court_id) GROUP BY ALL ORDER BY c.name""")
    through = duckdb.sql(f"SELECT max(hour_ts)::DATE::VARCHAR FROM {COURT_HOUR}").fetchall()[0][0]
    old = json.loads((SITE / "data.json").read_text()) if (SITE / "data.json").exists() else {}
    data = {
        "model": MODEL, "prior": PRIOR, "through": through, "generated": str(dt.date.today()),
        "hours": list(range(FIRST_HOUR, LAST_HOUR + 1)),
        "courts": [dict(zip(courts.columns, r)) for r in courts.fetchall()],
        "backtest": head or old.get("backtest"), "bites": bites(),
        "island": prior, "k": k, "n": n, "p": _odds(k, n, prior),
        "hot_c": HOT_C, "heat": _heat() or old.get("heat"),
    }
    SITE.mkdir(exist_ok=True)
    (SITE / "data.json").write_text(json.dumps(data, separators=(",", ":")))
    print(f"site/data.json: {len(k)} courts, through {through}")


def update(through_new: str) -> None:
    """Add court_hour days after data.json's `through` (up to through_new) into the counts."""
    path = SITE / "data.json"
    data = json.loads(path.read_text())
    if through_new <= data["through"]:
        print(f"data.json already through {data['through']}")
        return
    k, n = _counts(f"hour_ts::DATE > '{data['through']}' AND hour_ts::DATE <= '{through_new}'")
    for c in k:
        for key in k[c]:
            for tgt, src in ((data["k"], k), (data["n"], n)):
                tgt.setdefault(c, {})[key] = tgt.get(c, {}).get(key, 0) + src[c][key]
            data["island"][key][0] += k[c][key]
            data["island"][key][1] += n[c][key]
    data["p"] = _odds(data["k"], data["n"], data["island"])
    data["through"], data["generated"] = through_new, str(dt.date.today())
    path.write_text(json.dumps(data, separators=(",", ":")))
    print(f"data.json updated through {through_new}")


# ---------- ledger (forward test) ----------

def ledger_write(run: dt.date) -> Path:
    """Predictions for every court x hour in the week starting run + 14 days. Append-only: never rewrites."""
    data = json.loads((SITE / "data.json").read_text())
    path = LEDGER / f"{run}.jsonl"
    if path.exists():
        print(f"{path} exists; ledger files are never rewritten")
        return path
    LEDGER.mkdir(exist_ok=True)
    now = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).isoformat(timespec="seconds")
    with path.open("w") as f:
        for d in range(7):
            day = run + dt.timedelta(days=LEAD_DAYS + d)
            for court in data["p"]:
                for h in data["hours"]:
                    f.write(json.dumps({"court_id": court, "slot": f"{day}T{h:02d}:00:00",
                                        "p_rain_out": data["p"][court][f"{day.month}-{h}"],
                                        "model": data["model"], "created_at": now}) + "\n")
    print(f"wrote {path}")
    return path


def ledger_score() -> None:
    """Join ledger predictions with observed court_hour; write reports/ledger.md. Ledger files stay untouched."""
    files = sorted(str(p) for p in LEDGER.glob("*.jsonl"))
    if not files:
        print("no ledger files")
        return
    con = duckdb.connect()
    con.sql(f"""
        CREATE TABLE s AS
        SELECT l.court_id, l.slot::TIMESTAMP AS slot, l.p_rain_out AS p, ch.rain_out AS y,
               date_trunc('week', l.slot::TIMESTAMP) AS wk, regexp_extract(l.filename, '(\\d{{4}}-\\d\\d-\\d\\d)', 1) AS run
        FROM read_json({files}, filename=true) l JOIN {COURT_HOUR} ch
          ON ch.court_id = l.court_id AND ch.hour_ts = l.slot::TIMESTAMP""")
    written = con.sql(f"SELECT count(*) FROM read_json({files})").fetchall()[0][0]
    summary = con.sql("""
        SELECT 'all' AS period, count(*) AS slots, round(avg(y) * 100, 1) AS rain_out_pct, round(avg(p) * 100, 1) AS predicted_pct,
               round(avg((p - y) ^ 2), 5) AS brier FROM s
        UNION ALL
        SELECT 'last 4 weeks', count(*), round(avg(y) * 100, 1), round(avg(p) * 100, 1), round(avg((p - y) ^ 2), 5)
        FROM s WHERE wk >= (SELECT max(wk) FROM s) - INTERVAL 21 DAY
        UNION ALL
        SELECT 'last 12 weeks', count(*), round(avg(y) * 100, 1), round(avg(p) * 100, 1), round(avg((p - y) ^ 2), 5)
        FROM s WHERE wk >= (SELECT max(wk) FROM s) - INTERVAL 77 DAY""")
    picks = con.sql(f"""
        WITH c AS (SELECT * FROM s WHERE dayofweek(slot) IN (0, 6) AND hour(slot) BETWEEN {FIRST_HOUR} AND 20)
        SELECT strategy, count(*) AS slots, round(avg(y) * 100, 1) AS rain_out_pct FROM (
          SELECT 'Model (2 lowest-odds slots)' AS strategy, y FROM c
            QUALIFY row_number() OVER (PARTITION BY court_id, wk ORDER BY p, slot) <= 2
          UNION ALL SELECT 'Habit: always 19:00', y FROM c WHERE hour(slot) = 19
          UNION ALL SELECT 'Habit: always 08:00', y FROM c WHERE hour(slot) = 8)
        GROUP BY 1 ORDER BY 3""")
    REPORTS.mkdir(exist_ok=True)
    (REPORTS / "ledger.md").write_text(f"""# Forward-test ledger

Scored {dt.date.today()} by `cw ledger score`. {len(files)} weekly ledger files, {written:,} predictions written,
{con.sql('SELECT count(*) FROM s').fetchall()[0][0]:,} scored so far (slots in the past with observed rain).
Predictions are made {LEAD_DAYS}-20 days ahead and committed to git before the slot happens.

{_md(summary)}

## Weekend picks (2 per court-week, 07:00-21:00)

{_md(picks)}
""")
    print((REPORTS / "ledger.md").read_text())
