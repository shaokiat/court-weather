import argparse
import datetime as dt

from cw import build, dgs, ingest, model


def yesterday() -> str:
    return str(dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).date() - dt.timedelta(days=1))


def daily() -> None:
    """GitHub Actions job: fetch new days, update odds, write ledger on Mondays, score ledger."""
    import json
    data = json.loads((model.SITE / "data.json").read_text())
    start = min(dt.date.fromisoformat(data["through"]) + dt.timedelta(days=1), *ledger_dates())
    ingest.fetch_rainfall_range(str(start), yesterday())
    build.build_rain()
    model.update(yesterday())
    today = dt.date.fromisoformat(yesterday()) + dt.timedelta(days=1)
    if today.weekday() == 0:
        model.ledger_write(today)
    model.ledger_score()


def ledger_dates() -> list[dt.date]:
    """First slot date of each ledger file (so scoring has the rain it needs); far future if none."""
    files = sorted(model.LEDGER.glob("*.jsonl"))
    return [dt.date.fromisoformat(f.stem) + dt.timedelta(days=model.LEAD_DAYS) for f in files] or [dt.date.max]


def main() -> None:
    p = argparse.ArgumentParser(prog="cw")
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch").add_subparsers(dest="what", required=True)
    r = f.add_parser("rainfall", help="real-time API, one day or a range")
    r.add_argument("--date", help="YYYY-MM-DD (SGT); always refetches")
    r.add_argument("--from", dest="start", help="range start; skips days already fetched")
    r.add_argument("--to", dest="end", default=yesterday())
    h = f.add_parser("history", help="yearly CSV files up to 2024")
    h.add_argument("var", choices=list(ingest.HISTORY))
    h.add_argument("--year", type=int, nargs="*")
    sub.add_parser("build", help="raw -> station_hour, court_hour")
    sub.add_parser("backtest", help="reports/backtest.md, then publish site/data.json")
    sub.add_parser("publish", help="rebuild site/data.json (keeps last backtest headline)")
    lg = sub.add_parser("ledger").add_subparsers(dest="what", required=True)
    lg.add_parser("write").add_argument("--run", default=None, help="run date (default today SGT)")
    lg.add_parser("score")
    sub.add_parser("daily", help="scheduled job: fetch, update, ledger")
    a = p.parse_args()

    if a.cmd == "fetch" and a.what == "rainfall":
        if a.date:
            with dgs.client() as c:
                ingest.fetch_rainfall(c, a.date)
        elif a.start:
            ingest.fetch_rainfall_range(a.start, a.end)
        else:
            p.error("give --date or --from")
    elif a.cmd == "fetch":
        for y in a.year or ingest.HISTORY[a.var]:
            ingest.fetch_history(a.var, y)
    elif a.cmd == "build":
        build.build_rain()
    elif a.cmd == "backtest":
        model.publish(model.backtest())
    elif a.cmd == "publish":
        model.publish()
    elif a.cmd == "ledger" and a.what == "write":
        run = dt.date.fromisoformat(a.run) if a.run else dt.date.fromisoformat(yesterday()) + dt.timedelta(days=1)
        model.ledger_write(run)
    elif a.cmd == "ledger":
        model.ledger_score()
    elif a.cmd == "daily":
        daily()


if __name__ == "__main__":
    main()
